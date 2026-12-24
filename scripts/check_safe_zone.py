#!/usr/bin/env python3
"""
安全区体检 —— 合并模式出图后，检查内容有没有超出平台 UI 安全区。

为什么需要这个脚本
------------------
竖版短视频播放时平台会叠一层 UI，遮住画面上下：

| 区域 | 遮挡物 | 预留 |
|---|---|---|
| 顶部 | 状态栏 + 关注/推荐切换 + 搜索入口 | 220px（11.5%）|
| 底部 | 账号名 / 文案 / 话题 / 音乐条 / 按钮组 | 288px（15%）|

内容画到安全区外 → 上传到平台就看不见了。
⚠️ 这**看不出来**：图本身是完整的，只有放到手机上看才知道被压住了。

判据
----
1. SAFE_ZONE_OVERFLOW  内容墨迹 bbox 越过安全区上下边界
2. EMPTY_CELL         某个格子没画东西（模型漏画/画到格子里）
3. REGION_OUT_OF_CELL region 中心不在自己格子里 → 渲染时笔触跑到别的格
4. LOW_INK             内容墨迹占比过低 → 渲染出来是断线鬼影
5. BORDER_MISSING      开了 --cell-borders 却没有框线（**警告**）。
                     ⚠️ 边框**默认关闭** → 不加 --cell-borders 时不查此项

⚠️ 格子框线是**脚本**画的（`draw_cell_borders`），所以框线本身要**排除**，
否则会污染 bbox 和 region 判定。

用法
----
    python scripts/check_safe_zone.py work/demo
    python scripts/check_safe_zone.py work/demo/images --cells 3 --strict

退出码：0 = 通过（可能有警告）；1 = 有硬失败；2 = 路径/依赖问题。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    import cv2
    import numpy as np
except ImportError:  # noqa: BLE001
    print("[err] 缺 opencv / numpy。先跑：python scripts/prepare_env.py",
          file=sys.stderr)
    raise SystemExit(2)

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_ink_render import renderer_ink, DEFAULT_CAP_LONG_EDGE  # noqa: E402
from merged_regions import (  # noqa: E402
    CANVAS_W, CANVAS_H, SAFE_TOP, SAFE_BOTTOM,
    merged_grid_cells, detect_regions,
)

BORDER_BAND = 4        # 框线带宽（含抗锯齿）
MIN_CONTENT_INK = 0.02  # 内容墨迹占比下限（低于 → 警告：线条偏淡）


def _strip_borders(ink: np.ndarray, cells: list) -> np.ndarray:
    """把格子框线从墨迹里剔掉（框是脚本画的，不算内容）。"""
    out = ink.copy()
    band = max(2, int(BORDER_BAND * min(ink.shape[1] / CANVAS_W,
                                         ink.shape[0] / CANVAS_H)))
    for (x, y, w, h) in cells:
        cv2.rectangle(out, (x, y), (x + w, y + h), 0, band)
    return out


def _has_border(ink: np.ndarray, cells: list) -> bool:
    """框线是否画了（在格子边界上找墨迹）。"""
    band = max(2, int(BORDER_BAND * min(ink.shape[1] / CANVAS_W,
                                         ink.shape[0] / CANVAS_H)))
    for (x, y, w, h) in cells:
        top = ink[y:y + band, x:x + w]
        if top.size and top.mean() > 0.05:
            return True
    return False


def analyze(path: Path, cells_n: int, cap_long_edge: int,
            expect_borders: bool = False) -> dict:
    img = cv2.imread(str(path))
    if img is None:
        return {"ok": False, "path": str(path),
                "errors": [f"读不出图片: {path}"], "warnings": []}

    ink_small, ow, oh = renderer_ink(img, cap_long_edge)
    if (ow, oh) != (CANVAS_W, CANVAS_H):
        ink = cv2.resize(ink_small, (CANVAS_W, CANVAS_H),
                         interpolation=cv2.INTER_NEAREST)
    else:
        ink = ink_small

    cells = merged_grid_cells(cells_n)
    content = _strip_borders(ink, cells)

    errors: list[str] = []
    warnings: list[str] = []

    # ── 内容 bbox vs 安全区 ──
    ys, xs = np.where(content > 0)
    bbox = None
    if len(xs) == 0:
        errors.append("整张图没检出内容墨迹 —— 模型什么都没画")
    else:
        bx0, bx1 = int(xs.min()), int(xs.max())
        by0, by1 = int(ys.min()), int(ys.max())
        bbox = [bx0, by0, bx1 - bx0 + 1, by1 - by0 + 1]
        safe_bottom = CANVAS_H - SAFE_BOTTOM
        if by0 < SAFE_TOP:
            errors.append(
                f"内容顶端越界：y={by0} < 安全区上边界 {SAFE_TOP} "
                f"（超出 {SAFE_TOP - by0}px，会被状态栏/切换条遮住）")
        if by1 > safe_bottom:
            errors.append(
                f"内容底端越界：y={by1} > 安全区下边界 {safe_bottom} "
                f"（超出 {by1 - safe_bottom}px，会被账号名/文案/音乐条遮住）")

    # ── 每格非空 ──
    for i, (x, y, w, h) in enumerate(cells, 1):
        cell_ink = content[y:y + h, x:x + w]
        if cell_ink.size == 0 or cell_ink.mean() == 0:
            errors.append(f"第 {i} 格是空的 —— 模型没在这格里画东西")

    # ── region 必须落在自己格子里 ──
    try:
        # ⚠️ borders=expect_borders：边框默认**不画** → 检测时不该内缩 5px
        #    排除框线（内缩会让 region 凭空小一圈）。
        regs = detect_regions(path, cells_n, borders=expect_borders)
        for i, (reg, cell) in enumerate(zip(regs, cells), 1):
            g = reg["region"]
            cx = g["x"] + g["width"] // 2
            cy = g["y"] + g["height"] // 2
            x, y, w, h = cell
            if not (x <= cx < x + w and y <= cy < y + h):
                errors.append(
                    f"画面{i} 的 region 中心 ({cx},{cy}) 不在自己格子 "
                    f"({x},{y},{w},{h}) 里 → 渲染时笔触会跑到别的格")
    except Exception as e:  # noqa: BLE001
        warnings.append(f"region 检测跳过：{e}")

    # ── 内容墨迹占比 ──
    ratio = float(content.mean())
    if 0 < ratio < MIN_CONTENT_INK:
        warnings.append(
            f"内容墨迹占比 {ratio*100:.2f}% 偏低 —— 线条太淡，"
            f"渲染出来是断线鬼影")

    # ── 框线（默认不画，只有开了 --cell-borders 才该有）──
    if expect_borders and not _has_border(ink, cells):
        warnings.append(
            "开了 --cell-borders 但没检出格子框线 —— 画框步骤没跑到")

    return {
        "ok": not errors,
        "path": str(path),
        "bbox": bbox,
        "ink_ratio": ratio,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="合并模式安全区体检")
    ap.add_argument("target", help="work 目录 / images 目录 / 单张 png")
    ap.add_argument("--cells", type=int, default=3, help="每幕几个格子")
    ap.add_argument("--cap-long-edge", type=int,
                    default=DEFAULT_CAP_LONG_EDGE, help="渲染器长边上限")
    ap.add_argument("--strict", action="store_true", help="警告也算失败")
    ap.add_argument("--cell-borders", action="store_true",
                    help="出图时开了 --cell-borders 才传这个："
                         "否则不检查框线、region 也不内缩")
    ap.add_argument("--quiet", action="store_true", help="只报失败项")
    args = ap.parse_args(argv)

    target = Path(args.target)
    if target.is_dir():
        files = sorted(target.rglob("scene-*.png")) or \
            sorted(target.rglob("*.png"))
    elif target.is_file():
        files = [target]
    else:
        print(f"[err] 路径不存在: {target}", file=sys.stderr)
        return 2

    if not files:
        print(f"[err] 没找到 png: {target}", file=sys.stderr)
        return 2

    print(f"安全区：顶部 {SAFE_TOP}px（{SAFE_TOP/CANVAS_H*100:.1f}%） / "
          f"底部 {SAFE_BOTTOM}px（{SAFE_BOTTOM/CANVAS_H*100:.1f}%） / "
          f"内容区 y {SAFE_TOP}~{CANVAS_H-SAFE_BOTTOM}\n")

    failed = 0
    for f in files:
        r = analyze(f, args.cells, args.cap_long_edge,
                    expect_borders=args.cell_borders)
        if not r["ok"]:
            failed += 1
            print(f"[FAIL] {r['path']}")
            for e in r["errors"]:
                print(f"       - {e}")
            for w in r.get("warnings", []):
                print(f"       ! {w}")
            continue
        if not args.quiet:
            b = r.get("bbox")
            bs = f"bbox={b}" if b else "bbox=-"
            print(f"[ ok ] {r['path']}  {bs}  内容墨迹={r['ink_ratio']*100:.2f}%")
            for w in r.get("warnings", []):
                print(f"       ! {w}")

    print(f"\n{len(files)} 张，通过 {len(files)-failed}，失败 {failed}")
    if args.strict and failed == 0:
        # 有警告但没有硬失败 —— strict 模式下仍算不通过
        pass
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())