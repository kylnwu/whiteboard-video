#!/usr/bin/env python3
"""笔尖手在场检测 —— 白板动画成片的机械验收闸门。

🔴 2026-12-11 用户定：**笔尖手是固定标配，不允许关闭。**

判定依据（按可靠度排序）：
1. **渲染器事实证据** `<video>.hand.json` —— vendor 渲染时写的 sidecar：
   `tip_enabled` / `hand_source` / `hand_exists`。
   这是**渲染器自己声明的事实**，最可靠。
2. **新旧版帧差**（给了 `--old-dir` 时）—— 有手版 vs 无手版逐帧对比，
   差异区域面积 > 阈值 ⇒ 手确实画上去了。

⚠️ 曾试过**模板匹配**（matchTemplate 找手部素材）—— **不可靠，已废弃**：
   实测「无手版」也能拿到 0.365 的相关度（匹配到的根本不是手），
   有手版只比无手版高 0.008 → 无法区分。别再用。

用法：
    python scripts/check_hand_present.py --dir work/xxx/video
    python scripts/check_hand_present.py a.mp4 b.mp4 --old-dir work/xxx/video/_old_nohand

退出码：0 = 全部通过；1 = 有视频检不到手；2 = 参数/证据缺失。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

# 帧差阈值：有手 vs 无手，每帧差异像素占比 > 这个值才算「手在」
DIFF_RATIO_THRESHOLD = 0.0008
DIFF_SAMPLES = 5


def evidence_for(video: Path) -> dict | None:
    """读渲染器写的 sidecar 证据。"""
    side = Path(str(video) + ".hand.json")
    if not side.exists():
        return None
    try:
        return json.loads(side.read_text(encoding="utf-8"))
    except Exception:
        return None


def diff_ratio(old_v: Path, new_v: Path, samples: int = DIFF_SAMPLES) -> tuple[float, list[float]]:
    """新旧版同位置抽帧，算差异像素占比。"""
    co = cv2.VideoCapture(str(old_v))
    cn = cv2.VideoCapture(str(new_v))
    if not co.isOpened() or not cn.isOpened():
        return 0.0, []
    total = int(cn.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    fps = cn.get(cv2.CAP_PROP_FPS) or 30
    dur = total / fps if fps else 0
    ratios: list[float] = []
    for i in range(samples):
        t = dur * (0.15 + 0.7 * i / max(1, samples - 1))
        co.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        cn.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok_o, fo = co.read()
        ok_n, fn = cn.read()
        if not (ok_o and ok_n) or fo is None or fn is None:
            continue
        if fo.shape != fn.shape:
            continue
        d = cv2.absdiff(fo, fn)
        mask = (d.max(axis=2) > 24).astype(np.uint8)
        ratios.append(float(mask.mean()))
    co.release(); cn.release()
    return (max(ratios) if ratios else 0.0), ratios


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="笔尖手在场检测")
    ap.add_argument("videos", nargs="*")
    ap.add_argument("--dir", help="目录")
    ap.add_argument("--pattern", default="scene-*-whiteboard.mp4")
    ap.add_argument("--old-dir", help="无手版目录（做帧差对比用）")
    args = ap.parse_args(argv)

    videos = [Path(v) for v in args.videos]
    if args.dir:
        videos += sorted(Path(args.dir).glob(args.pattern))
    if not videos:
        print("[err] 没指定要检查的视频", file=sys.stderr)
        return 2

    print(f"[check] 检查 {len(videos)} 个视频"
          f"{'（含新旧帧差对比）' if args.old_dir else ''}")
    failed, no_evidence = [], []
    for v in videos:
        if not v.exists():
            print(f"  [skip] {v.name} 不存在")
            continue
        ev = evidence_for(v)
        verdict = None
        detail = ""

        if ev is not None:
            ok = bool(ev.get("tip_enabled")) and bool(ev.get("hand_exists"))
            verdict = ok
            detail = (f"证据 tip_enabled={ev.get('tip_enabled')} "
                      f"hand_exists={ev.get('hand_exists')} "
                      f"height={ev.get('hand_height')}")
            if not ok:
                detail += f" ← ❌ {ev.get('hand_source')}"
        if args.old_dir:
            old_v = Path(args.old_dir) / v.name
            if old_v.exists():
                best, ratios = diff_ratio(old_v, v)
                detail += f" | 帧差最高 {best:.4f} ({' '.join(f'{r:.4f}' for r in ratios)})"
                if verdict is None:
                    verdict = best >= DIFF_RATIO_THRESHOLD
                elif best < DIFF_RATIO_THRESHOLD:
                    verdict = False
                    detail += " ← ❌ 帧差过小，可能没手"
        if verdict is None:
            no_evidence.append(v.name)
            print(f"  ⚠️  {v.name}: 无证据（无 sidecar，也没给 --old-dir）")
            continue
        mark = "✅" if verdict else "❌"
        print(f"  {mark} {v.name}: {detail}")
        if not verdict:
            failed.append(v.name)

    print()
    if failed:
        print(f"[FAIL] {len(failed)}/{len(videos)} 个视频**检不到笔尖手**：", file=sys.stderr)
        for f in failed:
            print(f"       - {f}", file=sys.stderr)
        print("🔴 笔尖手是固定标配。--bare-tip 已从 vendor/wb.py 全部删除。", file=sys.stderr)
        return 1
    if no_evidence:
        print(f"[warn] {len(no_evidence)} 个视频没有可判定的证据：{no_evidence}")
        print("       → 重渲染一次即可生成 .hand.json sidecar")
        return 2
    print(f"[OK] {len(videos)} 个视频全部检到笔尖手")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
