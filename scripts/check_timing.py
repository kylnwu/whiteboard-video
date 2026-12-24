#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分幕时长闸门 —— 出图前必过（2026-12-08 用户定）

⚠️ 为什么有这个脚本：
   2026-12-08 事故 —— 425 秒的稿子只分了 12 幕，7 幕超时（最长 69.8 秒，
   一格在屏幕上干挂 23 秒）。**体检告警早就打印出来了**，但那只是
   `wb.py plan` 里的一行 `[warn]`，不阻断流程 → 照样烧了 36 份额度。

   根因不是"没检查"，是**检查形同虚设**。本脚本把它变成硬闸门。

🔒 三条硬约束（用户定的标准）：
   ① 每格作画时长在 [格短, 格长] 内
   ② 每幕画完后定格停留 [定格下限, 定格上限] 内
   ③ **幕长 = 起笔 + 各格作画 + 定格** ⇒ 由格数推导，不是写死的常数

   🔴 2026-12-14 修正（用户指出）：原来 `SCENE_MIN=20 / SCENE_MAX=30`
      是**写死的常数**，等于假设「每幕都是 3 格」。
      但格数可变（1 格居中 / 2 格上下 / 3 格上二下一）——
      1 格幕只有 8~11 秒、2 格幕 14~20 秒、3 格幕 20~27 秒。
      ⇒ 幕长上下限必须**按每幕自己的格数推导**，否则 1 格/2 格幕
      会被这个写死的常数全部误判成「幕太短」。
   ⇒ 判据就一条（用户反馈）：「1 格至少 6-8 秒，每幕画完定格停留 2-3 秒」。

   默认值来自用户 2026-12-08 的原话：
     「每幕保持在20-30秒的区间内…每一格6-8秒画完，3格一共18-24秒，
       然后全部画完定格2-3秒」
     （「20-30 秒」是 3 格情形的推论，不是独立标准。）

用法：
  python scripts/check_timing.py --work <work_dir>              # 校验
  python scripts/check_timing.py --work <work_dir> --json       # 机器可读
  python scripts/check_timing.py --work <work_dir> --relax       # 只警告不退出

退出码：0 = 通过；2 = 不通过（出图阶段必须拦住）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# ── 用户定的标准（2026-12-08）──────────────────────────────────
# ⚠️ **幕长上下限不写死** —— 按每幕自己的格数推导（2026-12-14 用户纠正）。
#    判据（用户反馈）：「1 格至少 6-8 秒，每幕画完定格停留 2-3 秒」。
#    ⇒ 幕长 = 起笔 + 格数 × 每格作画 + 定格
PANEL_MIN = 6.0         # 每格作画最短（秒）
PANEL_MAX = 8.0         # 每格作画最长（秒）
HOLD_MIN = 2.0          # 定格最短（秒）
HOLD_MAX = 4.0          # 定格最长（秒）—— 2026-12-09 用户要求 2~4 秒

# 渲染器常量（annotate.py）—— 起笔留白 + 尾部凝视，不算作画时间
LEAD_IN_MS = 250
TAIL_GAZE_MS = 600

# 每幕格数上限（合并模式固定 3 格；单画面模式 1 格）
DEFAULT_PANELS = 3


def scene_window(n_panels: int) -> tuple[float, float]:
    """给定格数，返回该幕的合法时长区间 (lo, hi)。

    🔴 2026-12-14（用户纠正）：原来这里写死 `SCENE_MIN=20 / SCENE_MAX=30`，
       那是「每幕 3 格」的推论 —— 写死等于假设每幕都是 3 格，
       于是 1 格幕（8~11 秒）、2 格幕（14~20 秒）**全被误判成「幕太短」**。
       ⇒ 幕长上下限必须由格数推导。
    """
    n = max(1, int(n_panels))
    lo = n * PANEL_MIN + LEAD_IN_MS / 1000.0 + HOLD_MIN
    hi = n * PANEL_MAX + LEAD_IN_MS / 1000.0 + HOLD_MAX
    return lo, hi

# ⚠️ 容差（2026-12-08）：幕边界必须落在**整句**边界上（pipeline 限制），
#    而文里有 21 秒的超长句 → 有些切点天然差 0.05~0.15 秒。
#    实测 17 幕里 3 幕卡在这条线上（每格影响 ≤0.04 秒）。
#    这是工程噪声不是设计缺陷，放 0.2 秒容差；超过就真的不合格。
TOLERANCE = 0.2


def _load(work: Path):
    al_path = work / "alignment.json"
    sb_path = work / "storyboard.json"
    if not al_path.exists():
        raise SystemExit(f"[err] 找不到 {al_path} —— 先跑 voice 阶段拿到真实时长")
    al = json.loads(al_path.read_text(encoding="utf-8"))
    sb = json.loads(sb_path.read_text(encoding="utf-8")) if sb_path.exists() else {}
    return al, sb


def check(work: Path, panels: int | None = None) -> dict:
    al, sb = _load(work)

    # 格数：优先从 prompts.source.json 读实际值
    n_panels: dict[int, int] = {}
    pj = work / "prompts.source.json"
    if pj.exists():
        try:
            src = json.loads(pj.read_text(encoding="utf-8"))
            entries = src.get("entries") if isinstance(src, dict) else src
            for i, e in enumerate(entries or [], 1):
                n_panels[i] = len(e.get("panels") or []) or panels or DEFAULT_PANELS
        except (OSError, json.JSONDecodeError):
            pass
    # 🔴 2026-12-14：提示词还没写时，格数从 **scenes.source.json** 读
    #    （agent 语义分幕时已经在每幕上标了 panels）。
    #    没有这一步 ⇒ 闸门会拿「默认 3 格」去判所有幕，
    #    1 格幕/2 格幕的时长就会按 3 格的标准被误判。
    if not n_panels:
        sj = work / "scenes.source.json"
        if sj.exists():
            try:
                ssrc = json.loads(sj.read_text(encoding="utf-8"))
                for i, sc in enumerate(ssrc.get("scenes") or [], 1):
                    n_panels[i] = int(sc.get("panels") or panels or DEFAULT_PANELS)
            except (OSError, json.JSONDecodeError, TypeError, ValueError):
                pass

    scenes = al.get("scenes") or []
    if not scenes:
        raise SystemExit("[err] alignment.json 里没有 scenes —— 先跑 voice 阶段")

    # 显式时长表（timing.json）—— 有它才说明定格是按用户标准排的
    timing = {}
    tp = work / "timing.json"
    if tp.exists():
        try:
            timing = json.loads(tp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            timing = {}

    rows = []
    problems = []
    for sc in scenes:
        idx = sc.get("sceneIndex")
        dur = float(sc.get("durationSec") or 0)
        n = n_panels.get(idx, panels or DEFAULT_PANELS)
        total_ms = dur * 1000.0
        usable = max(0.0, total_ms - LEAD_IN_MS - TAIL_GAZE_MS)
        t = timing.get(str(idx)) or {}
        if t.get("perPanelMs"):
            per_ms = float(t["perPanelMs"])
        else:
            per_ms = usable / n if n else 0
        # ⚠️ 定格口径必须和 annotate.py 一致：
        #    annotate.py 的时间轴 = 起笔(LEAD_IN) → 串行画各格 → 尾部静止。
        #    所以定格 = 幕长 - LEAD_IN - Σ格时长。
        #    TAIL_GAZE_MS 只是「均分时」的预留，**不能再扣一次**
        #    （旧代码扣了 → 定格被少算 0.6 秒 → 幕10 误报 1.6s < 2.0s）。
        hold_ms = (total_ms - LEAD_IN_MS - per_ms * n) / 1000.0
        per_s = per_ms / 1000.0

        bad = []
        # 🔴 2026-12-14（用户纠正）：幕长上下限**按本幕格数推导**，
        #    不再写死 20~30 秒（那是「3 格」的推论）。
        lo, hi = scene_window(n)
        if dur < lo - TOLERANCE:
            bad.append(f"幕太短 {dur:.1f}s < {lo:.1f}s（{n} 格）")
        if dur > hi + TOLERANCE:
            bad.append(f"幕太长 {dur:.1f}s > {hi:.1f}s（{n} 格）")
        if per_s < PANEL_MIN - TOLERANCE:
            bad.append(f"每格 {per_s:.1f}s < {PANEL_MIN}s")
        if per_s > PANEL_MAX + TOLERANCE:
            bad.append(f"每格 {per_s:.1f}s > {PANEL_MAX}s")
        if hold_ms < HOLD_MIN - TOLERANCE:
            bad.append(f"定格 {hold_ms:.1f}s < {HOLD_MIN}s")
        if hold_ms > HOLD_MAX + TOLERANCE:
            bad.append(f"定格 {hold_ms:.1f}s > {HOLD_MAX}s")

        rows.append({
            "scene": idx, "dur": round(dur, 1), "panels": n,
            "perPanel": round(per_s, 2), "hold": round(hold_ms, 2),
            "bad": bad,
        })
        if bad:
            problems.append((idx, bad))

    return {
        "rows": rows,
        "problems": problems,
        "totalSec": round(sum(r["dur"] for r in rows), 1),
        "sceneCount": len(rows),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--panels", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--relax", action="store_true",
                    help="只警告不退出（调试用；出图阶段禁止用）")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    rep = check(work, args.panels)

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0 if not rep["problems"] else 2

    print("=" * 68)
    print("分幕时长闸门 —— 出图前必过")
    print("=" * 68)
    print(f"标准：每格 {PANEL_MIN:.0f}-{PANEL_MAX:.0f}s ｜ "
          f"定格 {HOLD_MIN:.0f}-{HOLD_MAX:.0f}s ｜ "
          f"幕长按格数推导（1格 {scene_window(1)[0]:.1f}-{scene_window(1)[1]:.1f}s"
          f" / 2格 {scene_window(2)[0]:.1f}-{scene_window(2)[1]:.1f}s"
          f" / 3格 {scene_window(3)[0]:.1f}-{scene_window(3)[1]:.1f}s）")
    print(f"{'幕':>4}{'总时长':>9}{'格':>4}{'每格':>8}{'定格':>7}")
    for r in rep["rows"]:
        flag = "  ⚠️ " + "；".join(r["bad"]) if r["bad"] else ""
        print(f"{r['scene']:>4}{r['dur']:>8.1f}s{r['panels']:>4}"
              f"{r['perPanel']:>7.1f}s{r['hold']:>6.1f}s{flag}")
    print(f"\n合计 {rep['totalSec']}s / {rep['sceneCount']} 幕")

    if rep["problems"]:
        print(f"\n[FAIL] {len(rep['problems'])} 幕不符合时长标准：")
        for idx, bad in rep["problems"]:
            print(f"  幕{idx}: {'；'.join(bad)}")
        print("\n必须调整分幕后重跑 plan/voice。")
        print("⚠️ 别带着不合规的分幕去出图 —— "
              "格子在屏幕上停留时间不对，观众会觉得卡住不动。")
        if args.relax:
            print("\n[relax] --relax 已开，只警告不退出")
            return 0
        return 2

    print("\n✓ 时长合规 —— 可以出图")
    return 0


if __name__ == "__main__":
    sys.exit(main())
