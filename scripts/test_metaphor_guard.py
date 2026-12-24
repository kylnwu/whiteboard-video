#!/usr/bin/env python3
"""
比喻字面化守卫的回归测试。

为什么单独一个脚本：比喻守卫是本 skill 最容易丢的规则 ——
它是唯一能拦住「主心骨 → 脊椎骨」这类语义跑偏的机制，
而那类错误**出图之前看不出来**（画面照样有内容、照样能渲染），
只在审片时才发现，返工成本是整批 token-plan 额度。
样式选型有 test_style_select.py，比喻守卫必须有对应的。

跑法：
    .venv/bin/python scripts/test_metaphor_guard.py
    .venv/bin/python scripts/test_metaphor_guard.py -v     # 打印每条详情

退出码：0 = 全过，1 = 有用例没拦住（守卫退化了）
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gen_prompts import METAPHOR_TRAPS, _v2_metaphor_problems  # noqa: E402


# (用例名, panel, 该幕文案, 期望是否被拦)
CASES: list[tuple[str, dict, str, bool]] = [
    # ── 必须拦下：把比喻画成了字面物 ──
    ("主心骨 → 脊椎骨",
     {"subject": "a person next to a visible spine and skeleton"},
     "第一道坎，主心骨要立住", True),
    ("打鸡血 → 针管",
     {"subject": "a person holding a syringe injection"},
     "真正有本事的人，不靠天天打鸡血", True),
    ("挑起来 → 扁担",
     {"action": "one man carrying a bamboo pole across the shoulder"},
     "第二道坎，活动要能自己挑起来", True),
    ("盘子做大 → 托盘",
     {"environment": "a large serving platter on a table"},
     "做直销想把盘子做大", True),
    ("字面物藏在 relationship 槽位也要拦",
     {"relationship": "one figure resting on a visible spine"},
     "第一道坎，主心骨要立住", True),

    # ── 必须放行：正确的视觉转译 ──
    ("主心骨 → 双脚站稳（正解）",
     {"subject": "a person standing upright, feet apart, back straight"},
     "第一道坎，主心骨要立住", False),
    ("打鸡血 → 独自前行（正解）",
     {"subject": "a person walking forward alone, head up"},
     "真正有本事的人，不靠天天打鸡血", False),
    ("挑起来 → 主持活动（正解）",
     {"subject": "a man standing at the centre, raising a hand to address seated people"},
     "第二道坎，活动要能自己挑起来", False),

    # ── 边界：intent/why 是中文说明，不参与字面物检查 ──
    ("intent 里提到字面物不拦",
     {"subject": "a person standing upright, feet apart",
      "intent": "这里绝不能画 spine，用站稳表达"},
     "第一道坎，主心骨要立住", False),

    # ── 边界：词边界匹配，plate 不该命中 template ──
    ("template 不该被 platter/tray 命中",
     {"subject": "a person beside a template board"},
     "做直销想把盘子做大", False),

    # ── 边界：文案里没有该比喻词，就不查 ──
    ("文案没这个比喻就不查",
     {"subject": "a person holding a syringe injection"},
     "今天讲讲怎么跟客户沟通", False),
]


def main(argv: list[str]) -> int:
    verbose = "-v" in argv or "--verbose" in argv
    print(f"[ok] METAPHOR_TRAPS 载入 {len(METAPHOR_TRAPS)} 个比喻词")
    print("[ok] 槽位范围: subject/action/posture/relationship/environment/mood"
          "（不含 intent/why）\n")

    ok = 0
    fails: list[tuple[str, bool, list[str]]] = []
    for tag, panel, text, should_block in CASES:
        probs = _v2_metaphor_problems(panel, text, "T")
        blocked = bool(probs)
        good = blocked == should_block
        ok += good
        mark = "✓" if good else "✗"
        want = "拦下" if should_block else "放行"
        print(f"  {mark} {tag:32s} 期望{want} → "
              f"{'拦下' if blocked else '放行'}"
              f"{'  ' + probs[0][:60] if (verbose and probs) else ''}")
        if not good:
            fails.append((tag, should_block, probs))

    print(f"\n命中预期: {ok}/{len(CASES)}")
    if fails:
        print("\n未命中：")
        for tag, should, probs in fails:
            print(f"  {tag}: 期望{'拦下' if should else '放行'}，"
                  f"实际{'拦下' if probs else '放行'}")
            for pr in probs:
                print(f"    {pr}")
        return 1
    print("[ok] 全部命中")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
