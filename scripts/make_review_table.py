#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成「图文对照表.md」—— 出图前给用户审核提示词用

🔴 2026-12-09 用户新工作流（铁律 4.27）：
   分析完分幕/分格之后，**先**生成完整的图文对照表发给用户，
   用户审核全部提示词通过后，**才**开始生图。

每一格包含：
   ① 这一格在念的原文
   ② 这一格画面该有什么（meaning）
   ③ 载体（carrier）
   ④ 视觉比喻（visual_analogy）
   ⑤ 完整英文提示词（subject / action / posture / relationship /
      environment / shot / emotion_visual）

用法：
  python scripts/make_review_table.py --work $W
  python scripts/make_review_table.py --work $W --out /path/table.md
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRATCH = Path(__file__).resolve().parent.parent / "work" / "review"
DEFAULT_CELLS = SCRATCH / "cells.json"


def _derive_cells(work: Path, entries: list) -> list | None:
    """从实测句轴派生「每格念哪几句原文」。

    🔴 2026-12-14 新增：cells.json 没人生成 ⇒ 从 `timeline.json`
       （实测句时间轴）+ storyboard.json（每幕句范围）按比例切，
       派生 cells 结构（与 cells.json 同形）。
    """
    tl_path = work / "timeline.json"
    sb_path = work / "storyboard.json"
    if not tl_path.exists() or not sb_path.exists():
        return None
    try:
        tl = json.loads(tl_path.read_text(encoding="utf-8"))
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    sents = tl.get("sentences") or []
    scenes = sb.get("scenes") or []
    out = []
    for sc, ent in zip(scenes, entries):
        n = max(1, len(ent.get("panels") or []))
        lo, hi = sc.get("sentenceRange", [1, len(sents)])
        lo = max(1, int(lo))
        hi = min(len(sents), int(hi))
        idxs = list(range(lo, hi + 1))
        if not idxs:
            out.append({"cells": [{"text": sc.get("text", "")}]})
            continue
        # 按句长（时长）比例分配到各格，余数给前几格
        durs = [float(sents[i - 1].get("dur") or 0) for i in idxs]
        total = sum(durs) or len(idxs)
        per = max(1, len(idxs) // n)
        groups = [idxs[k * per:(k + 1) * per] for k in range(n)]
        # 剩余句并入最后一格
        rest = idxs[n * per:]
        if rest:
            if groups[-1] is None:
                groups[-1] = rest
            else:
                groups[-1] = groups[-1] + rest
        cells = []
        for g in groups:
            if not g:
                cells.append({"text": sc.get("text", "")})
                continue
            cells.append({"text": "".join(sents[i - 1]["text"] for i in g)})
        out.append({"cells": cells})
    return out


def build(work: Path, cells_path: Path) -> str:
    prompts = json.loads((work / "prompts.source.json").read_text(encoding="utf-8"))
    entries = prompts["entries"]

    # 🔴 2026-12-14 修正：原来 `cells.json` 是**硬编码路径**（scratch/cells.json），
    #    而全仓没有任何脚本生成它（grep 零命中）⇒ 这个脚本必然崩。
    #    现在：cells.json 存在就用；不存在就**从实测句轴自动派生**
    #    （每格念哪几句原文，按句数比例分配）。
    cells = None
    if cells_path.exists():
        try:
            cells = json.loads(cells_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cells = None
    if cells is None:
        cells = _derive_cells(work, entries)
    if cells is None:
        raise SystemExit(
            "[err] 无法确定每格对应的原文 —— "
            "需要 cells.json 或 work/timeline.json（实测句轴）")

    # 每幕格数（🔴 2026-12-09：每幕格数可变 1/2/3）
    ncell = [len(e.get("panels") or []) for e in entries]
    total_cells = sum(ncell)
    dist = sorted(set(ncell))

    # 🔴 2026-12-14 修正（用户反馈「对照表没有原文案，怎么对照呢？」）：
    #    原实现只在每格行里给「念的原文」**片段**，缺完整原文案全文 ——
    #    审表人没法整体对照「这段文案 → 哪几幕 → 哪几格」。
    #    ⇒ 顶部补「完整原文案（按幕切分）」，每幕标出原文范围，
    #      下面每格再给该格念的那句。
    full_text = ""
    script_file = work / "script.txt"
    if script_file.exists():
        full_text = script_file.read_text(encoding="utf-8").strip()

    L = [
        "# 图文对照表 —— 出图前审核用",
        "",
        "> **审核重点**：画面画的是不是文案真正讲的那件事（不是字面照搬）。",
        "> 每格只需表达**对应文案的核心意思** —— 常识句、抽象句可以不画。",
        "",
        f"- 幕数：{len(entries)}　格数分布：{dist}　总格数：{total_cells}",
        "",
    ]

    # ── 完整原文案（按幕切分，标注每幕覆盖的原文）──
    L += ["## 一、完整原文案（按幕切分）", ""]
    if full_text:
        L += [
            "> 下面每一段就是一幕要念的原文。**段落 = 一幕**，段首标注了这一幕",
            "> 在全文里的位置（第几句）。看完全文再往下看逐格对照表。",
            "",
        ]
        para_texts = [str(e.get("text", "")).strip() for e in entries]
        # 把全文按句号切成句子，给每句编号（便于标「第N句~第M句」）
        import re as _re
        flat = [s for s in _re.split(r"(?<=。)", full_text.replace("\n", "")) if s.strip()]
        # 每幕原文对应 flat 里的第几句起止
        idx_map = {}
        cursor = 0
        for i, ptxt in enumerate(para_texts, 1):
            n_sent = len([s for s in _re.split(r"(?<=。)", ptxt) if s.strip()])
            idx_map[i] = (cursor + 1, cursor + n_sent)
            cursor += n_sent
        for i, ptxt in enumerate(para_texts, 1):
            a, b = idx_map[i]
            rng = f"第 {a} 句" if a == b else f"第 {a}~{b} 句"
            L.append(f"**幕 {i}**（{rng}）")
            L.append("")
            L.append(ptxt)
            L.append("")
        total_sent = len(flat)
        covered = cursor
        if covered < total_sent:
            L.append(f"⚠️ 全文共 {total_sent} 句，幕只覆盖到第 {covered} 句 —— "
                     f"**有 {total_sent - covered} 句没分配到任何幕**，需检查分幕。")
            L.append("")
    else:
        L.append("> ⚠️ 没找到 script.txt —— 下面是各幕原文。")
        L.append("")
        for i, e in enumerate(entries, 1):
            L.append(f"**幕 {i}**")
            L.append("")
            L.append(str(e.get("text", "")).strip())
            L.append("")
    L += ["---", ""]

    L += [
        "## 二、全局要素（所有幕统一，不逐格重复）",
        "",
        "| 要素 | 内容 |",
        "|---|---|",
        "| ④ 光影效果 | 见 `templates/styles.json` → `lighting`（柔和均匀顶光，不追戏剧光） |",
        "| ⑤ 色彩统一 | 见 `palette_note`（米黄纸 + 柔和马卡龙色，禁高饱和） |",
        "| ⑥ 人物形象一致性 | 见 `character_sheet`（同一人物每格同脸同发型同衣着） |",
        "",
        "---",
        "",
        "## 三、逐幕逐格对照",
        "",
    ]

    for i, ent in enumerate(entries, 1):
        ps = ent.get("panels") or []
        L.append(f"## 幕 {i}（{ncell[i-1]} 格）")
        L.append("")
        L.append(f"*原文：{str(ent.get('text','')).strip()}*")
        L.append("")
        L.append("| 格 | 念的原文 | 画面该有什么 | 载体 | 视觉比喻 | 画面细节（中文） |")
        L.append("|---|---|---|---|---|---|")
        for j, pa in enumerate(ps, 1):
            txt = cells[i - 1]["cells"][j - 1]["text"].strip()
            meaning = str(pa.get("meaning", "")).replace("|", "／").replace("\n", " ")
            carrier = str(pa.get("carrier", "")).replace("|", "／")
            ana = str(pa.get("visual_analogy", "") or "—").replace("|", "／")
            det = str(pa.get("detail_zh", "") or "—").replace("|", "／")
            L.append(f"| {j} | {txt} | {meaning} | `{carrier}` | {ana} | {det} |")
        L.append("")
        L.append("**英文提示词**")
        L.append("")
        for j, pa in enumerate(ps, 1):
            L.append(f"格{j}：")
            L.append("")
            L.append("```")
            for f in ("subject", "action", "posture", "relationship",
                      "environment", "background", "shot", "emotion_visual"):
                if pa.get(f):
                    L.append(f"{f}: {pa[f]}")
            L.append("```")
            L.append("")
        L.append("---")
        L.append("")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--cells", default="")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    cells = Path(args.cells) if args.cells else (work / "cells.json")
    out = Path(args.out) if args.out else (work / "review" / "图文对照表.md")
    md = build(work, cells)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    print(f"✓ 已生成 {out}（{len(md)} 字节）")
    print("→ 发给用户审核全部提示词，确认通过后才能开始生图")
    return 0


if __name__ == "__main__":
    sys.exit(main())
