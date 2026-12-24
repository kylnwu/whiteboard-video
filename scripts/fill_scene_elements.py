#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
补齐每格的「环境细节 + 背景细节」—— 2026-12-09 用户 6 要素要求

🔴 用户反馈：
> 「要求每一格画面都必须主物体（或人物）+环境细节+背景细节+光影效果+
>   色彩统一+人物形象一致性等的必要元素。这些都需要在画面提示词中准确写出来，
>   这样的画面提示词是优质的、稳定的提示词。」

六要素归属：
  主物体/人物   → 每格 subject（已有）
  环境细节      → 每格 environment（补）
  背景细节      → 每格 background（新增字段）
  光影效果      → 模板 lighting（全局，已加）
  色彩统一      → 模板 palette_note（全局，已加）
  人物形象一致性 → 模板 character_sheet（全局，已加）

用法：
  python scripts/fill_scene_elements.py --work $W [--dry-run]
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent

# ── 示意图类（身体/部件示意图）：纸面就是它的「环境」────────────
SCHEMATIC_ENV = (
    "a flat cream paper surface as the ground plane, with one thin "
    "hand-drawn horizontal baseline rule running under the main subject "
    "and a small blank rectangular label card lying beside it"
)
SCHEMATIC_BG = (
    "the far background is empty cream paper with a faint horizontal guide "
    "line crossing it and a subtle smudged paper texture, nothing else "
    "competing for attention so the main subject stays the only focus"
)

# ── 场景类：已有环境描述，补背景细节 ────────────────────────────
SCENE_BG = (
    "the far background is a plain wall with one faint vertical seam and a "
    "soft smudged paper texture, kept sparse and uncluttered so the main "
    "subject stays the focus"
)

# 场景类：按已有 environment 定制背景
SCENE_BG_BY_ENV = {
    "subway": "the far background of the carriage is the row of windows "
              "above the seats with pale light coming through and a light "
              "smudged paper texture on the walls",
    "bathroom": "the far background is the plain tiled wall with a faint "
                "horizontal grout line and a soft smudged paper texture",
    "television": "the far background is a wall of television screens "
                  "receding into soft blur, no other object in the room",
    "kitchen": "the far background is a plain kitchen wall with a faint "
               "horizontal shelf line and a soft smudged paper texture",
    "bedroom": "the far background is a plain wall with the open wardrobe "
               "edge and a soft smudged paper texture",
    "room": "the far background is a plain wall with a soft smudged paper "
            "texture, kept empty so the main subject stays the focus",
    "table": "the far background is a plain wall with a soft smudged paper "
             "texture, kept empty so the main subject stays the focus",
}


def classify(env: str, subject: str) -> str:
    """只看 environment 字段 —— 它才真正说明画面是场景还是纸面示意图。

    ⚠️ 之前把 subject 一起判，会把 subject 里出现 "room"/"table" 的
    示意图误判成场景（实测 31/20，实际只有 9 格是真场景）。
    """
    el = (env or "").lower()
    # 出现具体场景物件 → 场景类（保留原有的场景描述，别被示意图模板覆盖）
    scene_markers = ("armchair", "subway", "carriage", "bathroom", "tiled",
                     "television", "screen", "kitchen", "bedroom", "wardrobe",
                     "table", "room", "wall", "floor", "counter", "cupboard",
                     "chair", "sofa", "bed", "shelf")
    if any(k in el for k in scene_markers):
        return "scene"
    return "schematic"


def bg_for(env: str) -> str:
    el = env.lower()
    for k, v in SCENE_BG_BY_ENV.items():
        if k in el:
            return v
    return SCENE_BG


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    dk = work / "design_v2.py"
    if not dk.exists():
        print(f"[err] 找不到 {dk}")
        return 2

    src = dk.read_text(encoding="utf-8")
    lines = src.split("\n")

    # 定位 D 块
    cells: dict[tuple[int, int], tuple[int, int]] = {}
    scene = None
    cno = 0
    cur = None
    for idx, l in enumerate(lines):
        ms = re.match(r"^D\[(\d+)\] = \[$", l)
        if ms:
            scene, cno = int(ms.group(1)), 0
            continue
        if l.strip() == "dict(" and scene is not None:
            cno += 1
            cur = idx
            continue
        if l.strip() == ")," and scene is not None and cur is not None:
            cells[(scene, cno)] = (cur, idx)
            cur = None

    if not cells:
        print("[err] 没解析到 D 块")
        return 2

    n_env = n_bg = 0
    stat = {"schematic": 0, "scene": 0}
    # 从后往前改，避免行号漂移
    for (s, k) in sorted(cells.keys(), reverse=True):
        cs, ce = cells[(s, k)]
        body = lines[cs:ce + 1]
        env_val = ""
        subj_val = ""
        for l in body:
            m = re.match(r'^\s*environment=(?:f?"|\')(.*?)(?:"|\')\s*,?\s*$', l)
            if m:
                env_val = m.group(1)
            m2 = re.match(r'^\s*subject=(?:f?"|\')(.*?)(?:"|\')\s*,?\s*$', l)
            if m2:
                subj_val = m2.group(1)
        kind = classify(env_val, subj_val)
        stat[kind] += 1

        new_env = SCHEMATIC_ENV if kind == "schematic" else env_val
        new_bg = SCHEMATIC_BG if kind == "schematic" else bg_for(env_val)

        out = []
        has_env = has_bg = False
        for l in body:
            if re.match(r'^\s*environment=', l):
                out.append(f'  environment="{new_env}",')
                has_env = True
            elif re.match(r'^\s*background=', l):
                out.append(f'  background="{new_bg}",')
                has_bg = True
            else:
                out.append(l)
        if not has_env:
            # 插到 environment 之后没有就插到 action 之后
            idx2 = next((i for i, l in enumerate(out)
                         if re.match(r'^\s*environment=', l)), None)
            if idx2 is None:
                idx2 = next((i for i, l in enumerate(out)
                             if re.match(r'^\s*action=', l)), 0) + 1
            out.insert(idx2, f'  environment="{new_env}",')
            n_env += 1
        if not has_bg:
            # background 放在 environment 后面
            idx2 = next((i for i, l in enumerate(out)
                         if re.match(r'^\s*environment=', l)), len(out) - 1)
            out.insert(idx2 + 1, f'  background="{new_bg}",')
            n_bg += 1
        lines[cs:ce + 1] = out

    new_src = "\n".join(lines)
    ast.parse(new_src)
    print(f"✓ 分类：示意图 {stat['schematic']} 格 / 场景 {stat['scene']} 格")
    print(f"✓ 补 environment {n_env} 处、background {n_bg} 处")

    if args.dry_run:
        print("[dry-run] 不写盘")
        return 0

    dk.write_text(new_src, encoding="utf-8")
    print(f"→ 已写 {dk}")
    print("   下一步：跑 design_v2.py 重生成 prompts.source.json，再跑各关卡")
    return 0


if __name__ == "__main__":
    sys.exit(main())
