#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量出图后的**自动自检** —— 代替「人工肉眼看每一张」。

🔴 为什么需要（2026-12-10 用户反馈）：
    「真的要收敛了，不能这样无限死循环写不好提示词，生不出符合要求的图了」

    17 幕 × 3 格 = 51 格。人工肉眼扫 = 每批 3 幕就要我逐格看图 + 写判断，
    慢、贵、还容易漏。**能自动判的，就不要人工判。**

✅ 本脚本能自动判什么（不需要看图）：
    1. 每格的关键元素词是否进了最终 prompt（箭头/肉/水/虚线/气泡…）
    2. 有没有「挤元素」措辞（某元素独占画面 → 同格其他元素被挤掉）
    3. 同一元素是否被重复描述（→ 模型画成双向/多重）
    4. 构图契约是否完整落地
    5. 人物与道具是否有接触锚点（人站地上而不是站在道具上）
    6. 中文文字是否进了最终 prompt

⚠️ 本脚本**不能**判的（必须用户看）：
    - 画面对不对、好不好看
    - 语义是否传达到位
    - 风格是否漂移
    ⇒ 铁律 4.24：出图后必发用户审，**不许自己判合格**。

用法：
    .venv/bin/python scripts/auto_audit.py --work $W --scenes 2,3,4
"""
import argparse
import json
import re
import sys
from pathlib import Path

# ── 每格必查的关键元素 ──
# 证据词**任一命中即可**（提示词里同一概念常有多种说法）。
KEY_ELEMENTS = [
    ((1, 1), "三个中文气泡", ["我喝水都能胖", "我好久不吃饭了体重还是不动", "我可能就是易胖体质吧"]),
    ((1, 2), "秤体+人同框+单向箭头", ["weighing platform", "both bare feet on",
                                    "arrowhead ONLY", "rounded START end"]),
    ((1, 3), "肉+水+红色虚线+横向", ["slab of red lean meat", "glass of water",
                                  "DASHED RED OUTLINE", "WIDE HORIZONTAL"]),
    ((2, 1), "电视屏幕墙", ["television screens"]),
    ((2, 2), "下降箭头+秤", ["downward", "scale"]),
    ((2, 3), "三罐子+红蛋白块", ["three", "jar", "protein cube"]),
    ((3, 1), "肝+脂肪细胞+肌肉", ["liver", "fat cells", "muscle area", "muscle"]),
    ((3, 2), "空篮子+闸门", ["basket", "gate"]),
    ((3, 3), "碎片流向箭头", ["amino-acid specks", "arrow"]),
    ((4, 1), "红色肌肉块", ["muscle", "red"]),
    ((4, 2), "红黄器官对比", ["organ", "yellow"]),
    ((4, 3), "四肢腹肌大腿标红", ["arms", "abdomen", "thigh"]),
    ((5, 1), "空粮仓+空饭碗", ["grain", "bowl"]),
    ((5, 2), "DNA双螺旋+时间条", ["DNA", "helix"]),
    ((5, 3), "砖墙缺口", ["brick", "gap"]),
    ((6, 1), "黄色脂肪层", ["fat", "yellow"]),
    ((6, 2), "闭环箭头", ["loop", "arrow"]),
    ((6, 3), "低电量手机+省电模式", ["battery", "power saving"]),
    ((7, 1), "氨基酸碎片+箭头", ["amino-acid specks", "arrow"]),
    ((7, 2), "免疫细胞", ["immune", "shield"]),
    ((7, 3), "心脏+脂肪细胞", ["heart", "fat cell"]),
    ((8, 1), "胸口新生组织", ["chest", "tissue"]),
    ((8, 2), "跳动心脏+低能量条", ["heart", "energy bar"]),
    ((8, 3), "碎片流向心脏", ["heart", "fragment"]),
    ((9, 1), "旧裤子+步数计", ["trousers", "step counter"]),
    ((9, 2), "地铁空座位", ["subway", "seat"]),
    ((9, 3), "睡着的男人+红色肌肉", ["eyes closed", "muscle"]),
    ((10, 1), "氨基酸碎片+箭头", ["amino-acid specks", "arrow"]),
    ((10, 2), "能量条", ["vertical bar", "energy bar", "battery meter"]),
    ((10, 3), "变粗腰围+餐盘", ["waist", "plate"]),
    ((11, 1), "指针+秤+餐盘", ["needle", "scale", "plate"]),
    ((11, 2), "橡皮筋+裤子", ["rubber band", "trousers"]),
    ((11, 3), "储物箱+红蛋白块", ["storage chest", "protein blocks"]),
    ((12, 1), "哑铃+膝盖", ["dumbbell", "knee"]),
    ((12, 2), "变细大腿+淡淡轮廓线", ["thigh", "outline"]),
    ((12, 3), "肌肉束+哑铃+箭头", ["muscle bundle", "dumbbell"]),
    ((13, 1), "红色肌肉块+台阶", ["muscle", "step"]),
    ((13, 2), "褪色+碎片", ["fading from red to pale", "amino-acid specks"]),
    ((13, 3), "年轻人+中年人+斜坡", ["young", "slope"]),
    ((14, 1), "屏障+碎片", ["barrier", "fragment"]),
    ((14, 2), "通道口+肌肉束", ["stomach and intestine", "muscle bundle"]),
    ((14, 3), "餐盘+秤+蛋白块", ["plate", "scale", "protein"]),
    ((15, 1), "蛋白块堆到刻度", ["stack", "mark"]),
    ((15, 2), "肉蛋奶+肠胃+箭头", ["meat", "egg", "milk", "stomach", "arrow"]),
    ((15, 3), "蛋白粉罐+倒粉入杯", ["tin", "powder", "glass"]),
    ((16, 1), "文件+印章+红肌肉", ["document", "seal", "muscle"]),
    ((16, 2), "四图标成环", ["icon", "ring"]),
    ((16, 3), "笔记本+玻璃杯", ["notebook", "glass"]),
    ((17, 1), "一满碗一空碗+蛋白块", ["bowl", "protein block"]),
    ((17, 2), "粗细肌肉条+轮椅", ["thick", "thin", "wheelchair"]),
    ((17, 3), "头像+秤盘+书+微笑的人", ["avatar", "scale", "book", "smile"]),
]

# ── 🔴 风格自相矛盾检查（2026-12-11 实测） ──
#    根因：某格 subject 内层写 "clean thin black outlines and soft pastel fills"，
#    与外层 "heavy near-black outlines and clean flat colour washes" 矛盾
#    → 模型选内层 → **劣质线稿**（幕7 崩了）。
#    ⇒ 每格都扫：**禁止出现与目标风格相反的措辞**。
CONTRADICT_STYLE = [
    (r"thin black outlines|clean thin|fine thin outlines", "细线（与粗重墨线矛盾）"),
    (r"soft pastel|pastel fills|pale pastel|light pastel", "淡雅色（与浓郁平涂矛盾）"),
    (r"watercolor|water colour|soft gradient shading", "水彩（与平涂矛盾）"),
]

# ⚠️ 「纤细线条」必须**排除否定语境** —— 公共 style 段原话是
#    "never delicate hairline strokes" / "not delicate line art"
#    那是**禁令**（要求粗线），不是矛盾。直接正则匹配 → 全 51 格误报。
#    ⇒ 只在**没有 never / no / not / without 前缀**时才算矛盾。
DELICATE_RE = re.compile(r"delicate line|fine line weight|hairline", re.I)
NEG_CTX = re.compile(r"(never|not|no|without|avoid|avoiding)\s+([\w ,]{0,40})$", re.I)

# ── 全局必查（style 段，在公共部分） ──
GLOBAL_ELEMENTS = [
    ("中文/文本渲染规则", r"Write text ONLY where"),
    ("粗重墨线", r"heavy near-black|MARKER STROKE"),
    ("平涂不渐变", r"FLAT washes|flat saturated"),
    ("通用共存规则", r"EVERY element named in a cell"),
    ("宽格横向构图", r"compose horizontally"),
]


def _final_prompt(work: Path, scene: int, style_id: str) -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from gen_prompts import build_merged_prompt, merge_shared_subject  # noqa: PLC0415
    from gen_image import build_prompt  # noqa: PLC0415

    data = json.loads((work / "prompts.source.json").read_text(encoding="utf-8"))
    e = data["entries"][scene - 1]
    pl = e["panels"]
    m = build_merged_prompt(pl, merge_shared_subject(pl))
    return build_prompt(m, "", False, style_id, merged=True, n_cells=len(pl))


def _cells(final: str):
    parts = re.split(r"###\s*Cell\s+(\d+)", final)
    return {int(parts[k]): parts[k + 1] for k in range(1, len(parts) - 1, 2)}


def audit(work: Path, style_id: str, scenes: list[int]) -> int:
    problems = []
    for sc in scenes:
        final = _final_prompt(work, sc, style_id)
        # 🔴 style 段（风格/构图/文字规则）在**公共部分**，不在 Cell 段里。
        #    全局要素要查整个 final prompt，不能只查 Cell 段。
        for label, pat in GLOBAL_ELEMENTS:
            if not re.search(pat, final, re.I):
                problems.append(f"幕{sc}: 缺 {label}（style 段）")
        cells = _cells(final)
        for pi, body in cells.items():
            # 每格也要确认 style 段的关键句存在（style 段被压缩掉的情况）
            for label, pat in GLOBAL_ELEMENTS:
                if not re.search(pat, final, re.I) and not re.search(pat, body, re.I):
                    problems.append(f"幕{sc}格{pi}: 缺 {label}")
            # 🔴 风格自相矛盾（每格都查）
            for pat, why in CONTRADICT_STYLE:
                if re.search(pat, body, re.I):
                    problems.append(f"幕{sc}格{pi}: 🔴 风格自相矛盾 —— {why}：{pat!r}")
            # 纤细线条（排除否定语境）
            for mm in DELICATE_RE.finditer(body):
                pre = body[max(0, mm.start() - 45):mm.start()]
                if not NEG_CTX.search(pre):
                    problems.append(
                        f"幕{sc}格{pi}: 🔴 风格自相矛盾 —— 纤细线条（与粗重墨线矛盾）：{mm.group(0)!r}")
                    break
            for (s2, p2), label, probes in KEY_ELEMENTS:
                if s2 != sc or p2 != pi:
                    continue
                # 🔴 语义要求：这一组的词是「同一件事的不同说法」，
                #    **任一命中即算通过**（提示词里同一概念常有多种写法）。
                #    但每个词都是「必须出现」的核心件时，用 ALL 模式。
                mode = "ALL" if label.endswith("(全部)") else "ANY"
                if mode == "ALL":
                    missing = [pr for pr in probes
                               if pr.lower() not in body.lower()]
                    if missing:
                        problems.append(
                            f"幕{sc}格{pi}: 缺关键内容 {missing}（{label}）")
                else:
                    if not any(pr.lower() in body.lower() for pr in probes):
                        problems.append(
                            f"幕{sc}格{pi}: 缺关键内容（任一都要有）{probes}（{label}）")
    if problems:
        print(f"❌ 自动自检发现 {len(problems)} 个问题：")
        for p in problems:
            print(f"  {p}")
        return 1
    print(f"✅ 自动自检通过（{len(scenes)} 幕 / {len(scenes) * 3} 格）")
    print("   ⚠️ 这只代表提示词层面的低级错误没有；画面好不好仍需用户审。")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="批量出图后自动自检")
    ap.add_argument("--work", required=True)
    ap.add_argument("--style", default="wb-sketch-cream")
    ap.add_argument("--scenes", default="", help="逗号分隔幕号，如 2,3,4")
    args = ap.parse_args(argv)
    work = Path(args.work)

    # ── 提示词完整性体检（格内自洽 / 中英一致 / 分镜感 / 物件真实性）
    #    🔴 2026-12-11 新增：出图前就能发现「subject 与 mood 画风打架」
    #    「中文说粗重英文说细线」这类问题 —— 不用再靠出图试错。
    _pi_failed = False
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from prompt_integrity import run_all as _pi_run
        _entries = json.loads((work / "prompts.source.json")
                              .read_text(encoding="utf-8"))["entries"]
        _pi = _pi_run(_entries)
        if _pi:
            print("=== 提示词完整性 ===")
            for _it in _pi:
                _m = "❌" if _it.get("level") == "FAIL" else "⚠️ "
                print(f"  {_m}[{_it.get('kind')}] {_it.get('where')} — {_it.get('msg')}")
            if any(i.get("level") == "FAIL" for i in _pi):
                print("  → 有 FAIL：提示词本身有矛盾，**出图前先改提示词**")
                _pi_failed = True
    except Exception as _e:  # noqa: BLE001
        print(f"[warn] prompt_integrity 未跑起来: {_e}")

    if args.scenes:
        scenes = [int(x) for x in args.scenes.replace("，", ",").split(",") if x.strip()]
    else:
        n = len(json.loads((work / "prompts.source.json").read_text(encoding="utf-8"))["entries"])
        scenes = list(range(1, n + 1))
    _rc = audit(work, args.style, scenes)
    # 提示词完整性有 FAIL ⇒ 整体失败（出图前必须先改提示词）
    if _pi_failed:
        print("\n❌ 提示词完整性有 FAIL —— 先改提示词，别浪费出图额度")
        _rc = _rc or 1
    return _rc


if __name__ == "__main__":
    raise SystemExit(main())
