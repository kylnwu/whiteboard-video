#!/usr/bin/env python3
"""
whiteboard-video — 多画面拼贴（方案B）

**要解决什么**：一个幕只有一幅画时，幕里几句话的信息被压成一张图，
信息密度低。解法是同一幕出 2-3 张**不同主体**的子图，
按文案顺序拼在一张竖版画布上，动画时依次揭示。

**为什么单独出图再拼，而不是一次画多格**：
一次出多格（让模型在一张图里画 3 个小场景）实测不可控——
模型会把三个场景画成重叠的一团，或者比例失衡。
分开出图 → 各自构图可控 → 拼贴时位置由脚本精确控制。

**拼贴同时解决了标注问题**：
拼的时候就知道每个子图落在画布的哪个矩形，
这个矩形直接就是标注的 region —— 不需要自动分割（自动分割在
多主体画面上必失败，见 references/auto-segmentation-limits.md）。

用法：
  python scripts/compose_scene.py --images a.png b.png c.png \\
      --out scene-01.png --layout vertical
  python scripts/compose_scene.py --images a.png b.png c.png \\
      --out scene-01.png --layout grid --regions-out scene-01.regions.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

# 画布底色（跟 gen_image.py 的 PAPER_HEX 一致）
# ⚠️ **必须用 RGB 顺序**。OpenCV 的 imread/imwrite 走 BGR，
# 这里统一按 RGB 存，写盘时再转 BGR。
# （之前按 BGR 写 (245,235,215)，存出来是蓝色；
#   更糟的是 _ink_bbox 用同一个错色判墨迹 → 整张图都被当墨迹 → 裁切失效）
PAPER_HEX_RGB = (245, 235, 215)
PAPER_HEX_BGR = (PAPER_HEX_RGB[2], PAPER_HEX_RGB[1], PAPER_HEX_RGB[0])
# 画布底色（与 gen_image.py 的 PAPER_HEX 一致）
PAPER_HEX = PAPER_HEX_BGR
# 格子之间的留白
GAP = 40
# 每格四周的内边距（让线稿不贴边）
PAD = 30

# ══════════════════════════════════════════════════════════
# 画布安全区（定调）
# ══════════════════════════════════════════════════════════
# 竖版成片里，上下两块区域要留给平台 UI：
#   顶部 150px → 标题区
#   底部 150px → 简介 / 标签区
# 所以画面只能在中间这段画，不能顶天立地。
# ⚠️ 标注阶段 `annotate._pad_region` 会给每个 region 加 23px padding
#    （pad_ratio=0.012 × 1920），所以画面本体要额外让出这 23px，
#    否则**标注框**会溢出安全区（实测底边 1777 > 1770）。
#    标注加回 padding 后正好落在 [150, 1770]。
_ANNOTATE_PAD = 23
# ⚠️⚠️ 平台 UI 安全区 —— **与 merged_regions.SAFE_TOP/SAFE_BOTTOM 保持一致**
#    （2026-11-07 统一：拼贴模式和合并模式用同一套安全区）
#    顶部 220px：状态栏 + 关注/推荐切换 + 搜索入口
#    底部 288px（15%）：账号名 / 文案 / 话题 / 音乐条 / 按钮组
#    ⚠️ 旧值 顶 323 / 底 **173** —— 底部比平台遮挡（288）还少 115px，
#       拼贴成片的底部内容会被平台 UI 压掉。
#    ⚠️ 数值从 merged_regions 导入，避免两处漂移。
try:
    from merged_regions import SAFE_TOP as _SAFE_TOP, SAFE_BOTTOM as _SAFE_BOTTOM
except ImportError:  # 单独跑 compose_scene.py 时的兜底
    _SAFE_TOP, _SAFE_BOTTOM = 220, 288
PLATFORM_SAFE_TOP = _SAFE_TOP
PLATFORM_SAFE_BOTTOM = _SAFE_BOTTOM
TOP_MARGIN = PLATFORM_SAFE_TOP + _ANNOTATE_PAD
BOTTOM_MARGIN = PLATFORM_SAFE_BOTTOM + _ANNOTATE_PAD
# 左右留白（比上下小，画面才显得饱满）
# 同样要 +_ANNOTATE_PAD，理由见上
SIDE_MARGIN = 50 + _ANNOTATE_PAD
# 上排（"上二小"）的可用高度
TOP_ROW_H = 780

# ⚠️ 上排高度也可以被环境变量覆盖（改版面不用改代码）：
#    WB_TOP_MARGIN / WB_BOTTOM_MARGIN / WB_SIDE_MARGIN / WB_TOP_ROW_H
#    例：WB_TOP_MARGIN=450 python scripts/compose_scene.py ...
import os as _os  # noqa: E402


def _env_int(name: str, default: int) -> int:
    try:
        return int(_os.environ[name])
    except (KeyError, ValueError):
        return default


TOP_MARGIN = _env_int("WB_TOP_MARGIN", TOP_MARGIN)
BOTTOM_MARGIN = _env_int("WB_BOTTOM_MARGIN", BOTTOM_MARGIN)
SIDE_MARGIN = _env_int("WB_SIDE_MARGIN", SIDE_MARGIN)
TOP_ROW_H = _env_int("WB_TOP_ROW_H", TOP_ROW_H)


def _load(path: Path) -> np.ndarray:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise SystemExit(f"[err] 读不了图: {path}")
    return img


def _ink_bbox(img: np.ndarray) -> tuple[int, int, int, int] | None:
    """
    找出子图里线稿的包围盒（去掉纸底留白）。

    这样拼贴时能按**内容**对齐，而不是按图片边框对齐——
    否则每个子图四周的空白会累积，画面中间出现大空隙。

    ⚠️ 底色不能写死：出图模型给的纸底不一定是米黄
    （实测是淡蓝白），所以先算出这张图自己的背景色再判墨迹。
    """
    bg = _bg_color(img)
    diff = np.abs(img.astype(np.int16) - bg.astype(np.int16)).sum(axis=2)
    ink = (diff > 90).astype(np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    ys, xs = np.where(ink > 0)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def _bg_color(img: np.ndarray) -> np.ndarray:
    """估计这张图的背景色（出现最多的颜色，量化后取众数）。"""
    flat = img.reshape(-1, 3)
    q = (flat // 8 * 8)
    vals, counts = np.unique(q, axis=0, return_counts=True)
    return vals[counts.argmax()]


def _hex_to_bgr(hex_color: str) -> tuple:
    """#RRGGBB → BGR 三元组（OpenCV 是 BGR，别搞反）。"""
    h = hex_color.strip().lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b, g, r)


def _normalize_bg(img: np.ndarray, target_bgr: tuple | None = None) -> np.ndarray:
    """
    把子图的背景统一换成画布底色。

    **为什么必须做**：出图模型不严格遵守「米黄纸底」——
    实测 qwen-image-3.0-pro 出的图背景是淡蓝白 (BGR 233,246,253)，
    而 STYLE_RULES 要求的是米黄 #F5EBD7 (BGR 215,235,245)。
    直接贴到画布上，每个子图都会带一块明显的异色方块，
    看起来像拼贴失败（实测就是这个问题）。

    做法：算出背景众数 → 把「接近背景色」的像素替换成目标底色。
    阈值放宽到 60，因为纸底有轻微渐变/噪点。
    """
    flat = img.reshape(-1, 3)
    # 取出现次数最多的颜色当背景色（用量化减少噪点影响）
    bg = _bg_color(img)
    diff = np.abs(img.astype(np.int16) - bg.astype(np.int16)).sum(axis=2)
    mask = diff < 60
    out = img.copy()
    out[mask] = target_bgr if target_bgr is not None else PAPER_HEX_BGR
    return out


def _trim(img: np.ndarray) -> np.ndarray:
    """按线稿包围盒裁掉多余纸底。"""
    bb = _ink_bbox(img)
    if bb is None:
        return img
    x0, y0, x1, y1 = bb
    return img[y0:y1 + 1, x0:x1 + 1]


def _thicken(img: np.ndarray, iterations: int = 1) -> np.ndarray:
    """
    把线稿的笔触加粗（形态学膨胀墨迹）。

    **为什么需要**：出图模型的线条粗细不可控（实测偏细），
    而子图拼进画布后会被缩放，线条相对更细 → 画面没份量。

    **为什么不用重新出图**：加粗是纯后处理，
    不消耗 token-plan 额度（明确要求省着用）。

    做法：
      1. 分离墨迹（比背景暗的像素）
      2. 膨胀墨迹 mask
      3. 把「多出来的」部分用**原墨迹的墨色**填回去
         （保持线稿的深灰笔感，不会变成黑块）
    """
    if iterations <= 0:
        return img
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    bg = int(np.median(gray))
    ink = ((gray < bg - 35) * 255).astype(np.uint8)
    if ink.sum() == 0:
        return img
    # 墨迹的平均颜色（保持原来的笔色）
    ink_px = img[ink > 0]
    ink_color = ink_px.mean(axis=0) if len(ink_px) else np.array([60, 60, 60],
                                                                dtype=np.float64)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    grown = cv2.dilate(ink, kernel, iterations=iterations)
    new_ink = ((grown > 0) & (ink == 0))
    out = img.copy()
    out[new_ink] = ink_color.astype(np.uint8)
    return out


# ⚠️⚠️ **新参数一律加在参数列表末尾**。
#    中间插参数 → 所有**位置参数**调用整体错位（canvas_h 会被当成
#    border_gray、layout 会被当成 border_thickness…）→ 调用方全崩。
#    本函数历史上就踩过这个坑（加边框参数时插在 canvas_w 之后）。
def compose(images: list[Path], out: Path, canvas_w: int = 1080,
            canvas_h: int = 1920, layout: str = "vertical",
            regions_out: Path | None = None,
            labels: list[str] | None = None,
            thicken_top: bool = True,
            thicken_iters: int = 0,
            thicken_bottom_iters: int = 0,
            paper_color: str | None = None,
            border_gray: int | None = None,
            border_thickness: int = 2) -> dict:
    """
    把多张子图拼成一张画布。

    layout:
      "vertical"  竖向排列（每格占满宽度）—— 适合 2 个子图
      "grid"      网格（2 个上下、3 个上2下1）—— 适合 3 个子图
      "row"       横向排列 —— 适合 2 个子图且都偏扁

    ⚠️ `paper_color`（hex）：风格模板的底色（默认米黄 #F5EBD7）。
       换风格模板时必须一起传，否则拼贴底色跟画面风格对不上。
    """
    if not images:
        raise SystemExit("[err] 没有子图")

    paper_bgr = _hex_to_bgr(paper_color) if paper_color else PAPER_HEX_BGR
    trimmed = [_trim(_normalize_bg(_load(p), paper_bgr)) for p in images]
    n = len(trimmed)

    # ── 布局：按子图的实际宽高比自适应分组 ──
    # ⚠️ 不能用固定网格：模型出的图宽高比差异极大
    # （实测同一幕里，竖向窄条 w=178 和方形 w=450 并存），
    # 塞进固定格子会留下大片空隙。
    # 做法：先按宽高比把子图分成「横向排」和「纵向排」两组，
    # 再让每组内部等宽/等高，组与组上下堆叠。
    ratios = [im.shape[1] / max(1, im.shape[0]) for im in trimmed]
    n = len(trimmed)
    if layout == "auto":
        # ⚠️ 3 个子图**固定**用「上二下一」（明确要的布局）。
        #    之前按宽高比自适应，实测会在有竖长图时退化成「上一下二」
        #    （幕2/幕4/幕7 都变了），跟用户定的结构不一致。
        #    现在结构固定，个别子图是竖长条就在格子里居中留白 ——
        #    那是素材本身的比例问题，不该用改结构来掩盖。
        if n == 3:
            groups = [[0, 1], [2]]
        elif n == 2:
            groups = [[0], [1]]
        else:
            groups = [list(range(n))]
    elif layout == "vertical":
        groups = [[i] for i in range(n)]
    elif layout == "row":
        groups = [list(range(n))]
    else:  # grid：上2下1
        if n == 2:
            groups = [[0, 1]]
        else:
            groups = [[0, 1], [2]]

    # 计算每组的横向格子（组内平分宽度）
    # ⚠️ cells 必须按**原始子图索引**记录，不能按分组顺序，
    # 否则画面1/2/3 的顺序会跟文案顺序对不上（揭示时序就乱了）。
    cells_by_idx: dict[int, tuple[int, int, int, int]] = {}

    # ══════════════════════════════════════════════════════════
    # 安全区：上下各留 150px（标题区 / 简介标签区），左右各留 50px
    # ══════════════════════════════════════════════════════════
    content_top = TOP_MARGIN
    content_bottom = canvas_h - BOTTOM_MARGIN
    content_h = content_bottom - content_top
    inner_w = canvas_w - 2 * SIDE_MARGIN

    # 每组的「理想高度」= 该组子图按内容比例撑满宽度后需要的高度
    ideal_h = []
    for g in groups:
        if len(g) == 1:
            cw = inner_w
        else:
            cw = (inner_w - GAP * (len(g) - 1)) // len(g)
        # 该组内最"高"的那张决定高度（按宽高比反推）
        need = max(cw / max(0.15, ratios[i]) for i in g)
        ideal_h.append(need)

    # 高度分配：
    #   · 两组（"上二小" + "下三大"）→ 上排固定 TOP_ROW_H，下排吃剩下的
    #   · 一组                    → 全部可用高度
    # ⚠️ 这样下三大会被**压小**并**向上收**，底边严格停在 content_bottom，
    #    底部 150px 留给简介标签区。
    if len(groups) == 2:
        top_h = min(TOP_ROW_H, content_h - GAP - 120)
        heights = [top_h, content_h - GAP - top_h]
    else:
        heights = [content_h]

    y = content_top
    for gi, g in enumerate(groups):
        gh = heights[gi]
        if len(g) == 1:
            cw = inner_w
            cells_by_idx[g[0]] = (SIDE_MARGIN, y, cw, gh)
        else:
            cw = (inner_w - GAP * (len(g) - 1)) // len(g)
            for k, idx in enumerate(g):
                cells_by_idx[idx] = (SIDE_MARGIN + k * (cw + GAP), y, cw, gh)
        y += gh + GAP

    # 按每个格子的实际内容比例缩放（不是固定 fill 比例）
    # 做法：算出该子图在格子内「不被裁切」的最大缩放，
    # 再乘一个 fill 系数（0.92），让图形填满格子但不贴边。
    # ══════════════════════════════════════════════════════════
    # 上二小笔触加粗 —— **在缩放之前**做（关键！）
    # ══════════════════════════════════════════════════════════
    # 为什么必须在缩放前加粗：
    #   panel 原图 1024x1024 → 上排格子 447 宽左右，缩放比 0.5~0.85。
    #   1 次形态学膨胀 = 原图 +1px，缩放后只剩 +0.5~0.85px → 几乎白做。
    #   实测「加粗了但看起来没变粗」就是这个原因。
    # 所以：先在高分辨率上多膨胀几次，再缩放，线宽才留得住。
    if thicken_top and len(groups) >= 2 and thicken_iters > 0:
        for _i in set(groups[0]):
            if _i < len(trimmed):
                trimmed[_i] = _thicken(trimmed[_i], thicken_iters)
    # 下排也加粗（「上二小和下三大线条粗细接近或一致最好」）
    # ⚠️ 实测：下排素材被**放大**进大格子（幕2 panel3 是 246x435 → 填进
    #    934x604，放大 1.33x），但原图线条本身细，放大后也只有 6.6px；
    #    上排是 12.9px —— 差 2 倍，不算「接近」。
    #    所以两边一起加粗，才对得上。
    if len(groups) >= 2 and thicken_bottom_iters > 0:
        for _i in set(groups[1]):
            if _i < len(trimmed):
                trimmed[_i] = _thicken(trimmed[_i], thicken_bottom_iters)

    scaled = []
    for i, im in enumerate(trimmed):
        cx, cy, cw, ch = cells_by_idx[i]
        ih, iw = im.shape[:2]
        fill = 0.96
        scale = min(cw / iw, ch / ih) * fill
        nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
        resized = cv2.resize(im, (nw, nh), interpolation=cv2.INTER_AREA)
        # 居中放进格子
        ox = cx + (cw - nw) // 2
        oy = cy + (ch - nh) // 2
        scaled.append((resized, ox, oy, nw, nh))

    # ══════════════════════════════════════════════════════════
    # 上二小笔触加粗（上排的线偏细、没份量）
    # ══════════════════════════════════════════════════════════
    # 只加粗**上排**（第一组）：下排是大幅主图，线条本来就粗。
    if thicken_top and len(groups) >= 2 and thicken_iters > 0:
        top_set = set(groups[0])
        for i in top_set:
            if i < len(scaled):
                resized, ox, oy, nw, nh = scaled[i]
                # 缩放后只补半次（主要加粗已在缩放前做完）
                scaled[i] = (_thicken(resized, max(1, thicken_iters // 2)),
                             ox, oy, nw, nh)

    # 画布底色跟风格模板走（换风格时整张画的底色要跟着变）
    canvas = np.full((canvas_h, canvas_w, 3), paper_bgr, dtype=np.uint8)
    regions = []

    for i, (resized, ox, oy, nw, nh) in enumerate(scaled):
        canvas[oy:oy + nh, ox:ox + nw] = resized
        # ⚠️ 格子边框 —— **默认不画**（用户拍板：无边框更协调）。
        #    给 border_gray 才画；灰度 170 = 浅灰细框（原图可见分格，
        #    渲染器也会当墨迹画出框线）。与合并模式同一套开关语义。
        if border_gray is not None:
            cv2.rectangle(canvas, (ox, oy), (ox + nw - 1, oy + nh - 1),
                          (border_gray, border_gray, border_gray),
                          border_thickness)
        regions.append({
            "index": i,
            "region": {"x": int(ox), "y": int(oy),
                       "width": int(nw), "height": int(nh)},
            "label": (labels[i] if labels and i < len(labels) else f"画面{i+1}"),
        })

    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), canvas)
    print(f"[compose] {n} 个子图 -> {out} ({canvas_w}x{canvas_h})")
    for r in regions:
        rg = r["region"]
        print(f"   {r['label']}: x={rg['x']} y={rg['y']} "
              f"w={rg['width']} h={rg['height']}")

    if regions_out:
        regions_out.parent.mkdir(parents=True, exist_ok=True)
        regions_out.write_text(json.dumps(
            {"canvas": {"width": canvas_w, "height": canvas_h},
             "regions": regions}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        print(f"[compose] 区域坐标 -> {regions_out}")
    return {"regions": regions, "canvas": {"width": canvas_w, "height": canvas_h}}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="多画面拼贴（方案B）")
    p.add_argument("--images", nargs="+", required=True, help="子图路径")
    p.add_argument("--out", required=True, help="输出拼贴图")
    p.add_argument("--layout", default="auto",
                   choices=["auto", "vertical", "grid", "row"],
                   help="拼贴布局：auto=按子图宽高比自适应（推荐）")
    p.add_argument("--canvas-w", type=int, default=1080)
    p.add_argument("--canvas-h", type=int, default=1920)
    p.add_argument("--regions-out", help="输出区域坐标 JSON")
    p.add_argument("--labels", nargs="*", help="每个子图的标签")
    p.add_argument("--no-thicken", action="store_true",
                   help="不给上排加粗笔触")
    p.add_argument("--thicken-bottom-iters", type=int, default=0,
                   help="下排加粗次数（默认 0 —— 参数扫描实测 "
                        "上0/下0 时上下排行宽比 1.04，最接近一致）")
    p.add_argument("--thicken-iters", type=int, default=0,
                   help="上排笔触加粗的膨胀次数（默认 1）")
    p.add_argument("--border-gray", type=int, default=None,
                   help="格子边框灰度（0=黑 255=白）。⚠️ 默认**不画边框**"
                        "（用户拍板：无边框更协调）；给值才画")
    p.add_argument("--border-thickness", type=int, default=2,
                   help="格子边框线宽（px）")
    args = p.parse_args(argv)

    imgs = [Path(x) for x in args.images]
    for x in imgs:
        if not x.exists():
            print(f"[err] 子图不存在: {x}", file=sys.stderr)
            return 1
    # ⚠️ 全部用**关键字**传参 —— 位置参数一改就全错位（加参数时踩过）。
    compose(imgs, Path(args.out),
            canvas_w=args.canvas_w,
            canvas_h=args.canvas_h,
            layout=args.layout,
            regions_out=(Path(args.regions_out) if args.regions_out else None),
            labels=args.labels,
            thicken_top=not args.no_thicken,
            thicken_iters=args.thicken_iters,
            thicken_bottom_iters=args.thicken_bottom_iters,
            border_gray=args.border_gray,
            border_thickness=args.border_thickness)
    return 0


if __name__ == "__main__":
    sys.exit(main())
