#!/usr/bin/env python3
"""
whiteboard-video — 线稿图生成（token-plan 网关 · 万相 / Qwen-Image）

把一段文案变成一张「暖米黄旧纸张上的极简线稿插图」。

为什么必须严格控提示词：
白板动画的渲染器是**按像素找墨迹**来画笔触的。如果图里有文字、有
照片质感、有大面积实心色块，渲染器要么认不出墨迹、要么把色块当
成"已经画好的部分"直接糊上去，效果立刻崩。所以出图阶段必须把
"只有稀疏线条、纸面留白"这条钉死。

─── 走哪条路（2026-10-27 实测）───
出图走 **token-plan 网关**（`BAILIAN_TOKEN_PLAN_API_KEY`），不是付费
DashScope key。端点用官方 multimodal-generation：

    POST {token-plan host}/api/v1/services/aigc/multimodal-generation/generation
    {"model": "wan2.7-image-pro",
     "input": {"messages": [{"role":"user","content":[{"text": "..."}]}]},
     "parameters": {"size":"1080*1920","n":1,"watermark":false,
                    "negative_prompt":"..."}}

⚠️ 三条实测铁律（别改）：
1. **size 必须是 `<width>*<height>`**，不认 `9:16`、不认 `2K`（qwen-image）。
   竖版短视频 = `1080*1920`。
2. **maas workspace 的付费 key 调这个端点会 403**（`AllocationQuota.FreeTierOnly`
   —— 免费额度用完了）。出图只有 token-plan 这条路。
3. **老端点 `text2image/image-synthesis` 在 token-plan 上是 `url error`**
   （网关不代理）。必须用 multimodal-generation。

用法：
  python scripts/gen_image.py --prompt "..." --out a.png
  python scripts/gen_image.py --prompt "..." --out a.png --ar 9:16
  python scripts/gen_image.py --batch prompts.json --outdir work/images
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

try:
    import requests
except ImportError:  # 允许离线自检（--constants / --doctor）在无第三方依赖时运行
    requests = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wb_config  # noqa: E402

# ── 默认配置 ──
# token-plan 网关公开默认 host（仅作参考，未配置时不会静默使用）
DEFAULT_BASE = wb_config.DEFAULT_IMAGE_BASE
# 主模型：qwen-image-3.0-pro
#   实测 4/4 无水印、线稿干净、无长文字。
# 备选：wan2.7-image-pro
#   实测偶尔（3~4 次里 1 次）自己长圆形水印，`watermark:false` 压不住。
#   但线条更细、点缀色更好看。所以放 fallback：qwen 出图有问题时切它。
PRIMARY_MODEL = "qwen-image-3.0-pro"
FALLBACK_MODEL = "wan2.7-image-pro"
DEFAULT_MODEL = PRIMARY_MODEL
# 模型调用链：按顺序尝试，前一个失败/带水印就试下一个
MODEL_CHAIN = [PRIMARY_MODEL, FALLBACK_MODEL]
# 官方出图端点（相对 base）
IMAGE_ENDPOINT = "/api/v1/services/aigc/multimodal-generation/generation"
# 画布底色（与渲染器 canvas_hex 保持一致系）
PAPER_HEX = "#F5EBD7"
# 水印自动重出的最大尝试次数（首图 + 最多重出 N 次）
MAX_WATERMARK_RETRIES = 2

# ── 统一出图视觉规范（强制）──
# 这段是整个 skill 的"美术宪法"，出图提示词必须完整带上。
#
# ⚠️ 关键教训（实测 A/B 迭代得出，别改）：
#   **不要在正向提示词里写否定句**。万相会把 "NOT a character sheet"、
#   "NOT multiple people" 这类否定描述当成要画的内容——实测变体 B
#   写出 "ONE character only. NOT a character sheet..."，
#   结果画面上出现竖排日文「ONE 在の宮大日応不考」。
#
#   正确做法：正向提示词只描述「要什么」+ 用「No X.」这种祈使句式
#   （万相对祈使句的 No 处理得当），把强否定词放进 negative_prompt。
#
#   另一个教训：中文「一个人」会被理解成「人物设定表」（输出多个重复
#   人物排成网格）。必须用英文 "Exactly ONE single person" + 强调
#   "the only subject in the image"，并把 character sheet / grid layout
#   写进负向提示词。
STYLE_RULES = """
Bold hand-drawn line art illustration, confident storyboard sketch.
Dark near-black ink contours drawn with heavy confident strokes - every
outline is thick, dark and unbroken, never hairline or scratchy grey.

Colour and material: beige archival paper background #F5EBD7, dark near-black
pencil sketch lines with heavy weight. Small red / orange / blue accent marks.
No high saturation.

Every shape is fully drawn with rich detail: visible hatching and
cross-hatching for volume and shadow, textured surfaces, folds in clothing,
hair strands, surface texture on objects and ground. The scene is fully
composed and filled: a grounded environment with floor line, wall, horizon
or surface, supporting props and cast shadows - never a void.

Composition for a tall vertical 9:16 frame: the subject fills roughly 60-75%
of the frame width and is placed in the vertical middle, extending from about
15% to 85% of the frame height. Only a thin margin of empty paper above and
below. The drawing is large and bold enough to read clearly on a phone screen.

No text anywhere. No letters, no words, no numbers, no captions, no labels.
No photography, no photorealistic rendering, no 3D effect.
""".strip()

NEGATIVE_PROMPT = (
    # 文字类
    "text, letters, words, numbers, caption, watermark, signature, logo, "
    "label, typography, subtitle, title, caption text, japanese text, "
    "chinese characters, vertical text, calligraphy, "
    # 🔴 2026-12-11：qwen-image 会自画漫画格标 "PANEL 1 / XXX"，
    #    光在正向提示词里写 "no captions" 压不住 → 负面词点名。
    "panel caption, panel number, panel title, comic caption, caption bar, "
    "caption plate, label box, header text, corner label, "
    # 人物设定表 / 多主体
    "character sheet, character design sheet, model sheet, turnaround sheet, "
    "multiple characters, group of people, crowd, lineup, many people, "
    "grid layout, tiled, repeated figures, duplicated character, "
    "multiple panels, triptych, collage, storyboard, comic strip, "
    # 写实类
    "photograph, photorealistic, realistic rendering, real human hand, "
    "realistic skin, 3d render, cgi, plastic, "
    "painterly texture, oil painting, heavy shading, gradient, soft airbrush, "
    # 画面类
    # ⚠️ 2026-12-02：原为 "complex background, cluttered, dense, many objects,
    #    busy composition" —— 这条**把「画面丰富」和「画面杂乱」混为一谈**，
    #    实测会把模型压成空纸 + 几根细线（线条太浅/轮廓不清的根因之一）。
    #    改成只禁「视觉噪音」，不禁「细节密度」。
    "photographic background, random clutter, visual noise, meaningless "
    "scattered objects, jumbled composition, "
    "vivid colors, neon, oversaturated, colorful background, purple, green"
)

# 画面比例 -> 万相 size 字符串
#
# ⚠️ 2026-10-27 实测：token-plan 网关只认 `<width>*<height>` 格式。
# 传 "9:16" → InvalidParameter: expected format: width*height
# 传 "2K"   → qwen-image 报 "Expected format: '<width>*<height>'"
# 所以竖版短视频一律 1080*1920（正好是成片分辨率，渲染器不用再缩）。
AR_TO_SIZE = {
    "9:16": "1080*1920",
    "16:9": "1920*1080",
    "1:1": "1024*1024",
    "4:3": "1440*1080",
    "3:4": "1080*1440",
}

# ── panel 模式：多画面拼贴用的子图画布 ──
# ⚠️ 为什么需要单独一套：STYLE_RULES 里的构图规范是按 9:16 竖版写的
# （"fills roughly 60-75% of the frame width ... 15% to 85% of the frame height"）。
# 多画面模式下子图要放进一个**方形小格**再拼贴，
# 沿用竖版规范会让模型把子图画成瘦长条
# （实测：同一幕里出现 w=87 的细条和 w=450 的方图，贴出来全是空隙）。
# 所以子图必须用方形构图 + 方形画布。
PANEL_STYLE_EXTRA = """
Composition for a tall vertical 9:16 panel: the subject group fills roughly
70-85% of the frame height and stays inside the CENTRAL VERTICAL BAND (the
middle ~60% of the width) so it survives being scaled into a narrow strip.
Compact, self-contained drawing - a recognizable subject or a small group
seen clearly, never a thin vertical sliver or a small object lost in empty
space. Draw with confident, clearly visible dark grey pencil strokes of
medium weight - solid outlines, not faint sketchy lines.
""".strip()

# ⚠️ 合并模式专用：一次出图，画面上排好 N 个独立小场景。
#    目的：token-plan 按**提交次数**计费，N 张子图分 N 次提交 = N 份额度；
#    合并成 1 次提交 = 只花 1 份额度。
#    代价：每格只有原图的 1/5 像素（447×780 vs 1080×1920）→ 细节变粗。
MERGED_STYLE_EXTRA = """
Composition: ONE 1080x1920 portrait canvas that holds 3 separate mini-scenes
in a fixed grid - two tall narrow cells side by side across the TOP of the
safe band (each about 26% of the canvas width and 36% of the canvas height)
and ONE wide cell filling the BOTTOM of the safe band (about 96% of the canvas
width and 30% of the canvas height).
Cell positions: CELL 1 = top-left tall cell / CELL 2 = top-right tall cell /
CELL 3 = bottom-centre wide cell.
Clear cell boundaries, separated by narrow empty-paper gaps of about 40 px.
Each cell contains exactly ONE complete, self-contained illustration.
The 3 mini-scenes are COMPLETELY INDEPENDENT drawings: nothing overlaps,
nothing touches, no element is shared between cells, and each subject stays
entirely inside its own cell.
Inside the two tall cells compose vertically; inside the wide bottom cell
compose horizontally. In every cell the subject fills roughly 80-90% of that
cell's height and is centred in it. Keep each mini-scene simple: one clear
subject, plain background, few lines.

Clarity boost for the small multi-cell layout - every shape must stay
readable at reduced size:

LINE CONTRAST (most important):
- Draw every outline in DARK near-black pencil, clearly darker than the
  beige paper. High contrast against the background.
- Thick, bold, unbroken strokes - roughly 4 to 6 pixels wide at full
  canvas resolution. Every contour is one continuous confident stroke.
- No faint grey lines, no broken or trailing strokes, no sketchy scratchy
  lines. If a shape has an edge, that edge is drawn dark and bold.
- Fewer elements, but each one drawn with strong confident strokes. Prefer
  a simple bold drawing over a faint detailed one.

VOLUME:
- Light directional shading drawn as visible parallel hatching lines that
  follow the shape, or as one soft shadow on ONE side of each form.
- Shading is made of strokes, not smooth airbrushed tone.

COLOUR:
- Small but clearly readable colour accents - a limited number of distinct
  colour patches on key objects (clothing, the wallet, the door, the child's
  blocks). Keep accents small and separate; leave most of the paper plain.
- Colour must not replace the outlines: every coloured shape still keeps a
  bold dark contour.

FOCAL HIERARCHY:
- The main subject in each cell is drawn larger and with heavier outlines
  than any background object.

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
- Keep the background light and open so the subject stays the focus.
""".strip()


def _read_env_file(path: Path) -> dict:
    """兼容别名：读 .env 文件（只解析 KEY=VALUE）。"""
    return wb_config._read_env_file(path)


def _profile_env_paths() -> list[Path]:
    """兼容别名：旧版调用方保留；新配置统一走 wb_config.config_path()。"""
    p = os.environ.get("WHITEBOARD_ENV_FILE", "").strip()
    return [Path(p).expanduser()] if p else []


def _config_candidates() -> list[Path]:
    """兼容别名：本 skill 自己的配置文件。"""
    return [wb_config.config_path()]


def _token_plan_section() -> dict:
    """从统一配置里取出图段（兼容旧的 token_plan 段名）。"""
    return wb_config.image_config()


def get_api_key() -> str:
    """
    出图用的 key —— **token-plan 网关 key**（sk-sp-...）。

    ⚠️ 不要用 DashScope 付费 key：走 token-plan 网关出图，
    付费 key 调 multimodal-generation 会 403 FreeTierOnly。
    """
    return wb_config.get_image_key()


def get_base_url() -> str:
    """
    token-plan 网关 host；未配置时报错并给出引导，不静默回落默认网关。

    ⚠️ 若配置中含 `/apps/xxx`（LLM 路径），必须剥掉，只用 host。
    """
    return wb_config.get_image_base()


def _strip_app_path(url: str) -> str:
    """去掉 `/apps/<name>` 这类应用路径前缀，只留 host。"""
    return wb_config.strip_app_path(url)


def _configured_model() -> str:
    """
    config 里指定的出图模型（可空）。

    ⚠️ 只作为**首选**，不作为唯一 —— 空了就走 MODEL_CHAIN
    （qwen-image-3.0-pro → wan2.7-image-pro）。
    """
    m = os.environ.get("WHITEBOARD_IMAGE_MODEL", "").strip()
    if m:
        return m
    tp = _token_plan_section()
    if tp.get("image_model"):
        return str(tp["image_model"]).strip()
    return ""


# ── 末尾强墨线收尾块（通用）──────────────────────────────────────
# 🔴 2026-12-11：用户实测反馈「墨迹量偏移、人物和物体轮廓明显不清晰」。
#   根因之一：合并模式把画质块压到 150 字符 ⇒ 强墨线段（417 字）整句
#   被跳过，只剩「VOLUME: shading is LIGHT and sparse」这类**削弱轮廓**的
#   短句贴在 prompt **末尾**（图像模型对末尾权重最高）⇒ 墨迹变淡。
#   ⇒ 在 prompt 最末尾补一个**短、硬、无歧义**的收尾，把墨线权重拉回来。
#   （同一句也放在开头，见 build_prompt 里的 INK_HEAD）
INK_CLOSING = (
    "FINAL LINE-WEIGHT CHECK: every contour is a THICK, DARK, NEAR-BLACK, "
    "UNBROKEN marker stroke, heavier than any interior detail line. "
    "No faint grey or thin strokes."
)


def build_prompt(subject: str, extra: str = "", panel: bool = False,
                 style_template: str | None = None,
                 merged: bool = False, n_cells: int = 3) -> str:
    """
    把用户给的主体描述 + 强制视觉规范拼成最终提示词。

    panel=True 时用**窄竖版构图规范**（多画面拼贴的子图专用）：
    子图会被缩进窄竖条格子，主体必须收在中央竖向带里。

    merged=True 时用**一次画 N 格的构图规范**（合并模式）：
    一次提交出图，画布上直接排好 N 个独立小场景 —— 省 token-plan 额度。

    ⚠️ `style_template` 给了就用风格模板库（templates/styles.json）里的
       那套风格；没给就走老的硬编码 STYLE_RULES（米黄手绘，等价于
       wb-sketch-cream）。**模板优先**。

    ⚠️ `n_cells`：合并模式的**真实格数**（1/2/3）。
    **必须传真实的格数**，否则构图描述永远写 3 格 →
    单图幕里同时出现「one single illustration」和「3 mini-scenes in a grid」
    → 模型画出 3 格网格。**静默出错。**
    """
    if style_template:
        from style_templates import build_style_prompt, get_template
        tpl = get_template(style_template)
        rules = build_style_prompt(tpl, panels=panel, merged=merged,
                                   n_cells=n_cells)
    elif panel:
        rules = STYLE_RULES
        # 把 STYLE_RULES 里的竖版构图段换成方形构图段。
        # 用标记切分（不用字面量 replace —— 换行/空格一变就匹配失败）。
        start = rules.find("Composition for a tall vertical 9:16 frame:")
        end = rules.find("No text anywhere.")
        if 0 <= start < end:
            rules = rules[:start] + PANEL_STYLE_EXTRA + "\n\n" + rules[end:]
        else:
            # 标记没找到 → 退一步：直接追加
            rules = rules + "\n\n" + PANEL_STYLE_EXTRA
    elif merged:
        rules = STYLE_RULES
        start = rules.find("Composition for a tall vertical 9:16 frame:")
        end = rules.find("No text anywhere.")
        if 0 <= start < end:
            rules = rules[:start] + MERGED_STYLE_EXTRA + "\n\n" + rules[end:]
        else:
            rules = rules + "\n\n" + MERGED_STYLE_EXTRA
    else:
        rules = STYLE_RULES
    # ⚠️ 首尾各放一次墨线强化 —— 图像模型对 prompt 首尾更敏感，
    #   中间的强指令容易被稀释（2026-12-11 用户反馈「轮廓不清晰」）。
    ink_head = (
        "INK: every contour is a THICK BOLD NEAR-BLACK MARKER STROKE, "
        "unbroken, never thin grey pencil.\n"
    )
    parts = [ink_head, subject.strip(), "", rules]
    if extra.strip():
        parts.insert(1, extra.strip())
    parts += ["", INK_CLOSING]
    return "\n".join(parts)


def _expected_size(ar: str) -> tuple[int, int] | None:
    """ar → 期望像素尺寸（用于出图后校验）。"""
    spec = AR_TO_SIZE.get(ar)
    if not spec or "*" not in spec:
        return None
    a, b = spec.split("*", 1)
    try:
        return int(a), int(b)
    except ValueError:
        return None


def _download(url: str, dest: Path, retries: int = 3) -> Path:
    if requests is None:
        raise RuntimeError("缺少 requests，请先运行 python scripts/prepare_env.py")
    dest.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, timeout=90)
            r.raise_for_status()
            dest.write_bytes(r.content)
            return dest
        except Exception as e:  # noqa: BLE001
            last = e
            if attempt < retries:
                wait = 2 ** attempt
                print(f"  [warn] 下载失败({attempt}/{retries}) {e}，{wait}s 后重试",
                      file=sys.stderr)
                time.sleep(wait)
    raise RuntimeError(f"图片下载失败: {last}")


def _has_watermark(image_path: Path) -> bool:
    """
    检测出图角落有没有圆形水印印记。

    ⚠️ `wan2.7-image-pro` 偶尔会自己长水印（`watermark:false` 压不住，
    模型随机行为）。检测逻辑见 `detect_watermark.py`，
    阈值经过正负样本标定（真水印圆形度 0.98 / 方块 0.65 / 干净图无块）。

    检测器本身有 import 依赖，失败时返回 False（宁可漏报也不卡住出图）。
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from detect_watermark import detect  # noqa: PLC0415
        return bool(detect(image_path).get("suspect"))
    except Exception as e:  # noqa: BLE001
        print(f"  [warn] 水印检测不可用，跳过: {e}", file=sys.stderr)
        return False


def _build_content(prompt: str, ref_image: Path | None = None) -> list[dict]:
    """
    构造 multimodal-generation 的 content 列表。

    ⚠️ 带参考图时**必须把 image 和 text 拆成两个 content 项**
    （实测：放同一个项里 API 报
    `Either 'text' or 'image' must be provided, but not both.`）。

    参考图放**前面** —— 先给模型看图，再给指令。
    """
    if not ref_image or not Path(ref_image).exists():
        return [{"text": prompt}]
    import base64  # noqa: PLC0415
    suffix = Path(ref_image).suffix.lower().lstrip(".") or "png"
    mime = "jpeg" if suffix in ("jpg", "jpeg") else suffix
    b64 = base64.b64encode(Path(ref_image).read_bytes()).decode()
    return [
        {"image": f"data:image/{mime};base64,{b64}"},
        {"text": prompt},
    ]


def _request_image(
    prompt: str,
    out: Path,
    model: str,
    size: str,
    key: str,
    url: str,
    negative: str,
    retries: int = 3,
    ref_image: Path | None = None,
) -> Path:
    """
    用**指定模型**出一张图（裸 HTTP，不做水印处理）。

    qwen 和 wan 走的是同一个 multimodal-generation 端点、同一套 payload，
    差别只在模型名和返回的 usage 字段，所以一套代码通吃。

    ⚠️ **参考图（ref_image）**：多模态端点支持带参考图出图。
    实测（2026-12-02，qwen-image-3.0-pro）：
      - content 里字段名是 **`image`**（不是 `image_url`）
      - **必须和 `text` 拆成两个 content 项**：
          [{"image": "<data URL>"}, {"text": "<prompt>"}]
      - 放进**同一个** content 项 → API 报
        `Either 'text' or 'image' must be provided, but not both.`
      - 用 `image_url` 字段名 → 同样被互斥校验拦下
      - 参考图是 base64 data URL（`data:image/png;base64,...`）
    实测带参考图出的图**确实继承参考图画风**（纸底色/笔触质感/配色）。
    """
    if requests is None:
        raise RuntimeError("缺少 requests，请先运行 python scripts/prepare_env.py")
    payload = {
        "model": model,
        "input": {
            "messages": [
                {"role": "user", "content": _build_content(prompt, ref_image)}
            ]
        },
        "parameters": {
            "size": size,
            "n": 1,
            "watermark": False,
            "negative_prompt": negative,
        },
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    last_err = None
    for attempt in range(1, retries + 1):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=300)
            if r.status_code != 200:
                last_err = f"HTTP {r.status_code}: {r.text[:300]}"
                # 4xx 是参数/权限问题，换模型也没用，直接抛
                if r.status_code < 500:
                    raise RuntimeError(last_err)
                if attempt < retries:
                    wait = 3 * attempt
                    print(f"  [warn] 出图失败({attempt}/{retries}) {last_err}，{wait}s 后重试",
                          file=sys.stderr)
                    time.sleep(wait)
                    continue
                raise RuntimeError(last_err)
            data = r.json()
            url_out = _extract_image_url(data)
            if not url_out:
                raise RuntimeError(f"返回里没有图片 URL: {json.dumps(data)[:300]}")
            return _download(url_out, out)
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
            if attempt < retries:
                wait = 3 * attempt
                print(f"  [warn] 出图异常({attempt}/{retries}) {e}，{wait}s 后重试",
                      file=sys.stderr)
                time.sleep(wait)
                continue
            raise RuntimeError(f"出图失败: {last_err}") from e
    raise RuntimeError(f"出图失败: {last_err}")


def _archive_not_delete(path) -> None:
    """🔴 2026-12-11 用户：「不要删除images目录下的文件啊！！」

    原来这里直接 `_archive_not_delete(path)` —— 出图重试时把刚生成的
    图**删掉**。虽然是同一次运行内的事，但：
      1. 万一脚本中途挂掉，文件已经没了 → 不可恢复
      2. 用户明确要求 images 目录下的文件一张都不能删

    ⇒ 改成**改名归档**：移动到同目录的 `_rejected/` 子目录，
      文件还在，只是不再占用正式文件名。
    """
    try:
        if not path:
            return
        src = Path(path)
        if not src.exists():
            return
        dst_dir = src.parent / "_rejected"
        dst_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%H%M%S")
        dst = dst_dir / f"{src.stem}-rejected-{stamp}{src.suffix}"
        shutil.move(str(src), str(dst))
        print(f"  [keep] 已归档（不删除）→ {dst.name}", file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print(f"  [warn] 归档失败（文件保持原样）: {e}", file=sys.stderr)


def generate_one(
    prompt: str,
    out: Path,
    model: str | None = None,
    ar: str = "9:16",
    api_key: str | None = None,
    base_url: str | None = None,
    negative: str | None = None,
    style_template: str | None = None,
    retries: int = 3,
    check_watermark: bool = True,
    merged: bool = False,
    ref_image: Path | None = None,
) -> Path:
    """
    生成一张线稿图并落盘。返回输出路径。

    ⚠️ `ref_image`：参考图（风格锚点）。传了就带参考图出图，
    模型会继承它的画风/配色/笔触质感（实测有效）。

    **模型链路**：
      1. 主模型（默认 `qwen-image-3.0-pro`）
      2. 主模型带水印 → 同模型重出（最多 MAX_WATERMARK_RETRIES 次）
      3. 还是不行 → 切 fallback 模型（`wan2.7-image-pro`）
      4. fallback 也带水印 → 保留最后一张并告警（人工兜底）

    走 token-plan 网关的官方 multimodal-generation 端点。
    """
    key = api_key or get_api_key()
    base = (base_url or get_base_url()).rstrip("/")
    url = f"{base}{IMAGE_ENDPOINT}"
    size = AR_TO_SIZE.get(ar, AR_TO_SIZE["9:16"])

    # ⚠️ negative 没显式给时：跟着风格模板走，
    #    否则退回通用负向词（老的硬编码）。
    if negative is None:
        if style_template:
            from style_templates import build_style_negative, get_template
            negative = build_style_negative(get_template(style_template),
                                            merged=merged)
        elif merged:
            # ⚠️ 合并模式**不能**用 NEGATIVE_PROMPT —— 里面有
            #    "multiple panels, triptych, collage, storyboard, comic strip,
            #    grid layout, tiled"，这些词在合并模式下是**要什么**，
            #    留着等于自己否定自己。
            from style_templates import MERGED_NEGATIVE_EXTRA
            negative = MERGED_NEGATIVE_EXTRA
        else:
            negative = NEGATIVE_PROMPT

    # 🔴 2026-12-11 事故：NEGATIVE_PROMPT 里多写一个尾逗号 → 变成 tuple
    #    → JSON 序列化成数组 → API 报
    #    "Input should be a valid string: parameters.negative_prompt"
    #    ⚠️ 平时出图走 style_template 分支（返回 str）所以没炸，
    #    只有 make_cover_cards 传 style_template=None 才踩到。
    #    ⇒ 这里加硬防护：**任何来源的 negative 都必须是 str**。
    if not isinstance(negative, str):
        if isinstance(negative, (tuple, list)):
            negative = " ".join(x for x in negative if isinstance(x, str))
        else:
            negative = ""
    negative = negative.strip()

    # 模型链：显式指定就用它，否则走 默认链
    if model:
        chain = [model]
    else:
        chain = list(MODEL_CHAIN)
        cfg_model = _configured_model()
        if cfg_model:
            chain = [cfg_model] + [m for m in chain if m != cfg_model]

    last_err = None
    for mi, m in enumerate(chain):
        try:
            path = _request_image(prompt, out, m, size, key, url, negative, retries,
                                   ref_image=ref_image)
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"  [warn] 模型 {m} 出图失败: {e}", file=sys.stderr)
            if mi < len(chain) - 1:
                print(f"  [info] 切到 fallback 模型 {chain[mi + 1]}", file=sys.stderr)
                _archive_not_delete(out)
                continue
            raise

        if not check_watermark:
            return path

        # 水印重出（同模型）
        for i in range(MAX_WATERMARK_RETRIES):
            if not _has_watermark(path):
                return path
            print(f"  [warn] {path.name}（{m}）检出角落圆形水印，重出（第 {i+1} 次）",
                  file=sys.stderr)
            _archive_not_delete(path)
            path = _request_image(prompt, out, m, size, key, url, negative, retries,
                                   ref_image=ref_image)

        if not _has_watermark(path):
            return path

        # 这个模型重出多次仍带水印 → 切下一个模型
        if mi < len(chain) - 1:
            print(f"  [warn] 模型 {m} 重出 {MAX_WATERMARK_RETRIES} 次仍带水印，"
                  f"切到 {chain[mi + 1]}", file=sys.stderr)
            _archive_not_delete(out)
            continue
        print(f"  [warn] {path.name} 所有模型重出后仍带水印，保留（需人眼处理）",
              file=sys.stderr)
        return path

    raise RuntimeError(f"出图失败: {last_err}")


def _extract_image_url(data: dict) -> str | None:
    """
    从 multimodal-generation 响应里取图片 URL。

    响应结构（实测）：
      output.choices[0].message.content[0].image = "https://...png?Expires=..."
    qwen-image 同结构。
    """
    choices = (data.get("output") or {}).get("choices") or []
    for ch in choices:
        msg = ch.get("message") or {}
        for part in (msg.get("content") or []):
            if isinstance(part, dict):
                u = part.get("image") or part.get("image_url")
                if u:
                    return str(u)
    # 兜底：老式 text2image 结构
    results = (data.get("output") or {}).get("results") or []
    if results and results[0].get("url"):
        return str(results[0]["url"])
    return None


def _infer_n_cells(prompt: str) -> int:
    """
    从 prompt 自身推断合并模式的**真实格数**（1/2/3）。

    为什么要推断：`build_prompt` 需要知道格数才能给出**对应的构图描述**
    （单图居中 / 双图上下 / 三格分屏）。而 batch 规格第 4 段只带
    `panel`/`merged` 标记，**没有格数**。

    ⚠️ 不推断的后果（实测会静默出错）：
    单图幕的 prompt 里会同时出现
      「Grid: single-panel … Draw no frame, no border, no grid」
    和
      「Composition: … holds 3 separate mini-scenes in a fixed grid」
    → 模型自相矛盾，**会画出 3 格网格**，单图幕直接废掉。

    特征串来自 `gen_prompts._GRID_SPEC`：
      triptych(3) / dual-row(2) / single-panel(1)
    """
    if "**Grid**: single-panel" in prompt or "Grid: single-panel" in prompt:
        return 1
    if "**Grid**: dual-row" in prompt or "Grid: dual-row" in prompt:
        return 2
    if "**Grid**: triptych" in prompt or "Grid: triptych" in prompt:
        return 3
    # 兜底：数「Cell N —」标题
    import re as _re
    cells = set(_re.findall(r"###\s*Cell\s*(\d+)\s*—", prompt))
    if cells:
        return max(int(c) for c in cells)
    return 3


def _batch_items(spec: str) -> list[tuple[str, str, str, bool]]:
    """
    解析 batch 规格：prompt::out 或 prompt::out::ar 或 prompt::out::ar::panel
    （每行一条）

    panel 字段（可选）：'panel' / '1' 表示这是多画面拼贴的子图，
    要用方形构图规范 + 方形画布。
    """
    items = []
    for line in Path(spec).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        # ⚠️ 注释判定必须是「整行都是 #」，不能是 startswith("#") ——
        #    合并模式的 prompt 以 `## Image Specifications` 开头（baoyu 式
        #    Markdown 分节），startswith 会把**整条 prompt 当注释丢掉**，
        #    表现为「batch 文件没有有效条目」。
        if line.startswith("#") and not line.startswith("##"):
            continue
        parts = line.split("::")
        if len(parts) < 2:
            raise ValueError(
                f"batch 行格式错误（需 prompt::out[::ar[::panel]]）: {line}")
        prompt, out = parts[0], parts[1]
        ar = parts[2] if len(parts) > 2 else "9:16"
        tag = parts[3].strip().lower() if len(parts) > 3 else ""
        panel = tag in ("panel", "1", "true")
        merged = tag in ("merged", "merge", "grid")
        items.append((prompt, out, ar, panel, merged))
    return items


def _refresh_batch_fingerprint(work: Path, note: str) -> None:
    """批量出图后刷新资源清单指纹（I26）。

    语义（**不是**绕过闸门）：
      - 只在**已通过死开关 + 用户已确认资源清单**的批量循环内调用；
      - 用户原话 `quote` 与 `approved_at` **原样保留**，不伪造新授权；
      - 每次刷新在凭据里留 `batch_refresh_log` 审计条目；
      - 资源清单**真的**变了（用户换了参考图、删了目录）仍会被下一次校验抓到。

    ⇒ 闸门防的是「未经确认的改动」，不是「经用户授权的批次自己的产出」。
    """
    try:
        from version_dir import refresh_for_batch as _rb  # noqa: PLC0415
        _rb(work, note)
    except Exception as e:  # noqa: BLE001
        print(f"  [warn] 指纹刷新失败（不影响本批继续）: {e}", file=sys.stderr)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="生成白板风格线稿图")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--prompt", help="画面主体描述（会自动附加强制视觉规范）")
    g.add_argument("--batch", help="批量规格文件：每行 prompt::out[::ar]")
    p.add_argument("--work",
                   help="项目工作目录（出图前置校验用；**出图必填**）")
    p.add_argument("--no-notify", action="store_true",
                   help="不输出通知清单（默认：出图后输出绝对路径 + last_result.json）")
    p.add_argument("--out", help="输出图片路径（--prompt 模式）")
    p.add_argument("--outdir", help="输出目录（--batch 模式）")
    p.add_argument("--style-template", default=None,
                   help="风格模板 id（见 templates/styles.json）。"
                        "给了就用这套风格，替代默认的米黄手绘")
    p.add_argument("--list-styles", action="store_true",
                   help="列出所有风格模板")
    p.add_argument("--model", default=None,
                   help="出图模型（默认走模型链：qwen-image-3.0-pro → wan2.7-image-pro）")
    p.add_argument("--ar", default="9:16", choices=sorted(AR_TO_SIZE.keys()))
    p.add_argument("--base-url", help="token-plan 网关 host（默认自动取）")
    p.add_argument("--api-key",
                   help="出图 API key（默认取 token-plan 的）。"
                        "⚠️ 付费通道用 DashScope 官方 key + "
                        "https://dashscope.aliyuncs.com")
    p.add_argument("--no-rules", action="store_true",
                   help="不附加强制视觉规范（不建议）")
    p.add_argument("--extra", default="", help="附加提示词")
    p.add_argument("--ref-image", default=None,
                   help="参考图路径（风格锚点）。带上它出图，模型会继承参考图的画风/配色/笔触。"
                   "实测 content 字段名是 image，且必须与 text 拆成两项。")
    args = p.parse_args(argv)

    if args.list_styles:
        from style_templates import load_templates, template_summary
        print(template_summary(load_templates()))
        return 0

    # ⚠️ --api-key 优先（付费通道：DashScope 官方 key + dashscope.aliyuncs.com）
    api_key = (args.api_key or "").strip() or get_api_key()
    base = args.base_url or get_base_url()

    # 🔴 2026-12-11 用户要求：出图前**强制前置**，无一例外。
    #   闸门放在 gen_image.py **内部** ⇒ 任何调用方（probe_scene /
    #   probe_scene_split / probe_panel / redo_scenes / 未来新增）都逃不掉。
    #   ⇒ 不再有"旁路"。
    if not args.work:
        raise SystemExit(
            "[err] 出图必须给 --work（项目工作目录）—— "
            "用于出图前强制前置校验（资源清单 + 用户确认）。\n"
            "      没有 --work 就无法确认本地现有资源，一律不许出图。")
    from version_dir import check_plan_approved as _cpa
    _ok, _why = _cpa(Path(args.work).expanduser().resolve())
    if not _ok:
        raise SystemExit(
            "\n[gate] 🔒 出图前强制前置未通过 —— 一张图都不许出。\n"
            f"     {_why}\n"
            "     流程：\n"
            "       1. version_dir.py list --work <W>  拿资源清单\n"
            "       2. 把清单发给用户，等确认\n"
            "       3. version_dir.py approve --work <W> --quote \"用户原话\"")
    # 🔴 2026-12-19 I26 通用修复：**batch 模式下，每张落盘后刷新清单指纹**。
    #   根因：指纹随每张新图落盘而变 ⇒ 第 1 张出完就把自己的授权作废，
    #   第 2 张起全被 I22 拦（实测：11 套画风批量，第 1 套 2 张成功，
    #   后面 10 套全部「资源清单已变化」）。
    #   ⇒ 语义不变：只在**已通过死开关 + 用户已确认清单**的批量循环内刷新，
    #     用户原话原样保留，审计日志留痕。资源清单**真的**变了仍会被抓到。
    _batch_mode = bool(args.batch)
    _work = Path(args.work).expanduser().resolve()

    if args.batch:
        outdir = Path(args.outdir or "work/images")
        outdir.mkdir(parents=True, exist_ok=True)
        items = _batch_items(args.batch)
        if not items:
            print("[err] batch 文件没有有效条目", file=sys.stderr)
            return 1
        # ⚠️ 参考图（风格锚点）—— 有就带上，模型继承它的画风/配色
        ref_path = None
        if getattr(args, "ref_image", None):
            rp = Path(args.ref_image)
            if not rp.exists():
                print(f"[err] 参考图不存在: {rp}", file=sys.stderr)
                return 1
            ref_path = rp
            print(f"[images] 参考图: {rp.name}", file=sys.stderr)
        for i, (prompt, out, ar, panel, merged) in enumerate(items, 1):
            # ⚠️ 合并模式必须带**真实格数**，否则构图描述恒为 3 格 →
            #    单图幕会同时被要求「单图」和「3 格网格」→ 模型画错。
            n_cells = _infer_n_cells(prompt) if merged else 3
            final_prompt = (prompt if args.no_rules
                            else build_prompt(prompt, args.extra, panel,
                                              args.style_template,
                                              merged=merged,
                                              n_cells=n_cells))
            dest = outdir / out
            # 🔴 2026-12-11 用户要求：「不合格的图片或目录禁止删除或覆盖，
            #   保留进行对比，用版本号区分」⇒ 目标已存在就**拒绝**，不覆盖。
            if dest.exists():
                print(f"  [err] 禁止覆盖已有文件: {dest}\n"
                      f"        ⇒ 请出到新的版本目录（version_dir.py next）",
                      file=sys.stderr)
                return 1
            print(f"[{i}/{len(items)}] 出图 -> {dest}  ({ar}"
                  f"{' panel' if panel else ''}"
                  f"{' merged ' + str(n_cells) + '格' if merged else ''}"
                  f"{' ' + args.style_template if args.style_template else ''})",
                  file=sys.stderr)
            try:
                generate_one(final_prompt, dest, args.model, ar, api_key, base,
                             style_template=args.style_template, merged=merged,
                             ref_image=ref_path)
                # ⚠️ 尺寸不符就重试一次（2026-10-28 实测）：
                #    fallback 模型（wan2.7-image-pro）经常无视 size 参数，
                #    9:16 请求却返回 1024×1024 方图 —— 塞进窄竖条格子会上下留白 21%。
                #    用主模型重试一次即可拿回正确尺寸。
                exp = _expected_size(ar)
                if exp:
                    from PIL import Image as _PILImage  # noqa: PLC0415
                    try:
                        with _PILImage.open(dest) as _im:
                            got = _im.size
                    except Exception:  # noqa: BLE001
                        got = None
                    if got and got != exp:
                        print(f"  [warn] 尺寸不符（期望 {exp}，实得 {got}）"
                              f" → 用主模型 {PRIMARY_MODEL} 重试", file=sys.stderr)
                        generate_one(final_prompt, dest, PRIMARY_MODEL, ar, api_key,
                                     base, style_template=args.style_template,
                                     merged=merged, ref_image=ref_path)
                print(f"  [ok] {dest}", file=sys.stderr)
                # 每次出图都输出绝对路径 + 落盘 last_result.json ——
                # 回报不依赖 agent 在线，便于上层直接把结果展示给用户。
                if not args.no_notify:
                    try:
                        import notify_image as _ni  # noqa: PLC0415
                        _ni.notify(dest, note=f"✅ 出图完成：{dest.name}")
                    except Exception as e:  # noqa: BLE001
                        print(f"  [warn] 输出通知清单失败: {e}", file=sys.stderr)
            except Exception as e:  # noqa: BLE001
                print(f"  [err] 失败: {e}", file=sys.stderr)
                # 🔴 I26：即使失败也要刷新指纹（前面几张已经落盘了）
                if _batch_mode:
                    _refresh_batch_fingerprint(_work, "批量出图中途失败")
                return 1
            finally:
                # 🔴 2026-12-19 I26 通用修复：**每张落盘后刷新清单指纹**。
                #   必须放在 finally（成功/失败都执行）且在**落盘之后**。
                #   语义：只在已通过死开关 + 用户已确认清单的批量循环内刷新，
                #   用户原话原样保留，审计日志留痕（见 version_dir.refresh_for_batch）。
                if _batch_mode:
                    _refresh_batch_fingerprint(_work, f"批量出图第 {i} 张落盘后自动刷新")
        print(f"\n完成：{len(items)} 张，输出目录 {outdir.resolve()}")
        return 0

    if not args.out:
        print("[err] --prompt 模式必须给 --out", file=sys.stderr)
        return 1
    final_prompt = (args.prompt if args.no_rules
                    else build_prompt(args.prompt, args.extra, False,
                                      args.style_template))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    generate_one(final_prompt, out, args.model, args.ar, api_key, base,
                 style_template=args.style_template)
    print(f"[ok] {out}")
    print(f"PROMPT={final_prompt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
