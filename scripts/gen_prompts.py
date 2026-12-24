#!/usr/bin/env python3
"""
whiteboard-video — 文案 → 出图提示词生成（脚本化，不用 AI 现场拍脑袋）

**为什么要有这个脚本**：原来的流程是「agent 读完文案，手写 prompts.txt」。
问题有三个：
  1. 手写 = 每次理解都不同，复现不了
  2. 手写容易写成泛化描述（"a cat"、"a question mark"），画面跟文案语义脱钩
     —— 实测成片里「以为缺流量」配的是猫，完全对不上
  3. 没有校验，画面和文案不匹配也没人拦得住

**这个脚本做什么**：把每句文案解读成结构化的画面描述
（关键动作 + 姿态朝向 + 主体 + 元素 + 构图），再拼上强制视觉规范出图。
输出 `prompts.txt`（每行一幕）+ `prompts.json`（带分析结果，供复核）。

═══════════════════════════════════════════════════════════════
⚠️ **谁来做语义解读：AGENT（hermes-agent），不是 LLM API**
═══════════════════════════════════════════════════════════════
2026-10-27 用户明确要求：「提示词需要你 hermes-agent 来生成，
不是走付费 LLM」。

分工：
  · **AGENT（判断/创作）** —— 读文案 → 决定每幕画什么、什么姿态、
    什么构图 → 写成 `prompts.source.json`
  · **本脚本（格式把关）** —— 校验 agent 写的内容是否合规
    （姿态一致、长度、禁用词）→ 拼成出图 prompt

所以**主用法是 `--from-json`**：
  1. agent 写 `work/prompts.source.json`（格式见 `templates/prompts.source.json`）
  2. `python scripts/gen_prompts.py --from-json <file> --out prompts.txt`
  3. 校验不过 → 脚本报错并指出具体问题 → agent 改 → 重跑

保留 LLM 模式只是**兜底**（agent 赶时间时用），不是首选。

用法：
  # ⭐ 主用法：agent 写 JSON，脚本校验 + 拼装
  python scripts/gen_prompts.py --from-json work/prompts.source.json \\
      --out work/demo/prompts.txt
  # 兜底：走 LLM 自动生成
  python scripts/gen_prompts.py --text-file script.txt --out work/demo/prompts.txt
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

# 🔴 2026-12-22 修：SKILL_DIR 之前**没定义** ⇒ prompt_integrity 那一段
#    永远 except 掉 ⇒ 「提示词完整性体检」这个闸门形同虚设（I0）。
#    症状：跑 gen_prompts.py 必现 "[warn] prompt_integrity 未跑起来:
#    name 'SKILL_DIR' is not defined"。
_SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = _SCRIPT_DIR.parent
sys.path.insert(0, str(_SCRIPT_DIR))
import wb_config  # noqa: E402

# ── token-plan LLM 配置 ──
TOKEN_PLAN_HOST = "https://token-plan.cn-beijing.maas.aliyuncs.com"
DEFAULT_LLM = "qwen3.6-flash"
# 便宜优先；不够强再往上升。
# 全部在 token-plan 套餐内（实测 models 接口能列出来），
# 不额外按次计费。最后一个 qwen3.8-max 是兜底。
MODEL_FALLBACKS = ["qwen3.6-flash", "qwen3.7-plus", "qwen3.8-flash",
                   "qwen3.7-max", "qwen3.8-max"]

# ── 出图提示词的构造规则（喂给 LLM 当规格）──
#
# 关键：**要隐喻意象，不要字面翻译**。
# 「以为自己缺流量」画的不是「流量表」，而是一个被漏斗挡住的人。
# 直接翻译文案会得到一堆文字（渲染器认不出文字 = 崩），
# 太泛化又会跟文案脱钩。

PROMPT_SPEC = """\
You are a visual director for a whiteboard hand-drawn explainer video.

For EACH narration sentence, design ONE simple line-art scene that visually
conveys the sentence's MEANING (not its literal words).

RULES:
1. NEVER depict the sentence literally. Convert it into a concrete visual
   metaphor or a simple diagram-like scene.
2. The image must contain a clear, single focal subject that a viewer would
   instantly connect with the sentence's meaning.
3. Describe 1-3 CONCRETE OBJECTS plus ONE action or relationship. More
   elements = better information density, but stay readable.
4. Use simple geometric/recognizable objects (a funnel, a door, a staircase,
   a net, a clock, a stack of boxes, a magnifying glass, a broken chain...).
5. NO words, NO letters, NO numbers, NO signs, NO screens showing text.
6. The scene must be understandable as a single glance, in a 9:16 vertical
   frame, as pure ink lines.

POSE AND ORIENTATION (this decides whether the picture actually means
what the sentence means - get it right):
13. Each sentence has ONE key action or state. Name it in Chinese as
    `key_action`, using a word that appears VERBATIM in that sentence
    (e.g. 立 / 站 / 靠 / 推 / 转 / 重复). Never invent a word that is not
    in the sentence.
14. Describe that action's POSE AND ORIENTATION in English in `posture`.
    Say how the body/object is positioned AND which way it points:
    - 立/站  -> standing upright, vertical, planted firmly on its feet
    - 躺     -> lying flat, horizontal, reclined on the ground
    - 靠     -> leaning against, resting against something for support
    - 倒     -> fallen over, collapsed, toppled sideways
    - 转/自转 -> rotating, spinning, turning by itself
    - 重复   -> the same object going round again in a loop
15. `posture` MUST contain the concrete English pose words above.
    If the sentence says 立, the picture must show something UPRIGHT and
    VERTICAL - never leaning, never tilted, never lying down.
    If the sentence says 躺, it must be HORIZONTAL and FLAT.
    The pose is the single most important thing in the picture.
16. `subject` must be consistent with `posture`: it describes the same
    objects AND the same orientation stated in `posture`.

COMPOSITION (important - the video frame is a TALL vertical 9:16 phone screen):
7. The subject must be drawn LARGE, filling most of the vertical frame.
   Imagine the drawing occupies the middle 70% of the frame height.
   Do NOT draw a small object floating in a huge empty field.
8. If the subject is naturally wide and flat (a bicycle, a table, a car),
   add a supporting vertical element so the composition fills the tall frame
   (e.g. a bicycle shown in a tall narrow view, or viewed from a low angle
   with tall background elements like a lamp post or a doorway).
9. Keep the subject in the vertical middle of the frame. Small margin of
   empty paper above and below only.

PANEL COMPOSITION (only when the output has multiple panels per sentence):
10. Each panel is ONE small drawing placed in its own cell of a grid.
    The panel's own frame is roughly SQUARE, not a tall sliver.
    Draw the subject to FILL that square cell - the drawing should touch
    near the edges of its cell, with only a small margin.
    Do NOT draw a thin vertical strip, a narrow column, or a tiny object
    with huge empty space around it.
11. Prefer a compact, self-contained composition for each panel:
    a recognizable object or a small group of objects seen clearly,
    filling the square. Avoid repeated tiny items in a long vertical
    sequence (that renders as a sparse column of marks).
12. The three panels of one sentence must be visually DISTINCT and each
    readable on its own.

OUTPUT FORMAT - return ONLY a JSON array, no prose, no markdown fence:
[
  {"sentence_index": 0,
   "key_action": "<the ONE key Chinese action word, copied from the sentence>",
   "posture": "<English pose AND orientation of that action, <=15 words>",
   "subject": "<the concrete visual metaphor in <=12 words>",
   "elements": ["<element 1>", "<element 2>", "<element 3>"],
   "composition": "<how to fill a tall vertical frame with this subject, <=15 words>",
   "intent": "<why this visual matches the sentence, in Chinese, <=20 chars>"},
  ...
]

Return exactly ONE entry per input sentence, in the same order.
"""

FEWSHOT = """\
Input sentences:
1. 做安利这行，最大的误区就是以为自己缺流量。
2. 其实你缺的是一套能重复跑的内容系统。

Output:
[
  {"sentence_index": 0,
   "key_action": "缺",
   "posture": "the person standing upright with arms open, waiting, while arrows pour past",
   "subject": "a person standing behind a wall of incoming arrows, all arrows blocked by a narrow gap",
   "elements": ["a person standing", "many arrows hitting a wall", "one narrow gap"],
   "composition": "tall narrow frame, arrows filling it from top to bottom, person small at the base",
   "intent": "流量来了却漏掉"},
  {"sentence_index": 1,
   "key_action": "重复",
   "posture": "the same box going round again in a closed loop, the belt turning continuously",
   "subject": "a conveyor belt loop carrying the same box repeatedly from a machine back to itself",
   "elements": ["a looping conveyor belt", "one machine", "the same box repeating"],
   "composition": "tall vertical loop of belt seen from the side, machine at the top, belt descending",
   "intent": "可重复跑的系统"}
]
"""


def _read_env_file(path: Path) -> dict:
    """兼容别名：读 .env 文件。"""
    return wb_config._read_env_file(path)


def _profile_env_paths() -> list[Path]:
    """兼容别名：可选 .env 路径（由 WHITEBOARD_ENV_FILE 指定）。"""
    p = os.environ.get("WHITEBOARD_ENV_FILE", "").strip()
    return [Path(p).expanduser()] if p else []


# ── LLM 分析的付费端点配置 ──
#
# 语义分析 / 画面审核 / 元信息生成全部走付费 DashScope（OpenAI 兼容），
# token-plan 的额度只留给出图。统一由 wb_config.py 读取：
#   1. WHITEBOARD_LLM_API_KEY / WHITEBOARD_LLM_BASE_URL（显式环境变量）
#   2. config.json 的 llm 段
#   3. config.json 的 tts.api_key（同为付费 DashScope key）
#   4. 可选 WHITEBOARD_ENV_FILE 指向的 .env

DEFAULT_LLM_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
_CONFIG_PATH = wb_config.config_path()


def _config_llm() -> dict:
    raw = wb_config.load_raw()
    sec = raw.get("llm") if isinstance(raw.get("llm"), dict) else {}
    return sec if isinstance(sec, dict) else {}


def get_llm_key() -> str:
    """LLM 分析用的 key —— **付费 DashScope key**（不是 token-plan）。"""
    k = os.environ.get("WHITEBOARD_LLM_API_KEY", "").strip()
    if k:
        return k
    k = str(_config_llm().get("api_key", "") or "").strip()
    if k:
        return k
    k = wb_config.tts_config()["api_key"]
    if k:
        return k
    raise SystemExit(
        "[err] 找不到付费 LLM 的 key（WHITEBOARD_LLM_API_KEY / "
        f"{wb_config.config_path()} 的 llm.api_key 或 tts.api_key）"
    )


def get_llm_base_url() -> str:
    """LLM 端点 —— 付费 DashScope（OpenAI 兼容）。"""
    b = os.environ.get("WHITEBOARD_LLM_BASE_URL", "").strip()
    if not b:
        b = str(_config_llm().get("base_url", "") or "").strip()
    if not b:
        b = DEFAULT_LLM_BASE
    b = b.rstrip("/")
    if "token-plan" in b:
        raise SystemExit(
            f"[err] LLM 分析端点指向了 token-plan：{b}\n"
            "     出图网关额度只留给出图。\n"
            "     请把付费端点配到 WHITEBOARD_LLM_BASE_URL，\n"
            f"     或写进 {wb_config.config_path()} 的 llm.base_url。")
    return b


def get_token_plan_key() -> str:
    """token-plan 网关 key（**仅出图用**）。"""
    return wb_config.get_image_key()


def get_base_url() -> str:
    """token-plan host（**仅出图用**）。"""
    return wb_config.get_image_base()


def call_llm(model: str, user_content: str, max_tokens: int = 2000,
              temperature: float = 0.6, retries: int = 3,
              system_prompt: str | None = None) -> str:
    """
    调 LLM（付费 maas，OpenAI 兼容端点）。返回文本。

    system_prompt=None 时用默认的 PROMPT_SPEC（出图提示词规格）。
    """
    import requests

    url = f"{get_llm_base_url()}/chat/completions"
    headers = {
        "Authorization": f"Bearer {get_llm_key()}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt or PROMPT_SPEC},
            {"role": "user", "content": user_content},
        ],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    last = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=180)
            if r.status_code != 200:
                last = f"HTTP {r.status_code}: {r.text[:200]}"
                if r.status_code < 500:
                    break
                time.sleep(2 * attempt)
                continue
            data = r.json()
            return (data["choices"][0]["message"].get("content") or "")
        except Exception as e:  # noqa: BLE001
            last = str(e)
            time.sleep(2 * attempt)
    raise RuntimeError(f"LLM 调用失败: {last}")


def parse_json_array(text: str) -> list[dict]:
    """
    从 LLM 回复里抠出 JSON 数组。

    LLM 经常包 markdown fence 或加前言，这里容错处理。
    抠不出来就抛错——**不要静默降级**，
    静默降级正是「AI 出幻觉却没人发现」的根源。
    """
    s = text.strip()
    # 去掉 ```json ... ``` 围栏
    m = re.search(r"```(?:json)?\s*(.*?)\s*```", s, re.S)
    if m:
        s = m.group(1).strip()
    # 直接找最外层 [...]
    start = s.find("[")
    end = s.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"LLM 回复里没有 JSON 数组: {text[:300]}")
    try:
        data = json.loads(s[start:end + 1])
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON 解析失败: {e}; 原文: {text[:300]}") from e
    if not isinstance(data, list):
        raise ValueError(f"期望数组，实际是 {type(data).__name__}")
    return data


FEWSHOT_PANELS = """\
Input sentences:
1. 配合是一起把事干成，依赖是把自己的日子押在别人身上。

Output:
[
  {"sentence_index": 0,
   "panels": [
     {"subject": "two people pushing the same heavy cart together from opposite sides",
      "elements": ["two people", "one shared cart", "both pushing"],
      "composition": "single panel, two figures leaning in from both sides",
      "intent": "配合是并肩"},
     {"subject": "one person standing on a pile of their own belongings while another figure holds the rope",
      "elements": ["a person standing on stacked boxes", "another person holding a rope"],
      "composition": "single panel, vertical stack of boxes with a figure on top",
      "intent": "依赖是押上自己"}
   ],
   "intent": "对比配合与依赖"}
]
"""


# ════════════════════════════════════════════════════════════════
# schema v2 —— 视觉槽位 schema（2026-10-28）
# ════════════════════════════════════════════════════════════════
# 病根：agent 自由写一整段提示词时，会把**抽象叙事**（情绪、关系、因果）
# 原样塞进去，而生图模型只认「主体+动作+场景+镜头」这种具象描述 → 跑偏。
# 解法：强制逐槽位填写，抽象词不许进画面槽位。
#
# 必填槽位（缺一不可）：
V2_REQUIRED = (
    "subject",       # 主体：谁/什么，几个
    "action",        # 可见动作：正在做什么
    "posture",       # 身体姿态：可画的具体状态
    "relationship",  # 关系：用可见动作表达
    "environment",   # 场景环境
    "shot",          # 镜头
    "emotion_visual",  # 情绪的视觉表达（姿态/光影暗示）
    "intent",        # 为什么对得上（对应原文哪一句）
    "mood",          # 画面整体氛围（参考方案补充）
    "why",           # 画面决策理由（一句话，人看的，便于复盘）
)
# 可选但强烈建议
V2_OPTIONAL = ("must_include", "must_not_include")

# ⚠️ 抽象词黑名单 —— 这些**不能**出现在画面槽位里。
#    出现就说明 agent 没把抽象叙事翻译成可画的东西。
#    （intent 是中文说明，允许出现）
ABSTRACT_WORDS = (
    "努力", "奋斗", "缘分", "焦虑", "压力", "迷茫", "痛苦", "幸福", "感动",
    "信任", "责任", "成长", "价值", "意义", "状态", "氛围", "感觉", "情绪",
    "思路", "逻辑", "能力", "资源", "渠道", "模式", "方法", "策略", "方向",
    "机会", "瓶颈", "效率", "意识", "心态", "精神", "品质", "力量", "能量",
    "自信", "坚定", "稳定", "轻松", "简单", "复杂", "重要", "关键", "核心",
    "状态", "趋势", "问题", "需求", "目标", "任务", "计划", "结果",
)

# ⚠️⚠️ **比喻字面化陷阱**（参考方案，最重要的一条）
#
# 「打鸡血」「主心骨」「挑起来」「盘子做大」——这些是**比喻**，
# 画成字面物（针管 / 脊椎骨 / 扁担 / 盘子）就是**画错了意思**。
#
# 规则：文案里出现某个比喻词 → 画面槽位里**禁止**出现对应的字面物。
# 反过来，如果画面必须画那个字面物，就说明 agent 读的是字面而不是比喻。
#
# ⚠️ 实测教训：我曾把「主心骨要立住」画成「人物靠着斜躺石板」，
#   语义完全跑偏 —— 就是没有这条规则。
METAPHOR_TRAPS: dict[str, tuple[str, ...]] = {
    "打鸡血": ("needle", "syringe", "injection", "vaccine shot",
               "shot of adrenaline", "ampoule"),
    "鸡血": ("needle", "syringe", "injection", "ampoule"),
    "主心骨": ("spine", "vertebra", "vertebrae", "vertebrae visible",
               "skeleton", "backbone bone", "rib cage", "skull"),
    "骨头": ("bone", "skeleton", "skull", "rib cage"),
    "挑起来": ("carrying pole", "shoulder pole", "bamboo pole",
               "pole across the shoulder", "carrying pole on shoulders"),
    "扁担": ("carrying pole", "shoulder pole", "bamboo pole"),
    "盘子做大": ("plate", "dish", "platter", "tray", "serving tray"),
    "盘子": ("plate", "dish", "platter", "serving tray"),
    "拉车": ("pulling a cart", "cart with wheels", "handcart"),
    "打气": ("inflating a balloon", "air pump", "bicycle pump"),
    "上发条": ("winding a clock", "clockwork key", "wind-up key"),
    "开挂": ("game interface", "level up screen", "power up button"),
    "躺平": ("lying flat on the ground", "lying face down"),
    "杀鸡取卵": ("chicken", "hen", "egg"),
    "拔苗助长": ("pulling a seedling", "sprout being pulled"),
    # ── 2026-10-28 宝妈轻创业文案实测补充 ──
    "商学院": ("business school", "classroom", "lecture hall", "graduation cap",
               "university building", "textbook", "blackboard lecture"),
    "实战商学院": ("business school", "classroom", "lecture hall",
                   "graduation cap", "university building", "textbook"),
    "复利": ("compound interest formula", "interest rate chart", "calculator",
             "mathematical formula", "exponential graph", "equation"),
    "管道收入": ("pipe", "pipeline", "pipeline diagram", "duct", "conduit"),
    "赛道": ("running track", "race track", "lane markings", "racetrack"),
    "名片": ("business card", "name card", "calling card", "contact card"),
    "内耗": ("burning fuse", "draining battery", "leaking energy"),
    "沉淀": ("sediment", "silt layers", "settling mud"),
    "门槛": ("door threshold", "stone step barrier", "gate"),
    "底气": ("airbag", "inflatable cushion"),
    "打磨": ("polishing stone", "grinding wheel", "sandpaper"),
    "复利被动收入": ("compound interest formula", "calculator", "pipe"),
    "轻创业": ("lightweight startup", "tiny seedling business"),
}


# ⚠️ 英文抽象词黑名单 —— 槽位是英文的，光拦中文不够。
#    分类：心理状态 / 价值意义 / 结果评价 / 抽象体系 / 氛围感觉。
#    全部是「画不出来」的词 —— 必须翻译成姿态/动作/光影。
ABSTRACT_WORDS_EN = (
    # 心理状态
    "anxiety", "stress", "pressure", "fear", "hope", "desperation", "worry",
    "frustration", "confidence", "belief", "faith", "trust", "motivation",
    "passion", "doubt", "uncertainty", "confusion", "loneliness", "pride",
    "shame", "guilt", "determination", "courage", "resilience",
    # 价值 / 意义
    # 🔴 2026-12-11：去掉 "value" —— "the dial value"（秤上的刻度值）是**看得见的**。
    "meaning", "purpose", "significance", "importance", "essence",
    "spirit", "soul",
    # 结果 / 评价
    "success", "failure", "victory", "defeat", "achievement", "excellence",
    "growth", "progress", "improvement", "efficiency", "productivity",
    "effectiveness", "benefit", "advantage", "potential", "opportunity",
    "quality", "capability",
    # 抽象体系
    "strategy", "roadmap", "framework", "mechanism", "philosophy", "ideology",
    "concept", "principle", "theory", "mindset", "discipline", "routine",
    "workflow", "methodology",
    # 氛围 / 感觉
    "atmosphere", "vibe", "mood", "feeling", "ambiance", "tension", "harmony",
    # 🔴 2026-12-11：去掉 "energy" —— "a low energy bar"（能量条）是**看得见的**。
    "ambition", "gratitude",
)



# ── 否定语境识别（通用）──────────────────────────────────────────
# 🔴 2026-12-11：禁用词检查原先是纯子串匹配，把**否定表述**也当成违规：
#   "the pages carry plain ruled lines with no writing or letters anywhere"
#   → 报 "subject 出现禁用词 'letters' / 'writing'"（误报）
# ⇒ 词前面有否定词时不算违规。
_NEG_CUES = (
    "no", "not", "never", "without", "absent", "free of", "devoid of",
    "excluding", "avoid", "avoiding", "nothing", "none", "cannot",
    "can't", "without any", "zero",
)


def _has_negation_before(text: str, word: str, window: int = 48) -> bool:
    """词 word 的每次出现，前面 window 字符内若有否定词 → 视为否定语境。"""
    for m in re.finditer(r"\b" + re.escape(word) + r"\b", text, re.I):
        left = text[max(0, m.start() - window):m.start()]
        if re.search(r"\b(" + "|".join(_NEG_CUES) + r")\b", left, re.I):
            return True
    return False


def _banned_hits(text: str, banned) -> list[str]:
    """返回 text 里真正违规的禁用词（排除否定语境）。"""
    out = []
    low = text.lower()
    for b in banned:
        if b not in low:
            continue
        if _has_negation_before(low, b):
            continue
        out.append(b)
    return out


# 🔴 2026-12-11：_PICT_KEY 提到**模块级** —— 原来定义在函数内，
#   别的模块（build_merged_prompt 的总预算守卫）用不到它。
_PICT_KEY = ("meat", "slab", "plate", "glass", "water", "thin", "thinner",
                 "slim", "dashed", "red", "scale", "dial", "needle", "arrow",
                 "bubble", "speech", "man", "woman", "adult", "person", "floor",
                 "bed", "wall", "tile", "window", "table", "chair", "curtain",
                 "foreground", "beside", "behind", "standing", "sitting",
                 "holding", "wearing", "looking", "kitchen", "bathroom", "bedroom",
                 "living", "carpet", "cup", "bottle", "bag", "step",
                 # 🔴 2026-12-09 用户（强调两次）：格3 内部必须是横向构图
                 "horizontal", "landscape", "wide", "across", "left", "right",
                 "spread", "full width", "beside",
                 # 🔴 2026-12-09 用户：格2 箭头必须是逆时针单向、从大数到小数
                 "o'clock", "anticlockwise", "ANTICLOCKWISE", "arrowhead",
                 "numeral", "numerals", "tick", "marks", "ten", "seven",
                 # 🔴 2026-12-09 用户：格2 箭头必须逆时针单向、从大数到小数
                 "arc", "arc arrow", "78", "65", "one arrowhead", "black needle",
                 "red needle", "dial face",
                 # 🔴 2026-12-11 扩充：通用视觉元素词 ——
                 #   原词表没覆盖 profile/picture/frame/avatar/silhouette
                 #   ⇒ 「two round profile picture frames」整句得分 0 被丢
                 #   ⇒ 「不减十斤不换头像」的画面凭空消失（用户反馈）。
                 "profile", "picture", "frame", "avatar", "icon", "bust",
                 "silhouette", "circle", "banner", "badge", "sticker",
                 "thumbnail", "photo", "notebook", "ledger", "book", "page",
                 "porridge", "bowl", "dish", "blanket", "rug", "mug", "glasses",
                 "armrest", "wheelchair", "ruled", "cross", "swapped",
                 "colourful", "grey", "dull", "bright", "sitting", "holding")


def _v2_abstract_hits_en(text: str) -> list[str]:
    """找出英文抽象词（按词根匹配，忽略大小写）。"""
    low = text.lower()
    hits = []
    for w in ABSTRACT_WORDS_EN:
        if w in low:
            hits.append(w)
    return hits


# 通用环境白名单 —— 这些不用在文案里出现（否则每句都得写「空地」）
ENV_WHITELIST = (
    "empty", "plain", "ground", "floor", "background", "sky", "room", "wall",
    "space", "surface", "air", "nothing", "bare", "simple", "clear",
    "path", "road", "field", "outdoors", "outside", "horizon",
    # ── 功能词/泛称：不是「环境元素」，查它们只会误报 ──
    "with", "and", "around", "other", "others", "object", "objects",
    "wide", "narrow", "the", "a", "an", "of", "in", "on", "at", "to",
    "from", "by", "its", "it", "that", "this", "these", "those",
    "none", "no", "not", "very", "quite", "only", "just", "some",
    "无", "没有", "其他", "周围", "旁边",
    "空", "地面", "背景", "白", "无", "空旷", "空地", "路上", "户外",
)

# 镜头白名单
V2_SHOTS = ("close", "medium", "wide", "full", "extreme")
V2_ANGLES = ("eye level", "high angle", "low angle", "top view", "bird's eye")


def _v2_abstract_hits(text: str) -> list[str]:
    """找出文本里的抽象词（中文 + 英文）。"""
    return [w for w in ABSTRACT_WORDS if w in text] + _v2_abstract_hits_en(text)


# ⚠️ 「画蛇添足道具」黑名单 —— 这些是文案没提、但模型很爱加的东西。
#    只查 environment 槽位（主体物件 steps/pillar/cart/gear 是文案的
#    **必要视觉化**，不算脑补；比如「三道坎」必须画成台阶或障碍）。
#    「咖啡机/电脑/加班灯」这类才是真的加戏。
# 🔴 2026-12-11 复盘修正：**黑名单必须分级**。
#
#   原版把「桌面/椅子/手机/台灯/床/本子/笔/杯子」也当加戏道具 → FAIL。
#   ⇒ 结果：任何想写出「真实场景」的 environment 都会被拦，
#      最后只剩 "plain cream paper background" —— **画面完全没有场景**。
#      （这与用户诉求「要场景、物品要真实」直接冲突。）
#
#   规则意图本来是：**别加有叙事含义的道具**（咖啡机暗示加班生活、
#   投影仪暗示讲课场景），不是「不许写生活场景」。
#
#   ⇒ 改成两级：
#     STRICT —— 真加戏（暗示某种生活方式/场合）→ FAIL
#     SCENE  —— 场景基底物件（放哪都能看见）→ 只提示，不阻断
PROPS_BLACKLIST_STRICT = (
    "coffee machine", "espresso machine", "potted fern",
    "vase", "laptop bag", "sticky note", "whiteboard",
    "projector", "咖啡", "咖啡机", "花瓶", "投影仪",
    "白板", "便利贴",
)

PROPS_BLACKLIST_SCENE = (
    "laptop", "computer", "monitor", "screen", "desk", "mug",
    "phone", "smartphone", "cellphone", "clock", "calendar", "notebook",
    "pen", "pencil", "book", "papers", "document", "folder", "chair",
    "sofa", "couch", "bed", "tv", "remote", "keyboard", "mouse", "cup",
    "bottle", "bag", "backpack", "briefcase", "car", "bus", "bike",
    "lamp", "coffee", "water bottle", "bottle", "plant pot", "盆栽", "电脑", "笔记本", "手机", "屏幕", "桌子", "杯子", "时钟",
    "日历", "文件夹", "键盘", "鼠标", "椅子", "沙发", "床", "台灯",
)

PROPS_BLACKLIST = PROPS_BLACKLIST_STRICT + PROPS_BLACKLIST_SCENE


def _v2_env_leaks_strict(env: str, source_text: str) -> list[str]:
    """真加戏道具（FAIL）"""
    return _env_leaks_by(env, source_text, PROPS_BLACKLIST_STRICT)


def _v2_env_leaks_scene(env: str, source_text: str) -> list[str]:
    """场景基底物件（只提示，不阻断）"""
    return _env_leaks_by(env, source_text, PROPS_BLACKLIST_SCENE)


def _env_leaks_by(env: str, source_text: str, words) -> list[str]:
    """
    找出 environment 里**文案没提到、且属于「加戏道具」**的元素。

    ⚠️ 2026-10-28 修正：初版是「environment 里任何不在文案里的词都报」，
          结果把「三道坎 → 石头台阶」这种**必要的视觉化**也报成脑补，
          误报率极高（21 格报了 20 个）。
          改成只查 PROPS_BLACKLIST（模型最爱加的道具），
          精准打击真脑补，不误报正常视觉化。
    """
    leaks = []
    low = env.lower()
    src = source_text.lower()
    for w in words:
        # ⚠️ 必须用**词边界**匹配 —— 子串会误报：
        #    "open" 里含 "pen"、"screen" 里含 "reen"…
        if not re.search(r"\b" + re.escape(w) + r"\b", low):
            continue
        if re.search(r"\b" + re.escape(w) + r"\b", src):
            continue
        leaks.append(w)
    return leaks


def validate_panels_v2(entries: list[dict], sentences: list[str],
                       panels_per_scene: int,
                       allow_variable: bool = False) -> list[dict]:
    """
    schema v2 校验（比 v1 严得多）。

    硬拦 7 类问题（见 templates/prompts.source.json 的说明）：
      ① 缺必填槽位
      ② key_action 不在 text 里
      ③ posture 没体现 key_action 的姿态
      ④ must_include 的元素不在 text 里（= 脑补）
      ⑤ 画面槽位里出现抽象词（没翻译成可画的东西）
      ⑥ environment 提到文案里没有的环境
      ⑦ 各 panel 主体雷同
    """
    problems: list[str] = []
    soft_warnings: list[str] = []
    if len(entries) != len(sentences):
        problems.append(f"条数不匹配：给了 {len(entries)}，应有 {len(sentences)}")

    # 🔴 2026-12-11：去掉 "number" —— 负面提示词里已经有 "numbers"；
    #   而正文里的 "a round white numbered dial"（秤的刻度盘）是**图形刻度**，
    #   不是文字数字 ⇒ 留着会误报。
    banned = ("text", "letters", "words", "caption", "typography",
              "writing", "written", "signboard")

    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            problems.append(f"第 {i+1} 条不是对象")
            continue
        text = str(e.get("text", "")).strip()
        panels = e.get("panels")
        n = len(panels) if isinstance(panels, list) else 0
        # ⚠️ allow_variable=True（变格数图）：每幕可以是 1~panels_per_scene 格
        ok = (isinstance(panels, list) and n >= 1
              and (n <= panels_per_scene
                   if allow_variable else n == panels_per_scene))
        if not ok:
            got = n or "无"
            want = (f"1~{panels_per_scene} 个" if allow_variable
                    else f"{panels_per_scene} 个")
            problems.append(
                f"第 {i+1} 条 panels 数量不符：给 {got}，应有 {want}")
            continue

        # ② key_action 必须逐字在 text 里
        ka = str(e.get("key_action", "")).strip()
        if not ka:
            problems.append(f"第 {i+1} 条缺 key_action")
        elif ka not in text:
            problems.append(
                f"第 {i+1} 条 key_action「{ka}」不在文案「{text[:30]}」里")

        subjects = []
        for j, p in enumerate(panels, 1):
            tag = f"第 {i+1} 条 panel{j}"
            if not isinstance(p, dict):
                problems.append(f"{tag} 不是对象")
                continue

            # ① 必填槽位（no_figure 的格可以没有 posture）
            no_fig = bool(p.get("no_figure"))
            for f in V2_REQUIRED:
                if f == "posture" and no_fig:
                    continue
                if not str(p.get(f, "")).strip():
                    problems.append(f"{tag} 缺 {f}")

            subj = str(p.get("subject", "")).strip()
            subjects.append(subj.lower())
            for b in _banned_hits(subj, banned):
                problems.append(f"{tag} subject 出现禁用词 '{b}'")

            # ③ 姿态词典
            #    ⚠️ 一幕 3 格各有不同动作 —— 用 panel 自己的 key_action
            #    （没写就退回 entry 的）。
            pka = str(p.get("key_action", "")).strip() or ka
            problems += _v2_posture_problems(p, pka, tag)
            # ③b 比喻字面化检查（最重要）
            #     用 entry 的 text（本条文案）—— 比喻词通常就在这一句里。
            problems += _v2_metaphor_problems(p, text, tag)

            # ⑤ 抽象词 —— 只查画面槽位（intent 允许抽象）
            # ⚠️ 2026-12-11：去掉 emotion_visual —— 这个槽位的职责就是写情绪
            #   （frustration / puzzlement / determined），查抽象词等于查它的本职。
            for f in ("action", "posture", "relationship", "environment",
                      "subject"):
                hits = _v2_abstract_hits(str(p.get(f, "")))
                if hits:
                    problems.append(
                        f"{tag} {f} 出现抽象词 {'/'.join(hits)} —— "
                        f"必须翻译成看得见的动作/姿态/光影")

            # ④ must_include 必须在文案里（防脑补）
            for mi in (p.get("must_include") or []):
                mi = str(mi).strip()
                if mi and mi not in text:
                    problems.append(
                        f"{tag} must_include「{mi}」不在文案里 —— "
                        f"文案没提到的东西不能画")

            # ⑥ environment 泄漏（分级）
            #    STRICT（真加戏）→ 硬拦；SCENE（场景基底）→ 只提示不阻断
            leaks = _v2_env_leaks_strict(str(p.get("environment", "")), text)
            scene_leaks = _v2_env_leaks_scene(str(p.get("environment", "")), text)
            if leaks:
                problems.append(
                    f"{tag} environment 提到文案里没有的东西："
                    f"{'/'.join(leaks[:4])}")

            if scene_leaks:
                soft_warnings.append(
                    f"{tag} environment 有文案没提的场景基底物件："
                    f"{'/'.join(scene_leaks[:5])} —— 不是加戏（不阻断），"
                    f"确认一下是否与文案场景一致")

            # shot 合法性
            shot = str(p.get("shot", "")).lower()
            # 🔴 2026-12-11：角度词放宽 —— 只认整词 "low angle" 会把
            #   "low three-quarter view from just above floor level"
            #   "straight on front view" 这类**合法**镜头描述判成不规范。
            #   ⇒ 改成「景别词 + 角度线索」都命中即通过。
            _ANGLE_HINT = ("eye level", "high angle", "low angle", "top view",
                           "bird's eye", "eye-level", "looking down",
                           "looking up", "straight on", "front view",
                           "three-quarter", "from above", "from below",
                           "slightly high", "slightly low", "floor level")
            # ⚠️ 2026-12-11：判定放宽为「任一命中即合法」。
            #   原因：老幕的镜头描述（"straight on front view of the standing figure"、
            #   "low three-quarter view from just above floor level"）信息量足够，
            #   只是不严格符合 close/medium/wide × eye level/high angle/low angle 的
            #   乘积格式 ⇒ 旧规则把它们全判成"不规范"，闸门形同虚设。
            _OK = (any(k in shot for k in V2_SHOTS)
                   or any(a in shot for a in V2_ANGLES)
                   or any(h in shot for h in _ANGLE_HINT))
            if shot and not _OK:
                problems.append(
                    f"{tag} shot「{shot}」不规范 —— "
                    f"应该是 close/medium/wide + eye level/high angle/low angle")

        # ⑦ 主体雷同
        if len(set(subjects)) != len(subjects):
            problems.append(f"第 {i+1} 条各 panel 主体雷同（等于只画一幅图）")

    # ── ⑧ 提示词完整性（格内自洽 / 中英一致 / 分镜感 / 物件真实性）
    #    🔴 2026-12-11：51 格里 50 格 subject 与 mood 对线条粗细正面打架，
    #    而没有任何脚本查得出来 —— 出图成了唯一反馈通道 ⇒ 改了无数遍。
    try:
        import sys as _sys
        if str(SKILL_DIR) not in _sys.path:
            _sys.path.insert(0, str(SKILL_DIR))
        from prompt_integrity import run_all as _pi_run
        _pi_issues = _pi_run(entries)
    except Exception as _e:  # noqa: BLE001
        _pi_issues = []
        print(f"[warn] prompt_integrity 未跑起来: {_e}", file=sys.stderr)
    for _it in _pi_issues:
        _lv = _it.get("level", "WARN")
        _mark = "❌" if _lv == "FAIL" else "⚠️ "
        print(f"{_mark} [{_it.get('kind')}] {_it.get('where')} — {_it.get('msg')}",
              file=sys.stderr)
        if _lv == "FAIL":
            problems.append(f"[提示词完整性] {_it.get('where')}: {_it.get('msg')}")

    if soft_warnings:
        print("⚠️  软提示（不阻断）：")
        for w in soft_warnings:
            print(f"   - {w}")
    if problems:
        raise ValueError("schema v2 校验失败:\n  - " + "\n  - ".join(problems))
    return entries


def validate_panels(entries: list[dict], sentences: list[str],
                    panels_per_scene: int) -> list[dict]:
    """
    校验多画面模式的 LLM 输出。

    每幕必须有 panels 数组，长度 == panels_per_scene，
    每个 panel 必须有 subject（且各 panel 主体不能雷同——
    雷同就等于只画了一幅图，违背多画面的目的）。
    """
    problems: list[str] = []
    if len(entries) != len(sentences):
        problems.append(f"条数不匹配：LLM 给 {len(entries)}，应有 {len(sentences)}")
    # 🔴 2026-12-11：去掉 "number" —— 负面提示词里已经有 "numbers"；
    #   而正文里的 "a round white numbered dial"（秤的刻度盘）是**图形刻度**，
    #   不是文字数字 ⇒ 留着会误报。
    banned = ("text", "letters", "words", "caption", "typography",
              "writing", "written", "signboard")
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            problems.append(f"第 {i+1} 条不是对象")
            continue
        panels = e.get("panels")
        # 🔴 2026-12-09 用户：每幕格数可变（1 居中 / 2 上下 / 3 上二下一）
        #    不再要求所有条等长 —— 只要求 1~3 格。
        if not isinstance(panels, list) or not (1 <= len(panels) <= max(3, panels_per_scene)):
            n = len(panels) if isinstance(panels, list) else "无"
            problems.append(
                f"第 {i + 1} 条 panels 数量不符：给 {n}，"
                f"应有 1~{max(3, panels_per_scene)} 之间的任意格数")
            continue
            continue
        subjects = []
        for j, p in enumerate(panels, 1):
            if not isinstance(p, dict):
                problems.append(f"第 {i+1} 条 panel{j} 不是对象")
                continue
            subj = str(p.get("subject", "")).strip()
            if not subj:
                problems.append(f"第 {i+1} 条 panel{j} 缺 subject")
                continue
            subjects.append(subj.lower())
            comp = str(p.get("composition", "")).strip()
            if not comp:
                problems.append(f"第 {i+1} 条 panel{j} 缺 composition")
            low = subj.lower()
            for b in _banned_hits(low, banned):
                problems.append(
                    f"第 {i+1} 条 panel{j} subject 出现禁用词 '{b}': {subj[:50]}")
        # 各 panel 主体雷同 = 白画
        if len(set(subjects)) != len(subjects):
            problems.append(f"第 {i+1} 条各 panel 主体雷同（等于只画一幅图）")
    if problems:
        raise ValueError("多画面输出校验失败:\n  - " + "\n  - ".join(problems))
    return entries


def reverse_check(entries: list[dict], sentences: list[str],
                  prompts: list[list[str]] | None = None) -> list[dict]:
    """
    反向校验（schema v2）：**倒过来问**「这个提示词画出来，对应原文的哪一句？」

    ⚠️ 为什么要有这一步（提的方案 3）：
    正向校验只能查「格式对不对、抽象词有没有」，
    查不出「这一格画的到底是不是这句文案的意思」。
    反向校验把每格的**文案锚点**显式列出来，让 agent（或人）一眼看出
    哪一格跟原文对不上、哪一格在自说自话。

    输出每条：
      scene / panel / text（对应文案） / intent（意图） / anchors（锚点）
      / matched（must_include 里有几个真出现在文案里） / prompt（最终提示词）

    ⚠️ 这是**结构化对照**，不调用任何 LLM（零成本、零延迟）。
    """
    out: list[dict] = []
    flat_prompts: list[str] = []
    if prompts:
        for row in prompts:
            flat_prompts.extend(row)
    idx = 0
    for si, e in enumerate(entries, 1):
        text = str(e.get("text", "")).strip()
        ka = str(e.get("key_action", "")).strip()
        panels = e.get("panels") or []
        for pi, p in enumerate(panels, 1):
            pr = flat_prompts[idx] if idx < len(flat_prompts) else ""
            idx += 1
            mi = [str(x).strip() for x in (p.get("must_include") or [])
                  if str(x).strip()]
            matched = [x for x in mi if x in text]
            out.append({
                "scene": si,
                "panel": pi,
                "text": text,
                "key_action": ka,
                "intent": str(p.get("intent", "")).strip(),
                "anchors": mi,
                "matched": matched,
                "anchor_hit_rate": (len(matched) / len(mi)) if mi else None,
                "prompt": pr,
            })
    return out


def _panels_per_scene(data: list[dict]) -> int:
    """从数据里推断每幕几个 panel（取第一个 entry 的 panels 长度）。"""
    for e in data:
        if isinstance(e, dict):
            ps = e.get("panels")
            if isinstance(ps, list) and ps:
                return len(ps)
    return 1


def _trim_sentences(text: str, max_chars: int, keep_first: bool = True) -> str:
    """按**完整句**截断到 max_chars（不切半句）。
    🔴 2026-12-11：生图模型 prompt 上限 8000 字符（服务端硬边界）。
       格级字段（posture/relationship/environment/lighting/background）常写满
       200-400 字符，三格合计就吃掉 1600+ ⇒ 必须按句收。
       按句截 = 保住完整语义；按字符切会切出半句，反而更糟。
    """
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    sents = [x.strip() for x in re.split(r"(?<=[.!?;])\s+", t) if x.strip()]
    out, used = [], 0
    for i, x in enumerate(sents):
        # 🔴 2026-12-11：**第一句保底**（主体句，丢了核心语义）——
        #   装不下的句子**跳过继续**（而不是 break），
        #   否则会连带丢掉后面所有短句里的关键载体。
        if i == 0 and keep_first:
            out.append(x); used += len(x) + 1
            continue
        if used + len(x) + 1 > max_chars:
            continue
        out.append(x); used += len(x) + 1
    return " ".join(out) if out else t[:max_chars]


def _v2_panel_to_prompt(p: dict) -> str:
    """
    schema v2 槽位 → 一条英文出图提示词。

    ⚠️ 顺序固定（内容 → 姿态 → 关系 → 环境 → 镜头 → 情绪暗示）：
    出图模型先看「画什么」，再看「什么姿态」，最后看「怎么拍」。
    """
    # 🔴 2026-12-11 各字段字符上限（合并模式预算 8000 的分配）
    _CAP = {"subject": 99999, "action": 260, "posture": 150,
            "relationship": 210, "environment": 330, "background": 190,
            "lighting": 240, "emotion_visual": 150, "shot": 90}

    _CAP2 = _CAP   # 🔴 别名（2026-12-11）
    def g(k: str) -> str:
        _t = str(p.get(k, "") or "").strip().rstrip(".")
        # 🔴 2026-12-11：按句收，保证 prompt ≤ 8000（服务端硬边界）
        return _trim_sentences(_t, _CAP.get(k, 99999))

    parts = []
    subj = g("subject")
    act = g("action")
    # 🔴 2026-12-11：action 的第一句可能超长 ⇒ "第一句保底"会把 Subject 撑到 1900+
    act = _trim_sentences(act, _CAP2.get("action", 175), keep_first=False)
    # 🔴 2026-12-09 预算：每格 subject 开头的风格套话（"a bold hand-drawn ink
    #    illustration with heavy near-black outlines ... on cream paper"）在
    #    style 段已经写过一遍，3 格重复 = 510 字符 → 直接去掉。
    subj = _re.sub(
        r"^(a bold hand-drawn ink illustration[^,]*,\s*drawn as a flat sketch on "
        r"cream paper,\s*showing)\s*",
        "", subj, flags=_re.I).strip()
    if subj and act:
        parts.append(f"{subj} {act}")
    elif subj or act:
        parts.append(subj or act)

    posture = g("posture")
    if posture:
        parts.append(f"posture: {posture}")

    rel = g("relationship")
    if rel:
        parts.append(f"relationship between subjects: {rel}")

    env = g("environment")
    if env:
        parts.append(f"setting: {env}")

    shot = g("shot")
    if shot:
        parts.append(f"shot: {shot}")

    emo = g("emotion_visual")
    if emo:
        parts.append(f"emotion shown only through posture and light: {emo}")

    # ⚠️ mood = 画面**整体氛围**（参考方案补充的槽位）。
    #    和 emotion_visual 的区别：
    #      emotion_visual = 单个主体的情绪（怎么用姿态表达）
    #      mood            = 整幅画面的气氛（色调/氛围/空气感）
    mood = g("mood")
    if mood:
        parts.append(f"overall mood of the scene: {mood}")

    # 🔴 2026-12-10 铁律 4.45：构图契约 —— 结构化强制元素共存
    #    根因：散文里写 "dial face fills the upper half of the cell"
    #    → 模型把表盘放大到占半格 → **脚下的秤盘被挤掉** → 人站到地上。
    #    解法：把「必须同时在画面里的元素 + 彼此关系」单列成字段，
    #    由脚本固定插到 Subject 段最前，权重最高且不会被压缩器吃掉。
    #    规范字段名 = `coexistence`；`composition` 仅在带 MUST SHOW TOGETHER
    #    标记时按契约读（v1 的 composition 是「填满竖版」，语义不同）。
    comp = str(p.get("coexistence", "") or "").strip()
    if not comp:
        _legacy = str(p.get("composition", "") or "").strip()
        if "MUST SHOW TOGETHER" in _legacy:
            comp = _legacy
    if comp:
        parts.insert(0, comp)

    # 负向约束也进 prompt（比只写 negative 更稳，双保险）
    no = [str(x).strip().rstrip(".")[:38] for x in (p.get("must_not_include") or [])
          if str(x).strip()]
    if no:
        parts.append("do not include: " + ", ".join(no))

    return "; ".join(x for x in parts if x)


def entries_to_panel_prompts(entries: list[dict],
                             panels_per_scene: int) -> list[list[str]]:
    """
    多画面模式：把每幕的 N 个 panel 拆成 N 条独立的出图 prompt。

    返回 [[幕1的prompt1, 幕1的prompt2, ...], [幕2的...], ...]

    ⚠️ schema v2 的槽位由**脚本**拼装（agent 不写整段提示词），
       这样抽象词没机会混进画面描述 —— 校验阶段已经拦过了。
    """
    out: list[list[str]] = []
    for e in entries:
        row = []
        for p in e.get("panels", []):
            if "action" in p or "emotion_visual" in p:
                row.append(_v2_panel_to_prompt(p))
                continue
            # ── v1 兼容路径 ──
            subj = str(p.get("subject", "")).strip().rstrip(".")
            els = [str(x).strip() for x in (p.get("elements") or [])
                   if str(x).strip()]
            seen, uniq = set(), []
            for x in els:
                if x.lower() not in seen:
                    seen.add(x.lower())
                    uniq.append(x)
            parts = [subj]
            if uniq:
                parts.append(", ".join(uniq))
            comp = str(p.get("composition", "")).strip().rstrip(".")
            if comp:
                parts.append(comp)
            row.append("; ".join(parts))
        out.append(row)
    return out


# ══════════════════════════════════════════════════════════════
# 合并模式：同一幕的 N 条 panel prompt → 1 条「多格布局」prompt
# ══════════════════════════════════════════════════════════════
# ⚠️ 动机：token-plan 按**提交次数**计费，不是按张数。
#    N 张子图分 N 次提交 = N 份额度；合并成 1 次提交 = 1 份额度。
#    12 幕 × 3 格 = 36 次提交 → 合并后只要 12 次，**省 2/3**。
#
# ⚠️ **prompt 结构学自 baoyu-skills**（baoyu-image-cards / baoyu-infographic）：
#    ① 整条 prompt 用 **Markdown 分节**（## Image Specifications / ## Layout /
#       ## Content），不是平铺成一段自然语言
#    ② 每格内容用 **Visual Element: Type / Subject / Treatment** 三要素
#    ③ **Grid 当声明式参数**写（triptych: 1x2 top + 2x1 bottom）
#    ④ 明确 **reading order** + **clear cell boundaries**
#    ⑤ 位置用**格子尺寸比**表达，不是"左上/右上"这种口语
#    —— baoyu 的 dashscope 路径用 wanx-v1 跑过这套结构（有先例），
#       说明「复杂布局 + 结构化 prompt」在 DashScope 系模型上可行。
#
# ⚠️ 代价（必须诚实评估）：
#    ① 每格像素只有原图的 1/5（447×780 vs 1080×1920）→ 细节变粗
#    ② 模型要在一次生成里管 3 个场景 → 历史上实测会"重叠成一团"
#       → 靠「clear cell boundaries + 独立小场景 + 淡分隔线」压住
#    ③ 标注 region 不再由拼贴脚本精确给出 → 要靠格子布局 + 墨迹检测

_CELL_POS = {
    3: ["top-left tall cell", "top-right tall cell",
        "bottom-centre wide cell"],
    2: ["upper full-width cell", "lower full-width cell"],
    # ⚠️ n=1（单图居中）—— 2026-12-01 变格数图新增
    1: ["single centred cell"],
}

# 网格声明（baoyu 的 canvas.grid 思路）
_GRID_SPEC = {
    3: ("triptych", "two 1x2 tall cells side by side across the top row, "
                    "one 2x1 wide cell across the bottom row"),
    2: ("dual-row", "two full-width cells stacked vertically, "
                    "the upper cell above the lower cell"),
    # ⚠️ n=1（单图居中）—— 2026-12-01 变格数图新增
    1: ("single-panel", "one single tall cell filling the whole safe band, "
                        "its illustration centred in the cell"),
}



import re as _re  # noqa: E402


def _slim_sentence(text: str, limit: int = 120) -> str:
    """取首句并截断到 limit 字符 —— prompt 预算压缩用。

    🔴 2026-12-09 用户：「该改的地方查不出来」的真凶之一：
    qwen-image-3.0-pro **最大 4.5k token 输入**，我们的合并 prompt 一度到
    27667 字符 → **服务端截断** → 第3格的 Subject 整段没送到模型，
    模型自由发挥成「晨走步道跑步」+ 自己编中文气泡。
    ⇒ Treatment 每字段只留首句，主体细节留在 Subject。
    """
    t = str(text or "").strip()
    if len(t) <= limit:
        return t
    for sep in (";", ", and ", " so ", ", with "):
        i = t.find(sep)
        if 0 < i <= limit:
            return t[:i].strip()
    return t[:limit].rsplit(" ", 1)[0].strip()


def _panel_to_visual_element(p: dict) -> dict:
    """
    schema v2 的 panel 槽位 → baoyu 式 **Visual Element** 三要素。

    - Type:      画什么类型的元素（这里恒为 illustration）
    - Subject:   主体 + 动作（画面里"是什么"）
    - Treatment: 姿态 / 关系 / 环境 / 镜头 / 情绪 / 氛围（画面里"怎么画"）
    """
    # 🔴 2026-12-11：格级字段字符上限（合并模式 3 格 × 各字段 + style 块
    #   必须塞进 8000 字符的生图模型硬边界）。
    #   ⚠️ subject 免截（核心语义链不能断）；其余字段按句收 + 保首句。
    _CAP2 = {"subject": 99999, "action": 175, "posture": 100,
             "relationship": 130, "environment": 215, "background": 110,
             "lighting": 140, "emotion_visual": 100, "shot": 75,
             "text_zh": 150, "must_not_include": 150}

    _CAP = _CAP2   # 🔴 别名：两个函数共用同一套上限（2026-12-11 修 NameError）
    def g(k: str) -> str:
        _t = str(p.get(k, "") or "").strip().rstrip(".")
        return _trim_sentences(_t, _CAP2.get(k, 99999))

    subj = g("subject")
    act = g("action")
    # 🔴 2026-12-11：action 的第一句可能超长 ⇒ "第一句保底"会把 Subject 撑到 1900+
    act = _trim_sentences(act, _CAP.get("action", 175), keep_first=False)
    # 🔴 2026-12-09 用户：「环境、背景等细节完全没画出来」
    #    根因：environment / lighting 只在 Treatment 段（权重低），
    #    模型在每格只有 1/5 像素时优先画主体，环境被省略。
    #    解法：把 environment + lighting **复制一份到 Subject**（权重最高），
    #    Treatment 里保留不删（结构完整 + 语义审查仍能查到）。
    # 🔴 2026-12-09 用户实测：整段 environment + lighting 复制进 Subject →
    #    Subject 涨到 1000+ 字 → **主体信号被稀释** →
    #    实测第3格直接复用了第2格的画面（浴室+秤），自己的内容没画出来。
    #    正解：Subject 只补**环境首句 + 光源首句**（各 ~60-80 字），
    #    完整 environment / lighting 留在 Treatment（结构完整 + 语义审查查得到）。
    env = g("environment")
    lit = g("lighting")
    env_head = env.split(",")[0].strip() if env else ""
    lit_head = lit.split(",")[0].strip() if lit else ""
    # ⚠️ 三段必须用分隔符隔开 —— 直接空格拼接会让模型把后半段读成新的独立描述
    # 🔴 预算：action 也用「画面元素词优先」压缩（首句截断会丢掉
    #    "ANTICLOCKWISE" 这类关键词 —— 它常在第二句）
    from style_templates import _compress_template_prompt as _ctp2
    _PICT_KEY2 = ("ANTICLOCKWISE", "anticlockwise", "arrow", "arrowhead", "needle", "dial",
                  "scale", "bubble", "speech", "red", "black", "dashed", "outline",
                  "o'clock", "numeral", "numerals", "tick", "marks",
                  "meat", "glass", "water", "plate", "floor", "bed", "wall",
                  "tile", "window", "table", "chair", "curtain", "foreground",
                  "beside", "behind", "standing", "sitting", "holding",
                  "wearing", "looking", "hand", "face", "shadow", "light")
    act = _ctp2(act, 160, _PICT_KEY2, level="clause")
    # 🔴 2026-12-09 预算：subject 按「画面元素词优先」压到 800 字符。
    #    砍的是**解释句**（"so that ... read as the muscle and water that were lost"），
    #    保住的是**画面元素句**（肉/水/虚线/秤/指针/气泡/环境道具）。
    from style_templates import _compress_template_prompt as _ctp
    # 🔴 2026-12-11：min_keep=6 —— 至少保留 6 个子句，
    #   防止「词表没覆盖的关键句」被整句丢掉（宁可超预算也不丢语义）。
    #    min_keep=12：覆盖一格 subject 的全部子句 ⇒ **保证不断链**。
    subj = _ctp(subj, 480, _PICT_KEY, level="clause", min_keep=12)
    # 🔴 2026-12-10 铁律 4.45：构图契约**独立于压缩**。
    #    契约是「哪些元素必须同框」的唯一保障 —— 跟 subject 一起被压就等于没有。
    #    放在 subject **最前**（权重最高），且不参与压缩。
    #    规范字段名 = `coexistence`；`composition` 是 v1 的「填满竖版」语义，
    #    只有带 MUST SHOW TOGETHER 标记时才当契约读（兼容旧稿）。
    _comp = str(p.get("coexistence", "") or "").strip().rstrip(",").strip()
    if not _comp:
        _legacy = str(p.get("composition", "") or "").strip()
        if "MUST SHOW TOGETHER" in _legacy:
            _comp = _legacy.rstrip(",").strip()
    subject = " ".join(
        x for x in ((_comp + " ") if _comp else "",
               subj, act + "." if act else "",
               (f"Environment: {env_head}." if env_head else ""),
               (f"Light: {lit_head}." if lit_head else ""))
        if x)

    treat_parts = []
    for key, label in [
        ("posture", "posture"),
        ("relationship", "relationship between subjects"),
        ("environment", "setting and environment details"),
        # 🔴 2026-12-09 用户 6 要素：背景细节必须单独写出来
        ("background", "background details"),
        # 🔴 2026-12-09 用户：「必须有阴影等光影细节效果的描述提示词」
        ("lighting", "lighting and shadows"),
        # 🔴 2026-12-09 预算：shot / emotion_visual / mood 信息密度低 → 砍掉
        #    （画面细节仍完整保留在 prompts.source.json 里可查）
    ]:
        v = g(key)
        if v:
            # 🔴 预算：每个字段只留首句（完整细节仍在 design 的 prompts.source.json 里可查）
            treat_parts.append(f"{label}: {_slim_sentence(v, 26)}")

    # 🔴 2026-12-09 用户：「画面中需要显示文字的，一律提交中文文字给大模型」
    #    qwen-image 系列对中文渲染好 —— 必须把**原文内容**写进提示词，
    #    否则模型会自己编英文。
    _tx = str(p.get("text_zh", "") or "").strip()
    if _tx:
        treat_parts.append(
            f"text in the image: {_tx} — render these Chinese characters "
            f"accurately and legibly, handwritten style, do NOT translate "
            f"them into English and do NOT invent any other words")

    no = [str(x).strip().rstrip(".") for x in (p.get("must_not_include") or [])
          if str(x).strip()]

    return {
        "Type": "illustration",
        "Subject": subject,
        "Treatment": "; ".join(treat_parts),
        "Do not include": ", ".join(no),
    }


def _layout_body(n: int, grid_desc: str, safe: dict) -> str:
    """**版式说明随格数变化** —— 2026-12-01 变格数图新增。

    ⚠️ 为什么必须分叉：n=1（单图居中）不能提「cells」「grid」
    「每个 cell 装一幅画」—— 模型会真的画一个格子出来。
    n=2 是**上下两幅**（用户明确要求「居中上下2副」），
    不是左右两幅 → 必须写死「one above the other」。
    """
    band = int(safe["content_h_ratio"] * 100)
    top = int(safe["top"] * 100)
    bot = int(safe["bottom"] * 100)
    if n == 1:
        return (
            f"- **ONE single illustration**, centred in the middle of the "
            f"canvas\n"
            f"- **Keep it inside the safe area**: the drawing fills the "
            f"central {band}% band of the canvas. The top {top}% and the "
            f"bottom {bot}% stay as blank paper.\n"
            "- Draw **no frame, no border, no grid, no dividing lines** — "
            "just one standalone illustration on the paper\n"
            "- The illustration is a single complete self-contained scene, "
            "drawn large and centred vertically\n"
            "- Use a vertical composition that fills the tall frame")
    if n == 2:
        return (
            f"- **2 rectangular cells stacked VERTICALLY** — one above the "
            f"other, both spanning the full width of the canvas\n"
            f"- **Keep both inside the safe area**: draw them within the "
            f"central {band}% band of the canvas. The top {top}% and the "
            f"bottom {bot}% stay as blank paper.\n"
            "- Reading order: the UPPER cell first, then the LOWER cell\n"
            "- Clear cell boundary, separated by a narrow empty-paper gap of "
            "about 40 px\n"
            "- Each cell contains exactly ONE complete, self-contained "
            "illustration\n"
            "- Each illustration fills about 75-85% of its own cell height, "
            "centred in it\n"
            "- Both cells use a horizontal composition\n"
            "- No element crosses a cell boundary: nothing overlaps, nothing "
            "touches, nothing is shared between cells")
    return (
        f"- {n} rectangular cells in a fixed grid: {grid_desc}\n"
        f"- **Keep everything inside the safe area**: draw all {n} cells "
        f"within the central {band}% band of the canvas. The top {top}% and "
        f"the bottom {bot}% stay as blank paper.\n"
        "- Reading order: left-to-right across the top row, then the bottom "
        "row\n"
        "- Clear cell boundaries, separated by narrow empty-paper gaps of "
        "about 40 px\n"
        "- Each cell contains exactly ONE complete, self-contained "
        "illustration\n"
        "- Each illustration fills about 75-85% of its own cell height, "
        "centred in it\n"
        "- Top cells use a vertical composition; the wide bottom cell uses a "
        "horizontal composition\n"
        "- No element crosses a cell boundary: nothing overlaps, nothing "
        "touches, nothing is shared between cells")


def build_merged_prompt(panels: list[dict],
                         shared_subject: str = "",
                         max_chars: int = 0) -> str:
    """
    同一幕的 N 个 panel（**结构化槽位**）→ 1 条「一次画 N 格」prompt。

    ⚠️ 吃的是 `prompts.source.json` 里的 panel dict（不是拼好的字符串）——
       因为 baoyu 式三要素需要按槽位拆开，反解字符串不可靠。
    """
    from merged_regions import safe_zone_ratio

    n = len(panels)
    if n == 0:
        return ""
    pos = _CELL_POS.get(n, [f"panel {i+1}" for i in range(n)])
    grid_name, grid_desc = _GRID_SPEC.get(n, (f"{n}-cell grid", "grid"))

    same_char = ""
    # ⚠️ n=1 只有一格 —— 提「同一人物出现在所有格」既废话又误导
    if shared_subject and n > 1:
        same_char = (
            f"- The SAME character appears in all {n} cells: {shared_subject}\n"
            "- Identical face, hair and clothing in every cell\n"
        )
    else:
        # ⚠️ 公共描述提取失败 = 这几格**可能根本不是同一个人**
        #    （实测：某幕第 3 格是「three adult women」，与前两格不同）
        #    → 此时**绝不能**声明 "the SAME character"，否则会误导模型。
        same_char = ""

    # ⚠️ 平台 UI 安全区 —— 竖版短视频播放时上下会被 UI 遮住
    #    （顶部状态栏/切换条 ≈ 11%，底部账号名/文案/音乐条 ≈ 20%）。
    #    模型对**比例**比对像素敏感 → 用百分比说。
    # ⚠️ 底部比顶部遮挡更多（底部 ≈ 20% > 顶部 ≈ 11%）。
    safe = safe_zone_ratio()

    # 🔴 2026-12-09 用户实测：带参考图出图时，模型会把参考图**逐格复刻**
    #    （参考图第3格的医生诊室，被画进了本片第3格）。
    #    negative_prompt 压不住（图像 token 权重更高）→ 必须在正文最前面
    #    声明「参考图只提供画风，不提供内容」。
    ref_note = (
        "\n- **The attached reference image is a STYLE board only**: take its "
        "heavy near-black line weight, warm saturated palette, cream paper tone, "
        "flat colour washes and hatching. Draw ONLY the subject matter written "
        "below; copy nothing else from the reference.\n"
    )
    head = f"""## Image Specifications
{ref_note}
- **Type**: Hand-drawn storyboard sheet
- **Orientation**: Portrait (vertical)
- **Aspect Ratio**: 9:16
- **Grid**: {grid_name} — {grid_desc}
- **Safe area**: keep all drawing inside the central {int(safe['content_h_ratio'] * 100)}% of the canvas height

---

## Layout

{_layout_body(n, grid_desc, safe)[:450]}
{same_char}
---

## Content
"""

    cells = []
    for i, p in enumerate(panels, 1):
        ve = _panel_to_visual_element(p)
        # 🔴 2026-12-09 用户实测：3 格合并出图时，模型会把**第1格的人物整套搬到
        #    第3格**（第3格写"一个人在卧室"，出来是"格1那三个人在公园跑步"）。
        #    根因：模型把三格读成**连续故事**，角色自动延续。
        #    解法：在 cell 标题里点名禁止跨格复用（标题紧贴 Subject，权重高）。
        # 🔴 2026-12-09 预算：声明压到 60 字符内（跨格复用的真因是
        #    **prompt 被服务端截断**，不是缺声明；但仍保留一句短的保险）
        sep = " (a separate scene, its own subjects and props)"
        lines = [f"### Cell {i} — {pos[i-1]}" + (sep if not same_char else ""),
                 "", "**Visual Element**:"]
        lines.append(f"- Type: {ve['Type']}")
        # 🔴 2026-12-11：按句收，保证 prompt ≤ 8000（生图模型服务端硬边界）。
        #   三格合并时格级字段很容易写成 1500+ 字符 ⇒ 服务端截断 ⇒ 靠后的格丢内容。
        # 🔴 2026-12-11：Subject **不截断** —— 它是核心语义（主体+载体），
        #   截断会把「两个圆形头像框」这类关键载体整句丢掉。
        #   额度从 style 块和 Treatment 省。
        _SUBJ_CAP = 99999
        _TREAT_CAP = 260
        if ve["Subject"]:
            lines.append(f"- Subject: {_trim_sentences(ve['Subject'], _SUBJ_CAP)}")
        if ve["Treatment"]:
            lines.append(f"- Treatment: {_trim_sentences(ve['Treatment'], _TREAT_CAP)}")
        if ve["Do not include"]:
            lines.append(f"- Do not include: {ve['Do not include']}")
        cells.append("\n".join(lines))

    if n == 1:
        tail = ("\n---\n\n"
                "Draw ONE single illustration according to the "
                "specifications above, centred on the canvas.")
    elif n == 2:
        tail = ("\n---\n\n"
                "Draw the illustration according to the specifications "
                "above. Two separate mini-scenes, one in the upper cell and "
                "one in the lower cell, in the order given.")
    else:
        tail = ("\n---\n\n"
                "Draw the illustration according to the specifications "
                f"above. {n} separate mini-scenes, one per cell, in the "
                "order given.")
    out = head + "\n\n".join(cells) + tail
    # 🔴 2026-12-11：**总预算守卫（单一收口点）**
    #   生图模型 prompt 上限 8000 字符是**服务端硬边界**（用户明确纠正）。
    #   格级内容 = 规格(583) + Layout(468) + 三格内容 + tail，
    #   style 块(2734) + INK 头尾(250) 由 build_prompt 加。
    #   ⇒ 三格内容的预算 = 8000 - 那些固定部分。
    #   ⇒ 超过就**按比例重压各格 Subject**（带断链保护），而不是到处调参数。
    if max_chars:
        from style_templates import _compress_template_prompt as _ctp3
        # 🔴 迭代压到达标（一次不够就再压 —— 压缩率不是线性的）
        for _round in range(8):
            if len(out) <= max_chars:
                break
            over = len(out) - max_chars
            per = max(80, (over // max(1, len(panels))) + 40)
            for idx, c in enumerate(cells):
                i = c.find("- Subject: ")
                if i < 0:
                    continue
                j = c.find("\n", i)
                line = c[i + len("- Subject: "):j]
                k = c.find("- Treatment: ")
                if k > 0:
                    line = line[:k - i - len("- Subject: ")]
                cur_len = len(line)
                if cur_len <= per:
                    continue
                new_line = _ctp3(line, max(120, cur_len - per), _PICT_KEY,
                                 level="clause", min_keep=4)
                cells[idx] = c[:i + len("- Subject: ")] + new_line + c[j:]
            out = head + "\n\n".join(cells) + tail
    return out


def merge_shared_subject(panels: list[dict]) -> str:
    """
    从同一幕的 N 个 panel 槽位里提取**公共的人物外貌描述**（只写一次）。

    做法：取所有 panel 的 `subject` 槽位的**最长公共前缀**（按词）——
    schema v2 的 subject 在最前面，同一个角色的多条描述天然共享前缀。

    ⚠️ 提取不出来就返回空串（宁可不提取，也不要提错）。
    """
    subs = [str(p.get("subject", "") or "").strip() for p in panels]
    subs = [s for s in subs if s]
    if len(subs) < 2:
        return ""
    words = [s.split() for s in subs]
    common: list[str] = []
    for i in range(min(len(w) for w in words)):
        tok = words[0][i].rstrip(",;")
        if all(i < len(w) and w[i].rstrip(",;") == tok for w in words):
            common.append(tok)
        else:
            break
    # 公共前缀不能太长（会把动作也提出来），也不能太短
    if not (3 <= len(common) <= 18):
        return ""
    return " ".join(common)


def build_user_content(sentences: list[str], style_hint: str = "",
                       panels_per_scene: int = 1) -> str:
    """
    panels_per_scene=1 → 每幕 1 个画面（默认）
    panels_per_scene=N → 每幕 N 个画面（同一画布内分格布局）

    多画面模式下，要求 LLM 把一段话拆成 N 个**有先后顺序**的视觉片段，
    每个片段独立可画，且拼在一起不重复。
    """
    lines = "\n".join(f"{i+1}. {s}" for i, s in enumerate(sentences))
    extra = f"\n\nAdditional style direction: {style_hint}" if style_hint else ""

    if panels_per_scene > 1:
        return (
            f"Input sentences:\n{lines}\n\n"
            f"Each input sentence must be illustrated by {panels_per_scene} "
            f"SEPARATE small drawings that appear in order, side by side in one "
            f"vertical frame. Each drawing shows a different moment or idea, "
            f"and together they tell the whole sentence.\n"
            f"Give each panel its OWN distinct subject - do not repeat the "
            f"same object across panels.\n\n"
            f"Example of the required output format:\n{FEWSHOT_PANELS}{extra}"
        )
    return (f"Input sentences:\n{lines}\n\n"
            f"Example of the required output format:\n{FEWSHOT}{extra}")


# ── 姿态一致性词典 ──
#
# 用户实测发现的问题（2026-10-27）：
#   文案「主心骨要立得住」→ 画面里人靠着的石板是**斜躺**的，
#   完全没体现「立得住」。
#   根因：LLM 只描述了「人 + 石板」这个**元素**，
#   没描述**姿态/朝向**，出图模型就自由发挥。
#
# 解法：LLM 必须额外输出两个字段
#   key_action —— 这句最关键的中文动作词（必须逐字出现在原文里）
#   posture    —— 这个动作的**英文姿态描述**（含朝向/状态）
# 脚本据此校验：动作词在原文里 + posture 里必须有对应的英文姿态词。
#
# ⚠️ key_action 用**精确匹配**查词典（不做子串匹配）——
# 否则「独立」「成立」「站点」里的字会被误判成动作词。

POSTURE_LEXICON: dict[str, tuple[str, ...]] = {
    "立": ("standing upright", "upright", "vertical", "erect", "standing"),
    "站": ("standing", "upright", "on its feet"),
    "躺": ("lying", "reclining", "lying down", "horizontal", "flat on the ground"),
    "靠": ("leaning", "resting against", "propped", "braced against"),
    "踩": ("standing on", "stepping on", "treading on"),
    "托": ("holding up", "supporting", "carrying", "bearing"),
    "举": ("holding up", "raising", "lifted up", "held aloft"),
    "推": ("pushing", "shoving"),
    "拉": ("pulling", "dragging", "hauling"),
    "扔": ("throwing", "tossing", "dropped on the ground", "discarded"),
    "掉": ("falling", "dropping", "tumbling"),
    "倒": ("fallen over", "collapsed", "toppled", "tipped over"),
    "抱": ("hugging", "holding", "embracing"),
    "扶": ("supporting", "steadying", "holding up", "patting",
           "a hand on the shoulder", "on the shoulder"),
    "挂": ("hanging", "suspended"),
    "悬": ("suspended", "floating above", "hovering"),
    "沉": ("sinking", "sunken", "submerged"),
    "裂": ("cracked", "split", "broken apart", "fractured"),
    "起": ("getting up", "rising", "standing up"),
    "升": ("rising", "ascending", "climbing up"),
    "降": ("descending", "going down"),
    "跨": ("stepping over", "striding over"),
    "跳": ("jumping", "leaping"),
    "飞": ("flying", "soaring"),
    "转": ("rotating", "turning", "spinning"),
    "自转": ("rotating on its own", "spinning by itself", "self-driven rotation"),
    # ── 2026-10-28 schema v2 扩充 ──
    #    v1 只有 38 个词，v2 要能表达「三道坎」这类文案里的常见动作。
    #    全部要求是**可见动作**（能画出来），不是抽象状态。
    "迈": ("stepping forward", "stepping up", "taking a step forward",
           "stepping over"),
    "挑": ("carrying with a shoulder pole", "shouldering a load on a pole",
           "a pole resting on one shoulder"),
    "跑": ("running", "moving fast", "in motion", "in stride"),
    "压": ("pressing down", "bearing down on", "weighing down on",
           "pushing down on", "bearing a load", "drags down",
           "dragging down", "weight pressing"),
    "催": ("urging forward", "pushing from behind", "a hand pushing on the back"),
    "哄": ("several people talking to one person", "gesturing at someone",
           "surrounded by people talking"),
    "坐": ("sitting", "seated on the ground", "seated upright"),
    "蹲": ("crouching", "squatting down beside", "kneeling beside"),
    "追": ("chasing", "following right behind", "running after"),
    "喊": ("shouting", "calling out with mouth open", "yelling"),
    "沟通": ("facing each other talking", "two people in conversation",
             "talking face to face", "explaining to", "one person explaining",
             "speaking to", "gesturing while the other listens",
             "in conversation"),
    "组织": ("arranging people in a group", "leading a small group",
             "directing a small team"),
    "复制": ("duplicating", "one shape becoming several identical shapes",
             "copies of the same shape"),
    "帮": ("helping", "supporting another person with both hands",
           "hands under another person's arms"),
    "独立": ("standing alone with nobody touching", "alone and self-supporting",
             "on its own with no contact"),
    "体系": ("interlocked gears", "a set of connected working parts",
             "linked mechanical parts working together"),
    "节奏": ("turning in a steady repeating cycle", "rotating in an even rhythm",
             "repeating the same motion"),
    "受挫": ("slumped over", "sitting dejected with head down",
              "collapsed forward"),
    "鼓励": ("patting someone's shoulder", "a hand on the back encouraging",
             "giving a supportive pat"),
    "扛": ("carrying on the shoulders", "bearing a load on the shoulder",
           "a load resting on the shoulder", "rests across the shoulder",
           "resting across the shoulder", "on the shoulder"),
    "盯": ("staring at", "eyes fixed on", "watching intently"),
    "守": ("standing guard", "positioned in front of something",
           "blocking the way"),
    "排队": ("standing in a line one behind another", "in a queue",
             "lined up in single file"),
    "传": ("passing from hand to hand", "handing something over",
           "passing an object along"),
    "叠": ("stacking", "piled on top of each other", "stacked in a pile"),
    "争": ("pulling in opposite directions", "two figures straining apart",
           "tugging against each other"),
    "搭": ("setting up", "assembling a structure", "building a makeshift stand"),
    "建": ("building", "assembling parts into a structure",
           "constructing something"),
    "找": ("looking for", "searching with hands reaching",
           "searching among objects"),
    "拿": ("holding in the hands", "picking up", "carrying in one hand"),
    "送": ("handing over", "delivering", "passing something to someone",
           "pass the item", "passing it", "into the other person's hands",
           "reaching forward to pass"),
    "谈": ("talking", "in conversation", "speaking face to face"),
    "学": ("learning from someone", "watching and copying",
           "being shown how"),
    "敢": ("stepping forward boldly", "committing to the action",
           "moving ahead without hesitation"),
    "跨": ("stepping over", "striding over", "stepping across"),
    "接": ("taking over the work", "reaching out to take it",
           "stepping in to take over"),
    "伸手": ("an outstretched arm reaching", "reaching out a hand",
             "arm extended toward", "hand extended", "outstretched",
             "reaching forward"),
    "重复": ("repeating", "looping", "the same box again", "going round again"),
    "围": ("surrounding", "encircling", "a circle around"),
    "堵": ("blocked", "choked", "plugged"),
    "漏": ("leaking", "escaping through", "slipping through"),
    "等": ("waiting", "idling"),
    "被拉": ("being pulled", "being dragged"),
    "扶起": ("lifting up", "raising"),
    "撑": ("propping up", "holding up", "bracing"),
    "断": ("broken", "snapped", "severed"),
    "拖": ("dragging", "pulling along"),
    "空": ("empty", "hollow"),
    "满": ("full", "filled"),
}


def _v2_metaphor_problems(panel: dict, source_text: str, tag: str) -> list[str]:
    """
    ⚠️ **比喻字面化检查**（参考方案，最重要的一条校验）。

    文案里出现比喻词（如「打鸡血」「主心骨」「挑起来」），
    画面槽位里就不能出现对应的**字面物**（针管 / 脊椎骨 / 扁担）——
    画成字面物 = 画错了意思。

    ⚠️ 只查画面槽位（subject/action/posture/relationship/environment/mood），
       不查 intent/why（那是中文说明，允许提比喻词）。
    ⚠️ 词边界匹配 —— "plate" 不能命中 "template"。
    """
    out: list[str] = []
    fields = ("subject", "action", "posture", "relationship", "environment", "mood")
    blob = " ".join(str(panel.get(f, "")) for f in fields).lower()
    for metaphor, literals in METAPHOR_TRAPS.items():
        if metaphor not in source_text:
            continue
        for lit in literals:
            if not re.search(r"\b" + re.escape(lit.lower()) + r"\b", blob):
                continue
            # 命中字面物 → 报错
            out.append(
                f"{tag} 把比喻「{metaphor}」画成了字面物「{lit}」—— "
                f"要画的是它的意思，不是那个东西")
            break
    return out


def _v2_posture_problems(panel: dict, key_action: str, tag: str) -> list[str]:
    """
    v2 姿态检查：查 **action + posture 两个槽位**合起来是否体现 key_action。

    ⚠️ 2026-10-28 修正：初版只查 posture 槽位，误报 20 条。
       原因：v2 把「动作」和「姿态」分开了 ——
         action  = 正在做什么（"pushing the cart forward"）
         posture = 身体什么状态（"leaning into the load, arms extended"）
       动作词（pushing/pulling/stepping）通常写在 **action** 里，
       只查 posture 必然漏。改成两个槽位一起查。

    ⚠️ 纯物体格（台阶、齿轮组、复制的小方块）没有人物姿态 ——
       加 `"no_figure": true` 跳过这个检查。
    """
    out: list[str] = []
    if panel.get("no_figure"):
        return out
    posture = str(panel.get("posture", "")).strip()
    if not posture:
        return out  # 缺 posture 由必填校验报
    if len(posture) < 8:
        out.append(f"{tag} posture 太短（{len(posture)} 字符）")
        return out
    expect = POSTURE_LEXICON.get(key_action)
    if expect:
        action = str(panel.get("action", "")).strip()
        blob = (action + " " + posture).lower()
        if not any(w in blob for w in expect):
            out.append(
                f"{tag} action/posture 没体现动作 '{key_action}'："
                f"期望包含 {'/'.join(expect[:4])} 之一，实际："
                f"{(action or posture)[:70]}")
    return out


def _posture_problems(entry: dict, sentence: str, idx: int) -> list[str]:
    """检查一条 entry 的姿态描述跟原文是否对得上。"""
    out: list[str] = []
    key_action = str(entry.get("key_action", "")).strip()
    posture = str(entry.get("posture", "")).strip()

    if not key_action:
        out.append(f"第 {idx} 条缺 key_action（这句最关键的中文动作词）")
        return out
    if key_action not in sentence:
        out.append(
            f"第 {idx} 条 key_action '{key_action}' 不在原文里"
            f"（原文：{sentence[:36]}）—— 必须是原文里的词，不能编")
    if not posture:
        out.append(f"第 {idx} 条缺 posture（动作的英文姿态描述）")
        return out
    if len(posture) < 8:
        out.append(f"第 {idx} 条 posture 太短（{len(posture)} 字符）")
        return out

    expect = POSTURE_LEXICON.get(key_action)
    if expect:
        low = posture.lower()
        if not any(w in low for w in expect):
            out.append(
                f"第 {idx} 条 posture 没体现动作 '{key_action}'："
                f"期望包含 {'/'.join(expect[:4])} 之一，实际：{posture[:60]}")
    return out


def validate(entries: list[dict], sentences: list[str]) -> list[dict]:
    """
    校验 LLM 输出。

    硬性规则（不满足就报错，不放行）：
    · 条数必须等于句子数
    · 每条必须有 subject（画面描述）
    · 每条必须有 composition（竖版构图指引）—— 缺了会画成
      "小物件飘在大片空白里"，手机上看不清
    · subject 里不能出现「文字/字母/数字」的指令
      （画面里长文字 = 渲染器崩）
    · **姿态必须与文案一致**（key_action 在原文里 + posture 体现该动作）
      —— 这条直接治「立得住画成斜躺的石板」
    """
    problems: list[str] = []
    if len(entries) != len(sentences):
        problems.append(f"条数不匹配：LLM 给 {len(entries)}，应有 {len(sentences)}")
    # 🔴 2026-12-11：去掉 "number" —— 负面提示词里已经有 "numbers"；
    #   而正文里的 "a round white numbered dial"（秤的刻度盘）是**图形刻度**，
    #   不是文字数字 ⇒ 留着会误报。
    banned = ("text", "letters", "words", "caption", "typography",
              "writing", "written", "signboard")
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            problems.append(f"第 {i+1} 条不是对象")
            continue
        subj = str(e.get("subject", "")).strip()
        if not subj:
            problems.append(f"第 {i+1} 条缺 subject")
            continue
        comp = str(e.get("composition", "")).strip()
        if not comp:
            problems.append(f"第 {i+1} 条缺 composition（竖版构图指引）")
        elif len(comp) < 12:
            problems.append(
                f"第 {i+1} 条 composition 太短（{len(comp)} 字符），"
                f"至少 12 字符: {comp[:40]}")
        low = subj.lower()
        for b in _banned_hits(low, banned):
            problems.append(f"第 {i+1} 条 subject 出现禁用词 '{b}': {subj[:60]}")
        if len(subj) > 220:
            problems.append(f"第 {i+1} 条 subject 太长（{len(subj)} 字符）")
        problems.extend(_posture_problems(e, sentences[i], i + 1))
    if problems:
        raise ValueError("LLM 输出校验失败:\n  - " + "\n  - ".join(problems))
    return entries


def entries_to_prompt_lines(entries: list[dict]) -> list[str]:
    """
    把结构化分析拼成出图 prompt 的一行。

    格式：<主体动作>；<元素1>，<元素2>，<元素3>；<构图指引>
    —— 元素显式列出，是「提高信息量」的关键：
    只写主体时模型经常只画 1 样东西，画面太空。
    —— composition 拼在最后，是「填满竖版画面」的关键：
    实测横扁的物体（自行车）按真实比例画只占画面高度 22%，
    上下各空 35%，手机上就是一条细带。
    """
    lines = []
    for e in entries:
        subj = str(e.get("subject", "")).strip().rstrip(".")
        els = e.get("elements") or []
        els = [str(x).strip() for x in els if str(x).strip()]
        # 元素去重（LLM 偶尔重复）
        seen, uniq = set(), []
        for x in els:
            if x.lower() not in seen:
                seen.add(x.lower())
                uniq.append(x)
        # ⚠️ posture 放**最前面** —— 出图模型对提示词开头最敏感。
        # 「立得住」要画成直立的，靠的就是这句里的 upright/vertical。
        parts: list[str] = []
        posture = str(e.get("posture", "")).strip().rstrip(".")
        if posture:
            parts.append(posture)
        parts.append(subj)
        if uniq:
            parts.append(", ".join(uniq))
        comp = str(e.get("composition", "")).strip().rstrip(".")
        if comp:
            parts.append(comp)
        lines.append("; ".join(parts))
    return lines


def _run_from_json(args) -> int:
    """
    主用法：agent 写 prompts.source.json → 这里校验 + 拼装成 prompts.txt。

    **agent 写什么**（每幕一条）：
    ```json
    [
      {"key_action": "立",
       "posture":  "a person standing upright, feet planted firmly on a vertical pillar",
       "subject":  "a person standing tall and straight on a vertical stone pillar",
       "elements": ["a person standing", "a vertical pillar", "solid ground"],
       "composition": "tall vertical frame, the figure filling most of the height",
       "intent": "主心骨要立住"},
      ...
    ]
    ```
    校验不过会**指出具体哪条哪个字段有问题**，agent 改完重跑。
    """
    src = Path(args.from_json)
    try:
        data = json.loads(src.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[err] 读不了 {src}: {e}", file=sys.stderr)
        return 1

    schema_v = 1
    if isinstance(data, dict):
        schema_v = int(data.get("_schema", 1) or 1)
        data = data.get("entries") or data.get("scenes") or []
    if not isinstance(data, list) or not data:
        print(f"[err] {src} 里没有条目数组", file=sys.stderr)
        return 1

    # 🔴 2026-12-22：变格数图（每幕格数不同）—— wb.py 的 prompts 阶段已有
    #    --variable-panels（allow_variable=True），这里补齐同样的口子，
    #    否则直接用 gen_prompts.py --from-json 时，变格数项目会被
    #    「panels 数量不符」硬拦（按第一条的格数当统一值）。
    _allow_var = bool(getattr(args, "variable_panels", False))

    # 校验基准：优先用 JSON 里自带的文案；否则读 --text-file 切句
    units: list[str] = []
    for e in data:
        if isinstance(e, dict):
            units.append(str(e.get("text", "")).strip())
    if not any(units):
        units = [""] * len(data)
    # 拿真实文案做「key_action 必须在原文里」的校验
    if args.text_file:
        real = split_sentences(
            Path(args.text_file).read_text(encoding="utf-8-sig"))
        if len(real) == len(units):
            units = real
        else:
            print(f"[warn] 文案切了 {len(real)} 句，JSON 有 {len(units)} 条，"
                  "key_action 原文校验按 JSON 自带的 text 走", file=sys.stderr)

    print(f"[prompts] 校验 agent 写的 {len(data)} 条提示词…"
          f"{'（schema v2）' if schema_v >= 2 else ''}", file=sys.stderr)
    try:
        if schema_v >= 2:
            entries = validate_panels_v2(data, units, _panels_per_scene(data),
                                         allow_variable=_allow_var)
        else:
            entries = validate(data, units)
    except ValueError as e:
        print(f"[err] 校验不通过，请修改 {src}：\n{e}", file=sys.stderr)
        return 1

    if schema_v >= 2:
        # v2：多画面走 panel 拼装，单画面走 entry 自身
        rows = entries_to_panel_prompts(entries, _panels_per_scene(entries))
        if rows and len(rows[0]) > 1:
            lines = []
            for i, row in enumerate(rows, 1):
                for j, pr in enumerate(row, 1):
                    lines.append(f"[幕{i}/{j}] {pr}")
        else:
            lines = [_v2_panel_to_prompt(e) for e in entries]
    else:
        lines = entries_to_prompt_lines(entries)
    print("\n=== 画面 prompt ===", file=sys.stderr)
    if schema_v >= 2:
        # v2：lines 是按 [幕i/j] 展开的，entry 和 line 不是一一对应
        for i, l in enumerate(lines, 1):
            print(f"  {l}", file=sys.stderr)
        for i, e in enumerate(entries, 1):
            print(f"  幕{i}: 动作={e.get('key_action','')} "
                  f"文案={e.get('text','')[:24]}", file=sys.stderr)
    else:
        for i, l in enumerate(lines, 1):
            e = entries[i - 1]
            print(f"  幕{i}: {l}", file=sys.stderr)
            print(f"        动作={e.get('key_action','')} "
                  f"意图={e.get('intent','')}", file=sys.stderr)

    if args.dry_run:
        return 0

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n[ok] 已写 {out}", file=sys.stderr)

    if args.json_out:
        jp = Path(args.json_out)
        jp.write_text(json.dumps({"units": units, "entries": entries,
                                  "prompts": lines}, ensure_ascii=False,
                                 indent=2) + "\n", encoding="utf-8")
        print(f"[ok] 已写 {jp}", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description="文案 → 出图提示词（agent 写 JSON，脚本校验+拼装）")
    p.add_argument("--from-json",
                   help="⭐ 主用法：agent 写好的 prompts.source.json "
                        "（含 key_action/posture/subject/elements/composition）")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--text", help="口播文案")
    g.add_argument("--text-file", help="文案文件")
    p.add_argument("--out", required=True, help="输出 prompts.txt")
    p.add_argument("--json-out", help="附带输出 prompts.json（含分析结果）")
    p.add_argument("--model", default=DEFAULT_LLM, help=f"LLM 模型（默认 {DEFAULT_LLM}）")
    p.add_argument("--scenes", type=int, default=0,
                   help="画面数量（0 = 每句一幕）")
    p.add_argument("--style-hint", default="", help="额外的画面风格指引")
    p.add_argument("--variable-panels", action="store_true",
                   help="**允许每幕格数不同**（1~第一条的格数）。"
                        "格数由 prompts.source.json 里每幕的 panels 数组决定。")
    p.add_argument("--dry-run", action="store_true", help="只打印不写文件")
    args = p.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from storyboard import split_sentences  # noqa: PLC0415

    # ══════════════════════════════════════════════════════════
    # ⭐ 主用法：agent 写好的 JSON → 校验 → 拼装
    # ══════════════════════════════════════════════════════════
    if args.from_json:
        return _run_from_json(args)

    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8-sig")
    else:
        text = args.text or ""
    sentences = split_sentences(text)
    if not sentences:
        print("[err] 切不出句子", file=sys.stderr)
        return 1

    if args.scenes and args.scenes != len(sentences):
        # 幕数 != 句数：把句子按句数均分给各幕
        per = max(1, len(sentences) // args.scenes)
        groups = [sentences[i:i + per] for i in range(0, len(sentences), per)]
        if len(groups) > args.scenes:
            groups = groups[:args.scenes - 1] + [
                sum(groups[args.scenes - 1:], [])]
        units = [" ".join(g) for g in groups]
    else:
        units = sentences

    print(f"[prompts] {len(units)} 幕，用 {args.model} 分析文案语义…", file=sys.stderr)

    user_content = build_user_content(units, args.style_hint)
    entries = None
    errors = []
    for model in [args.model] + [m for m in MODEL_FALLBACKS if m != args.model]:
        # 同一模型最多修 2 轮（把校验错误喂回去让它自己改），
        # 修不好再换模型。
        attempt_content = user_content
        for attempt in range(1, 4):
            try:
                raw = call_llm(model, attempt_content)
                parsed = parse_json_array(raw)
                entries = validate(parsed, units)
                print(f"[prompts] 模型 {model} 输出通过校验"
                      f"（第 {attempt} 轮）", file=sys.stderr)
                break
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if attempt >= 3:
                    errors.append(f"{model}: {msg}")
                    print(f"[warn] {model} 修 {attempt} 轮仍不过，"
                          f"尝试下一个模型: {msg}", file=sys.stderr)
                    break
                # ⚠️ 把错误喂回去重试 —— 比直接换模型更有效：
                # 换模型可能还是犯同样的错（姿态漏了就是漏了）。
                print(f"[warn] {model} 第 {attempt} 轮校验不过，带反馈重试: "
                      f"{msg[:160]}", file=sys.stderr)
                attempt_content = (
                    user_content
                    + "\n\nPREVIOUS ATTEMPT WAS REJECTED. Fix these problems "
                      "and return the FULL corrected JSON array:\n"
                    + msg[:1500]
                )
    if entries is None:
        print("[err] 所有模型都没通过校验：\n  - " + "\n  - ".join(errors),
              file=sys.stderr)
        return 1

    lines = entries_to_prompt_lines(entries)
    print("\n=== 画面 prompt ===", file=sys.stderr)
    for i, (u, l) in enumerate(zip(units, lines), 1):
        print(f"  幕{i}: {l}", file=sys.stderr)
        intent = entries[i - 1].get("intent", "")
        if intent:
            print(f"        意图: {intent}", file=sys.stderr)

    if args.dry_run:
        return 0

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n[ok] 已写 {out}", file=sys.stderr)

    if args.json_out:
        jp = Path(args.json_out)
        payload = {
            "model": args.model,
            "units": units,
            "entries": entries,
            "prompts": lines,
        }
        jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
        print(f"[ok] 已写 {jp}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())