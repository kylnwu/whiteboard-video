#!/usr/bin/env python3
"""
whiteboard-video — 出图水印检测（可选自动重出）

背景（2026-10-27 实测）：
`wan2.7-image-pro` 偶尔会在画面角落长出一个圆形印记（水印），
即使请求里传了 `watermark: false` 也压不住——参数是正确透传的
（hook SDK payload 确认），属模型随机行为。
`qwen-image-3.0-pro` 实测 4/4 干净。

这个脚本做**保守检测**：只报「疑似」，不做像素级判定，
宁可漏报也不误杀（误杀 = 白白重出一张）。

判定思路：
  1. 把图切成 4 个角落区域（各占宽/高的 ~22%）
  2. 在角落里找**近圆形**的暗色连通块（轮廓面积/外接矩形面积比 高，
     且长宽比接近 1）
  3. 圆形度达标 + 尺寸合理 + 位置在角落 → 判为疑似水印

注意：真正的画面主体（比如角落的盆栽）也是暗色团块，
所以必须靠「圆形度 + 尺寸上限」双重约束，不能只看「角落有暗块」。

用法：
  python scripts/detect_watermark.py --image a.png
  python scripts/detect_watermark.py --image a.png --json
  python scripts/detect_watermark.py --dir work/images      # 批量
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

# 角落区域占整图的比例（宽/高）
CORNER_W = 0.22
CORNER_H = 0.22
# 轮廓圆形度阈值：轮廓面积 / minEnclosingCircle 面积
#
# ⚠️ 2026-10-27 实测踩坑：不能用「连通块面积 / 外接矩形面积」判圆形。
# 那个指标（实心度）对**空心圆环**只有 0.08-0.10 —— 环的面积本来就只有
# 外接矩形的 ~8%。实测手绘水印圆章、实心圆盘、粗环，圆形度全是 0.07-0.10，
# 而直方图阈值 0.62 会把它们全部漏掉（正样本 0 命中）。
# 正确判据是「**轮廓本身**接近圆形」：轮廓面积 / 最小外接圆面积。
#
# 阈值 0.75 的来历（实测标定）：
#   真水印圆章  → 圆形度 0.98
#   方形物体    → 圆形度 0.65
#   细长竖条    → 长宽比先被挡掉
#   干净图      → 无连通块
# 取 0.75 留足余量：正样本 0.98 稳稳过，方块 0.65 稳稳不过。
CIRCULARITY_MIN = 0.75
# 长宽比容忍（1.0 = 正圆）
ASPECT_TOL = 1.45
# 水印直径占图短边的合理范围（太小是噪点，太大是主体）
MIN_DIAM_RATIO = 0.04
MAX_DIAM_RATIO = 0.32


def _ink_mask(bgr: np.ndarray) -> np.ndarray:
    """
    提取「墨迹」掩码。

    跟渲染器（stream_render）同一套思路：自适应阈值 + 反色。
    这样检测到的团块和渲染器会当成线条的团块一致。
    """
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    th = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 15, 10
    )
    # th: 背景白(255) 墨迹黑(0) —— 取反得墨迹白
    return (th < 128).astype(np.uint8)


def detect_circular_in_region(mask: np.ndarray, short_side: int) -> list[dict]:
    """
    在给定掩码里找**圆形**的墨迹结构。

    ⚠️ 关键：不能用「连通块面积 / 外接矩形面积」当圆形度。
    实测（2026-10-27）：空心圆环的该指标只有 0.08-0.10 —— 环的面积本来
    就只有外接矩形的 ~8%，所有真水印都会被漏掉。

    正确做法：取连通块的**轮廓**，用 `cv2.minEnclosingCircle` 求最小外接圆，
    圆形度 = 轮廓面积 / 外接圆面积。圆环的轮廓就是圆，圆形度接近 1。
    """
    found: list[dict] = []
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, 8)
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]
        if area < 20:
            continue
        w = stats[i, cv2.CC_STAT_WIDTH]
        h = stats[i, cv2.CC_STAT_HEIGHT]
        if w == 0 or h == 0:
            continue
        aspect = max(w, h) / min(w, h)
        if aspect > ASPECT_TOL:
            continue

        # 取该连通块的轮廓，算「轮廓 vs 最小外接圆」
        comp = (labels == i).astype(np.uint8)
        contours, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL,
                                       cv2.CHAIN_APPROX_NONE)
        if not contours:
            continue
        cnt = max(contours, key=cv2.contourArea)
        contour_area = cv2.contourArea(cnt)
        if contour_area < 20:
            continue
        (cx, cy), radius = cv2.minEnclosingCircle(cnt)
        if radius < 4:
            continue
        circle_area = np.pi * radius * radius
        circularity = contour_area / circle_area if circle_area > 0 else 0.0
        if circularity < CIRCULARITY_MIN:
            continue

        # 尺寸：直径占图短边的比例
        diam = (2 * radius) / float(short_side)
        if not (MIN_DIAM_RATIO <= diam <= MAX_DIAM_RATIO):
            continue

        found.append({
            "area": int(area),
            "w": int(w),
            "h": int(h),
            "circularity": round(circularity, 3),
            "aspect": round(aspect, 3),
            "diamRatio": round(diam, 3),
            "cx": int(cx),
            "cy": int(cy),
        })
    return found


def detect(image_path: Path) -> dict:
    """返回检测结果字典。"""
    bgr = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if bgr is None:
        return {"image": str(image_path), "error": "无法读取图片"}
    h, w = bgr.shape[:2]
    short_side = min(h, w)
    ink = _ink_mask(bgr)

    cw = max(8, int(w * CORNER_W))
    ch = max(8, int(h * CORNER_H))
    # 四个角落（左上/右上/左下/右下），各取 w×h 的矩形
    regions = {
        "top_left": ink[0:ch, 0:cw],
        "top_right": ink[0:ch, w - cw:w],
        "bottom_left": ink[h - ch:h, 0:cw],
        "bottom_right": ink[h - ch:h, w - cw:w],
    }

    hits = []
    for name, mask in regions.items():
        for blob in detect_circular_in_region(mask, short_side):
            hits.append({"corner": name, **blob})

    return {
        "image": str(image_path),
        "size": [w, h],
        "suspect": len(hits) > 0,
        "hits": hits,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="检测出图角落水印（疑似）")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--image", help="单张图片")
    g.add_argument("--dir", help="目录（批量检测 *.png）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args(argv)

    if args.image:
        results = [detect(Path(args.image))]
    else:
        d = Path(args.dir)
        files = sorted(p for p in d.glob("*.png")
                       if "preview" not in p.name and "elements" not in p.name)
        results = [detect(p) for p in files]

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return 0

    flagged = 0
    for r in results:
        if r.get("error"):
            print(f"  [err] {r['image']}: {r['error']}")
            continue
        if r["suspect"]:
            flagged += 1
            for hit in r["hits"]:
                print(f"  [疑似水印] {Path(r['image']).name}  角落={hit['corner']} "
                      f"圆形度={hit['circularity']} 长宽比={hit['aspect']} "
                      f"直径占比={hit['diamRatio']}")
        else:
            print(f"  [ok] {Path(r['image']).name}  无疑似水印")
    print(f"\n检查 {len(results)} 张，疑似 {flagged} 张")
    return 0


if __name__ == "__main__":
    sys.exit(main())
