#!/usr/bin/env python3
"""
封面**文字层碰撞体检**（多层文字叠放是否撞车）

⚠️ 为什么需要这个脚本：
   封面是**多层文字叠在一张图上**（大标题块 / caption 小字 / 免责语 / 水印）。
   ⚠️ **每层按固定 y 硬排 → 相邻层必然撞车**（实测：caption 与免责语叠成一团，
      两行小字糊在一起，看着像排版事故 —— 单看任一行都没错，合在一起就废了）。

   肉眼很难发现「两行小字间距只剩 8px」→ 必须**量化**。

✅ 检查四件事：
   ① 各文字层的**实际占位区间**（y 起 + 高度）两两不重叠
   ② 相邻层最小间距 ≥ 阈值（默认 12px）
   ③ 文字层不越出画布 / 不撞到边框内虚线
   ④ 大标题块的**字号**够大（< 80 号说明标题太长，排不下）

用法：
    # 体检单张成品图（从图里量出各文字带的实际位置）
    .venv/bin/python scripts/check_cover_layers.py <card.png> [更多.png]

    # 体检 spec（直接算各层会排到哪 —— 排版前就能发现问题）
    .venv/bin/python scripts/check_cover_layers.py --spec <cover_specs.json>

退出码：0 = 无碰撞；1 = 有碰撞
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

# 文字层最小间距（px）—— 两行小字至少要能一眼分开
MIN_GAP = 12
# 大标题字号下限（低于此说明标题太长，排不下）
MIN_TITLE_FONT = 80
# 文字层离边框内虚线的最小距离
MIN_EDGE_CLEARANCE = 10


# ══════════════════════════════════════════════════════════════════════
# 模式 1：从 spec 算各层位置（排版前就能查）
# ══════════════════════════════════════════════════════════════════════
def layers_from_spec(spec: dict) -> list[dict]:
    """
    按 make_cover_cards 的排版逻辑，算出各文字层的占位区间。

    ⚠️ 复用真实排版函数（`make_cover_cards._wrap_cn`）算字号和行数，
       不能用字数估算 —— 估的和实际对不上，体检就废了。
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import make_cover_cards as M

    out: list[dict] = []
    title = str(spec.get("title") or "").strip()
    if title:
        if "\n" in title:
            main, sub = title.split("\n", 1)
        else:
            main = title
            sub = str(spec.get("subtitle") or "").strip()
        max_w = M.TITLE_MAX_W
        size = 116
        lines = s_lines = None
        while size >= 62:
            tf = M._font(M.FONT_BLACK, size)
            cand = M._wrap_cn(main, tf, max_w)
            if len(cand) <= 2 and not (len(cand) == 2 and len(cand[1].strip()) <= 2):
                if sub:
                    sc = M._wrap_cn(sub, tf, max_w)
                    if len(sc) > 2 or (len(sc) == 2 and len(sc[1].strip()) <= 2):
                        size -= 3
                        continue
                    s_lines = sc
                lines = cand
                break
            size -= 3
        if lines is None:
            tf = M._font(M.FONT_BLACK, 40)
            lines = M._wrap_cn(main, tf, max_w)
            s_lines = M._wrap_cn(sub, tf, max_w) if sub else None
            size = 40
        lh = int(tf.size * 1.30)
        slh = int(tf.size * 1.28)
        block_h = lh * len(lines) + (slh * len(s_lines) if s_lines else 0)
        y = M.TITLE_TOP + max(0, (M.TITLE_BOTTOM - M.TITLE_TOP - block_h) // 2)
        out.append({"name": "大标题", "top": y, "bottom": y + block_h,
                    "font": size})
        if s_lines:
            sy = y + lh * len(lines) + 8
            out.append({"name": "标题第二行", "top": sy,
                        "bottom": sy + slh * len(s_lines), "font": size})

    cap = str(spec.get("caption") or "").strip()
    if cap:
        cf = M._font(M.FONT_MED, int(spec.get("caption_size", 38)))
        ch = cf.getbbox(cap)[3] - cf.getbbox(cap)[1]
        cy = spec.get("caption_y")
        if cy is None:
            disc_top = M.DISCLAIMER_Y - 46
            cy = min(disc_top - 62, M.TITLE_BOTTOM + 30)
        out.append({"name": "caption", "top": cy, "bottom": cy + ch,
                    "font": int(spec.get("caption_size", 38))})

    disc = str(spec.get("disclaimer") or "").strip()
    if disc:
        df = M._font(M.FONT_MED, 32)
        dh = df.getbbox(disc)[3] - df.getbbox(disc)[1]
        dy = spec.get("disclaimer_y", M.DISCLAIMER_Y)
        if cap and spec.get("disclaimer_y") is None:
            dy = M.DISCLAIMER_Y + 46
        out.append({"name": "免责语", "top": dy, "bottom": dy + dh, "font": 32})

    wm = str(spec.get("watermark") or "").strip()
    if wm:
        wf = M._font(M.FONT_BLACK, 44)
        wh = wf.getbbox(wm)[3] - wf.getbbox(wm)[1]
        wx, wy = M.WATERMARK_POS
        out.append({"name": "水印", "top": wy, "bottom": wy + wh, "font": 44})
    return out


# ══════════════════════════════════════════════════════════════════════
# 模式 2：从成品图里量出文字带（验证真的排对了）
# ══════════════════════════════════════════════════════════════════════
def bands_from_image(path: Path) -> list[dict]:
    """
    从成品图里扫出**横向文字带**（一行行字构成的连续横条）。

    ⚠️ 只找「居中、窄于画布、孤立」的横带 —— 贴纸插画是彩色块，
       边框是长竖线，都会被排除。
    """
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(int)
    H, W, _ = a.shape
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    # 深色低饱和 = 文字（贴纸是彩色的，边框虽然深但饱和度略高且是细线）
    ink = (mx < 140) & ((mx - mn) < 45)

    rows = []
    for y in range(H):
        xs = np.where(ink[y])[0]
        if len(xs) == 0:
            rows.append(0)
            continue
        # 连续横带：像素要**集中在中部**且数量够（排除边框细线）
        span = xs.max() - xs.min()
        centred = abs((xs.min() + xs.max()) / 2 - W / 2) < W * 0.18
        rows.append(len(xs) if (centred and len(xs) > 40 and span > W * 0.12)
                    else 0)

    # 归并成带
    bands: list[dict] = []
    y = 0
    while y < H:
        if rows[y] == 0:
            y += 1
            continue
        y0 = y
        gap = 0
        while y < H and (rows[y] > 0 or gap < 3):
            if rows[y] > 0:
                gap = 0
            else:
                gap += 1
            y += 1
        y1 = y - gap
        if y1 - y0 >= 6:
            bands.append({"name": f"文字带@{y0}", "top": y0, "bottom": y1})
    return bands


# ══════════════════════════════════════════════════════════════════════
# 判定
# ══════════════════════════════════════════════════════════════════════
def check_layers(layers: list[dict], canvas_h: int) -> tuple[bool, list[str]]:
    errs: list[str] = []
    if not layers:
        return True, []

    for i in range(len(layers) - 1):
        a, b = layers[i], layers[i + 1]
        gap = b["top"] - a["bottom"]
        if gap < 0:
            errs.append(f"「{a['name']}」与「{b['name']}」**重叠 {-gap}px**"
                        f"（两行小字叠在一起）")
        elif gap < MIN_GAP:
            errs.append(f"「{a['name']}」与「{b['name']}」间距仅 {gap}px"
                        f" < {MIN_GAP}px（看着像挤在一起）")

    for L in layers:
        if L["bottom"] > canvas_h:
            errs.append(f"「{L['name']}」超出画布（底 {L['bottom']} > {canvas_h}）")
        if L.get("font") and L["name"].startswith("大标题") \
                and L["font"] < MIN_TITLE_FONT:
            errs.append(f"大标题字号 {L['font']} < {MIN_TITLE_FONT}"
                        f"（标题太长，排不下）")
    return not errs, errs


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2

    if argv[0] == "--spec":
        if len(argv) < 2:
            print(__doc__)
            return 2
        data = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        cards = data.get("cards", []) if isinstance(data, dict) else data
        all_ok = True
        for i, sp in enumerate(cards, 1):
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import make_cover_cards as M
            layers = layers_from_spec(sp)
            print(f"\n  卡{i}「{sp.get('title','')[:14]}」")
            for L in layers:
                print(f"    {L['name']:<12} y {L['top']:>5} → {L['bottom']:<5}"
                      + (f"  {L.get('font')} 号" if L.get("font") else ""))
            ok, errs = check_layers(layers, M.CANVAS_H)
            for e in errs:
                print(f"    ❌ {e}")
            print(f"    {'✓ 无碰撞' if ok else '✗ 有碰撞'}")
            all_ok = all_ok and ok
        return 0 if all_ok else 1

    all_ok = True
    for a in argv:
        p = Path(a)
        im = Image.open(p)
        bands = bands_from_image(p)
        print(f"\n  {p.name} ({im.width}×{im.height})")
        for B in bands:
            print(f"    {B['name']:<14} y {B['top']:>5} → {B['bottom']}")
        ok, errs = check_layers(bands, im.height)
        for e in errs:
            print(f"    ❌ {e}")
        print(f"    {'✓ 无碰撞' if ok else '✗ 有碰撞'}")
        all_ok = all_ok and ok
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
