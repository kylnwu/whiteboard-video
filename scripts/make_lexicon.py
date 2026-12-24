#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成工程领域词典（L2）—— 2026-12-09 用户质问后的解法

🔴 用户反馈：
> 「你现在做的事情都是针对这条文案的词表修改，好像并没有考虑通用性规则，
>   下次我换别的文案，你该怎么办？是会生成新的对照词表，还是沿用这个套词表呢？
>   如果沿用，那可能就有大问题了。因为，如果我下次给你发的文案是关于工业的、
>   物理的，那这套词表就会变成反向的误导了。」

🔴 答案：**换文案 = 重新生成 L2，绝不沿用。**

词表分三层：
┌─────────────────────────────────────────────────────────────┐
│ L1 通用词典  assets/lexicon/zh_en.json                       │
│    中文 → 英文**译名**。「齿轮」→gear 对任何文案都成立。      │
│    纯语言翻译，不含领域判断。                                  │
├─────────────────────────────────────────────────────────────┤
│ L2 工程词典  work/<name>/lexicon.json                        │
│    meaning 里的实体 → **这个领域里该画成什么**。              │
│    🔴 领域知识，随文案主题变。                                │
│    营养科普：热量→energy bar / food cube                     │
│    热学文案：热量→flame / heat      ← 不可互换！              │
├─────────────────────────────────────────────────────────────┤
│ L3 机制规则  _PROCESS_RULES（代码里，领域无关）                │
│    过程类结论 → 画面需要什么**变化信号**（对比/增减/箭头）     │
│    不映射具体物，所以任何领域都通用。                          │
└─────────────────────────────────────────────────────────────┘

检查器优先级：**L2 > L1**。工程词典覆盖通用词典。

用法：
  python scripts/make_lexicon.py --work $W
  python scripts/make_lexicon.py --work $W --check     # 只体检不写
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
GENERIC_LEX = SKILL_ROOT / "assets" / "lexicon" / "zh_en.json"

# 中文停用词/虚词（不是实体，不该进词典）
# 量词/虚词/泛词 —— 不是实体，不该进词典
QUANTIFIER = set("""
两个 三个 四个 五个 六个 一堆 若干 一些 一点 一点点 部分 大部分 少数 多数
这个 那个 这些 那些 每个 各 每 一 二 三 四 五 六 七 八 九 十
东西 样子 情况 状态 过程 机制 原因 结果 方式 方法 方面 部分 地方 时间
""".split())

STOP = set("""
的 了 是 在 有 和 与 及 或 也 都 就 还 而 但 因 为 所 被 把 让 使 从 到 向 于
这 那 其 此 该 各 每 些 个 只 更 最 很 太 非 未 不 没 无 别 另 另 一 二 三
上 下 中 内 外 前 后 左 右 里 外 间 边 时 候 会 能 可 要 说 做 用 得 地 得
我 你 他 她 它 们 这 咱 自 己 人 些 什 么 怎 样 如 何 因 为 所 以
""".split())


def load_generic() -> dict[str, list[str]]:
    if not GENERIC_LEX.exists():
        return {}
    return json.loads(GENERIC_LEX.read_text(encoding="utf-8")).get("zh_en", {})


def split_carrier(carrier: str) -> list[str]:
    """载体是人工写的顿号/逗号分隔清单 → 直接按分隔符切。

    🔴 不要用 n-gram 切载体 —— 实测会切出「手机的人」「的箭头」
       这种碎片（待补映射从 8 条涨到 168 条，纯噪音）。
    """
    parts = re.split(r"[、，,;；/／\s]+", carrier or "")
    out = []
    for t in parts:
        t = t.strip()
        if len(t) < 2:
            continue
        if all(c in STOP for c in t):
            continue
        out.append(t)
    return out


def extract_terms(text: str, generic: dict) -> set[str]:
    """从 meaning 里抽候选实体词。

    🔴 只取**通用词典里已有译名**的词 —— 否则 n-gram 会切出
       「手机的人」「的箭头」这类碎片。词典没收录的领域词
       由人工/agent 补进 L2（entities_todo）。
    """
    out: set[str] = set()
    s = re.sub(r"[^一-鿿A-Za-z0-9]", "", text or "")
    # 优先匹配通用词典里最长且真实出现的词
    for cn in sorted(generic.keys(), key=len, reverse=True):
        if len(cn) >= 2 and cn in s:
            out.add(cn)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--check", action="store_true", help="只体检，不写文件")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    prompts_p = work / "prompts.source.json"
    if not prompts_p.exists():
        print(f"[err] 找不到 {prompts_p}")
        return 2

    data = json.loads(prompts_p.read_text(encoding="utf-8"))
    generic = load_generic()

    # ① 收集所有 meaning + carrier 里的中文实体词
    cands: dict[str, list[str]] = {}      # 词 → 出现在哪些格
    for i, ent in enumerate(data.get("entries") or [], 1):
        for j, pa in enumerate(ent.get("panels") or [], 1):
            where = f"幕{i}格{j}"
            # 载体：按分隔符切（人工清单，最准）
            for t in split_carrier(str(pa.get("carrier", ""))):
                cands.setdefault(t, []).append(f"{where}:carrier")
            # meaning：只取通用词典里已有译名的词
            for t in extract_terms(str(pa.get("meaning", "")), generic):
                cands.setdefault(t, []).append(f"{where}:meaning")

    # ② 只保留「像实体」的词：出现在 carrier 里，或 meaning 里且通用词典已有译名
    entities: dict[str, dict] = {}
    for t, wheres in cands.items():
        in_carrier = any(w.endswith(":carrier") for w in wheres)
        has_generic = t in generic
        if not (in_carrier or has_generic):
            continue
        # 过滤掉明显是句子的长片段（出现在 meaning 里但不是 carrier）
        if not in_carrier and not has_generic:
            continue
        entities[t] = {
            "en": generic.get(t, []),
            "where": sorted(set(wheres))[:4],
            "status": "ok" if generic.get(t) else "todo",
        }

    # ③ 分类：领域实体（meaning 里的）vs 纯载体词（只在 carrier 里）
    domain, carrier_only = {}, {}
    for t, v in entities.items():
        in_meaning = any(w.endswith(":meaning") for w in v["where"])
        (domain if in_meaning else carrier_only)[t] = v

    todo = [t for t, v in domain.items() if v["status"] == "todo"]

    print("=" * 70)
    print("工程领域词典（L2）体检")
    print("=" * 70)
    print(f"  工程: {work}")
    print(f"  通用词典 L1: {len(generic)} 条（assets/lexicon/zh_en.json）")
    print(f"  候选实体: {len(entities)}")
    print(f"    ├ 出现在 meaning（领域实体，需要领域判断）: {len(domain)}")
    print(f"    └ 只在 carrier（载体词，翻译即可）: {len(carrier_only)}")
    print(f"  ⚠️ 待补映射（meaning 里提到但 L1 没译名）: {len(todo)}")
    for t in todo[:20]:
        print(f"       · {t}   （{', '.join(domain[t]['where'][:2])}）")

    if args.check:
        return 0 if not todo else 2

    # ④ 写**候选**词典（不覆盖生效版 lexicon.json）
    #    🔴 自动抽词粒度粗（会把量词、泛词也抽进来），
    #       直接当生效版会导致误报。正确流程：
    #         make_lexicon.py → lexicon.draft.json（候选）
    #         agent/人工筛选补映射 → lexicon.json（生效）
    out = work / "lexicon.draft.json"
    # 过滤量词/泛词
    domain = {t: v for t, v in domain.items()
              if t not in QUANTIFIER and len(t) >= 2}

    doc = {
        "_readme": [
            "🔴 这是**候选草稿**，不是生效词典。",
            "自动抽词粒度粗（会带进量词/泛词），必须人工或 agent 筛选后",
            "再写进 lexicon.json（生效版）。",
            "🔴 换文案必须重新生成候选，绝不能沿用上一条的 lexicon.json",
            "   —— 领域知识会反向误导（营养科普的『热量→energy bar』",
            "   套到热学文案上就是错的）。",
            "检查器优先级：L2(生效) > L1 通用。",
        ],
        "version": "2026-12-09",
        "topic": (work / "topic.txt").read_text(encoding="utf-8").strip()
                 if (work / "topic.txt").exists() else work.name,
        "candidates_entities": {t: v["en"] for t, v in domain.items() if v["en"]},
        "candidates_no_translation": sorted(
            t for t, v in domain.items() if not v["en"]),
        "candidates_carrier_only": {t: v["en"] for t, v in carrier_only.items() if v["en"]},
        "implied": {},
    }
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n✓ 已写候选草稿 {out}")
    print(f"   候选实体 {len(doc['candidates_entities'])} 条"
          f" · 无译名 {len(doc['candidates_no_translation'])} 条")
    print(f"   仅载体词 {len(doc['candidates_carrier_only'])} 条")
    print("   ⏭ 下一步：筛选后写进 lexicon.json（生效版）")
    print("      —— 检查器只读 lexicon.json，不读这份草稿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
