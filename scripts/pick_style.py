#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
按文案内容推荐风格 —— 2026-12-09 用户新工作流（铁律 4.27.3）

🔴 规则：
  · **只从 skill 预设的风格模板里选**（style_templates.load_templates()）
  · **禁止遍历历史结果目录** —— 用户反馈：
    「每次可能我要求的风格都不一样，下一次也不一定是原来的风格重复，
      所以不要去读取历史结果目录」
  · 每个模板的 moods（风格词）跟文案的情绪/题材特征做匹配
  · 没有参考图的模板要标出来 —— 无参考图 → 画风会漂

用法：
  python scripts/pick_style.py --work $W
  python scripts/pick_style.py --work $W --text "你的文案"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
REF_ROOT = SKILL_ROOT / "assets" / "reference"

# ── 文案特征 → 风格特征词（强特征才计分）────────────────────────
# 参照 whiteboard-video 的选型规则：只有强特征词决定选型，
# 普通词只做 tie-break，避免长文案里普通词堆分选错。
TEXT_RULES = [
    # (强特征词, 命中后偏好的风格 id)
    (("营养", "科普", "医学", "身体", "肌肉", "蛋白", "细胞", "激素", "代谢",
      "血压", "血糖", "剂量", "指南"), "wb-sketch-cream"),
    (("机制", "原理", "流程", "步骤", "架构", "系统", "拆解", "拆解",
      "公式", "推演"), "wb-blueprint-tech"),
    (("生态", "自然", "有机", "植物", "食物链", "土壤", "生长"), "wb-nature-organic"),
    (("故事", "小时候", "那年", "记得", "后来"), "wb-watercolor-warm"),
    (("观点", "反对", "凭什么", "扯淡", "别信", "醒醒"), "wb-screen-print"),
    (("笔记", "记录", "清单", "工具", "技巧", "教程", "怎么做"), "wb-notion-minimal"),
    (("像素", "游戏", "复古", "怀旧", "8-bit"), "wb-retro-pixel"),
    (("卡通", "绘本", "童话", "可爱", "萌"), "wb-fantasy-story"),
    (("商业", "变现", "成交", "客户", "产品", "品牌"), "wb-vector-flat"),
    (("锐利", "黑白", "黑白稿"), "wb-ink-notes"),
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--text", default="", help="直接给文案（默认读 work/script.txt）")
    ap.add_argument("--top", type=int, default=3)
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    text = args.text
    if not text:
        sp = work / "script.txt"
        if not sp.exists():
            print(f"[err] 找不到 {sp}，用 --text 传文案")
            return 2
        text = sp.read_text(encoding="utf-8")

    sys.path.insert(0, str(SKILL_ROOT / "scripts"))
    from style_templates import load_templates

    templates = load_templates()
    if not templates:
        print("[err] 没有可用风格模板")
        return 2

    # 计分
    scores: dict[str, int] = {}
    reasons: dict[str, list[str]] = {}
    for strong, style_id in TEXT_RULES:
        for kw in strong:
            if kw in text:
                scores[style_id] = scores.get(style_id, 0) + 1
                reasons.setdefault(style_id, []).append(kw)

    # 无参考图的模板降权（没参考图 → 画风会飘）
    for t in templates:
        sid = t.get("id", "")
        ref = t.get("reference_image")
        has_ref = False
        if ref:
            p = Path(ref)
            if not p.is_absolute():
                p = SKILL_ROOT / ref
            try:
                p.resolve().relative_to(REF_ROOT.resolve())
                has_ref = p.exists()
            except ValueError:
                has_ref = False
        t["_has_ref"] = has_ref
        if not has_ref and scores.get(sid):
            scores[sid] -= 1
            reasons.setdefault(sid, []).append("(无参考图，降权)")

    ranked = sorted(templates, key=lambda t: (-scores.get(t.get("id", ""), 0),
                                             t.get("id", "")))
    top = ranked[:args.top]

    print("=" * 70)
    print("风格推荐（只看 skill 预设模板，不读历史结果目录）")
    print("=" * 70)
    for i, t in enumerate(top, 1):
        sid = t.get("id", "")
        sc = scores.get(sid, 0)
        ref = "✓ 有参考图" if t["_has_ref"] else "✗ 无参考图（画风会飘）"
        print(f"\n{i}. {t.get('name', sid)}   [{sid}]   匹配分 {sc}")
        print(f"   {ref}")
        print(f"   命中: {', '.join(reasons.get(sid, [])) or '(无强特征)'}")
        if t["_has_ref"]:
            print(f"   参考图: {t['reference_image']}")

    best = top[0]
    print(f"\n→ 推荐: {best.get('id')}")
    print("→ 出第 1 幕探针图，发用户确认【风格/墨迹量/色彩深浅度】再批量出")

    sel = work / "style.selected.json"
    sel.write_text(json.dumps({
        "style_id": best.get("id"),
        "score": scores.get(best.get("id", ""), 0),
        "reasons": reasons.get(best.get("id", ""), []),
        "picked_by": "pick_style.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"→ 已写入 {sel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
