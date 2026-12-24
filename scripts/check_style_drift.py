#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
画风漂移预检 —— 扫工业词（2026-12-08 新增）

⚠️ 为什么需要：
   提示词里出现 factory / machine / gauge / oven / gear 这类词，
   qwen-image 会自动切到「工业写实插画」模式，把白板手绘锚点盖掉。
   实测 17 幕里只有 5 格命中 —— **排查成本极低，能省掉整批返工的额度**。

用法：
  python scripts/check_style_drift.py --work <work_dir>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# 会触发工业写实插画的词（实测）
INDUSTRIAL = [
    "machine", "factory", "conveyor", "gauge", "panel", "oven", "engine",
    "metal", "metallic", "industrial", "steel", "iron", "device", "appliance",
    "boiler", "furnace", "workshop", "warehouse", "belt", "assembly",
    "pipe", "wiring", "cables", "dashboard", "monitor", "generator",
    "turbine", "robot", "mechanical", "circuit", "valve", "gear", "cog",
]

# 白板锚点（缺了也会漂）
ANCHOR_HINTS = ("flat sketch", "flat schematic", "flat diagram", "flat illustration",
                 "flat drawing", "whiteboard", "flat instructional diagram",
                 "instructional diagram", "flat body", "simple flat")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    src = work / "prompts.source.json"
    if not src.exists():
        print(f"[err] 找不到 {src}")
        return 2

    data = json.loads(src.read_text(encoding="utf-8"))
    entries = data.get("entries") or []

    hits: list[tuple[int, int, list[str]]] = []
    no_anchor: list[tuple[int, int]] = []
    for i, ent in enumerate(entries, 1):
        for j, pa in enumerate(ent.get("panels") or [], 1):
            blob = " ".join(str(pa.get(f, "")) for f in
                            ("subject", "action", "environment", "relationship")).lower()
            # ⚠️ 必须用**词边界**匹配 —— 子串会误报：
            #    "woven basket" 里含 "oven"、"probe" 里含 "probe"…
            w = [x for x in INDUSTRIAL
                 if re.search(r"\b" + re.escape(x) + r"\b", blob)]
            if w:
                hits.append((i, j, w))
            sub = str(pa.get("subject", "")).lower()
            if not any(a in sub for a in ANCHOR_HINTS):
                no_anchor.append((i, j))

    print("=" * 68)
    print("画风漂移预检（工业词 / 白板锚点）")
    print("=" * 68)
    print(f"  共 {len(entries)} 幕")
    print(f"  命中工业词: {len(hits)} 格")
    print(f"  缺白板锚点: {len(no_anchor)} 格")

    if hits:
        print("\n[FAIL] 命中工业词 —— 这些格会漂到写实插画风：")
        for i, j, w in hits:
            print(f"       幕{i}格{j}: {', '.join(w)}")
        print("\n  解法（铁律 4.22）：")
        print("    ① 把这些词换成白板化说法（platform / rectangular box / plain circles…）")
        print("    ② subject 开头加强锚点：")
        print("       a simple flat whiteboard sketch with clean thin black outlines and")
        print("       soft pastel fills, no shading and no realistic rendering, showing ...")
        return 2

    if no_anchor:
        print("\n[warn] 这些格没有 'flat sketch/schematic' 类锚点（可能漂，但不一定）：")
        for i, j in no_anchor:
            print(f"       幕{i}格{j}")
        print("       → 参考已出图确认画风是否 OK")

    print("\n✓ 没有工业词 —— 画风应该统一")
    return 0


if __name__ == "__main__":
    sys.exit(main())
