#!/usr/bin/env python3
"""
封面卡片**平衡度体检**（量化，不靠肉眼）

查三件事：
  ① 画布比例是不是目标比例（视频号封面 3:4 = 1080×1440，用户拍板）
  ② 轮廓线上下左右**内缩是否平衡**（用户明确要求：不能上窄下宽 / 上宽下窄）
  ③ 四个角的**圆角半径**是否一致

⚠️ 这不是「审美判断」，是**几何量**：
   用户挑出「上窄下宽」的时候，光靠看图容易改歪 →
   必须先把「差多少 px」量出来，改完再量一次，才知道有没有真改好。

用法：
    .venv/bin/python scripts/check_cover_balance.py <card.png> [更多.png]
    .venv/bin/python scripts/check_cover_balance.py --ratio 1080x1440 <card.png>
退出码：0 = 平衡；1 = 不平衡

⚠️ 目标比例跟 `make_cover_cards.CANVAS_PRESETS` 的**默认 preset**保持一致
   （换 preset 时这里也要跟着改，否则体检会误报）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

# 目标比例（视频号封面 = 3:4 = 1080×1440，用户拍板）
TARGET_W, TARGET_H = 1080, 1440

# 平衡阈值（px）—— 参考图实测：左/右差 1~3px、上/下差 0~11px（360 宽小格）
# 换算到 1080 宽 → 允许 12px 以内
TOL_H = 12.0
TOL_V = 12.0
# 角半径一致性：参考图四角目视一致 → 允许 15% 差异
TOL_CORNER = 0.15


def _border_pixels(path: Path) -> tuple[np.ndarray, int, int]:
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(int)
    H, W, _ = a.shape
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    # 深棕色线（低饱和 + 偏暗）；排除彩色贴纸
    dark = (mx < 200) & ((mx - mn) < 40)
    return dark, W, H


def measure_insets(path: Path) -> dict:
    """量四条边的内缩（px）。"""
    dark, W, H = _border_pixels(path)
    Ls, Rs, Ts, Bs = [], [], [], []
    for y in range(40, H - 40, 5):
        xs = np.where(dark[y])[0]
        if len(xs):
            Ls.append(int(xs.min()))
            Rs.append(int(W - 1 - xs.max()))
    for x in range(40, W - 40, 5):
        ys = np.where(dark[:, x])[0]
        if len(ys):
            Ts.append(int(ys.min()))
            Bs.append(int(H - 1 - ys.max()))
    if not (Ls and Ts):
        return {}
    f = lambda v: float(np.median(np.array(v, dtype=float)))
    return {"L": f(Ls), "R": f(Rs), "T": f(Ts), "B": f(Bs),
            "L_rng": (min(Ls), max(Ls)), "R_rng": (min(Rs), max(Rs)),
            "T_rng": (min(Ts), max(Ts)), "B_rng": (min(Bs), max(Bs)),
            "W": W, "H": H}


def measure_corners(path: Path) -> dict:
    """量四个角的圆弧半径（用角部暗线的包围盒近似）。"""
    dark, W, H = _border_pixels(path)
    out = {}
    box = 130
    for name, (x0, y0) in (("TL", (0, 0)), ("TR", (W - box, 0)),
                           ("BL", (0, H - box)), ("BR", (W - box, H - box))):
        reg = dark[y0:y0 + box, x0:x0 + box]
        ys, xs = np.where(reg)
        if len(xs) == 0:
            out[name] = 0.0
            continue
        # 角部暗线的最大跨度（横+纵）≈ 2*半径 的量级
        out[name] = float(max(xs.max() - xs.min(), ys.max() - ys.min()))
    return out


def check(path: Path, target_ratio: tuple[int, int]) -> tuple[bool, list[str]]:
    errs: list[str] = []
    m = measure_insets(path)
    if not m:
        return False, [f"{path.name}: 没扫到轮廓线"]
    W, H = m["W"], m["H"]

    # ① 比例
    if (W, H) != target_ratio:
        errs.append(f"比例错：{W}×{H}，应为 {target_ratio[0]}×{target_ratio[1]}"
                    f"（视频号封面 3:4 = 1080×1440）")

    # ② 平衡度
    dh = abs(m["L"] - m["R"])
    dv = abs(m["T"] - m["B"])
    print(f"  {path.name} ({W}×{H})")
    print(f"    左内缩 {m['L']:6.1f} {str(m['L_rng']):>12}   "
          f"右内缩 {m['R']:6.1f} {str(m['R_rng']):>12}   差 {dh:5.1f}px")
    print(f"    上内缩 {m['T']:6.1f} {str(m['T_rng']):>12}   "
          f"下内缩 {m['B']:6.1f} {str(m['B_rng']):>12}   差 {dv:5.1f}px")
    if dh > TOL_H:
        errs.append(f"左右不平衡：差 {dh:.1f}px（阈值 {TOL_H:.0f}）")
    if dv > TOL_V:
        errs.append(f"上下不平衡：差 {dv:.1f}px（阈值 {TOL_V:.0f}）")

    # ③ 角半径一致性
    c = measure_corners(path)
    vals = [v for v in c.values() if v > 0]
    if len(vals) == 4:
        lo, hi = min(vals), max(vals)
        print(f"    角跨度 TL {c['TL']:.0f} TR {c['TR']:.0f} "
              f"BL {c['BL']:.0f} BR {c['BR']:.0f}  → 极差 {hi-lo:.0f}px")
        if (hi - lo) / max(1.0, hi) > TOL_CORNER:
            errs.append(f"四角宽窄不一致：极差 {hi-lo:.0f}px "
                        f"（相对差 {(hi-lo)/max(1.0,hi)*100:.0f}%）")
    return not errs, errs


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    target = (TARGET_W, TARGET_H)
    if argv and argv[0] == "--ratio":
        wh = argv[1].lower().split("x")
        target = (int(wh[0]), int(wh[1]))
        argv = argv[2:]
    if not argv:
        print(__doc__)
        return 2
    all_ok = True
    for a in argv:
        p = Path(a)
        ok, errs = check(p, target)
        for e in errs:
            print(f"    ❌ {e}")
        print(f"    {'✓ 平衡' if ok else '✗ 不平衡'}")
        all_ok = all_ok and ok
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
