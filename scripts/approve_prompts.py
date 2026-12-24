#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
提示词审核死开关 —— 2026-12-09 用户新工作流（铁律 4.27.1）

🔴 作用：用户没审核过「图文对照表.md」，就不许出图。

流程：
  1. make_review_table.py 生成对照表 → 发用户
  2. 用户回复"通过"后，在这里登记：
       python scripts/approve_prompts.py --work $W --note "用户反馈：可以"
  3. 出图前 check_prompts_approval.py 校验通过才放行

⚠️ 指纹绑定「对照表内容」—— 用户改提示词后，对照表变了，签字自动失效，
   必须重新审。防止"审完又偷偷改"。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

APPROVAL_NAME = "prompts_approval.json"
VALID_HOURS = 72


def table_path(work: Path) -> Path:
    return work / "图文对照表.md"


def fingerprint(work: Path) -> str:
    """🔴 2026-12-11：**统一指纹** —— 与 check_approval.compute_fingerprint
    完全同一套算法（覆盖全部 51 格的关键内容）。

    ⚠️ 原实现是「对照表 + prompts.source.json 的联合哈希」，
    与 check_approval 的「第 1 幕指纹」**是两套算法、两份签字文件** ⇒
    一个说「可以批量出图」、另一个说「签字失效」⇒ **假闸门**。
    ⇒ 现在只有一套：一个算法、一个字段、一个文件。
    """
    from check_approval import compute_fingerprint
    return compute_fingerprint(work)



def approval_file(work: Path) -> Path:
    return work / APPROVAL_NAME


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="登记「提示词已审通过」")
    ap.add_argument("--work", required=True)
    ap.add_argument("--note", default="", help="用户确认的原话")
    ap.add_argument("--revoke", action="store_true", help="撤销已审状态")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    af = approval_file(work)

    if args.revoke:
        if af.exists():
            af.unlink()
            print("✓ 已撤销提示词审核状态")
        else:
            print("[info] 本来就没有审核记录")
        return 0

    tp = table_path(work)
    if not tp.exists():
        print(f"[err] 找不到对照表 {tp}")
        print("      先跑：python scripts/make_review_table.py --work <work>")
        return 2

    data = {
        "approved": True,
        "fingerprint": fingerprint(work),
        "note": args.note,
        "approved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "valid_hours": VALID_HOURS,
    }
    af.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✓ 已登记提示词审核通过")
    print(f"   指纹: {data['fingerprint']}")
    print(f"   原话: {args.note or '(未填)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
