#!/usr/bin/env python3
"""
whiteboard-video — 构图体检：量化检查线稿主体在竖版画布里的占比。

为什么需要这个脚本：判断「画面空不空」不能靠肉眼。肉眼看「好像有点空」
没有记忆点，也无法比较两次出图的差异；而且模型是按**物体真实比例**画的——
「一辆自行车」在 9:16 竖版里只占画面高度 22%，上下各空 35%，
手机上就是一条细带浮在空白纸上，看不出在讲什么。

这个脚本把「墨迹像素的包围盒」算出来，直接给数字：
  宽占比    = 主体包围盒宽 / 画布宽
  高占比    = 主体包围盒高 / 画布高
  垂直中心  = 主体包围盒中心的 y 位置（0=顶，1=底）
  上/下留白 = 主体到画布上下边的空隙比例

判定阈值（竖版 9:16 手机屏幕）：
  宽占比    0.55 - 0.85
  高占比    0.45 - 0.85
  垂直中心  0.40 - 0.60
  上/下留白 各 0.05 - 0.30

用法：
  python scripts/check_composition.py work/demo/images
  python scripts/check_composition.py work/demo/images --strict
  python scripts/check_composition.py a.png b.png

--strict：任何一张超出阈值就退出码 1（可挂脚本门禁）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 暖米黄旧纸底（与 gen_image.py 的 PAPER_HEX 一致），BGR 顺序
PAPER_BGR = (215, 235, 245)
# 与纸底的差异超过这个值就当墨迹
INK_THRESH = 90

# 判定阈值
W_RATIO_MIN, W_RATIO_MAX = 0.55, 0.85
H_RATIO_MIN, H_RATIO_MAX = 0.45, 0.85
CENTER_Y_MIN, CENTER_Y_MAX = 0.40, 0.60
GAP_MIN, GAP_MAX = 0.05, 0.30


def analyze(path: Path) -> dict:
    import cv2
    import numpy as np

    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise SystemExit(f"[err] 读不了图片: {path}")
    h, w = img.shape[:2]

    # 纸底色 → 墨迹掩码（逐像素与纸底色的距离）
    target = np.array(PAPER_BGR, dtype=np.int16)
    diff = np.abs(img.astype(np.int16) - target).sum(axis=2)
    ink = (diff > INK_THRESH).astype(np.uint8) * 255
    # 去掉网格线等淡像素，保留明显笔迹
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    if int((ink > 0).sum()) == 0:
        return {"file": path.name, "canvas": f"{w}x{h}", "ink_px": 0,
                "bbox": None, "issues": ["画面里没有墨迹（可能出图失败）"]}

    ys, xs = np.where(ink > 0)
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    bw, bh = x1 - x0 + 1, y1 - y0 + 1

    w_ratio = bw / w
    h_ratio = bh / h
    center_y = (y0 + y1) / 2 / h
    top_gap = y0 / h
    bottom_gap = (h - y1) / h

    issues: list[str] = []
    if not (W_RATIO_MIN <= w_ratio <= W_RATIO_MAX):
        issues.append(
            f"宽占比 {w_ratio:.2f} 超出 [{W_RATIO_MIN}, {W_RATIO_MAX}]"
            + ("（主体太窄，手机上看不清）" if w_ratio < W_RATIO_MIN
               else "（主体过宽，可能裁到画布边）"))
    if not (H_RATIO_MIN <= h_ratio <= H_RATIO_MAX):
        issues.append(
            f"高占比 {h_ratio:.2f} 超出 [{H_RATIO_MIN}, {H_RATIO_MAX}]"
            + ("（主体太小，像一条细带浮在空白纸上）" if h_ratio < H_RATIO_MIN
               else "（主体过满，画面塞不下）"))
    if not (CENTER_Y_MIN <= center_y <= CENTER_Y_MAX):
        issues.append(f"垂直中心 {center_y:.2f} 超出 [{CENTER_Y_MIN}, {CENTER_Y_MAX}]")
    for label, gap in (("上留白", top_gap), ("下留白", bottom_gap)):
        if not (GAP_MIN <= gap <= GAP_MAX):
            issues.append(f"{label} {gap:.2f} 超出 [{GAP_MIN}, {GAP_MAX}]")

    return {
        "file": path.name, "canvas": f"{w}x{h}",
        "ink_px": int((ink > 0).sum()),
        "bbox": (x0, y0, x1, y1),
        "w_ratio": w_ratio, "h_ratio": h_ratio, "center_y": center_y,
        "top_gap": top_gap, "bottom_gap": bottom_gap,
        "issues": issues,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="白板线稿构图体检")
    p.add_argument("paths", nargs="+", help="图片文件或目录")
    p.add_argument("--strict", action="store_true",
                   help="超出阈值就退出码 1")
    args = p.parse_args(argv)

    files: list[Path] = []
    for raw in args.paths:
        pth = Path(raw)
        if pth.is_dir():
            files.extend(sorted(pth.glob("*.png")))
        elif pth.is_file():
            files.append(pth)
        else:
            print(f"[warn] 路径不存在: {raw}", file=sys.stderr)
    if not files:
        print("[err] 没有可检查的图片", file=sys.stderr)
        return 2

    print(f"{'文件':<18}{'尺寸':<12}{'宽占比':>8}{'高占比':>8}"
          f"{'垂直中心':>10}{'上留白':>9}{'下留白':>9}")
    print("-" * 78)
    bad = 0
    for f in files:
        r = analyze(f)
        if not r.get("bbox"):
            print(f"{r['file']:<18} {r['canvas']:<12} 无墨迹")
            bad += 1
            for msg in r.get("issues", []):
                print(f"    [问题] {msg}")
            continue
        print(f"{r['file']:<18}{r['canvas']:<12}{r['w_ratio']:>8.2f}"
              f"{r['h_ratio']:>8.2f}{r['center_y']:>10.2f}"
              f"{r['top_gap']:>9.2f}{r['bottom_gap']:>9.2f}")
        for msg in r["issues"]:
            print(f"    [问题] {msg}")
        if r["issues"]:
            bad += 1

    print()
    print(f"检查 {len(files)} 张，超标 {bad} 张")
    if bad:
        print("→ 修法：给该幕的提示词加/改 composition 字段"
              "（怎么把主体填满竖版），重出该张图。")
        print("  常见情况：主体天生横扁（自行车、桌子）→ 换成竖直形态"
              "（飞轮、竖立的架子）。")
    if args.strict and bad:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
