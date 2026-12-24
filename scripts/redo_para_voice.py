#!/usr/bin/env python3
"""只重做某一段（或某一句）的配音，并重拼整篇 + 重算时间轴。

🔴 为什么需要这个（2026-12-11）：
   `wb.py voice` 会把**整篇 88 句**全部重新合成一遍。
   实际需求常常只是「改了一个字」（比如「减之前很…」→「减之前先…」）。
   ⇒ 重跑 88 句 = 白烧 87 段的额度。

   本脚本：**只合成要改的那一段** → 复用其它段 → 按 wb.py 同样的
   **WAV 域样本级**方式重拼 full.mp3 → 更新 durations.json → 重跑对齐。

用法：
    # 重做第 9 段（文本取 work/script.para.txt 的第 9 段）
    python scripts/redo_para_voice.py --work work/<proj> --para 9

    # 重做某段但文本手工指定
    python scripts/redo_para_voice.py --work work/<proj> --para 9 --text-file new.txt

    # 只重做、不重拼（只预览时长）
    python scripts/redo_para_voice.py --work work/<proj> --para 9 --dry-run
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / "scripts"


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, **kw)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="只重做某一段配音")
    ap.add_argument("--work", required=True)
    ap.add_argument("--para", type=int, required=True, help="段号（1-based）")
    ap.add_argument("--text-file", help="该段的新文本（默认取 script.para.txt 对应段）")
    ap.add_argument("--dry-run", action="store_true", help="只算，不合成")
    args = ap.parse_args(argv)

    work = Path(args.work).expanduser().resolve()
    adir = work / "audio"
    para_file = work / "script.para.txt"

    if not para_file.exists():
        print(f"[err] 找不到 {para_file}", file=sys.stderr)
        return 2
    paras = [p for p in para_file.read_text(encoding="utf-8").split("\n\n") if p.strip()]
    if not (1 <= args.para <= len(paras)):
        print(f"[err] 段号越界：1..{len(paras)}", file=sys.stderr)
        return 2

    text = paras[args.para - 1]
    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8-sig").strip()

    src_mp3 = adir / f"para-{args.para:02d}.mp3"
    print(f"[para {args.para}] {len(text)} 字")
    print(f"  文本: {text[:60]}…")

    if args.dry_run:
        if src_mp3.exists():
            print(f"  [dry-run] 现有 {src_mp3.name} 未改动")
        return 0

    # ① 备份旧段
    if src_mp3.exists():
        bak = adir / "_old_redo" / src_mp3.name
        bak.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_mp3, bak)
        print(f"  ✓ 旧段已备份 → {bak}")

    # ② 只合成这一段（**整段一次合成**，与 wb.py 同口径）
    tmp = adir / f".redo-para-{args.para:02d}.mp3"
    print("  … 合成中（整段一次）")
    _run([sys.executable, str(SCRIPTS / "tts.py"),
          "--text", text, "--out", str(tmp)],
         stdout=subprocess.DEVNULL, stderr=sys.stderr)
    shutil.move(str(tmp), str(src_mp3))
    print(f"  ✓ 新段已就位 → {src_mp3}")

    # ③ 用 wb.py 的 voice 阶段重拼 full.mp3 + 更新 durations + 重对齐
    #    （wb.py 会跳过已存在的段，只做拼接和后处理）
    print("  … 重拼 full.mp3 + 重算时间轴（wb.py voice）")
    _run([sys.executable, str(SCRIPTS / "wb.py"), "voice",
          "--work", str(work), "--text-file", str(para_file)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
