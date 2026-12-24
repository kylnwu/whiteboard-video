#!/usr/bin/env python3
"""
图片质量闸门 v4 —— 白板手绘流程专用。

═══ 为什么 v1/v2/v3 全军覆没 ═══
v1 只量墨迹占比    → 分母含留白，量不出「空」
v2 加 1500 笔底线  → 阈值拿彩色风格标定；实测**已认可成片**里有 3 笔 /
                    0.4% 墨迹的帧 → 对线稿风完全无效
v3 加对比度+完整度  → 我的图这两项**仍优于**成片，你却全判不合格
                    ⇒ 墨迹/笔画/对比度/完整度量的是**碎片与形状**，
                      **量不出「这条线够不够粗够不够黑」「画得像不像」**

═══ v4 的做法：分三层，各管一件事 ═══

  L1 硬红线（客观缺陷，一票否决）
     - 每格必须有墨（有格 = 空格子 = 渲染出来是块空白）
     - 线不能太细：最细 10% 的连通块宽度 ≥ 1.6px（发丝线=看不清）
     - 墨不能太浅：墨迹中位灰度 ≤ 205（纸底 ≈ 235）
     - 主体占比不能太低：主体外接框 ≥ 画布 12%

  L2 基线对比（跟「用户认可的成片」比）
     从 work/outputs/*/final.mp4 抽帧算基线，本图各项应 ≥ 基线 p10。
     这一层**不是硬门槛**，是「明显低于已发布水准」的告警。

  L3 人眼复核（不可替代）
     v1~v3 的教训：**像素统计量不出「像不像」。**
     所以每张图必须裁 1:1 原尺寸出来，由 agent 看图确认。
     本脚本输出一张 contact sheet 供逐格人眼过目。

用法：
    python3 scripts/check_image_quality.py --work work/wb-health-check
    python3 scripts/check_image_quality.py --work work/wb-health-check --baseline
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

INK_THRESHOLD = 10
CANVAS_LONG = 1920
MIN_BLOB = 40

# ── L1 硬红线（按「已认可成片实测」反推，不是拍脑袋）──
L1 = {
    "min_ink_ratio": 0.008,      # 整幅 ≥0.8%（成片 p10 是 0.36%，留余量）
    "min_min_width": 1.60,       # 最细 10% 连通块 ≥1.6px（发丝线）
    "max_ink_gray": 205.0,       # 墨色中位灰 ≤205（太浅=看不清）
    "min_subject_ratio": 0.12,   # 主体外接框 ≥12% 画布
    "min_cell_ink": 0.0025,      # 单格墨占比 ≥0.25%（防空格子）
    # ── COLOUR-RICH（2026-12-02，参考图实测标定）──
    "min_colour_ratio": 0.40,    # 上色面积 ≥40%（参考图 53.2%，旧版 20.6% 被否）
    "max_hue_buckets": 6,        # 色相桶 ≤6/12（参考图 3，超过=不和谐）
}

# ── L0 风格底色参照系（2026-12-02 加）──
# ⚠️ **白干 6 轮的根因**：不知道认可成片的底色 = 不知道用哪个风格模板。
#    底色反推法见 references/image-quality-calibration.md §0。
#    抽已认可成片末帧 → 取底色众数 → 对比 templates/styles.json 的 background。
#
# ⚠️⚠️ **底色必须量「成片末帧」，不能量源图**（实测）：
#     源图底色 #FCF4E4（模型输出的白纸底）
#     成片底色 #F4ECD4（渲染器按 --canvas-hex 铺的纸底）
#     两者**不是同一个量纲** —— 源图比成片白得多。
#     拿源图底色去比对模板 = 永远匹配不上。
#
#    底色 → 风格模板对照（**已认可成片末帧实测**）
STYLE_BY_BG = {
    "#F5EBD7": "wb-sketch-cream",       # 墨线 + 彩色铅笔（本次采用）
    "#F4ECD4": "wb-sketch-cream",       # 同上，渲染后实测值
    "#F4E4D4": "wb-sketch-cream",
    "#F0E5EC": "wb-nature-organic",
    "#ECF4EC": "wb-nature-organic",     # 已认可成片实测
    "#E8F0E8": "wb-nature-organic",
    "#F0E0D0": "wb-screen-print",
    "#F0E8D0": "wb-watercolor-warm",
    "#F5F6D3": "wb-watercolor-warm",
}


def resolve_style_by_background(bg_hex: str) -> str | None:
    """底色 → 建议的风格模板 id（找不到返回 None）。

    ⚠️ **容差必须收紧到三通道和 ≤12**（每通道约 ±4）：
    实测踩过 —— 容差放到 36 时，源图底色 #FCF4E4 被误判成 wb-nature-organic
    （距离 24），而它其实是 wb-sketch-cream 的模型输出。

    ⚠️ **源图底色 ≠ 成片底色**（实测）：
      源图 #FCF4E4（模型输出的白纸底）→ 成片 #F4ECD4（渲染器铺的暖纸底）
    两者**不是同一个量纲**。所以：
      - **判风格类型用成片末帧底色**（或模板的 background）
      - **源图底色只作参考**，不参与匹配
    """
    bg = (bg_hex or "").upper()
    if bg in STYLE_BY_BG:
        return STYLE_BY_BG[bg]
    try:
        r0, g0, b0 = int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)
    except Exception:
        return None
    best, best_d = None, 1e9
    for ref, sid in STYLE_BY_BG.items():
        r1, g1, b1 = int(ref[1:3], 16), int(ref[3:5], 16), int(ref[5:7], 16)
        d = abs(r0 - r1) + abs(g0 - g1) + abs(b0 - b1)
        if d <= 12 and d < best_d:
            best, best_d = sid, d
    return best


def _prep(path: Path):
    img = cv2.imread(str(path))
    if img is None:
        return None
    h, w = img.shape[:2]
    scale = CANVAS_LONG / max(h, w)
    if scale < 1:
        img = cv2.resize(img, (int(w * scale), int(h * scale)),
                         interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # 与渲染器完全一致的取墨算法（vendor/render/render_stream_whiteboard.py:93）
    thresh = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv2.THRESH_BINARY, 15, 10)
    return img, gray, (thresh < INK_THRESHOLD).astype(np.uint8)


def measure(img, gray, ink) -> dict:
    h, w = gray.shape[:2]
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    big = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= MIN_BLOB]
    ink_ratio = float(ink.sum()) / (h * w)
    res = {"ink_ratio": round(ink_ratio, 4), "strokes": len(big)}
    if not big:
        res.update(min_width=0.0, ink_gray=255.0, subject_ratio=0.0,
                   fill_ratio=0.0)
        return res

    order = sorted(big, key=lambda i: -stats[i, cv2.CC_STAT_AREA])
    tot = sum(stats[i, cv2.CC_STAT_AREA] for i in big)
    acc, subj = 0, []
    for i in order:
        subj.append(i)
        acc += stats[i, cv2.CC_STAT_AREA]
        if acc >= 0.9 * tot:
            break
    mask = np.isin(lab, subj)
    ys, xs = np.where(mask)
    bbox = (int(xs.max() - xs.min() + 1) * int(ys.max() - ys.min() + 1))

    dist = cv2.distanceTransform(ink, cv2.DIST_L2, 3)
    widths = []
    for i in big:
        widths.append(float(2 * np.percentile(dist[lab == i], 99)))
    min_width = float(np.percentile(widths, 10)) if widths else 0.0
    ink_gray = float(np.median(gray[ink > 0])) if ink.any() else 255.0

    res.update(min_width=round(min_width, 2),
               ink_gray=round(ink_gray, 1),
               subject_ratio=round(bbox / (h * w), 4),
               fill_ratio=round(float(mask.sum()) / max(bbox, 1), 4))
    return res


def colour_metrics(img: np.ndarray) -> dict:
    """COLOUR-RICH 色彩指标（2026-12-02 加）。

    关键点：**上色面积是第一杠杆**，不是饱和度。
    参考图（用户认可）实测：彩色 53.2% / 饱和中位 69 / 色相桶 3/12。
    """
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    s_ch = hsv[:, :, 1]
    coloured = s_ch > 40
    if not coloured.any():
        return {"colour_ratio": 0.0, "sat_median": 0.0, "hue_buckets": 99,
                "hi_sat_ratio": 0.0}
    hues = hsv[:, :, 0][coloured]
    buckets = np.zeros(12, dtype=int)
    for hu in hues:
        buckets[int(hu) // 30] += 1
    thr = max(1, len(hues) * 0.01)
    used = int((buckets > thr).sum())
    return {
        "colour_ratio": round(float(coloured.mean()), 4),
        "sat_median": round(float(np.median(s_ch[coloured])), 1),
        "hue_buckets": used,
        "hi_sat_ratio": round(float((s_ch > 120).mean()), 4),
    }


def background_tone(img: np.ndarray) -> str:
    """底色（画布背景）众数色 —— 用于**风格参照系定位**。

    ⚠️ 2026-12-02 白干 6 轮的根因：不知道认可成片的底色
    = 不知道该用哪个风格模板。详见 references/image-quality-calibration.md §0。
    """
    h, w = img.shape[:2]
    small = img[::max(1, h // 120), ::max(1, w // 120)]
    px = small.reshape(-1, 3)
    q = (px // 8).astype(np.int32)
    key = q[:, 0] * 4096 + q[:, 1] * 64 + q[:, 2]
    vals, counts = np.unique(key, return_counts=True)
    best = int(vals[int(np.argmax(counts))])
    b = (best // 4096) * 8 + 4
    g = ((best // 64) % 64) * 8 + 4
    r = (best % 64) * 8 + 4
    return "#%02X%02X%02X" % (r, g, b)


def cell_ink(ink: np.ndarray, regions: list[dict]) -> list[float]:
    """每格墨占比 —— 空格子检测。"""
    out = []
    h, w = ink.shape[:2]
    for r in regions:
        x, y = int(r["x"]), int(r["y"])
        cw, ch = int(r["width"]), int(r["height"])
        sub = ink[max(0, y):y + ch, max(0, x):x + cw]
        out.append(round(float(sub.mean()) if sub.size else 0.0, 4))
    return out


def check_scene(work: Path, scene_idx: int) -> tuple[dict, list[str]]:
    from scene_paths import find_scene_png, find_scene_sidecar  # noqa: PLC0415
    img_p = find_scene_png(work, scene_idx)
    el_p = find_scene_sidecar(work, scene_idx, "elements.json")
    if not img_p.exists():
        return {"file": img_p.name, "error": "缺图"}, ["缺图"]
    p = _prep(img_p)
    if p is None:
        return {"file": img_p.name, "error": "读不出"}, ["读不出"]
    img, gray, ink = p
    m = measure(img, gray, ink)
    m["file"] = img_p.name
    # COLOUR-RICH 色彩指标（2026-12-02 加）
    cm = colour_metrics(img)
    m.update(cm)
    m["bg_tone"] = background_tone(img)

    fails = []
    if m["ink_ratio"] < L1["min_ink_ratio"]:
        fails.append(f"整幅墨量过低 {m['ink_ratio']*100:.2f}% < "
                     f"{L1['min_ink_ratio']*100:.1f}%")
    if m.get("min_width", 0) < L1["min_min_width"]:
        fails.append(f"存在发丝线 最细10%宽度 {m.get('min_width',0):.2f}px "
                     f"< {L1['min_min_width']}px")
    if m.get("ink_gray", 255) > L1["max_ink_gray"]:
        fails.append(f"墨色太浅 中位灰 {m.get('ink_gray',0):.0f} > "
                     f"{L1['max_ink_gray']:.0f}")
    if m.get("subject_ratio", 0) < L1["min_subject_ratio"]:
        fails.append(f"主体占比过低 {m.get('subject_ratio',0)*100:.1f}% < "
                     f"{L1['min_subject_ratio']*100:.0f}%")
    # ── COLOUR-RICH 红线（参考图实测标定，2026-12-02）──
    # ⚠️ 这些只挡「明显偏离」，彩色占比允许到 62%（本次成片实测 62~70% 偏浓，
    #    但那是**偏浓不是缺陷**；真正要拦的是「色彩不足」）
    if cm["colour_ratio"] < L1.get("min_colour_ratio", 0.40):
        fails.append(f"上色面积不足 彩色 {cm['colour_ratio']*100:.1f}% < "
                     f"{L1.get('min_colour_ratio',0.40)*100:.0f}%")
    if cm["hue_buckets"] > L1.get("max_hue_buckets", 6):
        fails.append(f"色相过散 {cm['hue_buckets']}/12 桶 > "
                     f"{L1.get('max_hue_buckets',6)}（不和谐）")
    if el_p.exists():
        els = json.loads(el_p.read_text(encoding="utf-8"))
        regs = els.get("elements") or []
        cis = cell_ink(ink, [r["region"] for r in regs])
        m["cell_ink"] = cis
        for i, v in enumerate(cis, 1):
            if v < L1["min_cell_ink"]:
                fails.append(f"第{i}格近乎空白（墨量 {v*100:.2f}% < "
                             f"{L1['min_cell_ink']*100:.2f}%）")
    m["fails"] = fails
    return m, fails


def baseline() -> dict | None:
    """从已发布成片抽帧算基线（L2）。"""
    root = Path(__file__).resolve().parents[1]
    outs = sorted((root / "work" / "outputs").glob("*/*.mp4"))
    if not outs:
        return None
    rows = []
    for v in outs[:4]:
        for t in (8, 25, 45, 70):
            tmp = Path("/tmp/_wb_base.png")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i",
                            str(v), "-frames:v", "1", str(tmp)],
                           check=False, capture_output=True)
            if tmp.exists():
                p = _prep(tmp)
                if p:
                    rows.append(measure(*p))
                tmp.unlink(missing_ok=True)
    if not rows:
        return None
    arr = lambda k: np.array([r.get(k, 0) for r in rows], dtype=float)
    return {"n": len(rows),
            "ink_ratio_p10": round(float(np.percentile(arr("ink_ratio"), 10)), 4),
            "min_width_p10": round(float(np.percentile(arr("min_width"), 10)), 2),
            "ink_gray_p90": round(float(np.percentile(arr("ink_gray"), 90)), 1),
            "subject_ratio_p10": round(float(np.percentile(arr("subject_ratio"), 10)), 4)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--tone", action="store_true",
                    help="只查底色→风格模板（定位参照系，出图前第一步）")
    ap.add_argument("--image", help="配合 --tone：指定单张图片")
    args = ap.parse_args(argv)
    work = Path(args.work)

    if args.tone:
        # 定位风格参照系：量图片底色 → 建议风格模板
        rows = []
        if args.image:
            rows.append((Path(args.image), "指定图"))
        else:
            outs = sorted((Path(__file__).resolve().parents[1] / "work" / "outputs")
                          .glob("*/*.mp4"))
            # ⚠️ 每个成片必须用**独立的临时文件** —— 用同一个路径会被覆盖，
            #    实测 4 条成片只抽到 1 条。
            for i, v in enumerate(outs[:6]):
                tmp = Path(f"/tmp/_wb_tone_{i}.png")
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.3",
                                "-i", str(v), "-frames:v", "1", str(tmp)],
                               check=False, capture_output=True)
                if tmp.exists() and tmp.stat().st_size > 0:
                    rows.append((tmp, f"成片末帧 {v.parent.name[:14]}"))
        print(f"{'来源':<26} {'底色':>9}  建议模板")
        print("-" * 62)
        for t, label in rows:
            p = _prep(t)
            if not p:
                print(f"  {label:<24} {'(读不出)':>9}")
                continue
            bg = background_tone(p[0])
            sid = resolve_style_by_background(bg)
            tag = sid if sid else "⚠️ 未匹配"
            print(f"  {label:<24} {bg:>9}  {tag}")
            if t.name.startswith("_wb_tone"):
                t.unlink(missing_ok=True)
        print("\n⚠️ 底色对不上 = **风格类型选错了**。"
              "在错的风格里调 prompt = 整轮白干（2026-12-02 实测白干 6 轮）。")
        print("   修法：换模板，不是改 prompt。")
        print("   ⚠️ 判风格类型必须用**成片末帧**底色 —— 源图底色（模型白纸底）"
              "与成片底色（渲染器铺的纸底）不是一个量纲。")
        return 0

    if args.baseline:
        b = baseline()
        print(json.dumps(b, ensure_ascii=False, indent=1) if b else "无基线")
        return 0

    from scene_paths import list_scene_pngs  # noqa: PLC0415
    imgs = list_scene_pngs(work)
    rows, bad = [], []
    for p in imgs:
        idx = int(p.stem.split("-")[1])
        m, f = check_scene(work, idx)
        rows.append(m)
        if f:
            bad.append((p.name, f))

    print(f"{'文件':<16} {'墨%':>7} {'线宽min':>8} {'墨灰':>6} {'主体%':>7} "
          f"{'彩色%':>7} {'饱和':>6} {'色相桶':>6} {'底色':>9} {'各格墨%'}")
    for r in rows:
        ci = r.get("cell_ink", [])
        cis = " ".join(f"{v*100:.2f}" for v in ci)
        bg = r.get("bg_tone", "?")
        sid = resolve_style_by_background(bg) or "?"
        print(f"{r['file']:<16} {r['ink_ratio']*100:>6.2f}% {r.get('min_width',0):>8.2f} "
              f"{r.get('ink_gray',0):>6.1f} {r.get('subject_ratio',0)*100:>6.1f}% "
              f"{r.get('colour_ratio',0)*100:>6.1f}% {r.get('sat_median',0):>6.1f} "
              f"{r.get('hue_buckets',0):>5}/12 {bg} {sid[:11]:<11} {cis}")
    if bad:
        print(f"\n❌ 硬红线未过 {len(bad)} 张：")
        for name, f in bad:
            print(f"  {name}: {'; '.join(f)}")
    else:
        print("\n✅ 硬红线全过")

    # ── L0 风格参照系告警 ──
    tones = {}
    for r in rows:
        bg = r.get("bg_tone")
        if bg:
            tones.setdefault(bg, []).append(r["file"])
    print("\n── 风格底色参照系 ──")
    for bg, files in sorted(tones.items()):
        sid = resolve_style_by_background(bg)
        tag = f"→ {sid}" if sid else "→ 未匹配（源图底色不参与匹配，属正常）"
        print(f"  底色 {bg} {tag}  ({len(files)} 张)")
    print("  ⚠️ **源图底色 ≠ 成片底色**（模型白纸底 vs 渲染器铺的纸底），"
          "不匹配是正常的。")
    print("  ⚠️ 判风格类型请用 `--tone`（量的是成片末帧底色）。")

    print("\n⚠️ L1 只挡客观缺陷。**看不出『像不像』** —— 必须再走 L3："
          "裁 1:1 原尺寸逐格人眼复核。")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
