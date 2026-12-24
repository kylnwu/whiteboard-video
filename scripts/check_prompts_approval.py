#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
检查「提示词是否已审通过」—— 出图前的死开关（铁律 4.27.1）

🔴 没审过提示词 → 一张图都不许出。

用法：
  python scripts/check_prompts_approval.py --work $W
退出码：0=通过，2=未通过（禁止出图）
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from approve_prompts import approval_file, fingerprint, table_path  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    af = approval_file(work)
    tp = table_path(work)

    if not tp.exists():
        print("✗ 没生��图文对照表 —— 先跑 make_review_table.py 生成并发给用户审")
        print(f"  期望路径: {tp}")
        return 2

    if not af.exists():
        print("✗ 提示词还没审 —— 不许出图")
        print(f"  对照表: {tp}")
        print("  → 发给用户审核，用户确认后跑：")
        print(f"     python scripts/approve_prompts.py --work {work} --note \"用户反馈\"")
        return 2

    data = json.loads(af.read_text(encoding="utf-8"))
    if not data.get("approved"):
        print("✗ 审核记录里 approved 不是 True")
        return 2

    now_fp = fingerprint(work)
    if data.get("fingerprint") != now_fp:
        print("✗ 提示词在审核之后被改过 —— 签字失效，必须重新审")
        print(f"   审核时指纹: {data.get('fingerprint')}")
        print(f"   当前指纹:   {now_fp}")
        print("  → 重新生成对照表并发给用户审")
        return 2

    hours = data.get("valid_hours", 72)
    try:
        t0 = time.mktime(time.strptime(data["approved_at"], "%Y-%m-%d %H:%M:%S"))
        age_h = (time.time() - t0) / 3600
    except Exception:
        age_h = 0
    if age_h > hours:
        print(f"✗ 审核已过期（{age_h:.1f} 小时 > {hours} 小时）—— 重新审")
        return 2

    print(f"✓ 提示词已审通过（{age_h:.1f} 小时前）")
    print(f"   指纹: {now_fp}")
    print(f"   原话: {data.get('note', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
