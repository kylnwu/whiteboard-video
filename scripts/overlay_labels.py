#!/usr/bin/env python3
"""
在白板图上叠加中文标签（模型不画字 → 乱码风险 0）。

为什么需要这个：
  · skill 的禁用词表禁止 subject 出现 text/letters/writing —— 因为模型画中文必乱码
    （连道具上的印刷字块都会糊）
  · 但用户要求「图里必须有能看懂的中文旁白/注释」
  · ⇒ 模型只画具象图形，中文标签由本脚本用 PIL 叠加（Noto Sans CJK SC，清晰可控）

完整用法与踩坑见 references/chinese-label-overlay.md。

用法：
  python scripts/overlay_labels.py --image scene-02.png --out scene-02.lab.png \
      --cells 3 \
      --label "反式脂肪:0.13,0.40,3,0.44,0.52" \
      --label "血管壁:0.90,0.26,3,0.545,0.36"

--label 格式： `文字:x,y[,格号][,锚点x,锚点y]`
  · x/y  = 格内相对坐标 0~1（x 从左，y 从上）
  · 格号 = 1-based（1 = 第一格）；省略 = 第一格
  · 锚点 = 被标注元素在格内的相对坐标 → 画出引线 + 端点小圆点
          （不给锚点，标签只是飘在旁边的字，读者不知道它说的是哪个东西）

⚠️ 合并图布局不是竖排 n 格：
    n=3 → 上排两格竖（各 505×700）+ 下排一格横（1040×682，整宽）
    n=2 → 上排一格整宽 + 下排一格整宽
    全部落在平台 UI 安全区 y ∈ [220, 1632] 内。
⚠️⚠️ merged_grid_cells() 返回的是 (x0, y0, 宽, 高)，不是 (x0, y0, x1, y1)。
    按 x1/y1 用 ⇒ 第 3 格高度算成 950→682（负数）⇒ 标签全飞到上排两格去。
    必须显式转成 (x0, y0, x0+w, y0+h)。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cjk_font  # noqa: E402

# 白板底色（米黄纸），标签底块用比纸略深的暖色，保证不突兀
PAPER_TINT = (247, 240, 226)
INK = (58, 52, 44)
ACCENT = (176, 74, 58)


def load_font(size: int) -> ImageFont.FreeTypeFont:
    return cjk_font.load_font("bold", size)


def _fallback_cells(w: int, h: int, n: int) -> list[tuple[int, int, int, int]]:
    """merged_regions 不可用时的兜底：按 1080×1920 画布的比例复刻合并布局。

    比例来自 skill 的合并模式常量（安全区顶 220 / 底 288 / 上排行高 700 / 间隙 30）。
    """
    x0 = round(w * 20 / 1080)
    inner_w = round(w * 1040 / 1080)
    top = round(h * 220 / 1920)
    safe_h = round(h * 1412 / 1920)
    top_h = round(h * 700 / 1920)
    gap = round(h * 30 / 1920)
    if n == 1:
        return [(x0, top, inner_w, safe_h)]
    if n == 2:
        return [(x0, top, inner_w, top_h),
                (x0, top + top_h + gap, inner_w, safe_h - gap - top_h)]
    if n == 3:
        cw = (inner_w - gap) // 2
        return [(x0, top, cw, top_h),
                (x0 + cw + gap, top, cw, top_h),
                (x0, top + top_h + gap, inner_w, safe_h - gap - top_h)]
    rest = n - 2
    bw = (inner_w - gap * (rest - 1)) // rest
    cells = [(x0, top, bw, top_h), (x0 + bw + gap, top, bw, top_h)]
    y = top + top_h + gap
    bh = safe_h - gap - top_h
    for i in range(rest):
        cells.append((x0 + i * (bw + gap), y, bw, bh))
    return cells


def grid_cells(w: int, h: int, n: int) -> list[tuple[int, int, int, int]]:
    """合并图的格子坐标，返回 (x0, y0, x1, y1)。

    优先复用 skill 的 merged_grid_cells（单一真源），
    并把它的 (x0, y0, 宽, 高) 显式转成 (x0, y0, x1, y1)。
    """
    import sys as _sys
    _root = Path(__file__).resolve().parent.parent
    if str(_root / "scripts") not in _sys.path:
        _sys.path.insert(0, str(_root / "scripts"))
    try:
        from merged_regions import merged_grid_cells
        return [(c[0], c[1], c[0] + c[2], c[1] + c[3])
                for c in merged_grid_cells(n)]
    except Exception:
        pass
    return [(c[0], c[1], c[0] + c[2], c[1] + c[3])
            for c in _fallback_cells(w, h, n)]


def parse_label(s: str) -> tuple[str, float, float, int | None, float | None, float | None]:
    """`文字:x,y` | `文字:x,y,格号` | `文字:x,y,格号,锚点x,锚点y`

    锚点是**引线指向的元素位置**（格内相对坐标）——
    没有引线，标签就只是飘在旁边的字，读者不知道它标注的是哪个东西。
    """
    parts = s.split(",")
    # ⚠️ 文字和坐标之间用 `:` 分隔，坐标之间用 `,` ——
    #    所以要先把「文字:x」这一段拆开，否则 parts[0] 会变成 "反式脂肪:0.13"。
    head = parts[0]
    if ":" in head:
        head, _, first_coord = head.partition(":")
        parts = [head, first_coord] + parts[1:]
    text = parts[0].strip()
    x = float(parts[1]) if len(parts) > 1 else 0.5
    y = float(parts[2]) if len(parts) > 2 else 0.5
    # ⚠️ 格号支持 1-based（用户习惯）：传 1/2/3 表示第几格，内部转 0-based
    cell = int(parts[3]) if len(parts) > 3 and parts[3].strip() != "" else None
    if cell is not None:
        cell = cell - 1
    ax = float(parts[4]) if len(parts) > 4 and parts[4].strip() != "" else None
    ay = float(parts[5]) if len(parts) > 5 and parts[5].strip() != "" else None
    return text, x, y, cell, ax, ay


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", action="append", default=[],
                    help="文字:x,y[,格号][,锚点x,锚点y]（x/y 为格内相对坐标 0~1）")
    ap.add_argument("--cells", type=int, default=1, help="合并图的总格数")
    ap.add_argument("--font-size", type=int, default=0, help="0 = 按图宽自适应")
    ap.add_argument("--pad", type=int, default=10)
    args = ap.parse_args(argv)

    src = Path(args.image)
    dst = Path(args.out)
    if not src.exists():
        print(f"[err] 图片不存在: {src}", file=sys.stderr)
        return 1
    if not args.label:
        print("[err] 没有 --label", file=sys.stderr)
        return 1

    im = Image.open(src).convert("RGB")
    W, H = im.size
    draw = ImageDraw.Draw(im, "RGBA")
    cells = grid_cells(W, H, args.cells)
    fsize = args.font_size or max(22, int(W * 0.038))

    # 字号按标签字数自适应，短标签不缩太狠
    out_labels = []
    for s in args.label:
        text, x, y, cell, ax, ay = parse_label(s)
        if cell is None:
            cell = 0
        if cell >= len(cells):
            print(f"[err] 格号越界: {s}", file=sys.stderr)
            return 1
        out_labels.append((text, x, y, cell, ax, ay))

    longest = max((t for t, *_ in out_labels), key=len)
    font = load_font(fsize)
    # 若最长标签超出格子 80% 宽度，等比缩小字号
    maxw = int(W * 0.72)
    probe = Image.new("RGB", (10, 10))
    pd = ImageDraw.Draw(probe)
    tw = pd.textlength(longest, font=font)
    if tw > maxw:
        ratio = maxw / tw
        fsize = max(16, int(fsize * ratio))
        font = load_font(fsize)

    for text, x, y, cell, ax, ay in out_labels:
        x0, y0, x1, y1 = cells[cell]
        cw, ch = x1 - x0, y1 - y0
        tb = draw.textbbox((0, 0), text, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        pad = args.pad
        bx = x0 + int(cw * x) - tw // 2
        by = y0 + int(ch * y) - th // 2
        bx = max(x0 + 4, min(bx, x1 - tw - 4))
        by = max(y0 + 4, min(by, y1 - th - 4))
        # ── 引线：从标签框边缘指向被标注的元素（锚点）──
        if ax is not None and ay is not None:
            px = x0 + int(cw * ax)
            py = y0 + int(ch * ay)
            cxp = bx + tw // 2
            cyp = by + th // 2
            # 起点沿方向缩进到框外
            dx, dy = px - cxp, py - cyp
            dist = max((dx * dx + dy * dy) ** 0.5, 1.0)
            sx = cxp + dx / dist * (tw / 2 + pad)
            sy = cyp + dy / dist * (th / 2 + pad / 2)
            draw.line([sx, sy, px, py], fill=ACCENT + (225,), width=max(2, W // 500))
            r = max(4, W // 240)
            draw.ellipse([px - r, py - r, px + r, py + r],
                         fill=ACCENT + (235,), outline=PAPER_TINT + (255,), width=2)
        # 半透明纸色底块 + 深墨描边，风格贴近白板手绘
        draw.rectangle([bx - pad, by - pad // 2, bx + tw + pad, by + th + pad // 2 + 4],
                       fill=PAPER_TINT + (232,), outline=ACCENT + (210,), width=3)
        draw.text((bx, by), text, font=font, fill=INK + (255,))

    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst)
    print(f"✓ 已叠加 {len(out_labels)} 个中文标签 → {dst}")
    for text, x, y, cell, ax, ay in out_labels:
        anchor = "" if ax is None else f" → 引线指向({ax},{ay})"
        print(f"   · 格{cell+1} ({x},{y}) 「{text}」{anchor}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
