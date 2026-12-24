#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
稳定子句时间轴 —— 分幕切点的粒度来源（2026-12-08 新增）

⚠️ 为什么需要：
   ① 句级边界太稀疏 —— 425 秒的稿子只有 88 句，DP 在句边界上
      凑不出「每幕 20.25~27.25 秒」这个窗口（17/18/19 幕全部无解）。
   ② 切点落在句中间 → 相邻幕**共享同一句** → storyboard.py 按整句
      锚点定位 → 内容重复或断层。

解法：把时间轴细化到**子句**（标点级），切点落在子句边界上：
   - 粒度足够细（88 句 → 273+ 子句）
   - 子句边界 = 文本边界 → 不共享句子

子句时长：在句内按**字符数比例**插值（与 timeline.json 的句时长一致，
不引入 durations.json 的漂移）。

输出：work/clause_timeline.json
  {"clauses":[{"i","sent","text","start","end","dur"}], "boundaries":[...]}
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

# 在这些标点后切子句（保留标点）
SPLIT_RE = re.compile(r"(?<=[，、；：！？])")


def build(work: Path, text_file: Path | None = None) -> dict:
    from storyboard import split_sentences

    tl_path = work / "timeline.json"
    if not tl_path.exists():
        raise SystemExit(f"[err] 找不到 {tl_path} —— 先跑 sentence_timeline.py")
    tl = json.loads(tl_path.read_text(encoding="utf-8"))

    if text_file:
        text = text_file.read_text(encoding="utf-8-sig")
    else:
        text = (work / "script.txt").read_text(encoding="utf-8-sig")
    sents = split_sentences(text)
    if len(sents) != len(tl["sentences"]):
        raise SystemExit(
            f"[err] 句子数对不上：文本 {len(sents)} vs timeline {len(tl['sentences'])}"
            " —— timeline.json 是旧的，重跑 sentence_timeline.py")

    clauses = []
    for i, (s, meta) in enumerate(zip(sents, tl["sentences"])):
        parts = [p for p in SPLIT_RE.split(s) if p.strip()] or [s]
        nchar = sum(len(p) for p in parts) or 1
        t = meta["start"]
        dur = meta["dur"]
        for j, p in enumerate(parts):
            cd = dur * len(p) / nchar if j < len(parts) - 1 else (meta["end"] - t)
            clauses.append({"sent": i + 1, "text": p,
                            "start": round(t, 3),
                            "end": round(t + cd, 3),
                            "dur": round(cd, 3)})
            t += cd

    bounds = [0.0] + [c["end"] for c in clauses]
    for i, c in enumerate(clauses):
        c["i"] = i + 1
    rep = {"nClauses": len(clauses), "nSentences": len(sents),
           "boundaries": [round(x, 3) for x in bounds], "clauses": clauses}
    (work / "clause_timeline.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--text-file", default="")
    args = ap.parse_args(argv)
    work = Path(args.work).resolve()
    tf = Path(args.text_file).resolve() if args.text_file else None
    rep = build(work, tf)
    ds = [c["dur"] for c in rep["clauses"]]
    print(f"[clauses] {rep['nClauses']} 个子句 / {rep['nSentences']} 句")
    print(f"           子句时长 min {min(ds):.2f} / 中位 {sorted(ds)[len(ds)//2]:.2f} "
          f"/ max {max(ds):.2f}")
    print(f"           → {work/'clause_timeline.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
