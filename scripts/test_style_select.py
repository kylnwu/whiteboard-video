#!/usr/bin/env python3
"""
风格自动选型的回归测试（2026-10-28）

用途：改 styles.json 的词表、增删模板之后，跑一遍看选型有没有崩。
这不是单元测试，是**行为快照** —— 断言的是「这段文案应该选哪套风格」。

跑法：
    .venv/bin/python scripts/test_style_select.py
    .venv/bin/python scripts/test_style_select.py -v     # 打印每条的理由

⚠️ 为什么要固化：
实测踩过的坑（都记在 SKILL.md）：
  1. 原来的 suggest_templates 计数逻辑是坏的 —— 算的是「文案命中几个
     关键词组」，跟模板无关，所有模板同分，排序等于没排。
  2. 只按命中数打分时，「运营/系统/流程/机制/本质」这类**共有词**
     会决定选型 → 观点文选成蓝图技术、比喻文选成扁平矢量。
     现在改成 moods_strong(+3) / moods(+1) 分权重。
  3. 虚词（「自己/我们/这个」）也在计分 → 「自己迈过三道坎」
     把方法论文选成水彩故事。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from style_templates import (  # noqa: E402
    auto_select_style, load_templates, score_templates,
)


# ⚠️ 真实项目文案（做直销必过的三道坎，600 字）——
#    回归基准：长文案里「成长/朋友/客户」这类普通词会命中好几套模板，
#    靠数量堆分把方法论文选成叙事风格。这条专门盯这个坑。
REAL_LONG_TEXT = """做直销想把盘子做大，有三道坎必须自己迈。越往后越难，但每迈过一道，含金量都更高。三道坎都过去了，市场不想起来都难。
第一道坎，主心骨要立住。团队里讲配合没问题，但配合不是依赖。配合是一起把事干成，依赖是把自己的日子押在别人身上。
要是有人天天跟你说好好干、要努力，你听着像鼓励，其实得想想：赚钱这事还得靠别人哄、别人催、别人拉着走，那自己是不是还没真正站起来？真正有本事的人，不靠天天打鸡血；顶尖领导人，也不是靠表扬撑着的。
第二道坎，活动要能自己挑起来。前期借力可以，但得慢慢从靠别人帮走到自己也能办。什么叫活动独立？
就是以你为核心，把最小的一套动作跑通：客户你能自己沟通，服务你能自己做好，团队学习成长你能自己组织，不用事事等上级来救场。把这套小独立跑顺了，再复制出去，你的市场底子就稳了。
第三道坎，运营要能自己转。上级在，市场能跑；上级不在，市场照样能跑。每天、每周、每月该做的活动，都有一套自己的节奏，不靠某个人盯着才动。到这一步，你的市场才算真正有体系。
所以做直销的朋友记住：这一行受挫的人多，很多时候不是没机会，是自己不肯独立。你帮他调状态、给他鼓励，他要是不愿意自己站起来，你也很难帮得动。"""


# (用例名, 文案, 期望选中的 style id)
CASES: list[tuple[str, str, str]] = [
    ("干货方法论",
     "很多人问我做直销怎么起步。其实就三步：先把自己的主心骨立住，"
     "再把活动流程跑通，最后让运营能自己转。这三步做扎实了，后面才不慌。",
     "wb-sketch-cream"),
    ("技术AI",
     "我用AI自动化了自己的内容生产流程。模型接API，脚本串起来，"
     "数据流自动跑通。整套系统自己运转，不用天天盯着。",
     "wb-blueprint-tech"),
    ("健康营养",
     "很多人问我营养品到底怎么吃。我的建议是先把睡眠和饮食节奏调好，"
     "再谈补充，身体的吸收能力上去了，营养才起作用。",
     "wb-nature-organic"),
    ("个人故事",
     "那年我刚起步，团队七个人，天天开会到半夜。后来想明白了，"
     "做直销最怕的就是什么都自己扛，该放的就放出去。",
     "wb-watercolor-warm"),
    ("观点锐评",
     "说句得罪人的话：那些天天催人、盯数据、做不了决策的团队负责人，"
     "本质上是在用勤奋掩盖自己没搭好系统。这个观点我不接受反驳。",
     "wb-screen-print"),
    ("故事比喻",
     "如果把做直销比作种树，主心骨就是根，活动是枝干，运营是土壤。"
     "根扎不稳，树长得再高也是虚的。",
     "wb-fantasy-story"),
    ("商业增长",
     "盘子做不大？多半卡在客户运营上。我把获客流程拆成三步标准化之后，"
     "客户转化率直接翻倍，收入结构也健康多了。",
     "wb-vector-flat"),
    ("认知锐评",
     "很多人以为坚持就能成，其实方向错了越坚持越远。误区在于把勤奋当能力，"
     "本质上是没看清真相。",
     "wb-ink-notes"),
    ("工具软件",
     "这个SaaS工具我用了三个月，上手很快，生产力直接提升。"
     "它的自动化流程是真的省事。",
     "wb-notion-minimal"),
    ("趣味轻松",
     "打游戏那套机制搬到管理上意外地好用，团队氛围一下轻松了，"
     "年轻人都玩得很开心。",
     "wb-retro-pixel"),
    ("无情绪通用", "记录一下今天的工作内容。", "wb-sketch-cream"),
    ("实际项目文案(短)",
     "做直销想把盘子做大，有三道坎必须自己迈。越往后越难，"
     "但每迈过一道，含金量都更高。主心骨要立住，活动要能自己挑起来，"
     "运营要能自己转。",
     "wb-sketch-cream"),
    # ⚠️ 真实项目文案（600 字）—— 回归基准。
    #    这条专门盯「长文案里普通词堆量压过强特征」那个坑。
    ("真实项目文案(600字)", REAL_LONG_TEXT, "wb-sketch-cream"),
]


def main(argv: list[str]) -> int:
    verbose = "-v" in argv or "--verbose" in argv
    tpls = load_templates()
    print(f"[ok] {len(tpls)} 套模板通过结构校验")
    print(f"[ok] 底色浅底/墨色更深硬约束、moods/moods_strong 齐全\n")

    ok = 0
    fails: list[tuple[str, str, str, str]] = []
    for tag, text, expect in CASES:
        tpl, reason = auto_select_style(tpls, text)
        good = tpl["id"] == expect
        ok += good
        mark = "✓" if good else "✗"
        print(f"  {mark} {tag:10s} → {tpl['id']:20s} "
              f"{'' if good else '(期望 ' + expect + ')'}")
        if verbose or not good:
            scored = score_templates(tpls, text)
            top = " | ".join(f"{t['id'].replace('wb-', '')}:{n}"
                             for n, t, _h in scored[:3])
            print(f"      {reason}")
            print(f"      top3: {top}")
        if not good:
            fails.append((tag, tpl["id"], expect, reason))

    print(f"\n命中预期: {ok}/{len(CASES)}")
    if fails:
        print("\n未命中：")
        for tag, got, expect, reason in fails:
            print(f"  {tag}: 实际 {got}，期望 {expect}")
            print(f"    {reason}")
        return 1
    print("[ok] 全部命中")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
