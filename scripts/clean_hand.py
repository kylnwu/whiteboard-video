#!/usr/bin/env python3
"""
whiteboard-video — 清理笔尖素材上的文字（几何法）

背景：上游 assets/drawing-hand.png 的笔杆上印着作者标识「江哥是老登啊」。
上游 SKILL 的规则是：除非用户明确要求保留笔杆标识，否则按「无文字画面」
处理。

为什么用几何法而不是逐像素 inpaint：
  按阈值挑文字笔画会漏（部分笔画灰度偏高，阈值 110 挑不干净），
  留下淡淡的字形残影；inpaint 半径调大又会啃坏笔杆边缘。
  几何法直接**把笔杆中段整条填成笔杆本色**，干净且可控。

做法：
  1. 用「低饱和 + 高亮度」找出白色笔杆掩码
  2. 对笔杆做长条形态学闭运算，填上文字造成的缺口
  3. 求笔杆的主轴方向（PCA），沿轴向取中段区域
  4. 把该区域内所有非笔杆颜色的像素（= 文字）替换为笔杆本色
  5. 轻度高斯模糊消除接缝

输出：clean-hand.png
用法：
  python scripts/clean_hand.py --in vendor/assets/drawing-hand.png --out assets/clean-hand.png
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np


def _imread_any(path: str | Path, flags: int = cv2.IMREAD_UNCHANGED) -> np.ndarray | None:
    """
    读图，保留 alpha 通道。

    ⚠️ 必须用 IMREAD_UNCHANGED：drawing-hand.png 是带透明背景的 PNG，
    用 IMREAD_COLOR 读会把透明区域填成黑色，存回去就成了「黑底矩形块」
    （实测踩过：渲染出来笔尖周围是一大块黑）。
    """
    p = Path(path)
    data = np.frombuffer(p.read_bytes(), dtype=np.uint8)
    return cv2.imdecode(data, flags)


def _imwrite(path: str | Path, img: np.ndarray) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError(f"编码失败: {p}")
    p.write_bytes(buf.tobytes())


def _split_alpha(img: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    """拆成 (BGR, alpha)。没有 alpha 通道时返回 (img, None)。"""
    if img.ndim == 3 and img.shape[2] == 4:
        return img[:, :, :3].copy(), img[:, :, 3].copy()
    return img, None


def _merge_alpha(bgr: np.ndarray, alpha: np.ndarray | None) -> np.ndarray:
    """把 alpha 拼回去。"""
    if alpha is None:
        return bgr
    return np.dstack([bgr, alpha])


def clean_hand(src: Path, dst: Path, verbose: bool = True) -> Path:
    raw = _imread_any(src)
    if raw is None:
        raise RuntimeError(f"读不了图片: {src}")
    img, alpha = _split_alpha(raw)
    out = img.copy()

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1].astype(np.int32)
    val = hsv[:, :, 2].astype(np.int32)

    # 笔杆白：低饱和 + 高亮度
    rod = ((sat < 50) & (val > 150)).astype(np.uint8)

    # 形态学闭运算：把文字造成的缺口补上，得到连续的笔杆形状
    # 用一个「长条」核，顺着笔杆方向
    rod_closed = cv2.morphologyEx(rod, cv2.MORPH_CLOSE,
                                  cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)),
                                  iterations=2)
    # 开运算去掉手部肤色边缘的误判
    rod_clean = cv2.morphologyEx(rod_closed, cv2.MORPH_OPEN,
                                  cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
                                  iterations=1)

    if rod_clean.sum() == 0:
        if verbose:
            print("[err] 找不到笔杆，无法清理", file=sys.stderr)
        _imwrite(dst, _merge_alpha(out, alpha))
        return dst

    # 笔杆本色（白色区域的中位色）
    rod_color = np.median(img[rod_clean > 0], axis=0)

    # 找最大连通区域 = 笔杆主体
    # ⚠️ 不能只用最大连通域：白色笔杆被手和棕色笔帽切成好几块，
    #   最大块往往只是笔杆的一小段（实测）。这里用「每列白像素 >= 8」
    #   的列集合定义笔杆范围，更符合"笔杆是一条横贯的长条"这个事实。
    rod_main = rod.copy()

    # PCA 求笔杆主轴
    ys, xs = np.nonzero(rod_main)
    if len(xs) == 0:
        if verbose:
            print("[err] 笔杆掩码为空", file=sys.stderr)
        _imwrite(dst, _merge_alpha(out, alpha))
        return dst
    pts = np.stack([xs, ys], axis=1).astype(np.float64)
    mean = pts.mean(axis=0)
    centered = pts - mean
    cov = np.cov(centered.T)
    eigvals, eigvecs = np.linalg.eigh(cov)
    axis = eigvecs[:, int(np.argmax(eigvals))]      # 主轴方向
    proj = centered @ axis                          # 沿主轴的投影

    # 主轴区间
    p_lo, p_hi = float(proj.min()), float(proj.max())
    span = p_hi - p_lo

    # 文字在笔杆的**中段**（两端是棕色笔帽和笔尖，不是白杆）
    # 逐列检查：白色笔杆在每一列的中位数
    white_cols: list[int] = []
    for c in range(img.shape[1]):
        col = rod_main[:, c]
        if col.sum() > 20:
            white_cols.append(c)
    if len(white_cols) < 10:
        if verbose:
            print("[err] 笔杆太窄，跳过", file=sys.stderr)
        _imwrite(dst, _merge_alpha(out, alpha))
        return dst

    c_lo, c_hi = white_cols[0], white_cols[-1]
    # 文字区：白杆列范围的 12%~88%（避开两端棕色部件）
    t_lo = c_lo + int((c_hi - c_lo) * 0.12)
    t_hi = c_lo + int((c_hi - c_lo) * 0.88)

    # ── 逐列找笔杆的上下边界，边界内的非白色像素 = 文字 ──
    # 不用连通域/形态学：白色笔杆被手和棕色笔帽切成多块，
    # 最大连通域根本不是笔杆（实测）。
    # 逐列分析最稳：每一列取白色像素的 min/max 行，中间夹着的
    # 非白色像素就是要抹掉的文字。
    text_mask = np.zeros_like(rod_main)
    cols_with_rod: list[int] = []
    for c in range(img.shape[1]):
        rows = np.nonzero(rod_main[:, c])[0]
        if rows.size < 8:
            continue
        cols_with_rod.append(c)
        r0, r1 = int(rows[0]), int(rows[-1])
        # 该列内、非白色的像素 → 文字
        seg = rod_main[r0:r1 + 1, c]
        holes = np.nonzero(seg == 0)[0]
        for h in holes:
            text_mask[r0 + h, c] = 1

    if not cols_with_rod:
        if verbose:
            print("[err] 找不到笔杆列", file=sys.stderr)
        _imwrite(dst, _merge_alpha(out, alpha))
        return dst

    c_lo, c_hi = cols_with_rod[0], cols_with_rod[-1]
    # 文字区：白杆列范围的 15%~85%（避开两端棕色部件）
    t_lo = c_lo + int((c_hi - c_lo) * 0.15)
    t_hi = c_lo + int((c_hi - c_lo) * 0.85)

    # 限制在文字所在的列区间内
    col_limit = np.zeros_like(text_mask)
    col_limit[:, t_lo:t_hi + 1] = 1
    text_mask = (text_mask & col_limit).astype(np.uint8)

    if text_mask.sum() == 0:
        if verbose:
            print("[..] 没检测到笔杆文字，原样复制")
        _imwrite(dst, _merge_alpha(out, alpha))
        return dst

    if verbose:
        print(f"[..] 笔杆列 {c_lo}-{c_hi}，文字区 {t_lo}-{t_hi}，"
              f"命中 {int(text_mask.sum())} 像素")

    # ── 终极方案：把笔杆中段整条重绘成纯白 ──
    # 前面的"填充+模糊"会留下淡浮雕（文字轮廓的凸起痕迹，
    # 肉眼看得出"是老登啊"的形状）。既然笔杆本来就是一根
    # 规整的白色圆柱，直接沿主轴重绘一条纯白带子最干净。
    #
    # 做法：
    #   1. 沿主轴对每一列，取白色像素的上下边界
    #   2. 用这些边界的中位数拟合出一条**直线**（笔杆是直的）
    #   3. 在直线两侧各留一点余量，重绘成纯白
    #   4. 保留笔杆原有的浅色边缘高光

    # 收集每列的白色上下边界
    tops: list[tuple[int, int]] = []
    bots: list[tuple[int, int]] = []
    for c in range(img.shape[1]):
        rows = np.nonzero(rod_main[:, c])[0]
        if rows.size < 8:
            continue
        tops.append((c, int(rows[0])))
        bots.append((c, int(rows[-1])))
    if len(tops) < 20:
        if verbose:
            print("[err] 笔杆列不足，跳过重绘", file=sys.stderr)
        _imwrite(dst, _merge_alpha(out, alpha))
        return dst

    # 拟合直线：上边界 top(c) = a*c + b
    tc = np.array([t[0] for t in tops], dtype=np.float64)
    tv = np.array([t[1] for t in tops], dtype=np.float64)
    bc = np.array([t[0] for t in bots], dtype=np.float64)
    bv = np.array([t[1] for t in bots], dtype=np.float64)
    a_top, b_top = np.polyfit(tc, tv, 1)
    a_bot, b_bot = np.polyfit(bc, bv, 1)

    # 宽度中位数
    widths = [b[1] - t[1] for t, b in zip(tops, bots)]
    w_med = int(np.median(widths))

    repaint = np.zeros_like(rod_main)
    for c in range(img.shape[1]):
        t = int(round(a_top * c + b_top))
        b = int(round(a_bot * c + b_bot))
        # 往内收一点，别盖到笔杆边缘高光
        inset = max(2, w_med // 12)
        t += inset
        b -= inset
        if b - t < 4:
            continue
        repaint[t:b + 1, c] = 1

    # 只重绘文字所在列区间
    col_limit = np.zeros_like(repaint)
    col_limit[:, t_lo:t_hi + 1] = 1
    repaint = (repaint & col_limit).astype(np.uint8)

    fixed = out.copy()
    white = np.array([253, 253, 253], dtype=np.uint8)
    fixed[repaint > 0] = white

    # 极轻的模糊，让重绘区和原笔杆无缝衔接
    blur = cv2.GaussianBlur(fixed, (7, 7), 0)
    seam = cv2.dilate(repaint, np.ones((9, 9), np.uint8))
    seam = (seam > 0) & (repaint == 0)
    if seam.any():
        fixed[seam] = blur[seam]

    _imwrite(dst, _merge_alpha(fixed, alpha))
    if verbose:
        print(f"[ok] 已清理笔杆文字 → {dst}")
    return dst


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="清理笔尖素材笔杆上的文字（几何法）")
    p.add_argument("--in", dest="inp", required=True, help="输入素材 png")
    p.add_argument("--out", help="输出 png（默认覆盖输入）")
    p.add_argument("--inplace", action="store_true", help="直接覆盖输入")
    args = p.parse_args(argv)

    src = Path(args.inp)
    if not src.exists():
        print(f"[err] 文件不存在: {src}", file=sys.stderr)
        return 1
    dst = Path(args.out) if args.out else src
    if not args.out and not args.inplace:
        print("[err] 请给 --out 或 --inplace", file=sys.stderr)
        return 1
    try:
        clean_hand(src, dst)
    except RuntimeError as e:
        print(f"[err] {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
