#!/usr/bin/env python3
"""
封面**大标题 / 副标题** 写作与体检工具（视频号竖版封面）

⚠️ 为什么封面标题要单独一套规则（不能照搬 meta.source.json 的视频标题）：
   - **视频标题**（meta.source.json）：≤16 汉字，给平台/搜索用，读者看不见
   - **封面大标题**：印在 1080×1440 的图上，**读者 0.5 秒内扫一眼**
     → 任务是「吸睛 + 总结」，不是「描述内容」也不是「塞关键词」
   - 字数上限由**排版**决定：超大黑体，每行最多约 7-9 个汉字 → 两行约 14-18 字

═════════════════════════════════════════════════════════════════════
【一】吸睛的 8 种钩子模式（选一种，别硬凑）
═════════════════════════════════════════════════════════════════════
   封面标题不是把文案第一句抄下来，而是**给一个值得点开的理由**。
   8 种模式（每种给正反例）：

   ① 数字清单      「3 个信号」「5 种表现」→ 读者预期「我会学到具体几条」
      ❌「钾的几种作用」            （没有具体数量 = 没有钩子）
   ② 人群代入      「40 岁以后」「中老年」→ 「说的就是我」
      ❌「关于钾的知识」
   ③ 反常识      「不是所有人都缺钙」「越吃越缺」→ 制造认知冲突
      ❌「补钙很重要」
   ④ 避坑警示      「别再只知道补钙了」「最容易踩的 3 个坑」
      ❌「补钙的注意事项」
   ⑤ 场景白描      「身体发来的 5 个信号」→ 读者对号入座
      ❌「钾的作用机制」
   ⑥ 对比冲突      「吃得越少，缺得越狠」
      ❌「营养与健康的关系」
   ⑦ 好奇缺口      「你以为的常识，可能是错的」
      ❌「常见误区介绍」
   ⑧ 权威锚点      「医生不会主动告诉你的 3 件事」
      ⚠️ 合规雷区见下方「权威称谓黑名单」

   ✅ **判断标准**：标题里必须出现「具体数字 / 具体人群 / 具体场景」三者之一，
      否则就是「陈述内容」而不是「钩子」。

═════════════════════════════════════════════════════════════════════
【二】字数纪律（由排版倒推，不是拍脑袋）
═════════════════════════════════════════════════════════════════════
   | 部件        | 汉字数 | 说明                              |
   |-------------|--------|-----------------------------------|
   | 大标题主句 | 5-9    | 每行 5-9 字，**最多 2 行**         |
   | 大标题副句 | 5-9    | 第二行；与主句构成「主+补」关系     |
   | 副标题     | ≤12    | 一行小字，可选                      |
   | 合计       | ≤18    | 超了就排不下（字号会被压到 <80）    |

   ⚠️ **主句 + 副句要有「承接关系」**，不是两句话并列：
      ✅「钾摄入不足 / 身体会给你 3 个信号」   （前句是因，后句是果 → 有钩子）
      ❌「钾摄入不足 / 身体会给你 3 个信号」（并列陈述 → 没钩子）

═════════════════════════════════════════════════════════════════════
【三】合规红线（标题最容易踩的地方）
═════════════════════════════════════════════════════════════════════
   封面标题是**最显眼的位置**，也是平台判定「功效宣称」的主要依据。
   ✅ **绝对不能出现**：
      - 指标词 + 因果：血压 / 血糖 / 血脂 / 血管 / 抗氧化 / 改善睡眠 …
      - 病名：糖尿病 / 高血压 / 癌症 …
      - 绝对化：最有效 / 最佳 / 第一 / 100% / 根治 …
      - 权威称谓：营养师 / 医生 / 专家 / 教授 / 老师（**说教感**）
      - 命令式：要 / 必须 / 千万 / 提醒你（**说教感**）

   ✅ **把「承诺效果」改成「引发自查」**（画面语言不变，钩子更强）：
      ❌「钾摄入不足 / 血压更难稳」    → ✅「钾摄入不足 / 身体会给你 3 个信号」
      ❌「餐后血糖悄悄放缓」          → ✅「饭后这 3 个反应，是身体在提示你」
      ❌「血管三剑客」                → ✅「血管最怕的 3 件事」（仍敏感，改「血管怕」也危险）
                                          → ✅「中老年最该盯的 3 样营养」

⚠️ 本模块**只做体检和方案生成，不替代 agent 的语义判断**。
   语义判断（这个标题跟文案讲的是不是一回事）永远归 agent。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# ── 字数纪律（由排版倒推）────────────────────────────────────────────────
MAIN_MAX = 9        # 大标题主句最多汉字
LINE_MAX = 9        # 单行最多汉字
TOTAL_MAX = 18      # 大标题合计最多汉字
SUB_MAX = 12        # 副标题最多汉字
MIN_FONT = 80       # 字号下限（低于此值说明标题太长，排不下）

# ⚠️ 2026-11-27：改为从 compliance.py 导入（**单一真实来源**）
#   旧版这里是一份**独立拷贝** → 漂移出了裸词「第一」
#   （「第一次」「第一印象」「第一步」在封面大字上太常见，误报代价大）
from compliance import (  # noqa: E402
    ABSOLUTE_PATTERNS,
    COMPLIANCE_BANNED,
    COVER_EXTRA_BANNED,
)

# 封面 = 通用词表 + 封面特有补充（说教感 / 权威称谓）
COVER_BANNED: list[str] = list(
    dict.fromkeys(COMPLIANCE_BANNED + ABSOLUTE_PATTERNS + COVER_EXTRA_BANNED)
)

# ── 钩子模式识别（用于体检：判断标题有没有「钩子」）─────────────────────
# ✅ 命中「具体数字 / 具体人群 / 具体场景」之一才算有钩子
_NUM_RE = re.compile(r"\d")
_AUDIENCE_WORDS = ("40 岁", "40岁", "中老年", "老年人", "年轻人", "女性", "男性",
                   "上班族", "中年", "老年", "青少年", "学生", "宝妈",
                   "长期熬夜", "久坐", "减脂", "节食", "素食")
_SCENE_WORDS = ("信号", "表现", "反应", "提示", "迹象", "感受", "变化",
                "警报", "提醒", "症状", "信号灯")
_PATTERN_WORDS = ("别再", "别只", "不是所有", "你以为", "其实", "反而",
                  "最容易", "最容易被", "踩坑", "误区", "真相", "竟然",
                  "才知道", "没人告诉", "不会主动")
_CTA_WORDS = ("教你", "看完", "记住", "收藏", "赶紧", "一定要", "学会")


def _han_count(s: str) -> int:
    """汉字数（不含标点/空格/英数）。"""
    return sum(1 for ch in s if "一" <= ch <= "鿿")


def _visible_len(s: str) -> int:
    """视觉长度：汉字=1，数字/字母=0.6（半角），空格=0.3，标点=0.5。"""
    n = 0.0
    for ch in s:
        if ch.isspace():
            n += 0.3
        elif ch.isascii() and ch.isalnum():
            n += 0.6
        elif "一" <= ch <= "鿿":
            n += 1.0
        else:
            n += 0.5
    return n


def split_title(title: str) -> tuple[str, str]:
    """把 '主句\\n副句' 拆成 (主句, 副句)。无 \\n 时主句=整串，副句=空。"""
    if "\n" in title:
        a, b = title.split("\n", 1)
        return a.strip(), b.strip()
    return title.strip(), ""


def detect_hook(title: str) -> dict:
    """
    检测标题有没有「钩子」。

    ✅ 判据：命中「具体数字 / 具体人群 / 具体场景 / 模式词」之一。
       只有陈述（"钾的作用"）→ 无钩子。
    """
    blob = title.replace("\n", " ")
    hits = []
    if _NUM_RE.search(blob):
        hits.append("数字")
    if any(w in blob for w in _AUDIENCE_WORDS):
        hits.append("人群")
    if any(w in blob for w in _SCENE_WORDS):
        hits.append("场景")
    if any(w in blob for w in _PATTERN_WORDS):
        hits.append("模式词")
    if any(w in blob for w in _CTA_WORDS):
        hits.append("行动号召")
    return {"has_hook": bool(hits), "hits": hits}


def check_title(title: str, subtitle: str = "") -> list[str]:
    """体检封面标题 + 副标题。返回问题列表（空 = 通过）。"""
    problems: list[str] = []
    main, sub = split_title(title)

    if not main:
        problems.append("标题为空")
        return problems

    # ① 字数纪律
    m_han = _han_count(main)
    if m_han > LINE_MAX:
        problems.append(f"主句 {m_han} 字 > {LINE_MAX}（单行放不下，会挤成 3 行）")
    if m_han < 3:
        problems.append(f"主句只有 {m_han} 字，太短撑不起大字排版")

    s_han = _han_count(sub)
    if s_han > SUB_MAX:
        problems.append(f"副句 {s_han} 字 > {SUB_MAX}")

    total = _han_count(title.replace("\n", ""))
    if total > TOTAL_MAX:
        problems.append(f"大标题合计 {total} 字 > {TOTAL_MAX}（排不下，字号会被压小）")

    sh = _han_count(subtitle)
    if sh > SUB_MAX:
        problems.append(f"副标题 {sh} 字 > {SUB_MAX}")

    # ② 钩子
    hook = detect_hook(title)
    if not hook["has_hook"]:
        problems.append(
            "没有钩子：标题里应出现「具体数字 / 具体人群 / 具体场景」之一，"
            "否则只是陈述内容（建议改成清单式/人群式/场景式）")

    # ③ 合规
    blob = title + " " + subtitle
    for w in COVER_BANNED:
        if w in blob:
            problems.append(f"标题含禁用词「{w}」")
            break   # 只报第一个，避免刷屏

    # ④ 结构：主句 + 副句不要是两句「各说各的」并列陈述
    # ⚠️ 三条踩坑记录（都是误判）：
    #   ① 承接词只查副句**开头** → 「身体会给你 3 个信号」以「身体」开头被误判
    #      → 改成副句**任意位置**含承接词
    #   ② 承接词表太短 → 「最该盯的 3 样营养」没有承接词被误判
    #      → 补「该/盯/别/先/再/后/前」等**建议/顺序类**词
    #   ③ ⚠️ 最严重：**已经有钩子了就别再要求承接结构**
    #      「40 岁以后 / 最该盯的 3 样营养」= 人群 + 数字双钩子，
    #      本身就是好标题，却被要求改写成因果句 —— 越改越差。
    # ✅ 现在的规则：**只在「完全没钩子」时**才提示结构问题。
    if sub and main and not hook["has_hook"]:
        # 承接/递进/因果/建议/顺序标记词（副句**任意位置**都算）
        承接 = ("是", "会", "给", "让", "更", "才", "就", "却", "意味着",
                "说明", "就能", "才能", "结果", "所以", "因此", "其实",
                "该", "盯", "别", "先", "再", "后", "前", "要")
        if not any(w in sub for w in 承接):
            problems.append(
                "主句和副句像两句各说各的并列陈述 → 改成承接关系"
                "（副句带「会/给/更/才/就/该/盯/别/先」等承接或建议词）"
                "  例：「钾摄入不足 / 身体会给你 3 个信号」")

    return problems


def layout_report(title: str, subtitle: str = "") -> dict:
    """
    排版体检：实际用多大字号、排几行、会不会孤字行。

    ⚠️ 必须**真实调用** make_cover_cards 的排版函数算，
       不能凭字数估（估出来的和实际排版对不上）。
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import make_cover_cards as M
    except Exception as e:  # noqa: BLE001
        return {"error": f"无法加载排版模块: {e}"}

    main, sub = split_title(title)
    max_w = M.TITLE_MAX_W
    size = 116
    min_size = M.spec.get("title_min_size", 62) if hasattr(M, "spec") else 62
    lines = None
    while size >= min_size:
        f = M._font(M.FONT_BLACK, size)
        cand = M._wrap_cn(main, f, max_w)
        if len(cand) <= 2:
            if len(cand) == 2 and len(cand[1].strip()) <= 2:
                size -= 3
                continue
            lines = cand
            break
        size -= 3
    if lines is None:
        f = M._font(M.FONT_BLACK, 40)
        lines = M._wrap_cn(main, f, max_w)
        size = 40

    orphan = len(lines) == 2 and len(lines[1].strip()) <= 2
    return {
        "font_size": size,
        "lines": lines,
        "n_lines": len(lines),
        "orphan_line": orphan,
        "min_font_ok": size >= MIN_FONT,
        "subtitle": subtitle,
    }


def title_prompt_hint(content: str, keywords: list[str] | None = None) -> str:
    """
    给 agent 的**标题生成提示词片段**（写进 SKILL.md 供 agent 照着用）。

    ⚠️ 这里只给「要求 + 模式清单 + 反例」，
       **不给具体标题** —— 具体标题必须由 agent 读懂文案后自己写
       （LLM 直出标题不需要额外 API 调用，这是本 skill 的铁律）。
    """
    kw = "、".join(keywords) if keywords else "（agent 从文案里提炼）"
    return f"""封面大标题要求（内容：{content}）：

【一句话目标】不是复述文案，是**给读者一个点开的理由**。

【钩子模式，选一种（8 选 1）】
① 数字清单  「3 个信号」「5 种表现」
② 人群代入  「40 岁以后」「中老年」
③ 反常识    「不是所有人都缺钙」
④ 避坑警示  「别再只知道补钙了」
⑤ 场景白描  「身体发来的 5 个信号」
⑥ 对比冲突  「吃得越少，缺得越狠」
⑦ 好奇缺口  「你以为的常识可能是错的」
⑧ 行动号召  「3 分钟看懂钾」

【硬约束】
- 大标题必须含「具体数字 / 具体人群 / 具体场景」至少一个
- 主句 5-9 字，副句 5-9 字，合计 ≤18 字（超了排不下）
- 副句要跟主句有**承接关系**（后句接「是/会/给/更/才」），不是并列陈述
- 禁：指标词（血压/血糖/血脂/血管/抗氧化）、病名、绝对化、
     权威称谓（营养师/医生/专家）、命令式（必须/千万/提醒你）
- 关键词（{kw}）尽量保留，但**不为了塞关键词牺牲可读性**

【反例 → 正例】
❌「钾摄入不足 / 血压更难稳」        → ✅「钾摄入不足 / 身体会给你 3 个信号」
❌「补钙的注意事项」                 → ✅「别再只知道补钙了」
❌「关于中老年的营养知识」           → ✅「40 岁以后 / 最该盯的 3 样营养」
❌「钾缺乏的临床表现」               → ✅「身体发来的 5 个信号 / 你可能忽略了」
"""


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if argv[0] == "--prompt":
        # 生成给 agent 的提示词片段
        content = argv[1] if len(argv) > 1 else "（文案摘要）"
        print(title_prompt_hint(content))
        return 0
    if argv[0] == "--json":
        # 体检 JSON
        title = argv[1] if len(argv) > 1 else ""
        subtitle = argv[2] if len(argv) > 2 else ""
        problems = check_title(title, subtitle)
        rep = layout_report(title, subtitle)
        print(json.dumps({"title": title, "subtitle": subtitle,
                          "problems": problems, "layout": rep},
                         ensure_ascii=False, indent=1))
        return 1 if problems else 0

    # 默认：体检单个标题
    title = argv[0]
    subtitle = argv[1] if len(argv) > 1 else ""
    problems = check_title(title, subtitle)
    hook = detect_hook(title)
    rep = layout_report(title, subtitle)
    print(f"标题：{title!r}" + (f"  副标题：{subtitle!r}" if subtitle else ""))
    if hook["hits"]:
        print(f"  钩子：✓ 命中 {', '.join(hook['hits'])}")
    else:
        print("  钩子：✗ 没命中（缺数字/人群/场景）")
    if "error" not in rep:
        print(f"  排版：{rep['font_size']} 号字 / {rep['n_lines']} 行 {rep['lines']}"
              + ("  ⚠️ 孤字行" if rep["orphan_line"] else "")
              + ("" if rep["min_font_ok"] else f"  ⚠️ 字号 < {MIN_FONT}（太长排不下）"))
    if problems:
        print("  问题：")
        for p in problems:
            print(f"    ❌ {p}")
        return 1
    print("  ✓ 通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
