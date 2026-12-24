#!/usr/bin/env python3
"""扫描 work/ 下**所有**图片目录，列出每一批图的时间、数量、体积。

🔴 为什么有这个（2026-12-11 事故）：
   `work/<proj>/_old_images_1209/` 里躺着一整套 Dec 9 出的 16 张图，
   画面细节、人物一致性比后来重出的那套**更好**（体积 2.2–3.0MB
   vs 后来那套 1.5–2.6MB）。
   而我（agent）从头到尾没打开过那个目录 —— 因为：

     ① 所有出图脚本只认 `work/<proj>/images/`，**别的图目录不在任何代码视野里**；
     ② 没有任何一步会"列出工作区里已有的图"；
     ③ 我自己（12-10）在归档时把它们的定性写成「16 张旧提示词出的**废图**」，
        归档后**再没回看过**，12-11 重出时直接采信了这个定性。

   ⇒ 所以：**重出之前必须先跑这个脚本，看清工作区里到底有几批图、各自什么水平**，
   再决定是「重出」还是「复用/挑拣」。

用法:
    python3 scripts/list_all_images.py --work work/<proj>
    python3 scripts/list_all_images.py --work work/<proj> --json
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path


def scan(work: Path) -> list[dict]:
    groups: dict[str, list[Path]] = {}
    for p in work.rglob("*.png"):
        if p.name.startswith("_") and p.suffix == ".png":
            continue
        key = str(p.parent.relative_to(work))
        groups.setdefault(key, []).append(p)
    out = []
    for key, files in sorted(groups.items()):
        files.sort()
        sizes = [f.stat().st_size for f in files]
        mtimes = [f.stat().st_mtime for f in files]
        out.append({
            "dir": key,
            "abs_dir": str((work / key).resolve()),
            "count": len(files),
            "total_mb": round(sum(sizes) / 1048576, 2),
            "avg_mb": round(sum(sizes) / len(sizes) / 1048576, 2),
            "oldest": datetime.fromtimestamp(min(mtimes)).strftime("%m-%d %H:%M"),
            "newest": datetime.fromtimestamp(max(mtimes)).strftime("%m-%d %H:%M"),
            "files": [f.name for f in files],
        })
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    work = Path(args.work).expanduser().resolve()
    if not work.is_dir():
        print(f"[err] 工作目录不存在: {work}", file=__import__("sys").stderr)
        return 2
    groups = scan(work)
    if args.json:
        print(json.dumps(groups, ensure_ascii=False, indent=2))
        return 0
    if not groups:
        print("  （工作区里没有任何 PNG）")
        return 0
    print(f"🔍 {work} 下共有 {len(groups)} 个图片目录：\n")
    for g in groups:
        flag = ""
        if g["dir"] != "images":
            flag = "  ⚠️  非正式输出目录 —— 重出前**必须**先看这一批"
        print(f"  {g['dir']:<28} {g['count']:>3} 张  {g['total_mb']:>7.1f}MB "
              f"(均 {g['avg_mb']:.1f}MB)  {g['oldest']} ~ {g['newest']}{flag}")
        print(f"      绝对路径: {g['abs_dir']}")
    print("\n⚠️ 重出任何一幕之前，先用 vision_analyze 抽查上面每个目录里的图 —— "
          "确认它是不是已经比你手上的更好。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
