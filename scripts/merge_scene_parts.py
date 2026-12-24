#!/usr/bin/env python3
"""
把多个 part-*.json 合并成 prompts.source.json + scenes.source.json。

**什么时候用**：40+ 幕的长视频（120 个 panel），手写 prompts.source.json 不现实，
用并行子代理分片写 part-NN.json，再由本脚本合并 + 生成锚点。

用法：
    python scripts/merge_scene_parts.py --work $W
    python scripts/merge_scene_parts.py --work $W --parts-dir $W/parts

原理（每一步都对齐 wb.py 自己的行为，不要另造一套）：
  1. 合并 parts → entries（顺序 = 幕序）
  2. 用 `storyboard.split_sentences(script.txt)` 的**实际结果**切句
     —— 不用自己造句表，两边切法不一致会让幕边界全错
  3. 每幕的 text **按句区间重建**（子代理写的 text 只是参考，
     边界可能与脚本切句不一致）
  4. 用 `storyboard.resolve_scene_ranges()` 生成 start/end 锚点并**当场自检**
     —— 锚点必须首尾相接、不重叠、不漏句

⚠️ 自检失败会**退出码 1 并打印具体是哪一幕**，不会写出半成品。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

from storyboard import resolve_scene_ranges, split_sentences  # noqa: E402


def clean(s: str) -> str:
    """去空白和标点 —— 只留中英文数字，用于宽松匹配。"""
    return re.sub(r"[\s，。？！、；：“”\"'（）()《》…—·,.?!;:]", "", s or "")


def unique_fragment(sentence: str, others: list[str], prefer_tail: bool = False) -> str | None:
    """在 sentence 里找一段**只出现在这一句**的片段（长度 10→3 递减）。"""
    cands: list[str] = []
    s = clean(sentence)
    if not s:
        return None
    for L in (10, 8, 6, 5, 4, 3):
        cands.append(s[-L:] if prefer_tail else s[:L])
    cands += [s[:3], s[-3:]]
    for c in cands:
        if len(c) < 2:
            continue
        if all((c in o) == (c in sentence) or (o == sentence) for o in others):
            # 该片段只命中本句
            if sum(1 for o in others if c in o) == 1:
                return c
    return None


def find_sentence(frag: str, sentences: list[str], lo: int = 0) -> int:
    """在 sentences[lo:] 里找包含 frag 的句子下标（精确 → 去标点）。"""
    nf = clean(frag)
    for i in range(lo, len(sentences)):
        if frag and frag in sentences[i]:
            return i
        if nf and nf in clean(sentences[i]):
            return i
    return -1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="合并 part-*.json → prompts.source.json + scenes.source.json")
    ap.add_argument("--work", required=True)
    ap.add_argument("--parts-dir", default=None, help="默认 <work>/parts")
    ap.add_argument("--dry-run", action="store_true", help="只算不打盘")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    parts_dir = Path(args.parts_dir) if args.parts_dir else work / "parts"
    if not parts_dir.is_dir():
        print(f"[err] 没有 parts 目录：{parts_dir}", file=sys.stderr)
        return 1

    files = sorted(parts_dir.glob("part-*.json"))
    if not files:
        print(f"[err] {parts_dir} 里没有 part-*.json", file=sys.stderr)
        return 1

    entries: list[dict] = []
    for f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        es = d.get("entries") if isinstance(d, dict) else d
        entries.extend(es or [])
    print(f"[merge] {len(files)} 个 part → {len(entries)} 幕")

    script_file = work / "script.txt"
    if not script_file.exists():
        print(f"[err] 缺 {script_file}", file=sys.stderr)
        return 1
    script = script_file.read_text(encoding="utf-8")
    sent = split_sentences(script)
    print(f"[merge] script.txt 切出 {len(sent)} 句")

    # ── 每幕的意图锚点：优先用 entry 自带的 key_action，其次 text 开头 ──
    aim: dict[int, int] = {}
    for i, en in enumerate(entries, 1):
        frag = (en.get("key_action") or en.get("text") or "").strip()
        s = find_sentence(frag, sent) if frag else -1
        if s < 0:
            for L in (12, 10, 8, 6, 4):
                f2 = (en.get("text") or "")[:L]
                if len(f2) >= 4:
                    s = find_sentence(f2, sent)
                    if s >= 0:
                        break
        aim[i] = max(0, s)

    # ── 强制严格递增（后向前压 + 前向后推）──
    n = len(entries)
    st: dict[int, int] = {}
    prev = len(sent)
    for i in range(n, 0, -1):
        st[i] = max(0, min(aim[i], prev - 1))
        prev = st[i]
    prev = 0
    for i in range(1, n + 1):
        st[i] = max(st[i], prev)
        prev = st[i] + 1
    overflow = [i for i in range(1, n + 1) if st[i] >= len(sent)]
    if overflow:
        print(f"[merge] ✗ 幕 {overflow} 的锚点超出句数（{len(sent)}）—— "
              f"幕数比句子还多，检查是不是 key_action 锚错了", file=sys.stderr)
        return 2

    # ── 句区间：幕 i = [st[i], st[i+1]-1]；末幕到末句 ──
    rng: dict[int, tuple[int, int]] = {}
    for i in range(1, n + 1):
        lo = st[i]
        hi = (st[i + 1] - 1) if i < n else len(sent) - 1
        rng[i] = (lo, hi)

    # ── 生成锚点 + 重建 text ──
    scenes: list[dict] = []
    for i, en in enumerate(entries, 1):
        lo, hi = rng[i]
        en["text"] = "".join(sent[lo:hi + 1])
        ka = en.get("key_action") or ""
        if ka not in en["text"]:
            # key_action 必须是 text 的**原样子串**（含标点），去标点会校验失败
            en["key_action"] = en["text"][:5]
        start = unique_fragment(sent[lo], sent) or clean(sent[lo])[:6]
        end = unique_fragment(sent[hi], sent, prefer_tail=True) or clean(sent[hi])[:6]
        scenes.append({
            "reason": f"{en.get('key_action','')}｜{(en.get('panels') or [{}])[0].get('intent','')}",
            "start": start,
            "end": end,
        })

    # ── 自检：首尾相接 / 不重叠 / 不漏句 ──
    try:
        resolve_scene_ranges(scenes, sent)
    except Exception as e:  # noqa: BLE001
        print(f"[merge] ✗ 锚点自检失败：{e}", file=sys.stderr)
        print("[merge]   常见原因：某句太短（如只有两个字）无法唯一定位 → "
              "把它划给下一幕（下一幕的 start 指向它）", file=sys.stderr)
        return 3
    print(f"[merge] ✓ 锚点自检通过（{n} 幕，首尾相接 / 无重叠 / 无漏句）")

    if args.dry_run:
        print("[merge] dry-run，不写盘")
        return 0

    (work / "prompts.source.json").write_text(
        json.dumps({"_schema": 2, "entries": entries}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    (work / "scenes.source.json").write_text(
        json.dumps({"scenes": scenes}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[merge] ✓ {work/'prompts.source.json'}")
    print(f"[merge] ✓ {work/'scenes.source.json'}")
    print("[merge] 下一步：wb.py plan → wb.py prompts → wb.py voice → wb.py images")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
