#!/usr/bin/env python3
"""
交付三件套检查 —— 成片交付前必跑。

⚠️ 为什么要有这个脚本：文档里的规则会被跳过，但**脚本会挡住交付**。
   2026-12-02 用户明确要求：视频生成后必须继续出封面 + 标题简介标签.txt，
   不需要他再提醒。

用法：
    .venv/bin/python scripts/check_delivery.py --work $W
    .venv/bin/python scripts/check_delivery.py --work $W --outputs <产物目录>

退出码：0 = 三件套齐全；1 = 有缺件（不许交付）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def _find_video(outputs: Path) -> Path | None:
    """产物目录里的成片（.mp4，排除零件/中间文件）。"""
    cands = [
        p for p in outputs.rglob("*.mp4")
        if not p.name.startswith(("scene-", "part-", "trimmed-", "panel-"))
        and "raw" not in p.name
    ]
    if not cands:
        return None
    # 取最大的那个当主成片
    return max(cands, key=lambda p: p.stat().st_size)


def _find_cover(work: Path, outputs: Path) -> Path | None:
    """封面：优先产物目录里的 cover*.png / card-*.png，其次 work/cover_cards/。"""
    for pat in ("cover*.png", "card-*.png"):
        hits = [p for p in outputs.rglob(pat)]
        if hits:
            return max(hits, key=lambda p: p.stat().st_mtime)
    hits = list(work.glob("cover_cards/*.png"))
    if hits:
        return max(hits, key=lambda p: p.stat().st_mtime)
    return None


def _find_txt(outputs: Path) -> Path | None:
    hits = list(outputs.rglob("标题简介标签.txt"))
    return hits[0] if hits else None


def _check_txt_blocks(path: Path) -> list[str]:
    """txt 必须有 4 个平台的简介+标签块。"""
    problems: list[str] = []
    text = path.read_text(encoding="utf-8")
    for plat in ("抖音", "视频号", "小红书", "朋友圈"):
        if f"【{plat}简介】" not in text:
            problems.append(f"txt 缺「{plat}简介」块")
        if f"【{plat}标签】" not in text:
            problems.append(f"txt 缺「{plat}标签」块")
    if "【标题】" not in text:
        problems.append("txt 缺「【标题】3 个候选」块")
    # 朋友圈必须 ≤6 行
    m = re.search(r"【朋友圈简介】\n(.*?)\n【朋友圈标签】", text, re.S)
    if m:
        n = len([x for x in m.group(1).split("\n") if x.strip()])
        if n > 6:
            problems.append(f"朋友圈简介 {n} 行 > 6 行上限")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="交付三件套检查")
    ap.add_argument("--work", required=True, help="work 目录")
    ap.add_argument("--outputs", default=None, help="产物目录（默认在 work 下找）")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    if args.outputs:
        outputs = Path(args.outputs).resolve()
    else:
        cands = [p for p in work.glob("outputs/*") if p.is_dir()]
        outputs = max(cands, key=lambda p: p.stat().st_mtime) if cands else work

    print("=" * 58)
    print(f"交付三件套检查 | work={work}")
    print(f"产物目录: {outputs}")
    print("=" * 58)

    problems: list[str] = []
    items: list[tuple[str, Path | None, str]] = []

    video = _find_video(outputs)
    items.append(("① 成片", video, "视频文件"))
    if video is None:
        problems.append("缺①成片（.mp4）")

    cover = _find_cover(work, outputs)
    items.append(("② 封面图", cover, "竖版封面卡片"))
    if cover is None:
        problems.append("缺②封面图（cover_cards/*.png 或产物目录 cover*.png）")

    txt = _find_txt(outputs)
    items.append(("③ 标题简介标签.txt", txt, "4 平台简介+标签"))
    if txt is None:
        problems.append("缺③标题简介标签.txt")
    else:
        for pr in _check_txt_blocks(txt):
            problems.append(pr)

    for name, path, desc in items:
        if path is None:
            print(f"  ❌ {name:<22} 缺失（{desc}）")
        else:
            print(f"  ✅ {name:<22} {path.name}  "
                  f"({path.stat().st_size / 1024:.1f} KB)")

    print("-" * 58)
    if problems:
        print("❌ 交付检查未通过，不许交付：")
        for pr in problems:
            print(f"   - {pr}")
        print("\n补齐办法：")
        print("   封面: make_cover_cards.py --work $W --specs $W/cover_specs.json --stage all")
        print("   txt : output_manager.write_result_txt() + publish_copy.py --check 四平台")
        return 1

    print("✅ 三件套齐全，可以交付（把三个文件的绝对路径一并交给用户）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
