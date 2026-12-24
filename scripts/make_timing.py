#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成 timing.json —— 每幕每格的作画时长 + 幕末定格时长。

🔴 为什么必须有这个脚本（2026-12-14 修）：

   `wb.py` 的渲染器（`stage_annotate` / `stage_render`）从 `timing.json` 读
   两样东西：
     · `perPanelMs` —— 每格画多久
     · `freezeSec`  —— 画完定格几秒
   **但全仓没有任何脚本写这个文件**（grep 零命中）⇒
   渲染器退回「均分」：每格吃满「幕长 - 起笔 - 凝视」，
   结尾只剩 0.6 秒凝视 ⇒ **用户要的「定格 2-3 秒」永远做不到**，
   而且 `check_timing.py` 算出来的定格恒为 0.6s ⇒ 永远判「定格过短」。

   ⇒ 这个脚本把「定格」和「每格时长」按用户定的标准算出来落盘。

判据（用户 2026-12-08 / 2026-12-14 原话）：
   「1 格至少 6-8 秒，每幕画完定格停留 2-3 秒」
   ⇒ 幕长 = 起笔(0.25s) + 格数 × 每格作画(6~8s) + 定格(2~4s)

用法：
  python scripts/make_timing.py --work work/<proj>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 渲染器常量（annotate.py）—— 起笔留白
LEAD_IN_MS = 250
# 用户定的标准
PANEL_MIN = 6.0
PANEL_MAX = 8.0
HOLD_MIN = 2.0
HOLD_MAX = 4.0
DEFAULT_PANELS = 3


def solve_panel(dur: float, n: int) -> tuple[float, float] | None:
    """给定幕长和格数，求 (freeze_sec, per_panel_sec)。

    优先让每格接近 7 秒（区间中值），定格落在 [HOLD_MIN, HOLD_MAX]。
    无解返回 None（调用方负责报告）。
    """
    best = None
    for f10 in range(int(HOLD_MIN * 10), int(HOLD_MAX * 10) + 1):
        f = f10 / 10.0
        p = (dur - LEAD_IN_MS / 1000.0 - f) / n
        if PANEL_MIN - 1e-9 <= p <= PANEL_MAX + 1e-9:
            score = abs(p - 7.0) + abs(f - 2.5) * 0.1
            if best is None or score < best[0]:
                best = (score, f, p)
    return None if best is None else (best[1], best[2])


def _panels_of(work: Path, n_scenes: int) -> dict[int, int]:
    """每幕格数：优先 prompts.source.json，其次 scenes.source.json。"""
    out: dict[int, int] = {}
    pj = work / "prompts.source.json"
    if pj.exists():
        try:
            src = json.loads(pj.read_text(encoding="utf-8"))
            entries = src.get("entries") if isinstance(src, dict) else src
            for i, e in enumerate(entries or [], 1):
                out[i] = len(e.get("panels") or []) or DEFAULT_PANELS
        except (OSError, json.JSONDecodeError):
            pass
    if not out:
        sj = work / "scenes.source.json"
        if sj.exists():
            try:
                ssrc = json.loads(sj.read_text(encoding="utf-8"))
                for i, sc in enumerate(ssrc.get("scenes") or [], 1):
                    out[i] = int(sc.get("panels") or DEFAULT_PANELS)
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args(argv)
    work = Path(args.work).resolve()

    al_path = work / "alignment.json"
    if not al_path.exists():
        print(f"[err] 找不到 {al_path} —— 先跑 wb.py voice", file=sys.stderr)
        return 2
    al = json.loads(al_path.read_text(encoding="utf-8"))
    scenes = al.get("scenes") or []
    if not scenes:
        print("[err] alignment.json 里没有 scenes", file=sys.stderr)
        return 2

    n_panels = _panels_of(work, len(scenes))
    timing: dict[str, dict] = {}
    bad: list[str] = []
    for sc in scenes:
        idx = int(sc.get("sceneIndex") or 0)
        dur = float(sc.get("durationSec") or 0)
        n = n_panels.get(idx, DEFAULT_PANELS)
        r = solve_panel(dur, n)
        if r is None:
            lo = n * PANEL_MIN + LEAD_IN_MS / 1000.0 + HOLD_MIN
            hi = n * PANEL_MAX + LEAD_IN_MS / 1000.0 + HOLD_MAX
            bad.append(f"幕{idx}: {dur:.1f}s / {n} 格 → 落在 [{lo:.1f}, {hi:.1f}] 之外，"
                       f"无解（改分幕或改格数）")
            continue
        freeze, per = r
        timing[str(idx)] = {
            "perPanelMs": int(round(per * 1000)),
            "freezeSec": round(freeze, 2),
        }
        print(f"  幕{idx:>2}  {dur:>5.1f}s  {n}格  每格 {per:.2f}s  定格 {freeze:.1f}s")

    if bad:
        print("\n[err] 以下幕无解：", file=sys.stderr)
        for b in bad:
            print(f"     {b}", file=sys.stderr)
        print("     ⇒ 改分幕（合并/拆分）或改该幕格数后重跑", file=sys.stderr)
        return 2

    out = work / "timing.json"
    out.write_text(json.dumps(timing, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(f"\n→ {out}（{len(timing)} 幕）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
