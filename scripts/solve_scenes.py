#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分幕求解器 —— 从实测音频算出「零违规」分幕（2026-12-08 新增）

⚠️ 为什么需要这个脚本（血泪教训）：
   整句级 DP 在「每幕 20.25~27.25 秒」窗口内**全部无解**
   （88 个句边界太稀疏，16~21 幕都凑不出来）。
   唯一有解的是**子句级**（273 个子句）→ 17 幕零违规。

用户定的标准（2026-12-08）：
   每幕 20-30 秒 / 每格 6-8 秒 / 画完定格 2-3 秒
   → 充要条件：幕长 ∈ [3×6+0.25+2, 3×8+0.25+3] = [20.25, 27.25]

输出三个文件：
   1. scene_bounds.json  —— 每幕末的目标时刻（喂给 alignment，别让它猜）
   2. scenes.source.json —— 每幕的句范围（startSent/endSent，显式句号）
   3. 打印每幕的时长/每格/定格，供人工核对

用法：
  python scripts/solve_scenes.py --work <work_dir> [--panels 3]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

LEAD_IN = 0.250          # annotate.py 的 LEAD_IN_MS
# 🔴 2026-12-09 用户要求：幕末定格最少 2 秒、最多 4 秒。
#    分幕时就把定格算进 DP 窗口（lo/hi 含 FREEZE_MIN/MAX），
#    文案过长时靠**加大定格**吸收多余时间，让每格作画仍落在 6~8 秒。
FREEZE_MIN, FREEZE_MAX = 2.0, 4.0
# 🔴 2026-12-09 用户：每幕格数可变 —— 1 格居中 / 2 格上下 / 3 格上二下一
ALLOWED_CELLS = (1, 2, 3)
PANEL_MIN, PANEL_MAX = 6.0, 8.0


def _panel_for(total: float, panels: int):
    """给定幕长，找 freeze∈[2,3] 使每格∈[6,8]。返回 (freeze, per) 或 None。"""
    best = None
    for f10 in range(int(FREEZE_MIN * 10), int(FREEZE_MAX * 10) + 1):
        f = f10 / 10.0
        p = (total - LEAD_IN - f) / panels
        if PANEL_MIN - 1e-9 <= p <= PANEL_MAX + 1e-9:
            score = abs(p - 7.0)
            if best is None or score < best[0]:
                best = (score, f, p)
    return None if best is None else (best[1], best[2])


def _violation(total: float, panels: int) -> float:
    """越界量（秒）：每格超出 [6,8] 的部分 + 定格超出 [2,3] 的部分。"""
    best_p, best_f, viol = None, None, 0.0
    for f10 in range(int(FREEZE_MIN * 10), int(FREEZE_MAX * 10) + 1):
        f = f10 / 10.0
        p = (total - LEAD_IN - f) / panels
        v = max(0.0, PANEL_MIN - p) + max(0.0, p - PANEL_MAX)
        v += max(0.0, FREEZE_MIN - f) + max(0.0, f - FREEZE_MAX)
        if best_p is None or v < best_viol if False else (best_p is None or v < viol):
            best_p, best_f, viol = p, f, v
    return viol


def build(work: Path, panels: int = 3, allow_mixed: bool = False) -> dict:
    ct_path = work / "clause_timeline.json"
    tl_path = work / "timeline.json"
    if not ct_path.exists():
        raise SystemExit(f"[err] 找不到 {ct_path} —— 先跑 clause_timeline.py")
    if not tl_path.exists():
        raise SystemExit(f"[err] 找不到 {tl_path} —— 先跑 sentence_timeline.py")

    ct = json.loads(ct_path.read_text(encoding="utf-8"))
    tl = json.loads(tl_path.read_text(encoding="utf-8"))
    clauses = ct["clauses"]
    sents = tl["sentences"]

    # ── 候选切点 = 音频真实静音点 ──────────────────────────
    # ⚠️ 为什么不用子句插值时刻（2026-12-08 实测）：
    #    子句时刻是**按字数比例插值**出来的（句内语速不均 → 偏 2.5 秒
    #    中位、7.6 秒最大）。而 alignment 的 DP 会把幕边界**吸附到最近的
    #    静音点** → 目标时刻和实际落点差 2-5 秒 → 幕时长全错
    #    （实测幕2 目标 49.28s → 实际落在 51.22s，幕长 27.6s 超标）。
    #
    #    所以：DP 的候选切点直接用**静音点**（真实停顿），
    #    目标时刻 = 选中的静音点 → alignment 吸附零偏差。
    from audio_align import detect_silences
    audio = work / "audio" / "full.mp3"
    if not audio.exists():
        raise SystemExit(f"[err] 找不到 {audio} —— 先跑 voice 阶段")
    sils = detect_silences(audio)
    if not sils:
        raise SystemExit("[err] 没检测到静音段")
    sil_pts = sorted((s + e) / 2.0 for s, e in sils)
    total_audio = sil_pts[-1] if sil_pts else 0.0
    # 结尾也算一个候选（末幕的边界）
    from audio_align import probe_duration
    total_audio = probe_duration(audio)
    cb = [0.0] + [t for t in sil_pts if t < total_audio - 1.0] + [total_audio]

    # ── 幕数搜索范围：由**实测总时长**推导，不写死 ──────────────
    # 🔴 2026-12-14 修正（用户指出）：原来写死 `range(12, 26)`，
    #    那是 425 秒长稿的幕数区间 —— 短稿（145 秒）在这个范围里
    #    **必然无解**（每幕 20.25~27.25 秒 ⇒ 145 秒只能切 5~7 幕）。
    #    ⇒ 幕数必须随文案长短浮动，这是分幕的本质，不是特例。
    #
    #    推导：每幕时长窗口 [lo, hi]（由格数决定）→ 幕数 ∈ [total/hi, total/lo]
    #    下界再留 1 幕余量（DP 边界吸附误差可能让最末幕偏短）。
    if allow_mixed:
        lo_scene = 1 * PANEL_MIN + LEAD_IN + FREEZE_MIN   # 1 格：8.25s
        hi_scene = 3 * PANEL_MAX + LEAD_IN + FREEZE_MAX   # 3 格：28.25s
    else:
        lo_scene = panels * PANEL_MIN + LEAD_IN + FREEZE_MIN
        hi_scene = panels * PANEL_MAX + LEAD_IN + FREEZE_MAX
    k_min = max(1, int(total_audio // hi_scene) - 1)
    k_max = max(k_min, int(total_audio // lo_scene) + 2)
    # 目标幕数：让**平均幕长**落在用户区间中值 24 秒附近
    # ⚠️ 原来写死 17（同样是 425 秒长稿的产物）→ 145 秒的稿子
    #    会因为「离 17 越近越好」而选到明显偏少的幕数。
    target_k = max(1, round(total_audio / 24.0))
    print(f"  总时长 {total_audio:.1f}s → 搜索 {k_min}~{k_max} 幕"
          f"（目标 {target_k} 幕，平均 {total_audio / target_k:.1f}s/幕）")

    best = None
    for K in range(k_min, k_max + 1):
        cuts = _solve_k(cb, panels, K, allow_mixed)
        if not cuts:
            continue
        viol = []
        for i, cut in enumerate(cuts, 1):
            j, e = cut[0], cut[1]
            pc = cut[2] if len(cut) > 2 else panels
            total = cb[e] - cb[j]
            r = _panel_for(total, pc)
            if r is None:
                viol.append((i, round(total, 2), pc))
        print(f"  {K:2d} 幕: 越界 {len(viol)} "
              + ("✓ 零违规" if not viol else str(viol)))
        # 选幕数：零违规优先；同为零违规时取**平均幕长最接近 24 秒**的那个
        # ⚠️ 原来写死 `abs(len(cuts) - 17)` —— 17 是 425 秒长稿的幕数，
        #    短稿会被这个锚点带偏。改成「离目标幕数 target_k 越近越好」。
        if best is None or (len(viol), abs(len(cuts) - target_k)) < (len(best[1]), abs(best[2] - target_k)):
            best = (cuts, viol, K)
    if best is None:
        raise SystemExit("[err] 找不到任何可行分幕")

    cuts, viol, K = best
    # 🔴 2026-12-14 修正：`_solve_k` 返回的是 **3 元组** (j, i, pc)，
    #    这里原来按 2 元组解包 → ValueError。
    #    （备份版跑 2026-12-11 那个成功项目同样崩在这里 ——
    #    说明这条路径长期是坏的，上次是靠手写分幕绕过去的。）
    bounds = [cb[cut[1]] for cut in cuts]
    starts = [0.0] + bounds[:-1]
    # 句范围：幕起点时刻 → 幕终点时刻，各自落在哪一句
    # 边界句归**后一幕**（下一幕从它开始），前一幕往前收一句
    ranges = []
    prev_end = 0
    for i, (st_t, en_t) in enumerate(zip(starts, bounds), 1):
        first_sent = _sent_range_at(st_t + 0.01, clauses)
        last_sent = _sent_range_at(en_t - 0.01, clauses)
        s = first_sent if first_sent > prev_end else prev_end + 1
        ranges.append((s, last_sent))
        prev_end = last_sent
    # 强制首尾相接
    fixed = []
    prev_end = 0
    for s, e in ranges:
        ss = s if s > prev_end else prev_end + 1
        fixed.append((ss, e))
        prev_end = e
    if fixed[0][0] != 1 or fixed[-1][1] != len(sents):
        raise SystemExit(f"[err] 句范围不完整：{fixed[0]} … {fixed[-1]}"
                         f"（全文 {len(sents)} 句）")
    for i in range(1, len(fixed)):
        if fixed[i][0] != fixed[i - 1][1] + 1:
            raise SystemExit(f"[err] 幕{i+1} 句范围断层：{fixed[i-1]} → {fixed[i]}")

    # 🔴 2026-12-09：每幕的格数写进 scene_bounds.json（变格数的落点）
    per_scene_panels = [int(c[2]) if len(c) > 2 else panels for c in cuts]
    (work / "scene_bounds.json").write_text(
        json.dumps({"bounds": [round(x, 3) for x in bounds],
                    "panels": panels,
                    "panelsPerScene": per_scene_panels,
                    "nScenes": K},
                   ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    return {"cuts": cuts, "bounds": bounds, "ranges": fixed,
            "viol": viol, "K": K, "clauses": clauses, "sents": sents}


def _solve_k(bounds: list[float], panels: int, K: int,
             allow_mixed: bool = False):
    n = len(bounds) - 1
    INF = float("inf")
    lo = panels * PANEL_MIN + LEAD_IN + FREEZE_MIN
    hi = panels * PANEL_MAX + LEAD_IN + FREEZE_MAX
    d = [[INF] * (n + 1) for _ in range(K + 1)]
    pv = [[None] * (n + 1) for _ in range(K + 1)]
    d[0][0] = 0.0
    # 🔴 2026-12-09：每幕枚举格数（allow_mixed 时 1/2/3 都可选）
    cell_opts = ALLOWED_CELLS if allow_mixed else (panels,)
    for k in range(1, K + 1):
        for i in range(k, n + 1):
            for j in range(i - 1, max(-1, i - 40), -1):
                if d[k - 1][j] == INF:
                    continue
                total = bounds[i] - bounds[j]
                for pc in cell_opts:
                    lo_c = pc * PANEL_MIN + LEAD_IN + FREEZE_MIN
                    hi_c = pc * PANEL_MAX + LEAD_IN + FREEZE_MAX
                    if total < lo_c - 1e-9 or total > hi_c + 1e-9:
                        continue
                    r = _panel_for(total, pc)
                    if r is None:
                        continue
                    f, per = r
                    c = (d[k - 1][j] + abs(per - 7.0) * 0.01
                         + abs(f - 2.5) * 0.01 + (pc - 1) * 0.001)
                    if c < d[k][i]:
                        d[k][i] = c
                        pv[k][i] = (j, pc)
    if d[K][n] == INF:
        return None
    cuts = []
    i = n
    k = K
    while k > 0:
        j, pc = pv[k][i]
        cuts.append((j, i, pc))
        i = j
        k -= 1
    cuts.reverse()
    return cuts


def _sent_range_at(t: float, clauses: list[dict]) -> int:
    """时刻 t 落在哪个子句 → 返回该子句所属的句序号（1-based）。"""
    for c in clauses:
        if c["start"] <= t <= c["end"] + 1e-9:
            return int(c["sent"])
    return int(clauses[-1]["sent"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--panels", type=int, default=3)
    ap.add_argument("--write-scenes", action="store_true",
                    help="同时写 scenes.source.json")
    ap.add_argument("--reasons", default="",
                    help="每幕讲什么，逗号分隔，会写进 scenes.source.json")
    ap.add_argument("--keep-reasons", action="store_true",
                    help="复用现有 scenes.source.json 的 reason（只更新句号）")
    ap.add_argument("--allow-mixed-cells", action="store_true",
                    help="每幕格数可变（1 格居中 / 2 格上下 / 3 格上二下一）—— "
                         "DP 对每一幕枚举可用格数。⚠️ 短稿需要它："
                         "3 格固定模式要求每幕 20.25~27.25 秒，"
                         "总时长不够切出足够幕数时只有混合格数有解")
    args = ap.parse_args(argv)
    work = Path(args.work).resolve()
    rep = build(work, args.panels, args.allow_mixed_cells)
    cuts, bounds, ranges, viol = rep["cuts"], rep["bounds"], rep["ranges"], rep["viol"]
    _ps = rep.get("panelsPerScene") or [args.panels] * rep.get("K", 0)
    _pc_desc = (f"格数可变 {_ps}" if args.allow_mixed_cells
                else f"每幕 {args.panels} 格")
    print(f"\n★ {rep['K']} 幕（{_pc_desc}），越界 {len(viol)}")
    print(f"{'幕':>3}{'句':>10}{'幕长':>9}{'每格':>8}{'定格':>7}")
    for i, ((s, e), bt) in enumerate(zip(ranges, bounds), 1):
        start = 0.0 if i == 1 else bounds[i - 2]
        total = bt - start
        _pc = _ps[i - 1] if i - 1 < len(_ps) else args.panels
        r = _panel_for(total, _pc)
        f, p = r if r else (3.0, (total - LEAD_IN - 3.0) / _pc)
        print(f"{i:>3}{f'{s}-{e}':>10}{total:>8.2f}s{p:>7.2f}s{f:>6.1f}s"
              f"{f'  {_pc}格':>6}")
    # 每幕格数（allow_mixed 时由 DP 决定）
    if args.write_scenes:
        reasons = [x.strip() for x in args.reasons.split(",") if x.strip()]
        # 复用现有 scenes.source.json 里的 reason（幕数变了但讲什么不变）
        if args.keep_reasons:
            _old = work / "scenes.source.json"
            if _old.exists():
                try:
                    _o = json.loads(_old.read_text(encoding="utf-8"))
                    _rs = (_o.get("scenes") or [])
                    # 按顺序复用；幕数变了就按位置对应
                    reasons = [(_rs[i].get("reason") or "")
                               if i < len(_rs) else ""
                               for i in range(len(ranges))]
                except (OSError, json.JSONDecodeError):
                    pass
        scenes = []
        for i, (s, e) in enumerate(ranges, 1):
            sc = {"startSent": s, "endSent": e}
            # 🔴 2026-12-09：每幕的格数（1 居中 / 2 上下 / 3 上二下一）
            if i - 1 < len(_ps):
                sc["panels"] = int(_ps[i - 1])
            if i - 1 < len(reasons) and reasons[i - 1]:
                sc["reason"] = reasons[i - 1]
            scenes.append(sc)
        (work / "scenes.source.json").write_text(
            json.dumps({"_schema": 1, "scenes": scenes},
                       ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"\n→ {work/'scenes.source.json'}（{len(scenes)} 幕，显式句号）")
    print(f"→ {work/'scene_bounds.json'}（{len(bounds)} 个边界时刻）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
