#!/usr/bin/env python3
"""
whiteboard-video — 文案分镜与时间轴规划

把一段口播文案切成「幕」，并为每一幕分配真实时长。

关键设计：**时长不是估算的，是量出来的。**
调用方先用 TTS 合成每段音频，再用 ffprobe 量出真实时长回填到本模块
（或用 --durations 直接传入）。没有真实时长的分镜是废的——画面的
揭示节奏必须跟人声对齐，否则观众会觉得"图和话对不上"。

用法（两种入口）：
  1) 纯文本规划（此时用 --chars-per-sec 估算时长，仅供预览）
     python scripts/storyboard.py --text "文案..." --chars-per-sec 4.5
  2) 由真实音频回填时长
     python scripts/storyboard.py --text "..." --durations 3.2,5.1,4.8
  3) 从文件读文案
     python scripts/storyboard.py --text-file script.txt --out storyboard.json

输出：JSON（stdout），结构见 STORYBOARD_SCHEMA 注释。
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

# ── 分镜切分参数 ──
# 一幕承载一个核心意思。上限 30 秒是硬约束：
# 超过 30 秒观众注意力开始掉，而且上游渲染器单幕太大会很慢。
MAX_SCENE_SEC = 30.0
MIN_SCENE_SEC = 6.0
# 中文播报速度经验值（字/秒），仅在拿不到真实音频时用于估算
DEFAULT_CHARS_PER_SEC = 4.5

# 中文标点 → 句子结束符
_SENT_END = "。！？!?；;\n"
# 可作为「软停顿」的标点（不影响切句，但可作为次级切点）
_SOFT_BREAK = "，,、：:"

# 一幕里最多几个视觉元素（对应 annotation 的 elements）
MAX_ELEMENTS_PER_SCENE = 4


def split_sentences(text: str) -> list[str]:
    """把文案切成句子。保留标点，丢掉空白行。"""
    out: list[str] = []
    buf: list[str] = []
    for ch in text:
        if ch == "\n":
            if buf:
                out.append("".join(buf).strip())
                buf = []
            continue
        buf.append(ch)
        if ch in _SENT_END:
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf = []
    if buf:
        s = "".join(buf).strip()
        if s:
            out.append(s)
    return [s for s in out if s]


def split_paragraphs(text: str) -> list[list[str]]:
    """
    按**空行分段**切句，返回 [[句, 句...], [句, 句...], ...]。

    为什么要分段：口播文案的空行几乎总是作者自己划的语义边界
    （「总起」「第一道坎」「第二道坎」…）。按段落分幕比按句子或
    固定时长分幕都更贴语义。

    没有空行时（整篇一段）退化成单段，调用方自行处理。
    """
    paras: list[list[str]] = []
    for block in re.split(r"\n\s*\n", text):
        sents = split_sentences(block)
        if sents:
            paras.append(sents)
    return paras


def _text_weight(s: str) -> float:
    """文本权重：中文按字算，英文按词算，数字忽略。"""
    cjk = sum(1 for c in s if "一" <= c <= "鿿")
    words = len(re.findall(r"[A-Za-z]+", s))
    return max(1.0, cjk + words * 1.6)


def _estimate_sec(s: str, chars_per_sec: float) -> float:
    return _text_weight(s) / max(0.5, chars_per_sec)


def _paragraph_index_map(sentences: list[str],
                         paragraphs: list[list[str]] | None) -> list[list[int]]:
    """
    建立「段落 → 全局句子索引」的映射。

    段落里的句子必须能在 sentences 里按顺序找到，否则说明数据不一致。
    """
    if not paragraphs:
        return [[i] for i in range(len(sentences))]
    idx_map: list[list[int]] = []
    cursor = 0
    for para in paragraphs:
        row: list[int] = []
        for ps in para:
            found = None
            for j in range(cursor, len(sentences)):
                if sentences[j] == ps:
                    found = j
                    break
            if found is None:
                raise ValueError(
                    f"段落里的句子在 sentences 中找不到: {ps[:40]}")
            row.append(found)
            cursor = found + 1
        idx_map.append(row)
    return idx_map


def _duration_lookup(durations: list[float] | None, sentences: list[str],
                     chars_per_sec: float):
    """返回 sec_of(idx) 函数：有实测时长用实测，否则按字数估算。"""
    if durations is not None:
        def sec_of(idx: int) -> float:
            return durations[idx]
        return sec_of

    def sec_of_est(idx: int) -> float:
        return _estimate_sec(sentences[idx], chars_per_sec)
    return sec_of_est


# ── 定稿模式（B 方案）的幕数决策 ──
#
# 定稿方案：「生成的产品定稿用 B 方案（在同一幕画 3 幅图的方案），
# 具体需要多少幕，根据文案长短、文案内容适合的拆分几段而定，但不要低于 5 幕。」

MIN_FINAL_SCENES = 5          # 定稿最少 5 幕（用户硬要求）
IDEAL_SCENE_SEC = 15.0        # 一幕的理想时长（秒）—— 3 幅图依次揭示 ≈ 15 秒
MIN_SCENE_SEC = 8.0          # 一幕的下限（太短画面来不及看）
MAX_SCENE_SEC = 26.0         # 一幕的上限（太长观众走神）


def suggest_scene_count(idx_map: list[list[int]], sec_of,
                        min_scenes: int = MIN_FINAL_SCENES) -> int:
    """
    按「文案长短 + 内容适合的拆分几段」决定幕数。

    三条约束取最大：
    1. **段落数** —— 段落是最小语义单元，每段至少 1 幕
       （跨段合并会让一幕同时表达两个意思，画面只能选一个）
    2. **时长** —— 每幕理想 15 秒；不足 8 秒的幕再细也没意义
    3. **下限** —— 用户要求不低于 5 幕

    再受「句子数」上限约束：每幕至少 1 句。
    """
    n_para = len(idx_map)
    if not n_para:
        return min_scenes
    total_sec = sum(sec_of(i) for row in idx_map for i in row)
    n_sent = sum(len(row) for row in idx_map)

    by_time = int(round(total_sec / IDEAL_SCENE_SEC)) or 1
    # 一幕不能太长
    by_time = max(by_time, int(total_sec // MAX_SCENE_SEC) + 1)
    # 一幕不能太短（3 幅图依次揭示，低于 8 秒会看不清）
    cap_by_time = max(1, int(total_sec // MIN_SCENE_SEC))

    # ① 硬下限：段落数 / 时长建议 / 用户要求的不低于 5 幕，取最大
    scenes = max(n_para, by_time, min_scenes)
    # ② 硬上限：每幕至少 1 句
    scenes = min(scenes, n_sent)
    # ③ 时长上限**只有在不违反硬下限时才生效** ——
    #    用户要求「不要低于 5 幕」，短文案也必须给到 5 幕，
    #    这时候每幕短一点可以接受（3 幅图快速过）。
    if cap_by_time >= min_scenes:
        scenes = min(scenes, cap_by_time)
    return max(scenes, 1)


# ══════════════════════════════════════════════════════════════
# agent 语义分幕：文本锚点 → 句范围
# ══════════════════════════════════════════════════════════════
# ⚠️ 为什么用「文本锚点」而不是「句序号」：
#   agent 读的是**原始文案**（带空行分段），它不知道脚本会怎么切句。
#   让它填句序号 = 让它做脚本的活（数句子），必然出错。
#   让它填「这一幕从哪几个字开始、到哪几个字结束」= agent 只做语义判断，
#   精确的句边界由脚本定位（精确 → 去标点 → 模糊 三级匹配）。
#
# ⚠️ 三级匹配的理由：agent 抄的片段可能带/不带标点、全角/半角混用，
#   直接子串匹配会「明明就在那儿」却找不到 → 必须有容错。

_ANCHOR_FUZZY_MIN = 0.62


def _norm_text(s: str) -> str:
    """去掉所有标点/空白，只留中英文数字 —— 用于宽松匹配。"""
    return re.sub(r"[^\w一-鿿]", "", s or "")


def _locate_anchor(fragment: str, sentences: list[str], lo: int, hi: int,
                   label: str) -> int:
    """在 sentences[lo:hi] 里找到包含 fragment 的句子下标（0-based）。"""
    frag = (fragment or "").strip()
    if not frag:
        raise ValueError(f"{label} 为空 —— 必须写清这一幕的边界文案片段")
    # ① 精确子串
    for i in range(lo, hi):
        if frag in sentences[i]:
            return i
    # ② 去掉标点后的子串
    nf = _norm_text(frag)
    if nf:
        for i in range(lo, hi):
            if nf in _norm_text(sentences[i]):
                return i
        # ③ 模糊：相似度最高的句
        best, bi = 0.0, -1
        for i in range(lo, hi):
            r = difflib.SequenceMatcher(None, nf, _norm_text(sentences[i])).ratio()
            if r > best:
                best, bi = r, i
        if best >= _ANCHOR_FUZZY_MIN:
            return bi
    cand = "\n  ".join(f"[{i+1}] {sentences[i][:34]}"
                       for i in range(lo, min(hi, lo + 12)))
    raise ValueError(
        f"{label}「{frag[:26]}」在文案里定位不到。\n"
        f"  可选句（{lo+1}~{hi}）：\n  {cand}")


def resolve_scene_ranges(specs: list[dict], sentences: list[str]
                          ) -> list[tuple[int, int]]:
    """
    agent 写的分幕定义 → [(起句下标, 止句下标), ...]（0-based，闭区间）。

    specs 每项：{"reason": "这幕讲什么", "start": "起始文案片段",
                 "end": "结束文案片段"}

    校验（不通过直接报错，不静默接受）：
      · 幕与幕之间必须首尾相接（不能有断层或重叠）
      · 第一幕必须从第 1 句开始（不能漏开头的句）
      · 最后一幕必须覆盖到末句（不能漏结尾的句）
    """
    if not specs:
        raise ValueError("scenes.source.json 里没有 scenes")
    # ── 显式句号模式（2026-12-08 新增）────────────────────────
    # ⚠️ 为什么需要：锚点靠**文本模糊匹配**定位，会出错
    #    （实测 "保命要紧的时候，" 被定位到更早的句 → 幕4 只剩 12.7 秒）。
    #    分幕的切点本来就是算出来的，没道理再用文本猜回去。
    #    写 "startSent"/"endSent"（1-based 句号）→ 直接用，不猜。
    if any("startSent" in sp or "endSent" in sp for sp in specs):
        ranges = []
        for k, sp in enumerate(specs):
            try:
                si = int(sp["startSent"]) - 1
                ei = int(sp["endSent"]) - 1
            except (KeyError, TypeError, ValueError) as _e:
                raise ValueError(
                    f"第{k+1}幕的 startSent/endSent 非法（{_e}）"
                    " —— 要么都写（1-based 句号），要么都别写") from None
            if not (0 <= si <= ei < len(sentences)):
                raise ValueError(
                    f"第{k+1}幕句号越界：{si+1}-{ei+1}"
                    f"（全文 {len(sentences)} 句）")
            ranges.append((si, ei))
        # 显式模式只校验首尾相接（不允许共享/重叠）
        for k in range(len(ranges) - 1):
            if ranges[k + 1][0] != ranges[k][1] + 1:
                raise ValueError(
                    f"第{k+1}幕和第{k+2}幕不连续："
                    f"第{k+1}幕到句{ranges[k][1]+1}，"
                    f"第{k+2}幕从句{ranges[k+1][0]+1} 开始")
        if ranges[0][0] != 0:
            raise ValueError(
                f"第 1 幕从第 {ranges[0][0]+1} 句开始 —— 前面 "
                f"{ranges[0][0]} 句没人管")
        if ranges[-1][1] != len(sentences) - 1:
            raise ValueError(
                f"最后一幕只到第 {ranges[-1][1]+1} 句 —— 还有 "
                f"{len(sentences)-ranges[-1][1]-1} 句没分到任何幕")
        return ranges

    ranges: list[tuple[int, int]] = []
    cur = 0
    for k, sp in enumerate(specs):
        si = _locate_anchor(sp.get("start", ""), sentences, cur, len(sentences),
                            label=f"第{k+1}幕 start")
        ei = _locate_anchor(sp.get("end", ""), sentences, si, len(sentences),
                            label=f"第{k+1}幕 end")
        ranges.append((si, ei))
        cur = ei
    if ranges[0][0] != 0:
        raise ValueError(
            f"第 1 幕从第 {ranges[0][0]+1} 句开始 —— 前面 "
            f"{ranges[0][0]} 句没人管（必须从文案第一句开始）")
    if ranges[-1][1] != len(sentences) - 1:
        raise ValueError(
            f"最后一幕只到第 {ranges[-1][1]+1} 句 —— 还有 "
            f"{len(sentences)-ranges[-1][1]-1} 句没分到任何幕")
    # ── 共享边界句（2026-12-08 新增）─────────────────────────
    # ⚠️ 为什么需要：句粒度太粗，凑不出「每幕 20.25~27.25 秒」的窗口。
    #    实测：88 句的稿子，17/18/19 幕在**整句**边界上全部无解
    #    （DP 跑遍 16~21 幕，全是「窗口内无解」）。
    #    而子句级（273 个子句）有 17 幕零违规解。
    #
    #    所以：允许相邻两幕**共享**边界句，共享句归**后一幕**
    #    （前一幕的 end 往前挪一句）。
    #
    #    校验：只能共享 1 句（不能 2 句以上，否则中间整段没人管），
    #    且共享句不能是首句/末句（那会造成漏头/漏尾）。
    for k in range(len(ranges) - 1):
        if ranges[k + 1][0] == ranges[k][1] + 1:
            continue                      # 正常首尾相接
        if ranges[k + 1][0] == ranges[k][1]:
            # 共享边界句 → 前一幕往前收一句
            if ranges[k][0] >= ranges[k][1]:
                raise ValueError(
                    f"第{k+1}幕只有一句（句{ranges[k][0]+1}），"
                    f"没法再往前收 —— 请调整锚点")
            ranges[k] = (ranges[k][0], ranges[k][1] - 1)
            continue
        gap = ranges[k + 1][0] - ranges[k][1] - 1
        raise ValueError(
            f"第{k+1}幕和第{k+2}幕之间"
            f"{'有 %d 句没分' % gap if gap > 0 else '有重叠'}"
            f"（第{k+2}幕 start 定位到第 {ranges[k+1][0]+1} 句，"
            f"但第{k+1}幕 end 是第 {ranges[k][1]+1} 句）")
    # 收完再验一次：首尾仍要覆盖全文
    if ranges[0][0] != 0:
        raise ValueError(
            f"第 1 幕从第 {ranges[0][0]+1} 句开始 —— 前面 "
            f"{ranges[0][0]} 句没人管（必须从文案第一句开始）")
    if ranges[-1][1] != len(sentences) - 1:
        raise ValueError(
            f"最后一幕只到第 {ranges[-1][1]+1} 句 —— 还有 "
            f"{len(sentences)-ranges[-1][1]-1} 句没分到任何幕")
    return ranges


def _split_to_target(
    idx_map: list[list[int]],
    sec_of,
    target_scenes: int | None,
) -> list[list[int]]:
    """
    按**目标幕数**切分，段落是硬边界（不跨段落合并）。

    分配逻辑：
    1. 先给每个段落至少 1 幕（段落是最小语义单元，不能为空）
    2. 剩余幕数按「段落时长」比例分配（长段落多切）
    3. 段内按句子累加时长切到该段的配额

    为什么段落是硬边界：跨段落合并会把「第一道坎」的尾巴和
    「第二道坎」的开头塞进同一幕，画面就得同时表达两个意思，
    LLM 只能选一个画，另一个丢了——这就是「信息量被压缩」。
    """
    n_para = len(idx_map)
    if not n_para:
        return []
    if not target_scenes or target_scenes <= n_para:
        # 目标幕数 ≤ 段落数 → 每段 1 幕（不够切）
        return [list(row) for row in idx_map]

    para_secs = [sum(sec_of(i) for i in row) for row in idx_map]
    total_sec = sum(para_secs) or 1.0

    # 剩余幕数按段落时长比例分配（至少每段 1 幕）
    extra = target_scenes - n_para
    quota = []
    assigned = 0
    for k, ps in enumerate(para_secs):
        if k == n_para - 1:
            q = 1 + (extra - assigned)
        else:
            q = 1 + int(round(extra * ps / total_sec))
            # 至少 1，且不能超过剩余
            q = max(1, q)
            assigned += q - 1
        quota.append(q)

    # 修正：总数必须正好等于 target_scenes
    diff = target_scenes - sum(quota)
    if diff != 0:
        # 从最长的段落开始调整
        order = sorted(range(n_para), key=lambda k: -para_secs[k])
        i = 0
        while diff != 0:
            k = order[i % n_para]
            if diff > 0:
                quota[k] += 1
                diff -= 1
            elif quota[k] > 1:
                quota[k] -= 1
                diff += 1
            i += 1

    # 段内按句子切到配额
    blocks: list[list[int]] = []
    for row, q in zip(idx_map, quota):
        if q <= 1 or len(row) <= 1:
            blocks.append(list(row))
            continue
        # 该段总时长 / q = 每幕目标时长
        seg_total = sum(sec_of(i) for i in row)
        target_sec = seg_total / q
        n_left = len(row)
        cur: list[int] = []
        cur_sec = 0.0
        made = 0          # 本段已切出的幕数
        for pos, gi in enumerate(row):
            d = sec_of(gi)
            # 已经切够 q-1 幕 → 剩下的句子全归最后一幕
            # （否则会切出比配额多的幕，后面 merge 又会把幕压回去）
            if made >= q - 1:
                cur.append(gi)
                cur_sec += d
                continue
            need = q - made
            # 断幕条件：
            #   ① 时长够了：当前句加进来会超过每幕目标时长
            #   ② 剩余句子够分：切完之后剩下的（含当前句）要能分给 need-1 幕
            #      → n_left - pos >= need - 1
            #      ⚠️ 这里的 -1 是关键：原代码写成 `>= need`，
            #         导致「段里只有 2 句、要切 2 幕」时永远切不开
            #         （2 句只能切出 1 幕 → 整段只出 1 幕 → 幕数不够）
            if (cur and cur_sec + d / 2 > target_sec
                    and (n_left - pos) >= need - 1):
                blocks.append(cur)
                made += 1
                cur, cur_sec = [], 0.0
            cur.append(gi)
            cur_sec += d
        if cur:
            # ⚠️ 段内切出的幕数必须正好等于配额 q。
            # 切多了就把最后两幕合并（否则总幕数会超出 target）。
            if made + 1 > q and blocks:
                blocks[-1].extend(cur)
            else:
                blocks.append(cur)
    return blocks


def plan_scenes(
    sentences: list[str],
    durations: list[float] | None = None,
    chars_per_sec: float = DEFAULT_CHARS_PER_SEC,
    mode: str = "duration",
    paragraphs: list[list[str]] | None = None,
    target_scenes: int | None = None,
    scene_ranges: list[tuple[int, int]] | None = None,
) -> list[dict]:
    """
    把句子聚成幕。

    durations 为 None 时按字数估算；给了则第 i 句用 durations[i] 的真实秒数。
    聚合策略：累积到接近 MAX_SCENE_SEC 就断幕，且单幕至少 MIN_SCENE_SEC。

    mode:
      "duration" 按时长聚合（长视频解说用，几句话合成一幕）
      "sentence" 每句一幕（短视频用，一句一个核心意思）
      "paragraph" 按文案的空行分段聚合（长文案的中间档，见下）
      "target" 按目标幕数切（见下，段落边界优先）
    """
    if durations is not None and len(durations) != len(sentences):
        raise ValueError(
            f"durations 数量({len(durations)})与句子数({len(sentences)})不一致"
        )

    scenes: list[dict] = []

    if mode == "sentence":
        # 每句一幕，不聚合
        for i, s in enumerate(sentences):
            dur = durations[i] if durations is not None else _estimate_sec(s, chars_per_sec)
            scenes.append({
                "sceneIndex": len(scenes) + 1,
                "sentenceRange": [i + 1, i + 1],
                "text": s.strip(),
                "durationSec": round(dur, 3),
                "estimated": durations is None,
            })
        return scenes

    def sec_of(idx: int) -> float:
        if durations is not None:
            return durations[idx]
        return _estimate_sec(sentences[idx], chars_per_sec)

    # ── agent 语义分幕（优先于一切自动模式）──────────────────
    # ⚠️ agent 给了分幕定义就**完全听它的**，不再做任何自动切分。
    #    自动切分是兜底（agent 没给定义时用），不是主路径。
    # ⚠️ 必须放在 sec_of 定义之后（要用它算每幕时长）。
    if scene_ranges:
        for (a, b) in scene_ranges:
            idxs = list(range(a, b + 1))
            secs = [sec_of(i) for i in idxs]
            text = "".join(sentences[i] for i in idxs).strip()
            scenes.append({
                "sceneIndex": len(scenes) + 1,
                "sentenceRange": [a + 1, b + 1],
                "text": text,
                "durationSec": round(sum(secs), 3),
                "estimated": durations is None,
            })
        return scenes

    if mode in ("paragraph", "target", "final"):
        # ── 按段落聚合 ──
        # 段落是作者自己划的语义边界，最贴语义。
        # 但段落可能太长（>MAX_SCENE_SEC）或太短（<MIN_SCENE_SEC），
        # 所以：长的按句子再切，短的就跟相邻段落合并。
        if not paragraphs:
            # 没段落信息就退回 duration 模式
            mode = "duration"
        else:
            # 建立「句子 → 全局索引」映射（paragraphs 里的句子必须能在
            # sentences 里找到，否则说明调用方给的数据不一致）
            idx_map = _paragraph_index_map(sentences, paragraphs)

            if mode in ("target", "final"):
                # ── target/final 模式：段落内再切到目标幕数 ──
                # 段落仍是硬边界（不跨段落合并），但每段内部按
                # 「目标时长」均分成若干幕。
                # 为什么要这个：paragraph 模式下长段落会产出 28s 的大幕，
                # 一幅画塞 6 句话的信息，画面必须极度抽象。
                # 拆成 2-3 句一幕，每个画面能画得更具体，信息密度更高。
                blocks = _split_to_target(idx_map, sec_of, target_scenes)
            else:
                # 第一步：每个段落按句子切成若干「块」，每块 ≤ MAX_SCENE_SEC
                blocks = []
                for row in idx_map:
                    cur: list[int] = []
                    cur_sec = 0.0
                    for gi in row:
                        d = sec_of(gi)
                        if cur and cur_sec + d > MAX_SCENE_SEC:
                            blocks.append(cur)
                            cur, cur_sec = [], 0.0
                        cur.append(gi)
                        cur_sec += d
                    if cur:
                        blocks.append(cur)

                # 第二步：太短的块跟相邻块合并（凑够 MIN_SCENE_SEC）
                merged: list[list[int]] = []
                for b in blocks:
                    bsec = sum(sec_of(i) for i in b)
                    if merged and bsec < MIN_SCENE_SEC:
                        prev_sec = sum(sec_of(i) for i in merged[-1])
                        if prev_sec + bsec <= MAX_SCENE_SEC:
                            merged[-1].extend(b)
                            continue
                    merged.append(b)
                blocks = merged

            for b in blocks:
                secs = [sec_of(i) for i in b]
                text = "".join(sentences[i] for i in b).strip()
                scenes.append({
                    "sceneIndex": len(scenes) + 1,
                    "sentenceRange": [b[0] + 1, b[-1] + 1],
                    "text": text,
                    "durationSec": round(sum(secs), 3),
                    "estimated": durations is None,
                })
            return scenes

    bucket: list[int] = []

    def sec_of(idx: int) -> float:
        if durations is not None:
            return durations[idx]
        return _estimate_sec(sentences[idx], chars_per_sec)

    def flush() -> None:
        if not bucket:
            return
        secs = [sec_of(i) for i in bucket]
        total = sum(secs)
        text = "".join(sentences[i] for i in bucket).strip()
        scenes.append({
            "sceneIndex": len(scenes) + 1,
            "sentenceRange": [bucket[0] + 1, bucket[-1] + 1],
            "text": text,
            "durationSec": round(total, 3),
            "estimated": durations is None,
        })
        bucket.clear()

    for i in range(len(sentences)):
        cur = sum(sec_of(j) for j in bucket) if bucket else 0.0
        if bucket and cur + sec_of(i) > MAX_SCENE_SEC:
            # 断幕前先看看当前幕是否已达最小长度；不足也不硬塞（宁可短）
            flush()
        bucket.append(i)
        # 达到目标上限附近就断
        if sum(sec_of(j) for j in bucket) >= MAX_SCENE_SEC * 0.85:
            flush()
    flush()

    # 合并过短的尾幕（除非只有它自己）
    if len(scenes) >= 2 and scenes[-1]["durationSec"] < MIN_SCENE_SEC:
        tail = scenes.pop()
        prev = scenes[-1]
        prev["text"] += tail["text"]
        prev["durationSec"] = round(prev["durationSec"] + tail["durationSec"], 3)
        prev["sentenceRange"][1] = tail["sentenceRange"][1]

    # 单句超长没法再切，只能警告——渲染 30s 幕要 30-60s，超长幕会更久
    for s in scenes:
        if s["durationSec"] > MAX_SCENE_SEC * 1.5:
            print(
                f"[warn] 幕{s['sceneIndex']} 时长 {s['durationSec']:.0f}s 远超上限，"
                f"建议手动拆句（该幕只有一句，无法自动切分）",
                file=sys.stderr,
            )
    return scenes


def build_storyboard(
    text: str,
    durations: list[float] | None = None,
    chars_per_sec: float = DEFAULT_CHARS_PER_SEC,
    title: str = "",
    mode: str = "duration",
    target_scenes: int | None = None,
    scene_specs: list[dict] | None = None,
) -> dict:
    """
    产出完整分镜 JSON（不含图像/标注，那两步要人确认）。

    scene_specs: **agent 写的语义分幕定义**（文本锚点）。
      给了 → 完全按 agent 的分幕走（主路径，语义判断归 agent）
      没给 → 走自动切分（公式档，兜底）
    """
    sentences = split_sentences(text)
    if not sentences:
        raise ValueError("文案为空或无法切分出句子")
    paragraphs = (split_paragraphs(text)
                  if mode in ("paragraph", "target", "final", "agent") else None)
    ranges = None
    if scene_specs:
        ranges = resolve_scene_ranges(scene_specs, sentences)
        # 段落是作者自己划的语义边界 —— agent 的幕跨了段落就提醒一句
        if paragraphs:
            idx_map = _paragraph_index_map(sentences, paragraphs)
            para_of: dict[int, int] = {}
            for pi, row in enumerate(idx_map):
                for gi in row:
                    para_of[gi] = pi
            for k, (a, b) in enumerate(ranges):
                ps = {para_of.get(i) for i in range(a, b + 1)}
                if len(ps) > 1:
                    print(f"[warn] 幕{k+1} 跨了段落边界（段 {sorted(ps)}）—— "
                          f"段落是作者划的语义边界，跨段通常意味着这幕塞了多个意思",
                          file=sys.stderr)
    if mode == "final" and not target_scenes and not ranges:
        target_scenes = suggest_scene_count(
            _paragraph_index_map(sentences, paragraphs),
            _duration_lookup(durations, sentences, chars_per_sec),
        )
    scenes = plan_scenes(sentences, durations, chars_per_sec, mode,
                         paragraphs, target_scenes, ranges)

    total = sum(s["durationSec"] for s in scenes)
    return {
        "title": title,
        "sourceText": text.strip(),
        "sentences": [
            {"index": i + 1, "text": s} for i, s in enumerate(sentences)
        ],
        "scenes": scenes,
        "totalDurationSec": round(total, 3),
        "estimated": durations is None,
        "sceneCount": len(scenes),
        # ⚠️ 必须存下来：voice 之后会用**实测时长**重建分镜，
        #    如果不锁住目标幕数，幕数会漂移（估算 7 幕 → 实测 6 幕），
        #    agent 写的 prompts.source.json 就跟分镜对不上了。
        "targetScenes": target_scenes,
        "mode": mode,
        # ⚠️ agent 的语义分幕定义要存下来：voice 阶段用实测时长重建分镜时，
        #    必须复用它，否则会退回自动切分 → 幕边界漂移 → 已出的图全对不上。
        "sceneSpecs": scene_specs,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="文案分镜与时间轴规划")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--text", help="口播文案")
    g.add_argument("--text-file", help="文案文件（UTF-8）")
    p.add_argument("--durations", help="每句真实秒数，逗号分隔（如 3.2,5.1）")
    p.add_argument("--chars-per-sec", type=float, default=DEFAULT_CHARS_PER_SEC,
                   help=f"估算速度（字/秒），默认 {DEFAULT_CHARS_PER_SEC}")
    p.add_argument("--title", default="", help="视频标题")
    p.add_argument("--mode", default="duration",
                   choices=["duration", "sentence", "paragraph", "target", "final"],
                   help="分幕模式：duration=按时长聚合（长解说），"
                        "sentence=每句一幕（短视频，默认推荐），"
                        "paragraph=按空行分段聚合（长文案中间档），"
                        "target=按目标幕数切，"
                        "final=定稿模式（自动定幕数，不低于5幕，配 --panels 3 用）")
    p.add_argument("--target-scenes", type=int, default=0,
                   help="目标幕数（配合 --mode target/final）")
    p.add_argument("--out", help="输出 JSON 路径（默认 stdout）")
    args = p.parse_args(argv)

    if args.text_file:
        try:
            text = Path(args.text_file).read_text(encoding="utf-8-sig")
        except OSError as e:
            print(f"[err] 读不了文案文件: {e}", file=sys.stderr)
            return 1
    else:
        text = args.text or ""

    durations = None
    if args.durations:
        try:
            durations = [float(x) for x in args.durations.split(",") if x.strip()]
        except ValueError as e:
            print(f"[err] --durations 格式错误: {e}", file=sys.stderr)
            return 1

    try:
        sb = build_storyboard(text, durations, args.chars_per_sec, args.title,
                              args.mode,
                              args.target_scenes or None)
    except ValueError as e:
        print(f"[err] {e}", file=sys.stderr)
        return 1

    payload = json.dumps(sb, ensure_ascii=False, indent=2)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
        print(f"[ok] 分镜已写入: {out}", file=sys.stderr)
    else:
        print(payload)

    # stderr 人类可读摘要
    tag = "估算" if sb["estimated"] else "实测"
    print(f"\n[分镜] {sb['sceneCount']} 幕，总时长 {sb['totalDurationSec']:.1f}s（{tag}）",
          file=sys.stderr)
    for s in sb["scenes"]:
        print(f"  幕{s['sceneIndex']:>2}  {s['durationSec']:>5.1f}s  "
              f"句{s['sentenceRange'][0]}-{s['sentenceRange'][1]}  {s['text'][:36]}",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
