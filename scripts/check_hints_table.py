#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
词典自审 —— 三层结构体检（2026-12-09 重构）

🔴 背景（用户两次质问）：
> 「检查器的词表是怎么来的？这个可以大坑！必须重新评估它存在的意义和价值」
> 「下次我换别的文案，你该怎么办？是会生成新的对照词表，还是沿用这个套词表呢？
>   如果沿用，那可能就有大问题了……如果我下次给你发的文案是关于工业的、
>   物理的，那这套词表就会变成反向的误导了。」

三层结构：
  L1 通用词典  assets/lexicon/zh_en.json      —— 纯译名，跨领域成立
  L2 工程词典  work/<name>/lexicon.json       —— 领域知识，每篇文案专属
  L3 机制规则  _PROCESS_RULES（代码里）        —— 过程信号，领域无关

检查什么：
  ① L1 不许出现「领域判断」型映射（热量→flame 这类不是翻译）
  ② L2 必须存在（否则实体检查范围为空，等于没把关）
  ③ 代码里不许再有硬编码的领域实体表

用法：
  python scripts/check_hints_table.py --work <work_dir>
退出码：0=干净，2=有问题
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
GENERIC = SKILL_ROOT / "assets" / "lexicon" / "zh_en.json"
SEM = SKILL_ROOT / "scripts" / "check_semantic.py"

# ① 这些是「领域判断」型映射 —— 不该出现在 L1 通用译名表里
DOMAIN_JUDGEMENT = {
    "热量": ["flame", "heat", "burner", "energy bar", "food cube"],
    "消耗": ["flame", "burner", "gauge", "meter"],
    "合成": ["assembly", "building", "new tissue"],
    "供能": ["fuel", "gauge"],
    "耗能": ["consuming", "gauge"],
}

# ④ 代码里不许再硬编码的领域实体表
BANNED_IN_CODE = ["_ENTITY_HINTS = {", "_IMPLIED_VISUAL = {"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="", help="工程目录（检查 L2）")
    args = ap.parse_args(argv)

    problems: list[str] = []
    print("=" * 70)
    print("词典自审（三层结构）")
    print("=" * 70)

    # ① L1
    if not GENERIC.exists():
        problems.append(f"L1 通用词典不存在: {GENERIC}")
        l1 = {}
    else:
        l1 = json.loads(GENERIC.read_text(encoding="utf-8")).get("zh_en", {})
        print(f"  L1 通用词典  {len(l1)} 条  ({GENERIC.relative_to(SKILL_ROOT)})")

    for cn, words in DOMAIN_JUDGEMENT.items():
        got = [w for w in l1.get(cn, []) if w in words]
        if got:
            problems.append(
                f"L1[{cn}] 含领域判断型映射 {got} —— "
                f"这是「这个领域该画什么」，属于 L2，不该在通用译名表里")
    for cn, ws in l1.items():
        if len(ws) > 14:
            problems.append(f"L1[{cn}] 映射 {len(ws)} 条 —— 疑似多义堆积，该拆")

    # ② L2
    l2 = {}
    if args.work:
        p = Path(args.work).resolve() / "lexicon.json"
        if not p.exists():
            problems.append(
                f"L2 工程词典不存在: {p}\n"
                f"      → 跑 make_lexicon.py 生成候选，人工筛选后写 lexicon.json")
        else:
            d = json.loads(p.read_text(encoding="utf-8"))
            l2 = d.get("entities", {}) or {}
            print(f"  L2 工程词典  {len(l2)} 条  ({p})")
            print(f"       主题: {d.get('topic', '?')}")
            if not l2:
                problems.append("L2 entities 为空 —— 实体检查范围为空，等于没把关")
            # L2 与 L1 译名相同是**正常的** ——
            # L2 的作用是「划定这条文案要检查哪些实体」，
            # 译名可以直接复用 L1 的通用译名。
            same = [cn for cn, ws in l2.items()
                    if l1.get(cn) and set(ws) == set(l1[cn])]
            if same:
                print(f"       （{len(same)} 个实体复用 L1 通用译名 —— 正常，"
                      f"L2 负责划定检查范围）")
    else:
        print("  L2 工程词典  (未指定 --work，跳过)")

    # ④ 代码里不许再有硬编码领域表
    code = SEM.read_text(encoding="utf-8")
    for bad in BANNED_IN_CODE:
        if bad in code:
            problems.append(
                f"代码里还有硬编码领域表 {bad!r} —— "
                f"领域知识必须搬进 work/<name>/lexicon.json（L2）")

    m = re.search(r"_PROCESS_RULES\s*=\s*\{", code)
    print(f"  L3 机制规则  {'有' if m else '无 ❌'}（领域无关，只查变化信号）")

    print()
    if problems:
        print("[FAIL] 词典结构有问题：")
        for p in problems:
            print(f"  ✗ {p}")
        return 2

    print("✓ 三层词典结构健康")
    print(f"   L1 通用 {len(l1)} 条（纯译名，跨领域）"
          f" | L2 工程 {len(l2)} 条（领域知识，随文案变）")
    print("   🔴 换文案必须重新生成 L2 —— 绝不能沿用")
    return 0


if __name__ == "__main__":
    sys.exit(main())
