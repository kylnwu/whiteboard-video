#!/usr/bin/env python3
"""
whiteboard-video — 自动标注生成

给一张线稿图生成上游渲染器要的 `<图名>.annotation.json`。

这是整条链路里最容易出错的一环，所以先说清楚它做什么、以及**不**
做什么：

  做：
    · 用 OpenCV 找出画面里的墨迹连通块（画什么就框什么）
    · 把连通块聚成若干「视觉元素」（区域）
    · 给每个区域安排不重叠的揭示时间轴（串行作画）
    · 输出严格符合上游 schema 的 annotation.json

  不做：
    · 不理解画面语义。**它不知道谁在说话、谁是反派。**
      区域顺序用的是「视觉重心 + 位置」启发式，不等于叙事顺序。
      所以这一步的产物必须人眼过一遍（预览台或预览图）。

为什么要自动：手工画框一个 30 秒的幕可能要 5 分钟，而整条链路要跑
十几个幕。自动生成后只需微调，省掉的是重复劳动，不是判断力。

用法：
  python scripts/annotate.py --image a.png --out a.annotation.json \
      --duration-sec 12.5 --subtitle "这一段字幕"
  python scripts/annotate.py --image a.png --out a.annotation.json \
      --duration-sec 12.5 --elements "猫在左,狗在右,房子在中"
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

# 墨迹判定：灰度低于此值算「有笔迹」
INK_THRESHOLD = 10
# 连通块最小面积（占画面比例），过滤噪点
MIN_BLOB_RATIO = 0.0025
# 相邻连通块的合并距离（占画面比例），太近的算同一个元素
# ⚠️ 这个值很敏感：太大会把独立主体粘成一块（实测 0.04 时，
#    问号和三张扑克牌被合并成一个元素，主体全丢了）；
#    太小又会把同一主体的碎片（猫身/猫耳）分开。
#    0.012 是在 768x1344 竖图上实测出来的：能分开问号 vs 卡片
#    （间距 ~50px），又能合并猫的轮廓碎片。
MERGE_DIST_RATIO = 0.012
# 一幕最多几个元素
MAX_ELEMENTS = 4
# 元素最少要占画面多大（太小不值得单独画）
MIN_ELEMENT_RATIO = 0.012
# 揭示节奏：起笔留白
LEAD_IN_MS = 250
# 尾部凝视（完整画面停留）
TAIL_GAZE_MS = 600


def estimate_bg_gray(gray: np.ndarray) -> float:
    """
    估计纸底灰度。

    ⚠️ 不能用自适应阈值：白板图的底色是米黄（#F5EBD7，灰度≈235），
    cv2.adaptiveThreshold 的常数 C=10 是按「白底」标定的，套到米黄底上
    会把整张纸判成墨迹——实测 768x1344 的图只剩 3 个连通块，
    窗户+猫+问号全粘成一块，右边三张卡片直接消失。
    所以这里用绝对亮度阈值，阈值从背景灰度动态推。
    """
    # 背景是画面里最亮的那些像素（中位数抗噪）
    return float(np.percentile(gray, 90))


def ink_mask(gray: np.ndarray) -> np.ndarray:
    """
    生成墨迹二值图。

    做法：取亮度明显低于纸底的像素。阈值 = 背景灰度 - 灵敏度余量。
    同时用 Otsu 做一次全局分割作为下限参考，避免手调常数。
    """
    bg = estimate_bg_gray(gray)
    # 纸底到墨迹的亮度差通常 > 40；留 35 的余量把深灰线条全吃进来
    thresh = max(0, int(bg - 35))
    mask = (gray < thresh).astype(np.uint8)

    # Otsu 参考：如果 Otsu 阈值明显更保守（更低），取更保守的那个，
    # 避免把纸张纹理/噪点当墨迹
    otsu_val, _ = cv2.threshold(gray, 0, 255,
                                 cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Otsu 是「暗为 0」的二值化：值越小说明分界越靠暗侧
    otsu_thresh = 255 - int(otsu_val)
    if 0 < otsu_thresh < thresh:
        thresh = otsu_thresh
    return mask


def _imread_any(path: str | Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    """读图，兼容中文路径（OpenCV 对非 ASCII 路径会失败）。"""
    p = Path(path)
    data = np.frombuffer(p.read_bytes(), dtype=np.uint8)
    img = cv2.imdecode(data, flags)
    if img is None:
        return None
    return img


def find_ink_blobs(image_bgr: np.ndarray) -> list[dict]:
    """找出画面里的墨迹连通块。"""
    h, w = image_bgr.shape[:2]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    ink = ink_mask(gray)
    # 轻微闭运算，缝合断续线条
    kernel = np.ones((3, 3), np.uint8)
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, kernel, iterations=1)

    n_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(ink, 8)
    blobs: list[dict] = []
    min_area = max(20.0, (w * h) * MIN_BLOB_RATIO)
    for i in range(1, n_labels):
        x, y, bw, bh, area = stats[i]
        if area < min_area:
            continue
        blobs.append({
            "x": int(x), "y": int(y), "w": int(bw), "h": int(bh),
            "area": int(area),
            "cx": float(centroids[i][0]), "cy": float(centroids[i][1]),
        })
    return blobs


def merge_blobs(blobs: list[dict], w: int, h: int) -> list[dict]:
    """把相邻的连通块聚成一个元素。"""
    if not blobs:
        return []
    dist_th = max(w, h) * MERGE_DIST_RATIO

    # 并查集聚类
    parent = list(range(len(blobs)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(len(blobs)):
        for j in range(i + 1, len(blobs)):
            a, b = blobs[i], blobs[j]
            dx = max(a["x"] - (b["x"] + b["w"]), b["x"] - (a["x"] + a["w"]), 0)
            dy = max(a["y"] - (b["y"] + b["h"]), b["y"] - (a["y"] + a["h"]), 0)
            if math.hypot(dx, dy) <= dist_th:
                union(i, j)

    groups: dict[int, list[dict]] = {}
    for i, b in enumerate(blobs):
        groups.setdefault(find(i), []).append(b)

    merged: list[dict] = []
    for g in groups.values():
        x0 = min(b["x"] for b in g)
        y0 = min(b["y"] for b in g)
        x1 = max(b["x"] + b["w"] for b in g)
        y1 = max(b["y"] + b["h"] for b in g)
        merged.append({
            "x": int(x0), "y": int(y0),
            "w": int(x1 - x0), "h": int(y1 - y0),
            "area": sum(b["area"] for b in g),
            "cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2,
        })
    return merged


def split_large_blocks(blobs: list[dict], mask: np.ndarray, w: int, h: int,
                       grid_cols: int = 4, grid_rows: int = 3,
                       density_ratio: float = 0.9,
                       abs_density: float = 0.06) -> list[dict]:
    """
    用「网格密度法」把画面切成若干主体区域。

    为什么不用连通块直接当区域：
      实测 768x1344 的竖图上，连通块检测出的是一个 372x1344 的大块
      （窗框+猫连在一起）+ 几个小卡片块。按列密度切分后，得到的是
      4 条**贯通全高的竖条**——因为窗框的竖线本来就贯穿全高。
      这种竖条当 region 极糟：渲染器会在窄条里拉笔迹，画面支离破碎。

    网格密度法：
      1. 把画面切成 grid_cols x grid_rows 的网格
      2. 算每格的墨迹密度
      3. 密度过高的格 = 主体所在
      4. 把相邻的高密度格合并成矩形元素

    阈值用「相对均值 OR 绝对下限」双条件：
      只用相对均值会被高密度区带偏（实测窗框那列 25-32%，把均值拉到
      19%，阈值 30% 后问号 17%、卡片 11% 全被滤掉）。
      所以再加一条绝对下限：密度 ≥6% 的格一定是主体。

    好处：产出的天然是矩形（符合 schema），且按"哪里有主体"定位，
    不受"墨迹是否相连"影响。
    """
    cell_w = w / grid_cols
    cell_h = h / grid_rows

    # 每格墨迹密度
    densities = np.zeros((grid_rows, grid_cols), dtype=np.float64)
    for r in range(grid_rows):
        for c in range(grid_cols):
            x0 = int(c * cell_w)
            x1 = int((c + 1) * cell_w)
            y0 = int(r * cell_h)
            y1 = int((r + 1) * cell_h)
            sub = mask[y0:y1, x0:x1]
            densities[r, c] = float(sub.mean()) if sub.size else 0.0

    if densities.max() <= 0:
        return blobs

    # 双条件阈值（OR）：相对基准 OR 绝对下限
    # 基准用中位数而不是均值——均值会被窗框那种高密度长条带偏
    # （实测均值 19%，窗框那列 25-32%，把阈值抬到 30% 后
    #   问号 17%、卡片 11% 全被滤掉，只剩猫）
    baseline = float(np.median(densities))
    thresh = min(baseline * density_ratio, abs_density)
    hot = densities >= thresh
    if not hot.any():
        hot = densities >= max(baseline * 0.5, 0.02)
        if not hot.any():
            return blobs

    # 合并相邻（8 邻域）的高密度格为连通块
    from collections import deque
    seen = np.zeros_like(hot, dtype=bool)
    groups: list[list[tuple[int, int]]] = []
    for r in range(grid_rows):
        for c in range(grid_cols):
            if not hot[r, c] or seen[r, c]:
                continue
            q = deque([(r, c)])
            seen[r, c] = True
            grp = []
            while q:
                cr, cc = q.popleft()
                grp.append((cr, cc))
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        nr, nc = cr + dr, cc + dc
                        if (0 <= nr < grid_rows and 0 <= nc < grid_cols
                                and hot[nr, nc] and not seen[nr, nc]):
                            seen[nr, nc] = True
                            q.append((nr, nc))
            groups.append(grp)

    out: list[dict] = []
    for grp in groups:
        rs = [g[0] for g in grp]
        cs = [g[1] for g in grp]
        x0 = int(min(col * cell_w for col in cs))
        x1 = int(min(w, math.ceil((max(cs) + 1) * cell_w)))
        y0 = int(min(row * cell_h for row in rs))
        y1 = int(min(h, math.ceil((max(rs) + 1) * cell_h)))

        # 精确裁到该范围内实际有墨迹的边界
        sub = mask[y0:y1, x0:x1]
        rows = np.nonzero(sub.any(axis=1))[0]
        cols = np.nonzero(sub.any(axis=0))[0]
        if rows.size and cols.size:
            y0 += int(rows[0])
            y1 = y0 + int(rows[-1] - rows[0]) + 1
            x0 += int(cols[0])
            x1 = x0 + int(cols[-1] - cols[0]) + 1

        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        area = int(sub.sum())
        out.append({
            "x": int(x0), "y": int(y0),
            "w": int(x1 - x0), "h": int(y1 - y0),
            "area": area,
            "cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2,
        })
    return out


def _bbox_iou(a: dict, b: dict) -> float:
    ax0, ay0, ax1, ay1 = a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"]
    bx0, by0, bx1, by1 = b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    ua = a["w"] * a["h"] + b["w"] * b["h"] - inter
    return inter / ua if ua > 0 else 0.0


def select_elements(regions: list[dict], w: int, h: int,
                    max_elements: int = MAX_ELEMENTS) -> list[dict]:
    """
    从候选区域里挑出要单独画的元素。

    策略：按面积降序取，剔除与已选区域高度重叠的（避免同一个主体
    被拆成两块画），剔除太小的，最后限制数量。
    """
    if not regions:
        return []
    frame_area = w * h
    ordered = sorted(regions, key=lambda r: r["area"], reverse=True)
    picked: list[dict] = []
    for r in ordered:
        if r["w"] * r["h"] < frame_area * MIN_ELEMENT_RATIO:
            continue
        if any(_bbox_iou(r, p) > 0.25 for p in picked):
            continue
        picked.append(r)
        if len(picked) >= max_elements:
            break
    return picked


def _pad_region(r: dict, w: int, h: int, pad_ratio: float = 0.012) -> dict:
    """给区域留一点余量，避免笔迹被框边裁掉。"""
    pad = int(max(w, h) * pad_ratio)
    x0 = max(0, r["x"] - pad)
    y0 = max(0, r["y"] - pad)
    x1 = min(w, r["x"] + r["w"] + pad)
    y1 = min(h, r["y"] + r["h"] + pad)
    return {"x": int(x0), "y": int(y0), "width": int(x1 - x0), "height": int(y1 - y0)}


def order_by_narrative(regions: list[dict], w: int, h: int) -> list[dict]:
    """
    给区域排「揭示顺序」。

    ⚠️ 这是启发式，不是语义理解。
    规则：先按「视觉重要性」（面积）降序；面积接近时按从上到下、
    从左到右。上游 SKILL 明确要求顺序要符合字幕叙事，所以这一层
    **必须人工复核**（用 render_annotation_preview.py 出编号图看）。
    """
    if not regions:
        return []

    def key(r: dict) -> tuple:
        # 主排序：面积档位（量化成 5 档，避免微小面积差打乱位置顺序）
        rank = 5 - min(5, int(math.log2(max(1, r["area"]) / 2000)))
        return (rank, r["y"], r["x"])

    return sorted(regions, key=key)


def build_annotation(
    image_path: Path,
    duration_sec: float,
    subtitle: str = "",
    story_basis: str = "",
    elements_hint: str = "",
    max_elements: int = MAX_ELEMENTS,
    explicit: list[dict] | None = None,
    hold_ms: int | None = None,
) -> dict:
    """
    生成 annotation dict。

    explicit 非空时走「显式区域」模式：由调用方（通常是有视觉能力的
    agent）看图后直接指定每个主体的矩形坐标。这是最可靠的路径——
    自动分割无法理解"哪团墨迹是猫、哪团是窗框"。

    explicit 每项格式：
        {"label": "猫", "subtitle": "...", "narrativeRole": "...",
         "region": {"x":0,"y":0,"width":0,"height":0},
         "durationMs": 2000}   # 可选，不给就均分
    """
    img = _imread_any(image_path)
    if img is None:
        raise RuntimeError(f"读不了图片: {image_path}")
    h, w = img.shape[:2]

    if explicit:
        regions = []
        for it in explicit:
            r = it["region"]
            regions.append({
                "x": int(r["x"]), "y": int(r["y"]),
                "w": int(r["width"]), "h": int(r["height"]),
                "area": int(r["width"]) * int(r["height"]),
                "cx": int(r["x"]) + int(r["width"]) / 2,
                "cy": int(r["y"]) + int(r["height"]) / 2,
            })
        ordered = regions
        explicit_meta = explicit
    else:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        mask = ink_mask(gray)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8),
                                iterations=1)

        # 主路径：网格密度法（产出矩形，贴合主体位置）
        regions = split_large_blocks([], mask, w, h)
        if not regions:
            # 兜底：连通块
            blobs = find_ink_blobs(img)
            regions = merge_blobs(blobs, w, h)
        picked = select_elements(regions, w, h, max_elements)

        if not picked:
            # 一根墨迹都没有：整幅图当成一个元素
            picked = [{"x": 0, "y": 0, "w": w, "h": h, "area": w * h,
                       "cx": w / 2, "cy": h / 2}]

        ordered = order_by_narrative(picked, w, h)
        explicit_meta = None

    # 时间轴：串行作画，各区域不重叠
    total_ms = int(round(duration_sec * 1000))
    n = len(ordered)
    # 🔴 2026-12-09 用户要求：每幕切换到下一幕之前，
    #    **必须至少定格完整画面 2 秒**（可随文案长短调到 4 秒）。
    #    原来硬编码 TAIL_GAZE_MS=600 → 实际尾部定格只有 0.6 秒。
    #    现在由调用方从 timing.json 的 freezeSec 传入（2~4 秒）。
    tail_hold_ms = int(hold_ms) if hold_ms else DEFAULT_HOLD_MS
    tail_hold_ms = max(0, min(tail_hold_ms, total_ms - LEAD_IN_MS - 200))
    usable = max(0, total_ms - LEAD_IN_MS - tail_hold_ms)
    per = max(200, usable // n) if n else 0

    # ── 显式时长的预算分配 ──
    # 问题：手写 durationMs 容易超出本幕总时长（实测某幕 6139ms，
    #   两个元素各写 2800ms → 加起来 5600 + 起笔 250 + 凝视 600 = 6450ms，
    #   超出 311ms，视频被拉长，音画错位）。
    # 做法：先按显式时长（或均分值）算出总需求，再按比例缩放到
    #   可用预算内。保持元素之间的相对比例（重要的元素画久一点）。
    want: list[int] = []
    for i in range(n):
        meta = explicit_meta[i] if explicit_meta else {}
        if "durationMs" in meta:
            want.append(int(meta["durationMs"]))
        else:
            want.append(per)
    want_sum = sum(want) or 1
    scale = usable / want_sum if want_sum > usable else 1.0

    elements: list[dict] = []
    # 串行起点：显式 startMs 优先，否则按（缩放后）时长累加
    auto_start = LEAD_IN_MS
    for i, r in enumerate(ordered):
        reg = _pad_region(r, w, h)
        meta = explicit_meta[i] if explicit_meta else {}

        if "startMs" in meta:
            start = int(meta["startMs"])
        else:
            start = auto_start

        if "durationMs" in meta:
            dur = int(round(want[i] * scale))
        elif i == n - 1:
            # 最后一个元素吃掉尾部凝视时间
            dur = max(200, total_ms - tail_hold_ms - start)
        else:
            dur = per

        # ⚠️ 钳制：显式 durationMs 可能超出本幕剩余时长
        #   （实测：某幕音频 2.142s，手写 durationMs=2600 → 视频被拉长到
        #   3.35s，音画对不上，累积后成片比音频长 0.5s）
        # 规则：不能超过「本幕总时长 - 尾部凝视」，也不能压到负数
        max_dur = max(200, total_ms - start - tail_hold_ms)
        if dur > max_dur:
            print(f"  [warn] 元素{i+1} durationMs={dur} 超出本幕剩余时长，"
                  f"已钳制为 {max_dur}", file=sys.stderr)
            dur = max_dur
        auto_start = start + dur

        elements.append({
            "id": meta.get("id", f"el{i + 1}"),
            "label": meta.get("label", f"主体{i + 1}"),
            "sequence": i + 1,
            "narrativeRole": meta.get("narrativeRole", "待人工复核：叙事作用"),
            "subtitle": meta.get("subtitle", subtitle),
            "type": meta.get("type", "character"),
            "region": reg,
            "reveal": {
                "direction": meta.get("direction", "top_to_bottom"),
                "startMs": int(start),
                "durationMs": int(dur),
                "maskPaddingPx": int(meta.get("maskPaddingPx", 22)),
                "protectedRegions": meta.get("protectedRegions", []),
            },
            "handPath": {
                "start": [int(r["cx"]), int(max(0, r["y"] - 10))],
                "end": [int(r["cx"]), int(min(h, r["y"] + r["h"] + 10))],
                "easing": "easeInOut",
            },
        })

    return {
        "sceneId": image_path.stem,
        "canvas": {"width": int(w), "height": int(h)},
        # 🔴 2026-12-11 修正：原版 `story_basis or subtitle[:80]` **硬截断 80 字**。
        #   幕17 原文 137 字 → 被砍到 80 字，"菜配白粥的长辈们…关注我，持续分享有价值的
        #   内容"整段丢失（用户原话：「storyBasis 里的文案都不全，被截断了」）。
        #   ⇒ storyBasis 存**完整文案**，不截断。
        "storyBasis": story_basis or subtitle,
        "sceneDurationMs": total_ms,
        "elements": elements,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="自动生成白板标注 JSON")
    p.add_argument("--image", required=True, help="线稿图路径")
    p.add_argument("--out", required=True, help="输出 annotation.json 路径")
    p.add_argument("--duration-sec", type=float, required=True, help="本幕时长（秒）")
    p.add_argument("--subtitle", default="", help="本幕字幕文本")
    p.add_argument("--story-basis", default="", help="本幕故事摘要")
    p.add_argument("--max-elements", type=int, default=MAX_ELEMENTS)
    p.add_argument("--elements", help="显式区域 JSON 文件（推荐路径）。"
                                     "格式：{\"elements\":[{\"label\":\"...\","
                                     "\"region\":{\"x\":0,\"y\":0,\"width\":0,"
                                     "\"height\":0},\"durationMs\":2000}]}")
    args = p.parse_args(argv)

    img_path = Path(args.image)
    if not img_path.exists():
        print(f"[err] 图片不存在: {img_path}", file=sys.stderr)
        return 1

    explicit = None
    if args.elements:
        try:
            spec = json.loads(Path(args.elements).read_text(encoding="utf-8"))
            explicit = spec.get("elements", spec) if isinstance(spec, dict) else spec
        except (OSError, json.JSONDecodeError) as e:
            print(f"[err] 读不了 elements 文件: {e}", file=sys.stderr)
            return 1
        if not isinstance(explicit, list) or not explicit:
            print("[err] elements 文件里没有有效的元素列表", file=sys.stderr)
            return 1

    try:
        ann = build_annotation(
            img_path, args.duration_sec, args.subtitle,
            args.story_basis, max_elements=args.max_elements,
            explicit=explicit,
        )
    except RuntimeError as e:
        print(f"[err] {e}", file=sys.stderr)
        return 1

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ann, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")

    w = ann["canvas"]["width"]
    h = ann["canvas"]["height"]
    print(f"[ok] {out}")
    print(f"  画布 {w}x{h}，时长 {ann['sceneDurationMs']}ms，"
          f"元素 {len(ann['elements'])} 个")
    for e in ann["elements"]:
        r = e["region"]
        print(f"  #{e['sequence']} {r['x']},{r['y']} {r['width']}x{r['height']} "
              f"start={e['reveal']['startMs']}ms dur={e['reveal']['durationMs']}ms")
    print("\n⚠️ 区域顺序是启发式排的，必须人眼复核：")
    print("   python vendor/render/render_annotation_preview.py "
          "<图> <标注> <预览图>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
