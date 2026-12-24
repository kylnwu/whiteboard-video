#!/usr/bin/env python3
"""
whiteboard-video — 绘图风格模板库（加载 / 校验 / 拼装）

═══════════════════════════════════════════════════════════════
为什么要有这个模块
═══════════════════════════════════════════════════════════════
原来 `gen_image.py` 里有一段硬编码的 `STYLE_RULES`（米黄纸 + 深灰铅笔 +
Notion 风格）。所有 prompt 都用它，所以：
  1. 画面风格**单调**（指出：「线稿图的风格比较单调，
     不够丰富多彩」）
  2. 换风格要改代码，不是配置

现在风格抽成**模板库** `templates/styles.json`，每套模板 = 
  style + palette + rendering + 背景色 + 墨色 + 英文 prompt 片段
agent 读完文案**选一套**，本条文案所有 panel 用同一套 → 风格一致。

═══════════════════════════════════════════════════════════════
⚠️ 硬约束：浅底 + 深主体
═══════════════════════════════════════════════════════════════
这条不是审美偏好，是**从渲染器源码反推出来的物理约束**：

`vendor/render/render_stream_whiteboard.py`：
    self.thresh_map = cv2.adaptiveThreshold(gray, 255, ..., 15, 10)
    self.ink_pixels = self.thresh_map < cfg.ink_threshold

渲染器用**自适应阈值**找暗像素当「墨迹」。底深主体浅（比如黑板粉笔、
夜景）的话，阈值找不到主体 → 笔迹为空 → 画出来是空白。

所以模板库**只收录浅底风格**，深底的（chalkboard / dark-atmospheric /
mondo）一律不进库。

另外两个约束：
  · `background` 要接近 `canvas`，否则 `_match_original_background()`
    把背景换成画布底色时边缘会有色差。
  · 墨迹阶段铺原图灰度（黑），上色阶段 `_color_stamp` 用**原图颜色**
    刷回去 → 主体区域的原图颜色会被保留，所以彩色风格是可行的。

用法：
    from style_templates import load_templates, pick_template, build_style_prompt
    tpls = load_templates()
    tpl = pick_template(tpls, "wb-vector-flat")
    p = build_style_prompt(tpl, panels=True)
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent

# 🔴 项目级风格模板覆盖（2026-12-22）
#    场景：某篇文案必须画某个角色（比如「医生」），但全局 character_sheet
#    因为别的项目的事故把该角色整个禁掉了（"no one is a doctor"）。
#    ⇒ 不能改全局文件（会污染其它项目），只能**本项目覆盖**。
#    做法：把 templates/styles.json 复制到 work/<proj>/styles.local.json，
#    改 character_sheet，再 WHITEBOARD_STYLES_FILE=... 指过去。
#    单一真源：全局文件仍是默认；覆盖文件只在本项目生效。
TEMPLATES_FILE = Path(
    os.environ.get("WHITEBOARD_STYLES_FILE")
    or SCRIPT_DIR.parent / "templates" / "styles.json"
).resolve()

# 必须是浅底（亮度阈值）—— 深底风格渲染器画不出笔迹
_MIN_BG_LUMA = 150


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"非法颜色: {h}")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _luma(h: str) -> float:
    r, g, b = _hex_to_rgb(h)
    return 0.299 * r + 0.587 * g + 0.114 * b


REQUIRED_FIELDS = (
    "id", "name", "fit", "style", "palette", "rendering",
    "background", "canvas", "ink", "prompt", "negative_extra", "line_weight",
    # ⚠️ line_art 必填 —— 它决定这套风格**渲染出来是白板线稿还是彩色手绘**。
    # 「先保留10套各自的风格特点」——
    #    所以这个约束必须按风格分级，不能是全局的。
    "line_art",
)

# ⚠️ moods 是**选型的实际依据**，必须有 —— 少了它自动选型会永远兜底。
#    moods 为空数组也算错。
REQUIRED_MOODS = "moods"


def load_templates(path: Path | str | None = None) -> list[dict]:
    """加载并校验风格模板库。校验不过直接抛错，不静默降级。"""
    p = Path(path) if path else TEMPLATES_FILE
    if not p.exists():
        raise FileNotFoundError(f"风格模板库不存在: {p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    tpls = data.get("templates") or []
    if not tpls:
        raise ValueError(f"{p} 里没有 templates")

    seen: set[str] = set()
    for t in tpls:
        for f in REQUIRED_FIELDS:
            if f not in t or t[f] in (None, ""):
                raise ValueError(f"模板 {t.get('id', '?')} 缺字段 {f}")
        tid = t["id"]
        if tid in seen:
            raise ValueError(f"模板 id 重复: {tid}")
        seen.add(tid)
        # moods 必须有且非空 —— 自动选型靠它
        if not t.get(REQUIRED_MOODS):
            raise ValueError(
                f"模板 {tid} 缺 moods（情绪关键词）—— "
                f"自动选型靠它打分，缺了会永远兜底到默认模板。")
        # moods_strong 也要有 —— 强弱加权靠它区分「共有词」和「强特征词」
        if not t.get("moods_strong"):
            raise ValueError(
                f"模板 {tid} 缺 moods_strong（强特征情绪关键词）—— "
                f"没有它，「运营/系统」这类共有词会决定选型（实测会误选）。")
        # 浅底校验 —— 这是渲染器的硬约束
        bg_l = _luma(t["background"])
        if bg_l < _MIN_BG_LUMA:
            raise ValueError(
                f"模板 {tid} 的 background {t['background']} 亮度 {bg_l:.0f} "
                f"低于 {_MIN_BG_LUMA}（深底）——渲染器的 adaptiveThreshold "
                f"找不出墨迹，会画出空白。深底风格（黑板/夜景）不能进库。")
        ink_l = _luma(t["ink"])
        if ink_l >= bg_l:
            raise ValueError(
                f"模板 {tid} 的 ink {t['ink']} 亮度 {ink_l:.0f} 不低于 "
                f"background {t['background']} 亮度 {bg_l:.0f} —— "
                f"主体必须比背景暗，否则阈值分不出笔迹。")
    return tpls


def get_template(template_id: str, path: Path | str | None = None) -> dict:
    """按 id 取模板。找不到就报错（不静默回退到默认）。"""
    for t in load_templates(path):
        if t["id"] == template_id:
            return t
    ids = ", ".join(t["id"] for t in load_templates(path))
    raise KeyError(f"没有这个风格模板: {template_id}。可用: {ids}")


def pick_template(templates: list[dict], template_id: str | None) -> dict:
    """按 id 取；没给 id 就用第一个（默认 wb-sketch-cream）。"""
    if not template_id:
        return templates[0]
    for t in templates:
        if t["id"] == template_id:
            return t
    ids = ", ".join(t["id"] for t in templates)
    raise KeyError(f"没有这个风格模板: {template_id}。可用: {ids}")


def score_templates(templates: list[dict], text: str) -> list[tuple[int, dict, list[str]]]:
    """
    按文案给每套模板打分：(得分, 模板, 命中的关键词)。

    ⚠️ 2026-10-28 重写：原来的 suggest_templates 计数逻辑是坏的 ——
       内层循环 `if fit in words and ...: continue` 永远不成立，
       最后算的是「文案命中了几个关键词组」，跟模板无关，
       所有模板得分一样，排序等于没排。

    ⚠️ 第二版：分**强弱权重**。
       实测问题：观点文里出现「系统」「数据」→ 误选蓝图技术；
       比喻文里出现「运营」→ 误选扁平矢量。
       根因：「运营/系统/流程/方法」这类词**多个模板都有**，
       命中它不能决定选型。

    ⚠️ 第三版（定稿）：**普通词不加分，只做同分 tie-break**。
       实测问题：600 字的真实文案里，「成长」「朋友」「客户」这种普通词
       会命中好几套模板，普通词数量多的模板（叙事类）靠数量堆分赢，
       把方法论文选成水彩故事。
       根因：普通词在**长文案里必然命中一堆**，数量没有区分度。
       规则：**只有强特征词（moods_strong）决定选型**，
             普通词（moods）只在强特征命中数相同时用来排序。
             全套模板 strong 都没命中 → 兜底 wb-sketch-cream（通用手绘）。
    """
    scored: list[tuple[int, dict, list[str]]] = []
    for t in templates:
        strong_hits = [m for m in (t.get("moods_strong") or []) if m and m in text]
        normal_hits = [m for m in (t.get("moods") or []) if m and m in text]
        # 主分：强特征 3 分/个 + 普通词 0.5 分/个
        # ⚠️ 2026-10-28 二次修正：普通词完全不计分，会让
        #    「单个泛 strong 词压过好几个真情绪词」。
        #    实测：宝妈成长文里「收入」(vector-flat 的 strong) 命中 1 个 = 3 分，
        #    而 watercolor-warm 命中「成长/生活/家庭/家人」4+ 个普通词 = 0 分 → 选错。
        #    规则不变（strong 优先），但普通词也要有话语权（0.5 分）。
        score = len(strong_hits) * 3 + len(normal_hits) * 0.5
        hits = strong_hits + normal_hits
        scored.append((score, t, hits, normal_hits))
    # 主分高的排前面；主分相同时，普通词多的排前面；
    # 都相同 → 保持 templates 原顺序（稳定，不抖动）
    scored.sort(key=lambda x: (-x[0], -len(x[3])))
    return [(s, t, h) for s, t, h, _n in scored]


def auto_select_style(templates: list[dict], text: str) -> tuple[dict, str]:
    """
    按**内容情绪**自动选一套风格。返回 (模板, 理由)。

    规则（脚本化，可校验，不靠 agent 猜）：
      1. 统计文案命中各模板 moods 关键词的个数
      2. 取命中最多的一套；平局按 templates 里的顺序（稳定）
      3. 全都没命中 → 兜底 wb-sketch-cream（通用手绘）

    ⚠️ agent 仍可在 prompts 阶段用 --style-template 显式覆盖
       （文案情绪混杂时，agent 判断某套更合适）。
    """
    fallback_id = "wb-sketch-cream"
    scored = score_templates(templates, text)
    if not scored:
        raise ValueError("风格模板库是空的")

    # ⚠️ 只有**命中强特征词**的模板才有参选资格。
    #    普通词（moods）只在参选者之间排序用，绝不能让「普通词堆分」赢 ——
    #    600 字长文案里普通词必然命中一堆，堆分没有区分度。
    #    全场没人命中 strong → 直接兜底 sketch-cream（通用手绘）。
    candidates = []
    for sc, tpl, hits in scored:
        strong_hits = [m for m in (tpl.get("moods_strong") or []) if m and m in text]
        if strong_hits:
            candidates.append((sc, tpl, strong_hits))

    if not candidates:
        fb = next((t for t in templates if t["id"] == fallback_id), templates[0])
        return fb, f"文案没命中任何强特征情绪词 → 兜底 {fb['id']}"

    best_n, best_tpl, strong_hits = max(candidates, key=lambda x: x[0])
    reason = (f"命中强特征词 {'、'.join(strong_hits[:6])}"
              f"（{len(strong_hits)} 个）→ {best_tpl['id']} {best_tpl['name']}")
    return best_tpl, reason


def suggest_templates(templates: list[dict], text: str) -> list[dict]:
    """
    按文案内容给候选模板（按 moods 关键词命中数排序，取前 4）。

    ⚠️ 这是**辅助**，不是决策。真正的选型由 agent 做（agent 理解语境，
    关键词匹配不了「反讽」「自嘲」这类）。
    agent 用 agent 的判断，别用这个函数的输出当最终答案。
    """
    return [t for _n, t, _h in score_templates(templates, text)[:4]]


# ── 构图约束（所有风格共用，风格片段之外的部分）──

# 竖版 9:16（成片）/ 方形（panel 子图）两套构图规范
COMPOSITION_PORTRAIT = (
    "Composition for a tall vertical 9:16 frame: the subject fills roughly "
    "60-75% of the frame width and is placed in the vertical middle, extending "
    "from about 15% to 85% of the frame height. Only a thin margin of empty "
    "background above and below. The drawing is large and bold enough to read "
    "clearly on a phone screen."
)

COMPOSITION_PANEL = (
    # ⚠️ 2026-10-28 实测修正：原来写的是 "square 1:1 frame" —— 错的。
    #    白板视频的每格实际是**窄竖条**：
    #      上排「上二小」455×780（比例 0.58）
    #      下排「下三大」295×620（比例 0.48）
    #    模型按方图构图 → 裁进窄条时**两侧主体被切掉**。
    #    正确做法：按 9:16 竖版构图，并要求主体收在**中央竖向带**里，
    #    这样无论裁成 0.58 还是 0.48 都不丢主体。
    "Composition for a tall vertical 9:16 frame (1080x1920): the subject "
    "group must FILL the picture - it should occupy about 70-85% of the "
    "frame height and roughly 75-90% of the frame width, centred, with only "
    "a slim even margin of empty background around it (about 10-15% per "
    "side, not a wide empty border). Draw the subject large and close to the "
    "viewer so it stays bold and readable when scaled down into a small "
    "strip on a phone screen. Never leave the subject small and floating in "
    "a large empty frame."
)

# 所有风格共用的负向词（不跟风格走）
BASE_NEGATIVE = (
    "text, letters, words, numbers, caption, watermark, signature, logo, "
    "label, typography, subtitle, title, japanese text, chinese characters, "
    "vertical text, calligraphy, "
    # ⚠️ 比喻字面物 —— 参考方案：
    #    「打鸡血」不是针管，「主心骨」不是脊椎骨，「挑起来」不是扁担。
    #    画成字面物 = 画错了意思。
    "needle, syringe, injection, vaccine, ampoule, "
    "spine, vertebra, skeleton, rib cage, skull, "
    "carrying pole, shoulder pole, bamboo pole, "
    "serving tray, platter, "
    "character sheet, character design sheet, model sheet, turnaround sheet, "
    "multiple characters, group of people, crowd, lineup, many people, "
    "grid layout, tiled, repeated figures, duplicated character, "
    "multiple panels, triptych, collage, storyboard, comic strip, "
    "photograph, photorealistic, realistic rendering, real human hand, "
    "realistic skin, 3d render, cgi, plastic, "
    "painterly texture, oil painting, heavy shading, gradient, soft airbrush, "
    "complex background, cluttered, dense, many objects, busy composition"
)


# ⚠️⚠️ 合并模式专用负向词 —— **必须去掉否定「多格」的词**。
# ⚠️ BASE_NEGATIVE 里有 "multiple panels, triptych, collage, storyboard,
#    comic strip, grid layout, tiled" —— 这些词在合并模式下是**要什么**，
#    留着等于自己否定自己（模型会拒绝画多格）。
# ⚠️ 同时保留"别画成多个人物设定表"的约束 —— 那是另一个意思：
#    合并模式要的是**同一个角色的多个场景**，不是一张角色表。
# ⚠️ 合并模式专用的填充禁令 —— 比 SOLID_FILL_BAN 宽松：
#    允许小面积明确色块（画质增强块要求「小而可读的色彩」），
#    只禁「整个人 / 整个物体被涂成实心色块」（那会毁掉渲染）。
MERGED_FILL_BAN = (
    "solid silhouette fill of a whole figure, completely filled body, "
    "fully filled shape covering the entire subject, "
)

MERGED_NEGATIVE_EXTRA = (
    "character sheet, character design sheet, model sheet, turnaround sheet, "
    # 🔴 2026-12-09 用户：幕1格1 是**三个人**在抱怨。原来的
    #    "multiple characters, group of people, crowd, many people" 在压这一格
    #    → 删掉（负向词会直接压掉画面里真实存在的东西）。
    "photo montage, seamless continuous scene, single continuous background "
    "spanning all cells, overlapping scenes, merged scenes, "
    "dark frames, heavy borders, boxes around cells, "
    # 🔴 2026-12-09 用户：「画面中需要显示文字的一律提交中文文字」。
    #    原来的 "text, letters, words, numbers, chinese characters" 在压中文气泡
    #    → 只保留「不该有的文字」（水印/签名/logo/字幕/标题），
    #    文字本身放开，由 style 段 "Write text ONLY where a cell instruction
    #    explicitly asks for it" 控制。
    "watermark, signature, logo, typography, subtitle, title, "
    # 🔴 同理："real human hand" 会压掉画出来的手 → 删
    "photograph, photorealistic, realistic rendering, "
    "realistic skin, 3d render, cgi, plastic, "
    # ⚠️ 这里**不能**禁 "heavy shading" / "painterly texture" ——
    #    合并模式要的是「排线阴影」和「硬朗笔触」，
    #    禁掉它们等于把阴影和笔触质感一起禁了。
    #    只保留会破坏线稿骨架的：油画厚涂、渐变、柔焦喷枪
    "oil painting, airbrush, soft focus, blurry, "
    # ⚠️ "complex background / cluttered / dense / many objects" 也**不能**
    #    原样禁 —— 用户明确要「背景、其它衬托物、细节、阴影增加一些」。
    #    原样禁会把环境细节一起压掉。
    #    改成只禁**过度**杂乱：留环境，但不许糊成一团。
    # ⚠️ 2026-12-02 再收紧：实测 "extremely busy composition / objects piled
    #    everywhere" 会被模型**过度解读** —— 它会退回到「少画」的安全解，
    #    结果是空纸 + 几根细线（正是「线条太浅」的成因）。
    #    只保留「视觉噪音」类语义，不提 busy/dense/piled 这类密度词。
    "random visual noise, meaningless scattered props, no clear focal point"
)

# ⚠️ 实心填充禁令 —— **只对 line_art=true 的风格生效**。
#    渲染器物理约束（2026-10-28 实测）：原图暗区被当墨迹涂黑，
#    实心色块 → 墨迹=整个色块 → 渲染成实心色块人。
#    但用户要求「保留10套各自的风格特点」，所以 line_art=false 的风格
#    （扁平/像素/丝网/水彩/绘本）**不套这条**，保留它本来的质感。
SOLID_FILL_BAN = (
    "solid silhouette fill, fully filled shapes, opaque fill covering whole "
    "shape, flat poster art, solid color mass, completely filled body, "
    "colored blob, "
)


# ⚠️⚠️ 合并模式专用「画质增强块」—— 2026-11-07 用户反馈后加的。
#
# ⚠️ 为什么需要：wb-sketch-cream 的 prompt 写着
#    "Pure ink sketch, no rendering, no realistic detail...
#     Objects are drawn with simple outlines, few lines and lots of white space"
#    —— 这跟「轮廓线清晰 + 有阴影 + 有色彩」正好对着干。
#    分开出图（每格 1080×1920）时这套「稀疏淡雅」是好的（用户已验收），
#    但合并模式每格只有 447×780（1/5 像素）→ 稀疏线条在小格子里
#    直接糊成灰影，轮廓线、阴影、色彩全部丢失。
#
# ⚠️ **只加在 merged 分支** —— 全局模板不动（分开出图的观感用户已认可）。
#
# ⚠️⚠️ **渲染器硬约束**（compose_scene 按像素找墨迹）：
#    实心色块 → 墨迹 = 整个色块 → 渲染成实心色块人（实测踩过）。
#    所以这里要求的是「小面积明确色块 + 稀疏排线阴影」，
#    **不是**大面积上色 / 厚涂阴影。
MERGED_QUALITY_EXTRA = """
Clarity boost for the small multi-cell layout - every shape must stay
readable at reduced size:

LINE CONTRAST (most important):
- Draw every outline in DARK near-black pencil, clearly darker than the
  beige paper. High contrast against the background.
- Thick, bold, unbroken strokes - roughly 5 to 8 pixels wide at full
  canvas resolution. Every contour is one continuous confident stroke.
- No faint grey lines, no broken or trailing strokes, no sketchy scratchy
  lines. If a shape has an edge, that edge is drawn dark and bold.
- Every element is drawn at a substantial size. Nothing is small, thin or
  tentative - no tiny distant details, no spindly sticks.

VOLUME:
- Shading is LIGHT and sparse: at most a few parallel hatch lines on ONE
  side of a form, plus a simple cast shadow on the ground beside it.
- Never dense cross-hatching. Hatching must never swallow or break the
  contour lines - the OUTLINE is always the darkest, heaviest mark.
- Shading is made of strokes, not smooth airbrushed tone.
- Every cell gets the same modest amount of shading, so the whole picture
  reads with one consistent weight.

COLOUR:
- The picture is COLOUR-RICH, not monochrome: roughly HALF of every cell
  carries real colour (measured on the user's approved reference: about
  49% of pixels are coloured). Leave the paper showing through in the other
  half so it still breathes.
- Use a small, warm, harmonious palette: warm terracotta orange, muted
  sage green, soft dusty blue, warm cream and brick red, plus deep
  near-black for the contours. The accents must sit comfortably together -
  analogous warm tones with a few cool counterpoints, never clashing
  primaries and never a rainbow of unrelated hues.
- COLOUR BALANCE: every cell carries a comparable amount of colour -
  each one roughly half coloured, no cell monochrome while another is
  heavily tinted. Distribute the palette evenly across the whole sheet:
  each cell should show two or three of the palette colours.
- Colour goes on the things that give the scene life - clothing, the
  bowl, the plant, the folder, the wall behind, the counter - and it is
  applied as clean flat washes and light shading, not as a thin outline.
  Shade large simple areas (a wall, a floor, a garment) with the palette
  so the scene reads as a painted picture, not an uncoloured sketch.
- Colour must not replace the outlines: every coloured shape still keeps a
  bold dark contour, and the dark contour lines stay the strongest marks.

FOCAL HIERARCHY:
- The main subject in each cell is drawn larger and with heavier outlines
  than any background object.
- FACE FIRST: if a figure's face is visible, it is the highest-priority
  detail in that cell - draw it clearly, with clean open paper around the
  eyes and mouth so the features are never buried under hatching or lost
  against background detail. Keep facial areas light and uncluttered.
- DETAIL BUDGET: spend the heavy shading and texture on the clothing,
  objects and setting, NOT on the face. A face with clean paper around the
  features reads far better than a face swallowed by cross-hatching.

ENVIRONMENT & PROPS:
- Each cell has a real setting, not an empty void: a hint of wall, floor
  line, table edge, window frame, curtain, rug or horizon line that grounds
  the subject in a place.
- Add one or two supporting props that belong to the story (a chair, a
  stack of books, a lamp, a plant, a box, a bicycle). They are small and
  clearly secondary to the main subject.
- Props and background are drawn with the same confident line weight, just
  a little lighter than the subject, so the cell reads as a real place.

DETAIL & SHADOW:
- More visible detail on the subject itself: folds in the clothing, hair
  strands, the shape of the hands, the texture of the object being held.
- Clear cast shadows on the floor or wall next to the subject, plus
  directional hatching on the forms. Shadows are drawn as strokes and
  soft tone, never as solid black shapes.
- The background stays LIGHTER than the subject so the subject still reads
  first, but it must be DRAWN - a lightly shaded wall, a floor with texture,
  a horizon. Background surfaces carry hatching too, not blank paper.
""".strip()


def composition_merged(n: int = 3) -> str:
    """
    「一次出图画 N 格」的构图规范（合并模式专用）。

    ⚠️ 与 COMPOSITION_PORTRAIT / COMPOSITION_PANEL 的区别：
      - PORTRAIT：单主体填满整张 9:16 画布
      - PANEL：单主体填满**一格**（子图，之后要缩进窄竖条）
      - MERGED：**一次出图画 N 格**，主体只占各自那格的 75-85%
    """
    # ⚠️ 格子尺寸按**平台 UI 安全区**算（顶部 ≈11%、底部 ≈20% 留白）
    #    ⚠️ 不是铺满 1920 —— 铺满的话上下会被平台 UI 遮住。
    # ⚠️ 尺寸用「比例」描述（模型对比例敏感，精确像素反而会画歪）。
    if n == 3:
        layout = ("two tall narrow cells side by side across the TOP of the "
                  "safe band (each about 26% of the canvas width and 36% of "
                  "the canvas height) and ONE wide cell filling the BOTTOM of "
                  "the safe band (about 96% of the canvas width and 30% of "
                  "the canvas height)")
        pos = ["top-left tall cell", "top-right tall cell",
               "bottom-centre wide cell"]
    elif n == 2:
        # ⚠️ 真实布局是**上下堆叠的全宽格**（不是「上+下」的一高一矮）——
        #    必须和 gen_prompts._CELL_POS[2] = upper/lower full-width 一致，
        #    否则模型按「一高一矮」画，渲染时 region 对不上。
        layout = ("TWO full-width cells stacked VERTICALLY, the upper cell "
                  "above the lower cell, each about 96% of the canvas width "
                  "and 30% of the canvas height")
        pos = ["upper full-width cell", "lower full-width cell"]
    elif n == 1:
        # ⚠️ 单图幕：不能提「grid」「two across the top」——
        #    gen_prompts 会同时写「Draw no frame, no border, no grid」，
        #    这里再提 grid = 自相矛盾，模型会真画出格子边框。
        layout = ("ONE single tall illustration filling the whole safe band, "
                  "centred, with NO grid and NO dividing lines")
        pos = ["single centred cell"]
    else:
        layout = (f"a clean {n}-cell grid of equal panels, two across the top "
                  "and the rest below, all inside the safe band")
        pos = [f"panel {i+1}" for i in range(n)]
    cells = " / ".join(f"CELL {i+1} = {p}" for i, p in enumerate(pos))
    # 🔴 2026-12-10 铁律 4.45：**通用共存规则写在这一句，管住所有格**。
    #    根因：某格一旦有元素「独占画面」（fills the upper half / close-up），
    #    同格其他元素会被挤出画面（幕1格2 的人站到了地上、秤盘没了）。
    #    写成版式级规则 → 3 格都受约束 → **不用每格各写一遍**（省 token）。
    coexistence = ("EVERY element named in a cell is drawn fully inside that cell and "
                   "visible at the same time - nothing is cropped away, nothing is "
                   "pushed out of the frame, nothing is hidden behind another "
                   "element, and a person stands on the object they are meant to "
                   "stand on")
    # ⚠️ 措辞学自 baoyu-infographic 的 comic-strip / bento-grid 布局：
    #    它们用 "Panel borders clearly defined" / "Clear cell boundaries"
    #    —— **主动给模型分区暗示**，这是"落笔准确"的关键。
    # ⚠️ 边框用**浅灰细笔触**（用户明确要「每部分有边框」），
    #    不用深框 —— 深框会被渲染器当墨迹画成黑边。
    # ⚠️ n=1（单图幕）不能提「cell boundaries / mini-scenes / tall cells」——
    #    gen_prompts 会写「Draw no frame, no border, no grid, no dividing
    #    lines」，这里再提边界 = 自相矛盾 → 模型会画出格子边框。
    if n == 1:
        tail = (
            "This is ONE standalone illustration, not a panel of a grid. "
            "Draw no frame, no border, no grid and no dividing lines. "
            "The subject fills roughly 88-95% of the canvas height and is "
            "centred. Fill the canvas edge to edge - the subject is LARGE, "
            "cropped close, and there is no wide empty margin around it. "
            "It is a FULLY DRAWN picture: one dominant subject rendered with "
            "thick dark contours and finished detail, sitting in a grounded "
            "setting with a floor or ground line, background surfaces and a "
            "supporting prop or two. Fill the picture with drawn information "
            "- shading, texture, cast shadow and props - so it does not read "
            "as an empty void with a small sketch floating in it."
        )
    else:
        tail = (
            "Clear cell boundaries, separated by narrow empty-paper gaps of "
            "about 40 px.\n"
            f"Each cell contains exactly ONE complete, self-contained "
            f"illustration. The {n} mini-scenes are COMPLETELY INDEPENDENT "
            "drawings: nothing overlaps, nothing touches, no element is shared "
            "between cells, and each subject stays entirely inside its own "
            "cell.\n"
            + ("Inside the tall cells compose vertically; inside the wide "
               "bottom cell compose horizontally. "
               if n == 3 else
               "Inside each full-width cell compose horizontally. ")
            + "In every cell the subject fills roughly 88-95% of that cell's "
            "height and is centred in it. Fill the cell edge to edge - the "
            "subject is LARGE, cropped close, and there is no wide empty "
            "margin around it. Each mini-scene is a FULLY DRAWN little "
            "picture: one dominant subject rendered with thick dark contours "
            "and finished detail, sitting in a grounded setting with a floor "
            "or ground line, background surfaces and a supporting prop or two. "
            "Fill the cell with drawn information - shading, texture, cast "
            "shadow and props - so no cell reads as an empty void with a "
            "small sketch floating in it."
        )
    # ⚠️ 安全区的**位置**要求只在 merged prompt 的 Layout 节说一次 ——
    #    这里重复说会稀释其他指令（实测 v4：墨迹占比腰斩 6.67% → 3.39%）。
    #    ⚠️ 且措辞不能带 "no lines / no borders" —— 那会直接否定
    #    「粗黑轮廓线」和「Clear cell boundaries」两条关键指令。
    #    本节只负责**格子尺寸**（已按安全区比例给）。
    if n > 1:
        head = (f"Composition: ONE 1080x1920 portrait canvas that holds {n} "
                f"separate mini-scenes in a fixed grid - {layout}. "
                f"Cell positions: {cells}.\n")
    else:
        head = (f"Composition: ONE 1080x1920 portrait canvas holding {layout}. "
                f"Cell position: {cells}.\n")
    return head + coexistence + "\n" + tail



STYLE_ANCHORS = (
    "LINE CONTRAST (most important): every outline is a THICK BOLD NEAR-BLACK "
    "MARKER STROKE, 3 to 4 times heavier than any interior detail line, clearly "
    "darker than the paper. Every contour is one continuous confident stroke - "
    "chunky comic-ink contours, never thin grey pencil lines, never delicate "
    "hairline strokes, never broken or scratchy. Every element is drawn at a "
    "substantial size: nothing small, thin or tentative.\n"
    "COLOUR-RICH: the scene is painted, not a bare sketch - roughly HALF of "
    "every cell carries real colour, applied as clean flat washes and light "
    "shading on walls, floors, garments, furniture and props. The palette is "
    "small, warm and harmonious: warm terracotta orange #C25B2A, muted sage "
    "green #6E8B62, soft dusty blue #5A7A96, brick red #9C3B2E and warm "
    "cream, with deep near-black for the contours; analogous warm tones with a "
    "few cool counterpoints, never clashing primaries. Colour is applied as FLAT "
    "washes with crisp edges, never as soft gradients, airbrushed shading or "
    "pale watercolour bleeds.\n"
    "VOLUME: shading is LIGHT and sparse - at most a few parallel hatch lines "
    "on ONE side of a form, plus a simple cast shadow on the ground beside it. "
    "Never dense cross-hatching; the OUTLINE is always the darkest, heaviest "
    "mark.\n"
    "FOCAL HIERARCHY: the main subject in each cell is drawn larger and with "
    "heavier outlines than any background object. FACE FIRST: if a figure's face "
    "is visible, draw it clearly with clean open paper around the eyes and "
    "mouth; keep facial areas light and uncluttered.\n"
    "ENVIRONMENT & PROPS: each cell has a real setting, not an empty void - a "
    "hint of wall, a floor line, table edges and one or two supporting props, "
    "drawn with the same confident line weight.\n"
    "MATCH THE REFERENCE'S FINISH EXACTLY: heavy dark ink outlines with visible "
    "marker width, flat saturated colour blocks with hard edges, parallel "
    "hatching strokes clearly visible in the shadow areas, and warm cream paper "
    "showing through between the strokes. Not a soft illustration - not "
    "gradients, not airbrush, not delicate line art."
)


def _compress_template_prompt(text: str, budget: int = 1700, KEY=None,
                           level: str = "sentence", min_keep: int = 0) -> str:
    """把模板 prompt 压到 budget 字符以内（**按段保关键段**）。

    🔴 2026-12-09：qwen-image-3.0-pro 最大 4.5k token 输入。
    模板 6719 字符 + 3 格详情 → 最终 27667 字符 → **服务端截断**，
    第3格内容整段丢失 → 模型自由发挥成「晨走步道跑步」+ 自己编中文气泡。
    ⇒ 模板段按「关键词段优先 + 每段截首行」压缩，风格骨架不丢。
    """
    import re as _re
    t = str(text or "")
    if len(t) <= budget:
        return t
    # 🔴 2026-12-09：压缩**必须按句保留**，不能"截前 N 字符"。
    #    实战教训：composition_merged(3) 里
    #    「Inside the wide bottom cell compose horizontally」在第 ~1100 字符处，
    #    被"截前 700 字符"整段切掉 → 格3 宽格构图失控。
    KEY = KEY or ("line", "ink", "outline", "colour", "color", "paper", "wash",
           "shadow", "hatch", "contrast", "focal", "volume", "texture",
           "environment", "prop", "detail", "background",
           # 🔴 格位/构图关键句 —— 丢了就会画错比例
           "cell 1", "cell 2", "cell 3", "tall cell", "wide cell",
           "compose vertically", "compose horizontally", "inside its own cell",
           "fill the cell", "grid", "fill the cell edge")
    # 切句（保留标点）
    if level == "clause":
        # 🔴 子句级：按逗号/分号切 —— 每个子句都是完整短语，不会碎
        sents = [x.strip() for x in _re.split(r"(?<=[,;])\s+", t) if x.strip()]
    else:
        sents = [s.strip() for s in _re.split(r"(?<=[.!?])\s+", t) if s.strip()]
    # 🔴 句子不能截断（截一半会毁掉画面词，如 "DASHED RED OUTLINE" 被切掉）
    #    超长句改按逗号/分号边界再切
    _out = []
    for s in sents:
        if level == "clause" or len(s) <= 300:
            _out.append(s); continue
        parts = [x.strip() for x in _re.split(r"(?<=[,;:])\s+", s) if x.strip()]
        buf = ""
        for x in parts:
            if buf and len(buf) + len(x) + 1 > 300:
                _out.append(buf); buf = x
            else:
                buf = (buf + " " + x).strip()
        if buf:
            _out.append(buf)
    sents = _out
    if not sents:
        return t[:budget]
    # 🔴 2026-12-11：**强指令句保底** ——
    #   实测踩坑（幕17）：subject 里的
    #   「AND BETWEEN THE TWO FRAMES A LARGE THICK BOLD BLACK ARROW ...」
    #   因为含的画风词少 ⇒ 得分低 ⇒ 压缩时被当「次要修饰」丢掉
    #   ⇒ **箭头彻底没进最终 prompt** ⇒ 模型没画箭头（还白烧一次出图额度）。
    #   ⇒ 凡带强指令标记的句子，**无论关键词多少都必保**。
    _STRONG = (" and between ", " and exactly ", " and only ", " and must ",
               " and never ", " and in the ", " and a large ", " and one large ",
               " and with a ", " and clearly ", " and strongly ",
               "between the two", "pointing right", "pointing left",
               "thick bold black", "solid triangular", "with one arrowhead")
    def score(s):
        low = s.lower()
        base = sum(1 for k in KEY if k in low)
        # 强指令句 → 保底分 999（必进预算，超预算也装）
        if any(t in low for t in _STRONG):
            return 999
        return base
    # 🔴 2026-12-09 修正：**绝不截断句子**，而是
    #    「关键词句前排 + 句子完整 + 预算内尽量多装」。
    #    之前按分数丢句 → 主句开头丢失（"so the arrow reads as..."），
    #    画面词也丢（"DASHED RED OUTLINE"）→ 提示词变成碎片。
    # 🔴 2026-12-11：**必保段（PINNED）** —— 即使超预算也保留。
    #   事故：MERGED_QUALITY_EXTRA 压到 150 字符时，417 字的
    #   「LINE CONTRAST（墨线最强指令）」整句被跳过（一句就超预算），
    #   只留下 150 字能装下的「VOLUME: shading is LIGHT and sparse」——
    #   **削弱轮廓的指令贴在 prompt 末尾（权重最高）**
    #   ⇒ 出图墨迹变淡、人物物体轮廓不清晰（用户实测反馈）。
    #   ⇒ 墨线段必须钉住，砍别的不砍它。
    PINNED = ("LINE CONTRAST", "THICK BOLD NEAR-BLACK", "no faint grey",
              "heavy bold near-black", "Chunky comic-ink")
    def is_pinned(seg: str) -> bool:
        return any(k.lower() in seg.lower() for k in PINNED)

    # 🔴 2026-12-11：**保留比例兜底（min_keep）** ——
    #   压缩按「关键词得分」排序，**词表里没有的词 ⇒ 得分 0 ⇒ 被丢**。
    #   实测踩坑：「two round profile picture frames side by side」
    #   （= "不减十斤不换头像" 的画面）不在词表里 → 整句被丢 → 核心语义消失。
    #   ⇒ 至少保留 min_keep 个子句（按分数取 top），宁可超预算也不丢语义。
    order = sorted(range(len(sents)), key=lambda i: (-score(sents[i]), i))
    keep, used = {}, 0
    # ① 先装必保段（超预算也装）
    for i in order:
        seg = sents[i]
        if not is_pinned(seg):
            continue
        keep[i] = seg; used += len(seg)
    # ② 再用剩余预算装高分句
    for i in order:
        if i in keep:
            continue
        seg = sents[i]
        if used + len(seg) > budget:
            continue
        keep[i] = seg; used += len(seg)
    # ③ 兜底：至少保留 min_keep 个子句 ——
    #    ⚠️ 2026-12-11 关键修正：**按原顺序补「断链」的那个子句**，
    #    而不是按分数补。
    #    实测踩坑：subject 是**有序叙事链**，
    #    「floating directly above that person's head two round profile picture
    #    frames side by side」（得分低被丢）后面的
    #    「the left frame holding...」照样保留 ⇒
    #    **位置关系没了**（模型不知道两个头像框在头顶），
    #    而画面主体（灰头像→彩头像+箭头）还在 ⇒ 画面看着"有东西"但表达错了。
    #    ⇒ 丢了中间子句 = 断链 ⇒ 必须补回。
    if min_keep:
        have = len(keep)
        # 🔴 2026-12-11 修正：**精准断链修复**，不做"无脑补前 N 个" ——
        #   无脑补会把 subject 撑到 1900+（比不压缩还长 ⇒ 预算爆表）。
        #   真正要修的是：**丢了子句 i，而 i+1 含指示代词**（the left/right/
        #   this/these/it）⇒ i+1 指代 i ⇒ 丢了 i 就断了链 ⇒ 把 i 补回来。
        #   实测踩坑：丢了「floating directly above that person's head two round
        #   profile picture frames side by side」，
        #   后面的「the left frame holding...」还留着 ⇒ 模型不知道头像框在头顶。
        _DEICTIC = ("the left", "the right", "the other", "this ", "these ",
                     "those ", "it ", "its ", "the same", "the first",
                     "the second", "the third", "the frame", "the frames")
        for i in range(len(sents) - 1):
            if i in keep:
                continue
            nxt = sents[i + 1].lower()
            if any(d in nxt for d in _DEICTIC):
                keep[i] = sents[i]; used += len(sents[i]); have += 1
        # 还不够 min_keep 才按分数补（有限额，不爆表）
        for i in order:
            if have >= min_keep:
                break
            if i in keep:
                continue
            keep[i] = sents[i]; used += len(sents[i]); have += 1
    # 🔴 输出时按**原顺序**（不打乱语序），只保留下来的都是完整句
    joiner = ", " if level == "clause" else " "
    out = joiner.join(sents[i] for i in sorted(keep))
    return out.rstrip(",; ") + "." if out else ""


# ── 合并模式专用的精简 style 块 ─────────────────────────────────────
# 🔴 2026-12-11：生图模型的 prompt 上限是 **8000 字符（服务端硬边界）**。
#   合并模式（3 格一张图）的完整 style 块有 6700 字符，
#   加上图规格(1200) + 三格内容(4800) ⇒ 总长 11000-13800 ⇒ **必然超限**。
#   服务端会截断 ⇒ 靠后的格内容丢失（格3 跑偏、构图失控的真凶）。
#
#   ⇒ 合并模式**不再拼完整模板**，改用这个精简块：
#     保留全部 10 个核心要素（墨线/配色/焦点/环境/参考图/光线/人物/文字/构图），
#     只砍冗余措辞和重复段落。
MERGED_COMPACT_STYLE = """\
LINE CONTRAST (most important): every outline is a THICK BOLD NEAR-BLACK MARKER STROKE, 3 to 4 times heavier than any interior detail line, clearly darker than the paper. Every contour is one continuous confident stroke - chunky comic-ink contours, never thin grey pencil lines, never delicate hairlines, never broken or scratchy.
COLOUR-RICH: the scene is painted, not a bare sketch - roughly HALF of every cell carries real colour as clean flat washes. Small warm harmonious palette: terracotta, sage green, dusty blue, brick red, warm cream, with deep near-black contours. Every coloured shape keeps a bold dark contour and the dark contours stay the strongest marks.
SHADING is light and sparse: a few hatch lines on ONE side of a form plus a cast shadow. Never dense cross-hatching; hatching never swallows the contours.
FOCAL HIERARCHY: the main subject is drawn larger and with heavier outlines than background objects; a visible face is drawn clearly with clean paper around the eyes and mouth.
ENVIRONMENT & PROPS: each cell has a real setting - a wall, floor line, table edge, window frame or rug - plus one or two supporting props.
MATCH THE REFERENCE'S FINISH EXACTLY: heavy dark ink outlines with visible marker width, flat colour washes, cream paper tone.
Characters are believable human figures with real proportions and real hands with five drawn fingers. Faces show genuine, recognisable human features, never a cartoon face or a blank oval. Still a hand-drawn sketch, not a photograph: no photorealistic skin, no 3D shading.
Write text ONLY where a cell instruction explicitly asks for it, rendering exactly those characters and nothing else."""

def _trim_sents(text: str, max_chars: int) -> str:
    """按完整句截断到 max_chars（不切半句）。"""
    import re as _re
    t = (text or "").strip()
    if len(t) <= max_chars:
        return t
    out, used = [], 0
    for x in [y.strip() for y in _re.split(r"(?<=[.!?;])\s+", t) if y.strip()]:
        if used + len(x) + 1 > max_chars:
            break
        out.append(x); used += len(x) + 1
    return " ".join(out) if out else t[:max_chars]


def build_style_prompt(tpl: dict, panels: bool = False,
                       merged: bool = False, n_cells: int = 3,
                       budget: int = 250) -> str:
    """
    把模板拼成正向提示词。

    顺序（重要）：风格 → 配色材质 → 线条 → 构图 → 内容
    内容（画什么）由 agent 写在前面的 prompt 里，这里只管「怎么画」。

    ⚠️ `n_cells`：合并模式的**真实格数**（1/2/3 变格数时必须传）。
    不传会拿到默认 3 格的构图描述 → 单图幕里同时出现
    「one single illustration」和「3 separate mini-scenes in a fixed grid」
    → 模型自相矛盾，会画出 3 格网格。**静默出错，必须传。**
    """
    comp = (composition_merged(n_cells) if merged
            else (COMPOSITION_PANEL if panels else COMPOSITION_PORTRAIT))
    # 🔴 2026-12-09：构图关键句**手写固定**，不能靠压缩器碰运气
    #    （实测压缩会丢掉 "Inside the wide bottom cell compose horizontally"
    #      → 格3 宽格比例失控）
    if merged:
        comp = ("Composition: ONE 1080x1920 portrait canvas holding 3 separate "
                "mini-scenes in a fixed grid. CELL 1 = top-left tall cell, "
                "CELL 2 = top-right tall cell, CELL 3 = bottom-centre WIDE cell "
                "spanning nearly the full canvas width. Inside the tall cells "
                "compose vertically; inside the wide bottom cell compose "
                "horizontally. Each cell holds ONE complete illustration "
                "filling roughly 90% of its height, with a floor line. "
                "The 3 cells share nothing. "
                "EVERY element named in a cell is drawn fully inside that cell "
                "and visible at the same time - nothing is cropped away or "
                "hidden behind another element.")
    else:
        comp = _compress_template_prompt(comp, 520)
    # ⚠️ 合并模式额外加画质增强块（每格只有 1/5 像素，稀疏线条会糊）
    # 🔴 预算：MERGED_QUALITY_EXTRA 单独就 4213 字符 → 合并 prompt 爆表
    # 🔴 2026-12-11：预算 150 → 300（PINNED 机制保证 LINE CONTRAST 不丢）——
    #   **削弱轮廓**的短句，装不下 417 字的 LINE CONTRAST 强墨线段。
    quality_block = (f"\n\n{_compress_template_prompt(MERGED_QUALITY_EXTRA, 100)}"
                     if merged else "")
    # ⚠️ 线稿骨架段：**只对 line_art=true 的风格生效**（硬约束
    #    「先保留10套各自的风格特点」—— 这个约束不能是全局的）。
    line_art_block = ""
    if tpl.get("line_art"):
        # 🔴 2026-12-11：原版 1057 字符（压到 300），里面含
        #   "Light hatching"、"Avoid solid opaque fills covering whole shapes"
        #   这类**削弱轮廓/削弱涂色**的措辞，而它贴在 prompt 后段 ——
        #   用户实测反馈「墨迹量偏移、轮廓不清晰」。
        # ⇒ 改成**只保留骨架定义**，去掉削弱措辞，压缩到 180。
        line_art_block = _compress_template_prompt((
            "Line-art skeleton: this must read as a hand-drawn drawing, not "
            "as flat poster art or a photograph. Every shape is fully drawn "
            "with a visible dark outline and clean flat colour washes over "
            "roughly half of each cell.\n\n"
        ), 120, level="sentence")
    # 🔴 2026-12-09 用户：每格画面必须有的「光影/色彩统一/人物一致性」
    #    —— 这三项是**跨幕统一**的，属于模板层，不是每格各写一遍。
    consistency_block = ""
    _l = tpl.get("lighting")
    _p = tpl.get("palette_note")
    _c = tpl.get("character_sheet")
    if _l or _p or _c:
        parts = []
        if _l:
            parts.append(f"Lighting: {_l}.")
        if _p:
            parts.append(f"Colour: {_p}.")
        if _c:
            parts.append(f"Character consistency: {_c}.")
        # 🔴 2026-12-09：consistency 三项**手写固定**，不走压缩器
        #    （压缩会砍掉排最后的 Character consistency 和 Colour）。
        #    用户 6 要素里「人物一致性 / 色彩统一 / 光影」都靠这三项。
        parts2 = []
        if _l:
            parts2.append(f"Lighting: {_l}.")
        if _p:
            # palette_note 与 STYLE_ANCHORS 的 COLOUR-RICH 部分重复 → 只留饱和度强调
            parts2.append("Colour: rich and saturated colour, clearly visible on "
                          "the page, never pale washed-out pastels.")
        if _c:
            parts2.append(f"Character consistency: {_c}.")
        consistency_block = "\n\n".join(parts2) + "\n\n"

    # 🔴 2026-12-11：合并模式用**精简块**（否则必然超 8000 上限 ⇒ 服务端截断）
    if merged:
        _c = tpl.get("character_sheet") or ""
        _extra = ""
        if _c:
            _extra = ("\n\nCharacter consistency: "
                      + _trim_sents(_c, 120))
        return (MERGED_COMPACT_STYLE + _extra + "\n\n"
                + f"Line weight: {tpl['line_weight']}.\n\n"
                + (f"Lighting: {_trim_sents(tpl.get('lighting') or '', 110)}."
                   if tpl.get("lighting") else "")
                + "\n\n"
                + "Colour: rich and saturated colour, clearly visible on the page, "
                  "never pale washed-out pastels.\n\n"
                + f"{comp}")

    return (
        STYLE_ANCHORS + "\n\n"
        f"Line weight: {tpl['line_weight']}.\n\n"
        f"{consistency_block}"
        # ⚠️ 人物简化是**全局硬约束**，不能省。
        # 实测：漏了这条，水彩/绘本风格会画成写实人脸 + 真实手，
        # 跟白板线稿调性完全不符（而且写实手会被渲染器当成主体乱画）。
        # 来源：baoyu cover-image base-prompt 的 Character Handling 段。
        # ⚠️⚠️ 2026-12-02 修正（用户反馈：新版图「人物没有面部表情」）：
        #   原句 "simplified silhouettes with **no facial features**" ——
        #   "silhouettes"（剪影）+ "no facial features" 两句叠加 =
        #   **直接命令模型别画脸** → 人脸全空、表情全丢。
        #   旧版有表情是因为风格词是 "Notion-style doodle"（涂鸦风自带表情），
        #   改成更写实的 "storyboard sketch" 后这条硬约束就压过了风格词。
        #   现在改成：**简笔卡通人物 + 明确要求简单但可读的五官**。
        #   禁的只是「写实/解剖级细节」，不是「脸」本身。
        "Characters are believable human figures with real human "
        "proportions: correct adult body ratios, natural head-to-body "
        "proportion, and real hands with five clearly drawn fingers. Faces "
        "show genuine, recognisable human features drawn with confident "
        "strokes - eyes with lids and visible pupils, eyebrows, a nose with "
        "a bridge and nostrils, and a mouth with a lip line - so the face "
        "reads as an actual person with a real, readable expression, never "
        "as a cartoon face, a blank oval or an empty silhouette. Still a "
        "hand-drawn sketch, not a photograph: no photorealistic skin "
        "texture, no rendered 3D shading on the face, no chibi or anime "
        "proportions.\n\n"
        + line_art_block
        + f"{comp}"
        + quality_block
        + "\n\n"
        # 🔴 2026-12-09 用户：「画面中需要显示文字的一律提交中文文字」
        #    原文是 "No text anywhere" —— **它在压制中文气泡**。
        #    改成：只在格指令明确写了要写的文字时才写，且只写那些字。
        "Write text ONLY where a cell instruction explicitly asks for it, "
        "rendering exactly those characters in Chinese and nothing else; "
        "no other lettering, no captions, no labels, no numbers. "
        # 🔴 2026-12-11 用户：「PANEL 1/2/3的格标不要出现」
        #    原句 "no captions, no labels" 压不住 —— qwen-image 看到
        #    "3 separate mini-scenes in a fixed grid" 会自己画漫画格标
        #    （"PANEL 1 / SCREEN WALL"）。**必须点名 comic panel caption。**
        "The cells are separated only by narrow blank paper gaps - there is "
        "no comic panel caption, no panel number, no panel title, no dark "
        "caption bar, no label box and no heading text in any corner of any "
        "cell; the top-left corner of every cell is plain drawing on paper, "
        "not a caption plate. "
        "One clear focal subject or subject group - if more than "
        "one figure is needed, keep it to at most three figures with the "
        "same simplified character design. The scene must still be a real "
        "place: give it a ground or floor line, background surfaces and one "
        "or two supporting props drawn with the same confident line weight, "
        "so the drawing reads as a finished picture rather than a sparse "
        "sketch on bare paper. "
        # 🔴 2026-12-11 用户：幕7 崩成「劣质线稿」——根因之一是
        #    格子里全是漂浮的图表元素，没有真实场景。
        #    ⇒ 每个 cell 都必须有一个具体的场所锚点（墙/桌/窗/家具/台面）。
        #    **写在 style 段 = 一句管 51 格**，比逐格写省 token 且不会漏。
        "Every cell sits in a real place: a wall, a wooden desk, a window, "
        "a counter, a bed, a sofa or a lamp is always visible behind or "
        "beside the main subject, with a floor line and cast shadows, so "
        "the cell reads as a finished picture in a room rather than a "
        "floating flat diagram. "
        # 🔴 2026-12-11：乱码文字（罐子标签 "Pepteln Proteinet"、文件上的
        #    「疗出番」「供草类」、书页上的伪手写体）。
    #    负面提示词的 "text" 压不住 —— 模型在「罐子/文件/书/海报」这类
    #    物件上默认加标签。**必须正面说「物件表面是空白的」。**
        "Every object surface is blank and unmarked: tins, jars, bottles, "
        "boxes, books, papers, documents, posters, charts and signs are all "
        "plain unmarked surfaces with no lettering, no characters, no "
        "numbers, no logo and no scribbled marks on them."
    )


def build_style_negative(tpl: dict, merged: bool = False) -> str:
    """
    模板负向词 = 通用负向词 + 该风格额外要避免的
    + （line_art=true 时）实心填充禁令。

    ⚠️ merged=True 时用 **MERGED_NEGATIVE_EXTRA** 替换 BASE_NEGATIVE ——
       BASE_NEGATIVE 里的 "multiple panels / triptych / collage / storyboard /
       comic strip / grid layout / tiled" 在合并模式下是**要什么**，
       留着等于自己否定自己。
    """
    parts = [MERGED_NEGATIVE_EXTRA if merged else BASE_NEGATIVE]
    if merged:
        # 合并模式：允许小面积色彩，只禁「整个人涂成实心」
        parts.append(MERGED_FILL_BAN)
    elif tpl.get("line_art"):
        # ⚠️ 只有线稿骨架风格才禁实心填充 —— 彩色风格要保留质感
        # ⚠️⚠️ **合并模式例外**：用户明确要「色彩」，
        #    SOLID_FILL_BAN 里的 "solid color mass" 会把色块一起压掉。
        #    合并模式改成只禁「整个人被涂成实心」，
        #    允许小面积明确色块（画质增强块要求的就是这个）。
        parts.append(SOLID_FILL_BAN)
    extra = str(tpl.get("negative_extra", "")).strip()
    if extra:
        parts.append(extra)
    return ", ".join(parts)


def template_summary(templates: list[dict]) -> str:
    """给人看的模板清单（agent 选型用）。"""
    lines = []
    for t in templates:
        lines.append(f"- `{t['id']}` {t['name']}")
        lines.append(f"    适配: {'、'.join(t.get('fit', []))}")
        lines.append(f"    底色 {t['background']} / 墨色 {t['ink']} "
                     f"(style={t['style']}, palette={t['palette']})")
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="风格模板库")
    ap.add_argument("--list", action="store_true", help="列出所有模板")
    ap.add_argument("--show", help="打印某个模板的完整 JSON")
    ap.add_argument("--check", action="store_true", help="只校验")
    args = ap.parse_args()

    tpls = load_templates()
    if args.check:
        print(f"[ok] {len(tpls)} 套模板全部通过校验")
    if args.list or not args.check:
        print(template_summary(tpls))
    if args.show:
        print(json.dumps(get_template(args.show), ensure_ascii=False, indent=2))
