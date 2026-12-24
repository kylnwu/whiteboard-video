#!/usr/bin/env python3
"""
whiteboard-video — 音频对齐器（通用版）

**要解决的问题**：TTS 按段落提交（保住整段文案的语气连续性），
但画面是按幕切换的 → 必须知道「每一幕在音频里的起止时刻」。

**设计原则：完全不依赖具体文案**。下面这些量都是运行时算出来的，
没有任何硬编码：段落数（1 ~ N）、句数、幕数、每段的句子分布、
每段的字数与实际时长、段落边界与幕边界的重合情况（0 个 / 部分 / 全部）。

**为什么不能靠 ASR**（实测 2026-10-29，三条路径全灭，见 scripts/asr_probe.py）：
  - `file://` + paraformer-v2/v1/8k-v2 → `ModelNotFound`（账号无权限）
  - `file://` + fun-asr-realtime → 要 16k 采样率，转完仍 0 句
  - 流式喂帧 → 0 句且无报错
  - cosyvoice 流式协议里 `sentence.index` 恒为 0、`words` 恒空 → 无句级时间戳
→ **时间轴只能从音频本身反推。**

**方法**：
  1. **静音检测**（ffmpeg silencedetect）→ 候选切点
  2. **段落末 = 精确锚点**（零误差）：段落是独立音频文件，
     在 WAV 域拼接时能拿到每个段落的**样本级**起止时刻。
     ⚠️ 段落末恰好也是幕末的比例很高 —— `storyboard._split_to_target`
     里「段落是硬边界（不跨段落合并）」是算法保证的，不是巧合。
  3. **全局动态规划**：把所有幕边界**一起**排（保证单调递增），
     锚点作为**硬约束**强制落在精确时刻上。

⚠️ **为什么必须全局 DP 而不是分段独立**：
   一个幕可能**跨越段落边界**（段落末落在幕内部）。此时该幕的结束
   时刻在**下一个**段落里 —— 分段独立做 DP 会把边界限制在本段落
   的时间区间内，真正的结束点被排除 → 选到区间边缘 → 错。
   全局 DP 用「边界序号严格递增」这个约束，从根上避免这个问题。

**已知天花板（诚实说明）**：
   对照实验 —— 幕边界匹配到的静音中位 0.336s，非幕边界 0.316s，
   **静音时长区分不了「句号」和「逗号」**。所以 DP 本质是「按比例猜」，
   误差中位约 0.4s、最差约 1.3s。这是「没有强制对齐」的物理天花板，
   与按幕/按段落/整篇无关。
   → 当前（无字幕、画面是逐步揭示动画）无感；将来若加字幕会露馅。

**降级**：候选静音点不足时，退化为「全局按字数比例分配」（**保证单调**）
并**明确告警**，绝不静默产出错乱结果。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# ── 默认参数 ──────────────────────────────────────────────────
MIN_SILENCE = 0.12     # 最短静音（秒），低于此不算候选切点
NOISE_DB = -35         # 静音判定阈值（dB）


def find_ffmpeg() -> str | None:
    """找 ffmpeg：PATH → 环境变量 → skill 内 vendor/。"""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    env = os.environ.get("WHITEBOARD_FFMPEG_DIR", "").strip()
    if env:
        cand = Path(env).expanduser()
        for name in ("ffmpeg", "ffmpeg.exe"):
            p = cand / name
            if p.exists():
                return str(p)
    root = Path(__file__).resolve().parent.parent
    for name in ("ffmpeg", "ffmpeg.exe"):
        p = root / "vendor" / "ffmpeg" / "windows" / "bin" / name
        if p.exists():
            return str(p)
    return None


def probe_duration(path: Path) -> float:
    """测时长（秒）。优先 ffprobe，退回 ffmpeg。"""
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        res = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True)
        try:
            v = float(res.stdout.strip())
            if v > 0:
                return v
        except ValueError:
            pass
    ff = find_ffmpeg()
    if ff:
        res = subprocess.run(
            [ff, "-hide_banner", "-i", str(path), "-f", "null", "-"],
            capture_output=True, text=True)
        m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", res.stderr)
        if m:
            h, mi, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
            return h * 3600 + mi * 60 + s
    raise RuntimeError(f"测不出时长: {path}")


def detect_silences(audio: Path,
                    min_sil: float = MIN_SILENCE,
                    noise_db: int = NOISE_DB) -> list[tuple[float, float]]:
    """检测静音段 → [(start, end), ...]（秒）。"""
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("找不到 ffmpeg，无法做静音检测")
    res = subprocess.run(
        [ff, "-hide_banner", "-i", str(audio), "-af",
         f"silencedetect=noise={noise_db}dB:d={min_sil}", "-f", "null", "-"],
        capture_output=True, text=True)
    out: list[tuple[float, float]] = []
    for m in re.finditer(
            r"silence_start: ([\d.]+)\s*\n?.*?silence_end: ([\d.]+)", res.stderr):
        out.append((float(m.group(1)), float(m.group(2))))
    return out


def _dp_range(targets: list[float],
              pool: list[tuple[float, float]]) -> list[tuple[float, float]] | None:
    """
    在 pool 里给每个 target 选一个严格递增的候选点，最小化总偏差。

    pool: [(时刻, 静音时长), ...]（已按时刻升序）
    返回与 targets 等长的 [(时刻, 静音时长), ...]；不可行返回 None。
    """
    if not targets:
        return []
    # pool 元素可能是 (时刻, 时长) 或 (时刻, 时长, is_anchor) —— 只取前两个
    cand = [(p[0], p[1]) for p in sorted(pool, key=lambda x: x[0])]
    mids = [p[0] for p in cand]
    K, N = len(targets), len(mids)
    if N < K:
        return None
    INF = float("inf")
    dp = [[INF] * N for _ in range(K)]
    bk = [[-1] * N for _ in range(K)]
    for j in range(N):
        dp[0][j] = abs(mids[j] - targets[0])
    for i in range(1, K):
        for j in range(i + 1, N):
            best, bj = INF, -1
            for k in range(i - 1, j):
                if dp[i - 1][k] < INF:
                    c = dp[i - 1][k] + abs(mids[j] - targets[i])
                    if c < best:
                        best, bj = c, k
            dp[i][j] = best
            bk[i][j] = bj
    last = min(range(K - 1, N), key=lambda j: dp[K - 1][j])
    if dp[K - 1][last] == INF:
        return None
    path = [last]
    for i in range(K - 1, 0, -1):
        path.append(bk[i][path[-1]])
    path.reverse()
    return [cand[j] for j in path]


def align_scenes(
    audio: Path,
    sentences: list[str],
    scenes: list[dict],
    para_bounds: list[int],
    para_spans: list[tuple[float, float]] | None = None,
    para_durations: list[float] | None = None,
    total_duration: float | None = None,
    sentence_spans: list[tuple[float, float]] | None = None,
    scene_bound_times: list[float] | None = None,
    min_sil: float = MIN_SILENCE,
    noise_db: int = NOISE_DB,
) -> dict:
    """
    对齐每个幕在音频中的起止时刻。

    参数
      audio           : 拼接后的整篇音频
      sentences       : 全文句子列表（与 scenes 的 sentenceRange 同口径）
      scenes          : 分镜（每项需有 sentenceRange）
      para_bounds     : 每个段落结束时的**句序号**（1-based，闭区间）
      para_spans      : 每个段落在整篇音频里的 (start, end) 精确时刻。
                        ⚠️ **优先用这个**：来自 WAV 域拼接的样本级边界，
                        没有 mp3 padding 累积误差。
                        没有就给 para_durations（退化为累加，有微小漂移）。
      para_durations  : 每个段落的实测时长（秒），para_spans 的退路
      total_duration  : 整篇音频总时长（默认实测）
      sentence_spans  : 每句的**实测** (start, end) 时刻（来自
                        sentence_timeline.py）。
                        ⚠️ **强烈建议传**：不传的话目标时刻是按字数比例
                        猜的（实测偏差可达 3.7 秒/幕 → 幕时长全错）。
      scene_bound_times: 每幕末的**目标时刻**（秒，长度 = 幕数）。
                        ⚠️ **最优先**：直接给定每幕边界应该落在哪一秒，
                        DP 只负责把边界吸附到附近的静音点上。
                        分幕本来就是算出来的（子句级 DP 零违规解），
                        不该再让 alignment 自己猜。

    返回
      {"scenes":[{sceneIndex,start,end,durationSec,method,error}, ...],
       "anchors": [...], "candidates": N, "totalDuration": x, "warnings": [...]}
    """
    warnings: list[str] = []
    total = total_duration if total_duration is not None else probe_duration(audio)
    weights = [len(s) for s in sentences]
    tot_w = sum(weights) or 1

    # ── 0. 参数自检（防止口径不一致时静默出错）───────────────
    n_span = len(para_spans) if para_spans else len(para_durations or [])
    if n_span and len(para_bounds) != n_span:
        warnings.append(
            f"[align] para_bounds({len(para_bounds)}) 与段落时长列表"
            f"({n_span}) 长度不一致")
    if para_bounds and para_bounds[-1] != len(sentences):
        warnings.append(
            f"[align] 段落末句号 {para_bounds[-1]} != 总句数 {len(sentences)}，"
            f"段落切分与句子切分口径可能不一致")

    # ── 1. 静音候选点 ──────────────────────────────────────
    sils = detect_silences(audio, min_sil, noise_db)
    pool: list[tuple[float, float, bool]] = sorted(
        ((s + e) / 2.0, e - s, False) for s, e in sils)
    if not pool:
        warnings.append(
            f"⚠️ 整篇音频没检测到任何静音段（>={min_sil}s）→ "
            f"全部幕边界退化为按字数比例分配")

    # ── 2. 锚点：段落末的精确时刻 ──────────────────────────
    if para_spans:
        spans = [tuple(x) for x in para_spans]
    elif para_durations:
        spans = []
        acc = 0.0
        for d in para_durations:
            spans.append((acc, acc + d))
            acc += d
    else:
        spans = []
    anchors_at: dict[int, float] = {}     # 句序号 → 精确时刻
    for b, sp in zip(para_bounds, spans):
        anchors_at[b] = sp[1]

    # 幕边界（句序号）：第 i 幕的最后一句
    scene_bounds = [sc["sentenceRange"][1] for sc in scenes]
    # 只有「段落末恰好是幕末」才是硬锚点
    hard_anchor = {b: anchors_at[b] for b in scene_bounds if b in anchors_at}

    # 把锚点时刻也塞进候选池（标记 is_anchor）
    for _b, t in hard_anchor.items():
        pool.append((t, 0.0, True))
    pool.sort(key=lambda x: (x[0], not x[2]))
    mids = [p[0] for p in pool]
    is_anchor = [p[2] for p in pool]

    # ── 3. 目标函数：段内字数比例 ────────────────────────────
    # ⚠️ **不能用「全局字数比例」**。实测踩过：全局比例假设「整篇每秒
    #   字数恒定」，但各段语速不同（实测段落2 = 6.13 字/秒、
    #   段落5 = 5.72 字/秒），短幕的结束时刻被系统性拉早最多 11 秒
    #   （82 字的幕被算成 13.4 秒，实际占 15.6 秒）—— 音画全错。
    #   段内比例才对：段落是独立合成的音频，段内语速稳定。
    #   交叉验证：段内比例算出幕2 结束于 24.5 秒，
    #   按句实测（28.499s × 整篇语速因子 0.868）= 24.74 秒 ✓ 吻合。
    def _target_of(bound: int) -> float:
        """某个幕边界（句序号）的目标时刻。

        ⚠️ 2026-12-08：优先用**实测**句末时刻（sentence_spans）。
        原来只用「段内字数比例」猜，实测偏差最大 3.7 秒/幕
        → 分幕时长全错（该 23.6 秒的幕算成 27.4 秒）。
        """
        if bound in hard_anchor:
            return hard_anchor[bound]
        if sentence_spans and 1 <= bound <= len(sentence_spans):
            return sentence_spans[bound - 1][1]
        pi = 0
        for i, pb in enumerate(para_bounds):
            if pb >= bound:
                pi = i
                break
        if pi >= len(spans):
            return total
        w_lo = 0 if pi == 0 else para_bounds[pi - 1]
        w_hi = para_bounds[pi]
        seg_total = sum(weights[w_lo:w_hi]) or 1
        # ⚠️ bound 是 1-based 句序号，结束时刻应**含句 bound 本身**
        #    → 切片 [w_lo:bound]，不是 [w_lo:bound-1]（少算一句，
        #    会把 82 字的幕算成 20 字 → 结束时刻提前 11 秒）
        done = sum(weights[w_lo:bound])
        s0, s1 = spans[pi]
        return s0 + (s1 - s0) * (done / seg_total)

    if scene_bound_times and len(scene_bound_times) == len(scene_bounds):
        targets = [float(t) for t in scene_bound_times]
    else:
        targets = [_target_of(b) for b in scene_bounds]

    # ── 4. 按「锚点」切区段，区段内 DP ──────────────────────
    # ⚠️ **锚点必须绑定到它自己的边界，不能当候选点自由分配**。
    #   早期版本把锚点塞进候选池让 DP 自己挑，结果 DP 把「段落2 末」
    #   这个锚点分配给了**幕3**（而它本该属于幕4）—— 音画错 19 秒。
    #   现在：锚点边界的时间直接固定，DP 只在锚点之间排。
    #   这样既保证全局单调，又保证锚点不被挪用。
    K = len(scene_bounds)
    at: dict[int, float] = {}
    method: dict[int, str] = {}
    dev: dict[int, float] = {}

    anchor_idx_pos = [i for i, b in enumerate(scene_bounds) if b in hard_anchor]
    # 区段：[起边界下标, 止边界下标]（两端若为锚点则固定）
    seg_start = 0
    seg_bounds = []
    for ap in anchor_idx_pos:
        seg_bounds.append((seg_start, ap))
        seg_start = ap
    seg_bounds.append((seg_start, K - 1))

    for (i0, i1) in seg_bounds:
        lo_t = hard_anchor[scene_bounds[i0]] if i0 in anchor_idx_pos else 0.0
        hi_t = (hard_anchor[scene_bounds[i1]]
                if i1 in anchor_idx_pos else total)
        # 区段内部的非锚点边界
        inner = [i for i in range(i0 + 1, i1)
                 if scene_bounds[i] not in hard_anchor]
        # 两端锚点：直接固定
        if i0 in anchor_idx_pos:
            b = scene_bounds[i0]
            at[b] = hard_anchor[b]
            method[b] = "anchor"
            dev[b] = 0.0
        if i1 in anchor_idx_pos:
            b = scene_bounds[i1]
            at[b] = hard_anchor[b]
            method[b] = "anchor"
            dev[b] = 0.0
        if not inner:
            continue
        # 区段内的目标（单调递增）
        tg = [targets[i] for i in inner]
        # 候选池：限制在 (lo_t, hi_t) 内（端点锚点本身不作为候选）
        cand = [p for p in pool if lo_t < p[0] < hi_t]
        picked = _dp_range(tg, cand)
        if picked is None:
            warnings.append(
                f"幕{inner[0]+1}-{inner[-1]+1} 区间内静音候选不足"
                f"（{len(cand)} 个）→ 退化为按字数比例分配")
            for i, t in zip(inner, tg):
                at[scene_bounds[i]] = t
                method[scene_bounds[i]] = "fallback"
                dev[scene_bounds[i]] = 0.0
        else:
            for i, t, (ct, _sil) in zip(inner, tg, picked):
                at[scene_bounds[i]] = ct
                method[scene_bounds[i]] = "dp"
                dev[scene_bounds[i]] = ct - t

    # 兜底：没定位到的边界用目标值（保持单调）
    for b, t in zip(scene_bounds, targets):
        if b not in at:
            at[b] = t
            method[b] = "fallback"
            dev[b] = 0.0

    # ── 5. 每幕的起止 ──────────────────────────────────────
    out_scenes = []
    prev_end = 0.0
    for sc in scenes:
        lo, hi = sc["sentenceRange"]
        end = at.get(hi, total)
        start = prev_end
        dur = max(0.0, end - start)
        out_scenes.append({
            "sceneIndex": sc["sceneIndex"],
            "start": round(start, 3),
            "end": round(end, 3),
            "durationSec": round(dur, 3),
            "method": method.get(hi, "fallback"),
            "error": round(abs(dev.get(hi, 0.0)), 3),
        })
        prev_end = end

    # 末幕补齐到音频总长（避免尾部丢内容）
    if out_scenes:
        gap = total - out_scenes[-1]["end"]
        if abs(gap) > 0.05:
            out_scenes[-1]["end"] = round(total, 3)
            out_scenes[-1]["durationSec"] = round(
                out_scenes[-1]["end"] - out_scenes[-1]["start"], 3)
            if gap > 0.05:
                warnings.append(f"末幕补了 {gap:.2f}s（对齐没覆盖到音频结尾）")

    # ── 6. 自检报告 ────────────────────────────────────────
    errs = [s["error"] for s in out_scenes if s["method"] != "anchor"]
    if errs:
        es = sorted(errs)
        warnings.append(
            f"非锚点边界 {len(errs)} 个：偏差中位 {es[len(es) // 2]:.2f}s "
            f"最大 {max(errs):.2f}s")
        for s in out_scenes:
            if s["error"] > 1.0:
                warnings.append(
                    f"幕{s['sceneIndex']} 边界偏差 {s['error']:.2f}s"
                    f"（>1s，视觉可察觉）")
    # 单调性自检（bug 探测器）
    for i in range(1, len(out_scenes)):
        if out_scenes[i]["end"] < out_scenes[i - 1]["end"] - 1e-6:
            warnings.append(
                f"❌ 幕{out_scenes[i]['sceneIndex']} 结束时刻"
                f"({out_scenes[i]['end']}) 早于上一幕"
                f"({out_scenes[i-1]['end']}) → 时间轴非单调，这是 bug")

    return {
        "scenes": out_scenes,
        "anchors": [round(sp[1], 3) for sp in spans],
        "paraBounds": para_bounds,
        "candidates": len(pool),
        "totalDuration": round(total, 3),
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI：python scripts/audio_align.py --audio full.mp3 --work <dir>"""
    import argparse
    ap = argparse.ArgumentParser(description="音频对齐器")
    ap.add_argument("--audio", required=True)
    ap.add_argument("--work", required=True, help="work 目录（含 storyboard.json）")
    ap.add_argument("--out", default=None, help="对齐结果输出 json")
    ap.add_argument("--min-sil", type=float, default=MIN_SILENCE)
    ap.add_argument("--noise-db", type=int, default=NOISE_DB)
    args = ap.parse_args(argv)

    work = Path(args.work)
    sb = json.loads((work / "storyboard.json").read_text(encoding="utf-8"))
    dm = json.loads((work / "durations.json").read_text(encoding="utf-8"))
    para_bounds = dm.get("paraBounds") or []
    if not para_bounds:
        print("[err] durations.json 里没有 paraBounds，"
              "说明 voice 阶段不是按段落合成的")
        return 1

    res = align_scenes(Path(args.audio), dm["sentences"], sb["scenes"],
                       para_bounds,
                       para_spans=dm.get("paraSpans"),
                       para_durations=dm.get("paraDurations"),
                       min_sil=args.min_sil, noise_db=args.noise_db)
    out = Path(args.out) if args.out else work / "alignment.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(f"[align] {len(res['scenes'])} 幕，候选切点 {res['candidates']} 个")
    for s in res["scenes"]:
        print(f"  幕{s['sceneIndex']:>2} [{s['start']:7.2f} - {s['end']:7.2f}] "
              f"{s['durationSec']:6.2f}s  {s['method']:8s} 偏差 {s['error']:.2f}s")
    for w in res["warnings"]:
        print(f"  [warn] {w}")
    print(f"[align] 已写 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
