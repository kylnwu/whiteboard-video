#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
design_v2.py 块完整性检查（2026-12-08 新增）

⚠️ 为什么需要：
   手改 design_v2.py 的 dict 块时，漏一行 ` ),` 就会让块边界坏掉
   —— 扫描器从 51 格数成 50 格，后面所有行号全错，越改越乱。
   这个脚本把「块坏了」变成一条明确的报错，而不是下游的静默错误。

用法：
  python scripts/check_design.py --work <work_dir> [--expect-scenes 17] [--expect-panels 3]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def scan(design: Path):
    lines = design.read_text(encoding="utf-8").split("\n")
    cells: dict[tuple[int, int], tuple[int, int]] = {}
    scenes: list[tuple[int, int]] = []
    scene = None
    cno = 0
    cur = None
    for idx, l in enumerate(lines):
        ms = re.match(r"^D\[(\d+)\] = \[$", l)
        if ms:
            scene = int(ms.group(1))
            scenes.append((scene, idx))
            cno = 0
            continue
        if l.strip() == "dict(" and scene is not None:
            cno += 1
            cur = idx
            continue
        if l.strip() == ")," and scene is not None and cur is not None:
            cells[(scene, cno)] = (cur, idx)
            cur = None
            continue
    return lines, cells, scenes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--expect-scenes", type=int, default=17)
    ap.add_argument("--expect-panels", type=int, default=3)
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    design = work / "design_v2.py"
    if not design.exists():
        print(f"[err] 找不到 {design}")
        return 2

    try:
        compile(design.read_text(encoding="utf-8"), str(design), "exec")
    except SyntaxError as e:
        print(f"[FAIL] design_v2.py 语法错误：第 {e.lineno} 行 — {e.msg}")
        print("       → 块边界坏了。常见原因：漏了一行 ` ),`")
        return 2

    lines, cells, scenes = scan(design)
    # 🔴 2026-12-09 用户：每幕格数可变（1 居中 / 2 上下 / 3 上二下一）
    #    → 不再强制 scenes × expect_panels；改为「每幕 1~3 格，且幕号连续」。
    #    --expect-panels 变成**上限**而不是强制的等长值。
    ok = True

    # ① 幕号连续
    nums = [s for s, _ in scenes]
    if nums != list(range(1, args.expect_scenes + 1)):
        print(f"[FAIL] D 块幕号不连续：{nums}")
        ok = False

    # ② 格数：每幕 1~max(3, expect_panels) 格，幕内格号连续
    max_cells = max(3, args.expect_panels)
    bad_counts = []
    for s in range(1, args.expect_scenes + 1):
        got = [c for (ss, c) in cells if ss == s]
        if not got:
            bad_counts.append((s, 0))
            continue
        if got != list(range(1, len(got) + 1)):
            bad_counts.append((s, f"格号不连续 {got}"))
        if len(got) > max_cells:
            bad_counts.append((s, f"{len(got)} 格 > 上限 {max_cells}"))
    if bad_counts:
        print(f"[FAIL] 每幕格数不合法（应 1~{max_cells} 格，格号连续）：{bad_counts}")
        ok = False
    else:
        dist = {}
        for (s, c) in cells:
            dist[s] = dist.get(s, 0) + 1
        _d = sorted(set(dist.values()))
        print(f"✓ 每幕格数分布：{_d}（共 {len(cells)} 格 / {len(scenes)} 幕）")

    # ③ 每格字段完整
    required = ("subject", "action", "meaning", "carrier")
    bad = []
    for (s, c), (cs, ce) in cells.items():
        body = "\n".join(lines[cs:ce + 1])
        for f in required:
            if f'{f}="' not in body:
                bad.append(f"幕{s}格{c} 缺 {f}")
    if bad:
        print(f"[FAIL] {len(bad)} 格缺必填字段：")
        for b in bad[:15]:
            print(f"       {b}")
        ok = False

    # ④ ANALOGY 键位错位检查（2026-12-08 实测踩到 3 处）
    #    错位的表现：ANALOGY[(幕,格)] 描述的画面，跟该格 D 块的 subject 不一致
    #    —— 提示词本身是对的（模型照 D 块画），ANALOGY 只影响语义检查器
    ana_src = design.read_text(encoding="utf-8")
    i = ana_src.find("ANALOGY = {")
    if i >= 0:
        j = ana_src.find("\n}", i)
        ana = {}
        for m in re.finditer(r'\((\d+)\s*,\s*(\d+)\)\s*:\s*"([^"]*)"', ana_src[i:j]):
            ana[(int(m.group(1)), int(m.group(2)))] = m.group(3)
        # 每格的 subject 关键实体（英文大写名词/名词短语）
        mis = []
        for (s, c), (cs, ce) in cells.items():
            body = "\n".join(lines[cs:ce + 1])
            subj = ""
            for l in lines[cs:ce + 1]:
                m2 = re.search(r'subject="([^"]*)"', l)
                if m2:
                    subj = m2.group(1)
                    break
            va = ana.get((s, c), "")
            if not va or not subj:
                continue
            # ANALOGY 里提到的载体词 vs subject 里的载体词，有交集就认为对得上
            va_nouns = set(re.findall(r"[\u4e00-\u9fa5]{2,4}", va))
            subj_nouns = set(re.findall(r"[\u4e00-\u9fa5]{2,4}", subj))
            subj_nouns |= set(re.findall(r"\b([a-z]{4,})\b", subj))
            va_nouns |= set(re.findall(r"\b([a-z]{4,})\b", va))
            if va_nouns and subj_nouns and not (va_nouns & subj_nouns):
                mis.append((s, c, va[:40], subj[:60]))
        if mis:
            print(f"\n[warn] {len(mis)} 处 ANALOGY 与该格画面疑似错位：")
            for s, c, va, subj in mis[:10]:
                print(f"       幕{s}格{c}: ANALOGY=「{va}…」")
                print(f"              subject=「{subj}…」")
            print("       → ANALOGY 写错不影响出图（模型照 D 块画），")
            print("         但会让语义检查器拿错基准")

    if not ok:
        print("\n✗ design_v2.py 结构有问题 —— 修完再出图")
        return 2

    print(f"✓ design_v2.py 结构完整：{len(scenes)} 幕（每幕 1~{max_cells} 格）" 
          f"= {len(cells)} 格，必填字段齐全")

    # ④ 与 prompts.source.json 一致性
    pp = work / "prompts.source.json"
    if pp.exists():
        p = json.loads(pp.read_text(encoding="utf-8"))
        FIELDS = ("subject", "action", "posture", "relationship", "environment",
                  "shot", "emotion_visual", "meaning", "carrier", "visual_analogy")
        diff = []
        # ⚠️ visual_analogy 不在 D 块里（它在独立的 ANALOGY 字典），
        #    所以比对时要单独从 ANALOGY 拿，不能在 D 块 body 里找。
        ana_raw = design.read_text(encoding="utf-8")
        ai = ana_raw.find("ANALOGY = {")
        ana = {}
        if ai >= 0:
            aj = ana_raw.find("\n}", ai)
            for m in re.finditer(r'\((\d+)\s*,\s*(\d+)\)\s*:\s*"([^"]*)"',
                                 ana_raw[ai:aj]):
                ana[(int(m.group(1)), int(m.group(2)))] = m.group(3)
        for (s, c), (cs, ce) in cells.items():
            body = "\n".join(lines[cs:ce + 1])
            pa = p["entries"][s - 1]["panels"][c - 1]
            for f in FIELDS:
                if f == "visual_analogy":
                    want = ana.get((s, c), "")
                    got = pa.get("visual_analogy", "")
                    if want != got:
                        diff.append(f"幕{s}格{c}.visual_analogy")
                    continue
                v = pa.get(f)
                if v and f'{f}="{v}"' not in body:
                    diff.append(f"幕{s}格{c}.{f}")
        if diff:
            print(f"\n[warn] {len(diff)} 处 design_v2.py 与 prompts.source.json 不一致")
            for d in diff[:12]:
                print(f"       {d}")
            print("       → 改完 design_v2.py 要跑它重新生成 prompts")
        else:
            print("✓ 与 prompts.source.json 完全一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
