#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
构图契约检查器 —— 防止「主体放大挤掉别的元素」。

🔴 为什么需要这个（2026-12-10 用户反馈）：
    「格2 为什么又出了一个之前没有出现的问题呢？人物站在地上，并没有画出秤来。」

    根因不是模型不听话，是**提示词里的话有内在冲突**：
        "its round white numbered dial face filling the upper half of the cell"
    → 模型照做，把表盘放大到占半个格子 → **脚下的秤盘被挤出画面**
    → 人只好站到地上。

    用户反馈：「真的要收敛了，不能这样无限死循环写不好提示词」

✅ 收敛的解法（不是再写一版提示词，是加**确定性关卡**）：
    1. 每一格声明 `coexistence` 契约 —— 哪些元素必须同框、彼此什么关系
    2. 契约由脚本插到 Subject 段最前（权重最高，且不会被压缩器吃掉）
    3. **本脚本**在出图前自动核对：
       - 契约里的关键元素词是否都进了最终 prompt
       - 是否存在「某元素独占半格」这类挤掉别的元素的措辞
       - 元素之间是否有明确的位置/关系锚点

用法：
    .venv/bin/python scripts/check_coexistence.py --work $W

⚠️ **检查器不许报假警报** —— 第一版把「人站在客厅地板上」也报出来，
12 条假警报会让检查器变成噪音、以后谁都不看它。
规则必须**条件触发**：只有提示词明确要求「站在某道具上」时才要求接触锚点。
"""
import argparse
import json
import re
import sys
from pathlib import Path

# ── 挤元素的高危措辞（这些会让某个元素独占画面，别的地方被挤掉） ──
# 每条：(正则, 说明)
CROWDING_PATTERNS = [
    (r"\b(filling|fills|fill)\s+(the\s+)?(upper|lower|left|right|middle|centre|center)\s+half\b",
     "某元素独占半格 → 会把同格其他元素挤出画面"),
    (r"\bfills the entire cell\b", "元素占满整格 → 同格其他元素无处安放"),
    (r"\bclose-?up\b", "特写 → 周围的物体/人物会被裁掉"),
    (r"\bdominat(?:es|ing)\s+the\s+(cell|frame)\b", "元素主导画面 → 其他元素被弱化"),
    (r"\bzoom(?:ed)?\s+in\s+on\b", "特写 → 同上"),
]


# ── 必须只描述一次的元素（重复描述 = 模型画成双向/多重） ──
# ⚠️ 只查「**完整箭头实体描述**」的重复，不查单词出现。
#    指针（needle）出现多次是正常的 —— "TWO needles on that dial, a BLACK
#    needle... and a RED needle..." 本来就要两根。
#    虚线（dashed red outline）出现两次也是正常的 —— 一处在 subject 一处在
#    relationship（位置关系），不会导致画成双向。
#    **真正有害的是「同一个箭头被完整描述两遍」** —— 模型会理解为两个箭头，
#    于是两端各画一个箭头尖。
_SINGLE_DESC = [
    # 箭头实体描述（整段短语）
    (r"(single thin black curved arrow|a single black arc arrow|"
     r"one bold black arc arrow|a single bold black arc arrow|"
     r"the single black arc arrow|a bold curved arrow)", "弧形箭头实体描述"),
]

def _load_prompts(work: Path):
    src = work / "prompts.source.json"
    if not src.exists():
        raise SystemExit(f"[err] 缺 {src}")
    return json.loads(src.read_text(encoding="utf-8"))


def _final_prompts(work: Path, style_id: str):
    """重建每一幕的最终合并 prompt（跟出图时同一条路径）。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gen_prompts import build_merged_prompt, merge_shared_subject  # noqa: PLC0415
    from gen_image import build_prompt  # noqa: PLC0415

    data = _load_prompts(work)
    out = {}
    for i, e in enumerate(data["entries"], 1):
        pl = e.get("panels", [])
        if not pl:
            continue
        try:
            m = build_merged_prompt(pl, merge_shared_subject(pl))
            out[i] = build_prompt(m, "", False, style_id, merged=True, n_cells=len(pl))
        except Exception as ex:  # noqa: BLE001
            out[i] = f"__ERROR__ {ex}"
    return data, out


def _cells_of_final_prompt(final: str, n_cells: int):
    """从最终 prompt 里切出每一格的 Cell 段。"""
    parts = re.split(r"###\s*Cell\s+(\d+)", final)
    cells = {}
    for k in range(1, len(parts) - 1, 2):
        cells[int(parts[k])] = parts[k + 1]
    return cells


def check(work: Path, style_id: str) -> int:
    data, finals = _final_prompts(work, style_id)
    entries = data["entries"]
    problems = []
    checked_cells = 0
    contract_cells = 0

    for si, e in enumerate(entries, 1):
        final = finals.get(si, "")
        if final.startswith("__ERROR__"):
            problems.append(f"幕{si}: 构造最终 prompt 失败 —— {final}")
            continue
        cells = _cells_of_final_prompt(final, len(e.get("panels", [])))
        for pi, panel in enumerate(e.get("panels", []), 1):
            checked_cells += 1
            # 规范字段名 = `coexistence`；`composition` 是 v1 的「填满竖版」
            # 语义，只有带 MUST SHOW TOGETHER 标记时才当契约读。
            comp = str(panel.get("coexistence", "") or "").strip()
            if not comp:
                _legacy = str(panel.get("composition", "") or "").strip()
                if "MUST SHOW TOGETHER" in _legacy:
                    comp = _legacy
            body = cells.get(pi, "")

            # ① 契约段必须完整进最终 prompt
            if comp:
                contract_cells += 1
                if "MUST SHOW TOGETHER" not in body:
                    problems.append(
                        f"幕{si}格{pi}: 🔴 构图契约没进最终 prompt（被压缩吃掉了）")
                # 关键锚点：契约要 platform 同框，最终 prompt 也必须有 platform
                if re.search(r"\bplatform\b", comp, re.I) and not re.search(
                        r"\bplatform\b", body, re.I):
                    problems.append(
                        f"幕{si}格{pi}: 🔴 契约要求 platform 同框，但最终 prompt 里没有 platform")

            # ② 挤元素措辞
            for pat, why in CROWDING_PATTERNS:
                m = re.search(pat, body, re.I)
                if m:
                    problems.append(
                        f"幕{si}格{pi}: 🔴 挤元素措辞 {m.group(0)!r} —— {why}")

            # ③ 🔴 箭头/关键元素**只能描述一次**
            #    根因（2026-12-10 实测）：subject 和 action 各写一遍箭头 →
            #    模型看到两处 → **画成双向箭头**（两端各一个箭头尖）。
            #    修法：只在一处详述，另一处用「引用」不重述。
            for elem, label in _SINGLE_DESC:
                n = len(re.findall(elem, body, re.I))
                if n > 1:
                    problems.append(
                        f"幕{si}格{pi}: 🔴 {label} 描述出现 {n} 次 → 模型会画成双向/多重，"
                        f"必须只在一处详述")

            # ④ 人物与道具的接触关系
            #    🔴 只在**提示词明确要求人站在某道具上**时才要求落地锚点。
            #    （人站在客厅地板/公园小路上是对的，不该报警 —— 否则全是噪音）
            #    触发条件：出现 "standing on X" / "on the X platform" 之类，
            #    但没有 "both feet on" / "with both feet" 这类明确接触描述。
            has_person = re.search(r"\b(man|woman|boy|girl|person|figure|elderly|adult)\b",
                                   body, re.I)
            if has_person and re.search(r"\bstanding\b", body, re.I):
                # 明确要求「站在道具上」？
                stands_on_prop = re.search(
                    r"\bstanding\s+(?:barefoot\s+)?(?:with\s+both\s+feet\s+)?on\s+"
                    r"(?:the\s+|that\s+)[a-z ]{0,24}"
                    r"(platform|tray|board|scale|table|bed|chair|stool|step|deck)\b",
                    body, re.I)
                if stands_on_prop and not re.search(
                        r"\b(both\s+feet\s+on|feet\s+on|on\s+the\s+platform\b)", body, re.I):
                    problems.append(
                        f"幕{si}格{pi}: 🔴 要求人站在道具上但没有接触锚点"
                        f"（both feet on the platform）→ 人会站到地上")

    print(f"检查 {checked_cells} 格，其中带构图契约 {contract_cells} 格")
    if problems:
        print(f"\n❌ 发现 {len(problems)} 个问题：")
        for p in problems:
            print(f"  {p}")
        return 1
    print("\n✅ 全部通过：没有挤元素措辞，契约完整，人物都有落地锚点")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="构图契约检查器")
    ap.add_argument("--work", required=True)
    ap.add_argument("--style", default="wb-sketch-cream")
    args = ap.parse_args(argv)
    return check(Path(args.work), args.style)


if __name__ == "__main__":
    raise SystemExit(main())
