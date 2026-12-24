#!/usr/bin/env python3
"""
whiteboard-video — 分幕画面审核（文案 vs 画面的时间轴对应检查）

**为什么要有这个脚本**：用户实测反馈「画面跟着文案走，但还是有少部分
画面和文案对应不太准确」。光靠 prompt 约束不够——
出图模型有随机性，同一句文案可能画出偏题的画面。

═══════════════════════════════════════════════════════════════
⚠️ **谁来看片：AGENT（hermes-agent），不是 LLM API**
═══════════════════════════════════════════════════════════════
2026-10-27 用户明确要求：内容判断由 agent 做。

所以本脚本**不调 LLM**，只干两件事：
  1. `--prepare` → 生成 `work/review.checklist.json`：
     每一幕的「文案 + 画面描述 + 时间轴位置」，附**实际的图路径**。
     agent 逐幕看图后填写 score / issues / suggestion。
  2. `--summarize` → 读 agent 填好的 checklist，校验 + 汇总成
     `work/review.json`（最低分、不合格幕清单）。

**流程**：
```bash
# 1) 脚本出清单
python scripts/review.py prepare --work work/demo
# 2) agent 看每一幕的图（vision_analyze），填写 checklist.json 的 score/issues
# 3) 脚本汇总
python scripts/review.py summarize --work work/demo --min-score 0.6
```

**这个脚本做什么**：出图之后、渲染之前，让 agent 拿着
「文案 + 该幕的画面描述 + 该幕在时间轴上的位置」做一次审片，
输出每幕的**匹配度评分**和**问题说明**。

═══════════════════════════════════════════════════════════════
⚠️ **审核标准：必须「实际表达」，不接受「意境接近」**
═══════════════════════════════════════════════════════════════
**硬要求**：「根据每一幕的文案生成的图片必须符合文案内容的意思，
不能是意境接近、抽象的接近就算符合，必须图片画面实际的表达符合文案的意思
才算符合。」

所以打分标准是**二元门槛 + 程度区分**：

| 分 | 判定 |
|---|---|
| 1.0 | 画面**直接画出**文案说的东西，姿态朝向全对 |
| 0.8 | 画对了主体，但姿态/朝向有细节含糊 |
| 0.6 | 画的是**相关的另一个东西**，需要观众自己脑补才连得上 → **这是「意境接近」，不及格线** |
| 0.4 | 画的是相关但完全不同的一件事 |
| 0.2 | 跟文案无关 |

⚠️ **0.6 分及以下 = 不合格**（默认 `--min-score 0.75`）。
「需要脑补才连得上」的画面一律判不合格。

**具体检查项**：
1. **字面对应** —— 画面里有没有**直接出现**文案说的那个东西/动作？
   文案说「拐杖」，画面里就得有拐杖（不能是「一根棍子」让人猜）。
   文案说「齿轮自己转」，画面里就得能看出是**自己**在转（没人在推）。
2. **姿态一致** —— 姿态/朝向跟文案里的关键动作一致？
   （「立得住」画成斜躺的石板，就是这里被抓到）
3. **时间轴合理** —— 这一幕该出现的东西，有没有跑到别的幕去？
4. **无提前剧透** —— 后面段落的画面不要提前出现在前面。
5. **无多余元素** —— 画面里不能有文案没提、且会误导理解的东西
   （比如文案说「一个人」，画面里画了三个人）。

**产出** `work/review.json`：
```json
{"scenes":[{"scene":1,"score":0.85,"verdict":"ok","issues":[]}],
 "min_score":0.6, "pass":true}
```

⚠️ **默认不阻断**：分数低于阈值只记为 warning 并写进报告，
由 agent 决定要不要重出那一幕。加 `--strict` 才在不合格时退出码非 0。

用法：
  python scripts/review.py prepare   --work work/demo
  python scripts/review.py summarize --work work/demo --min-score 0.6
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))


def load_scenes(work: Path) -> list[dict]:
    """读 storyboard.json + prompts.json，组装每幕的审片信息。"""
    sb_path = work / "storyboard.json"
    if not sb_path.exists():
        raise SystemExit(f"[err] 找不到 {sb_path}，先跑 plan")
    sb = json.loads(sb_path.read_text(encoding="utf-8"))

    prompts: list[dict] = []
    pj = work / "prompts.json"
    if pj.exists():
        prompts = json.loads(pj.read_text(encoding="utf-8")).get("entries", [])

    scenes = []
    t = 0.0
    for i, sc in enumerate(sb.get("scenes", [])):
        dur = float(sc.get("durationSec", 0) or 0)
        entry = prompts[i] if i < len(prompts) else {}
        desc = ""
        if entry:
            if entry.get("panels"):
                desc = " | ".join(
                    f"{p.get('posture','')} {p.get('subject','')}"
                    for p in entry["panels"])
            else:
                desc = (f"{entry.get('posture','')} {entry.get('subject','')}"
                        f" {entry.get('composition','')}")
        scenes.append({
            "index": i,
            "text": sc.get("text", ""),
            "duration": dur,
            "start": round(t, 1),
            "end": round(t + dur, 1),
            "image_desc": desc.strip(),
            "key_action": entry.get("key_action", ""),
        })
        t += dur
    return scenes




def _load_prompt_meta(work: Path) -> list[dict]:
    """从 prompts.json 取每幕的 key_action / intent / 画面描述。"""
    for name in ("prompts.json", "prompts.panels.json"):
        p = work / name
        if not p.exists():
            continue
        try:
            entries = json.loads(p.read_text(encoding="utf-8")).get("entries", [])
        except (OSError, json.JSONDecodeError):
            continue
        out = []
        for e in entries:
            out.append({
                "key_action": e.get("key_action", ""),
                "intent": e.get("intent", ""),
                "posture": e.get("posture", ""),
                "subject": e.get("subject", ""),
                "panels": [pl.get("intent", "") for pl in (e.get("panels") or [])],
            })
        return out
    return []


def _prepare(work: Path) -> int:
    """生成待审清单（agent 逐幕看图后填写 score/issues）。"""
    scenes = load_scenes(work)
    pmeta = _load_prompt_meta(work)
    items = []
    for sc in scenes:
        from scene_paths import find_scene_png  # noqa: PLC0415
        img = find_scene_png(work, sc["index"] + 1)
        m = pmeta[sc["index"]] if sc["index"] < len(pmeta) else {}
        items.append({
            "scene": sc["index"] + 1,
            "start": sc["start"],
            "end": sc["end"],
            "duration": sc["duration"],
            "text": sc["text"],
            "key_action": m.get("key_action") or sc.get("key_action", ""),
            "intent": m.get("intent", ""),
            "posture": m.get("posture", ""),
            "subject": m.get("subject", ""),
            "panel_intents": m.get("panels", []),
            "image_desc": sc["image_desc"],
            "image": str(img) if img.exists() else "",
            # ── agent 填这几项 ──
            "score": None,
            # 字面对应：画面里有没有直接出现文案说的东西/动作？
            "literal_match": None,
            # 姿态一致
            "posture_ok": None,
            # 时间轴合理
            "timeline_ok": None,
            "issues": [],
            "suggestion": "",
        })
    out = work / "review.checklist.json"
    out.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(f"[review] 已生成待审清单 {out}（{len(items)} 幕）", file=sys.stderr)
    print("  agent 需要：逐幕看图 → 填 score(0-1) / issues / suggestion",
          file=sys.stderr)
    for it in items:
        print(f"    幕{it['scene']:2d} [{it['start']:.0f}-{it['end']:.0f}s] "
              f"{it['image']}", file=sys.stderr)
    return 0


def _summarize(work: Path, args) -> int:
    """汇总 agent 填好的审核结果。"""
    src = work / "review.checklist.json"
    if not src.exists():
        print(f"[err] 找不到 {src}，先跑 review prepare", file=sys.stderr)
        return 1
    items = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not items:
        print("[err] 审核清单为空", file=sys.stderr)
        return 1

    missing = [it["scene"] for it in items if it.get("score") is None]
    if missing:
        print(f"[err] 这些幕还没填 score：{missing}", file=sys.stderr)
        return 1

    # ⚠️ 「字面对应」是硬门槛：画面里没有直接出现文案说的东西 → 不合格
    #    （哪怕 agent 给了 0.9 的分，也按不合格处理）
    literal_fail = [it["scene"] for it in items
                    if it.get("literal_match") is False]
    if literal_fail:
        print(f"[err] 这些幕「字面对应」不合格（画面没直接画出文案说的东西，"
              f"属于「意境接近」，判不及格）：{literal_fail}", file=sys.stderr)
        return 1

    merged = []
    bad = []
    for it in items:
        score = float(it.get("score", 0) or 0)
        m = {
            "scene": it["scene"],
            "start": it.get("start"),
            "end": it.get("end"),
            "duration": it.get("duration"),
            "text": str(it.get("text", ""))[:60],
            "score": score,
            "verdict": it.get("verdict") or ("ok" if score >= args.min_score
                                             else "bad"),
            "meaning_ok": it.get("meaning_ok", True),
            "posture_ok": it.get("posture_ok", True),
            "timeline_ok": it.get("timeline_ok", True),
            "issues": it.get("issues", []),
            "suggestion": it.get("suggestion", ""),
        }
        merged.append(m)
        if score < args.min_score:
            bad.append(m)

    payload = {
        "min_score": args.min_score,
        "pass": not bad,
        "worst": min((m["score"] for m in merged), default=0),
        "scenes": merged,
    }
    out = Path(args.out) if args.out else work / "review.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")

    print(f"\n[review] 最低分 {payload['worst']}，"
          f"{len(bad)}/{len(merged)} 幕低于 {args.min_score}", file=sys.stderr)
    for m in merged:
        flag = "✗" if m["score"] < args.min_score else "✓"
        print(f"  {flag} 幕{m['scene']:2d} {m['score']:.2f} {m['text'][:26]}",
              file=sys.stderr)
        for iss in (m["issues"] or []):
            print(f"        - {iss}", file=sys.stderr)
        if m["suggestion"]:
            print(f"        建议: {m['suggestion']}", file=sys.stderr)

    print(f"[ok] 已写 {out}", file=sys.stderr)
    if bad and args.strict:
        return 1
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="分幕画面审核（agent 看片）")
    p.add_argument("action", choices=["prepare", "summarize"],
                   help="prepare=生成待审清单；summarize=汇总 agent 的审核结果")
    p.add_argument("--work", required=True)
    p.add_argument("--min-score", type=float, default=0.75,
                   help="低于此分算不合格（默认 0.75："
                        "0.6 分 =「意境接近」，需要脑补，不算合格）")
    p.add_argument("--strict", action="store_true",
                   help="不合格时退出码非 0（默认只警告）")
    p.add_argument("--out", help="输出 JSON（默认 work/review.json）")
    args = p.parse_args(argv)

    work = Path(args.work)
    if args.action == "prepare":
        return _prepare(work)
    return _summarize(work, args)


if __name__ == "__main__":
    raise SystemExit(main())
