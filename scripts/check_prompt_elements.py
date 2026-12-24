#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
提示词 6 要素检查 —— 2026-12-09 用户要求

> 「要求每一格画面都必须主物体（或人物）+环境细节+背景细节+光影效果+
>   色彩统一+人物形象一致性等的必要元素。这些都需要在画面提示词中准确写出来，
>   这样的画面提示词是优质的、稳定的提示词。」

六要素归属：
  ① 主物体（或人物） → 每格 subject/action          [格级]
  ② 环境细节         → 每格 environment              [格级]
  ③ 背景细节         → 每格 background               [格级]
  ④ 光影效果         → 模板 lighting                 [全局]
  ⑤ 色彩统一         → 模板 palette_note             [全局]
  ⑥ 人物形象一致性   → 模板 character_sheet          [全局]

⚠️ 这三项是**跨幕统一**的，不该每格重写一遍 ——
   写在模板层才能保证整条视频风格和人物一致。

用法：
  python scripts/check_prompt_elements.py --work <work_dir>
退出码：0=全齐，2=有缺
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
STYLES = SKILL_ROOT / "templates" / "styles.json"

# 格级三要素的判据（英文关键词 —— 提示词是英文的）
SUBJECT_HINTS = ("person", "man", "woman", "figure", "body", "muscle", "hand",
                 "arm", "leg", "face", "cube", "block", "bowl", "phone",
                 "arrow", "outline", "diagram", "figure", "shape", "object")
ENV_HINTS = ("paper", "surface", "ground", "floor", "wall", "room", "table",
             "kitchen", "street", "carriage", "bathroom", "bedroom", "interior",
             "space", "plane", "field", "ground plane", "background")
BG_HINTS = ("background", "behind", "far", "distance", "horizon", "sky",
            "wall behind", "beyond", "beyond them", "receding", "plain wall",
            "empty", "paper texture", "guide line")

# 全局三项的模板字段名
GLOBAL_FIELDS = ("lighting", "palette_note", "character_sheet")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--style", default="", help="style id（默认从 style.selected.json 读）")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    src = work / "prompts.source.json"
    if not src.exists():
        print(f"[err] 缺 {src}")
        return 2

    # 模板
    styles = json.loads(STYLES.read_text(encoding="utf-8"))["templates"]
    sid = args.style
    if not sid:
        sp = work / "style.selected.json"
        if sp.exists():
            d = json.loads(sp.read_text(encoding="utf-8"))
            sid = d.get("style_id") or d.get("id") or d.get("style") or ""
    tpl = next((t for t in styles if t.get("id") == sid), None)

    print("=" * 72)
    print("提示词 6 要素检查")
    print("=" * 72)

    problems: list[str] = []

    # ④⑤⑥ 全局三项
    print(f"  风格模板: {sid or '(未指定)'}")
    if not tpl:
        problems.append(f"找不到风格模板 {sid!r} —— 全局三要素无法校验")
    else:
        for f in GLOBAL_FIELDS:
            v = str(tpl.get(f, "") or "").strip()
            if not v:
                problems.append(f"模板 {sid} 缺 {f}（全局要素）")
                print(f"    ✗ {f}")
            else:
                print(f"    ✓ {f}  ({len(v)} 字符)")

    # ①②③ 格级三项
    entries = json.loads(src.read_text(encoding="utf-8")).get("entries", [])
    miss = {"subject": [], "environment": [], "background": []}
    total = 0
    for i, e in enumerate(entries, 1):
        for j, p in enumerate(e.get("panels") or [], 1):
            total += 1
            blob = " ".join(str(p.get(k, "")) for k in (
                "subject", "action", "posture", "relationship",
                "environment", "background", "shot", "emotion_visual")).lower()
            if not any(k in blob for k in SUBJECT_HINTS):
                miss["subject"].append(f"幕{i}格{j}")
            if not str(p.get("environment", "")).strip():
                miss["environment"].append(f"幕{i}格{j}")
            elif not any(k in blob.lower() for k in ENV_HINTS):
                miss["environment"].append(f"幕{i}格{j}(无环境细节)")
            if not str(p.get("background", "")).strip():
                miss["background"].append(f"幕{i}格{j}")
            elif not any(k in blob.lower() for k in BG_HINTS):
                miss["background"].append(f"幕{i}格{j}(无背景细节)")

    print(f"  格数: {total}")
    for k, label in (("subject", "① 主物体/人物"),
                     ("environment", "② 环境细节"),
                     ("background", "③ 背景细节")):
        bad = miss[k]
        if bad:
            problems.append(f"{label} 缺失或不合格 {len(bad)} 格: {bad[:8]}")
            print(f"    ✗ {label}  缺 {len(bad)} 格 → {bad[:8]}")
        else:
            print(f"    ✓ {label}  {total}/{total}")

    print()
    if problems:
        print("[FAIL] 6 要素不齐：")
        for p in problems:
            print(f"  ✗ {p}")
        print()
        print("  → 每格提示词必须写全：主物体+环境细节+背景细节；")
        print("    光影/色彩统一/人物一致性在 templates/styles.json 里（全局）。")
        return 2

    print("✓ 6 要素齐全（主物体/环境/背景 = 格级，光影/色彩/人物 = 全局）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
