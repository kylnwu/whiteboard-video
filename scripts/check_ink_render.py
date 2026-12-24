#!/usr/bin/env python3
"""
墨迹体检 —— 用**渲染器的真实算法**检查出图能不能被渲染成白板线稿。

为什么需要这个脚本
------------------
「原图看着挺好」≠「渲染出来是白板线稿」。渲染器找墨迹靠的是：

    color_img = cv2.resize(image_bgr, (out_w, out_h), interpolation=cv2.INTER_AREA)
    gray      = cv2.cvtColor(color_img, cv2.COLOR_BGR2GRAY)
    thresh_map = cv2.adaptiveThreshold(gray, 255, GAUSSIAN_C, BINARY, 15, 10)
    ink_pixels  = thresh_map < ink_threshold        # ink_threshold = 10

**浅铅笔线认不出，深粗线才认得出** → 线条太淡时渲染出来是「断线的鬼影」。

⚠️ `check_composition.py` 里的 `INK_THRESH = 90`（BGR 三通道差）是**另一套**
   判据，**不能**拿它当渲染器的标准。本脚本复刻渲染器的算法。

硬失败信号（只有这 3 条，其余全是体检项）
------------------------------------------
1. SOLID_BLOCK  大面积实心墨块 → 淡色块/色块被误判成墨迹 → 渲染成实心色块人
2. CROSS_LINE   横贯/纵贯全图的细墨线 → 分隔线被误判 → 画面被划一刀
3. BLANK_INK    墨迹占比过低 → 画面几乎是空的 → 渲染出来什么都没有

⚠️⚠️ **墨迹占比高、线条笔数少 = 只报 WARN，不拦。**
它们是**体检项**（§I28）：重出与否由**表达层**（画面有没有把文案那句话说清楚）
和**观感层**（构图/主体/风格统一/意境）决定。
拿单一数字当判据 ⇒ 会推出「指标变绿、图变差」的越出越差。

⚠️⚠️ 还有一个**体检项：LOW_STROKES（画面画得空）**
------------------------------------------------------------------
**墨迹占比（面积）判断不了「画面满不满」** —— 占比的分母含大片留白：
一幅「线条细但铺满画面」的图占比低，一幅「只有几条粗线」的图占比反而高。

实测 12 幕，用户点名「墨量不够」的 6 幕：

| 用户点名的弱幕 | 线条笔数 | 墨迹占比 | 没问题的幕 | 线条笔数 | 墨迹占比 |
|---|---|---|---|---|---|
| 幕9 | **930** | 3.42% | 幕3 | **2065** | 5.49% |
| 幕10 | **1035** | 3.15% | 幕12 | **2737** | 6.18% |
| 幕7 | **1038** | 3.62% | 幕11 | **2805** | 4.92% |
| 幕8 | **1113** | 4.88% | 幕5 | **3910** | 7.15% |
| 幕6 | **1192** | 5.05% | 幕2 | **4569** | 6.46% |
| 幕1 | **1206** | 4.43% | 幕4 | **6503** | 8.79% |

→ 弱幕**全部 < 1250**，好幕**全部 > 2000**（占比完全对不上）。
**成片观感取决于笔触条数**（每条线变成一笔），所以量**连通块数**才对。

⚠️ 本脚本的 `renderer_ink()` 已经把图缩到渲染器实际尺寸，
所以这里量到的连通块数就是渲染器会画出的笔触数。
⚠️ `--ignore-cell-borders` 会剔掉框线，笔数可能**略降** —— 阈值已留余量。

⚠️ CROSS_LINE 用**连通域 bbox**判定，不扫行/扫列统计 ——
   门的竖边、积木投影恰好落在扫描行上时，扫行统计会误报（实测踩过：
   统计出 4.83% 的「横线」，裁图放大确认是门边+投影，**误报**）。

用法
----
    python scripts/check_ink_render.py work/demo/images
    python scripts/check_ink_render.py work/demo/images --cap-long-edge 1920
    python scripts/check_ink_render.py a.png --save-mask out/
    python scripts/check_ink_render.py work/demo/images --ignore-cell-borders
    python scripts/check_ink_render.py work/demo/images --min-strokes 2000

退出码：0 = 通过（可能有 WARN）；1 = 有硬失败（实心块 / 贯穿线 / 空白）。

⚠️ 报告**必须同时给表达层与观感层的结论**（§I28），
   不能只报「通过 N 张 / 失败 M 张」。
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


# ── 渲染器参数（vendor/render/stream_render.py 的 Config）──
GRID_EDGE = 10
INK_THRESHOLD = 10
ADAPTIVE_BLOCK = 15
ADAPTIVE_C = 10
DEFAULT_CAP_LONG_EDGE = 1920

# ── 判定阈值 ──
# 实心块：单个连通域既大又实（面积占比 + bbox 填充率）
SOLID_BLOCK_AREA_RATIO = 0.015      # 占全图面积 ≥ 1.5%
SOLID_BLOCK_FILL_RATIO = 0.55       # bbox 内填充率 ≥ 55%（= 实心，不是笔画）
# 贯穿线：细长且横/纵贯全图
CROSS_LINE_SPAN_RATIO = 0.70        # 跨度 ≥ 70% 图宽/图高
CROSS_LINE_THICKNESS_RATIO = 0.02   # 厚度 ≤ 2% 图高/图宽
# 墨迹占比
# ⚠️ 空白是**硬红线**（物理上就是废品）：低于此 = 画面几乎是空的，
#    渲染出来什么都没有。
# ⚠️ 「偏淡」只是体检警告 —— 渲染器认线靠自适应阈值，偏淡会断续，
#    但那是观感问题（§I28 观感层），不拦。
BLANK_INK_RATIO = 0.030              # 低于此 = 硬失败（画面几乎是空的）
WARN_INK_RATIO = 0.045               # 低于此 = 警告（线条偏淡，渲染可能断续）
# ⚠️ 线条笔数（连通块数）——「画面画得空」的判据。
# ⚠️ 占比量不出这个：占比分母含大片留白，细线铺满的图占比反而低。
# ⚠️ 实测标定：用户点名的弱幕 < 1250，没问题的幕 > 2000（分界线 ~1600）。
# ⚠️ 默认 1500 = 落在分界线上游一点，留余量给 --ignore-cell-borders 的剔除损耗。
MIN_STROKES = 1500

# ── 双向墨迹区间（2026-11-24 实测标定，wb-nature-organic 44 幕）──
# ⚠️ 用户要求：「墨迹量不能再重，也不要再低了」——
#    原来的工具链只有**下界**（低于 1500 笔算失败），
#    而 redo_scenes.py 是「取笔数最高的一版」= 越重越远，正好相反。
# ✅ 改成**以基准幕为靶心的区间**：
#    基准幕（幕01，用户确认「墨迹量理想」）：墨迹 7.31% / 3415 笔
#    → 可接受区间：墨迹 4.0% ~ 10.0%，线条 2200 ~ 12000 笔
# ⚠️⚠️ **「重」和「淡」用两个不同的指标**（2026-11-24 实测纠正）：
#    · 「淡」= 画面画得空 → 看**线条条数**（少）✓ 有效
#    · 「重」= 糊成一片   → 看**墨迹面积占比**（高）✓ 有效
#    ⚠️ **线条条数高 ≠ 重**！实测 scene-12 有 7089 笔但占比只 6.12%，
#       视觉上完全清晰（笔画粗、线条少）；真正重的是 scene-26
#       （7154 笔但占比 12.06%，糊成一片）。
#       → 拿线条数判「重」会把大量好图误杀。
#    ⚠️ 上界是**极端兜底**（画面挤成一团、主体糊掉），不是「比基准高一点就失败」——
#    实测旧 12 幕里 8817 笔 / 6503 笔的两张用户看过成片并**没嫌重**，
#    所以上界放宽到 8000；真正满足「不能再重」的是 redo_scenes 的
#    **择优规则 = 最接近基准 7.31%**（不是取最高）。
#    → 超出上界 = 太重（画面糊成一团，看不出主体）
MAX_INK_RATIO = 0.100
MAX_STROKES = 12000   # 只作极端兜底（真「重」看墨迹面积占比）
TARGET_INK_RATIO = 0.0731   # 基准幕的墨迹占比（择优的靶心）

# 🔴 2026-12-19 撤销：「同风格已认可成片区间」参考系**已删除**。
#   原因：那个区间（4.71%~12.15%）是我拿 wb-protein-2026 / wb-stent-2026
#   两个项目的 18 张图凑出来的，**跨画风不成立**（11 套画风的墨迹天然不同），
#   拿它当判据 = 我在改判据让自己过关
#   （用户反馈：「这本身就是我在改判据来让自己过关，而不是让判据更准」）。
#   ⇒ 墨迹占比**只做体检，不参与判定，也不提供任何"参考区间"**。
#   ⇒ 阈值按画风取基线，见 references/image-judgement-standard.md §0x04。
#   ⇒ MAX_INK_RATIO / TARGET_INK_RATIO 仅用于 redo_scenes 的**择优排序**
#     （挑最接近的一版），**不是 pass/fail 判据**。


def renderer_ink(img_bgr: np.ndarray, cap_long_edge: int,
                 ink_threshold: int | None = None) -> tuple[np.ndarray, int, int]:
    """
    复刻渲染器的「缩放 → 灰度 → 自适应阈值」链路。

    ⚠️ 必须先缩放再阈值 —— 渲染器就是这样做的（`cap_long_edge` 会把大图
    降采样），不缩放算出来的墨迹占比跟渲染器认的不一样。
    """
    h0, w0 = img_bgr.shape[:2]
    scale = cap_long_edge / max(h0, w0)
    w = int(round(w0 * scale))
    h = int(round(h0 * scale))
    align = GRID_EDGE if GRID_EDGE % 2 == 0 else GRID_EDGE * 2
    w = (w // align) * align
    h = (h // align) * align
    out_w, out_h = max(align, w), max(align, h)

    resized = cv2.resize(img_bgr, (out_w, out_h), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    thresh_map = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY,
        ADAPTIVE_BLOCK, ADAPTIVE_C)
    _t = INK_THRESHOLD if ink_threshold is None else ink_threshold
    ink = (thresh_map < _t).astype(np.uint8)
    return ink, out_w, out_h


def _strip_cell_borders(ink: np.ndarray, w: int, h: int, n: int) -> np.ndarray:
    """
    把合并模式**格子框线**从墨迹 mask 里剔掉。

    ⚠️ 为什么要剔：合并模式的框是**脚本**画的（`draw_cell_borders`），
    下排宽格 1040px 宽 → 宽 ≥ 全图 70% 且高 ≤ 2% →
    **会被贯穿线判定误报**（「画面被划一刀」）。
    这是误报不是真问题 —— 框是设计的一部分，不是意外贯穿线。
    """
    try:
        from merged_regions import merged_grid_cells
    except ImportError:  # noqa: BLE001
        return ink
    sx = w / 1080.0
    sy = h / 1920.0
    out = ink.copy()
    band = max(2, int(4 * min(sx, sy)))
    for (x, y, cw, ch) in merged_grid_cells(n):
        x0, y0 = int(x * sx), int(y * sy)
        x1, y1 = int((x + cw) * sx), int((y + ch) * sy)
        cv2.rectangle(out, (x0, y0), (x1, y1), 0, band)
    return out


def analyze(path: Path, cap_long_edge: int, ignore_borders: bool = False,
            cells: int = 3, min_strokes: int = MIN_STROKES,
            ink_threshold: int | None = None) -> tuple[dict, np.ndarray]:
    """分析一张图，返回 (结论 dict, 墨迹 mask)。"""
    img = cv2.imread(str(path))
    if img is None:
        return {"ok": False, "errors": [f"读不出图片: {path}"], "warnings": []}, None

    ink, out_w, out_h = renderer_ink(img, cap_long_edge, ink_threshold)
    if ignore_borders:
        ink = _strip_cell_borders(ink, out_w, out_h, cells)
    total_px = out_w * out_h
    ink_px = int(ink.sum())
    ratio = ink_px / total_px if total_px else 0.0

    errors: list[str] = []
    warnings: list[str] = []

    # ── 墨迹占比：只体检，不拦截（§I28）──
    # 🔴 硬红线只有 3 条：**空白 / 贯穿线 / 水印乱码**。
    #    「重」（墨迹占比高）**不再拦** —— 它是观感问题不是废品问题，
    #    拿它当判据会推出「指标变绿、图变差」（越出越差）。
    #    ⇒ 占比超界只报 WARN，由 agent 看表达层/观感层后自己判（§I28）。
    if ratio > MAX_INK_RATIO:
        warnings.append(
            f"墨迹占比 {ratio*100:.2f}% > {MAX_INK_RATIO*100:.2f}% —— "
            f"⚠️ 仅体检项，不拦截：重出与否看**表达层/观感层**"
            f"（references/image-judgement-standard.md）")
    elif ratio > 0.105:
        warnings.append(
            f"墨迹占比 {ratio*100:.2f}% 偏高 —— 仅体检项，可能偏糊")
    if ratio < BLANK_INK_RATIO:
        errors.append(
            f"墨迹占比 {ratio*100:.2f}% < {BLANK_INK_RATIO*100:.2f}% —— "
            f"画面几乎是空的，渲染出来什么都没有（硬红线）")
    elif ratio < WARN_INK_RATIO:
        warnings.append(
            f"墨迹占比 {ratio*100:.2f}% 偏低 —— 线条可能太淡，"
            f"渲染出来是断线鬼影（出图 prompt 要加粗加黑线条）")

    # ── 连通域：实心块 / 贯穿线 / 线条笔数 ──
    n_labels, _, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    max_comp = 0
    strokes = 0
    solid_hits: list[str] = []
    cross_hits: list[str] = []
    for i in range(1, n_labels):
        x, y, w, h, area = (int(v) for v in stats[i])
        if area <= 0:
            continue
        max_comp = max(max_comp, area)
        # ⚠️ 线条笔数：只数**有面积的**连通块（area>0 已在上面过滤）。
        # ⚠️ 这是「画面满不满」的判据 —— 成片每条线变一笔，
        #    笔数太少 = 成片空。占比量不出这个（分母含留白）。
        strokes += 1
        fill = area / float(w * h)
        area_ratio = area / float(total_px)

        # 实心块：又大又实（笔画是细长的，不会又大又实）
        if area_ratio >= SOLID_BLOCK_AREA_RATIO and fill >= SOLID_BLOCK_FILL_RATIO:
            solid_hits.append(
                f"连通域#{i}: 面积 {area}px（占图 {area_ratio*100:.1f}%）"
                f"填充率 {fill*100:.0f}% @ ({x},{y},{w},{h})")
        # 贯穿线：横贯（细长 + 宽）或纵贯（细长 + 高）
        if w >= out_w * CROSS_LINE_SPAN_RATIO and h <= out_h * CROSS_LINE_THICKNESS_RATIO:
            cross_hits.append(
                f"连通域#{i}: 横向贯穿线 {w}x{h}px @ ({x},{y})")
        if h >= out_h * CROSS_LINE_SPAN_RATIO and w <= out_w * CROSS_LINE_THICKNESS_RATIO:
            cross_hits.append(
                f"连通域#{i}: 纵向贯穿线 {w}x{h}px @ ({x},{y})")

    for s in solid_hits[:5]:
        errors.append(f"实心墨块（色块被误判成墨迹，渲染会糊成实心块人）—— {s}")
    if len(solid_hits) > 5:
        errors.append(f"...另有 {len(solid_hits)-5} 个实心墨块")
    for s in cross_hits[:5]:
        errors.append(f"贯穿线（分隔线/边框被误判，画面会被划一刀）—— {s}")
    if len(cross_hits) > 5:
        errors.append(f"...另有 {len(cross_hits)-5} 条贯穿线")

    # ── LOW_STROKES：画面画得空（占比量不出来的那一类）──
    # ⚠️ 笔数是**体检项**不是硬红线：画面空不空是观感问题（§I28 观感层 V1/V2）。
    #    拦它会推出「为了笔数达标而往画面里塞东西」⇒ 越改越差。
    if min_strokes and strokes < min_strokes:
        warnings.append(
            f"线条笔数 {strokes} < {min_strokes} —— 仅体检项，不拦截："
            f"画面可能画得太空（观感层 V1/V2 判），"
            f"⚠️ 墨迹占比 {ratio*100:.2f}% 看着可能不低，"
            f"但占比分母含留白，量不出这个；改用笔数看")

    result = {
        "ok": not errors,
        "path": str(path),
        "size": f"{out_w}x{out_h}",
        "ink_ratio": ratio,
        "ink_px": ink_px,
        "components": n_labels - 1,
        "strokes": strokes,
        "max_component_px": max_comp,
        "errors": errors,
        "warnings": warnings,
    }
    return result, ink


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="白板线稿墨迹体检（用渲染器真实算法）")
    ap.add_argument("target", nargs="+",
                    help="图片文件或目录（可给多个：文件列表或目录混合）")
    ap.add_argument("--cap-long-edge", type=int, default=DEFAULT_CAP_LONG_EDGE,
                    help=f"渲染器长边上限（默认 {DEFAULT_CAP_LONG_EDGE}；"
                         f"渲染器自身默认 1080，whiteboard-video 走 1920）")
    ap.add_argument("--save-mask", metavar="DIR",
                    help="把墨迹 mask 存到这个目录（人眼复核用）")
    ap.add_argument("--quiet", action="store_true", help="只报失败项")
    ap.add_argument("--ignore-cell-borders", action="store_true",
                    help="把合并模式的格子框线从墨迹里剔掉再判定"
                         "（脚本画的框会被误判成贯穿线）")
    ap.add_argument("--cells", type=int, default=3,
                    help="合并模式每幕几个格子（配合 --ignore-cell-borders）")
    ap.add_argument("--ink-threshold", type=int, default=None,
                    help="墨迹判定阈值（渲染器 Config.ink_threshold，默认 10）。"
                         "彩色平涂风格需调大 —— 深色填充块不算墨迹")
    ap.add_argument("--min-strokes", type=int, default=MIN_STROKES,
                    help=f"线条笔数下限（默认 {MIN_STROKES}）。"
                         f"低于此 = 画面画得太空，渲染出来内容很少。"
                         f"⚠️ 墨迹占比量不出这个（分母含留白），必须看笔数。"
                         f"0 = 关闭该检查")
    ap.add_argument("--recursive", action="store_true",
                    help="连归档子目录一起扫（默认只扫直接子文件 = 正式版）")
    args = ap.parse_args(argv)

    # 🔴 2026-12-19：target 改成 nargs="+"，支持「文件列表 + 目录」混合
    files: list[Path] = []
    for t in args.target:
        target = Path(t)
        if target.is_dir():
            # 🔴 2026-12-19 修正：原来用 rglob("*.png") ⇒ **把归档目录也扫了**
            #   （images/v001/、v002/…、_superseded/、_rejected/）——
            #   实测 wb-hunger-2026：正式版 15 张，却扫出 34 张「失败」，
            #   其中 19 张是历史归档（旧版本本来就重），把闸门结论彻底淹没。
            #   ⇒ 默认只扫**直接子文件**（正式版 scene-NN.png 就在这一层）；
            #   需要扫归档时显式加 --recursive。
            if args.recursive:
                files += sorted(p for p in target.rglob("*.png"))
            else:
                files += sorted(p for p in target.glob("*.png"))
                skipped = sorted(d.name for d in target.iterdir()
                                 if d.is_dir() and any(d.glob("*.png")))
                if skipped:
                    print(f"[info] 跳过 {len(skipped)} 个归档子目录"
                          f"（加 --recursive 可扫）： {', '.join(skipped)}")
        elif target.is_file():
            files.append(target)
        else:
            print(f"[err] 路径不存在: {target}", file=sys.stderr)
            return 2
    # 去重（同一张可能既在列表里又在目录里）
    seen: set[str] = set()
    files = [f for f in files if not (str(f) in seen or seen.add(str(f)))]

    if not files:
        print(f"[err] 没有找到 png: {', '.join(args.target)}", file=sys.stderr)
        return 2

    results = []
    for f in files:
        res, mask = analyze(f, args.cap_long_edge, args.ignore_cell_borders,
                             args.cells, args.min_strokes,
                             getattr(args, "ink_threshold", None))
        results.append(res)
        if args.save_mask and mask is not None:
            out_dir = Path(args.save_mask)
            out_dir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(out_dir / (f.stem + ".ink-mask.png")),
                        cv2.cvtColor(mask * 255, cv2.COLOR_GRAY2BGR))

    failed = 0
    for r in results:
        if not r.get("ok"):
            failed += 1
            print(f"[FAIL] {r['path']}")
            for e in r.get("errors", []):
                print(f"       - {e}")
            continue
        if args.quiet:
            continue
        print(f"[ ok ] {r['path']}  {r['size']}  "
              f"墨迹={r['ink_ratio']*100:.2f}%  "
              f"线条={r.get('strokes', r['components'])}笔  "
              f"最大块={r['max_component_px']}px")
        for w in r.get("warnings", []):
            print(f"       ! {w}")

    print(f"\n{len(results)} 张，通过 {len(results)-failed}，失败 {failed}")
    if args.save_mask:
        print(f"墨迹 mask 已存 {args.save_mask}/")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())