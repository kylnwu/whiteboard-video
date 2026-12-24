#!/usr/bin/env python3
"""
小红书 / 视频号 **封面卡片** 生成器（竖版 3:4）

⚠️⚠️ 为什么要单独一条路线（不复用白板的墨迹渲染器）：
   - 白板路线把图片当「墨迹」逐笔画出 → 卡片是**色块+文字**，会被画成乱涂
   - 卡片要的是**精准的中文排版**，墨迹 mask 做不了
   - 卡片要的是**贴纸拼贴**，不是线条生长

✅ 本脚本的分工（关键）：
   | 部分           | 谁来做 | 为什么                          |
   |----------------|--------|---------------------------------|
   | 四角贴纸插画    | AI 生图 | 手绘水彩质感，程序画不出来      |
   | 贴纸角位/大小/  | **PIL** | 角位要 100% 准，不能赌 AI      |
   |   倾斜          |        |                                |
   | 中文标题/标签   | **PIL 排版** | AI 生图写中文会出乱码/伪字     |
   | 不规则波浪边框  | **PIL** | 手绘感必须程序算（噪声路径）    |
   | 免责语/水印     | PIL 排版 | 要精确对位 + 小字清晰          |

   ⚠️ 之前实测过：qwen-image-3.0-pro 能写对中文，但**换模型就废**，
   且标题错一个字整张卡就废了 —— 文字必须程序可控。

═══════════════════════════════════════════════════════════════
【架构 v2】四角贴纸走「AI 出四象限图 → 程序切 → 程序贴」
═══════════════════════════════════════════════════════════════
   v1：AI 直接画一张整卡（3:4），四个角自己发挥
       → 实测踩坑：AI 位置画不准（贴纸跑到中间压住标题）、
                  四个角和文案不相关、还可能连成一条带
   v2：AI 出 **1:1 四象限图**，每象限一个独立贴纸（孤立、纯白底）
       → 程序切成四象限 → 抠图去背 → 自动裁切 → 贴到精确角位
       → 好处：① 角位 100% 准 ② 只烧 1 次生图 ③ 每个角可单独
               换成跟文案强相关的图案

用法：
    # 1) agent 写 specs（JSON）—— corners 按文案逐角指定
    # 2) 出四象限贴纸图
    # 3) 程序切 + 贴 + 排中文 + 画波浪边框
    python make_cover_cards.py --work $W --specs $W/cover_specs.json \
        --stage art      # 出四象限图
    python make_cover_cards.py --work $W --specs $W/cover_specs.json \
        --stage compose  # 切贴纸 + 排版 + 合成
    python make_cover_cards.py --work $W --specs $W/cover_specs.json \
        --stage all      # 两步一起
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = SKILL_ROOT / "scripts"

# ── 封面「模板底图」（2026-12-03 用户定稿）────────────────────────
# ⚠️ 底色 + 边框 + 免责声明 + 水印 = **定稿不变**（不含贴纸/标题）。
#    compose 时从这张图起步 → 所有封面的底图层**像素级完全一致**。
#    只对 3x4（1080×1440）有效；其他比例回退到代码生成。
BASE_TEMPLATE_DIR = SKILL_ROOT / "assets" / "reference"
BASE_TEMPLATE_NAME = "cover-base-3x4.png"


def _base_template_path() -> Path:
    return BASE_TEMPLATE_DIR / BASE_TEMPLATE_NAME


def _load_base_template() -> Image.Image | None:
    """读模板底图；尺寸不匹配当前预设则返回 None（回退代码生成）。"""
    tp = _base_template_path()
    if not tp.exists():
        return None
    try:
        img = Image.open(tp).convert("RGBA")
    except Exception:  # noqa: BLE001
        return None
    if img.size != (CANVAS_W, CANVAS_H):
        return None
    return img
sys.path.insert(0, str(SCRIPT_DIR))

import numpy as np
import zlib  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

# ── 字体（跨平台解析，见 cjk_font.py）─────────────────────────────────
import cjk_font  # noqa: E402

FONT_BLACK = cjk_font.resolve_font("black") or ""
FONT_BOLD = cjk_font.resolve_font("bold") or ""
FONT_MED = cjk_font.resolve_font("medium") or ""

CREAM = (253, 250, 241)                  # #FDFAF1 实测底色
INK = (26, 23, 18)                       # #1A1712 实测文字色
GREY = (122, 116, 105)                   # 免责语 / 水印
BORDER_INK = (90, 76, 60)                # 边框深棕（手绘轮廓）
BORDER_DASH = (176, 168, 155)            # 内圈虚线

# ── 封面「定稿固定项」（2026-12-03 用户拍板）───────────────────────
# ⚠️ 这些**每次出封面都一样**，换文案时不要改：
#      背景色 CREAM / 边框虚线 BORDER_DASH / 水印 / 免责声明
#    可变的只有：**四角图案（corners）+ 大标题（title）+ 小标题（caption）**
#
# ⚠️ 为什么内置在代码里而不是每次写进 spec：
#    手写 = 每次都可能填错或漏填 → 固定项就变了。
#    内置 = **spec 不写就是定稿值**；真要改时 spec 显式覆盖（留给以后）。
COVER_FIXED: dict = {
    "disclaimer": "健康科普 · 不代替医生诊断",   # 免责小字（标题正下方）
    "watermark": "老农不想老",                  # 右下角水印
    "watermark_size": 38,                      # 水印字号
    "watermark_color": (196, 198, 201, 26),    # 浅银灰 + alpha 26/255 ≈ 10%
}


def _erase_disclaimer(canvas: Image.Image, text: str, y: int,
                      font_path: str = FONT_MED, size: int = 32) -> None:
    """用底色精确擦掉画布上某个位置的免责语（用于 caption 场景重画）。

    ⚠️ 擦除范围 = 该行文字的墨迹 bbox + 6px 余量；
       不碰其他像素 → 底图层一致性不受影响。
    """
    if not text:
        return
    f = _font(font_path, size)
    bb = f.getbbox(text)
    dw = bb[2] - bb[0]
    x = (CANVAS_W - dw) // 2
    pad = 6
    box = (x + bb[0] - pad, y + bb[1] - pad,
           x + bb[2] + pad, y + bb[3] + pad)
    ImageDraw.Draw(canvas).rectangle(box, fill=CREAM + (255,))


def _fixed(spec: dict, key: str):
    """取固定项：spec 显式给了就用 spec 的（真要改时），否则用定稿值。"""
    v = spec.get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        return COVER_FIXED.get(key)
    return v

# ══════════════════════════════════════════════════════════════════════
# 【画布预设】—— 比例不同 → 版式常量全不同，改比例必须整体重排
# ══════════════════════════════════════════════════════════════════════
# ⚠️ 用户拍板（2026-11-27）：**视频号封面用 3:4 = 1080×1440**，
#    「目前最通用的标准」。
#    （官方推荐区间是竖版 9:16 ~ 6:7，3:4 落在区间内 → 不会被裁切。）
# ⚠️ 我曾按搜索结果排第一的「6:7」去做，被用户当场纠正 —— 比例这事
#    **先问用户**，别自己按搜索排序拍板。
#
# ✅ 做成预设的原因：比例一换，标题区/贴纸锚点/免责语位置**全部**要重排。
#    写死一套 → 换平台就得改代码重排（这次已经返工过一次）。
#    现在换比例 = 切一个 preset，版式常量整体跟着走。
CANVAS_PRESETS: dict[str, dict] = {
    "3x4": {           # ⭐ 视频号封面（默认，用户拍板）
        "w": 1080, "h": 1440,
        "border_margin": 40, "border_radius": 46, "border_amp": 17,
        "title_top": 372, "title_bottom": 940,
        "disclaimer_y": 972, "watermark_pos": (962, 1352),
        "tag_pos": [78, 88], "tag_size": 66, "tag_pad": (20, 14),
        "corners": {
            # ⚠️ 左上贴纸要**让出**左上角给 K 徽章（参考图里 K 牌在香蕉**左上方**，
            #    不重叠）→ 锚点往右下偏
            "tl": ((238, 250), (296, 258)),
            "tr": ((894, 214), (330, 285)),
            "bl": ((190, 1170), (350, 300)),
            "br": ((890, 1170), (350, 300)),
        },
    },
    "6x7": {           # 视频号官方推荐竖版（备选）
        "w": 1080, "h": 1260,
        "border_margin": 40, "border_radius": 44, "border_amp": 13,
        "title_top": 316, "title_bottom": 812,
        "disclaimer_y": 848, "watermark_pos": (958, 1178),
        "tag_pos": [74, 82], "tag_size": 62, "tag_pad": (18, 13),
        "corners": {
            "tl": ((236, 234), (286, 236)),
            "tr": ((902, 186), (300, 244)),
            "bl": ((182, 1044), (320, 258)),
            "br": ((898, 1044), (320, 258)),
        },
    },
    "9x16": {          # 竖版全屏（封面要铺满播放页时用）
        "w": 1080, "h": 1920,
        "border_margin": 40, "border_radius": 46, "border_amp": 17,
        "title_top": 560, "title_bottom": 1320,
        "disclaimer_y": 1360, "watermark_pos": (962, 1830),
        "tag_pos": [78, 88], "tag_size": 66, "tag_pad": (20, 14),
        "corners": {
            "tl": ((238, 250), (296, 258)),
            "tr": ((894, 214), (330, 285)),
            "bl": ((190, 1650), (350, 300)),
            "br": ((890, 1650), (350, 300)),
        },
    },
}

# 当前生效的版式常量（由 set_preset() 写入）
CANVAS_W, CANVAS_H = 1080, 1440
BORDER_MARGIN = 40
BORDER_RADIUS = 46
BORDER_AMP = 17
BORDER_DASH_INSET = 14
TITLE_TOP, TITLE_BOTTOM = 372, 940
TITLE_MAX_W = 890
DISCLAIMER_Y = 972
WATERMARK_POS = (962, 1352)
TAG_POS, TAG_SIZE, TAG_PAD = [78, 88], 66, (20, 14)
CORNER_ANCHORS: dict[str, tuple] = {}


def set_preset(name: str) -> dict:
    """
    切换画布预设（比例）→ 同步写入全套版式常量。

    ✅ 换比例 = 切 preset，版式整体跟着走（标题区/贴纸锚点/免责语位置）。
    ⚠️ 用法：`set_preset("3x4")` 必须在**任何**版式计算之前调用。
    """
    if name not in CANVAS_PRESETS:
        raise ValueError(f"未知画布预设 {name!r}，可选：{list(CANVAS_PRESETS)}")
    global CANVAS_W, CANVAS_H, BORDER_MARGIN, BORDER_RADIUS, BORDER_AMP
    global TITLE_TOP, TITLE_BOTTOM, DISCLAIMER_Y, WATERMARK_POS
    global TAG_POS, TAG_SIZE, TAG_PAD
    p = CANVAS_PRESETS[name]
    CANVAS_W, CANVAS_H = p["w"], p["h"]
    BORDER_MARGIN = p["border_margin"]
    BORDER_RADIUS = p["border_radius"]
    BORDER_AMP = p["border_amp"]
    TITLE_TOP, TITLE_BOTTOM = p["title_top"], p["title_bottom"]
    DISCLAIMER_Y = p["disclaimer_y"]
    WATERMARK_POS = p["watermark_pos"]
    TAG_POS = list(p["tag_pos"])
    TAG_SIZE = p["tag_size"]
    TAG_PAD = p["tag_pad"]
    CORNER_ANCHORS.clear()
    CORNER_ANCHORS.update(p["corners"])
    return p


set_preset("3x4")   # 默认：视频号 3:4


# ── 排版工具 ────────────────────────────────────────────────────────────
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    if path and Path(path).is_file():
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.truetype(cjk_font.require_font("bold"), size)


def _fit_font(text: str, max_w: int, start: int, min_size: int = 34,
              font_path: str = FONT_BLACK) -> ImageFont.FreeTypeFont:
    """标题自动缩放：保证单行不超 max_w。"""
    size = start
    while size > min_size:
        f = _font(font_path, size)
        if f.getbbox(text)[2] - f.getbbox(text)[0] <= max_w:
            return f
        size -= 2
    return _font(font_path, min_size)


# ⚠️ 中文断行禁则：这些字**不能出现在行首**（会显得很业余）
#    「要」被切下来单独一行 = 「叶酸不止孕妇需 / 要」，一眼看出是机器排的
_NO_LINE_START = "要的了和与及或也就都很更还再又才只把被让使对从到在是不无有会能可"


def _wrap_cn(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """按宽度折行 —— 带中文断行禁则，避免把词/短语切在行首。

    ⚠️ 参考图那种两行标题是**语义断行**（「叶酸不止孕妇需要」/「中老年大脑更需要」），
       不是机械按字宽切断。禁则表能避免最难看的那类错误。
    """
    # ⚠️ 显式 \n 分段：每段**独立折行**（agent 写 \n 就是指定语义断行，
    #    不能把第二段又拆开 —— 实测踩过）
    out: list[str] = []
    for seg in text.split("\n"):
        if not seg.strip():
            continue
        cur = ""
        for ch in seg:
            trial = cur + ch
            w = font.getbbox(trial)[2] - font.getbbox(trial)[0]
            if w > max_w and cur:
                if ch in _NO_LINE_START and len(cur) > 1:
                    out.append(cur[:-1])
                    cur = cur[-1] + ch
                else:
                    out.append(cur)
                    cur = ch
            else:
                cur = trial
        if cur:
            out.append(cur)
    return out


# ══════════════════════════════════════════════════════════════════════
# 【不规则手绘边框】—— numpy 噪声路径
# ══════════════════════════════════════════════════════════════════════
def _noise1d(n: int, seed: int, octaves: int = 6) -> np.ndarray:
    """
    生成 1D 归一化噪声序列（值域 [-1, 1]）。

    ⚠️ 用多倍频正弦叠加（value noise 的简化版）：
       单频正弦太"机械"，多倍频才像手抖画出来的线。
    """
    rng = np.random.default_rng(seed)
    y = np.zeros(n, dtype=np.float64)
    x = np.arange(n, dtype=np.float64) / n
    for k in range(octaves):
        freq = 2 ** k
        # ⚠️ 衰减别太狠：amp 1/freq^1.25 会把高频压到几乎没起伏
        #    → 手绘感出不来（实测踩过：噪声太弱 → 看起来还是规整矩形）
        amp = 1.0 / (freq ** 0.85)
        phase = rng.uniform(0, 2 * math.pi)
        y += amp * np.sin(2 * math.pi * freq * x + phase)
    # 归一化到 [-1,1]（保持形状，只缩放）
    m = np.max(np.abs(y))
    return y / m if m > 0 else y


def _rounded_rect_path(w: int, h: int, margin: int, radius: int,
                       n_edge: int = 240, n_corner: int = 44
                       ) -> list[tuple[float, float]]:
    """
    生成一条**闭合的圆角矩形基线路径**（无噪声），按弧长均匀采样。

    ⚠️ 走「真圆弧」而不是贝塞尔：
       之前用二次贝塞尔做圆角，控制点取错方向 → 四个角画出了尖刺+交叉线
       （实测踩过：角上像被剪刀剪了个口子，非常难看）。
       圆弧是解析式，不会出这种错。
    """
    x0 = y0 = float(margin)
    x1 = float(w - margin)
    y1 = float(h - margin)
    r = float(min(radius, (x1 - x0) / 2 - 1, (y1 - y0) / 2 - 1))
    pts: list[tuple[float, float]] = []

    def edge(ax, ay, bx, by):
        for i in range(n_edge):
            t = i / n_edge
            pts.append((ax + (bx - ax) * t, ay + (by - ay) * t))

    def arc(cx, cy, a0, a1):
        """圆弧（角度制，顺时针为正）。"""
        for i in range(n_corner):
            t = i / n_corner
            a = math.radians(a0 + (a1 - a0) * t)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

    # 顺时针（y 向下）：上边 → 右上 → 右边 → 右下 → 底边 → 左下 → 左边 → 左上
    edge(x0 + r, y0, x1 - r, y0)
    arc(x1 - r, y0 + r, -90, 0)
    edge(x1, y0 + r, x1, y1 - r)
    arc(x1 - r, y1 - r, 0, 90)
    edge(x1 - r, y1, x0 + r, y1)
    arc(x0 + r, y1 - r, 90, 180)
    edge(x0, y1 - r, x0, y0 + r)
    arc(x0 + r, y0 + r, 180, 270)
    return pts


def _edge_noise(n: int, seed: int) -> np.ndarray:
    """
    生成一条边的 1D 起伏序列（值域约 [-1, 1]），**两端强制归零**。

    ⚠️ 两端归零是关键：让每条边的起点/终点都回到基线，
       四个角才能干净地接上（角上不会因为噪声跳变而起毛刺）。

    形状：低频为主（像手绘时手腕画的长弧）+ 少量高频（手抖）。
    """
    y = _noise1d(n, seed)
    # 两端渐入（cos 窗）：t=0 和 t=1 处为 0
    t = np.linspace(0.0, 1.0, n)
    win = np.sin(np.pi * t) ** 0.6
    y = y * win
    m = np.max(np.abs(y))
    return y / m if m > 0 else y


def _wobbly_path(w: int, h: int, margin: int, radius: int, amp: float,
                 seed: int, n_edge: int = 240, n_corner: int = 44
                 ) -> list[tuple[float, float]]:
    """
    生成一条**手绘感的不规则闭合路径**，且**上下左右对称平衡**。

    ✅ 关键设计（用户明确要求：「不能上窄下宽 / 上宽下窄，
       四个角的宽窄要平衡」）：

       1. **四条边各自独立采样噪声**（不是整圈连续噪声）
          → 整圈连续噪声会让上下边各自随机 → 实测上下内缩差 17.5px，
            视觉上就是「上窄下宽」（用户原话）
       2. **对边镜像**：下边用上边噪声的**反向**，右边用左边噪声的反向
          → 上下两边的起伏形状完全一致、左右两边完全一致
          → 四个角的「宽窄」天然平衡
       3. **两端归零**（`_edge_noise` 的 cos 窗）
          → 每条边起点/终点回到基线 → 四个角干净接上，不起毛刺
       4. 基线是**真圆角矩形**（圆弧，不是贝塞尔）→ 角部不会有尖刺
       5. 外圈实线和内圈虚线**共用同一噪声场**（同 seed）→ 两条线平行

    ⚠️ 对边镜像 = 「上下/左右对称」但**不是**「180° 旋转对称」。
       参考图（用户给的 9 宫格）实测：左/右内缩差 1~3px、上/下差 0~11px
       → 上下左右**大致**平衡，允许一点点手绘随机性。
       ✅ 所以镜像后再叠一层**极小的独立抖动**（振幅 ≤ 2px）
       —— 有手绘的随意感，但不会破坏平衡。
    """
    x0 = y0 = float(margin)
    x1 = float(w - margin)
    y1 = float(h - margin)
    r = float(min(radius, (x1 - x0) / 2 - 1, (y1 - y0) / 2 - 1))

    # ① 四条边的噪声（对边用同 seed 的反向 → 镜像）
    #    top: 左→右    bottom: 右→左（用 top 反转）
    #    left: 上→下   right: 下→上（用 left 反转）
    n_top = _edge_noise(n_edge, seed)
    n_bottom = n_top[::-1].copy()
    n_left = _edge_noise(n_edge, seed + 101)
    n_right = n_left[::-1].copy()

    # ② 极小的独立抖动（打破"太对称"的机械感，振幅 ≤ 2px）
    rng = np.random.default_rng(seed + 977)
    jitter = rng.uniform(-1.0, 1.0, n_edge) * (amp * 0.10)

    pts: list[tuple[float, float]] = []

    def edge(ax, ay, bx, by, noise, nx, ny):
        """一条边：沿 (ax,ay)→(bx,by)，沿法向 (nx,ny) 施加噪声偏移。"""
        for i in range(n_edge):
            t = i / n_edge
            x = ax + (bx - ax) * t
            y = ay + (by - ay) * t
            off = noise[i] * amp + jitter[i]
            pts.append((x + nx * off, y + ny * off))

    def arc(cx, cy, a0, a1):
        """圆弧（角部）：**不加噪声**（角要干净对称）。"""
        for i in range(n_corner):
            t = i / n_corner
            a = math.radians(a0 + (a1 - a0) * t)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

    # 顺时针（y 向下）。法向取**朝外**方向：
    #   上边 → (0,-1)  右边 → (1,0)  底边 → (0,1)  左边 → (-1,0)
    edge(x0 + r, y0, x1 - r, y0, n_top, 0.0, -1.0)
    arc(x1 - r, y0 + r, -90, 0)
    edge(x1, y0 + r, x1, y1 - r, n_right, 1.0, 0.0)
    arc(x1 - r, y1 - r, 0, 90)
    edge(x1 - r, y1, x0 + r, y1, n_bottom, 0.0, 1.0)
    arc(x0 + r, y1 - r, 90, 180)
    edge(x0, y1 - r, x0, y0 + r, n_left, -1.0, 0.0)
    arc(x0 + r, y0 + r, 180, 270)
    return pts


def _stroke_path(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]],
                 color, width: int, dash: int | None = None,
                 gap: int | None = None, closed: bool = True) -> None:
    """沿路径画线；dash/gap 给定则画虚线。"""
    seq = list(pts) + ([pts[0]] if closed else [])
    if dash is None:
        for i in range(len(seq) - 1):
            draw.line([seq[i], seq[i + 1]], fill=color, width=width)
        return
    gap = gap or dash
    # 按弧长推进画虚线
    on = True
    remain = dash if on else gap
    for i in range(len(seq) - 1):
        x0, y0 = seq[i]
        x1, y1 = seq[i + 1]
        seglen = math.hypot(x1 - x0, y1 - y0)
        t = 0.0
        while t < seglen:
            step = min(remain, seglen - t)
            t2 = t + step
            if on:
                ax = x0 + (x1 - x0) * (t / seglen)
                ay = y0 + (y1 - y0) * (t / seglen)
                bx = x0 + (x1 - x0) * (t2 / seglen)
                by = y0 + (y1 - y0) * (t2 / seglen)
                draw.line([(ax, ay), (bx, by)], fill=color, width=width)
            t = t2
            remain -= step
            if remain <= 1e-6:
                on = not on
                remain = dash if on else gap


def _clip_to_border(layer: Image.Image, seed: int = 7) -> Image.Image:
    """
    用**内虚线路径**生成 mask，裁掉越界部分（贴纸不许压出卡片）。

    ⚠️ 实测踩过：右上角的贴纸画得太大 → 直接压出卡片外，
       看着像渲染错误。逐个检查尺寸会漏（旋转后尺寸会变），
       ✅ 正确做法：全部贴纸画在同一图层，最后用 mask 一次性裁。

    实现：把闭合路径栅格化成多边形 → PIL 的 ImageDraw.polygon 填充
    → 拿到「内部」mask（255=内部）→ 与图层 alpha 相乘。
    """
    path = _wobbly_path(CANVAS_W, CANVAS_H,
                        BORDER_MARGIN + BORDER_DASH_INSET,
                        max(8, BORDER_RADIUS - BORDER_DASH_INSET),
                        BORDER_AMP * 0.92, seed)
    mask = Image.new("L", (CANVAS_W, CANVAS_H), 0)
    ImageDraw.Draw(mask).polygon([(int(x), int(y)) for x, y in path], fill=255)
    # 羽化 1px，避免锯齿硬边
    mask = mask.filter(ImageFilter.GaussianBlur(0.8))
    layer = layer.copy()
    a = layer.getchannel("A")
    layer.putalpha(Image.composite(a, Image.new("L", a.size, 0), mask))
    return layer


def _watermark_pos(canvas_w: int, canvas_h: int, wm: str, font) -> tuple[int, int]:
    """
    水印压在**右下角内虚线**上 —— 平台裁图 / 加角标时不易被切掉。

    ⚠️ 踩过的坑：早先把水印位置写死成 (962, 1352)，而 3x4 画布宽只有 1080
       → 文字宽 132px 时右端 1094 **超出画布**，被裁掉半个字。
    ⇒ 位置必须**按画布尺寸动态算**，不能写死坐标。

    几何依据：
      内虚线在距边 (BORDER_MARGIN + BORDER_DASH_INSET) 处
      → 底段虚线 y = canvas_h - m
      → 水印墨迹的**垂直中心**对齐这条线（真正「压在线上」）
      → 水平方向右端留 20px 内边距（不贴死画布边）
    """
    bb = font.getbbox(wm)
    m = BORDER_MARGIN + BORDER_DASH_INSET
    line_y = canvas_h - m
    # ⚠️ PIL 的 text() 定位是「左上角」，墨迹实际起点是 bbox[1] / bbox[2]
    y = int(line_y - (bb[1] + bb[3]) / 2)
    # ⚠️ 右边距不能小：文字太长会压过**外圈实线**（距边 40px）甚至出画布。
    #    76px 让水印收在虚线转角内侧，只压底段虚线。
    x = int(canvas_w - 76 - bb[2])
    return (x, y)


def _draw_hand_border(canvas: Image.Image, seed: int = 7) -> None:
    """
    画参考图那种**手绘不规则边框**：
      - 外圈：深棕实线（手绘波浪）
      - 内圈：浅灰虚线（与外圈同形，内缩）

    ⚠️ 与参考图的差别：参考图外圈线更细（约 3px）、起伏更柔和。
    """
    d = ImageDraw.Draw(canvas)
    outer = _wobbly_path(CANVAS_W, CANVAS_H, BORDER_MARGIN, BORDER_RADIUS,
                         BORDER_AMP, seed)
    _stroke_path(d, outer, BORDER_INK + (255,), 3)
    inner = _wobbly_path(CANVAS_W, CANVAS_H,
                         BORDER_MARGIN + BORDER_DASH_INSET,
                         max(8, BORDER_RADIUS - BORDER_DASH_INSET),
                         BORDER_AMP * 0.92, seed)
    _stroke_path(d, inner, BORDER_DASH + (255,), 2, dash=13, gap=11)


# ══════════════════════════════════════════════════════════════════════
# 【四角贴纸】—— 抠图 / 白边 / 投影 / 精确贴位
# ══════════════════════════════════════════════════════════════════════
def _extract_sticker(quad: Image.Image) -> Image.Image | None:
    """
    从一个象限里抠出贴纸（去白底 → 自动裁切到内容 bbox）。

    ⚠️ 去底判定用「亮度高 + 低饱和」→ 对 AI 生成的纯白/近白底有效。
    """
    rgba = quad.convert("RGBA")
    px = rgba.load()
    w, h = rgba.size
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            mx, mn = max(r, g, b), min(r, g, b)
            if mx >= 224 and (mx - mn) <= 22:
                px[x, y] = (r, g, b, 0)
    alpha = rgba.getchannel("A")
    if alpha.getbbox() is None:
        return None
    alpha = alpha.filter(ImageFilter.GaussianBlur(0.7))
    rgba.putalpha(alpha)
    bbox = alpha.getbbox()
    if bbox is None:
        return None
    return rgba.crop(bbox)


def _sticker_white_border(sticker: Image.Image, border_w: int = 13) -> Image.Image:
    """给贴纸加一圈白边（die-cut 纸贴效果）。"""
    w, h = sticker.size
    a = sticker.getchannel("A")
    # 膨胀 alpha（MaxFilter 每次外扩 ~1px）
    dil = a
    for _ in range(max(1, border_w)):
        dil = dil.filter(ImageFilter.MaxFilter(3))
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    white = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    white.putalpha(dil)
    out.alpha_composite(white)
    out.alpha_composite(sticker)
    return out


def _place_sticker(sticker: Image.Image, corner: str,
                   seed: int = 0, tilt: float | None = None
                   ) -> tuple[Image.Image, int, int]:
    """
    把贴纸精确贴到指定角位（程序说了算，不赌 AI 画得准）。

    ✅ 贴纸带：白边（die-cut）+ 柔和投影 → 看起来是"贴在纸上"不是"印刷"

    ⚠️ 返回 (贴好的贴纸图层, 左, 上) —— 位置由调用方决定，
       这样可以在**同一张图层**上放全部四个贴纸，
       最后统一用边框 mask 裁掉越界部分（比逐个检查靠谱）。
    """
    (cx, cy), (max_w, max_h) = CORNER_ANCHORS[corner]
    s = min(max_w / sticker.width, max_h / sticker.height, 1.0)
    if s < 1.0:
        sticker = sticker.resize((max(1, int(sticker.width * s)),
                                  max(1, int(sticker.height * s))), Image.LANCZOS)
    # 手贴感：轻微倾斜（固定种子 → 可复现）
    if tilt is None:
        # ⚠️⚠️ 必须用**跨进程稳定**的哈希（zlib.crc32），不能用内置 hash()：
        #    内置 hash(str) 受 PYTHONHASHSEED 随机化 → 每次进程倾斜角都不同
        #    → 贴纸位置每次变 → 封面像素每次都不同（实测 14.8% 像素在变）
        stable = zlib.crc32(corner.encode("utf-8")) % 1000
        rng = np.random.default_rng(seed * 977 + stable)
        tilt = float(rng.uniform(-7, 7))
    if abs(tilt) > 0.5:
        sticker = sticker.rotate(tilt, resample=Image.BICUBIC, expand=True)
    return sticker, cx - sticker.width // 2, cy - sticker.height // 2


def _split_quadrants(art: Image.Image) -> dict[str, Image.Image]:
    """把 AI 出的四象限图切成 4 块。"""
    w, h = art.size
    hw, hh = w // 2, h // 2
    return {
        "tl": art.crop((0, 0, hw, hh)),
        "tr": art.crop((hw, 0, w, hh)),
        "bl": art.crop((0, hh, hw, h)),
        "br": art.crop((hw, hh, w, h)),
    }


def check_quadrant_has_content(quad: Image.Image, min_ratio: float = 0.004) -> tuple[bool, float]:
    """检测象限里有没有实际内容（贴纸），没有就说明 AI 画漏了。"""
    rgba = quad.convert("RGBA")
    px = rgba.load()
    w, h = rgba.size
    cnt = 0
    total = 0
    STEP = 2
    for y in range(0, h, STEP):
        for x in range(0, w, STEP):
            r, g, b, _ = px[x, y]
            mx, mn = max(r, g, b), min(r, g, b)
            total += 1
            if not (mx >= 224 and (mx - mn) <= 22):
                cnt += 1
    ratio = cnt / max(1, total)
    return ratio >= min_ratio, ratio


# ── 四角图案的语义兜底库 ────────────────────────────────────────────────
# ⚠️ spec 里没写 corners 时，按标题关键词猜一套跟内容相关的图案。
#    目的：即使 agent 偷懒不写 corners，图案也不会跟文案脱节。
CORNER_HINTS: dict[str, dict[str, str]] = {
    "钾": {"tl": "a bunch of bananas and potato slices",
           "tr": "a salt shaker with steam and a plate of food",
           "bl": "leafy green vegetables and potatoes",
           "br": "a blood pressure monitor and a heart shield"},
    "叶酸": {"tl": "a bowl of spinach and broccoli",
             "tr": "a cute cartoon brain with sparkles",
             "bl": "a bowl of red beans and nuts",
             "br": "an egg and a glass of milk"},
    "铁": {"tl": "spinach and a piece of red meat",
           "tr": "a small cartoon blood drop character",
           "bl": "clams and a piece of liver",
           "br": "a strong cartoon character holding an iron barbell"},
    "钙": {"tl": "a milk bottle and a bowl of yogurt",
           "tr": "a small whole fish with visible bones",
           "bl": "tofu and green vegetables",
           "br": "a tooth and a bone cartoon pair"},
    "镁": {"tl": "bananas and almonds",
           "tr": "a cup of herbal tea with steam",
           "bl": "a piece of dark chocolate",
           "br": "a tired cartoon person relaxing on a sofa"},
    "维生素c": {"tl": "oranges and lemon slices",
                "tr": "a green bell pepper and a strawberry",
                "bl": "a basket of fresh fruit",
                "br": "a smiling cartoon person with rosy cheeks"},
    "蛋白": {"tl": "a pair of eggs in a carton",
              "tr": "a fish and a chicken breast",
              "bl": "a glass of milk and a cheese block",
              "br": "a strong cartoon muscle character"},
    "纤维": {"tl": "a bowl of oats and whole grains",
             "tr": "a basket of vegetables",
             "bl": "an apple and a pear",
             "br": "a happy cartoon person with a light belly"},
}


def _guess_corners(title: str) -> dict[str, str] | None:
    """按标题关键词匹配 CORNER_HINTS。"""
    t = (title or "").lower()
    for kw, mapping in CORNER_HINTS.items():
        if kw.lower() in t:
            return dict(mapping)
    return None


# ══════════════════════════════════════════════════════════════════════
# 阶段 1：出四象限贴纸图
# ══════════════════════════════════════════════════════════════════════
def _build_quad_prompt(corners: dict[str, str], style_id: str) -> str:
    """组装「四象限各一个孤立贴纸」的生图提示词。"""
    from style_templates import get_template, build_style_prompt
    tpl = get_template(style_id)
    base = build_style_prompt(tpl, panels=False, merged=False)
    p = base
    # ⚠️ 参考图的插画是「彩铅 + 水彩混合」质感，带暖棕色手绘描边
    #    → 纯水彩会显得太扁平/太"数字"，不像参考图的绘本感
    p += (
        "\n\nILLUSTRATION STYLE (must match):\n"
        "- Mixed **colored-pencil and watercolor** texture, like a hand-painted "
        "children's picture book illustration (visible pencil hatching, soft "
        "watercolor bleeds, paper grain showing through).\n"
        "- Every object has a clear **warm dark-brown hand-drawn outline** "
        "(#3A322A), slightly uneven like a colored-pencil contour.\n"
        "- Muted pastel palette: sage green, warm apricot, soft coral, "
        "dusty rose, butter yellow. Low saturation, gentle and warm.\n"
    )
    p += (
        "\n\nLAYOUT — A 2x2 GRID OF FOUR SEPARATE STICKERS:\n"
        "The whole image is divided into four equal quadrants. "
        "Each quadrant contains EXACTLY ONE isolated illustration object, "
        "centred in its own quadrant, on a plain pure-white background.\n"
    )
    for key, label in (("tl", "TOP-LEFT quadrant"),
                       ("tr", "TOP-RIGHT quadrant"),
                       ("bl", "BOTTOM-LEFT quadrant"),
                       ("br", "BOTTOM-RIGHT quadrant")):
        desc = (corners.get(key) or "").strip()
        if desc:
            p += f"- {label}: {desc}\n"
    p += (
        "\nCRITICAL RULES:\n"
        "1. Each quadrant holds ONE self-contained object. Nothing must "
        "cross or touch the quadrant boundaries.\n"
        "2. The rest of each quadrant is EMPTY pure white. No lines, no "
        "borders, no frames, no dividers, no decorative dots, no sparkles "
        "outside the object itself.\n"
        "3. All four objects must share the SAME illustration style, the "
        "SAME muted pastel palette, the SAME line weight and the SAME "
        "scale relative to their quadrant.\n"
        "4. NO text, NO Chinese characters, NO letters, NO numbers, "
        "NO labels, NO watermark, NO signature anywhere.\n"
        "5. Do NOT draw a card, a poster, a page, a frame or a background "
        "scene. Only four floating isolated objects on white."
    )
    return p


def stage_art(work: Path, specs: list[dict], style_id: str, model: str | None,
              ar: str, api_key: str | None, base_url: str | None,
              force: bool = False) -> list[Path]:
    from gen_image import generate_one

    outdir = work / "cover_art"
    outdir.mkdir(parents=True, exist_ok=True)
    outs = []
    for i, sp in enumerate(specs, 1):
        out = outdir / f"card-{i:02d}-art.png"
        if out.exists() and not force:
            print(f"  [skip] 卡{i} 已有底图")
            outs.append(out)
            continue

        corners = dict(sp.get("corners") or {})
        if not corners:
            guess = _guess_corners(sp.get("title", ""))
            if guess:
                print(f"  [hint] 卡{i} spec 没写 corners → 按标题关键词套用「{guess and list(CORNER_HINTS)[0]}」图案")
                corners = guess
            else:
                print(f"  [warn] 卡{i} 没有 corners，且标题匹配不到关键词库 → 用通用图案")
                corners = {
                    "tl": "a small bowl of fresh vegetables",
                    "tr": "a cute cartoon mascot character",
                    "bl": "a piece of fruit and a cup of water",
                    "br": "a small potted plant",
                }

        prompt = _build_quad_prompt(corners, style_id)
        # ⚠️ 四象限图必须是正方形（1:1），否则象限不是正方
        max_try = int(sp.get("max_try", 3))
        for attempt in range(1, max_try + 1):
            print(f"[art] 卡{i} 出四象限图（第{attempt}次）…")
            generate_one(prompt, out, model=model, ar="1:1", api_key=api_key,
                         base_url=base_url, style_template=None,
                         check_watermark=False, merged=False)
            # 校验：四个象限都得有内容
            art = Image.open(out).convert("RGB")
            quads = _split_quadrants(art)
            missing = []
            for k, q in quads.items():
                ok, ratio = check_quadrant_has_content(q)
                if not ok:
                    missing.append(f"{k}({ratio*100:.2f}%)")
            if not missing:
                print(f"  [ok] 卡{i} 四象限都有内容")
                break
            print(f"  [retry] 卡{i} 象限缺内容：{', '.join(missing)} → 重出")
        else:
            print(f"  [warn] 卡{i} 重出 {max_try} 次仍有象限缺内容")
        outs.append(out)
    return outs


# ══════════════════════════════════════════════════════════════════════
# 阶段 2：切贴纸 + 贴位 + 排版 + 合成
# ══════════════════════════════════════════════════════════════════════
def compose_card(art: Path, spec: dict, out: Path, style_id: str,
                 slots: list[dict] | None = None,
                 use_template: bool = True) -> Path:
    # ⚠️ 模板底图优先（2026-12-03）：底色+边框+免责语+水印已是定稿像素，
    #    从它起步 = 所有封面底图层完全一致。
    base = _load_base_template() if use_template else None
    canvas = base.copy() if base is not None else Image.new(
        "RGBA", (CANVAS_W, CANVAS_H), CREAM + (255,))

    # 1) 四角贴纸：从四象限图切 → 抠图 → 白边 → 精确贴位
    #    ⚠️ 全部贴纸先画在**同一张图层**上，最后统一用边框 mask 裁掉越界部分
    #       （逐个检查会漏；实测踩过：右上大脑贴纸压出卡片外）
    sticker_layer = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    if art.exists():
        a = Image.open(art).convert("RGB")
        quads = _split_quadrants(a)
        for idx, key in enumerate(("tl", "tr", "bl", "br")):
            st = _extract_sticker(quads[key])
            if st is None:
                print(f"  [warn] 卡 {key} 象限没抠出内容")
                continue
            st = _sticker_white_border(st, border_w=int(spec.get("sticker_border", 13)))
            st, px, py = _place_sticker(st, key, seed=idx + 1)
            sticker_layer.alpha_composite(st, (px, py))

    # 1.5) 贴纸投影（在下层）—— ⚠️ 也要跟着一起裁，否则阴影糊在边框外
    if art.exists():
        a_mask = sticker_layer.getchannel("A")
        sh_mask = a_mask.point(lambda v: int(v * 0.30))
        shadow = Image.new("RGBA", (CANVAS_W, CANVAS_H), (60, 50, 38, 255))
        shadow.putalpha(sh_mask)
        shadow = shadow.filter(ImageFilter.GaussianBlur(6))
        shadow = _clip_to_border(shadow, seed=int(spec.get("border_seed", 7)))
        canvas.alpha_composite(shadow, (5, 9))

    # 1.6) ⚠️ 用边框 mask 统一裁剪贴纸（不许越出内虚线）
    sticker_layer = _clip_to_border(sticker_layer, seed=int(spec.get("border_seed", 7)))
    canvas.alpha_composite(sticker_layer)

    # 2) 手绘不规则边框（外实线 + 内虚线）
    #    ⚠️ 用模板底图时**不画** —— 边框已烘焙在模板里（画一遍会叠粗）
    if base is None:
        _draw_hand_border(canvas, seed=int(spec.get("border_seed", 7)))

    d = ImageDraw.Draw(canvas)

    # 3) 顶部标签（字母/符号徽章，如 K / GI / K+ / B6 B12）
    tag = (spec.get("tag") or "").strip()
    if tag:
        # ⚠️ 参考图的 K 是**一块独立木牌**（米黄底 + 暖棕描边），
        #    放在左上角，**不与贴纸重叠** → 单独画一块牌子
        tf = _font(FONT_BLACK, TAG_SIZE)
        tb = tf.getbbox(tag)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        tx, ty = spec.get("tag_pos", TAG_POS)
        if spec.get("tag_badge", True):
            pad_x, pad_y = TAG_PAD
            bx0, by0 = tx - pad_x, ty - pad_y
            bx1, by1 = tx + tw + pad_x, ty + th + pad_y
            badge_fill = tuple(spec.get("tag_badge_color", (238, 228, 205)))
            d.rounded_rectangle([bx0, by0, bx1, by1], radius=18,
                                fill=badge_fill + (255,),
                                outline=(150, 116, 84, 255), width=3)
            d.text((tx, ty), tag, font=tf, fill=(122, 78, 52, 255))
        else:
            d.text((tx, ty), tag, font=tf, fill=INK + (255,))

    # 4) 标题（核心，程序排版保证中文精准）
    title = (spec.get("title") or "").strip()
    # 🔴 2026-12-20：标题块**实际底边**（见 4.5 节）。无标题时留 None。
    _title_block_bottom = None
    if title:
        if "\n" in title:
            main, sub = title.split("\n", 1)
        else:
            main = title
            sub = (spec.get("subtitle") or "").strip()
        max_w = spec.get("title_max_w", TITLE_MAX_W)
        lines = None
        s_lines = None
        # ⚠️⚠️ 主句和副句必须**共享同一个字号**（参考图是一整块大字）。
        #    实测踩过：主句按自身长度自适应（116）、副句写死 96
        #    → 两个字大小不一致，视觉上不像一个整体，标题块显松散。
        # ✅ 正确做法：主句和副句**一起**找能排下的最大字号。
        size = spec.get("title_size", 116)
        min_size = spec.get("title_min_size", 62)
        # 🔴🔴 2026-12-20 用户要求：**大标题块 = 主句 1 行 + 副句 1 行 = 共 2 行**。
        #    旧逻辑允许副句占 2 行 ⇒ 10 个字的副句在 116 号字下放不下 890px
        #    就折成 2 行 ⇒ 标题块变 3 行 ⇒ ① 跟参考图版式不符
        #    ② caption 被压到标题最后一行上（实测踩过，见 4.5 节）。
        #    ✅ 现在：**放不下就缩字号，不折行**。
        #    spec 可传 title_total_lines 改（默认 2）。
        title_total_lines = int(spec.get("title_total_lines", 2))
        _relaxed = None          # 放宽总行数后的备选（找不到严格解时用）
        while size >= min_size:
            tf = _font(FONT_BLACK, size)
            cand = _wrap_cn(main, tf, max_w)
            ok_main = len(cand) <= 2 and not (
                len(cand) == 2 and len(cand[1].strip()) <= 2)
            if ok_main:
                if sub:
                    sc = _wrap_cn(sub, tf, max_w)
                    # 副句也必须 ≤2 行且无孤字行
                    if len(sc) > 2 or (len(sc) == 2 and len(sc[1].strip()) <= 2):
                        size -= 3
                        continue
                    # 🔴 总行数约束（用户：主句1行+副句1行=共2行）
                    if len(cand) + len(sc) > title_total_lines:
                        if _relaxed is None:
                            _relaxed = (size, cand, sc)
                        size -= 3
                        continue
                    s_lines = sc
                lines = cand
                break
            size -= 3
        if lines is None and _relaxed is not None:
            # 到最小字号仍满足不了总行数 ⇒ 用放宽版（宁可多一行也别缩到 40 号字）
            size, lines, s_lines = _relaxed
            tf = _font(FONT_BLACK, size)
        # ⚠️ 2 行且断点落在词中间 → 优先在语义分隔符断
        if len(lines) == 2:
            seps = "，、· /；："
            best = None
            for i in range(2, len(main) - 1):
                if main[i - 1] in seps:
                    c2 = [main[:i].strip(), main[i:].strip()]
                    if all(c2) and len(c2[1]) >= 2 and tf.getbbox(c2[0])[2] <= max_w:
                        best = c2
            if best:
                lines = best
        if lines is None:
            # 兜底：标题太长的硬排（正常不该走到）
            tf = _font(FONT_BLACK, 40)
            lines = _wrap_cn(main, tf, max_w)
            s_lines = _wrap_cn(sub, tf, max_w) if sub else None
            size = 40

        lh = int(tf.size * 1.30)
        slh = int(tf.size * 1.28)
        block_h = lh * len(lines) + (slh * len(s_lines) if s_lines else 0)
        # 主标题块在 [TITLE_TOP, TITLE_BOTTOM] 区间垂直居中
        y = spec.get("title_y")
        if y is None:
            y = TITLE_TOP + max(0, (TITLE_BOTTOM - TITLE_TOP - block_h) // 2)
        for ln in lines:
            tw = tf.getbbox(ln)[2] - tf.getbbox(ln)[0]
            d.text(((CANVAS_W - tw) // 2, y), ln, font=tf, fill=INK + (255,))
            y += lh
        # 副句（**同字号** tf，跟主句连成一整块大字）
        if s_lines:
            sy = y + 8
            for ln in s_lines:
                sw = tf.getbbox(ln)[2] - tf.getbbox(ln)[0]
                d.text(((CANVAS_W - sw) // 2, sy), ln, font=tf, fill=INK + (255,))
                sy += slh
            # 🔴 2026-12-20：标题块**实际底边**（主句+副句画完后的位置）。
            #    标题块垂直居中 ⇒ 行数越多底边越靠下，会超出 TITLE_BOTTOM。
            #    caption 必须相对这个实际底边定位（见下面 4.5 节）。
            _title_block_bottom = sy
        else:
            _title_block_bottom = y

    # 4.5) 小字副标题（独立于大标题块的一行小字，可选）
    # ⚠️ 实测踩过：caption 跟免责语**挤在一起**（两行小字叠在一块，看着像排版错乱）
    #    → caption 必须落在「标题块底部」和「免责语顶部」之间，且留够间距。
    # ⚠️⚠️ 实测踩过（2026-12-20）：标题块是**垂直居中**的，主句+副句占的行数
    #    越多块越高 ⇒ 块底会**超出 TITLE_BOTTOM**。
    #    旧算法 `TITLE_BOTTOM + 30` 是按「2 行标题块」标定的 ⇒ 3 行时
    #    caption 直接压在标题最后一行上（看着像标题和 caption 重叠）。
    #    ✅ 正确做法：caption 相对**标题块实际底边**定位（_title_block_bottom），
    #       再跟免责语顶部取小值。
    small_sub = (spec.get("caption") or "").strip()
    if small_sub:
        cf = _font(FONT_MED, spec.get("caption_size", 38))
        cwid = cf.getbbox(small_sub)[2] - cf.getbbox(small_sub)[0]
        cy = spec.get("caption_y")
        if cy is None:
            # 免责语往上让一格 → caption 落在两者中间
            disc_top = DISCLAIMER_Y - 46
            # ⚠️ 标题块实际底边（主句+副句画完后的 y），不是常量 TITLE_BOTTOM
            block_bottom = _title_block_bottom if _title_block_bottom is not None \
                else TITLE_BOTTOM
            cy = min(disc_top - 62, block_bottom + 30)
        d.text(((CANVAS_W - cwid) // 2, cy), small_sub, font=cf, fill=GREY + (255,))

    # 5) 免责小字（参考图位置：标题**正下方**，不是卡片最底部）
    # ⚠️ 免责声明是**定稿固定项**（用户 2026-12-03 拍板）—— spec 不写就用定稿值
    # ⚠️ 这里在**贴纸之后**重画：bl 贴纸顶部会盖住模板里的免责语，
    #    重画的内容/位置/字号全是定稿值 → 与模板像素一致
    disc = str(_fixed(spec, "disclaimer") or "").strip()
    # ⚠️ 有 caption 时免责语要下移（caption 占了标题块下方的位置）
    need_move = bool(small_sub and spec.get("disclaimer_y") is None)
    dy = spec.get("disclaimer_y", DISCLAIMER_Y)
    if need_move:
        dy = DISCLAIMER_Y + 46
    # ⚠️⚠️ 用模板底图时**不要重画**（模板里已有）：
    #    重画会让抗锯齿边缘二次混合 → 变深、与模板不一致（实测 1038 px 差异）
    #    唯一例外：需要挪位置时 → 先擦掉模板里 y=972 那个，再在 dy 重画
    if disc and base is not None:
        if need_move:
            _erase_disclaimer(canvas, disc, DISCLAIMER_Y)
            df = _font(FONT_MED, 32)
            dw = df.getbbox(disc)[2] - df.getbbox(disc)[0]
            d.text(((CANVAS_W - dw) // 2, dy), disc, font=df, fill=GREY + (255,))
    elif disc:
        df = _font(FONT_MED, 32)
        dw = df.getbbox(disc)[2] - df.getbbox(disc)[0]
        d.text(((CANVAS_W - dw) // 2, dy), disc, font=df, fill=GREY + (255,))

    # 6) 右下角水印（半透明，压在虚线边框上）
    # ⚠️ 水印是**定稿固定项**（用户 2026-12-03 拍板）：位置固定压在右下角虚线上，
    #    颜色/透明度固定为浅银灰 10%。spec 不写就用定稿值。
    wm = str(_fixed(spec, "watermark") or "").strip()
    # ⚠️⚠️ 用模板底图时**跳过绘制** —— 模板里已有水印，
    #    再画一遍会让抗锯齿边缘二次混合变深（实测边缘 [227]→[213]）
    if wm and base is None:
        wf = _font(FONT_BLACK, int(spec.get("watermark_size")
                                   or COVER_FIXED["watermark_size"]))
        # ⚠️ 位置：默认动态算（压在底段虚线上）；spec 可显式覆盖
        wpos = spec.get("watermark_pos")
        if not wpos:
            wpos = _watermark_pos(CANVAS_W, CANVAS_H, wm, wf)
        # ⚠️ 半透明：压在虚线上不能太明显，也不能被平台当成内容裁掉
        #    浅银灰 + alpha 26/255 ≈ 10%（2026-12-03 用户要求：更浅、透明度减半）
        wcolor = spec.get("watermark_color") or COVER_FIXED["watermark_color"]
        d.text(wpos, wm, font=wf, fill=wcolor)

    # 7) 整体轻微纸纹（可选）
    if spec.get("paper_grain"):
        canvas = _add_grain(canvas, spec["paper_grain"])

    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, quality=95)
    return out


def _add_grain(img: Image.Image, amount: int = 6) -> Image.Image:
    import random
    px = img.load()
    w, h = img.size
    rnd = random.Random(42)
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            d = rnd.randint(-amount, amount)
            r, g, b, a = px[x, y]
            px[x, y] = (max(0, min(255, r + d)), max(0, min(255, g + d)),
                        max(0, min(255, b + d)), a)
    return img


def stage_base(out_path: Path | None = None,
               border_seed: int = 7,
               spec: dict | None = None) -> Path:
    """导出封面**模板底图**（底色 + 边框 + 免责声明 + 水印）。

    ⚠️ 这是 2026-12-03 用户定的「模板样张」：
       以后所有封面都**从这张图起步**加贴纸和标题
       → 底图层像素级完全一致。

    ⚠️ 免责语位置随 caption 有无而变（caption 会把它下移 46px），
       所以底图**不带 caption** 时免责语在 y=972。
    """
    spec = spec or {}
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), CREAM + (255,))
    _draw_hand_border(canvas, seed=border_seed)

    d = ImageDraw.Draw(canvas)

    # 免责声明（定稿固定项）
    disc = str(_fixed(spec, "disclaimer") or "").strip()
    if disc:
        # ⚠️ 字体/字号/颜色必须与 compose_card 里的**完全一致**
        #    （FONT_MED 32 + GREY）→ 模板与成品的免责语像素一致
        f = _font(FONT_MED, 32)
        dw = f.getbbox(disc)[2] - f.getbbox(disc)[0]
        d.text(((CANVAS_W - dw) // 2, DISCLAIMER_Y), disc, font=f,
               fill=GREY + (255,))

    # 水印（定稿固定项）：右下角压在底段虚线上
    wm = str(_fixed(spec, "watermark") or "").strip()
    if wm:
        wf = _font(FONT_BLACK, int(spec.get("watermark_size")
                                   or COVER_FIXED["watermark_size"]))
        wpos = spec.get("watermark_pos")
        if not wpos:
            wpos = _watermark_pos(CANVAS_W, CANVAS_H, wm, wf)
        wcolor = spec.get("watermark_color") or COVER_FIXED["watermark_color"]
        d.text(wpos, wm, font=wf, fill=wcolor)

    out_path = out_path or _base_template_path()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, quality=95)
    print(f"[base] 模板底图 → {out_path}  ({CANVAS_W}×{CANVAS_H})")
    return out_path


def stage_compose(work: Path, specs: list[dict], style_id: str,
                  force: bool = False) -> list[Path]:
    outdir = work / "cover_cards"
    outdir.mkdir(parents=True, exist_ok=True)
    outs = []
    for i, sp in enumerate(specs, 1):
        out = outdir / f"card-{i:02d}.png"
        if out.exists() and not force:
            print(f"  [skip] 卡{i} 已存在")
            outs.append(out)
            continue
        art = work / "cover_art" / f"card-{i:02d}-art.png"
        print(f"[compose] 卡{i} 排版…")
        compose_card(art, sp, out, style_id)
        print(f"  [ok] {out}")
        outs.append(out)
    return outs


# ── 合规检查 ────────────────────────────────────────────────────────────
def check_compliance(specs: list[dict]) -> list[str]:
    """标题里的功效宣称词 —— 会被平台限流。"""
    from meta import COMPLIANCE_BANNED
    problems = []
    for i, sp in enumerate(specs, 1):
        blob = " ".join(str(sp.get(k, "")) for k in
                        ("title", "subtitle", "caption", "tag", "disclaimer"))
        for w in COMPLIANCE_BANNED:
            if w in blob:
                problems.append(f"卡{i}: 标题含禁用词「{w}」")
    return problems


def check_titles(specs: list[dict]) -> list[str]:
    """
    封面标题体检（吸睛 / 字数 / 排版 / 结构）。

    ⚠️ 走 `cover_title.check_title()` —— 那里有完整的钩子模式表和承接判断。
    ⚠️ 体检器是**辅助**，最终标题必须由 agent 读懂文案后自己写
       （本 skill 铁律：内容判断不走 LLM API）。
    """
    try:
        from cover_title import check_title
    except Exception:  # noqa: BLE001
        return []
    problems: list[str] = []
    for i, sp in enumerate(specs, 1):
        title = str(sp.get("title") or "")
        subtitle = str(sp.get("subtitle") or "")
        caption = str(sp.get("caption") or "")
        for pr in check_title(title, subtitle):
            problems.append(f"卡{i}: {pr}")
        if caption:
            from cover_title import _han_count, SUB_MAX
            n = _han_count(caption)
            if n > SUB_MAX:
                problems.append(f"卡{i}: caption {n} 字 > {SUB_MAX}")
    return problems


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="小红书/视频号 竖版封面卡片生成器")
    p.add_argument("--work", required=True, help="工作目录")
    p.add_argument("--specs", required=True, help="卡片规格 JSON（agent 写）")
    p.add_argument("--stage", default="all",
                   choices=["art", "compose", "all", "check", "base"],
                   help="base=导出封面模板底图（底色+边框+免责语+水印）")
    p.add_argument("--style", default="xhs-sticker-cream")
    p.add_argument("--canvas-preset", default="3x4",
                   choices=["3x4", "6x7", "9x16"],
                   help="画布比例预设（3x4=1080×1440 视频号默认 / 6x7 / 9x16）")
    p.add_argument("--model", default=None)
    p.add_argument("--ar", default="1:1", choices=["9:16", "3:4", "1:1", "4:3", "16:9"])
    p.add_argument("--api-key", default=None)
    p.add_argument("--base-url", default=None)
    p.add_argument("--force", action="store_true")
    args = p.parse_args(argv)

    # ⚠️ 预设必须在任何版式计算之前应用
    set_preset(args.canvas_preset)
    print(f"[canvas] 预设 {args.canvas_preset} → {CANVAS_W}×{CANVAS_H}")

    work = Path(args.work).resolve()
    specs = json.loads(Path(args.specs).read_text(encoding="utf-8"))
    if isinstance(specs, dict):
        specs = specs.get("cards", [])

    if args.stage == "check":
        problems = check_compliance(specs)
        problems += check_titles(specs)
        # 顺带提醒 corners 缺失
        for i, sp in enumerate(specs, 1):
            if not sp.get("corners"):
                g = _guess_corners(sp.get("title", ""))
                print(f"  [hint] 卡{i} 没写 corners"
                      + (f" → 可套用关键词库「{sp.get('title','')[:6]}…」图案" if g
                         else " → 且标题匹配不到关键词库（建议 agent 逐角写）"))
        if problems:
            print("[compliance] 发现问题：")
            for x in problems:
                print("  -", x)
            return 1
        print("[compliance] ✓ 全部通过")
        return 0

    if args.stage == "base":
        stage_base(border_seed=int(specs[0].get("border_seed", 7))
                   if specs and isinstance(specs[0], dict) else 7,
                   spec=specs[0] if specs and isinstance(specs[0], dict) else {})
        return 0

    if args.stage in ("art", "all"):
        stage_art(work, specs, args.style, args.model, args.ar,
                  args.api_key, args.base_url, force=args.force)
    if args.stage in ("compose", "all"):
        outs = stage_compose(work, specs, args.style, force=args.force)
        print(f"\n[done] {len(outs)} 张封面 → {work/'cover_cards'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
