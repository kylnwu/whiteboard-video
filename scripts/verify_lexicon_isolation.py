#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
词典隔离性验证 —— 证明「换文案不会沿用上一条的领域词表」

为什么必须有这个脚本：
    检查器/词表里如果写死「热量 → flame」这类映射，等于对所有文案承诺
    「热量就该画成火」。换成热学文案这条承诺恰好成立，换成机械文案
    它就是**反向误导** —— 提示词被迫围绕错误的载体填空。
    本脚本用**另一个领域的文案**跑一遍建词典流程，验证新词典确实是
    重新推导的，而不是复制上一条。

怎么验：
    1. 从本工程的 prompts 派生一个**换领域**的探针工程
       （把 meaning / carrier 换成探针领域的说法）
    2. 对探针工程跑 make_lexicon.py → 得到探针自己的 L2
    3. 比对本工程 L2 与探针 L2：
       - 本工程里**只在 L2 定义**（= 领域判断，不在 L1 通用译名里）的词
       - 如果它们在探针 L2 里原样出现 → 说明被继承了 → FAIL
       - 如果它们在探针 L2 里**没有映射**（只进候选、不进生效）→ 正确

用法：
    python scripts/verify_lexicon_isolation.py --work $W
    python scripts/verify_lexicon_isolation.py --work $W --probe-text "热量在系统里传过去，能量守恒"
退出码：0=隔离成立，2=有继承（必须修）
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
MAKE_LEXICON = SKILL_ROOT / "scripts" / "make_lexicon.py"

# 探针领域（热学 / 机械）。这些替换词用来把本工程的文案“翻译”成别的领域。
PROBE_SWAPS = [
    ("肌肉", "活塞"),
    ("蛋白", "燃料"),
    ("热量", "热能"),
    ("消耗", "放热"),
    ("合成", "装配"),
]


def load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def make_probe(work: Path, probe_text: str, out: Path) -> Path:
    """造一个换领域的探针工程：prompts.source.json 换词 + 一句探针文案。"""
    out.mkdir(parents=True, exist_ok=True)
    src = load(work / "prompts.source.json")

    def swap(s: str) -> str:
        for a, b in PROBE_SWAPS:
            s = s.replace(a, b)
        return s

    for ent in src.get("entries", []):
        for pa in ent.get("panels") or []:
            for f in ("meaning", "carrier", "subject", "action"):
                if isinstance(pa.get(f), str):
                    pa[f] = swap(pa[f])
    (out / "prompts.source.json").write_text(
        json.dumps(src, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "script.txt").write_text(probe_text or "", encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--probe-text", default="",
                    help="探针领域的文案（默认用内置热学样例）")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    l2p = work / "lexicon.json"
    l1p = SKILL_ROOT / "assets" / "lexicon" / "zh_en.json"
    if not l2p.exists():
        print(f"[err] 本工程没有生效版词典: {l2p}")
        return 2
    if not l1p.exists():
        print(f"[err] 缺 L1 通用词典: {l1p}")
        return 2

    probe_text = args.probe_text or (
        "锅炉里的燃料放出的热能转成活塞的动能，"
        "这台机器不会停机。"
        "整个系统靠燃料和热能维持运转，能量守恒。"
    )

    cur = load(l2p)
    l1 = load(l1p).get("zh_en", {})
    cur_e = cur.get("entities", {}) or {}

    # 本工程里「只在 L2 定义」的词 = 领域判断 = 不该被别的领域继承
    domain_only = {k: v for k, v in cur_e.items() if l1.get(k) != v}

    tmp = Path(tempfile.mkdtemp(prefix="lexiso_"))
    try:
        probe = make_probe(work, probe_text, tmp / "probe")
        r = subprocess.run(
            [sys.executable, str(MAKE_LEXICON), "--work", str(probe)],
            capture_output=True, text=True)
        draft_p = probe / "lexicon.draft.json"
        if not draft_p.exists():
            print("[FAIL] 探针工程没能生成候选词典")
            print((r.stdout + r.stderr)[-1500:])
            return 2
        draft = load(draft_p)

        probe_e = draft.get("candidates_entities", {}) or {}
        probe_no = draft.get("candidates_no_translation", []) or []

        print("=" * 72)
        print("词典隔离性验证")
        print("=" * 72)
        print(f"  本工程: {work.name}")
        print(f"  L2 生效实体 {len(cur_e)} 条（其中领域判断 {len(domain_only)} 条）")
        print(f"  探针领域: 热学 / 机械")
        print()

        leaked = []
        for k, v in domain_only.items():
            if probe_e.get(k) == v:
                leaked.append((k, v))
            elif k in probe_no:
                print(f"  ✓ {k:10s} 探针里**没有映射**（只进候选）→ 隔离成立")
            elif k in probe_e:
                print(f"  ✓ {k:10s} 探针里重新推导: {probe_e[k][:3]}")
        print()
        if leaked:
            print("[FAIL] 以下领域映射被探针继承了 —— 必须重新推导：")
            for k, v in leaked:
                print(f"  ✗ {k} → {v}")
            print()
            print("  → 说明这些映射被当成了通用译名。")
            print("    检查它们是不是写进了 L1（assets/lexicon/zh_en.json）——")
            print("    L1 只允许放**直译**，领域判断必须留在 L2。")
            return 2

        print(f"✓ 隔离成立：{len(domain_only)} 条领域映射没有一条被探针继承")
        print("  换文案时重新跑 make_lexicon.py 即可，不会沿用上一条的领域判断")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
