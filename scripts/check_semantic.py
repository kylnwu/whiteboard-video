#!/usr/bin/env python3
"""
⚠️ **语义审查关卡**（不花额度）—— 出图前的硬门禁

为什么需要这道关卡
------------------
2026-12-07 实测事故：用户的蛋白质科普，第 1 幕第 2 格画废了。
原文要表达的是「体重掉了，但掉的是**水份和肌肉**，不是想减掉的肥肉」，
agent 写成了「浴室地砖上两个体重秤 + 几滴水渍 + 薯片碎渣」——
**画面里的每个元素都是文案字面的搬运，观众读不出任何结论。**

根因不是「提示词写得烂」，而是**流程里根本没有一关在问语义**：
- 现有 24 个校验脚本查的是**形式合规**（key_action 在不在原文、
  姿态词命中没有、抽象词有没有、道具是不是黑名单）
- 「字面搬运但形式合规」的格子**照样能过全部校验**
- 于是垃圾图直接烧额度出出来了

这道关卡查什么
--------------
agent 必须在 prompts.source.json 每格补两个字段（机器无法代替人想）：

  `meaning`  —— 这格要传递的**结论**（观众看完应该懂什么）
  `carrier`  —— 画面里**具体承载这个结论的物**（可画出来的东西）

然后脚本做**交叉验证**：

  ① meaning 必须能在原文案里找到依据（关键词覆盖）
     → 防止编造原文中不存在的结论
  ② carrier 里的实词必须真的出现在该格的画面提示词里
     → 防止「嘴上说承载、画里没有」
  ③ 字面搬运检测：meaning 的中文关键词几乎全部能在该格
     subject/action 里找到 → 判定为「画字面」，
     除非这格明确标了 no_figure 或填了 `visual_analogy`
  ④ 同幕三格的 meaning 关键词不能高度重合（否则等于只画一幅图）

用法
----
```bash
# 关卡跑在 wb.py prompts 之后、出图之前
.venv/bin/python scripts/check_semantic.py --work work/wb-protein-2026

# 只看结论
.venv/bin/python scripts/check_semantic.py --work $W --quiet
```

退出码：0 = 通过；1 = 有问题（**别出图，先改**）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# ── 画面提示词里承载物必须出现的字段 ──
CARRIER_FIELDS = ("subject", "action", "posture", "environment",
                  "relationship", "must_include")

# ── 「画面里到底画了什么」只看这些字段 ──
#    ⚠️ 不含 relationship：实测事故 —— 主体画的是「两个秤+水滴+薯片渣」，
#    但 relationship 写着「红色肌纤维从手臂搬走」，
#    于是「肌肉」被判成已画出来 → 废图漏放。
#    relationship 是关系描述，不是画面内容。
SUBJECT_FIELDS = ("subject", "action", "posture", "environment")

# ── 提示词里「不可见」的东西：声明了也画不出来 ──
INVISIBLE_CARRIERS = (
    "concept", "idea", "idea)", "meaning", "sense", "notion", "thought",
    "belief", "truth", "fact", "principle", "rule", "law", "logic",
    "reason", "result", "effect", "impact", "benefit", "problem",
    "issue", "topic", "theme", "point", "message", "lesson",
    "number", "percentage", "amount", "text", "words", "caption",
    "typography", "writing", "signboard",
)

# ── 中文关键词：用于 meaning 的依据覆盖检查 ──
_STOP_CHARS = set("的了是我你他她它们这那有在和与也就都还又也很更最不没要会把被对从到上下里外前后中间旁边吗呢啊吧呀哦噢嗯")


def _tokens(text: str) -> list[str]:
    """把中文串切成 2~4 字的实词块（用于关键词覆盖）。"""
    s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", text or "")
    s = "".join(ch for ch in s if ch not in _STOP_CHARS)
    out: list[str] = []
    n = len(s)
    for size in (4, 3, 2):
        for i in range(0, n - size + 1):
            out.append(s[i:i + size])
    return out


# ── 高频虚词/元认知词：写 meaning 时爱用，但不代表「原文有没有这个概念」──
_MEANING_NOISE = (
    "观众", "以为", "其实", "自己", "意思", "这个", "那个", "我们", "你们",
    "他们", "所以", "因为", "因此", "就会", "可以", "应该", "必须", "不是",
    "就是", "这个", "一个", "什么", "怎么", "这样", "那样", "问题", "结论",
    "知道", "看到", "明白", "理解", "觉得", "认为", "看到", "看出",
)


def _key_terms(text: str, min_len: int = 2) -> set[str]:
    """取 2 字以上的实词块集合（去重、去掉被更长块包含的短块）。"""
    terms = set()
    for t in _tokens(text):
        if len(t) >= min_len:
            terms.add(t)
    return terms


def _content_terms(text: str) -> set[str]:
    """
    取「有实义」的词块 —— 去掉元认知/虚词外壳。

    meaning 是 agent 自己写的结论外壳（「观众以为…其实…」），
    里面真正承载语义的是那些实义词。比对原文时只比实义词。

    ⚠️ 噪声词删除后如果**整串被清空**，说明 meaning 本身就是纯外壳
    （没写实质内容）→ 这种情况必须报错，不能悄悄放过。
    """
    raw = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", text or "")
    s = raw
    for noise in _MEANING_NOISE:
        s = s.replace(noise, " ")
    s = "".join(ch for ch in s if ch not in _STOP_CHARS)
    terms = set()
    for size in (4, 3, 2):
        for i in range(0, len(s) - size + 1):
            terms.add(s[i:i + size])
    terms = {t for t in terms if len(t) >= 2}
    if terms:
        return terms
    # 噪声词删过头了 → 回退到「只去停用字」的原始切分
    fallback = {t for t in _tokens(raw) if len(t) >= 2}
    return fallback


def _visible_words(text: str) -> set[str]:
    """提示词里出现的可见物（英文小写词）。"""
    return set(re.findall(r"[a-z][a-z\-]{2,}", (text or "").lower()))



# ══════════════════════════════════════════════════════════════
# 🔴 2026-12-09 三层词典体系（用户通用性质疑后的重构）
# ══════════════════════════════════════════════════════════════
#
#   L1 通用词典  assets/lexicon/zh_en.json
#       中文 → 英文**译名**。纯翻译，跨领域成立（齿轮→gear）。
#   L2 工程词典  work/<name>/lexicon.json
#       meaning 里的实体 → **这个领域该画成什么**。领域知识。
#       🔴 换文案必须重新生成（make_lexicon.py），不能沿用。
#   L3 机制规则  _PROCESS_RULES（本文档内，领域无关）
#       过程类结论 → 画面需要什么变化信号。不映射具体物。
#
#   优先级：L2 > L1
#
# ⚠️ 为什么必须分层：
#   原来把「热量→flame/burner」这种**领域判断**硬编码在脚本里。
#   营养科普里它诱导出画面跑进工业车间；
#   换成热学文案，它又变成**反向误导**（该画火焰却被迫画食物块）。
#   → 领域知识必须是**每篇文案的产物**，不是代码里的常量。

_SKILL_ROOT = Path(__file__).resolve().parent.parent
_GENERIC_LEX_PATH = _SKILL_ROOT / "assets" / "lexicon" / "zh_en.json"

# 全局：L1 通用词典 / L2 工程词典（main() 按 --work 加载一次）
_L1_LEX: dict[str, list[str]] = {}
_L2_LEX: dict[str, list[str]] = {}


def _load_lexicons(work: Path | None) -> tuple[dict, dict]:
    """加载 (L1 通用译名, L2 工程实体映射)。L2 优先。"""
    global _L1_LEX, _L2_LEX
    l1: dict[str, list[str]] = {}
    if _GENERIC_LEX_PATH.exists():
        try:
            l1 = json.loads(_GENERIC_LEX_PATH.read_text(encoding="utf-8")).get("zh_en", {})
        except Exception:
            l1 = {}
    l2: dict[str, list[str]] = {}
    if work:
        p = work / "lexicon.json"
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                l2 = dict(d.get("entities", {}) or {})
                for k, v in (d.get("implied", {}) or {}).items():
                    l2.setdefault(k, [])
                    for w in v:
                        if w not in l2[k]:
                            l2[k].append(w)
                _WORK_ENTITIES.clear()
                _WORK_ENTITIES.update(d.get("entities", {}) or {})
                WORK_IMPLIED.clear()
                WORK_IMPLIED.update(d.get("implied", {}) or {})
            except Exception:
                l2 = {}
    _L1_LEX, _L2_LEX = l1, l2
    return l1, l2


def _domain_hints(entity: str) -> list[str]:
    """实体的英文候选 —— L2 优先，L1 兜底。

    🔴 L2 里没有的实体 → 不检查它（而不是拿别的领域的映射去凑）。
       这就是通用性的关键：**检查范围由这条文案的词典决定**。
    """
    if entity in _L2_LEX:
        return list(_L2_LEX[entity])
    return list(_L1_LEX.get(entity, []))


def _known_entities() -> list[str]:
    """本工程要检查的领域实体 = L2 的 entities 的 key。

    🔴 注意区分：
       L2.entities  → meaning 里点名的实体，**要检查**画面有没有画
       L2.implied   → 只是"隐含表达"的兜底（如 肌肉量→下降曲线），
                      **不作为实体去查**（否则会误报）
       L1           → 通用译名，主要是载体词，不作为实体查
    """
    return sorted(set(_WORK_ENTITIES.keys()))


# 工程 L2 的 entities 子集（implied 单独放，不进实体检查范围）
_WORK_ENTITIES: dict[str, list[str]] = {}
WORK_IMPLIED: dict[str, list[str]] = {}


# ── 通用中英核心词表（2026-12-08 新增）────────────────────────────
# ⚠️ 为什么要有这个：_CN_EN_HINTS 是**逐格手补**的映射表。
#    实测：51 格新设计一次冒出 101 个未映射载体词 —— 靠手补映射
#    是**不可持续**的（每换一批提示词就要补一百条）。
#    这里改成「核心名词词表 + 最长匹配切词」：
#    载体短语 → 拆成核心名词 → 每个核心名词在提示词里找对应英文。
#    只要核心名词表覆盖了常用物体，新增载体**不需要再补映射**。
_CN_CORE = {
    # 人 / 身体
    "人": ("man", "woman", "person", "figure", "people", "player", "worker"),
    "男人": ("man", "men"),
    "女人": ("woman", "women"),
    "老人": ("old man", "older man", "elderly", "old woman", "older woman"),
    "年轻人": ("young man", "young woman", "younger", "young"),
    "身体": ("body", "torso", "human"),
    "人体": ("human body", "body outline", "body"),
    "轮廓": ("outline", "silhouette", "contour"),
    "示意图": ("diagram", "schematic", "outline", "drawn", "chart"),
    "剖面": ("cross-section", "cutaway", "section"),
    "头部": ("head", "skull"),
    "大脑": ("brain",),
    "心脏": ("heart",),
    "肾": ("kidney", "kidneys"),
    "肝": ("liver",),
    "胃": ("stomach",),
    "肠": ("intestine", "gut"),
    "肠胃": ("stomach", "intestine", "gut"),
    "骨骼": ("bone", "skeleton"),
    "关节": ("joint",),
    # 组织 / 概念
    "肌肉": ("muscle", "muscle fibre", "muscle bundle", "muscle mass", "red muscle"),
    "脂肪": ("fat", "fat cell", "adipose", "yellow fat", "fat layer"),
    "水": ("water", "glass of water"),
    "水份": ("water", "droplet"),
    "水分": ("water", "droplet"),
    "血": ("blood",),
    "蛋白": ("protein",),
    "蛋白质": ("protein",),
    "免疫细胞": ("immune cell", "antibody", "white cell", "shield"),
    "细胞": ("cell",),
    "心跳": ("heart", "beating"),
    "肝糖原": ("glycogen", "liver"),
    "合成": ("synthesis", "new tissue", "building up"),
    "代谢": ("metabolism", "burning", "energy"),
    "供能": ("supplying energy", "energy bar", "food cube going in", "energy in"),
    "耗能": ("using energy", "consuming", "energy bar going out", "smaller body"),
    "省电模式": ("power saving", "low power", "battery"),
    "合成阻抗": ("absorbed", "stopped short", "blocked"),
    # 器械 / 物品
    "体重秤": ("scale", "weighing", "dial", "needle"),
    "秤": ("scale", "weighing"),
    "指针": ("needle", "dial"),
    "仪表": ("gauge", "meter", "dial"),
    "镜子": ("mirror",),
    "手机": ("phone", "smartphone", "screen"),
    "电池": ("battery",),
    "低电量": ("low battery", "battery"),
    "开关": ("switch", "toggle", "dial"),
    "旋钮": ("dial", "knob", "switch"),
    "阀门": ("valve",),
    "炉子": ("oven", "stove", "burner", "rectangular device", "device", "box"),
    "方盒": ("rectangular device", "rectangular box", "device", "box"),
    "圆盘": ("round dial", "dial", "circular dial"),
    "火苗": ("flame", "fire"),
    "火焰": ("flame", "fire"),
    "箭头": ("arrow"),
    "曲线": ("curve", "graph", "line"),
    "齿轮": ("gear", "cog", "circle", "circles"),
    # ── 白板化后的替代词（2026-12-08：为躲开工业写实画风，把
    #    factory/machine/oven/gear 换成 flat diagram 的说法）──
    "传送带": ("conveyor", "belt", "platform", "assembly frame", "frame", "empty frame"),
    "组装架": ("assembly frame", "frame", "empty frame", "rectangular frame"),
    "燃烧口": ("tray", "burner", "flame", "shallow tray"),
    "斜坡": ("slope", "downhill", "gradient"),
    "饼图": ("pie", "pie chart"),
    "扇区": ("slice", "sector", "pie"),
    "印章": ("seal", "stamp"),
    "文件": ("document", "sheet", "paper"),
    "指南": ("guide", "document", "sheet"),
    "卫健委": ("seal", "official sheet", "document"),
    "拐杖": ("cane", "walking stick", "crutch"),
    "轮椅": ("wheelchair",),
    "助行器": ("walker", "walking frame"),
    "石膏": ("cast", "bandage"),
    "绷带": ("bandage", "plaster"),
    "被子": ("blanket",),
    "床": ("bed", "couch"),
    "椅子": ("chair",),
    "桌": ("desk", "table"),
    "桌子": ("table", "desk"),
    "电视": ("television", "tv", "screen"),
    "屏幕": ("screen", "monitor", "television"),
    "冰箱": ("refrigerator", "fridge"),
    "柜子": ("cabinet", "cupboard", "shelf"),
    "橱柜": ("cupboard", "cabinet"),
    "台阶": ("step", "stair"),
    "楼梯": ("stair", "staircase", "steps"),
    "扶手": ("handrail", "banister", "railing"),
    "地铁": ("subway", "train", "carriage"),
    "座位": ("seat", "bench"),
    "车厢": ("carriage", "car",),
    "托盘": ("pallet", "tray"),
    "盘": ("plate", "dish"),
    "盘子": ("plate", "dish"),
    "餐盘": ("plate", "dish"),
    "碗": ("bowl",),
    "杯": ("glass", "cup"),
    "杯子": ("glass", "cup"),
    "玻璃杯": ("glass",),
    "水杯": ("glass", "cup"),
    "罐": ("jar", "tin", "can"),
    "盒子": ("box", "carton"),
    "食物": ("food", "meal", "porridge", "rice"),
    "肉": ("meat", "lean meat", "red meat"),
    "瘦肉": ("lean meat", "red meat", "meat"),
    "蛋": ("egg",),
    "奶": ("milk",),
    "糖": ("sugar",),
    "油": ("oil",),
    "方糖": ("sugar cube", "sugar"),
    "咸菜": ("pickled", "pickles", "pickle"),
    "白粥": ("porridge", "congee", "bowl of porridge"),
    "蛋白粉": ("protein powder", "tin", "jar"),
    "裤": ("trousers", "pants"),
    "裤子": ("trousers", "pants"),
    "衣服": ("clothing", "trousers", "shirt"),
    "毛巾": ("towel",),
    "笔记本": ("notebook",),
    "哑铃": ("dumbbell",),
    "杠铃": ("barbell",),
    "书": ("book",),
    "皮筋": ("rubber band", "elastic band"),
    "橡皮筋": ("rubber band", "elastic band"),
    "图": ("diagram", "chart", "graph"),
    "表": ("chart", "table", "gauge"),
    "线": ("line", "curve"),
    "块": ("block", "cube", "brick"),
    "砖": ("brick", "block"),
    "角": ("corner",),
    "圈": ("ring", "circle", "loop"),
    "环": ("ring", "circle", "loop"),
    "人偶": ("figure", "silhouette"),
    "形象": ("figure", "silhouette"),
    "图标": ("icon",),
    "表格": ("table", "chart"),
    "印": ("seal", "stamp"),
    "垫": ("belt", "mat"),
    "卡车": ("truck",),
    "箱": ("box", "carton"),
    "桶": ("barrel", "drum", "bucket"),
    "塑料袋": ("plastic bag",),
    "袋": ("bag",),
    "筷子": ("chopsticks",),
    "瓷砖": ("tile", "tiled floor"),
    "地砖": ("tile", "tiled floor"),
    "示意": ("diagram", "schematic", "drawn"),
    "手臂": ("arm", "arms"),
    "手臂对比": ("arm", "arms"),
    "大腿": ("thigh", "thighs"),
    "对比": ("beside", "against", "compared", "pair"),
    "两个": ("two", "pair"),
    "三个": ("three",),
    "肌肉束": ("muscle", "muscle bundle", "muscle fibre"),
    "蛋白块": ("protein block", "protein cube", "protein"),
    "红块": ("red block", "red"),
    "对比图": ("diagram", "chart"),
    "圆形": ("circle", "ring", "round"),
    "箭头指向": ("arrow",),
    "人形": ("figure", "silhouette", "person"),
    "空": ("empty",),
    "满": ("full", "filled"),
    "轮": ("wheel",),
    "椅": ("chair",),
    "水瓶": ("bottle", "flask"),
    "点滴": ("droplet",),
    "脂肪层": ("fat layer", "fat", "yellow band"),
    "黄色": ("yellow",),
    "红色": ("red",),
    "白色": ("white",),
    "金色": ("golden", "gold"),
    "金黄": ("golden", "gold"),
    "灰": ("grey", "gray"),
    "白": ("white",),
    "盛满": ("full", "filled"),
    "装满": ("full", "filled"),
    "一盒": ("carton", "box"),
    "篝火": ("campfire", "fire", "flame"),
    "头": ("head", "skull"),
    "屋": ("house",),
    "房屋": ("house",),
    "砖块": ("brick", "block"),
    "膝盖": ("knee", "knees"),
    "碎点": ("particles", "fragments"),
    "碎片": ("particles", "fragments", "pieces"),
    "油桶": ("barrel", "drum", "bucket"),
    "环形": ("ring", "circle"),
    "只剩": ("only", "single"),
    "一堆": ("pile",),
    "一片": ("slice",),
    "一口": ("bite",),
}


def _split_carrier_by_core(cn: str) -> list[tuple[str, tuple[str, ...]]]:
    """把中文载体短语按核心名词表做最长匹配切词。

    返回 [(核心词, 英文候选元组), ...]；切不出就返回 []。
    """
    hits: list[tuple[str, tuple[str, ...]]] = []
    i = 0
    n = len(cn)
    while i < n:
        matched = False
        # 最长匹配：优先 4 字 → 3 字 → 2 字
        for size in (4, 3, 2):
            if i + size > n:
                continue
            frag = cn[i:i + size]
            # 🔴 2026-12-09：查 L1(通用译名) ∪ L2(工程实体)，L2 优先
            if frag in _L2_LEX:
                hits.append((frag, tuple(_L2_LEX[frag])))
                i += size
                matched = True
                break
            if frag in _L1_LEX:
                hits.append((frag, tuple(_L1_LEX[frag])))
                i += size
                matched = True
                break
            if frag in _CN_CORE:      # 兼容旧表
                hits.append((frag, _CN_CORE[frag]))
                i += size
                matched = True
                break
        if not matched:
            i += 1
    return hits


def _carrier_visible_by_core(carrier: str, prompt_low: str) -> bool | None:
    """用核心词表判断载体是否被画出来。

    返回 True/False；None = 切不出核心词（无法判定，走老逻辑）。
    """
    cn = re.findall(r"[\u4e00-\u9fa5]{2,}", carrier or "")
    if not cn:
        return None
    all_hits: list[tuple[str, tuple[str, ...]]] = []
    for frag in cn:
        all_hits.extend(_split_carrier_by_core(frag))
    if not all_hits:
        return None
    # 所有核心词都必须在提示词里出现 → 载体真的被画了
    for core, ens in all_hits:
        if not any(en in prompt_low for en in ens):
            return False
    return True


def _carrier_in_prompt(carrier: str, panel: dict) -> bool:
    """
    carrier 声明的承载物，是否真的出现在该格的画面提示词里。

    两种载体写法都支持：
      · 英文（推荐，因为画面提示词是英文）→ 按词匹配
      · 中文 → 按子串匹配（提示词里偶尔会有中文标注）
    """
    prompt_text = " ".join(str(panel.get(f, "")) for f in CARRIER_FIELDS)
    prompt_low = prompt_text.lower()

    # ★ 2026-12-08：先用核心词表自动判定（不需要人工补映射）
    verdict = _carrier_visible_by_core(carrier, prompt_low)
    if verdict is not None:
        return verdict

    # 中文载体：直接子串找
    cn = re.findall(r"[\u4e00-\u9fa5]{2,}", carrier or "")
    if cn:
        for frag in cn:
            if frag in prompt_text:
                return True
            # 中文载体对应的英文译法（常见词映射）
            for en in _CN_EN_HINTS.get(frag, ()):
                if en in prompt_low:
                    return True

    words = _visible_words(carrier)
    if not words:
        return False
    prompt_words: set[str] = set()
    for f in CARRIER_FIELDS:
        prompt_words |= _visible_words(str(panel.get(f, "")))
    # 承载物任一实词出现在提示词里即算命中（允许同义扩展）
    return bool(words & prompt_words)


# ── 中文载体 → 英文提示词里可能出现的词（人工补的常见映射）──
_CN_EN_HINTS = {
    "体重秤": ("scale", "weighing", "bathroom scale"),
    "秤": ("scale",),
    "镜子": ("mirror",),
    "水滴": ("droplet", "water drop", "drip"),
    "薯片": ("chip", "snack", "crisp"),
    "肌肉": ("muscle", "muscle fibre", "muscle fiber"),
    "脂肪": ("fat", "fat cell", "adipose"),
    "拐杖": ("walking frame", "cane", "crutch"),
    "秤盘": ("scale",),
    "药瓶": ("bottle", "jar", "medicine"),
    "蛋白粉": ("protein powder", "jar", "tin"),
    "杠铃": ("barbell", "dumbbell"),
    "创可贴": ("plaster", "bandage", "band-aid"),
    "手机": ("phone", "smartphone"),
    "时钟": ("clock",),
    "体温计": ("thermometer",),
    "文件": ("document", "sheet", "paper"),
    "床": ("bed", "couch"),
    "衣服": ("clothing", "trousers", "shirt"),
    "水杯": ("glass", "cup"),
    "火苗": ("flame", "fire", "burner"),
    "开关": ("switch", "toggle"),
    "电表": ("gauge", "meter", "battery"),
    "钱包": ("wallet",),
    "轮子": ("wheel",),
    "弹簧": ("spring",),
    "树根": ("root", "roots"),
    "箭头": ("arrow",),
    "曲线": ("curve", "graph"),
    "卷尺": ("measuring tape", "tape measure"),
    "体温": ("body", "torso"),
    "人体剖面图": ("human body outline", "body outline", "cross-section",
                   "anatomical", "body diagram"),
    "剖面图": ("cross-section", "cutaway", "anatomical"),
    "肌肉纤维": ("muscle fibre", "muscle fiber", "muscle strand"),
    "红色肌肉纤维": ("red muscle fibre", "red muscle fiber", "muscle fibre"),
    "黄色脂肪层": ("fat layer", "yellow fat", "fat"),
    "脂肪层": ("fat layer", "fat"),
    "糖罐": ("jar of sugar", "sugar jar", "jar"),
    "油瓶": ("bottle of oil", "oil bottle", "bottle"),
    "鸡蛋": ("egg", "eggs", "egg carton"),
    "糖": ("sugar", "jar"),
    "油": ("oil", "bottle"),
    "蛋白": ("protein",),
    "油锅": ("pan", "wok"),
    "冰箱": ("refrigerator", "fridge"),
    "书": ("book",),
    "电脑": ("laptop",),
    "钱包": ("wallet",),
    "饼干": ("biscuit", "cookie", "cracker"),
    "薯片": ("chip", "crisp"),
    "洗手池": ("sink", "basin"),
    "地砖": ("tile", "tiled floor"),
    "体重秤": ("scale", "weighing scale"),
    "毛巾": ("towel",),
    "拖鞋": ("slipper", "slippers"),
    "水杯": ("glass", "cup"),
    "地铁座位": ("subway seat", "train seat", "bench"),
    "买手": ("grocery bag", "shopping bag"),
    "塑料袋": ("plastic bag",),
    "空调": ("air conditioner", "aircon"),
    "风扇": ("fan",),
    "暖水瓶": ("thermos", "flask"),
    "抽屉": ("drawer",),
    "柜子": ("cabinet", "cupboard"),
    "楼梯": ("stair", "staircase", "steps"),
    "扶手": ("handrail", "banister", "railing"),
    "体重下降": ("scale", "weighing"),
    "空腹": ("empty plate", "empty bowl"),
    "胃袋": ("stomach",),
    "肠道": ("intestine",),
    "肝糖原": ("glycogen", "liver"),
    "细胞": ("cell",),
    "免疫细胞": ("antibody", "immune cell", "cell"),
    "心跳": ("heart",),
    "电池": ("battery",),
    "省电模式": ("battery", "low power", "ember"),
    "火柴": ("match", "flame"),
    "刹车": ("brake",),
    "油门": ("accelerator", "throttle"),
    "仪表盘": ("gauge", "dial", "meter"),
    "秤针": ("needle", "dial"),
    "弹簧秤": ("spring scale",),
    "磅秤": ("scale",),
    "拐杖": ("walking frame", "cane", "crutch"),
    "助行架": ("walking frame", "walker"),
    "石膏": ("cast",),
    "绷带": ("bandage", "plaster"),
    "轮床": ("stretcher",),
    "轮椅": ("wheelchair",),
    "关节": ("joint",),
    "骨密度": ("bone",),
    "鱼油": ("fish oil", "capsule"),
    "奶": ("milk",),
    "豆制品": ("tofu", "bean curd"),
    "勺": ("spoon",),
    "勺子": ("spoon",),
    "咖啡": ("coffee",),
    "奶昔": ("shake", "smoothie"),
    "肌少症": ("muscle",),
    "卫健委": ("seal", "official sheet"),
    "人体轮廓": ("human body outline", "body outline", "outline of a human body"),
    "大腿处变薄的红色肌肉": ("thigh muscle drawn in red", "thigh area highlighted", "red muscle block inside the thigh"),
    "分解成小颗粒的红色碎点": ("small red particles", "red particles", "breaking down into many small red particles"),
    "通向胸口手臂的虚线箭头": ("dotted arrow", "arrow toward the chest and the arms"),
    "虚线箭头": ("dotted arrow",),
    "红色碎点": ("red particles", "small red particles"),
    "红色肌肉": ("red muscle", "muscle drawn in red"),
    "自己大腿上被取走的一块肌肉": ("red muscle fibre", "slab of red muscle", "cut slab"),
    "白盘子": ("white plate",),
    "旁边的刀": ("kitchen knife", "knife"),
    "地铁车厢": ("subway carriage", "subway car"),
    "头顶的扶手": ("overhead rail",),
    "站着的打瞌睡的人": ("man standing", "standing with his shoulders slumped", "head nodding down"),
    "满座的乘客": ("other passengers seated", "seats around him occupied", "passengers seated around"),
    "沉重的门": ("heavy door",),
    "吃力的成年人": ("person in their fifties", "straining with both hands"),
    "旁边空着的盘子和蛋白粉罐": ("empty plate", "open jar of protein powder"),
    "躺在床上的老人": ("elderly person lying", "lying on a low bed"),
    "扶着肩膀的年轻人": ("arms under the older person", "younger person bending over"),
    "萎缩的肌肉束": ("red muscle fibres visibly shrunken", "shrunken red muscle"),
    "背对着的人": ("seen from behind", "back turned", "back to the viewer"),
    "塞进嘴里的手": ("hand raised to his mouth", "pushing a chip into", "to his mouth"),
    "藏在身后的薯片袋": ("snack bag", "hidden behind his back", "bag hidden"),
    "没动过的饭菜": ("untouched plate", "plate of untouched", "untouched home-cooked food"),
    "薯片袋": ("snack bag", "crinkly snack bag", "bag of chips"),
    "饭菜": ("plate of food", "untouched plate", "home-cooked food"),
    "瘦肉": ("lean meat", "piece of meat", "meat piece", "red meat"),
    "杯子": ("glass", "cup", "glass of water"),
    "水杯": ("glass of water", "water glass"),
    "水": ("water",),
    "人体轮廓": ("body outline", "human outline", "silhouette"),
    "盘子里": ("plate",),
    "薯片袋": ("snack bag", "bag of chips", "crinkly snack bag", "snack"),
    "零食袋": ("snack bag", "bag of snacks"),
    "零食": ("snack", "chip", "crisp", "bag of snacks"),
    "盘子": ("plate",),
    "饭": ("plate", "bowl", "rice", "food"),
    "指南": ("sheet", "document", "paper"),
}

# ── 中文载体 → 英文提示词里可能出现的词（补齐实测用到的全部）──
_CN_EN_HINTS_EXTRA = {
    "楼梯": ("stair", "staircase", "steps"),
    "扶手": ("handrail", "banister", "railing"),
    "拖鞋": ("slipper", "slippers"),
    "喇叭": ("loudspeaker", "speaker", "cone"),
    "声音线": ("sound line", "curved lines", "sound wave"),
    "空篮子": ("empty basket", "wire basket", "empty wire basket"),
    "伸进去空手": ("open palm", "empty hand", "empty fingers"),
    "陷进土里的脚印": ("dent", "hollow", "footprint"),
    "变细的小腿": ("thinning calf", "thin calf", "thin leg"),
    "手臂肌肉束": ("muscle bundle", "bundle of muscle", "muscle strands"),
    "搬向中心": ("carried inward", "toward the centre", "toward the center"),
    "红色按钮": ("red button", "button"),
    "树根纹样": ("tree root", "root pattern", "roots"),
    "圆鼓鼓的脂肪细胞": ("fat cell", "plump cell", "rounded sac"),
    "经过的手": ("hand passing", "passing hand"),
    "低电量": ("low battery", "battery icon", "empty battery", "low-power"),
    "旋到低档的开关": ("switch", "toggle", "dial"),
    "只亮一个的炉火": ("burner", "lit burner", "burners"),
    "被拧小的阀门": ("valve", "valve wheel"),
    "厨房秤": ("kitchen scale", "scale"),
    "褪色的照片": ("faded photograph", "faded photo", "photograph"),
    "地铁座位": ("subway seat", "train seat", "bench", "seats"),
    "打瞌睡的人": ("dozing", "chin dipping", "head nodding"),
    "镜子": ("mirror",),
    "变细的手臂": ("thin arm", "thinner arm"),
    "肌肉解剖图": ("anatomy poster", "muscle anatomy", "anatomical diagram"),
    "松掉的卷尺": ("measuring tape", "slack tape", "tape measure"),
    "被拧小的恒温器": ("thermostat", "dial"),
    "缩小的火苗": ("shrinking flame", "flame", "small flame"),
    "空盘子": ("empty plate", "untouched plate"),
    "纹丝不动的秤": ("scale", "stubborn number", "bathroom scale"),
    "被推开的饭碗": ("bowl", "pushed bowl"),
    "墙上的钟": ("wall clock", "clock"),
    "松垮的裤子": ("trousers", "loose trousers", "waistband"),
    "空衣架": ("empty hanger", "hanger"),
    "创可贴": ("plaster", "bandage"),
    "落灰的杠铃": ("barbell", "dumbbell"),
    "没被举起的杠铃": ("barbell", "bar"),
    "静止的肌纤维": ("muscle fibres", "muscle fibers", "muscle fibre"),
    "手绘曲线": ("curve", "drawn curve", "graph"),
    "三十岁处的顶点": ("peak", "crest", "highest point"),
    "同一扇门": ("same door", "heavy door", "door"),
    "两个人": ("two figures", "younger figure", "older"),
    "伸出去的两只手": ("two arms", "arms reaching", "reaching arms"),
    "掉落的蛋白块": ("protein cube", "falling cube", "cube"),
    "盖章文件": ("red seal", "official sheet", "printed sheet", "document"),
    "手指指着的一行数字": ("pointing", "index finger", "marked line"),
    "蛋白粉罐": ("protein powder", "jar of protein", "jar"),
    "水杯": ("glass of water", "glass"),
    "坐在桌边的母亲": ("elderly woman", "older woman", "mother"),
    "抓住门框的手": ("doorframe", "door frame", "gripping"),
    "倒下的助行器": ("walking frame", "walker", "tipped"),
    "躺着的老人": ("elderly person", "older person", "lying"),
    "扶着他的年轻人": ("younger person", "helper", "caregiver"),
    "四个首尾相接的箭头": ("four arrows", "closed loop", "arrows"),
    "年轻人和老年人的对照": ("young man", "older man", "same man"),
    "咸菜": ("pickled", "pickles", "pickle"),
    "白粥": ("porridge", "congee", "bowl of porridge"),
    "迟疑的手": ("hovering hand", "hesitating hand", "suspended hand"),
    "家常饭菜": ("home-cooked food", "plate of food", "food"),
    "肌少症": ("muscle",),
    "卫健委": ("seal", "official sheet"),
    # ⚠️ assembly → 工业词
    "合成": ("new tissue", "building up", "muscle fibre", "muscle fiber",
             "fibre joining", "fiber joining"),
    "肠胃": ("stomach", "intestine"),
    "卧床": ("bed", "couch", "lying"),
    "骨折": ("cast", "bandage", "plaster"),
    "肌肉": ("muscle", "muscle fibre", "muscle fiber", "bicep", "tricep",
             "muscle bundle", "muscle mass", "muscle amount", "red muscle",
             "lean meat", "red muscle tissue"),
    "蛋白": ("protein",),
}
_CN_EN_HINTS = {**_CN_EN_HINTS, **_CN_EN_HINTS_EXTRA}



def _carrier_is_invisible(carrier: str) -> list[str]:
    """carrier 是否只声明了抽象概念（画不出来）。"""
    words = _visible_words(carrier)
    return [w for w in words if w in INVISIBLE_CARRIERS]


def _carrier_matches_literal(cn_carriers: list[str], panel: dict) -> bool:
    """中文载体的直译词是否就是提示词里画的东西。"""
    prompt_low = " ".join(str(panel.get(f, "")) for f in CARRIER_FIELDS).lower()
    for c in cn_carriers:
        # 🔴 L2 优先 → L1 → 旧表
        for table in (_L2_LEX, _L1_LEX, _CN_EN_HINTS):
            for en in table.get(c, ()):
                if en in prompt_low:
                    return True
    return False


# ══════════════════════════════════════════════════════════════
# 🔴 2026-12-09 新增：抽象过程的「机制信号」检查
# ══════════════════════════════════════════════════════════════
#
# 为什么不用词映射：
#   「消耗」不是一个物体，没有唯一的视觉物。
#   映射到 burner/gauge/meter → 提示词被迫写工业词 → 画面变车间。
#
# 正确的检查方式：**问画面有没有表达出这个过程**
#   过程 = 画面里必须有「变化」的痕迹（对比/增减/方向/状态转换）
#
# 用法：
#   ① meaning 里出现某个过程词（正则）
#   ② 画面提示词里必须出现该过程的「机制信号」之一
#   ③ 没有 → 报「这个过程在画面里看不出来」
#
# ⚠️ 信号词只写「画面语言」，不写具体物体 ——
#    写具体物就又变成词映射，又会诱导出奇怪的画法。

# ⚠️ 词组必须够长/够准 —— 单字（多、流、掉）会匹配到大量无关语境：
#    「吃再多也存不住」里的"多"是"多存不住"，不是增加过程；
#    「哪最多呢」里的"多"是面积大，不是增加过程。
#    实测：粗正则误报 15/51 格，比没有检查更糟。
_PROCESS_RULES = {
    # ── 减少类 ───────────────────────────────────────────
    "减少了|减少了点|被削|被砍|被拆|被抽|拆走|抽走|流失掉|一点一点变少|"
    "变瘦|变薄|变小|少了|减少|降低|下降|削掉|砍掉|拆掉|抽掉|掏空|"
    "减少一截|压低一节|拧到最小|开省电|省电模式":
        ("smaller", "thinner", "reduced", "less", "faded", "faded out",
         "declining", "falling", "dropping", "curving down", "curve",
         "step down", "descending", "shrinking", "wasting away", "shorter",
         "hollow", "hollowed out", "missing", "torn down", "drawn down",
         "turned down", "low", "lowered", "shrunk", "chip", "chipped away",
         "used up", "tick mark", "empty", "down arrow", "arrow pointing down",
         "decreasing", "fewer", "not empty",
         # 🔴 2026-12-09 补：渐变式减少的信号（原来只认 faded，
         #    "fading from red to pale grey" 这种画法会被误判为没画出来）
         "fading", "paler", "losing", "slimmer", "less muscle",
         "broken down", "breaking down", "thinner than"),
    # ── 增加类 ───────────────────────────────────────────
    "涨回来|存成脂肪|存起来|堆起来|长回来|补上|增加|上升|加厚|变粗|"
    "变宽|变大|增厚|鼓起来|更多了|多了一层":
        ("more", "growing", "grew", "building up", "joining", "joined",
         "rising", "curve up", "step up", "ascending", "regrowing",
         "rebuilt", "back", "bounce", "springs back", "returns",
         "full", "filled", "thicker", "wider", "bigger", "up arrow",
         "arrow pointing up", "adding", "added", "accumulated", "heaped"),
    # ── 持续/未停类 ──────────────────────────────────────
    "不会停机|不会停|不停机|继续在|仍然在|还在跳|还在动|维持着":
        ("still", "keeps", "continues", "beating", "moving", "motion marks",
         "working", "running", "heartbeat", "pulse",
         "ongoing", "unchanged", "not empty", "steady"),
    # ── 对比类 ───────────────────────────────────────────
    "一个满|一个空|对比|相比|区别在于|不同于|而脂肪":
        ("compared", "beside", "while", "whereas", "split", "side by side",
         "one full", "one empty", "left", "right", "contrast"),
    # ── 转移/流向类 ───────────────────────────────────────
    "流向|流入|供给|提供能量|送到|进入心脏|转化为|从大腿肌肉里":
        ("arrow", "travelling", "travelling towards", "flowing", "into",
         "moving towards", "carried", "carried into", "reaching the heart",
         "delivered", "feeds", "supplying",
         "towards", "reaching", "passing", "moving into"),
}

# 画面提示词里用于匹配的字段
_PROMPT_FIELDS = ("subject", "action", "posture", "relationship",
                  "environment", "emotion_visual", "visual_analogy")


def _process_signals(meaning: str) -> list[tuple[str, tuple[str, ...]]]:
    """meaning 里命中哪些过程词 → 需要哪些机制信号。"""
    out = []
    for pat, signals in _PROCESS_RULES.items():
        if re.search(pat, meaning or ""):
            out.append((pat, signals))
    return out


# 🔴 2026-12-09：否定语境 —— 「身体不会说明天补上」里的「补上」
#    不是在要求画面表现「涨回来」。
_NEG = ("不会", "不能", "没有", "不再", "别", "无需", "不是", "没法", "未能")

# 🔴 2026-12-09 用户指正后新增：这些词在科普画面里几乎都是错的
#    （把体内生理过程画成了外科手术）。
#    例："蛋白块被从大腿肌肉里抽出来" —— 实际是体内分解成氨基酸。
_DANGER_VISUAL = (
    "pulled out", "pull out", "pulling out", "pulled away", "dragged out",
    "cut out", "cut off", "cut away", "cutting into", "chopped", "chop",
    "knife", "blade", "scalpel", "scissors", "surgery", "surgical",
    "excised", "extracted", "carve", "carved", "slice", "sliced",
    "amputat", "severed", "harvested", "torn out", "lifted out",
    "removed from", "chipped away", "trimmed away", "being pulled",
    "drifting off", "flying off", "falling away", "coming off the body",
)


def _in_negated_context(text: str, kw: str) -> bool:
    """关键词前 6 个字内出现否定词 → 属于否定语境，跳过。"""
    for m in re.finditer(re.escape(kw), text):
        left = text[max(0, m.start() - 6):m.start()]
        if any(n in left for n in _NEG):
            return True
    return False


def _process_visible(meaning: str, panel: dict) -> list[str]:
    """返回「meaning 提到、但画面看不出」的过程。

    🔴 2026-12-09：跳过否定语境（实测幕3格3「身体不会等明天补上」
       里的「补上」被当成要画「涨回来」→ 误报）。
    """
    blob = " ".join(str(panel.get(f, "")) for f in _PROMPT_FIELDS).lower()
    missing = []
    for pat, signals in _process_signals(meaning):
        kws = [k for k in pat.split("|") if k]
        hit_kw = next((k for k in kws if k in meaning), None)
        if hit_kw and _in_negated_context(meaning, hit_kw):
            continue          # 否定语境 → 不要求画面表现
        if not any(sig in blob for sig in signals):
            missing.append(pat.split("|")[0])
    return missing


# ── 结论里的关键实体（名词性概念）→ 必须有可视化对应物 ──



def _key_entities(text: str) -> list[str]:
    """从 meaning 里挑出「必须被画面承载」的关键实体。

    🔴 2026-12-09：实体范围由**本工程的 L2 词典**决定，
       不再是代码里硬编码的全局表。
       → 换文案自动换检查范围，不会有"上一个领域的映射"来误导。
    """
    out: list[str] = []
    for ent in _known_entities():
        if ent in (text or "") and ent not in out:
            out.append(ent)
    return out


# ── 隐含表达：画面里没直接画这个实体，但画了能代表它的东西 ──
#   例：meaning 说「肌肉量到顶后下降」，画面画的是一条下降曲线
#       —— 曲线隐含表达了肌肉量，不该判"没画肌肉"。
# ⚠️ 只放「专属性强」的词。



def _entity_visible(entity: str, prompt_low: str, carrier: str) -> bool:
    """
    这个实体在画面提示词里有没有被画出来（或被隐含表达）。

    ⚠️ **专属性检查**：一个实体的画面证据不能是「别的实体的证据」。
    实测事故：hints["肌肉"] 里含 "protein"，于是画面写了
    "protein-rich food" 就被判定「画了肌肉」—— 但那是食物，不是肌肉。
    所以判定时**排除其他实体独有的 hint**。
    """
    if entity in prompt_low:
        return True
    own = set(_domain_hints(entity))
    # implied 兜底也算（隐含表达）
    for k, v in (WORK_IMPLIED or {}).items():
        if k == entity:
            own |= set(v)

    # 别的实体也用到的 hint —— 属于「歧义 hint」。
    #
    # ⚠️ 关键：**只有「语义重叠」的实体才互斥**。
    #    「protein」既是肌肉的线索也是蛋白质的线索 → 真歧义，必须排除。
    #    「stomach」既是胃的线索也是消化/吸收的线索 → 其实是同义，
    #    不该判歧义（实测按「字符串出现过」判歧义，
    #    把 stomach 判成歧义，导致画了胃的格子被误杀）。
    same_group = _SAME_SENSE.get(entity, ())
    ambiguous: set[str] = set()
    for other in _known_entities():
        if other == entity or other not in same_group:
            continue
        ambiguous |= set(_domain_hints(other))

    # ① 独占 hint —— 出现即证明画了这个实体
    exclusive = own - ambiguous
    for en in exclusive:
        if en in prompt_low:
            return True

    # ② 歧义 hint —— 需要额外佐证：
    #    · 提示词里出现该实体的中文名
    #    · 或 carrier 明确声明了它（carrier 是 agent 自己填的，可信）
    #    · 或同一提示词里还有另一个独占实体形成组合证据
    carrier_low = (carrier or "").lower()
    if entity in prompt_low:
        return True
    for cn, ens in _CN_EN_HINTS.items():
        if cn == entity:
            for en in ens:
                if en in prompt_low:
                    return True
    for en in own & ambiguous:
        if en in carrier_low:
            return True
    # 组合证据：歧义 hint + 另一个实体的独占 hint 同时出现
    for en in own & ambiguous:
        if en in prompt_low and exclusive and any(
                x in prompt_low for x in exclusive):
            return True
    return False

    # 中文载体 → 英文提示词（中文载体是 agent 自己声明的，可信度高）
    for cn, ens in _CN_EN_HINTS.items():
        if cn == entity:
            for en in ens:
                if en in prompt_low:
                    return True
    return False


def _phrase_overlap(meaning: str, text: str) -> float:
    """
    meaning 与原文的「连续短语」重合度。

    meaning 常是原文的片段重排或口语化改写：
      meaning「力气也跟着没了」      原文「力气也跟着没了」→ 全命中
      meaning「现在开始给自己补充足够的身体原材料」
             原文「所以现在开始给自己补充足够的身体原材料」→ 全命中
      meaning「身体以为是遇到了灾难」
             原文「它只会认为你可能是遇到了什么灾难了」→ 「灾难」命中

    ⚠️ 判定用**最长连续命中片段**而不是 n-gram 覆盖率：
       meaning 后面往往接形象化描述（「爬两层楼就得扶栏杆喘」），
       那部分不在原文里，压低覆盖率 → 误判「找不到依据」。
       所以只要**有一段连续 ≥3 字在原文里**，就认为有依据。
    """
    s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", meaning or "")
    if len(s) < 3:
        return 0.0
    t = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", text or "")
    best = 0
    for i in range(len(s)):
        for size in range(min(8, len(s) - i), 2, -1):
            if s[i:i + size] in t:
                best = max(best, size)
                break
    # 归一到 0~1：命中 4 字算满分，3 字算 0.7（够依据但别过度放行）
    if best >= 4:
        return 1.0
    if best == 3:
        return 0.7
    return 0.0


# ── 语义重叠组：组内实体的画面线索互为歧义 ──
#    组外实体的线索即使字符串相同，也不算歧义
_SAME_SENSE = {
    "肌肉": ("蛋白",),          # muscle / protein 容易混
    "蛋白": ("肌肉",),
    "脂肪": ("肌肉",),
    "水份": ("体重",),
}


# ══════════════════════════════════════════════════════════════
#  插画师视角检查（V4 新增）
#
#  语义关卡只能查「字段有没有画到」，查不出两类真实事故：
#    ① 方向反了 —— 文案说「恢复吃饭」画面画「推开饭碗」
#    ② 字段打架 —— subject 说冰箱、posture 说篮子
#  这两条是 2026-12-08 用户审图发现后补的。
# ══════════════════════════════════════════════════════════════

# ── ① 方向词对照：文案里的方向 ↔ 画面里必须出现的方向 ──
#    格式：meaning 关键词 → (必须出现, 禁止出现)
#    「必须出现」任一命中即可；「禁止出现」命中就报错。
_DIRECTION_RULES = (
    # 抢座 / 站着都能睡着 → 站着（坐着是反的）
    (("抢座", "抢不到座", "站着都能睡着", "站着", "站都站不住"),
     ("standing", "stand", "subway carriage"),
     ("sitting on a bench", "sitting on the bench", "dozing off on a subway bench",
      "seated on the bench")),
    # 恢复吃饭 / 重新吃 → 吃（推开是反的）
    (("恢复正常吃饭", "重新吃", "开始吃"), ("eating", "chopsticks", "mouth"),
     ("pushing", "push away", "pushed away", "rejecting", "pushing a bowl away")),
    # 偷吃 → 手往嘴里塞
    (("偷吃",), ("mouth",), ()),
    # 恢复 / 涨回来 → 变胖的裤子
    (("涨回来", "反弹"), ("loose", "gaping", "waistband"), ()),
)

# ── ② 字段一致性：互斥场景实体 ──
#    ⚠️ 只查**真冲突**：subject 说 couch 而 posture 说 bed（同一件家具两个说法）。
#       早期版本查的是「subject 有 table，其他字段没再说 table」——
#       那是误报：同一画面不需要每个字段复述同一元素。
#    所以规则改成「一组互斥实体里，subject 和其他字段出现了不同的那个」。
_MUTEX_SCENES = (
    ("couch", "sofa", "bed"),
    ("bed", "couch", "sofa"),
    ("desk", "table", "counter"),
    ("table", "desk", "counter"),
    ("counter", "table", "desk"),
    ("basket", "shelf", "refrigerator"),
    ("shelf", "basket", "refrigerator"),
    ("refrigerator", "shelf", "basket"),
    ("subway", "carriage"),
    ("gym", "kitchen"),
)


def check_direction(meaning: str, prompt_low: str) -> list[str]:
    """检查画面方向与文案方向是否一致。"""
    problems = []
    for keys, must, forbid in _DIRECTION_RULES:
        if not any(k in meaning for k in keys):
            continue
        if must and not any(m in prompt_low for m in must):
            problems.append(
                f"方向不对：文案说「{'/'.join(keys)}」，但画面里没出现「{must[0]}」")
        for f in forbid:
            if f in prompt_low:
                problems.append(
                    f"方向反了：文案说「{'/'.join(keys)}」，画面却画了「{f}」")
    return problems


def check_field_consistency(p: dict) -> list[str]:
    """
    检查各字段描述的是不是同一个画面。

    真冲突 = 互斥实体组里，subject 和其他字段出现了**不同的那个**。
    例：subject 说 couch、posture 说 bed —— 模型拿到两个矛盾画面。
    """
    problems = []
    subj = str(p.get("subject", "")).lower()
    rest = " ".join(str(p.get(f, "")) for f in
                    ("action", "posture", "relationship", "emotion_visual")).lower()
    for group in _MUTEX_SCENES:
        # 🔴 2026-12-22 修：必须按**整词**匹配，不能用子串。
        #    实测事故：subject 写 "counter"、action 写 "blister pack of tablets"
        #    ⇒ 子串 "table" 命中 "tab**lets**" ⇒ 误报「字段打架：counter vs table」。
        #    真实画面里 counter 和 tablets 毫不冲突。
        def _has(words: str, w: str) -> bool:
            return re.search(r"\b" + re.escape(w) + r"\b", words) is not None
        in_subj = [g for g in group if _has(subj, g)]
        in_rest = [g for g in group if _has(rest, g)]
        if in_subj and in_rest:
            clash = [g for g in in_rest if g not in in_subj]
            if clash:
                problems.append(
                    f"字段打架：subject 说的是「{'/'.join(in_subj)}」，"
                    f"其他字段却出现「{'/'.join(clash)}」—— "
                    f"模型会拿到两个互相矛盾的画面")
    return problems



# ══════════════════════════════════════════════════════════════
#  ③ 朝向正面性（2026-12-08 用户连拒 3 版后加）
#
#  事故：第 1 幕第 3 格写「his back to his wife」→ 模型把「背」绑到观众身上，
#        画成背对镜头。用户连拒 3 版：「男人全身正面面对观众」。
#
#  根因：**否定式朝向描述对扩散模型无效**。
#        「背对老婆」没有指定参照系，模型默认参照系=观众。
#        必须正面写：facing the viewer / full frontal view / chest square to the camera。
#
#  规则：画面里如果出现「人物朝向观众」的语义，
#        subject 必须含正面朝向词，且不得含把观众当被背对象的词。
# ══════════════════════════════════════════════════════════════

# 正面朝向词 —— 出现即认为「这个人是正面朝观众的」
_FRONTAL_FACING = (
    "facing the viewer", "facing the camera", "square to the camera",
    "full frontal view", "frontal view", "front view",
    "chest and both shoulders square", "chest facing forward",
    "face fully visible", "full body facing the viewer",
    "正面", "面向观众",
)

# 把观众当被背对象的词 —— 出现即与正面朝向矛盾
_BACK_TO_VIEWER = (
    "back to the viewer", "back turned to the viewer", "seen from behind",
    "back facing the viewer", "back to the camera", "facing away from the viewer",
    "back turned away from the viewer", "over the shoulder from behind",
    "背对镜头", "背对观众", "背面朝",
)

# 允许的否定式：背对的是**画面里的另一个人**，不是观众
_BACK_TO_OTHER_PERSON = (
    "back to his wife", "back to the door", "back toward the door",
    "his back is toward the door", "back to the counter",
)


def check_facing(p: dict) -> list[str]:
    """
    检查人物朝向描述是否自洽。

    ① subject 含「背对观众」的词 → 直接报错
    ② subject 含正面朝向词，但 relationship 又说「背对观众」→ 报错
    """
    problems = []
    fields = {k: str(p.get(k, "") or "").lower()
              for k in ("subject", "action", "posture", "relationship",
                        "emotion_visual")}
    subj = fields["subject"]

    # ① subject 里出现「背对观众」
    for bad in _BACK_TO_VIEWER:
        if bad in subj:
            problems.append(
                f"朝向写反了：subject 里出现「{bad}」—— "
                f"要正面朝向观众就写 facing the viewer / full frontal view，"
                f"不要用否定式描述（模型会把「背」绑到观众身上）")

    # ② subject 正面，但其他字段说背对观众
    frontal = any(f in subj for f in _FRONTAL_FACING)
    if frontal:
        for k in ("action", "posture", "relationship", "emotion_visual"):
            v = fields[k]
            for bad in _BACK_TO_VIEWER:
                if bad in v:
                    # 排除「背对的是另一个人」
                    ok = any(good in v for good in _BACK_TO_OTHER_PERSON)
                    if not ok:
                        problems.append(
                            f"朝向自相矛盾：subject 说正面面对观众，"
                            f"但 {k} 里出现「{bad}」")
    return problems



# 过程类 WARN 的收集池
WARNINGS_OUT: list[str] = []


def check_entry(entry: dict, idx: int) -> list[str]:
    """检查一格，返回问题列表。"""
    tag = f"第{idx}幕"
    problems: list[str] = []
    text = str(entry.get("text", ""))
    panels = entry.get("panels") or []
    meanings: list[set[str]] = []

    for j, p in enumerate(panels, 1):
        ptag = f"{tag} 第{j}格"
        meaning = str(p.get("meaning", "")).strip()
        carrier = str(p.get("carrier", "")).strip()

        # ⓪ 危险词：把体内生理过程画成外科手术（2026-12-09 用户指正后新增）
        blob_en = " ".join(str(p.get(f, "")) for f in _PROMPT_FIELDS).lower()
        danger = []
        for d in _DANGER_VISUAL:
            # 🔴 2026-12-22 修：整词匹配。
            #    实测事故："chopsticks"（筷子）里含 "chop" ⇒ 被判成「用刀割」。
            #    筷子是**餐具**，跟外科手术毫无关系。
            if re.search(r"\b" + re.escape(d) + r"\b", blob_en):
                danger.append(d)
        if danger:
            problems.append(
                f"{ptag} ⚠️ 提示词含「取出体外/割切」类词 {danger} —— "
                f"「取肌肉/拆肌肉」是**体内分解成氨基酸**，"
                f"不是抽出体外、不是用刀割。改成：肌肉变细 + 碎片在体内沿箭头流动")

        # ① 两个必填字段
        if not meaning:
            problems.append(
                f"{ptag} 缺 meaning（这格要传递的结论）—— "
                f"不许留空，必须写清观众看完该懂什么")
            continue
        if not carrier:
            problems.append(
                f"{ptag} 缺 carrier（画面里承载这个结论的具体物）—— "
                f"不许留空，必须写出画面里到底是什么在表达它")
            continue

        # ② meaning 必须能在原文案里找到依据
        #
        #    判定方式：**关键实体命中**（首选）+ 长词块命中（辅）。
        #    不用 n-gram 分词覆盖率 —— 中文分块跟原文对不齐，
        #    「掉的是肌肉不是脂肪」在原文「掉的不一定是你想减掉的肥肉肉而已，
        #    掉的更多的是水份和肌肉」里覆盖率只有 3%，纯属误判。
        m_terms = _content_terms(meaning)
        if not m_terms:
            problems.append(f"{ptag} meaning 里没有有效实词")
        else:
            text_terms = _key_terms(text)
            long_terms = {t for t in m_terms if len(t) >= 3}
            hit_long = {t for t in long_terms if t in text_terms}
            ents = _key_entities(meaning)
            hit_ents = [e for e in ents if e in text]
            # ③ 连续短语命中（权重最高）
            #    meaning 常是原文的片段重排/口语化改写，
            #    「力气也跟着没了」在原文里一字不差 → 直接判定有依据。
            #    分词覆盖率对这种改写极不友好，所以先用连续短语兜底。
            phrase_hit = _phrase_overlap(meaning, text)
            ok = (phrase_hit >= 0.34) or \
                 (len(hit_ents) >= 1 and len(hit_ents) >= len(ents) * 0.5) or \
                 (long_terms and len(hit_long) / len(long_terms) >= 0.34)
            if not ok:
                problems.append(
                    f"{ptag} meaning「{meaning[:34]}」在原文案里找不到依据"
                    f"（关键实体命中 {len(hit_ents)}/{len(ents)}，"
                    f"长词块命中 {len(hit_long)}/{len(long_terms)}）—— "
                    f"要么结论是编的，要么措辞离原文太远")

        # ③ carrier 必须是画得出来的东西
        inv = _carrier_is_invisible(carrier)
        if inv:
            problems.append(
                f"{ptag} carrier「{carrier[:30]}」含画不出来的抽象概念"
                f"（{'/'.join(inv[:3])}）—— "
                f"必须换成具体可见的物（秤、水滴、肌肉纤维、拐杖…）")

        # ④ carrier 必须真的出现在画面提示词里
        if not _carrier_in_prompt(carrier, p):
            problems.append(
                f"{ptag} carrier「{carrier[:30]}」在画面提示词里找不到 —— "
                f"嘴上说用它承载，画里根本没画这个东西")

        # ⑤ 字面搬运检测
        #    meaning 的实词若几乎全能在该格 subject/action 里逐字找到，
        #    说明只是把文案字面翻译成画面，没有形象化。
        #
        #    ⚠️ 两边语言不同（meaning 中文 / 提示词英文）时，中文子串匹配
        #    必然落空 → 会漏掉最常见的「中文结论 + 英文提示词」这一形态。
        #    所以额外加一条英文侧的检测：
        #    carrier 声明的承载物 == 提示词里画的东西，说明没做形象化转换。
        no_fig = bool(p.get("no_figure"))
        analogy = str(p.get("visual_analogy", "")).strip()
        if not no_fig and not analogy:
            prompt_cn = str(p.get("subject", "")) + str(p.get("action", ""))
            literal = {t for t in m_terms if t in prompt_cn}
            if m_terms and len(literal) / len(m_terms) >= 0.6:
                problems.append(
                    f"{ptag} ⚠️ 疑似字面搬运：meaning 的实词 "
                    f"{len(literal)}/{len(m_terms)} 直接出现在画面提示词里 —— "
                    f"画面只是把文案字面画出来，读者读不出结论。"
                    f"请换用形象载体，或补 visual_analogy 说明怎么承载")

        # ⑤b 载体即字面：carrier 就是文案里那个词本身，没有形象化
        #     例：文案说「补充蛋白粉」，载体写「protein powder」
        #         → 画面只是把文案里的名词画出来，观众得不到新信息。
        if not no_fig and not analogy:
            cn_carrier = re.findall(r"[\u4e00-\u9fa5]{2,}", carrier)
            if cn_carrier:
                # 中文载体词若在原文案里原样出现，且提示词里也是它的直译，
                # 判定为「照着文案名词画」—— 必须补 visual_analogy
                text_cn = text
                hit = [c for c in cn_carrier if c in text_cn]
                # 🔴 2026-12-09：必须是**所有**载体词都照抄才算「照抄」。
                #    原来只要有一个词照抄就报 —— 实测幕9格3 载体
                #    「男人、地铁、红肌肉、蛋白块」只有「地铁」照抄，
                #    但「红肌肉/蛋白块」是新增信息，不该报。
                all_literal = bool(cn_carrier) and len(hit) == len(cn_carrier)
                if all_literal and _carrier_matches_literal(cn_carriers, p):
                    problems.append(
                        f"{ptag} ⚠️ 载体照抄文案名词（{'/'.join(hit[:3])}）—— "
                        f"把文案里的东西直接画出来，读者得不到新信息。"
                        f"请换一个能讲清机制的形象载体，"
                        f"或补 visual_analogy 写清怎么承载")

        meanings.append(_key_terms(meaning))

        # ⑤c ⭐ 关键实体覆盖（本关卡最有价值的一条）
        #     meaning 里点名的关键实体，画面里必须有对应物。
        #     例：meaning 说「掉的是水份和肌肉」→ 画面里必须真的画到肌肉。
        #         如果画面只有「秤+水滴+薯片渣」，读者永远看不出"肌肉没了"。
        #     这是 2026-12-07 第 1 幕第 2 格废图的真正病根。
        # 🔴 2026-12-09：过程类检查（机制信号），不再用词映射
        # ⚠️ 只报 WARN 不阻断 —— 实测误报率 ~70%（否定语境 + 同义表达太多）。
        #    一个高误报的阻断检查比没有检查更糟：它会逼人改本来正确的提示词，
        #    那正是当初把画面带进工业车间的机制。
        missing_proc = _process_visible(meaning, p)
        if missing_proc:
            WARNINGS_OUT.append(
                f"{ptag} ⚠️ 过程可能看不出来：{', '.join(missing_proc)}"
                f" —— meaning「{meaning[:26]}」提到过程，"
                f"但画面提示词里没找到对应的变化痕迹。"
                f"（自检：减/增/持续/对比/转移 是否有对比、增减、箭头、状态变化）")

        key_entities = _key_entities(meaning)
        if key_entities:
            prompt_low = " ".join(str(p.get(f, ""))
                                   for f in SUBJECT_FIELDS).lower()
            missing = [e for e in key_entities
                       if not _entity_visible(e, prompt_low, carrier)]
            if missing:
                problems.append(
                    f"{ptag} ⭐ 结论的关键实体在画面里没有对应物："
                    f"{'、'.join(missing[:4])} —— "
                    f"meaning 说的是「{meaning[:26]}」，但画面里没画出承载这个"
                    f"结论的东西，观众读不懂。"
                    f"请改载体（换成能讲清机制的物），"
                    f"或让提示词真的把这个物画出来")

        # 方向检查要看**全部**画面字段（含 relationship）——
        # 因为「推开的饭碗」可能只写在 action 里。
        prompt_low_all = " ".join(str(p.get(f, ""))
                                   for f in CARRIER_FIELDS).lower()

        # ⑤d ⭐ 方向一致性（2026-12-08 用户审图后补）
        #     文案说「恢复吃饭」画面画「推开饭碗」—— 结论完全反了，
        #     观众读到的跟文案相反。语义关卡查不出这种错，
        #     因为字段都「画到了」，只是方向不对。
        for prob in check_direction(meaning, prompt_low_all):
            problems.append(f"{ptag} ⭐ {prob}")

        # ⑤e ⭐ 字段一致性（2026-12-08 用户审图后补）
        #     subject 说冰箱、posture 说篮子 —— 模型拿到两个矛盾画面。
        for prob in check_field_consistency(p):
            problems.append(f"{ptag} ⭐ {prob}")

        # ⑤f ⭐ 朝向正面性（2026-12-08 用户连拒 3 版后加）
        #     「背对老婆」被模型理解成「背对镜头」→ 必须正面写朝向。
        for prob in check_facing(p):
            problems.append(f"{ptag} ⭐ {prob}")

    # ⑥ 同幕各格 meaning 不能高度重合
    for a in range(len(meanings)):
        for b in range(a + 1, len(meanings)):
            if not meanings[a] or not meanings[b]:
                continue
            inter = meanings[a] & meanings[b]
            union = meanings[a] | meanings[b]
            if union and len(inter) / len(union) >= 0.6:
                problems.append(
                    f"{tag} 第{a+1}格与第{b+1}格的 meaning 高度重合"
                    f"（重合度 {len(inter)/len(union):.0%}）—— "
                    f"三格要传递三个不同的结论，不能画成一幅图")

    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="语义审查关卡（出图前硬门禁）")
    ap.add_argument("--work", required=True, help="work 目录")
    ap.add_argument("--quiet", action="store_true", help="只报结论")
    args = ap.parse_args(argv)

    work = Path(args.work)
    src = work / "prompts.source.json"
    if not src.exists():
        print(f"[err] 缺 {src} —— 先跑 wb.py prompts", file=sys.stderr)
        return 2

    # 🔴 2026-12-09：加载三层词典（L1 通用 + L2 工程，L2 优先）
    l1, l2 = _load_lexicons(work)
    if not l2:
        print("[warn] ⚠️ 本工程没有 lexicon.json —— 实体检查将只覆盖 L2 已定义的，"
              "换文案请跑 scripts/make_lexicon.py --work <work>", file=sys.stderr)

    try:
        data = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[err] 读不了 {src}: {e}", file=sys.stderr)
        return 2

    entries = data.get("entries") or []
    if not entries:
        print("[err] prompts.source.json 里没有 entries", file=sys.stderr)
        return 2

    all_problems: list[str] = []
    stat = {"panels": 0, "meaning": 0, "carrier": 0, "analogy": 0}
    for i, e in enumerate(entries, 1):
        stat["panels"] += len(e.get("panels") or [])
        for p in (e.get("panels") or []):
            if str(p.get("meaning", "")).strip():
                stat["meaning"] += 1
            if str(p.get("carrier", "")).strip():
                stat["carrier"] += 1
            if str(p.get("visual_analogy", "")).strip():
                stat["analogy"] += 1
        all_problems += check_entry(e, i)

    if not args.quiet:
        print("=" * 72)
        print("语义审查关卡 —— 出图前必过")
        print("=" * 72)
        print(f"  幕数 {len(entries)}｜格数 {stat['panels']}")
        print(f"  填了 meaning 的格: {stat['meaning']}/{stat['panels']}")
        print(f"  填了 carrier 的格: {stat['carrier']}/{stat['panels']}")
        print(f"  声明 visual_analogy 的格: {stat['analogy']}")
        print(f"  词典: L1通用 {len(l1)} 条 | L2工程 {len(l2)} 条"
              f"（实体检查范围 = L2）")
        print()

    if WARNINGS_OUT:
        print(f"[warn] {len(WARNINGS_OUT)} 处提示（不阻断出图，自查用）：")
        for w in WARNINGS_OUT:
            print(f"  - {w}")
        print()

    if all_problems:
        print(f"[FAIL] 发现 {len(all_problems)} 处语义问题：")
        for p in all_problems:
            print(f"  - {p}")
        print()
        print("✗ 语义不过 —— 不许出图。改完重跑：")
        print(f"  .venv/bin/python scripts/check_semantic.py --work {work}")
        return 1

    print()
    print("✓ 语义审查通过 —— 可以出图")
    print("  ⚠️ 下一关：第 1 幕探针图必须先发用户确认（见 check_approval.py）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
