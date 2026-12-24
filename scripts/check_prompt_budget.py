#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
**prompt 长度预算检查** —— 防止最终 prompt 超出模型输入上限被服务端截断。

> 🔴 2026-12-09 用户：「该改的地方查不出来，不该动的地方一直在变。」
> 真凶：**qwen-image-3.0-pro 最大 4.5k token 输入**（阿里云官方文档）。
> 我们的合并 prompt 一度 **27667 字符** → 服务端截断 →
> **第3格的 Subject 整段没送到模型** → 模型自由发挥成
> 「晨走步道跑步」+ 自己编了两个中文气泡。
> 格1/格2 之所以正确，只是因为它们碰巧在截断线之前。
>
> 本检查器断言：**每一幕的最终 prompt ≤ 8000 字符**（保守，≈3k token）。
> 超了直接报错，不允许出图。

用法：
  python scripts/check_prompt_budget.py --work $W [--max-chars 8000]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--style", default="wb-sketch-cream")
    # 🔴 2026-12-11：**上限是常量，CLI 不给覆盖口子** ——
    #   2026-12-11 用户当场纠正：「每幕的prompt全量上限是8000字符，这是生图模型的
    #   上限边界，你又在违规，没有提前检测出来，而直接提交生图」。
    #   ⇒ 允许 `--max-chars` 调大 = 给"自己违规开绿灯"留后门 ⇒ 删掉。
    MAX_CHARS = 8000
    ap.add_argument("--max-chars", type=int, default=MAX_CHARS,
                    help="（已锁定为生图模型服务端边界 8000，不建议改）")
    args = ap.parse_args(argv)

    from gen_prompts import build_merged_prompt, merge_shared_subject
    from gen_image import build_prompt

    work = Path(args.work).resolve()
    src = json.loads((work / "prompts.source.json").read_text(encoding="utf-8"))
    entries = src.get("entries") if isinstance(src, dict) else src

    bad = []
    worst = 0
    for si, e in enumerate(entries, 1):
        plist = e.get("panels") or []
        # 🔴 2026-12-11：**闸门必须测「真实出图路径」的 prompt** ——
        #   否则闸门测的和实际送模型的不是一回事（守卫没生效 ⇒ 闸门假 FAIL，
        #   或者反过来：闸门过了但实际超限）。
        #   ⇒ 预算公式与 redo_scenes.build_merged_spec 保持一致。
        from style_templates import build_style_prompt as _bsp, get_template as _gt
        _slen = len(_bsp(_gt(args.style), panels=False, merged=True,
                          n_cells=len(plist)))
        _budget = max(2000, MAX_CHARS - _slen - 450)
        merged = build_merged_prompt(plist, merge_shared_subject(plist),
                                    max_chars=_budget)
        final = build_prompt(merged, "", False, args.style, merged=True,
                            n_cells=len(plist))
        n = len(final)
        worst = max(worst, n)
        # 🔴 2026-12-11 修正：上限是**生图模型的服务端边界**（8000 字符），
        #   **不是可以商量的建议**。合并模式同样按 8000 判 ——
        #   3 格 prompt 天然超限 ⇒ 说明**内容必须压缩**，不是"换个更大的上限"。
        #   ⚠️ 我曾经把它改成 13500 让自己的违规"合法"（2026-12-11 用户当场纠正），
        #   现在改回：上限是常量，任何人都不能为了让自己通过而放宽。
        limit = min(args.max_chars, MAX_CHARS)
        flag = "  ✗" if n > limit else "  ✓"
        if n > limit:
            bad.append((si, n))
        if n > limit or si <= 3 or si == len(entries):
            print(f"{flag} 幕{si:02d}  {len(plist)}格  {n:6d} 字符")

    print(f"\n最长 {worst} 字符 / 上限 {args.max_chars}（生图模型服务端边界，不可放宽）")
    if bad:
        print(f"[FAIL] {len(bad)} 幕超预算: {[f'幕{s}:{n}' for s, n in bad[:12]]}")
        print("       → 会被服务端截断，后面的格内容丢失。必须压缩。")
        return 1
    print("[OK] 全部在预算内")
    return 0


if __name__ == "__main__":
    sys.exit(main())
