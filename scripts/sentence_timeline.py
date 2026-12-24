#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
稳定句子时间轴 —— 与分幕无关（2026-12-08 新增）

⚠️ 为什么需要这个：
   `durations.json` 的句级时长是**按「幕内字数比例」分配**的
   （wb.py: `sent_durs.append(sc["durationSec"] * w / tot)`），
   而 `sc["durationSec"]` 又来自对齐 —— 对齐的目标时刻也是**按幕**算的。

   → **分幕一变，所有句子的时长都变** → 幕时长又变 → 再分幕又变…
   → 死循环。实测：同一份音频、同样的切分意图，句 30 的时长
      在两次运行间从 13.9s 跳到 11.7s。

   本脚本绕开这个环：**直接测音频**，用静音检测 + DP 得到每句的真实起止，
   **完全不依赖分幕**。拿到这条稳定时间轴后，分幕 DP 才有可靠输入。

用法：
  python scripts/sentence_timeline.py --work <work_dir> [--text-file ...]
输出：
  <work>/timeline.json  {"sentences":[{"start","end","dur"}...], "boundaries":[...]}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def build(work: Path, text_file: Path | None = None) -> dict:
    from audio_align import detect_silences, probe_duration, _dp_range
    from storyboard import split_sentences

    audio = work / "audio" / "full.mp3"
    if not audio.exists():
        raise SystemExit(f"[err] 找不到 {audio} —— 先跑 voice 阶段")

    if text_file:
        text = text_file.read_text(encoding="utf-8-sig")
    else:
        text = (work / "script.txt").read_text(encoding="utf-8-sig")
    sents = split_sentences(text)
    if not sents:
        raise SystemExit("[err] 切不出句子")

    total = probe_duration(audio)
    sils = detect_silences(audio)
    if not sils:
        raise SystemExit("[err] 没检测到静音段 —— 音频异常？")

    # 候选点：静音段中点
    pool = sorted(((s + e) / 2.0, e - s) for s, e in sils)

    # 目标：第 i 句末的时刻（全局字数比例，因为整篇是 1 段）
    weights = [len(s) for s in sents]
    tot_w = sum(weights) or 1
    targets: list[float] = []
    acc = 0
    for w in weights:
        acc += w
        targets.append(total * acc / tot_w)
    # 末尾是硬边界（音频结束）
    targets[-1] = total

    # DP：给每个句边界选一个静音候选点
    picked = _dp_range(targets, pool)
    if picked is None:
        # 候选不够 → 只用比例
        bounds = [0.0] + targets
        method = "proportional"
    else:
        bounds = [0.0] + [p[0] for p in picked]
        method = "silence_dp"

    out = []
    for i, s in enumerate(sents):
        a, b = bounds[i], bounds[i + 1]
        out.append({"i": i + 1, "text": s, "start": round(a, 3),
                    "end": round(b, 3), "dur": round(b - a, 3)})

    rep = {
        "method": method,
        "totalSec": round(total, 3),
        "nSentences": len(sents),
        "silences": len(sils),
        "boundaries": [round(x, 3) for x in bounds],
        "sentences": out,
    }
    (work / "timeline.json").write_text(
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
    durs = [s["dur"] for s in rep["sentences"]]
    print(f"[timeline] {rep['method']}  句数 {rep['nSentences']}  "
          f"静音候选 {rep['silences']}  总时长 {rep['totalSec']}s")
    print(f"           句时长 min {min(durs):.2f} / 中位 "
          f"{sorted(durs)[len(durs)//2]:.2f} / max {max(durs):.2f}")
    print(f"           → {work/'timeline.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
