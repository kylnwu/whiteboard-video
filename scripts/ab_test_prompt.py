#!/usr/bin/env python3
"""
出图提示词 A/B 测试。

用途：万相（wan2.2-t2i-flash）在某些描述下会输出「人物设定表」
（多个重复人物排成网格）而不是单一场景插画。这个脚本用来快速
对比不同提示词写法的出图效果，确定哪种写法稳定。

用法：
  python scripts/ab_test_prompt.py --outdir /tmp/abtest
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_image import generate_one  # noqa: E402

# ── 候选提示词写法 ──
VARIANTS: dict[str, str] = {
    # A: 当前版本（弱）
    "A_baseline": """一个人低头看手机，屏幕亮着，周围一片空白，暗示短视频的吸引力""",

    # B: 明确单一主体 + 排除设定表
    "B_single": """A single person looking down at a smartphone, one figure only.
ONE character, centered in frame, simple minimal composition, isolated on empty background.
Hand-drawn ink sketch style, beige paper background #F5EBD7, dark grey sketch lines.
Lots of empty white space. No text, no letters, no numbers, no labels.
Absolutely not a character sheet, not a grid, not repeated figures, not a lineup of people.
No photography, no 3D render, no photorealistic detail.""",

    # C: 用英文 + 强约束 + 中文补充
    "C_english_strict": """Minimal hand-drawn line art illustration. Exactly ONE single person
holding a smartphone, looking at the screen. The person is the only subject in the
image. Simple centered composition on empty beige paper background #F5EBD7.
Dark grey pencil sketch lines, small red and blue accent marks, lots of white space.
ONE character only. NOT a character sheet. NOT multiple people. NOT a grid layout.
NOT repeated figures. Absolutely no text, letters, numbers or captions anywhere.
Not a photo, not a 3D render, not realistic rendering.
只有一个人，不要重复排列，不要人物设定表，不要文字。""",
}

# 强化的负向提示词
NEG_STRONG = (
    "text, letters, words, numbers, caption, watermark, signature, logo, "
    "label, typography, subtitle, title, alphabet, characters text, "
    "character sheet, character design sheet, multiple characters, "
    "group of people, crowd, lineup, grid layout, multiple panels, "
    "triptych, collage, tiled, repeated figures, duplicated character, "
    "mannequin sheet, turnaround sheet, model sheet, "
    "photograph, photorealistic, realistic rendering, realistic hand, "
    "real human hand, 3d render, cgi, plastic skin, "
    "painterly texture, oil painting, heavy shading, gradient, "
    "complex background, cluttered, dense, many objects, "
    "vivid colors, neon, oversaturated, colorful background"
)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="出图提示词 A/B 测试")
    p.add_argument("--outdir", default="/tmp/abtest")
    p.add_argument("--variants", default="", help="只跑指定变体（逗号分隔）")
    args = p.parse_args(argv)

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    names = ([v.strip() for v in args.variants.split(",") if v.strip()]
             if args.variants else list(VARIANTS))

    for name in names:
        if name not in VARIANTS:
            print(f"[skip] 未知变体 {name}")
            continue
        out = outdir / f"{name}.png"
        print(f"[..] {name}", file=sys.stderr)
        try:
            generate_one(VARIANTS[name], out, ar="9:16",
                         negative=NEG_STRONG, retries=2)
            print(f"  [ok] {out}", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            print(f"  [err] {e}", file=sys.stderr)
        time.sleep(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
