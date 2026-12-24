#!/usr/bin/env python3
"""
whiteboard-video — 文案元信息生成（标题 / 概要 / 标签 / 封面）

**为什么要有这个脚本**：标题、概要、标签、封面这四样东西，
如果让 agent 现场拍脑袋，每次都不一样，而且长度/格式经常不合格
（标题超 16 字、标签忘了加 #、概要写成 200 字）。
脚本化 = 长度硬校验 + 格式硬校验 + 不合格就重试。

**产出**（写到 `work/meta.json`）：
```json
{
  "title":    "直做三道坎，一个人也能跑市场",   ← ≤16 字
  "summary":  "做直销做大市场必须自己迈过三道坎……",  ← 30-50 字
  "tags":     "#直销 #个人创业 #团队管理 #一人公司 #白板动画",
  ⚠️ **不再有 cover_scene**（用某一幕画面当封面这条路已彻底删除）。
  封面一律走 make_cover_cards.py 的卡片路线：
  3:4 + 不规则虚线边框 + 四角贴图 + 中间大号字体标题。
}
```

═══════════════════════════════════════════════════════════════
⚠️ **谁来做创意：AGENT（hermes-agent），不是 LLM API**
═══════════════════════════════════════════════════════════════
2026-10-27 用户明确要求：提示词/文案类内容由 agent 生成。

所以**主用法是 `--from-json`**：
  1. agent 写 `work/meta.source.json`：
     `{"title": "...", "summary": "...", "tags": "#a #b #c #d #e",
       }`
  2. `python scripts/meta.py --from-json <file> --work work/demo`
  3. 脚本校验长度/格式 → 不合格就报具体问题 → agent 改 → 重跑

LLM 模式只作为兜底。

**封面怎么选**：让 LLM 从所有幕里挑**最能代表整条文案主旨**的那一幕，
再从那一幕的图里取一份**竖版**封面（如果那一幕是多画面拼贴，
就选拼贴后的大图，或单独抽一个 panel 放大）。
不重新出图（省 token-plan 额度），只用已有的图。

用法：
  python scripts/meta.py --text-file script.txt --work work/demo
  python scripts/meta.py --text-file script.txt --work work/demo --no-cover
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from gen_prompts import call_llm, parse_json_array  # noqa: E402

# 长度硬约束
TITLE_MAX = 16
SUMMARY_MIN = 30
SUMMARY_MAX = 50
TAGS_COUNT = 5

# ── 4 平台发布规范（简介字数 / 标签数 / 风格）──
#
# 各平台的字数/标签数/风格限制。校验用。
# ⚠️ 标签数是**用户拍板**的（2026-11-27）：
#    「标签也需要至少5个，抖音5个，视频号、小红书大于5个」
#    → 视频号从「0-5 个」改成「6-8 个」（原来是 0-5，很少人写满）
PLATFORM_SPEC: dict[str, dict] = {
    "抖音":   {"intro_max": 80,  "tags_min": 5, "tags_max": 5,  "emoji": "1-2"},
    "视频号": {"intro_max": 100, "tags_min": 6, "tags_max": 8,  "emoji": "0-1"},
    "小红书": {"intro_max": 500, "tags_min": 6, "tags_max": 10, "emoji": "3-5"},
    # ⚠️ 朋友圈不是「一段话」，是**最多 6 行、每行最多 18 字**（含标点）。
    #    明确要求。原 spec 是 intro_max=800（长段落），
    #    生成的 txt 是一大坨，朋友圈实际发不出去。
    "朋友圈": {"intro_max": 800, "tags_min": 0, "tags_max": 0, "emoji": "0",
              "lines_max": 6, "line_max": 18},
}
PLATFORM_ORDER = ["抖音", "视频号", "小红书", "朋友圈"]

# ── 合规禁用词（违反会被限流/封号，脚本直接拦截）──
# 违反会被平台限流/封号，硬拦。
# ⚠️ 2026-11-27：词表搬到 compliance.py（**单一真实来源**）
#   之前这里和 cover_title.py 各有一份 → 必然漂移
#   （实测 cover_title.py 漂移出裸词「第一」→ 「第一次」被误判）
#   本模块保留这两个名字是为了兼容外部 import（make_cover_cards.py 等）
from compliance import (  # noqa: E402
    ABSOLUTE_PATTERNS,
    COMPLIANCE_BANNED,
    COVER_EXTRA_BANNED,
    check_banned,
)


def validate_platforms(data: dict, source_text: str = "") -> list[str]:
    """
    校验 4 平台发布信息（字数 / 标签数 / 合规 / **钩子 / 剧透**）。

    ⚠ 简介的**剧透/悬念**脚本不判（语义判断，见 sop-enforcement S5）：
       agent 按 `publish_copy.agent_guide()` 的 **4 问自查清单**把控。
       `source_text` 目前只作为机械校验的上下文，不做照抄比对。
    """
    problems: list[str] = []
    titles = data.get("titles") or []
    if not isinstance(titles, list) or len(titles) != 3:
        problems.append(f"titles 要 3 个候选，实际 {len(titles) if isinstance(titles, list) else '无'}")
    else:
        for i, t in enumerate(titles, 1):
            n = len(str(t).strip())
            if n > 30:
                problems.append(f"标题{i} {n} 字，超过 30 上限：{t}")
            if not str(t).strip():
                problems.append(f"标题{i} 为空")

    plats = data.get("platforms") or {}
    if not isinstance(plats, dict):
        problems.append("platforms 必须是对象")
        return problems

    for name in PLATFORM_ORDER:
        if name not in plats:
            problems.append(f"缺「{name}」的内容")
            continue
        c = plats[name] or {}
        intro = str(c.get("intro", "")).strip()
        tags = c.get("tags") or []
        if not isinstance(tags, list):
            problems.append(f"{name} 的 tags 必须是数组")
            tags = []
        spec = PLATFORM_SPEC[name]
        if not intro:
            problems.append(f"{name} 简介为空")
        elif len(intro) > spec["intro_max"]:
            problems.append(
                f"{name} 简介 {len(intro)} 字，超过 {spec['intro_max']} 上限")
        # 朋友圈：**最多 6 行、每行最多 18 字**（含标点，要求）
        if "lines_max" in spec:
            plines = [ln for ln in intro.splitlines() if ln.strip()]
            if len(plines) > spec["lines_max"]:
                problems.append(
                    f"{name} 简介 {len(plines)} 行，超过 {spec['lines_max']} 行上限")
            for _i, ln in enumerate(plines, 1):
                if len(ln.strip()) > spec["line_max"]:
                    problems.append(
                        f"{name} 简介第 {_i} 行 {len(ln.strip())} 字，"
                        f"超过每行 {spec['line_max']} 字上限：{ln.strip()[:24]}…")
        if not (spec["tags_min"] <= len(tags) <= spec["tags_max"]):
            problems.append(
                f"{name} 标签 {len(tags)} 个，应为 "
                f"{spec['tags_min']}-{spec['tags_max']} 个")
        for t in tags:
            if not str(t).strip():
                problems.append(f"{name} 有空标签")
        # 合规检查（标题 + 简介 + 标签）
        blob = intro + " " + " ".join(str(t) for t in tags)
        blob += " " + " ".join(str(t) for t in titles)
        problems += check_banned(blob, name)

        # ⚠️ 简介的**语义质量**（剧透/钩子）**脚本不判** ——
        #    「是否剧透」是语义判断，词表和字符相似度都会错
        #    （实测：换一篇文案，相似度方案 13 条用例错 3 条）。
        #    → 由 agent 按 `publish_copy.agent_guide()` 的 **4 问自查清单**把控。
        #    脚本只做机械校验（字数/行数/标签数/格式/合规）+ 结构检查（列清单）。
        try:
            from publish_copy import check_intro  # noqa: PLC0415
            hints: list[str] = []
            problems += check_intro(name, intro, source_text, hints)
            for h in hints:
                print(f"  [hint] {h}", file=sys.stderr)
        except ImportError:
            pass
    return problems

META_SPEC = """\
你是短视频的标题/摘要/标签编辑。根据给的口播文案，输出 JSON。

要求：
1. title：≤{title_max} 个**汉字**（不含标点也算字数，要留余量，
   建议 12-15 字）。必须归纳整条文案的主旨，并且有钩子/抓手/吸睛感
   —— 让人想点开。可以用反差、数字、提问、悬念，但**不能编造**
   文案里没有的信息。
2. summary：{summary_min}-{summary_max} 个汉字的一句话概要，
   说清楚这条视频讲什么、观众能得到什么。不要用 emoji。
3. tags：{tags_count} 个高度适配的热门标签，每个以 # 开头，
   单个标签 2-8 字，不要空格。输出成**一个字符串**，标签之间用空格隔开。
   要覆盖：主题领域 + 人群 + 场景/收益方向。

只输出 JSON，不要解释文字：
{{"title": "...", "summary": "...", "tags": "#a #b #c #d #e"}}
"""

COVER_SPEC = """\
你在给一条白板手绘短视频选封面。

下面是这条视频每一幕的**画面内容**（按出现顺序）和文案主旨。
请挑出**最能代表整条文案主旨**的那一幕做封面（最能概括、隐喻最准、
视觉最抓人的那一幕）。

只输出 JSON：
{{"scene_index": <从 0 开始的幕序号>, "reason": "<为什么这一幕最适合, <=30字>"}}
"""


def _han_count(s: str) -> int:
    """汉字个数（不含标点/空格/英文）。"""
    return len(re.findall(r"[一-鿿]", s))


def validate_meta(m: dict) -> list[str]:
    problems: list[str] = []
    title = str(m.get("title", "")).strip()
    summary = str(m.get("summary", "")).strip()
    tags = str(m.get("tags", "")).strip()

    if not title:
        problems.append("缺 title")
    elif _han_count(title) > TITLE_MAX:
        problems.append(
            f"title {len(title)} 字，超过 {TITLE_MAX} 上限：{title}")

    if not summary:
        problems.append("缺 summary")
    else:
        n = _han_count(summary)
        if n < SUMMARY_MIN:
            problems.append(f"summary 只有 {n} 字，少于 {SUMMARY_MIN}：{summary}")
        elif n > SUMMARY_MAX:
            problems.append(f"summary {n} 字，超过 {SUMMARY_MAX}：{summary}")

    if not tags:
        problems.append("缺 tags")
    else:
        parts = tags.split()
        if len(parts) != TAGS_COUNT:
            problems.append(f"tags 有 {len(parts)} 个，应为 {TAGS_COUNT} 个：{tags}")
        for t in parts:
            if not t.startswith("#"):
                problems.append(f"标签 '{t}' 没有 # 前缀")
            if len(t) <= 1:
                problems.append(f"标签 '{t}' 太短")
    return problems


def normalize_tags(tags: str) -> str:
    """清洗标签：去掉误加的 # 号、统一成空格分隔。"""
    out = []
    for t in tags.split():
        t = t.strip().lstrip("#").strip()
        if t:
            out.append("#" + t)
    return " ".join(out)


def build_meta(text: str, model: str, retries: int = 3) -> dict:
    user = (f"口播文案：\n{text}\n\n"
            "请按要求输出 title / summary / tags。")
    spec = META_SPEC.format(title_max=TITLE_MAX,
                             summary_min=SUMMARY_MIN,
                             summary_max=SUMMARY_MAX,
                             tags_count=TAGS_COUNT)
    last = ""
    for i in range(1, retries + 1):
        import requests
        raw = call_llm(model, user, system_prompt=spec)
        try:
            data = json.loads(_extract_obj(raw))
        except Exception:  # noqa: BLE001
            last = "JSON 解析失败"
            continue
        data["tags"] = normalize_tags(str(data.get("tags", "")))
        problems = validate_meta(data)
        if not problems:
            return data
        last = "; ".join(problems)
        user = (f"口播文案：\n{text}\n\n"
                "上一个版本没通过校验，问题：\n" + last + "\n"
                "请修正后重新输出完整 JSON。")
    raise SystemExit(f"[err] 元信息生成失败（{retries} 轮）：{last}")


def _extract_obj(text: str) -> str:
    s = text.strip()
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"回复里没有 JSON 对象: {text[:200]}")
    return s[start:end + 1]



def _run_from_json(args, text: str) -> int:
    """主用法：agent 写 meta.source.json → 校验 → 落地 + 封面。"""
    src = Path(args.from_json)
    try:
        data = json.loads(src.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[err] 读不了 {src}: {e}", file=sys.stderr)
        return 1

    # 双格式兼容：
    #   · 有 platforms 键 → 4 平台格式（platform.source.json）
    #   · 没有           → 简单格式（title/summary/tags，meta.source.json）
    if "platforms" in data:
        problems = validate_platforms(data)
    else:
        data["tags"] = normalize_tags(str(data.get("tags", "")))
        problems = validate_meta(data)
    if problems:
        print(f"[err] 校验不通过，请修改 {src}：\n  - "
              + "\n  - ".join(problems), file=sys.stderr)
        return 1

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)

    if "platforms" in data:
        for i, t in enumerate(data.get("titles", []), 1):
            print(f"  标题{i}: {t}", file=sys.stderr)
        for name in PLATFORM_ORDER:
            c = (data.get("platforms") or {}).get(name)
            if c:
                tags = " ".join(f"#{str(t).lstrip('#')}" for t in c.get("tags", []))
                print(f"  {name}: {len(str(c.get('intro','')))} 字 / {tags}",
                      file=sys.stderr)
    else:
        print(f"  标题: {data['title']}", file=sys.stderr)
        print(f"  概要: {data['summary']}", file=sys.stderr)
        print(f"  标签: {data['tags']}", file=sys.stderr)

    # 🔴 2026-12-11 用户定：**封面不再用「某一幕画面」**。
    #    封面一律走 make_cover_cards.py 的卡片路线
    #    （3:4 + 不规则虚线边框 + 四角贴图 + 中间大号字体标题）。
    #    ⇒ meta 阶段只管标题/概要/标签。
    out = Path(args.out) if args.out else work / "meta.json"
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(f"[ok] 已写 {out}", file=sys.stderr)
    return 0


def _run_publish(args, text: str) -> int:
    """
    生成 4 平台发布信息 + 落到产物目录。

    流程：
      1. 读 agent 写的 `platform.source.json`（校验字数/标签数/合规）
      2. 准备产物目录（{YYYYMMDD}-{NNN}，同文案复用）
      3. 复制成片 + 生成「标题简介标签.txt」
    """
    from output_manager import (  # noqa: PLC0415
        PlatformContent, TitleResult, VideoMeta, _safe_filename,
        prepare_output_dir, publish_video, write_manifest, write_result_txt,
    )

    work = Path(args.work)
    src = work / "platform.source.json"
    if not src.exists():
        tpl = Path(__file__).resolve().parent.parent / "templates" / "platform.source.json"
        print(f"[publish] 缺 {src}。\n"
              f"          4 平台发布信息要由 agent 写，规范见 {tpl}", file=sys.stderr)
        return 1

    data = json.loads(src.read_text(encoding="utf-8-sig"))
    problems = validate_platforms(data, source_text=text)
    if problems:
        print(f"[err] 平台发布信息校验不通过，请修改 {src}：\n  - "
              + "\n  - ".join(problems), file=sys.stderr)
        print("\n[err] ⚠️ 简介的**剧透/吸引力**脚本不判（那是语义判断）。"
              "\n     写完请自己过这 4 问（agent 自查，不是脚本）："
              "\n       Q1 读完简介，读者能猜到视频结论吗？"
              "\n       Q2 简介里有直接列出视频的清单/要点吗？"
              "\n       Q3 简介里有出现视频的核心结论原句吗？"
              "\n       Q4 给的是「想点开看」的理由，还是「已经讲完」的满足感？",
              file=sys.stderr)
        return 1

    # 成片
    if not args.video:
        print("[err] --publish 需要 --video <成片路径>", file=sys.stderr)
        return 1
    video = Path(args.video)
    if not video.exists():
        print(f"[err] 找不到成片 {video}", file=sys.stderr)
        return 1

    # 产物目录（同一文案 → 复用）
    out_dir, reused = prepare_output_dir(work, text)
    print(f"[publish] {'复用' if reused else '新建'}产物目录 {out_dir}",
          file=sys.stderr)

    titles = [str(t).strip() for t in data.get("titles", [])][:3]
    platforms = {}
    for name, c in (data.get("platforms") or {}).items():
        platforms[name] = PlatformContent(
            intro=str(c.get("intro", "")),
            tags=[str(t).strip() for t in (c.get("tags") or [])])

    # ⭐ 成片用**标题**命名（
    #    「mp4文件的最终文件不要都叫video.mp4，要把"video"改成"标题.mp4"」）
    title_for_file = titles[0] if titles else "视频"
    mp4_name = f"{_safe_filename(title_for_file)}.mp4"
    dest = publish_video(video, out_dir, mp4_name)

    # 清掉目录里遗留的旧 mp4（比如上一版叫 video.mp4 的）
    for old_mp4 in out_dir.glob("*.mp4"):
        if old_mp4.name != dest.name:
            old_mp4.unlink()
            print(f"[publish] 清理旧成片 {old_mp4.name}", file=sys.stderr)

    # 视频元信息
    meta_path = work / "meta.json"
    duration = 0.0
    size = dest.stat().st_size
    try:
        import subprocess
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(dest)],
            capture_output=True, text=True, timeout=30)
        duration = float(r.stdout.strip() or 0)
    except Exception:  # noqa: BLE001
        pass

    # 幕数：**从实际渲染产物数**（最可靠），
    # 退路是 storyboard.json 的 sceneCount。
    scene_count = len(list((work / "video").glob("scene-*-whiteboard.mp4")))
    if not scene_count:
        sb_path = work / "storyboard.json"
        if sb_path.exists():
            sb = json.loads(sb_path.read_text(encoding="utf-8"))
            scene_count = int(sb.get("sceneCount", 0) or 0)

    # 每幕画面数：从 prompts.json / prompts.panels.json 读
    panels_per_scene = 0
    for pj_name in ("prompts.panels.json", "prompts.json"):
        pj = work / pj_name
        if not pj.exists():
            continue
        entries = json.loads(pj.read_text(encoding="utf-8")).get("entries", [])
        if entries and entries[0].get("panels"):
            panels_per_scene = len(entries[0]["panels"])
            break

    # 音色：从 voice 元信息读
    voice_prefix = voice_id = ""
    for vm_name in ("durations.json", "voice/meta.json", "voice/manifest.json"):
        vm = work / vm_name
        if vm.exists():
            try:
                vdata = json.loads(vm.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            voice_prefix = str(vdata.get("voice_prefix")
                               or vdata.get("voice") or "")
            voice_id = str(vdata.get("voice_id") or "")
            break
    if not voice_id:
        # 退路：全局配置
        try:
            cfg = json.loads((Path.home() / ".whiteboard-video" / "config.json")
                             .read_text(encoding="utf-8"))
            tts = cfg.get("tts") or cfg.get("cosyvoice") or {}
            voice_id = str(tts.get("voice_id") or "")
            voice_prefix = str(tts.get("voice_prefix") or voice_id.split("-")[-1])
        except (OSError, json.JSONDecodeError):
            pass

    video_meta = VideoMeta(
        file_path=str(dest),
        duration_sec=duration,
        size_bytes=size,
        resolution="1080x1920",
        fps=60,
        voice_prefix=voice_prefix,
        voice_id=voice_id,
        scene_count=scene_count,
        panels_per_scene=panels_per_scene,
        text_preview=text[:50],
    )
    txt_path = write_result_txt(dest, TitleResult(titles=titles,
                                                  platforms=platforms),
                                 video_meta)

    # 🔴 2026-12-11 用户定：publish **不再**生成 cover.png。
    #    封面卡片由 make_cover_cards.py 单独产出（cover_cards/card-*.png）。

    write_manifest(out_dir, text, extra={
        "titles": titles,
        "video": dest.name,
    })

    print(f"[publish] 成片 → {dest}", file=sys.stderr)
    print(f"[publish] 发布信息 → {txt_path}", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="生成标题/概要/标签/封面")
    p.add_argument("--from-json",
                   help="⭐ 主用法：agent 写好的 meta.source.json")
    p.add_argument("--publish", action="store_true",
                   help="生成 4 平台发布信息 txt（agent 写 platform.source.json）")
    p.add_argument("--video", help="成片路径（publish 模式必需）")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--text", help="口播文案")
    g.add_argument("--text-file", help="文案文件")
    p.add_argument("--work", required=True, help="工作目录")
    p.add_argument("--model", default="qwen3.6-flash")
    p.add_argument("--no-cover", action="store_true", help="不生成封面")
    p.add_argument("--out", help="输出 JSON（默认 work/meta.json）")
    args = p.parse_args(argv)

    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8-sig")
    else:
        text = args.text or ""

    if args.publish:
        return _run_publish(args, text)
    if args.from_json:
        return _run_from_json(args, text)

    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)

    print("[meta] 生成标题/概要/标签…", file=sys.stderr)
    meta = build_meta(text, args.model)
    print(f"  标题: {meta['title']}", file=sys.stderr)
    print(f"  概要: {meta['summary']}", file=sys.stderr)
    print(f"  标签: {meta['tags']}", file=sys.stderr)

    # 🔴 2026-12-11 用户定：不再自动挑一幕当封面。封面走卡片路线。
    out = Path(args.out) if args.out else work / "meta.json"
    out.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(f"[ok] 已写 {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
