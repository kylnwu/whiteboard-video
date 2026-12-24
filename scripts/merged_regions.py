#!/usr/bin/env python3
"""
合并模式（一次出图画 N 格）的 region 检测。

⚠️ 为什么需要这个：
分开出图模式下，region 是 `compose_scene` 拼贴时**按内容精确算出**的
（每格的墨迹 bbox）。合并模式下没有拼贴这一步 —— 模型直接在一张
1080×1920 画布上画了 N 个小场景，脚本必须**自己从图里找**每个场景的位置。

做法：
1. 按固定布局把画布切成 N 个格子（上二下一大）
2. 每个格子内单独做墨迹 bbox 检测（在格子范围内找，不是全图找）
3. bbox 与格子取交集 + 加 padding

⚠️ 为什么先按格子再找 bbox，而不是全图找连通块：
  - 合并模式下场景可能挨得很近，全图连通块会把两个场景粘一起
  - 格子是**已知**的（布局固定）→ 格子内找 bbox 天然分开
  - 模型把场景画偏了 → bbox 会贴近格边 → 仍然能定位到

⚠️ 为什么不直接用格子当 region：
  渲染器按 region 分配笔触时长；格子比实际内容大 → 空白区空转 →
  画面看起来"卡住"。所以要用 bbox 收紧。

⚠️ 已知限制：模型如果画了跨格的元素（合并模式的主要失败模式），
  检测会不准 → 所以合并模式必须配「分离规则」强指令 + 出图后人工看。

用法：
    python scripts/merged_regions.py <合并图.png> [--n 3] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

# ⚠️ 与 compose_scene.py 的布局常量保持一致（那边是拼贴，这边是检测）
CANVAS_W, CANVAS_H = 1080, 1920
_ANNOTATE_PAD = 23
TOP_MARGIN = 300 + _ANNOTATE_PAD
BOTTOM_MARGIN = 150 + _ANNOTATE_PAD
SIDE_MARGIN = 50 + _ANNOTATE_PAD
TOP_ROW_H = 780
GAP = 40

# ══════════════════════════════════════════════════════════════
# ⚠️⚠️ 平台 UI 安全区（合并模式专用）—— 2026-11-07 用户反馈加的
# ══════════════════════════════════════════════════════════════
# 竖版短视频平台在播放时会叠一层 UI，遮住画面上下：
#   - 顶部：状态栏 + 「关注/推荐」切换 + 搜索入口  ≈ 220px
#   - 底部：账号名 / 文案 / 话题 / 音乐条 / 按钮组  ≈ 380px
# 数据来源（两处一致量级）：
#   - 抖音实测：顶部 220px、底部 380px（中央文字安全区 1080×1320）
#   - 四平台统一保守值：顶部 10%(192px)、底部 24%(461px)
# ⚠️ **底部比顶部遮挡更多** —— 而拼贴模式用的 BOTTOM_MARGIN 只有 173px，
#    底部内容会被平台 UI 压掉。
#
# ⚠️ **底部按用户拍板取 15%（288px），不用 24%**（2026-11-07）：
#    24%(461px) 是四平台并集的极端保守值，单发抖音用不着留那么多 ——
#    画面会被压得太小。15% 是抖音实测值(380px)再收紧一点。
# ⚠️ 顶部 220px（11.5%）保持不变 —— 状态栏+切换条是硬遮挡。
#
# ⚠️ 合并模式按安全区排布格子（3 格都在安全区内），而不是铺满整张画布。
SAFE_TOP = 220
SAFE_BOTTOM = 288          # 15% of 1920
SAFE_CONTENT_H = CANVAS_H - SAFE_TOP - SAFE_BOTTOM      # 1412
# 合并模式在安全区内的格子高度分配：
#   上排两格竖 = 700，下排一格横 = 1412 - 30(GAP) - 700 = 682
# ⚠️ 上排不能沿用 TOP_ROW_H=780（那是铺满 1920 时的分配）——
#    安全区只有 1412 高，780 + 30 + 602 会让下排宽格偏矮。
MERGED_TOP_ROW_H = 700


def safe_zone_ratio() -> dict:
    """安全区占比（写进 prompt 用 —— 模型对比例比对像素敏感）。"""
    return {
        "top": round(SAFE_TOP / CANVAS_H, 4),        # 0.1146
        "bottom": round(SAFE_BOTTOM / CANVAS_H, 4),  # 0.1979
        "content_h": SAFE_CONTENT_H,
        "content_h_ratio": round(SAFE_CONTENT_H / CANVAS_H, 4),  # 0.6875
    }



def merged_grid_cells(n: int = 3) -> list[tuple[int, int, int, int]]:
    """
    **合并模式**的格子定义（按平台 UI 安全区排布，不是铺满画布）。

    ⚠️ 为什么不用 `grid_cells()`：那个是**拼贴模式**的规则
    （铺满 1920，TOP_MARGIN=323 / BOTTOM_MARGIN=173），
    会让内容顶到画面上下边缘 → 被平台 UI 遮住。

    ⚠️ 合并模式：3 格全部落在安全区 y ∈ [220, 1632]（高 1412）内：
      - 上排两格竖：各 505×700（左右各留 20px 间隙）
      - 下排一格横：1040×682
    """
    x0 = 20
    inner_w = CANVAS_W - 2 * x0                     # 1040
    content_top = SAFE_TOP                           # 220
    gap = 30
    if n == 1:
        # ⚠️ 2026-12-01 单图居中（变格数图）：一格占满整个安全区，
        #    模型画**一幅**完整插画，落在画面正中。
        return [(x0, content_top, inner_w, SAFE_CONTENT_H)]
    if n == 3:
        top_h = MERGED_TOP_ROW_H                      # 700
        cw = (inner_w - gap) // 2
        return [
            (x0, content_top, cw, top_h),
            (x0 + cw + gap, content_top, cw, top_h),
            (x0, content_top + top_h + gap, inner_w,
             SAFE_CONTENT_H - gap - top_h),
        ]
    if n == 2:
        top_h = MERGED_TOP_ROW_H
        return [
            (x0, content_top, inner_w, top_h),
            (x0, content_top + top_h + gap, inner_w,
             SAFE_CONTENT_H - gap - top_h),
        ]
    top_h = MERGED_TOP_ROW_H
    rest = n - 2
    bw = (inner_w - gap * (rest - 1)) // rest
    cells = [(x0, content_top, bw, top_h),
             (x0 + bw + gap, content_top, bw, top_h)]
    y = content_top + top_h + gap
    bh = SAFE_CONTENT_H - gap - top_h
    for i in range(rest):
        cells.append((x0 + i * (bw + gap), y, bw, bh))
    return cells


def fit_to_safe_zone(img_path: Path,
                     pad_ratio: float = 0.02) -> dict:
    """
    **后处理兜底**：把画面内容等比缩放 + 居中到安全区内。

    ⚠️ 为什么要这一层：prompt 里说了「内容画在中央 69% 高度」，
    但模型对比例的执行精度有限（可能画到 80% 或 60%）。
    这一层用**墨迹 bbox 实测**内容范围，再做几何修正 —— 不靠猜。

    ⚠️ **只缩不放**（内容已经在安全区内时不动），
    避免白白损失像素（缩放会让线变淡，见 §7.5）。

    ⚠️ 返回实际做了什么，供调用方记录。
    """
    img = cv2.imread(str(img_path))
    if img is None:
        raise FileNotFoundError(img_path)
    h, w = img.shape[:2]
    flat = img.reshape(-1, 3)
    q = (flat // 8 * 8)
    vals, counts = np.unique(q, axis=0, return_counts=True)
    bg = vals[counts.argmax()].astype(np.int16)
    diff = np.abs(img.astype(np.int16) - bg).sum(axis=2)
    ink = (diff > 90).astype(np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    ys, xs = np.where(ink > 0)
    if len(xs) == 0:
        return {"action": "no-ink", "scale": 1.0}

    bx0, bx1 = int(xs.min()), int(xs.max())
    by0, by1 = int(ys.min()), int(ys.max())
    bw, bh = bx1 - bx0 + 1, by1 - by0 + 1

    safe_top = SAFE_TOP
    safe_bottom = CANVAS_H - SAFE_BOTTOM
    safe_h = safe_bottom - safe_top
    pad = int(safe_h * pad_ratio)

    # 内容已完全落在安全区内 → 什么都不做（保住像素）
    if by0 >= safe_top + pad and by1 <= safe_bottom - pad:
        return {"action": "already-safe", "scale": 1.0,
                "bbox": [bx0, by0, bw, bh]}

    scale = min((safe_h - 2 * pad) / bh, (CANVAS_W - 2 * 40) / bw)
    new_w = max(1, int(round(bw * scale)))
    new_h = max(1, int(round(bh * scale)))
    if scale >= 1.0:
        scale = 1.0
        new_w, new_h = bw, bh

    crop = img[by0:by1 + 1, bx0:bx1 + 1]
    resized = cv2.resize(crop, (new_w, new_h), interpolation=cv2.INTER_AREA)
    canvas = np.full((h, w, 3), bg.astype(np.uint8), dtype=np.uint8)
    # 水平居中，垂直居中在安全区内
    ox = (w - new_w) // 2
    oy = safe_top + (safe_h - new_h) // 2
    oy = max(0, min(oy, h - new_h))
    ox = max(0, min(ox, w - new_w))
    canvas[oy:oy + new_h, ox:ox + new_w] = resized
    cv2.imwrite(str(img_path), canvas)
    return {"action": "rescaled", "scale": round(scale, 4),
            "bbox": [bx0, by0, bw, bh], "placed": [ox, oy, new_w, new_h]}


def draw_cell_borders(img_path: Path, n: int = 3,
                      color_bgr: tuple = (170, 170, 170),
                      thickness: int = 2,
                      regions: list[dict] | None = None,
                      padding: int = 10) -> dict:
    """
    **后处理**：在每个格子的位置画一圈**浅灰细边框**（漫画分格感）。

    ⚠️ 为什么不用 prompt 让模型画边框：
    实测 v7 —— 明确要求 "each cell is enclosed by a thin light-grey
    rectangular border" 之后，模型**根本没画**，而且画质从 6.30% 掉到
    5.59%（边框指令稀释了「粗黑轮廓线」和「环境细节」）。
    ⚠️ v3 有边框是模型**自发**画的，不可靠。
    → 边框改由脚本画：**100% 可靠 + 不占 prompt 预算 + 不稀释画质**。

    ⚠️ **颜色要浅**（默认 BGR 170 ≈ 浅灰）：渲染器用
    `adaptiveThreshold(..., C=10)` 找墨迹，浅灰框线**不会**被当笔画，
    所以原图有分格感、渲染时不干扰。
    ⚠️ 想要「成片里有漫画格黑框」→ 把 color_bgr 调深（如 (90,90,90)），
    但那会让渲染器沿着框线画一圈黑边，⚠️ 会脏。

    ⚠️ 画在**格子边界**上（不是内容 bbox），且要在
    `fit_to_safe_zone` **之后**画 —— 否则缩放后框和内容错位。
    """
    img = cv2.imread(str(img_path))
    if img is None:
        raise FileNotFoundError(img_path)

    if regions:
        # ✅ 按**每格实际内容 bbox** 画框 —— 贴着画走，不会被内容穿框。
        # ⚠️ padding：墨迹 bbox 不含淡色晕染（水彩/彩铅风格），
        #    不外扩会把边缘的浅色切在框外 → 外扩 10px。
        boxes = []
        for reg in regions:
            g = reg["region"]
            x = max(0, int(g["x"]) - padding)
            y = max(0, int(g["y"]) - padding)
            w = min(img.shape[1] - x, int(g["width"]) + padding * 2)
            h = min(img.shape[0] - y, int(g["height"]) + padding * 2)
            boxes.append((x, y, w, h))
            cv2.rectangle(img, (x, y), (x + w, y + h), color_bgr, thickness)
        mode = "content-bbox"
    else:
        for (x, y, w, h) in merged_grid_cells(n):
            cv2.rectangle(img, (x, y), (x + w, y + h), color_bgr, thickness)
            boxes.append((x, y, w, h))
        mode = "fixed-grid"

    cv2.imwrite(str(img_path), img)
    return {"cells": n, "color_bgr": list(color_bgr),
            "thickness": thickness, "mode": mode, "boxes": boxes}


def grid_cells(n: int = 3) -> list[tuple[int, int, int, int]]:
    """
    布局格子 → [(x, y, w, h), ...]（与 compose_scene 的分组规则一致）。

    n=3 → 上二小（2 格）+ 下三大（1 格）
    n=2 → 上一下大
    """
    inner_w = CANVAS_W - 2 * SIDE_MARGIN
    content_top = TOP_MARGIN
    content_h = CANVAS_H - BOTTOM_MARGIN - content_top

    if n == 3:
        top_h = min(TOP_ROW_H, content_h - GAP - 120)
        cw = (inner_w - GAP) // 2
        return [
            (SIDE_MARGIN, content_top, cw, top_h),
            (SIDE_MARGIN + cw + GAP, content_top, cw, top_h),
            (SIDE_MARGIN, content_top + top_h + GAP, inner_w,
             content_h - GAP - top_h),
        ]
    if n == 2:
        top_h = min(TOP_ROW_H, content_h - GAP - 120)
        return [
            (SIDE_MARGIN, content_top, inner_w, top_h),
            (SIDE_MARGIN, content_top + top_h + GAP, inner_w,
             content_h - GAP - top_h),
        ]
    # n>=4：上二 + 下面均分
    top_h = min(TOP_ROW_H, content_h - GAP - 120)
    rest = n - 2
    bw = (inner_w - GAP * (rest - 1)) // rest
    cells = [
        (SIDE_MARGIN, content_top, (inner_w - GAP) // 2, top_h),
        (SIDE_MARGIN + (inner_w - GAP) // 2 + GAP, content_top,
         (inner_w - GAP) // 2, top_h),
    ]
    bh = content_h - GAP - top_h
    for i in range(rest):
        cells.append((SIDE_MARGIN + i * (bw + GAP),
                      content_top + top_h + GAP, bw, bh))
    return cells


def _bg_color(img: np.ndarray) -> np.ndarray:
    flat = img.reshape(-1, 3)
    q = (flat // 8 * 8)
    vals, counts = np.unique(q, axis=0, return_counts=True)
    return vals[counts.argmax()]


def ink_bbox_in(img: np.ndarray, cell: tuple[int, int, int, int],
                inset: int = 0) -> tuple[int, int, int, int] | None:
    """
    在 cell 范围内找墨迹包围盒（返回画布绝对坐标）。

    ⚠️ inset：把检测区域**向内缩**几像素。
    原因：`draw_cell_borders()` 画的框线正好在格子边界上，
    检测时会把框线当成墨迹 → bbox 变成整格 → region 失去意义。
    ⚠️ inset=5 足以切掉 2px 宽的框线。
    """
    x0, y0, w, h = cell
    x1, y1 = min(x0 + w, img.shape[1]), min(y0 + h, img.shape[0])
    if inset:
        x0 = min(x0 + inset, x1)
        y0 = min(y0 + inset, y1)
        x1 = max(x1 - inset, x0)
        y1 = max(y1 - inset, y0)
    sub = img[y0:y1, x0:x1]
    if sub.size == 0:
        return None
    bg = _bg_color(sub)
    diff = np.abs(sub.astype(np.int16) - bg.astype(np.int16)).sum(axis=2)
    ink = (diff > 90).astype(np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    ys, xs = np.where(ink > 0)
    if len(xs) == 0:
        return None
    return (int(x0 + xs.min()), int(y0 + ys.min()),
            int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))


def detect_regions(img_path: Path, n: int = 3,
                   pad: int = 8, safe: bool = True,
                   borders: bool = True) -> list[dict]:
    """
    从合并图里检测 N 个 region。

    返回 [{"label": "画面1", "region": {x,y,width,height}, "cell": {...},
            "fill": 0.72}, ...]

    ⚠️ safe=True（默认）用 **merged_grid_cells()**（按平台 UI 安全区排布）；
    safe=False 用旧的 grid_cells()（铺满画布，兼容老图）。
    ⚠️ borders=True（默认）检测时内缩 5px，排除 draw_cell_borders 画的框线。
    """
    img = cv2.imread(str(img_path))
    if img is None:
        raise FileNotFoundError(img_path)
    if img.shape[1] != CANVAS_W or img.shape[0] != CANVAS_H:
        img = cv2.resize(img, (CANVAS_W, CANVAS_H),
                         interpolation=cv2.INTER_AREA)
    cells = merged_grid_cells(n) if safe else grid_cells(n)
    # ⚠️ inset=5：排除 draw_cell_borders 画的框线（框线在格子边界上，
    #    不排掉的话 bbox 会变成整格 → region 失去意义）
    inset = 5 if borders else 0
    out = []
    for i, cell in enumerate(cells, 1):
        bb = ink_bbox_in(img, cell, inset=inset)
        if bb is None:
            # 格子是空的 → region 用整格（兜底，渲染时不会有笔触）
            x, y, w, h = cell
            out.append({"label": f"画面{i}",
                        "region": {"x": x, "y": y, "width": w, "height": h},
                        "cell": {"x": x, "y": y, "width": w, "height": h},
                        "fill": 0.0, "empty": True})
            continue
        x, y, w, h = bb
        # 加 padding（与 annotate._pad_region 的思路一致：框住笔触）
        x = max(0, x - pad)
        y = max(0, y - pad)
        w = min(CANVAS_W - x, w + 2 * pad)
        h = min(CANVAS_H - y, h + 2 * pad)
        fill = (w * h) / max(1, cell[2] * cell[3])
        out.append({"label": f"画面{i}",
                    "region": {"x": x, "y": y, "width": w, "height": h},
                    "cell": {"x": cell[0], "y": cell[1],
                             "width": cell[2], "height": cell[3]},
                    "fill": round(fill, 3)})
    return out


def normalize_merged_image(img_path: Path, paper_hex: str = "#F5EBD7",
                           ) -> Path:
    """
    合并图的背景归一化（只换底色，不拼贴）。

    ⚠️ 出图模型**不严格遵守**「米黄纸底」—— 实测 qwen 给的图背景是淡蓝白
    (BGR 233,246,253)，而画布要的是米黄 #F5EBD7 (BGR 215,235,245)。
    直接用会让整幕底色和画布对不上。

    做法同 compose_scene._normalize_bg：把背景众数替换成目标底色。
    """
    img = cv2.imread(str(img_path))
    if img is None:
        raise FileNotFoundError(img_path)
    # ⚠️ hex 要按 **16 进制** 解析 —— int("D7") 会抛 ValueError
    #    （#F5EBD7 的 B 分量就是 "D7"，十进制解析必炸）
    h = paper_hex.strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"paper_hex 必须是 6 位 hex（RRGGBB），收到: {paper_hex!r}")
    target = np.array([int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)],
                      dtype=np.uint8)

    # 背景众数（整图，不分格）—— 合并图三格底色应该一致
    flat = img.reshape(-1, 3)
    q = (flat // 8 * 8)
    vals, counts = np.unique(q, axis=0, return_counts=True)
    bg = vals[counts.argmax()].astype(np.int16)

    diff = np.abs(img.astype(np.int16) - bg).sum(axis=2)
    mask = (diff <= 30).astype(np.uint8)
    # 膨胀一点，避免只换掉纯底色、留下边缘杂色
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    out = img.copy()
    out[mask > 0] = target
    cv2.imwrite(str(img_path), out)
    return img_path


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="合并图的 region 检测")
    p.add_argument("image", help="合并图路径")
    p.add_argument("--n", type=int, default=3, help="格数（默认 3）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args(argv)

    regs = detect_regions(Path(args.image), args.n)
    if args.json:
        print(json.dumps({"elements": regs}, ensure_ascii=False, indent=2))
    else:
        for r in regs:
            g = r["region"]
            print(f"  {r['label']}: x={g['x']:>4} y={g['y']:>4} "
                  f"w={g['width']:>4} h={g['height']:>4}  "
                  f"占格 {r['fill']:.0%}" + ("  ⚠️ 空格子" if r.get("empty") else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
