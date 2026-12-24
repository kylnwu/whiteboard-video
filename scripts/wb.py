#!/usr/bin/env python3
"""
whiteboard-video — 主控 CLI

一条命令跑完：文案 → 配音 → 分镜 → 出图 → 标注 → 渲染 → 合成。

分阶段执行（--stage 控制），因为**出图和标注必须人眼确认**：
  plan   只出分镜计划（不花钱）
  voice  合成配音 + 量真实时长
  images 出线稿图（花钱）
  render 渲染白板动画
  mux    合成成片
  all    依次全跑（跳过需要确认的判断，但会输出待复核清单）

用法：
  python scripts/wb.py all --text "你的文案" --work work/demo
  python scripts/wb.py all --text-file script.txt --ar 9:16
  python scripts/wb.py render --work work/demo
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
VENDOR_RENDER = SKILL_ROOT / "vendor" / "render"

sys.path.insert(0, str(SCRIPT_DIR))
from storyboard import build_storyboard, split_paragraphs, split_sentences  # noqa: E402

# ⭐ 默认工作目录 = **技能目录内的 work/**（定调）
#    产物必须落在技能目录里，用户才找得到；
#    放在 cache/scratch 下面跟技能一点关系都没有。
_SKILL_WORK = Path(__file__).resolve().parent.parent / "work"
from tts import probe_duration, synthesize  # noqa: E402


def run(cmd: list[str], label: str) -> None:
    """跑一个子命令，失败即抛。"""
    print(f"\n>>> {label}", file=sys.stderr)
    res = subprocess.run(cmd, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"{label} 失败（退出码 {res.returncode}）")


# ══════════════════════════════════════════════════════════
# 风格模板解析（出图阶段 + 渲染阶段共用，保证同一套）
# ══════════════════════════════════════════════════════════
STYLE_STATE = "style.selected.json"


def resolve_style(args, work) -> tuple[str, dict, str]:
    """
    解析这条文案用哪套风格。返回 (style_id, 模板, 理由)。

    优先级（**从高到低**）：
      1. 命令行 --style-template（显式指定，最高优先）
      2. work/style.selected.json（出图阶段选过一次，渲染阶段读它）
      3. 按文案情绪自动选（auto_select_style）

    ⚠️ 第 2 条是关键：出图选了 A 套、渲染必须用 A 套，
       否则画面是彩色风格、画布底色还是米黄 → 对不上。
    """
    from style_templates import (  # noqa: PLC0415
        auto_select_style, get_template, load_templates)

    explicit = getattr(args, "style_template", None)
    if explicit:
        tpl = get_template(explicit)
        return explicit, tpl, "命令行显式指定"

    work = Path(work)
    state_file = work / STYLE_STATE
    if state_file.exists():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            sid = data.get("style_id")
            if sid:
                tpl = get_template(sid)
                return sid, tpl, f"沿用出图阶段选定的 {sid}（{work}/{STYLE_STATE}）"
        except Exception as e:  # noqa: BLE001
            print(f"[style] 状态文件读取失败，重新选: {e}", file=sys.stderr)

    text = ""
    tf = getattr(args, "text_file", None)
    if tf and Path(tf).exists():
        text = Path(tf).read_text(encoding="utf-8")
    tpl, reason = auto_select_style(load_templates(), text)
    # 落盘，出图/渲染/复现都用它
    try:
        work.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(
            {"style_id": tpl["id"], "name": tpl["name"], "reason": reason},
            ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print(f"[style] 状态文件写入失败: {e}", file=sys.stderr)
    return tpl["id"], tpl, reason


def _load_scene_specs(path_like: str | None, work: Path) -> list[dict] | None:
    """读 agent 写的语义分幕定义（scenes.source.json）。"""
    if not path_like:
        return None
    p = Path(path_like)
    if not p.exists():
        p2 = work / path_like
        p = p2 if p2.exists() else p
    if not p.exists():
        raise RuntimeError(
            f"找不到分幕定义文件 {path_like}\n"
            f"       模板见 {SCRIPT_DIR.parent / 'templates' / 'scenes.source.json'}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise RuntimeError(f"分幕定义文件 JSON 解析失败: {e}") from e
    specs = data.get("scenes") if isinstance(data, dict) else data
    if not specs:
        raise RuntimeError(f"分幕定义文件里没有 scenes: {p}")
    return specs


def stage_plan(args, work: Path) -> dict:
    """
    阶段1：分镜计划。

    ⚠️ **主路径是 agent 语义分幕**：传了 --scenes（agent 写的
    scenes.source.json）→ 完全按 agent 的分幕走，脚本只负责把
    「文本锚点」精确定位到句边界。
    没传 → 退回自动切分（公式档，兜底/对照用）。
    """
    text = args.text or Path(args.text_file).read_text(encoding="utf-8-sig")
    target = getattr(args, "target_scenes", 0) or None
    specs = _load_scene_specs(getattr(args, "scenes", None), work)
    mode = "agent" if specs else args.mode
    sb = build_storyboard(text, None, args.chars_per_sec, args.title or "",
                          mode, target, specs)
    (work / "storyboard.json").write_text(
        json.dumps(sb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[plan] {sb['sceneCount']} 幕，总时长 {sb['totalDurationSec']:.1f}s（估算）"
          + ("  ← agent 语义分幕" if specs else "  ← 自动切分（兜底档）"))
    reasons = [sp.get("reason", "") for sp in (specs or [])]
    for sc in sb["scenes"]:
        i = sc["sceneIndex"] - 1
        why = reasons[i] if i < len(reasons) else ""
        print(f"   幕{sc['sceneIndex']:>2} {sc['durationSec']:>5.1f}s  "
              f"{sc['text'][:34]}" + (f"   [{why}]" if why else ""))
    # ── 分幕体检：幕太长塞不下画面，幕太短画不完 ──────────────
    # ⚠️ 语义分幕由 agent 决定，但**时长约束仍然要满足**：
    #    一幕要装 1-3 个画面（多画面模式按顺序揭示），太短看不清、
    #    太长一幅画塞不下那么多内容。超限的幕必须拆/合。
    #
    # ⚠️⚠️ 2026-12-08：这里的时长是**按字数估算**的（chars_per_sec），
    #    不是实测。实测偏差可达 **21%**（425 秒的稿子估成 514 秒）。
    #    → 告警方向会完全错：合规的幕被点名（26.2s 估成 30.9s），
    #      真正超时的幕（27-28s）反而没报。
    #    所以这里的告警**必须标明是估算**，别让人照着改分幕。
    #    真正的合规判定在 `check_timing.py`（用实测对齐时长，硬阻断）。
    _est = sb.get("estimated", True)
    bad = [sc for sc in sb["scenes"]
           if sc["durationSec"] > 30.0 or sc["durationSec"] < 8.0]
    if bad:
        _tag = "【估算值，非实测】" if _est else ""
        print(f"\n[warn] ⚠️ 分幕时长体检 {_tag}以下幕超出合理区间（8~30 秒），"
              "请调整分幕后重跑：", file=sys.stderr)
        if _est:
            print("     ⚠️ 这个时长是按字数猜的，实测可能差 20% —— "
                  "别照着它改分幕。", file=sys.stderr)
            print("     真实合规判定：wb.py voice 之后跑 check_timing.py",
                  file=sys.stderr)
        for sc in bad:
            why = reasons[sc["sceneIndex"] - 1] if sc["sceneIndex"] - 1 < len(reasons) else ""
            d = sc["durationSec"]
            tip = "太长 → 拆成 2 幕" if d > 30 else "太短 → 并进相邻的幕"
            print(f"   幕{sc['sceneIndex']:>2} {d:>5.1f}s  {tip}"
                  + (f"  [{why}]" if why else ""), file=sys.stderr)
    return sb


def stage_voice(args, work: Path) -> dict:
    """阶段2：合成配音，量真实时长。

    ⚠️ 2026-10-29 改造：默认粒度从「按句」改成「按段落」。

    实测（1104 字宝妈文案，cosyvoice-v3.5-plus 克隆音色）：

    | 粒度 | 段数 | 时长 | 语气切断点 |
    |---|---|---|---|
    | 按句（旧默认） | 30 | 208.01s | 29 处 |
    | 按幕 | 12 | 186.12s | 11 处 |
    | **按段落（新默认）** | **5** | **180.66s** | **4 处** |
    | 整篇 | 1 | 184.63s | 0 处 |

    **关键不是气口，是「重新起调」**：每段独立合成时模型会重置语调基线、
    语气重心、情绪推进曲线 —— 这才是「阴阳顿挫」和「感情表达」的载体。
    用户原话："文案切的太碎，影响了一段文案的流畅度、感情色彩"。

    **为什么选按段落而不是整篇**：
    - 整篇只比按段落多 4 秒，但单次请求 1104 字要 63.8 秒；
      cosyvoice HTTP read timeout 是 300 秒 → **约 5000 字会顶到超时**，
      长文案有风险。按段落单次最长 341 字（~21 秒），彻底没有超时风险。
    - 段落是文案的语义边界（空行），段内语气完整连贯，符合要求。

    **段落模式下画面怎么对齐**（`scripts/audio_align.py`）：
    - 段落末 = **精确锚点**（段落是独立音频文件，时长实测）
      ⚠️ 段落末恰好也是幕末的比例很高 —— `storyboard._split_to_target`
      里「段落是硬边界（不跨段落合并）」是算法保证的，不是巧合。
    - 段落内部的幕边界 = 静音检测 + 动态规划（误差中位约 0.4s）
    - **音频全程不切**：段落音频在 WAV 域拼成整篇（只编码一次，零损失），
      画面按对齐出的幕时长渲染，mux 时整篇音频铺在视频轨上。

    旧行为保留：`--tts-granularity scene|sentence`。
    """
    text = args.text or Path(args.text_file).read_text(encoding="utf-8-sig")
    sents = split_sentences(text)
    if not sents:
        raise RuntimeError("切不出句子")
    adir = work / "audio"
    adir.mkdir(parents=True, exist_ok=True)
    granularity = getattr(args, "tts_granularity", "paragraph") or "paragraph"

    if granularity in ("scene", "paragraph"):
        # ── 共同：确保有分镜（幕边界从这儿来）────────────────────
        sb_path = work / "storyboard.json"
        if sb_path.exists():
            sb = json.loads(sb_path.read_text(encoding="utf-8"))
        else:
            sb = build_storyboard(text, None, args.chars_per_sec,
                                  args.title or "", args.mode,
                                  getattr(args, "target_scenes", 0) or None,
                                  None)
            sb_path.write_text(
                json.dumps(sb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        scenes = sb["scenes"]

        if granularity == "scene":
            # ── 幕级：一幕一段 ─────────────────────────────────────
            print(f"  [voice] 按幕合成 {len(scenes)} 段（每幕一段，语气不断）",
                  file=sys.stderr)
            scene_info = []
            for sc in scenes:
                idx = sc["sceneIndex"]
                mp3 = adir / f"scene-{idx:02d}.mp3"
                if not mp3.exists() or args.force:
                    print(f"  [{idx}/{len(scenes)}] TTS: {sc['text'][:28]}", file=sys.stderr)
                    synthesize(sc["text"], mp3, args.tts_model, args.voice_id)
                d = round(probe_duration(mp3), 3)
                sc["durationSec"] = d
                scene_info.append({"sceneIndex": idx, "durationSec": d,
                                   "audio": mp3.name,
                                   "sentenceRange": sc["sentenceRange"]})
                print(f"    scene-{idx:02d}.mp3 {d:.2f}s")
            sb["totalDurationSec"] = round(sum(i["durationSec"] for i in scene_info), 3)
            sb["estimated"] = False
            sb["ttsGranularity"] = "scene"
            sb_path.write_text(
                json.dumps(sb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            # durations.json：句级时长按「幕内字数比例」分配（保持结构兼容）
            sent_durs: list[float] = []
            for sc in scenes:
                lo, hi = sc["sentenceRange"]
                ws = [len(sents[i]) for i in range(lo - 1, hi)]
                tot = sum(ws) or 1
                for w in ws:
                    sent_durs.append(sc["durationSec"] * w / tot)
            # 浮点修正：让句级之和精确等于总时长（mux 复核用）
            if sent_durs:
                sent_durs[-1] += sb["totalDurationSec"] - sum(sent_durs)
            manifest = {"sentences": sents,
                        "durations": [round(x, 3) for x in sent_durs],
                        "totalSec": sb["totalDurationSec"],
                        "granularity": "scene",
                        "scenes": scene_info}
            _write_manifest(work, manifest, args)
            print(f"[voice] {len(scenes)} 幕，总时长 {manifest['totalSec']:.1f}s")
            return manifest

        # ── 段落级（默认）：保住整段文案的语气连续性 ─────────────
        from audio_align import align_scenes  # noqa: PLC0415

        paras = split_paragraphs(text)
        if not paras:
            raise RuntimeError("切不出段落")
        para_bounds: list[int] = []
        acc = 0
        for p in paras:
            acc += len(p)
            para_bounds.append(acc)          # 每段落末的句序号（1-based）

        print(f"  [voice] 按段落合成 {len(paras)} 段"
              f"（段内语气完整连贯）", file=sys.stderr)
        para_files: list[Path] = []
        para_durs: list[float] = []
        para_info: list[dict] = []
        for i, p in enumerate(paras, 1):
            ptext = "".join(p)
            mp3 = adir / f"para-{i:02d}.mp3"
            if not mp3.exists() or args.force:
                print(f"  [{i}/{len(paras)}] TTS 段落: {ptext[:28]}", file=sys.stderr)
                synthesize(ptext, mp3, args.tts_model, args.voice_id)
            d = round(probe_duration(mp3), 3)
            para_files.append(mp3)
            para_durs.append(d)
            para_info.append({"index": i, "sentences": len(p),
                              "chars": len(ptext), "durationSec": d,
                              "audio": mp3.name,
                              "sentenceRange": [para_bounds[i - 1] - len(p) + 1,
                                                para_bounds[i - 1]]})
            print(f"    para-{i:02d}.mp3 {d:.2f}s ({len(p)}句/{len(ptext)}字)")

        # 拼成整篇（WAV 域拼接 → 只编码一次，音频零损失）
        full = adir / "full.mp3"
        full, para_spans = _concat_paragraphs(para_files, full)
        full_dur = round(probe_duration(full), 3)
        print(f"    full.mp3 {full_dur:.2f}s（{len(para_files)} 段拼接，零损失）")
        print(f"    段落边界(样本级): "
              + ", ".join(f"{e:.2f}" for _s, e in para_spans))

        # 对齐：算出每幕在音频里的起止时刻
        # ── 实测句时间轴（2026-12-08）────────────────────────
        # ⚠️ 不传 sentence_spans 的话，align_scenes 只能用「段内字数比例」
        #    猜每个幕边界的时刻 → 实测偏差最大 3.7 秒/幕 → 幕时长全错，
        #    后面所有「每格 6-8 秒」的设计全部落空。
        #    sentence_timeline.py 直接测音频，与分幕无关，不会漂移。
        _sent_spans = None
        _tl_path = work / "timeline.json"
        if _tl_path.exists():
            try:
                _tl = json.loads(_tl_path.read_text(encoding="utf-8"))
                _ss = _tl.get("sentences") or []
                if len(_ss) == len(sents):
                    _sent_spans = [(float(x["start"]), float(x["end"]))
                                   for x in _ss]
                    print(f"    实测句时间轴: {len(_sent_spans)} 句"
                          f"（幕边界目标时刻用实测，不再靠字数比例猜）")
                else:
                    print(f"    [warn] timeline.json 句数 {len(_ss)} != "
                          f"正文 {len(sents)} → 忽略，沿用字数比例")
            except (OSError, json.JSONDecodeError, KeyError, ValueError) as _e:
                print(f"    [warn] 读 timeline.json 失败（{_e}）→ 沿用字数比例")
        else:
            print("    [warn] 没有 timeline.json → 幕边界目标时刻用字数比例"
                  "（偏差可达 3.7 秒/幕）。先跑 sentence_timeline.py")

        # ── 每幕边界的目标时刻（子句级 DP 算出来的）────────────
        # ⚠️ 这是分幕的**权威**结果：子句级 DP 在「每幕 20.25~27.25 秒」
        #    窗口内零违规求解出来（整句级 DP 16~21 幕全部无解 ——
        #    88 个句边界太稀疏，凑不出这个窗口）。
        #    不传的话 alignment 会用自己的字数比例去猜边界时刻，
        #    实测偏差 3.7 秒/幕 → 幕时长全错 → 「每格 6-8 秒」全落空。
        _bound_times = None
        _bt_path = work / "scene_bounds.json"
        if _bt_path.exists():
            try:
                _bt = json.loads(_bt_path.read_text(encoding="utf-8"))
                _arr = _bt.get("bounds") if isinstance(_bt, dict) else _bt
                if isinstance(_arr, list) and len(_arr) == len(scenes):
                    _bound_times = [float(x) for x in _arr]
                    print(f"    幕边界目标时刻: {len(_bound_times)} 个"
                          f"（来自子句级 DP，不猜）")
                else:
                    print(f"    [warn] scene_bounds.json 条数 "
                          f"{len(_arr) if isinstance(_arr, list) else '?'} "
                          f"!= 幕数 {len(scenes)} → 忽略")
            except (OSError, json.JSONDecodeError, ValueError) as _e:
                print(f"    [warn] 读 scene_bounds.json 失败（{_e}）")
        else:
            print("    [warn] 没有 scene_bounds.json → 幕边界时刻由 "
                  "alignment 猜（偏差可达 3.7 秒/幕）")

        align_res = align_scenes(full, sents, scenes, para_bounds,
                                 para_spans=para_spans,
                                 para_durations=para_durs,
                                 total_duration=full_dur,
                                 sentence_spans=_sent_spans,
                                 scene_bound_times=_bound_times)
        for w in align_res["warnings"]:
            print(f"  [align][warn] {w}", file=sys.stderr)

        for sc, al in zip(scenes, align_res["scenes"]):
            sc["durationSec"] = al["durationSec"]
        sb["totalDurationSec"] = align_res["totalDuration"]
        sb["estimated"] = False
        sb["ttsGranularity"] = "paragraph"
        sb_path.write_text(
            json.dumps(sb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        # durations.json：句级时长按「幕内字数比例」分配（保持结构兼容）
        sent_durs = []
        for sc in scenes:
            lo, hi = sc["sentenceRange"]
            ws = [len(sents[i]) for i in range(lo - 1, hi)]
            tot = sum(ws) or 1
            for w in ws:
                sent_durs.append(sc["durationSec"] * w / tot)
        if sent_durs:
            sent_durs[-1] += sb["totalDurationSec"] - sum(sent_durs)

        manifest = {
            "sentences": sents,
            "durations": [round(x, 3) for x in sent_durs],
            "totalSec": sb["totalDurationSec"],
            "granularity": "paragraph",
            "paragraphs": para_info,
            "paraBounds": para_bounds,
            "paraDurations": para_durs,
            "paraSpans": [[round(a, 4), round(b, 4)] for a, b in para_spans],
            "fullAudio": "full.mp3",
            "fullDurationSec": full_dur,
            "scenes": align_res["scenes"],
            "alignmentWarnings": align_res["warnings"],
        }
        _write_manifest(work, manifest, args)
        (work / "alignment.json").write_text(
            json.dumps(align_res, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        n_dp = sum(1 for s in align_res["scenes"] if s["method"] == "dp")
        n_anchor = sum(1 for s in align_res["scenes"] if s["method"] == "anchor")
        print(f"[voice] {len(paras)} 段 → 整篇 {manifest['totalSec']:.1f}s；"
              f"对齐 {n_anchor} 锚点 + {n_dp} DP")
        return manifest

    # ── 句级：旧行为 ────────────────────────────────────────────────
    durations = []
    for i, s in enumerate(sents, 1):
        mp3 = adir / f"{i:03d}.mp3"
        if not mp3.exists() or args.force:
            print(f"  [{i}/{len(sents)}] TTS: {s[:28]}", file=sys.stderr)
            synthesize(s, mp3, args.tts_model, args.voice_id)
        d = probe_duration(mp3)
        durations.append(round(d, 3))
        print(f"    {mp3.name} {d:.2f}s")
    manifest = {"sentences": sents, "durations": durations,
                "totalSec": round(sum(durations), 3),
                "granularity": "sentence"}
    _write_manifest(work, manifest, args)
    print(f"[voice] {len(sents)} 段，总时长 {manifest['totalSec']:.1f}s")
    return manifest


def _concat_paragraphs(files: list[Path], out: Path) -> tuple[Path, list[tuple[float, float]]]:
    """段落音频 → 整篇音频（**WAV 域拼接，只编码一次**）。

    ⚠️ 为什么不用 concat demuxer 直接拼 mp3：mp3 每个文件自带编码器
    padding，直接拼会留缝；重编码两次又会掉音质。
    这里：mp3 → wav（解码）→ 拼接 → mp3（编码一次），零额外损失。

    返回 (输出文件, 每段在整篇里的 (start, end) 精确时刻)
    ⚠️ **必须用 WAV 域的样本数算边界**，不能用「段落 mp3 时长累加」——
    mp3 编码有 padding，累加会每个锚点都偏一点，累积到后面锚点全错。
    WAV 域拼接的边界是样本级的，零误差。
    """
    import wave
    from mux import find_ffmpeg  # noqa: PLC0415
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("找不到 ffmpeg，无法拼接段落音频")
    out.parent.mkdir(parents=True, exist_ok=True)
    wavs: list[Path] = []
    spans: list[tuple[float, float]] = []
    try:
        for f in files:
            wav = f.with_name(f.stem + ".concat.wav")
            subprocess.run(
                [ff, "-v", "error", "-y", "-i", str(f), "-ar", "22050",
                 "-ac", "1", "-c:a", "pcm_s16le", str(wav)], check=True)
            wavs.append(wav)
        # 样本级边界（22050Hz 单声道 16bit）
        sr = 22050
        cursor = 0
        for w in wavs:
            with wave.open(str(w), "rb") as wf:
                n = wf.getnframes()
                sr = wf.getframerate()
            spans.append((cursor / sr, (cursor + n) / sr))
            cursor += n
        cmd = [ff, "-v", "error", "-y"]
        for w in wavs:
            cmd += ["-i", str(w)]
        inputs = "".join(f"[{i}:a]" for i in range(len(wavs)))
        cmd += ["-filter_complex", f"{inputs}concat=n={len(wavs)}:v=0:a=1",
                "-c:a", "libmp3lame", "-b:a", "256k", str(out)]
        subprocess.run(cmd, check=True)
    finally:
        for w in wavs:
            try:
                w.unlink()
            except OSError:
                pass
    return out, spans


def _write_manifest(work: Path, manifest: dict, args) -> None:
    """把 durations.json 写盘（音色信息一起带上，publish 阶段要写进元信息）。"""
    try:
        from tts import get_voice_id  # noqa: PLC0415
        vid = get_voice_id()
        manifest["voice_id"] = vid
        # 音色名 = 去掉末尾 hash 段（如 cosyvoice-v3.5-plus-myvoice-<hash> → myvoice）
        parts = [p for p in str(vid).split("-") if p]
        manifest["voice_prefix"] = (getattr(args, "voice_id", "")
                                    or (parts[-2] if len(parts) >= 3 else "custom"))
    except Exception:  # noqa: BLE001
        manifest.setdefault("voice_prefix", "custom")
    (work / "durations.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def stage_prompts(args, work: Path, sb: dict) -> Path:
    """
    阶段3：生成出图提示词（文案 → 语义分析 → 画面描述）。

    **这一步就是第 3 条「画面跟文案不匹配」的解法**：
    以前是 agent 读完文案手写 prompts.txt，每次理解都不一样，
    而且容易写成泛化描述（"a cat"），画面跟文案语义脱钩。

    现在交给 `gen_prompts.py`：
      LLM 读每句文案 → 提取含义 → 转成具体视觉隐喻 → 输出结构化画面描述
      → 脚本校验（条数/禁用词/长度）→ 写 prompts.txt

    LLM 输出**不通过校验就报错**，不静默降级——静默降级正是幻觉的温床。
    """
    from gen_prompts import (  # noqa: PLC0415
        DEFAULT_LLM, build_user_content, call_llm, entries_to_prompt_lines,
        parse_json_array, validate,
    )

    out_txt = work / "prompts.txt"
    out_json = work / "prompts.json"

    if out_txt.exists() and not args.force:
        print(f"[prompts] 已存在 {out_txt}（--force 可重新生成）")
        return out_txt

    # 分镜里的句子（按幕顺序）
    units = [sc["text"] for sc in sb["scenes"]]
    if not units:
        raise RuntimeError("分镜里没有句子")

    model = args.llm_model or _configured_llm_model() or DEFAULT_LLM
    print(f"[prompts] {len(units)} 幕，用 {model} 分析文案语义…")

    user_content = build_user_content(units, args.style_hint)
    entries = None
    errors = []
    from gen_prompts import MODEL_FALLBACKS  # noqa: PLC0415
    for m in [model] + [x for x in MODEL_FALLBACKS if x != model]:
        try:
            raw = call_llm(m, user_content)
            entries = validate(parse_json_array(raw), units)
            print(f"[prompts] 模型 {m} 输出通过校验")
            break
        except Exception as e:  # noqa: BLE001
            errors.append(f"{m}: {e}")
            print(f"[warn] {m} 失败: {e}")
    if entries is None:
        raise RuntimeError("所有 LLM 模型都没通过校验:\n  - " + "\n  - ".join(errors))

    lines = entries_to_prompt_lines(entries)
    for i, (u, line) in enumerate(zip(units, lines), 1):
        print(f"   幕{i}: {line}")
        intent = entries[i - 1].get("intent", "")
        if intent:
            print(f"        意图: {intent}")

    out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out_json.write_text(json.dumps({
        "model": model, "units": units, "entries": entries, "prompts": lines,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[prompts] 已写 {out_txt}")
    return out_txt


def _configured_llm_model() -> str:
    """config.token_plan.llm_model（可空）。"""
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from gen_image import _token_plan_section  # noqa: PLC0415
        return str(_token_plan_section().get("llm_model") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def stage_prompts(args, work: Path, sb: dict) -> Path:
    """
    阶段3：生成出图提示词。

    ⚠️ **谁来做语义解读：AGENT（hermes-agent），不是 LLM API**
    （2026-10-27 用户明确要求：「提示词需要你 hermes-agent 来生成，
    不是走付费 LLM」）

    分工：
      · **AGENT** 读文案 → 决定每幕画什么/什么姿态/什么构图
        → 写 `work/prompts.source.json`
      · **脚本** 校验（条数/姿态一致/禁用词/长度）→ 拼成 prompts.txt

    所以本阶段**不调 LLM**：
      1. 如果 work/prompts.source.json 已存在 → 校验它，生成 prompts.txt
      2. 否则**报错**，提示 agent 去写（不静默降级成 LLM 生成）

    校验不通过会指出具体哪条哪个字段有问题，agent 改完重跑。

    `--panels N`（方案B）：agent 在 source.json 里给每幕写 N 个
    **不同主体**的 panel，之后由 stage_images 拼成一张画布。
    """
    from gen_prompts import (  # noqa: PLC0415
        entries_to_panel_prompts, entries_to_prompt_lines,
        validate, validate_panels,
    )

    panels = getattr(args, "panels", 1)
    out_txt = work / ("prompts.txt" if panels <= 1 else "prompts.panels.txt")
    out_json = work / ("prompts.json" if panels <= 1 else "prompts.panels.json")

    if out_txt.exists() and not args.force:
        print(f"[prompts] 已存在 {out_txt}（--force 可重新生成）")
        return out_txt

    # 分镜里的句子（按幕顺序）
    units = [sc["text"] for sc in sb["scenes"]]
    if not units:
        raise RuntimeError("分镜里没有句子")

    # ⭐ agent 写的源文件
    src = work / "prompts.source.json"
    if not src.exists():
        raise RuntimeError(
            f"缺少 {src}。\n"
            "出图提示词要由 agent（hermes-agent）自己写，脚本只做校验。\n"
            f"模板见 {SCRIPT_DIR.parent / 'templates' / 'prompts.source.json'}\n"
            f"当前 {len(units)} 幕，每幕需要：key_action / posture / subject / "
            "elements / composition。")

    raw = json.loads(src.read_text(encoding="utf-8-sig"))
    schema_v = 1
    if isinstance(raw, dict):
        schema_v = int(raw.get("_schema", 1) or 1)
        data = raw.get("entries") or raw.get("scenes") or []
    else:
        data = raw

    # 单画面模式：agent 写的数组每条一幕
    # 多画面模式：每条一幕，条内含 panels 数组
    # ⚠️ schema v2（2026-10-28）：强制逐槽位填写，抽象词不许进画面槽位。
    #    v1 的自由文本槽位已经被 v2 取代 —— v1 允许整段自由发挥，
    #    agent 会把「努力/效率/心态」这类抽象词直接塞进提示词 → 画面跑偏。
    if schema_v >= 2:
        from gen_prompts import validate_panels_v2  # noqa: PLC0415
        entries = validate_panels_v2(
            data, units, panels if panels > 1 else 1,
            allow_variable=bool(getattr(args, "variable_panels", False)))
        print(f"[prompts] schema v2 校验通过（{len(entries)} 条）")
    elif panels > 1:
        entries = validate_panels(data, units, panels)
    else:
        entries = validate(data, units)
    print(f"[prompts] agent 写的 {len(entries)} 条通过校验")

    if panels > 1:
        rows = entries_to_panel_prompts(entries, panels)
        lines = []
        for i, row in enumerate(rows, 1):
            for j, pr in enumerate(row, 1):
                lines.append(f"[幕{i}/{j}] {pr}")
        out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"[ok] 已写 {out_txt}", file=sys.stderr)

        # ⭐ 反向校验对照表（schema v2）：倒过来问「这格对应原文哪一句」
        from gen_prompts import reverse_check  # noqa: PLC0415
        rc = reverse_check(entries, units, rows)
        rc_path = work / "prompts.reverse.json"
        rc_path.write_text(json.dumps(rc, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
        print(f"[ok] 反向校验对照表 → {rc_path}", file=sys.stderr)
        # 锚点全中的格子数（0 说明文案锚点没写对）
        full = sum(1 for r in rc if r["anchor_hit_rate"] in (None, 1.0))
        print(f"[prompts] 反向校验：{full}/{len(rc)} 格文案锚点全部命中", file=sys.stderr)

        out_json.write_text(json.dumps({"units": units, "entries": entries},
                                       ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        return out_txt

    lines = entries_to_prompt_lines(entries)
    out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[ok] 已写 {out_txt}")
    out_json.write_text(json.dumps({"units": units, "entries": entries,
                                    "prompts": lines}, ensure_ascii=False,
                                   indent=2) + "\n", encoding="utf-8")
    print(f"[ok] 已写 {out_json}")
    return out_txt


def _stage_prompts_llm_legacy(args, work: Path, sb: dict) -> Path:
    """
    阶段3（旧版，走 LLM 自动生成）—— **保留但不是主路径**。

    主路径是 agent 写 prompts.source.json（见上面的 stage_prompts）。
    这个函数只在 agent 明确要求「用 LLM 自动生成」时才用。
    """
    from gen_prompts import (  # noqa: PLC0415
        DEFAULT_LLM, build_user_content, call_llm, entries_to_panel_prompts,
        entries_to_prompt_lines, parse_json_array, validate, validate_panels,
    )

    panels = getattr(args, "panels", 1)
    out_txt = work / ("prompts.txt" if panels <= 1 else "prompts.panels.txt")
    out_json = work / ("prompts.json" if panels <= 1 else "prompts.panels.json")

    if out_txt.exists() and not args.force:
        print(f"[prompts] 已存在 {out_txt}（--force 可重新生成）")
        return out_txt

    units = [sc["text"] for sc in sb["scenes"]]
    if not units:
        raise RuntimeError("分镜里没有句子")

    model = args.llm_model or _configured_llm_model() or DEFAULT_LLM
    print(f"[prompts] {len(units)} 幕，每幕 {panels} 个画面，"
          f"用 {model} 分析文案语义…")

    user_content = build_user_content(units, args.style_hint, panels)
    entries = None
    errors = []
    from gen_prompts import MODEL_FALLBACKS  # noqa: PLC0415
    for m in [model] + [x for x in MODEL_FALLBACKS if x != model]:
        try:
            raw = call_llm(m, user_content)
            parsed = parse_json_array(raw)
            if panels > 1:
                entries = validate_panels(parsed, units, panels)
            else:
                entries = validate(parsed, units)
            print(f"[prompts] 模型 {m} 输出通过校验")
            break
        except Exception as e:  # noqa: BLE001
            errors.append(f"{m}: {e}")
            print(f"[warn] {m} 失败: {e}")
    if entries is None:
        raise RuntimeError("所有 LLM 模型都没通过校验:\n  - " + "\n  - ".join(errors))

    if panels > 1:
        panel_rows = entries_to_panel_prompts(entries, panels)
        # 每幕 N 行，用空行分隔幕（便于人读）
        lines = []
        for i, row in enumerate(panel_rows, 1):
            for j, p in enumerate(row, 1):
                lines.append(f"[幕{i}/{j}] {p}")
            if i < len(panel_rows):
                lines.append("")
        for i, row in enumerate(panel_rows, 1):
            print(f"   幕{i}:")
            for j, p in enumerate(row, 1):
                print(f"     {j}. {p}")
    else:
        lines = entries_to_prompt_lines(entries)
        for i, (u, line) in enumerate(zip(units, lines), 1):
            print(f"   幕{i}: {line}")
            intent = entries[i - 1].get("intent", "")
            if intent:
                print(f"        意图: {intent}")

    out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    payload = {"model": model, "units": units, "entries": entries}
    if panels > 1:
        payload["panelPrompts"] = entries_to_panel_prompts(entries, panels)
    else:
        payload["prompts"] = lines
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(f"[prompts] 已写 {out_txt}")
    return out_txt



def _load_timing(work: Path) -> dict:
    """读 timing.json（每幕每格的作画时长）。

    ⚠️ 没有 timing.json 就返回空 dict → 渲染器退回默认均分
    （每格吃满「幕时长 - 起笔 - 凝视」，结尾只剩 0.6 秒凝视）。
    """
    p = Path(work) / "timing.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def stage_images(args, work: Path, sb: dict) -> list[Path]:
    """
    阶段4：出线稿图。

    单画面模式：一幕一图。
    多画面模式（--panels N）：一幕 N 张子图 → 拼成一张画布，
    并把每个子图的精确坐标写成 .elements.json（供标注直接用）。
    """
    # ── 🔒 死开关（2026-12-07 用户要求，绝对不可跳过）──
    # 「第一幕的效果图必须发给我确认之后才能进行后续的批量生图。
    #   这是一个死开关，绝对不允许跳过。」
    # 出图 = 花真金白银的额度。批量前必须有两道签字：
    #   ① 语义审查通过（check_semantic.py）
    #   ② 第 1 幕探针图已获用户确认（check_approval.py 落盘签字）
    from check_approval import is_valid
    _ok, _why = is_valid(work)
    if not _ok:
        print("[err] 🔒 死开关拦下了批量出图：" + _why, file=sys.stderr)
        print("     流程：出第 1 幕探针 → 发用户确认 → "
              "check_approval.py --approve → 再批量", file=sys.stderr)
        raise SystemExit(2)

    # ── ⏱️ 时长闸门（2026-12-08 新增）──
    #    ⚠️ 为什么必须有：12 幕那次，体检告警早就打印了，但只是 stderr
    #       里的 [warn]，不阻断 → 照样烧了 36 份额度。
    #       现在「分幕时长不合规」直接拦住出图。
    #    标准（用户 2026-12-08 定）：每幕 20-30s、每格 6-8s、定格 2-3s。
    from check_timing import check as _timing_check
    try:
        _rep = _timing_check(work)
    except SystemExit:
        raise
    except Exception as _e:  # pragma: no cover
        print(f"[warn] 时长闸门自检异常（不拦截）：{_e}", file=sys.stderr)
        _rep = {"problems": [], "rows": [], "totalSec": 0, "sceneCount": 0}
    if _rep["problems"]:
        print("[err] ⏱️ 时长闸门拦下了批量出图："
              f"{len(_rep['problems'])} 幕不符合标准", file=sys.stderr)
        for _i, _bad in _rep["problems"]:
            print(f"     幕{_i}: {'；'.join(_bad)}", file=sys.stderr)
        print("     标准：每格 6-8s、画完定格 2-4s（幕长按格数推导）",
              file=sys.stderr)
        print("     改分幕后重跑：wb.py plan → wb.py voice → "
              "check_timing.py", file=sys.stderr)
        raise SystemExit(2)

    idir = work / "images"
    idir.mkdir(parents=True, exist_ok=True)
    panels = getattr(args, "panels", 1)

    # ⭐ 风格模板：
    #    「线稿图的风格比较单调，不够丰富多彩」→ 抽出 templates/styles.json，
    #    一个文案选一套，本条文案所有 panel 用同一套（风格一致）。
    #    没给 --style-template → **按文案情绪自动选**（8 套里挑一套）。
    style_id, tpl, style_reason = resolve_style(args, work)
    print(f"[images] 风格模板: {style_id} ({tpl['name']}) "
          f"底色 {tpl['background']} | {style_reason}", file=sys.stderr)

    # 出图提示词：没有就自动生成（脚本化，不依赖 AI 手写）
    prompts_file = work / ("prompts.txt" if panels <= 1 else "prompts.panels.txt")
    if not prompts_file.exists():
        print("[images] 没有提示词文件，自动调用 gen_prompts 生成…")
        stage_prompts(args, work, sb)

    if panels <= 1:
        lines = [ln.strip() for ln in
                 prompts_file.read_text(encoding="utf-8").splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]
        if len(lines) != sb["sceneCount"]:
            raise RuntimeError(
                f"提示词有 {len(lines)} 条，分镜有 {sb['sceneCount']} 幕，不匹配。"
                f"修 {prompts_file} 或用 --force 重新生成。")
        spec = work / "prompts.batch"
        # ⚠️ baoyu-image-gen 只认 `WxH`（它自己会转成 `W*H`），
        # 而 gen_image.py 认 `W*H`。这里按走哪条路给对应格式。
        if getattr(args, "use_baoyu", False):
            size = args.ar.replace(":", "x")
            spec.write_text("\n".join(
                f"{lines[i]}::scene-{i+1:02d}.png::{size}"
                for i in range(sb["sceneCount"])
            ) + "\n", encoding="utf-8")
            cmd = [sys.executable, str(SCRIPT_DIR / "gen_image_baoyu.py"),
                   "--batch", str(spec), "--outdir", str(idir)]
            if args.image_model:
                cmd += ["--model", args.image_model]
            run(cmd, "出图（baoyu）")
            return [idir / f"scene-{i+1:02d}.png" for i in range(sb["sceneCount"])]

        spec.write_text("\n".join(
            f"{lines[i]}::scene-{i+1:02d}.png::{args.ar}"
            for i in range(sb["sceneCount"])
        ) + "\n", encoding="utf-8")
        cmd = [sys.executable, str(SCRIPT_DIR / "gen_image.py"),
               "--batch", str(spec), "--outdir", str(idir)]
        if args.image_model:
            cmd += ["--model", args.image_model]
        run(cmd, "出图")
        return [idir / f"scene-{i+1:02d}.png" for i in range(sb["sceneCount"])]

    # ── 多画面模式（合并模式与分开模式共用）─────────────────
    # 1) 读面板提示词（按 [幕i/j] 标记分组）
    groups: dict[int, list[str]] = {}
    cur = None
    for raw in prompts_file.read_text(encoding="utf-8").splitlines():
        ln = raw.strip()
        if not ln:
            continue
        m = re.match(r"^\[幕(\d+)/(\d+)\]\s*(.+)$", ln)
        if m:
            cur = int(m.group(1))
            groups.setdefault(cur, []).append(m.group(3).strip())
        elif cur is not None:
            groups[cur].append(ln)
    if len(groups) != sb["sceneCount"]:
        raise RuntimeError(
            f"面板提示词覆盖 {len(groups)} 幕，分镜有 {sb['sceneCount']} 幕，不匹配。")

    # ── 合并模式：同一幕的 N 张子图合并成 **1 次提交** ──────────
    # ⚠️ 动机：token-plan 按**提交次数**计费。N 张子图分 N 次提交 = N 份额度；
    #    合并成 1 次提交 = 1 份额度（12 幕 × 3 格：36 次 → 12 次，**省 2/3**）。
    # ⚠️ 代价：每格像素只有原图的 1/5 → 细节变粗；模型要一次管 3 个场景
    #    → 必须靠「独立小场景 + 留白间隔 + 不画边框」的强指令压住。
    #    ⚠️ **本分支自 2026-11-07 起为默认**（--no-merge-panels 关闭）。
    #    已出图实测通过：v6 墨迹占比 7.69%（历史最高）、
    #    v7 验证「边框必须脚本画、不能让 prompt 画」。
    #    踩坑记录见 SKILL.md E6.10。
    if not getattr(args, "no_merge_panels", False) and panels > 1:
        from gen_prompts import build_merged_prompt, merge_shared_subject
        from merged_regions import (detect_regions, normalize_merged_image,
                                    fit_to_safe_zone, draw_cell_borders)

        # ① 读**结构化**的 panel 槽位（prompts.source.json）
        #    ⚠️ 不能从 prompts.panels.txt 反解字符串 —— baoyu 式
        #    「Visual Element: Type/Subject/Treatment」需要按槽位拆开。
        src_file = work / "prompts.source.json"
        if not src_file.exists():
            raise RuntimeError(
                f"合并模式需要 {src_file}（结构化的画面决策）\n"
                f"       模板见 {SCRIPT_DIR.parent / 'templates' / 'prompts.source.json'}")
        src_data = json.loads(src_file.read_text(encoding="utf-8"))
        entries = (src_data.get("entries") if isinstance(src_data, dict)
                   else src_data) or []
        if len(entries) != sb["sceneCount"]:
            raise RuntimeError(
                f"prompts.source.json 有 {len(entries)} 条，分镜有 "
                f"{sb['sceneCount']} 幕，不匹配。")

        # ② 每幕的 N 个 panel → 1 条「多格布局」prompt
        merged_prompts: dict[int, str] = {}
        # ⚠️ 2026-12-01 变格数图：每幕的格数由 prompts.source.json 决定，
        #    **不是**全局 --panels。--panels 现在只是**上限**。
        scene_panels: dict[int, int] = {}
        variable = bool(getattr(args, "variable_panels", False))
        for si, e in enumerate(entries, 1):
            plist = e.get("panels") or []
            n = len(plist)
            if n < 1 or n > panels:
                raise RuntimeError(
                    f"幕{si} 有 {n} 个 panel，应为 1~{panels} 个")
            if not variable and n != panels:
                raise RuntimeError(
                    f"幕{si} 有 {n} 个 panel，期望 {panels} 个"
                    f"（要允许每幕不同格数，加 --variable-panels）")
            scene_panels[si] = n
            shared = merge_shared_subject(plist)
            merged_prompts[si] = build_merged_prompt(plist, shared)

        # ③ batch spec（⚠️ 每行必须是**单行** —— prompt 里的换行会把 spec 拆断）
        spec = work / "prompts.merged.batch"
        spec_lines = []
        for si in sorted(merged_prompts):
            one = " ".join(merged_prompts[si].split())
            spec_lines.append(f"{one}::scene-{si:02d}.png::{args.ar}::merged")
        spec.write_text("\n".join(spec_lines) + "\n", encoding="utf-8")
        # 可读版（给人审查用）
        (work / "prompts.merged.txt").write_text(
            "\n\n".join(f"===== 幕{si} =====\n{merged_prompts[si]}"
                        for si in sorted(merged_prompts)),
            encoding="utf-8")

        submissions = len(spec_lines)
        avg_n = (sum(scene_panels.values()) / len(scene_panels)
                 if scene_panels else panels)
        print(f"[images] 合并模式：{submissions} 幕 → {submissions} 次提交"
              f"（平均 {avg_n:.1f} 格/幕；分开模式是 "
              f"{sum(scene_panels.values())} 次）", file=sys.stderr)

        # ③ 出图（一次提交 = 整幕图，直接落在 images/）
        if getattr(args, "use_baoyu", False):
            cmd = [sys.executable, str(SCRIPT_DIR / "gen_image_baoyu.py"),
                   "--batch", str(spec), "--outdir", str(idir)]
            if args.image_model:
                cmd += ["--model", args.image_model]
            run(cmd, "出图（baoyu · 合并模式）")
        else:
            cmd = [sys.executable, str(SCRIPT_DIR / "gen_image.py"),
                   "--batch", str(spec), "--outdir", str(idir)]
            if args.image_model:
                cmd += ["--model", args.image_model]
            if getattr(args, "style_template", None):
                cmd += ["--style-template", args.style_template]
            # ⚠️ 参考图锚定（2026-12-02）：风格模板里配了 reference_image 就自动带上。
            #    没有参考图时纯提示词复现画风**不稳**（实测色相桶会漂）。
            ref = tpl.get("reference_image")
            if ref:
                ref_path = Path(ref)
                if not ref_path.is_absolute():
                    ref_path = SCRIPT_DIR.parent / ref
                if ref_path.exists():
                    cmd += ["--ref-image", str(ref_path)]
                    print(f"[images] 参考图: {ref_path.name}", file=sys.stderr)
                else:
                    print(f"[warn] 参考图不存在，跳过: {ref_path}", file=sys.stderr)
            run(cmd, "出图（合并模式）")

        # ④ 背景归一化 + region 检测 → elements.json
        # ⚠️ 底色**必须跟风格模板走**（不能只看 --style-template）——
        #    自动选型时命令行没这个参数，回退到 "#F5EBD7" 会导致
        #    合并图底色和渲染画布底色对不上（米黄 vs 淡绿），成片底色跳。
        #    style_id/tpl 来自上面的 resolve_style()，是权威来源。
        paper = tpl.get("background") or tpl.get("canvas") or "#F5EBD7"
        outs = []
        for si in sorted(merged_prompts):
            img = idir / f"scene-{si:02d}.png"
            if not img.exists():
                raise RuntimeError(f"合并模式出图缺文件: {img}")
            normalize_merged_image(img, paper)
            # ⚠️ 安全区兜底：prompt 已要求内容画在中央 73% 高度，
            #    但模型对比例的执行精度有限 → 用墨迹 bbox 实测后修正。
            #    ⚠️ 只缩不放（已在安全区内时不动），避免白白丢像素。
            fit = fit_to_safe_zone(img)
            if fit.get("action") == "rescaled":
                print(f"   幕{si:>2} 安全区修正: 缩放 {fit['scale']} "
                      f"→ 放置于 {fit['placed']}", file=sys.stderr)
            # ⚠️ 边框由**脚本**画（不是 prompt）——
            #    实测 v7：prompt 要求画边框，模型不画，且画质掉 6.30%→5.59%。
            #    ⚠️ 必须在安全区修正**之后**画，否则缩放后框和内容错位。
            # ⚠️ 边框默认**关闭**（--cell-borders 开启）。
            #    原因：按固定格子画框时，模型画的内容会穿出框线
            #    （实测素描版：女人的椅子、门都越过框线）→ 不协调。
            #    ✅ 改成按**每格实际内容 bbox**画（贴着画走），
            #    但仍有「三个框大小不一」的问题 → 默认关闭，留开关。
            want_borders = getattr(args, "cell_borders", False)
            # ⚠️ 先 detect（无框）拿内容 bbox，再按 bbox 画框
            regs = detect_regions(img, scene_panels[si], borders=False)
            if want_borders:
                # ⚠️ 边框**默认关闭**（用户拍板：没有边框已经很好了）。
                #    ⚠️ 不做「检测模型自发框」的分支 —— 用户明确否掉：
                #    模型自发框随机性大（v3 画/v6 不画/v7 不画/wc 画），
                #    且会和脚本框叠成双框，不可靠。
                #    开启时只做一件事：按**每格内容 bbox** 画一个浅灰细框。
                g = int(getattr(args, "border_gray", 170) or 170)
                draw_cell_borders(img, scene_panels[si], color_bgr=(g, g, g),
                                  regions=regs)
            sub = ""
            for ln in (work / "prompts.panels.txt").read_text(
                    encoding="utf-8").splitlines():
                if ln.strip().startswith(f"[幕{si}/1]"):
                    sub = ln.strip().split("]", 1)[1].strip()
                    break
            # ⏱️ 2026-12-08：注入显式 durationMs（定格时长）
            #    渲染器默认把「幕时长 - 起笔 - 凝视」全部均分给格子，
            #    结尾只有 0.6 秒凝视 → 用户要的「定格 2-3 秒」做不到。
            #    这里按 timing.json 给每格指定时长，剩下的时间留作定格。
            _timing = _load_timing(work)
            _per_ms = (_timing.get(str(si)) or {}).get("perPanelMs")
            _elems = []
            for r in regs:
                _e = {"label": r["label"],
                      "narrativeRole": "按文案顺序依次揭示",
                      "subtitle": sub,
                      "region": r["region"]}
                if _per_ms:
                    _e["durationMs"] = int(_per_ms)
                _elems.append(_e)
            (idir / f"scene-{si:02d}.elements.json").write_text(
                json.dumps({"elements": _elems},
                           ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            outs.append(img)
            print(f"   幕{si:>2} region: "
                  + " | ".join(f"{r['label']}({r['region']['width']}×"
                               f"{r['region']['height']})" for r in regs),
                  file=sys.stderr)
        return outs

    # ── 多画面模式 ──
    # 2) 每幕的 N 张子图一起出
    # ⚠️ 子图用 **9:16 竖版画布**（2026-10-28 修正）。
    #    原来写死 1:1 方图 —— 那是**旧布局**（方形小格）的遗留。
    #    当前布局（compose_scene.py，1080×1920 画布）：
    #      上排 2 格 = 447×780（比例 0.573，窄竖）→ 与 9:16 几乎一致，填满
    #      下排 1 格 = 934×604（比例 1.55，宽扁）→ 塞 9:16 左右各留约 32%
    #    compose_scene 是「等比缩放 + 居中、不裁切」，
    #    方图(1:1)塞进上排窄条 → 上下各留 162px 白边（占 21%），主体被压小。
    #    改 9:16 后上排几乎填满。
    pdir = idir / "panels"
    pdir.mkdir(parents=True, exist_ok=True)
    spec = work / "prompts.panels.batch"
    spec_lines = []
    for si in sorted(groups):
        for pi, p in enumerate(groups[si], 1):
            spec_lines.append(
                f"{p}::scene-{si:02d}-p{pi}.png::9:16::panel")
    spec.write_text("\n".join(spec_lines) + "\n", encoding="utf-8")

    # ⚠️ `--reuse-panels`：跳过出图，只用已有子图重新拼贴。
    #    用途：改布局 / 加粗笔触 / 调安全区时**不重复消耗 token-plan 额度**
    #    （明确要求：「不要再调 token-plan 重新生成图片，
    #    节省 token-plan 的开销」）。
    if getattr(args, "reuse_panels", False):
        missing = []
        for si in sorted(groups):
            for pi in range(1, len(groups[si]) + 1):
                f = pdir / f"scene-{si:02d}-p{pi}.png"
                if not f.exists():
                    missing.append(str(f))
        if missing:
            raise RuntimeError(
                f"--reuse-panels 但这些子图不存在：\n  " + "\n  ".join(missing))
        print(f"[images] 复用已有子图（{sum(len(g) for g in groups.values())} 张），"
              "跳过出图 —— 不消耗 token-plan 额度")

    elif getattr(args, "use_baoyu", False):
        # baoyu 不支持 batch 的第 4 段 panel 标记 →
        # 方形构图靠 prompt 里已拼进去的 panel 规范 + 方形画布保证。
        spec_lines_baoyu = []
        for ln in spec_lines.split("\n"):
            if not ln.strip():
                continue
            pr, out, ar, _ = ln.split("::")
            spec_lines_baoyu.append(f"{pr}::{out}::1x1")
        spec_b = work / "prompts.panels.baoyu.batch"
        spec_b.write_text("\n".join(spec_lines_baoyu) + "\n", encoding="utf-8")
        cmd = [sys.executable, str(SCRIPT_DIR / "gen_image_baoyu.py"),
               "--batch", str(spec_b), "--outdir", str(pdir)]
        if args.image_model:
            cmd += ["--model", args.image_model]
        run(cmd, "出图（子图·baoyu）")
    else:
        cmd = [sys.executable, str(SCRIPT_DIR / "gen_image.py"),
               "--batch", str(spec), "--outdir", str(pdir)]
        if args.image_model:
            cmd += ["--model", args.image_model]
        cmd += ["--style-template", style_id]
        ref = tpl.get("reference_image")
        if ref:
            ref_path = Path(ref)
            if not ref_path.is_absolute():
                ref_path = SCRIPT_DIR.parent / ref
            if ref_path.exists():
                cmd += ["--ref-image", str(ref_path)]
                print(f"[images] 参考图: {ref_path.name}", file=sys.stderr)
        run(cmd, "出图（子图）")

    # 3) 拼贴每幕
    from compose_scene import compose  # noqa: PLC0415
    layout = getattr(args, "layout", "auto")
    outs = []
    for sc in sb["scenes"]:
        si = sc["sceneIndex"]
        subs = [pdir / f"scene-{si:02d}-p{pi}.png"
                for pi in range(1, len(groups[si]) + 1)]
        missing = [s for s in subs if not s.exists()]
        if missing:
            raise RuntimeError(f"幕{si} 缺子图: {missing}")
        lay = layout
        if lay == "auto":
            lay = "vertical" if len(subs) == 2 else "grid"
        out = idir / f"scene-{si:02d}.png"
        regions_path = idir / f"scene-{si:02d}.regions.json"
        # ⚠️ 全部用**关键字**传参 —— 位置参数一改就全错位（加参数时踩过）。
        #    边框：与合并模式同一套开关语义（默认不画）。
        compose(subs, out,
                canvas_w=1080,
                canvas_h=1920,
                layout=lay,
                regions_out=regions_path,
                labels=[f"画面{i+1}" for i in range(len(subs))],
                paper_color=tpl.get("background"),
                border_gray=(int(getattr(args, "border_gray", 170) or 170)
                             if getattr(args, "cell_borders", False) else None),
                border_thickness=int(getattr(args, "border_thickness", 2) or 2))
        # 把坐标转成标注能直接用的 elements.json
        _regions_to_elements(regions_path, idir / f"scene-{si:02d}.elements.json",
                             sc["text"])
        outs.append(out)
    return outs


def _regions_to_elements(regions_path: Path, out_path: Path,
                         subtitle: str) -> None:
    """把拼贴产出的区域坐标转成标注用的显式 elements 定义。"""
    data = json.loads(regions_path.read_text(encoding="utf-8"))
    els = []
    for r in data["regions"]:
        els.append({
            "label": r.get("label", "主体"),
            "narrativeRole": "按文案顺序依次揭示",
            "subtitle": subtitle,
            "region": r["region"],
        })
    out_path.write_text(json.dumps(
        {"elements": els}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def stage_annotate(args, work: Path, sb: dict) -> None:
    """
    阶段4：标注。

    优先用显式区域文件（<图名>.elements.json）——那是有视觉能力的
    agent 看图后写的精确坐标，最可靠。没有就退回自动检测。

    ⚠️ 自动检测对「贯穿全高的背景元素」（窗框、门柱、地平线）无解：
       实测 768x1344 的竖图，窗框那列从上到下连续，网格密度法在
       3x2/3x3/4x3/3x4 四种切法下永远只得到 1 组——所有主体被粘一起。
       所以自动标注的产物必须人眼复核，或干脆由 agent 显式指定。
    """
    from annotate import build_annotation
    from scene_paths import find_scene_png, find_scene_sidecar  # noqa: PLC0415
    idir = work / "images"
    # 🔴 2026-12-09：幕末定格从 timing.json 的 freezeSec 取（2~4 秒）
    #    幕切换到下一幕之前必须至少定格完整画面 2 秒。
    _timing: dict = {}
    _tp = work / "timing.json"
    if _tp.exists():
        try:
            _timing = json.loads(_tp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _timing = {}
    for sc in sb["scenes"]:
        idx = sc["sceneIndex"]
        img = find_scene_png(work, idx)
        ann_path = find_scene_sidecar(work, idx, "annotation.json")
        if not img.exists():
            print(f"  [skip] 缺图 {img.name}")
            continue

        explicit = None
        elem_file = find_scene_sidecar(work, idx, "elements.json")
        if elem_file.exists():
            try:
                spec = json.loads(elem_file.read_text(encoding="utf-8"))
                explicit = spec.get("elements", spec) if isinstance(spec, dict) else spec
                print(f"  [use] 显式区域 {elem_file.name}（{len(explicit)} 个元素）")
            except (OSError, json.JSONDecodeError) as e:
                print(f"  [warn] {elem_file.name} 解析失败，退回自动检测: {e}")

        _fz = (_timing.get(str(idx)) or {}).get("freezeSec")
        _hold_ms = int(round(float(_fz) * 1000)) if _fz else None
        ann = build_annotation(
            img, sc["durationSec"], sc["text"],
            story_basis=sc["text"][:80],
            max_elements=args.max_elements,
            explicit=explicit,
            hold_ms=_hold_ms,
        )
        ann_path.write_text(json.dumps(ann, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        print(f"  [ok] {ann_path.name}  元素 {len(ann['elements'])} 个")


# ── 质量闸门：渲染前必须过「线条笔数」体检 ────────────────────────────────
# ⚠️ 为什么要有闸门（2026-11-17 实战教训）：
#   `check_ink_render.py` **默认不带 --min-strokes**，只查「墨迹占比」——
#   而占比量不出「画面画得空」这一类问题（分母含大片留白）。
#   实测：用户看成片说幕1/6/7/8/9/10 墨量不够，
#   但体检显示 12 张全过（因为没带 --min-strokes），
#   弱幕（笔数 930~1206）就这么被放行进了渲染。
#   → 光在文档里写判据没用，**必须让它绕不过去**。
#
# 判据（实测标定，见 SKILL.md §E6.11）：
#   弱幕 < 1250 笔 ｜ 好幕 > 2000 笔 ｜ 阈值 1500 笔
GATE_MIN_STROKES = 1500


def quality_gate(work: Path, sb: dict, skip: bool = False) -> None:
    """渲染前的硬闸门：体检不通过就**直接退出**，不产出灾难片。

    逃生阀：`--skip-quality-gate`（明知要手动画歪了/只想先看效果时用）。
    """
    if skip:
        print("[gate] ⚠️ 已跳过质量闸门（--skip-quality-gate）")
        return

    idir = work / "images"
    from scene_paths import list_scene_pngs  # noqa: PLC0415
    imgs = list_scene_pngs(work)
    if not imgs:
        print("[gate] 没有可体检的图片，跳过")
        return

    # 逐张体检（不是扫整个目录）—— approved/ 和根目录都覆盖到
    cmd = [sys.executable, str(SCRIPT_DIR / "check_ink_render.py")]
    for p in imgs:
        cmd.append(str(p))
    cmd += ["--cap-long-edge", "1920", "--min-strokes", str(GATE_MIN_STROKES),
            "--quiet"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    print(out.rstrip())
    if r.returncode != 0:
        bad = [ln for ln in out.splitlines() if ln.strip().startswith("[FAIL]")]
        raise SystemExit(
            f"\n[gate] ❌ 质量闸门未通过（{len(bad)} 张图线条笔数 < "
            f"{GATE_MIN_STROKES}）—— 渲染出来会是一堆看不清轮廓的图。\n"
            f"[gate] 修复：只重出不达标的幕，别整条重出（省额度）：\n"
            f"[gate]   .venv/bin/python scripts/redo_scenes.py "
            f"--work {work} --scenes <幕号...>\n"
            f"[gate] 然后重新跑 wb.py annotate（必须，否则用旧坐标）→ render。\n"
            f"[gate] 实在要先看效果：加 --skip-quality-gate。"
        )
    print(f"[gate] ✅ 质量闸门通过（每张 ≥ {GATE_MIN_STROKES} 笔）")


def stage_render(args, work: Path, sb: dict) -> list[Path]:
    """阶段5：渲染白板动画。"""
    quality_gate(work, sb, skip=getattr(args, "skip_quality_gate", False))
    idir = work / "images"
    vdir = work / "video"
    vdir.mkdir(parents=True, exist_ok=True)
    outs = []
    hand = SKILL_ROOT / "vendor" / "assets" / "drawing-hand.png"
    # ⚠️⚠️ `--only-scenes`（幕号列表）才决定「渲哪几幕」。
    #    ⚠️ `--target-scenes` 是**幕数**（int），语义完全不同，别拿它当幕号列表！
    #    没有过滤的话「只重渲染第 27 幕」会把 40 幕全重渲一遍
    #    （实测 13 分钟才渲到第 10 幕，还容易被误判成卡死）。
    only = getattr(args, "only_scenes", None) or []
    if only:
        only = {int(x) for x in only}
    from scene_paths import find_scene_png, find_scene_sidecar  # noqa: PLC0415
    for sc in sb["scenes"]:
        idx = sc["sceneIndex"]
        if only and idx not in only:
            continue
        img = find_scene_png(work, idx)
        ann = find_scene_sidecar(work, idx, "annotation.json")
        out = vdir / f"scene-{idx:02d}-whiteboard.mp4"
        if not (img.exists() and ann.exists()):
            print(f"  [skip] 幕{idx} 缺图或缺标注")
            continue
        # ⚠️ 用自己的 wrapper（scripts/render_wb.py）而不是直接调 vendor：
        # wrapper 在运行时改 Config.target_hand_height，**不改 vendor 源码**
        # （上游代码保持可回退）。
        cmd = [sys.executable, str(SCRIPT_DIR / "render_wb.py"),
               str(img), str(ann), str(out), str(hand),
               "--ink-path", args.ink_path, "--color-fill", args.color_fill]
        hh = int(getattr(args, "hand_height", 0) or 0)
        if hh > 0:
            cmd += ["--hand-height", str(hh)]
        # ⚠️ 画布底色跟风格模板走 —— 换风格模板时渲染器的画布底色也要换，
        #    否则画面主体是彩色风格、底色还是米黄，会对不上。
        #    ⚠️ 用 resolve_style 跟出图阶段**取同一套**（优先读 work 里的
        #    style.selected.json），否则出图选了 A 套、渲染按 B 套铺底。
        try:
            _sid, tpl, _rsn = resolve_style(args, work)
            cmd += ["--canvas-hex", tpl.get("canvas", tpl["background"])]
        except Exception as e:  # noqa: BLE001
            print(f"  [warn] 风格模板读取失败，用默认底色: {e}", file=sys.stderr)
        # 🔴 2026-12-11 用户定：**笔尖手是固定标配，不允许关闭。**
        #    曾经有个 --bare-tip 开关，我自作主张用它渲染了全部 17 幕，
        #    成片里一帧手都没有 → 用户：「笔尖手是固定的标配，你怎么能去掉呢？」
        #    ⇒ 开关已从 vendor + wb.py 全部删除，这里不再有任何分支。
        #    （本批是**彩色平涂**画风，写实彩绘手正好搭；
        #      原注释说的「跟黑白线稿不搭」是别人场景的结论，别套用。）
        # 出图现在直接是 1080x1920，cap-long-edge 用 1920 才能保住竖版全分辨率
        # （默认 1080 会把长边压到 1080 → 输出只有 600x1080）
        cmd += ["--cap-long-edge", str(args.cap_long_edge)]
        run(cmd, f"渲染幕{idx}")
        outs.append(out)

    # 🔴 2026-12-11 用户定：**笔尖手是固定标配**，渲染完必须机械验收。
    #    闸门：scripts/check_hand_present.py
    #      判据 1 = 渲染器写的 <video>.hand.json sidecar（渲染器自己声明的事实）
    #      判据 2 = 新旧版帧差（有手 vs 无手，差异 > 0.08% 算有手）
    #    ⚠️ 模板匹配（matchTemplate）已实测**不可靠**，别用。
    #    退出码 1 = 有幕检不到手 → 直接失败，不允许交付
    #    退出码 2 = 部分幕没证据（没 sidecar 也没旧版对照）→ 只警告
    try:
        import subprocess as _sp
        _chk = SCRIPT_DIR / "check_hand_present.py"
        _res = _sp.run(
            [sys.executable, str(_chk), "--dir", str(work / "video")],
            capture_output=True, text=True,
        )
        if _res.stdout:
            print(_res.stdout, file=sys.stderr)
        if _res.stderr:
            print(_res.stderr, file=sys.stderr)
        if _res.returncode == 1:
            raise RuntimeError(
                "❌ 笔尖手验收**未通过** —— 有一幕没有手。成片不允许交付。"
                "（笔尖手是固定标配，--bare-tip 已从 vendor/wb.py 全部删除）"
            )
        if _res.returncode == 2:
            print("[warn] 部分幕没有可判定的笔尖手证据（缺 .hand.json）——"
                  "建议重渲一次", file=sys.stderr)
    except RuntimeError:
        raise
    except Exception as _e:  # noqa: BLE001
        print(f"[warn] 笔尖手验收跑不起来: {_e}", file=sys.stderr)

    return outs


def stage_review(args, work: Path) -> Path:
    """
    分幕画面审核 —— **agent 看片**（脚本只出清单和汇总）。

    出图之后、渲染之前跑 —— 画面不对就别浪费时间渲染。

    ⚠️ 这个阶段**需要 agent 介入**：
      1. `review prepare` 生成待审清单（含每幕的图路径）
      2. agent 逐幕看图 → 填 score/issues/suggestion
      3. `review summarize` 汇总
    脚本调 LLM 代替 agent 审片是**不允许的**（内容判断归 agent）。
    """
    cmd = [sys.executable, str(SCRIPT_DIR / "review.py"), "prepare",
           "--work", str(work)]
    run(cmd, "生成待审清单")
    return work / "review.checklist.json"


def stage_meta(args, work: Path) -> Path:
    """
    生成标题 / 概要 / 标签 / 封面。

    ⚠️ **agent 写创意，脚本只校验**：
    如果 work/meta.source.json 存在 → 用它（主路径）；
    否则报错提示 agent 去写，不自动调 LLM 代劳。
    """
    src = work / "meta.source.json"
    if not src.exists():
        tpl = SCRIPT_DIR.parent / "templates" / "meta.source.json"
        print("[warn] 没有 meta.source.json —— 标题/概要/标签需要 agent 自己写。"
              f"\n       模板见 {tpl}", file=sys.stderr)
        return work / "meta.json"
    cmd = [sys.executable, str(SCRIPT_DIR / "meta.py"),
           "--from-json", str(src), "--work", str(work)]
    if getattr(args, "text_file", None):
        cmd += ["--text-file", args.text_file]
    run(cmd, "元信息生成")
    return work / "meta.json"


def stage_publish(args, work: Path) -> Path:
    """
    生成 4 平台发布信息 + 落到产物目录 `{YYYYMMDD}-{NNN}`。

    ⚠️ 平台发布信息由 **agent 写** `work/platform.source.json`，
    脚本只做长度/格式/合规校验 + 生成 txt。
    """
    video = work / "output" / "final.mp4"
    if not video.exists():
        raise RuntimeError(f"找不到成片 {video}，先跑 mux")
    cmd = [sys.executable, str(SCRIPT_DIR / "meta.py"), "--publish",
           "--work", str(work), "--video", str(video)]
    if getattr(args, "text_file", None):
        cmd += ["--text-file", args.text_file]
    run(cmd, "发布信息")
    return work / "meta.json"


def stage_cover(args: Path | argparse.Namespace, work: Path) -> Path:
    """阶段7：生成竖版封面卡片（小红书 / 视频号风格）。

    ⚠️ 走**独立路线**（make_cover_cards.py），不复用白板墨迹渲染器：
       卡片是「色块 + 精准中文」，墨迹 mask 画不了。

    ✅ 分工：AI 只画四角贴纸插画（无字底图），**中文标题全部 PIL 排版**
       —— AI 生图写中文会出乱码，换模型就废。
    """
    specs_path = getattr(args, "cover_specs", None)
    if not specs_path:
        tpl = SKILL_ROOT / "templates" / "cover_specs.template.json"
        print(f"[warn] 没有 --cover-specs，请先写规格文件。"
              f"\n       模板见 {tpl}", file=sys.stderr)
        raise RuntimeError("缺 --cover-specs")
    cmd = [sys.executable, str(SCRIPT_DIR / "make_cover_cards.py"),
           "--work", str(work), "--specs", str(specs_path),
           "--stage", getattr(args, "cover_stage", "all"),
           "--style", getattr(args, "cover_style", "xhs-sticker-cream"),
           "--canvas-preset", getattr(args, "cover_canvas", "3x4")]
    if getattr(args, "force", False):
        cmd.append("--force")
    run(cmd, "竖版封面卡片")
    return work / "cover_cards"


def stage_mux(args, work: Path, sb: dict) -> Path:
    """阶段6：合成成片。

    ⚠️ 段落模式（默认）：**整篇音频 + 逐幕视频**。
    画面每段的长度 = 该幕在音频里的实际时长（对齐器算出来的），
    音频一条都不切 → 语气的连续性 100% 保住。
    """
    from mux import mux, probe_duration
    adir = work / "audio"
    vdir = work / "video"
    outdir = work / "output"
    outdir.mkdir(parents=True, exist_ok=True)

    # ── 段落模式：整篇音频铺在视频轨上 ────────────────────────
    full = adir / "full.mp3"
    if full.exists() and sb.get("ttsGranularity") == "paragraph":
        scene_clips = []
        for sc in sb["scenes"]:
            idx = sc["sceneIndex"]
            vpath = vdir / f"scene-{idx:02d}-whiteboard.mp4"
            if not vpath.exists():
                print(f"  [skip] 幕{idx} 无视频")
                continue
            scene_clips.append(vpath)
        if not scene_clips:
            raise RuntimeError("没有可合成的幕")
        # 视频轨：逐幕顺序拼（每段长度已等于该幕音频时长）
        if len(scene_clips) == 1:
            vconcat = scene_clips[0]
        else:
            vconcat = vdir / "video-all.mp4"
            _concat_video(scene_clips, vconcat)
        final = outdir / "final.mp4"
        # 一次 mux：音频开头留 150ms，避免第一个字被切掉
        mux(vconcat, full, final, audio_delay_ms=150)
        total_audio = probe_duration(full)
        actual = probe_duration(final)
        drift = actual - (total_audio + 0.150)
        print(f"[mux] 成片 {final}  {actual:.2f}s")
        print(f"       整篇音频 {total_audio:.2f}s + 延迟 0.15s = "
              f"{total_audio + 0.15:.2f}s，偏差 {drift:+.2f}s")
        if abs(drift) > 0.5:
            print(f"  [warn] 成片与音频偏差 {drift:+.2f}s（>0.5s）", file=sys.stderr)
        return final

    # ── 旧路径：逐幕把句子音频拼起来，配该幕的白板视频 ────────
    scene_clips = []
    for sc in sb["scenes"]:
        idx = sc["sceneIndex"]
        lo, hi = sc["sentenceRange"]
        vpath = vdir / f"scene-{idx:02d}-whiteboard.mp4"
        if not vpath.exists():
            print(f"  [skip] 幕{idx} 无视频")
            continue
        # 该幕的音频：优先用幕级文件（按幕合成时存在，语流连续）；
        # 没有则回退到按句拼接（旧流程兼容）
        scene_mp3 = adir / f"scene-{idx:02d}.mp3"
        if scene_mp3.exists():
            a = scene_mp3
        else:
            parts = [adir / f"{i:03d}.mp3" for i in range(lo, hi + 1)]
            parts = [p for p in parts if p.exists()]
            if not parts:
                print(f"  [skip] 幕{idx} 无音频")
                continue
            if len(parts) == 1:
                a = parts[0]
            else:
                # ⚠️ 多句的幕必须走 _concat_audio，且输出 .wav（见该函数注释）
                a = adir / f"scene-{idx:02d}.wav"
                _concat_audio(parts, a)
        clip = vdir / f"scene-{idx:02d}-clip.mp4"
        # ⚠️ 音频延迟只在第一幕加：每幕都加 150ms 会累积
        #   （实测 4 幕 → 成片比音频长 0.6s，末尾出现静止画面）
        delay = 150 if not scene_clips else 0
        mux(vpath, a, clip, audio_delay_ms=delay)
        scene_clips.append(clip)

    if not scene_clips:
        raise RuntimeError("没有可合成的幕")

    final = outdir / "final.mp4"
    if len(scene_clips) == 1:
        final.write_bytes(scene_clips[0].read_bytes())
    else:
        _concat_video(scene_clips, final)

    # 复核：成片时长应该等于音频总长 + 一次性延迟
    total_audio = sum(s["durationSec"] for s in sb["scenes"])
    actual = probe_duration(final)
    drift = actual - (total_audio + 0.150)
    print(f"[mux] 成片 {final}  {actual:.2f}s")
    print(f"       音频总长 {total_audio:.2f}s + 延迟 0.15s = "
          f"{total_audio + 0.15:.2f}s，偏差 {drift:+.2f}s")
    if abs(drift) > 0.5:
        print(f"[warn] 音画时长偏差 {drift:+.2f}s 偏大，末尾可能有静止画面",
              file=sys.stderr)
    return final


def _concat_audio(parts: list[Path], out: Path) -> None:
    """
    拼接多段 mp3。

    用 concat demuxer + 重编码（不能 -c copy，mp3 的帧边界对不齐，
    拼接后时长会漂移，累积误差会让后面的幕音画错位）。

    ⚠️ **输出必须是 WAV，不能是 .mp3。**
    实测踩坑：原来这里写 `-c:a aac` 但输出文件名是 `.mp3`，
    产出的是「MPEG-4 AAC 封装在 .mp3 后缀里」的文件。
    单句的幕走不到这段（直接复用原 mp3），所以短片测不出来；
    一旦有幕包含多句（长文案必然触发），拼出来的 scene-XX.mp3
    就会和真 mp3 混进同一个 concat 列表，
    ffmpeg 报 `Invalid audio stream. Exactly one MP3 audio stream is required`。
    WAV 是 PCM，无编解码歧义。
    """
    import shutil
    import tempfile
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("拼接音频需要 ffmpeg")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                     encoding="utf-8") as f:
        for p in parts:
            f.write(f"file '{p.resolve().as_posix()}'\n")
        lst = Path(f.name)
    try:
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
               "-i", str(lst), "-c:a", "pcm_s16le", "-ar", "22050",
               "-ac", "1", str(out)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"音频拼接失败: {res.stderr[:300]}")
        if not out.exists() or out.stat().st_size == 0:
            raise RuntimeError(f"音频拼接产出空文件: {out}")
    finally:
        lst.unlink(missing_ok=True)


def _concat_video(parts: list[Path], out: Path) -> None:
    """拼接多段 mp4（用 ffmpeg concat demuxer）。"""
    import shutil
    import tempfile
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("拼接视频需要 ffmpeg")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                     encoding="utf-8") as f:
        for p in parts:
            f.write(f"file '{p.resolve().as_posix()}'\n")
        lst = Path(f.name)
    try:
        # ⚠️ 2026-12-12：分幕视频**现在带音轨**（逐幕配音），
        #    concat 时必须 `-map 0:v:0 -an` **只取视频轨** ——
        #    否则 video-all.mp4 会带一条音轨，mux 再叠 full.mp3 → 成片双音轨。
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
               "-i", str(lst), "-map", "0:v:0", "-an",
               "-c:v", "libx264", "-crf", "20",
               "-pix_fmt", "yuv420p", str(out)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"视频拼接失败: {res.stderr[:300]}")
    finally:
        lst.unlink(missing_ok=True)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="白板动画视频生成（文案 → 线稿 → 动画）")
    p.add_argument("stage", nargs="?", choices=["plan", "voice", "prompts", "images",
                                                "annotate", "review", "meta", "publish",
                                                "render", "mux", "cover", "all"])
    p.add_argument("--doctor", action="store_true",
                   help="离线安装冒烟自检（不花钱、不联网，检查字体/配置/依赖）")
    # ⚠️ cover 阶段**不需要**文案（卡片标题写在 cover_specs.json 里）
    #    → 这个组不能 required=True，否则 `wb.py cover` 会被 argparse 拦掉
    g = p.add_mutually_exclusive_group(required=False)
    g.add_argument("--text", help="口播文案")
    g.add_argument("--text-file", help="文案文件")
    p.add_argument("--work", default=str(_SKILL_WORK),
                   help=f"工作目录（默认技能目录内：{_SKILL_WORK}）")
    p.add_argument("--title", default="")
    p.add_argument("--ar", default="9:16", help="画面比例")
    p.add_argument("--chars-per-sec", type=float, default=4.5)
    p.add_argument("--mode", default="sentence",
                   choices=["sentence", "duration", "paragraph", "target", "final"],
                   help="分幕模式：sentence=每句一幕（短视频，推荐）；"
                        "duration=按时长聚合（长解说）；"
                        "paragraph=按空行分段聚合；"
                        "target=按目标幕数切（段落内再分）；"
                        "final=定稿模式（自动定幕数，不低于5幕，配 --panels 3）")
    p.add_argument("--skip-quality-gate", action="store_true",
                   help="跳过渲染前质量闸门（明知要手动画歪了/只想先看效果）")
    p.add_argument("--cover-specs", default=None,
                   help="竖版封面卡片规格 JSON（走 make_cover_cards.py）")
    p.add_argument("--cover-stage", default="all",
                   choices=["art", "compose", "all", "check"],
                   help="封面生成阶段")
    p.add_argument("--cover-style", default="xhs-sticker-cream")
    p.add_argument("--cover-canvas", default="3x4",
                   choices=["3x4", "6x7", "9x16"],
                   help="封面画布比例预设（3x4=1080×1440 视频号默认）")
    p.add_argument("--only-scenes", type=int, nargs="*", default=None,
                   help="只渲染/处理这些幕（幕号列表，1 基）。例：--only-scenes 27 28。"
                        "⚠️ 与 --target-scenes（目标**幕数**）不是一回事，别混用")
    p.add_argument("--target-scenes", type=int, default=0,
                   help="目标幕数（配合 --mode target）。例：--mode target "
                        "--target-scenes 9")
    p.add_argument("--scenes", default="",
                   help="agent 写的语义分幕定义（scenes.source.json）。"
                        "给了就完全按 agent 的分幕走（主路径）；"
                        "没给才退回自动切分（兜底档）")
    p.add_argument("--panels", type=int, default=3,
                   help="每幕几个画面。默认 3（配合默认的合并模式）"
                        "；1=单画面；2-3=多画面")
    p.add_argument("--variable-panels", action="store_true",
                   help="**允许每幕格数不同**（1~--panels）。"
                        "格数由 prompts.source.json 里每幕的 panels 数组决定。")
    p.add_argument("--no-merge-panels", action="store_true",
                   help="**关闭**合并模式：改为分开出图 + 拼贴（旧路径）。"
                        "⚠️ 默认是**合并模式**（同一幕 N 个画面合成 1 次提交，"
                        "token-plan 按提交次数计费 → 省 2/3 额度）；"
                        "2026-11-07 起默认，已出图实测通过（v6/v7）")
    p.add_argument("--merge-panels", action="store_true",
                   help="（已废弃，等价于默认行为）保留只为兼容旧命令")
    p.add_argument("--cell-borders", action="store_true",
                   help="合并模式：**开**格子边框（⚠️ 默认**关闭**）")
    p.add_argument("--border-gray", type=int, default=170,
                   help="格子边框灰度（0=黑 255=白）。⚠️ 170=浅灰细框，"
                        "原图可见分格，但渲染器也会当墨迹画出框线；"
                        "225 以上则渲染时完全不可见")
    p.add_argument("--layout", default="auto",
                   choices=["auto", "vertical", "grid", "row"],
                   help="多画面拼贴布局（auto=2个竖排/3个网格）")
    p.add_argument("--max-elements", type=int, default=4)
    # 🔴 2026-12-11 用户定：**笔尖手是固定标配，不允许关闭。**
    #    --bare-tip 开关已彻底删除（vendor + wb.py 都没有了）。
    #    传了会直接报错退出 —— 不给「渲染出一版没手的片」留任何口子。
    p.add_argument("--hand-height", type=int, default=300,
                   help="笔尖手素材的目标高度像素（上游默认 493 偏大，"
                        "会挡住画面主体；实测 300 最平衡：手部完整可见、"
                        "不遮挡要画的内容。0 = 用上游默认 493）")
    p.add_argument("--reuse-panels", action="store_true",
                   help="跳过出图，只用已有子图重新拼贴"
                        "（改布局/加粗笔触时用，省 token-plan 额度）")
    p.add_argument("--use-baoyu", action="store_true",
                   help="用 baoyu-image-gen 出图（走 token-plan，"
                        "不改 baoyu 源码，只换 base_url/key）")
    p.add_argument("--review-min-score", type=float, default=0.6,
                   help="画面审核的合格线（低于此分记 warning）")
    p.add_argument("--no-meta", action="store_true",
                   help="跳过标题/概要/标签/封面生成")
    p.add_argument("--final", action="store_true",
                   help="定稿快捷方式：--mode final --panels 3"
                        "（定调：B 方案，不低于 5 幕）")
    p.add_argument("--publish", action="store_true",
                   help="最后生成 4 平台发布信息 + 落到产物目录")
    p.add_argument("--ink-path", default="grid", choices=["grid", "skeleton"])
    p.add_argument("--color-fill", default="contour-wipe",
                   choices=["contour-wipe", "brush"])
    p.add_argument("--cap-long-edge", type=int, default=1920,
                   help="输出长边像素上限（默认 1920 = 竖版 1080x1920）")
    p.add_argument("--tts-granularity",
                   choices=["paragraph", "scene", "sentence"],
                   default="paragraph",
                   help="配音粒度：paragraph=按段落（默认，段内语气连贯）"
                        "/ scene=按幕 / sentence=按句（旧行为）")
    p.add_argument("--tts-model", default=None)
    p.add_argument("--voice-id", default=None)
    p.add_argument("--image-model", default=None,
                   help="出图模型（默认走模型链：qwen-image-3.0-pro → wan2.7-image-pro）")
    p.add_argument("--style-template", default=None,
                   help="绘图风格模板 id（见 templates/styles.json）。"
                        "一个文案用一套，保证所有画面风格一致")
    p.add_argument("--list-styles", action="store_true",
                   help="列出所有风格模板")
    p.add_argument("--llm-model", default=None,
                   help="文案语义分析的 LLM（默认 config.token_plan.llm_model）")
    p.add_argument("--style-hint", default="",
                   help="额外的画面风格指引（传给提示词生成）")
    p.add_argument("--force", action="store_true", help="忽略缓存，重新生成")
    args = p.parse_args(argv)
    if args.doctor:
        import doctor  # noqa: PLC0415
        return doctor.main()
    if args.list_styles:
        sp = Path(__file__).resolve().parent.parent / "templates" / "styles.json"
        data = json.loads(sp.read_text(encoding="utf-8"))
        for t in data.get("templates", []):
            print(f"{t['id']:<32} {t.get('name', '')}  fit={','.join(t.get('fit', []))}")
        return 0
    if not args.stage:
        p.error("缺少 stage（或用 --doctor 做安装自检）")
    # ⚠️ 非 cover 阶段仍必须有文案（cover 阶段标题在 cover_specs.json 里）
    if args.stage != "cover" and not (args.text or args.text_file):
        p.error("one of the arguments --text --text-file is required")

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)

    # --final 快捷方式（B 方案 + 自动幕数 + 不低于 5 幕）
    if getattr(args, "final", False):
        args.mode = "final"
        if args.panels <= 1:
            args.panels = 3
        print("[final] 定稿模式：mode=final，panels=3，"
              "幕数按文案长度+语义段落自动决定（下限 5 幕）")

    try:
        # ── all：一条命令跑完全流程（含 plan + voice 前置）──
        # ⚠️ 之前 all 阶段要求先手动跑 plan + voice，
        # 流程就断成两截、容易漏步骤。改成自动前置。
        if args.stage == "all":
            stage_plan(args, work)
            stage_voice(args, work)

        if args.stage == "plan":
            stage_plan(args, work)
            return 0

        if args.stage == "voice":
            stage_voice(args, work)
            return 0

        # ⚠️ cover 阶段**独立于分镜**（卡片标题写在 cover_specs.json 里，
        #    不需要 storyboard/durations）→ 必须在这里提前分流，
        #    否则会卡在下面的「缺 storyboard.json」检查上。
        if args.stage == "cover":
            stage_cover(args, work)
            return 0

        # 后续阶段都需要分镜（有实测时长）
        sb_path = work / "storyboard.json"
        dur_path = work / "durations.json"
        if not sb_path.exists() or not dur_path.exists():
            raise RuntimeError(
                f"缺 {sb_path} 或 {dur_path}，先跑 plan + voice 阶段")
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
        dur = json.loads(dur_path.read_text(encoding="utf-8"))
        # 用实测时长重建分镜（关键：画面节奏跟人声对齐）
        # ⚠️ 必须传 target_scenes，否则用真实时长重算后幕数会变
        #    （估算时长和实测时长不同 → 分幕结果不同）
        target = getattr(args, "target_scenes", 0) or None
        # ⚠️ 幕数必须锁住：plan 阶段用估算时长算出 N 幕，
        #    voice 之后换成实测时长重算会漂移（估算 7 → 实测 6），
        #    agent 写的 prompts.source.json（按 7 幕写的）就全对不上了。
        #    所以优先用 plan 阶段存下来的 targetScenes。
        if not target and sb.get("targetScenes"):
            target = int(sb["targetScenes"])
        # ⚠️ **mode 必须从 storyboard.json 读**，不能从命令行读 ——
        #    实测踩过：跑 `wb.py publish` 时忘了带 --final，
        #    args.mode 回落成默认 "sentence"（21 句 → 21 幕），
        #    **把 plan 阶段算好的 7 幕分镜整个覆盖掉**，
        #    后面所有阶段（包括我写的 prompts.source.json）全部对不上。
        #    plan 阶段的 mode 是权威的，后续阶段一律沿用它。
        mode = sb.get("mode") or args.mode
        if mode != args.mode:
            print(f"[stage] 沿用 plan 阶段的分幕模式：{mode}"
                  f"（命令行给的 {args.mode} 已忽略）")
        # ⚠️ 2026-10-29：voice 阶段（按幕合成）已经把**真实幕时长**写进
        #    storyboard.json 了，这里**不再用 durations 重建**——
        #    重建会用句级时长重新分幕，幕边界漂移 → 已出的图全部对不上
        #    （实测：按字数估算 vs 按实测时长分幕，本次 12/12 边界一致，
        #     但这不是保证，换文案就可能不一致）。
        #    只有 storyboard 还是估算态（estimated=True）才重建。
        if sb.get("estimated"):
            # ⚠️ agent 的语义分幕必须一起带过去 —— 否则重建会退回
            #    自动切分 → 幕边界漂移 → agent 写的提示词全对不上。
            sb = build_storyboard(sb["sourceText"], dur["durations"],
                                  args.chars_per_sec, sb.get("title", ""),
                                  mode, target, sb.get("sceneSpecs"))
            sb_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        else:
            print("[stage] 沿用 voice 阶段的实测幕时长（不再重建分镜，"
                  "避免幕边界漂移）")

        if args.stage == "prompts":
            stage_prompts(args, work, sb)
        elif args.stage == "images":
            stage_images(args, work, sb)
        elif args.stage == "annotate":
            stage_annotate(args, work, sb)
        elif args.stage == "review":
            stage_review(args, work)
        elif args.stage == "meta":
            stage_meta(args, work)
        elif args.stage == "publish":
            stage_publish(args, work)
        elif args.stage == "render":
            stage_render(args, work, sb)
        elif args.stage == "mux":
            stage_mux(args, work, sb)
        elif args.stage == "cover":
            stage_cover(args, work)
        elif args.stage == "all":
            stage_prompts(args, work, sb)
            stage_images(args, work, sb)
            stage_annotate(args, work, sb)
            # ⚠️ 审核放在渲染**之前**：画面不准确就别浪费时间渲染。
            stage_review(args, work)
            stage_render(args, work, sb)
            stage_mux(args, work, sb)
            if not getattr(args, "no_meta", False):
                stage_meta(args, work)
            if getattr(args, "publish", False):
                stage_publish(args, work)
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"\n[err] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
