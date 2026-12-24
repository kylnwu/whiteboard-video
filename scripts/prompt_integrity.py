#!/usr/bin/env python3
"""提示词完整性体检（格内自洽 + 中英一致 + 分镜感 + 物件真实性）

🔴 2026-12-11 复盘发现的最大问题：
   **提示词本身写得不好，而且没有任何脚本能查出来。**
   - 51 格里有 50 格，`subject` 段要「粗重墨线」、`mood` 段却写
     「thin even black ink outlines … no heavy solid black areas」——
     **同一格内部两个字段正面打架**（画风有两个真源）。
   - 用户审提示词时看的是中文 `detail_zh`（写着"粗重近黑的墨线"，看着没问题），
     **模型只读英文 prompt**（写着 thin outlines）——
     **审查界面和执行界面说的不是一回事** ⇒ 只能靠出图试错 ⇒ 改了无数遍。
   - 景别 35/51 是 `medium shot`（69%）⇒ 没有分镜节奏。
   - 21/51 格的物件**零材质词**（grain / woven / glossy / seam…）⇒ 物件画成符号。

⇒ 本模块把上面 4 类问题变成**可执行的检查**。
   被 `gen_prompts.py`（源头拦截）和 `auto_audit.py`（事后体检）共用。

用法：
    python scripts/prompt_integrity.py --work work/<proj>
    python scripts/prompt_integrity.py --work work/<proj> --json
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

# ── 画风词（只能出现在全局 style 段，格级字段里出现 = 重复定义 = 冲突）──
# ⚠️ 注意：这里要区分「弱信号」和「强信号」——
#    "flat sketch on cream paper" 是题材/载体描述，各处都有，不算冲突。
STYLE_STRONG = re.compile(
    r"thin\s+(even\s+)?(black\s+)?ink\s+outlines"
    r"|thin\s+outlines"
    r"|thick\s+(black\s+)?outlines"
    r"|bold\s+marker"
    r"|heavy\s+near-?black"
    r"|soft\s+pastel\s+fills"
    r"|clean\s+flat\s+(saturated\s+)?colou?r\s+washes"
    r"|sparse\s+open\s+shading"
    r"|no\s+heavy\s+solid\s+black"
    r"|delicate\s+hairline"
    r"|fine\s+lines?"
    r"|light[- ]weight\s+lines?"
    r"|hairline\s+strokes"
    r"|no\s+heavy\s+solid\s+black\s+areas"
    r"|thin\s+even\s+black\s+ink",
    re.I,
)
# 方向相反的两组 —— 同格出现即为正面冲突
STYLE_BOLD = re.compile(r"heavy\s+near-?black|bold\s+marker|thick\s+(black\s+)?outlines", re.I)
STYLE_THIN = re.compile(r"thin\s+(even\s+)?(black\s+)?ink\s+outlines|thin\s+outlines"
                         r"|sparse\s+open\s+shading|no\s+heavy\s+solid\s+black", re.I)

# ── 物件真实性词（材质 / 光泽 / 纹理 / 结构 / 使用痕迹）──
REALISM_WORDS = re.compile(
    r"grain|wood(?:en)?|woven|texture|visible\s+wood|brushed|glossy|matte"
    r"|rough|smooth|ceramic|metal|metal(?:lic)?|plastic|cloth|fabric|leather"
    r"|glass|transparent|translucent|fold(?:ed)?|rounded\s+edge|scratch|wear"
    r"|seam|stitch|rim|handle|reflection|highlight|slatted|ribbed|mat\b|rug"
    r"|grain\s+pattern|woven\s+basket|chipped|dented|creased",
    re.I,
)

# ── 分镜景别 ──
SHOT_KINDS = ("close", "medium", "wide", "full", "extreme")
# ── 中文侧对"线条粗细"的说法 ──
# 🔴 2026-12-11 修正：原先全句搜「细线/纤细」→ **误报**：
#   「主体下方压一条手绘细基准线」  = 草图辅助线，不是画风
#   「老人手臂有细线条，肌肉条明显细一圈」 = 叙事内容（肌肉萎缩），不是画风
# ⇒ 改成**只认画风句式**（"线条统一为XXX" / "线条是XXX"），
#    且排除「基准线/辅助线」这类草图元素。
ZH_STYLE_SENT = re.compile(r"线条(?:统一)?(?:为|是)\s*([^，；。]+)")
ZH_BOLD = re.compile(r"粗重|粗黑|厚重|近黑|加粗|粗线条|粗墨线")
ZH_THIN = re.compile(r"细线|纤细|淡雅|轻薄|轻线条|细的墨线")
ZH_NOT_STYLE = re.compile(r"基准线|辅助线|参考线|底线|分隔线|水平线|网格")


def zh_style_clause(text: str) -> str:
    """抽取中文里**真正描述画风**的句子（只取"线条统一为…"这类句式）。
    没有这种句式 → 返回 ""（= 没在中文侧声明画风）。"""
    out = []
    for m in ZH_STYLE_SENT.finditer(text or ""):
        clause = m.group(1)
        if ZH_NOT_STYLE.search(clause):
            continue          # 「手绘细基准线」这类草图元素，跳过
        out.append(clause)
    return " / ".join(out)

# 格级字段：这些字段里**不该**定义画风
GRADE_FIELDS = ("mood",)


def _panels(entries: list[dict]) -> list[tuple[int, int, dict]]:
    out = []
    for si, sc in enumerate(entries, 1):
        for pi, p in enumerate(sc.get("panels") or [], 1):
            out.append((si, pi, p))
    return out


def check_mood_no_style(entries: list[dict]) -> list[dict]:
    """R1 · mood 段不得定义画风（画风唯一真源 = 全局 style 段）"""
    issues = []
    for si, pi, p in _panels(entries):
        mood = str(p.get("mood") or "")
        hits = STYLE_STRONG.findall(mood)
        if hits:
            uniq = sorted({h[0] if isinstance(h, tuple) else h for h in hits})
            issues.append({
                "level": "FAIL", "kind": "mood_defines_style",
                "where": f"幕{si}格{pi}",
                "msg": f"mood 段出现画风词 {uniq} —— "
                       f"画风只能由全局 style 段定义（mood 只写氛围/光线色温/情绪）",
            })
    return issues


def check_intra_cell_conflict(entries: list[dict]) -> list[dict]:
    """R2 · 同一格内不同字段对同一属性（线条粗细）说法必须一致"""
    issues = []
    for si, pi, p in _panels(entries):
        fields = {k: str(p.get(k) or "") for k in
                  ("subject", "mood", "detail_zh", "action", "environment",
                   "background", "lighting", "emotion_visual")}
        for a, b in (("subject", "mood"), ("subject", "detail_zh"),
                     ("mood", "detail_zh")):
            ta, tb = fields.get(a, ""), fields.get(b, "")
            if not ta or not tb:
                continue
            bold_a = bool(STYLE_BOLD.search(ta))
            thin_a = bool(STYLE_THIN.search(ta))
            bold_b = bool(STYLE_BOLD.search(tb))
            thin_b = bool(STYLE_THIN.search(tb))
            if (bold_a and thin_b) or (thin_a and bold_b):
                issues.append({
                    "level": "FAIL", "kind": "intra_cell_style_conflict",
                    "where": f"幕{si}格{pi}",
                    "msg": f"**同格自相矛盾**：{a} 与 {b} 对线条粗细说法相反"
                           f"（一个要粗重、一个要细线/禁厚重黑）",
                })
            # 中文侧同样检查
            zb, zt = bool(ZH_BOLD.search(zh_style_clause(tb))), \
                     bool(ZH_THIN.search(zh_style_clause(tb)))
            if (bold_a and zt) or (thin_a and zb):
                issues.append({
                    "level": "FAIL", "kind": "zh_en_style_mismatch",
                    "where": f"幕{si}格{pi}",
                    "msg": f"**中英不一致**：英文 {a} 与中文 {b} 对线条粗细说法相反"
                           f" → 用户审提示词看到的是中文，模型读的是英文",
                })
    return issues


def check_shot_diversity(entries: list[dict]) -> list[dict]:
    """R3 · 景别不能单一（分镜感）"""
    issues = []
    kinds: list[str] = []
    for _, _, p in _panels(entries):
        s = str(p.get("shot") or "").lower()
        k = next((x for x in SHOT_KINDS if x in s), "")
        kinds.append(k or s[:18])
    if not kinds:
        return issues
    from collections import Counter
    top, cnt = Counter(kinds).most_common(1)[0]
    ratio = cnt / len(kinds)
    if ratio > 0.5:
        issues.append({
            "level": "WARN", "kind": "shot_monotonous",
            "where": "全片",
            "msg": f"景别单一：{cnt}/{len(kinds)} 格都是「{top}」"
                   f"（{ratio:.0%}）→ 没有分镜节奏"
                   f" → 建议混入特写(close)/全景(wide)/俯视(high angle)",
        })
    return issues


def check_object_realism(entries: list[dict]) -> list[dict]:
    """R4 · 物件主体格要有材质/细节词（物件画成符号 = 不真实）"""
    issues = []
    for si, pi, p in _panels(entries):
        env = str(p.get("environment") or "")
        sub = str(p.get("subject") or "")
        blob = env + " " + sub
        n = len(set(m.group(0).lower() for m in REALISM_WORDS.finditer(blob)))
        # 示意图类（无实体物件）不苛求
        flat = re.search(r"diagram|schematic|chart|infographic", blob, re.I)
        if flat:
            continue
        if n == 0:
            issues.append({
                "level": "WARN", "kind": "no_realism_words",
                "where": f"幕{si}格{pi}",
                "msg": "物件没有任何材质/纹理/结构词"
                       "（grain/woven/glossy/seam…）→ 会画成符号而不是真实物件",
            })
    return issues


def check_zh_en_alignment(entries: list[dict]) -> list[dict]:
    """R5 · detail_zh 必须覆盖实际送进 prompt 的关键属性（中英不能各说各话）"""
    issues = []
    for si, pi, p in _panels(entries):
        dz = str(p.get("detail_zh") or "").strip()
        if not dz:
            issues.append({
                "level": "WARN", "kind": "detail_zh_empty",
                "where": f"幕{si}格{pi}",
                "msg": "detail_zh 为空 → 用户审提示词时看不到细节写没写",
            })
            continue
        # 中文写了线条粗细，但英文 prompt 里必须同向
        _zc = zh_style_clause(dz)
        zh_bold = bool(ZH_BOLD.search(_zc))
        zh_thin = bool(ZH_THIN.search(_zc))
        en = " ".join(str(p.get(k) or "") for k in
                      ("subject", "mood", "action", "environment",
                       "background", "lighting"))
        en_bold = bool(STYLE_BOLD.search(en))
        en_thin = bool(STYLE_THIN.search(en))
        if zh_bold and en_thin and not en_bold:
            issues.append({
                "level": "FAIL", "kind": "zh_en_divergent",
                "where": f"幕{si}格{pi}",
                "msg": "**detail_zh 说「粗重墨线」，但送进模型的英文里是「thin / "
                       "no heavy solid black」→ 模型只会按英文画",
            })
    return issues


def run_all(entries: list[dict]) -> list[dict]:
    issues: list[dict] = []
    for fn in (check_mood_no_style, check_intra_cell_conflict,
               check_shot_diversity, check_object_realism,
               check_zh_en_alignment):
        issues += fn(entries)
    return issues


def load_entries(work: Path) -> list[dict]:
    p = work / "prompts.source.json"
    if not p.exists():
        raise FileNotFoundError(f"找不到 {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("entries", data)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="提示词完整性体检")
    ap.add_argument("--work", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    work = Path(args.work).expanduser().resolve()
    entries = load_entries(work)
    issues = run_all(entries)
    if args.json:
        print(json.dumps(issues, ensure_ascii=False, indent=1))
    else:
        if not issues:
            print("✅ 提示词完整性全过")
        for it in issues:
            icon = "❌" if it["level"] == "FAIL" else "⚠️ "
            print(f"  {icon} [{it['kind']}] {it['where']} — {it['msg']}")
        n_fail = sum(1 for i in issues if i["level"] == "FAIL")
        print(f"\n共 {len(issues)} 项（FAIL {n_fail} / WARN {len(issues)-n_fail}）")
    return 1 if any(i["level"] == "FAIL" for i in issues) else 0


if __name__ == "__main__":
    raise SystemExit(main())
