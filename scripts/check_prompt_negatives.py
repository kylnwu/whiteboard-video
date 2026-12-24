#!/usr/bin/env python3
"""
⚠️ **提示词否定词体检**（不花额度）

否定式措辞会**跨节废掉别的正向指令** —— 不是「被当成要画的内容」，
而是直接把另一条指令否掉。实测：留白区写
`no drawing, no lines, no borders and no marks`
→ 正好否定「粗黑轮廓线」和「Clear cell boundaries」
→ 渲染器墨迹占比 6.67% → **3.39%**（人物变成断线飞白）。

⚠️ 这类问题**肉眼审原图看不出来**，必须脚本扫。

用法：
```bash
# 扫提示词文本（每行一幕，或整个文件）
.venv/bin/python scripts/check_prompt_negatives.py work/demo/prompts.txt
.venv/bin/python scripts/check_prompt_negatives.py work/demo/prompts.merged.txt

# 扫一批图旁边的 prompts 目录
.venv/bin/python scripts/check_prompt_negatives.py work/demo/
```

⚠️ **只扫「提示词正文」** —— 负向提示词（`negative_prompt`）里出现
`no lines` 之类是**正常的**（那是负向词的正确用法）。
本脚本只扫提示词正文，扫到负向词段落会自动跳过（靠 `negative` 段标记）。

退出码：0 = 干净；1 = 发现否定词（别出图，先改）。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# ⚠️ 否定线条 / 否定画面的词 —— 出现在提示词正文里就是雷
BANNED = [
    "no lines",
    "no line",
    "no borders",
    "no border",
    "no drawing",
    "no drawings",
    "no marks",
    "no dark frames",
    "no heavy borders",
    "no boxes",
    "without borders",
    "without lines",
    "without frames",
    "no outlines",
    "no strokes",
    "no shading",
    "no texture",
    "no shadows",
]

# ⚠️ 出现「安全区约束」的段落标记 —— 约束只该说一次，重复会稀释其他指令
SAFE_AREA_MARKERS = [
    "safe area",
    "safe zone",
    "stay as blank paper",
    "blank paper",
]

# ⚠️ 负向词段落的起始标记 —— 命中就从这里开始跳过
NEGATIVE_MARKERS = [
    "negative prompt",
    "negative_prompt",
    "negative:",
    "avoid:",
    "do not include:",
]


def scan_text(text: str) -> list[tuple[int, str, str]]:
    """返回 [(行号, 命中的词, 该行内容)]"""
    hits: list[tuple[int, str, str]] = []
    in_negative = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        low = raw.lower()
        # 负向词段落内的否定词是合法的 → 跳过
        if any(m in low for m in NEGATIVE_MARKERS):
            in_negative = True
        if in_negative:
            continue
        for word in BANNED:
            if word in low:
                hits.append((lineno, word, raw.strip()[:120]))
                break
    return hits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="提示词否定词体检（不花额度）")
    ap.add_argument("paths", nargs="+", help="提示词文件或目录")
    ap.add_argument("--quiet", action="store_true", help="只报结论")
    args = ap.parse_args(argv)

    files: list[Path] = []
    for p in args.paths:
        path = Path(p)
        if path.is_dir():
            for pat in ("*.txt", "*.md", "*.json"):
                files.extend(sorted(path.rglob(pat)))
        elif path.exists():
            files.append(path)
        else:
            print(f"[err] 路径不存在: {path}", file=sys.stderr)
            return 2

    if not files:
        print("[warn] 没找到可扫的文件")
        return 0

    total_hits = 0
    warned_duplicate = False

    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"[err] 读不了 {f}: {e}", file=sys.stderr)
            continue

        hits = scan_text(text)
        if hits:
            total_hits += len(hits)
            print(f"\n[FAIL] {f}")
            for lineno, word, line in hits:
                print(f"   行{lineno}  命中「{word}」: {line}")
            print("   ⚠️ 否定式措辞会否掉别的正向指令 → 改用正面表述"
                  "（如「stay as blank paper」）")

        # 安全区约束重复出现
        if not warned_duplicate:
            low_all = text.lower()
            n_safe = sum(low_all.count(m) for m in SAFE_AREA_MARKERS)
            if n_safe > 6:
                print(f"\n[WARN] {f}  安全区相关表述出现 {n_safe} 次 —— "
                      "约束只该说一次，重复会稀释其他指令")
                warned_duplicate = True

    print()
    if total_hits:
        print(f"✗ 发现 {total_hits} 处否定词 —— 先改，别出图")
        return 1
    print("✓ 未发现否定式措辞")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
