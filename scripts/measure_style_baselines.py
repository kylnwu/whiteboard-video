#!/usr/bin/env python3
"""按画风实测基线（墨迹/笔数/上色/留白）—— 出 `templates/style-baselines.json`。

🔴 为什么要这个（用户 2026-12-19）：
  11 套画风的墨迹天然不同（黑白线稿 5~7%，彩色平涂 9~13%）。
  **禁止跨画风套用同一组阈值** —— 那正是「拿黑白线稿的 10% 去卡彩色平涂」
  的翻车根因（用户：「你判断图片好坏的标准有严重的问题」）。

本脚本做**测量**，不判定。测出来的区间是**体检基线**，不是 pass/fail 判据。

用法：
    python scripts/measure_style_baselines.py --work work/style-baseline
    python scripts/measure_style_baselines.py --work work/style-baseline \
        --out templates/style-baselines.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))


def measure_one(path: Path, cap_long_edge: int = 1920) -> dict:
    """用**渲染器的真实算法**量一张图（跟 check_ink_render.py 同源）。"""
    import cv2  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415
    from check_ink_render import renderer_ink  # noqa: PLC0415

    img = cv2.imread(str(path))
    if img is None:
        return {"file": path.name, "error": "读不出"}
    ink, out_w, out_h = renderer_ink(img, cap_long_edge, None)
    total_px = out_w * out_h
    ink_px = int(ink.sum())
    ink_ratio = ink_px / total_px if total_px else 0.0

    # 线条笔数（连通域数）
    n_labels, _, _, _ = cv2.connectedComponentsWithStats(ink, 8)
    strokes = max(n_labels - 1, 0)

    # 上色面积（非墨迹的饱和色像素占比）
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1]
    colored = int((sat > 40).sum())
    color_ratio = colored / total_px if total_px else 0.0

    # 留白 = 底色像素占比（接近 canvas 色的）
    return {
        "file": path.name,
        "size": f"{out_w}x{out_h}",
        "ink_pct": round(ink_ratio * 100, 2),
        "strokes": strokes,
        "color_pct": round(color_ratio * 100, 2),
        "ink_px": ink_px,
        "np_pixels": total_px,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True, help="基线工作区（含 images/）")
    ap.add_argument("--out", default=None, help="输出 json 路径")
    ap.add_argument("--cap-long-edge", type=int, default=1920)
    args = ap.parse_args(argv)

    work = Path(args.work).expanduser().resolve()
    idir = work / "images"
    if not idir.is_dir():
        print(f"[err] 没有 images 目录: {idir}", file=sys.stderr)
        return 2

    # 从文件名解析画风：baseline-<style>-<NN>.png
    by_style: dict[str, list[dict]] = {}
    for p in sorted(idir.glob("baseline-*.png")):
        m = re.match(r"baseline-(.+?)-(\d+)\.png$", p.name)
        if not m:
            continue
        style = m.group(1)
        try:
            r = measure_one(p, args.cap_long_edge)
        except Exception as e:  # noqa: BLE001
            print(f"  [warn] {p.name}: {e}", file=sys.stderr)
            continue
        r["style"] = style
        by_style.setdefault(style, []).append(r)
        print(f"  {p.name}: 墨迹 {r['ink_pct']}% / {r['strokes']} 笔 / "
              f"上色 {r['color_pct']}%")

    if not by_style:
        print("[err] 没找到 baseline-*.png", file=sys.stderr)
        return 2

    out = {
        "_说明": (
            "按画风实测的体检基线（墨迹/笔数/上色）。"
            "**只做体检参考，不是 pass/fail 判据**。"
            "判图看表达层+观感层，见 references/image-judgement-standard.md。"
        ),
        "_measured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "_source": str(idir),
        "_sample_size_warning": (
            "每套画风样本 < 5 张 ⇒ 区间只能作粗略参考，不得作为判定依据。"
            "要当判据用，先按 §0x05 校准（当前已暂停）。"
        ),
        "styles": {},
    }
    for style, rows in sorted(by_style.items()):
        inks = sorted(r["ink_pct"] for r in rows)
        colors = sorted(r["color_pct"] for r in rows)
        strokes = sorted(r["strokes"] for r in rows)
        n = len(rows)
        out["styles"][style] = {
            "n": n,
            "ink_pct": {"min": inks[0], "max": inks[-1],
                        "median": inks[n // 2] if n % 2 else
                        round((inks[n // 2 - 1] + inks[n // 2]) / 2, 2)},
            "color_pct": {"min": colors[0], "max": colors[-1],
                          "median": colors[n // 2] if n % 2 else
                          round((colors[n // 2 - 1] + colors[n // 2]) / 2, 2)},
            "strokes": {"min": strokes[0], "max": strokes[-1],
                        "median": strokes[n // 2] if n % 2 else
                        (strokes[n // 2 - 1] + strokes[n // 2]) // 2},
            "files": [r["file"] for r in rows],
        }
        s = out["styles"][style]
        print(f"\n[{style}] n={n}  墨迹 {s['ink_pct']['min']}~{s['ink_pct']['max']}% "
              f"(中位 {s['ink_pct']['median']}%)  "
              f"上色 {s['color_pct']['min']}~{s['color_pct']['max']}%  "
              f"笔数 {s['strokes']['min']}~{s['strokes']['max']}")

    dest = Path(args.out) if args.out else None
    if dest:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
        print(f"\n✓ 已写入 {dest}")
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
