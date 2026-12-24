#!/usr/bin/env python3
"""跨平台中文字体解析（Windows / macOS / Linux，纯标准库）。

用法：
    from cjk_font import resolve_font, load_font
    path = resolve_font("black")      # 返回字体文件路径，找不到返回 None
    f = load_font("bold", 32)         # 返回 PIL.ImageFont.FreeTypeFont

覆盖方式（优先级最高）：
    WHITEBOARD_CJK_FONT_BLACK / _BOLD / _MEDIUM / _REGULAR
    或统一 WHITEBOARD_CJK_FONT
"""
from __future__ import annotations

import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

# 各字重的关键字偏好（用于目录扫描时排序）
_WEIGHT_KEYS = {
    "black": ("black", "heavy", "bold", "msyhbd", "simhei", "pingfang", "regular"),
    "bold": ("bold", "msyhbd", "simhei", "black", "pingfang", "regular"),
    "medium": ("medium", "regular", "msyh", "pingfang", "bold"),
    "regular": ("regular", "msyh", "pingfang", "simsun", "wqy"),
}

# 平台常见固定路径（按字重分组）
_CANDIDATES = {
    "black": [
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
    ],
    "bold": [
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ],
    "medium": [
        "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ],
    "regular": [
        "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
    ],
}

_SCAN_ROOTS = (
    "C:/Windows/Fonts",
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    "/System/Library/Fonts",
    "/Library/Fonts",
    "~/.fonts",
    "~/.local/share/fonts",
    "~/Library/Fonts",
)
_FONT_EXTS = (".ttf", ".otf", ".ttc", ".otc")
_CJK_HINTS = ("cjk", "noto", "wqy", "sourcehan", "pingfang", "heiti", "msyh", "simhei", "simsun", "songti", "yahei")


def _env_override(weight: str) -> str | None:
    for key in (f"WHITEBOARD_CJK_FONT_{weight.upper()}", "WHITEBOARD_CJK_FONT"):
        val = os.environ.get(key, "").strip()
        if val:
            p = Path(val).expanduser()
            if p.is_file():
                return str(p)
    return None


def _scan_dirs(weight: str) -> list[str]:
    keys = _WEIGHT_KEYS.get(weight, _WEIGHT_KEYS["regular"])
    found: list[tuple[int, str]] = []
    seen: set[str] = set()
    for root in _SCAN_ROOTS:
        base = Path(root.replace("C:/Windows", os.environ.get("WINDIR", "C:/Windows"))).expanduser()
        if not base.is_dir():
            continue
        try:
            paths = list(base.rglob("*"))
        except OSError:
            continue
        for p in paths:
            if not p.is_file() or p.suffix.lower() not in _FONT_EXTS:
                continue
            low = p.name.lower()
            if not any(h in low for h in _CJK_HINTS):
                continue
            sp = str(p)
            if sp in seen:
                continue
            seen.add(sp)
            score = next((i for i, k in enumerate(keys) if k in low), len(keys))
            found.append((score, sp))
    found.sort(key=lambda x: x[0])
    return [p for _, p in found]


def _fc_list() -> list[str]:
    if not shutil.which("fc-list"):
        return []
    try:
        r = subprocess.run(
            ["fc-list", ":lang=zh", "file"],
            capture_output=True, text=True, timeout=5,
        )
        out = []
        for line in r.stdout.splitlines():
            p = line.split(":", 1)[0].strip()
            if p and Path(p).is_file():
                out.append(p)
        return out
    except (OSError, subprocess.SubprocessError):
        return []


@lru_cache(maxsize=16)
def resolve_font(weight: str = "black") -> str | None:
    """解析中文字体文件路径；找不到返回 None（不抛异常）。"""
    w = weight.lower() if weight in _WEIGHT_KEYS else "regular"
    ov = _env_override(w)
    if ov:
        return ov
    windir = os.environ.get("WINDIR", "C:/Windows")
    for c in _CANDIDATES.get(w, []):
        p = c.replace("C:/Windows", windir)
        if Path(p).is_file():
            return p
    # 任意字重的固定路径兜底
    for alt in ("bold", "black", "medium", "regular"):
        if alt == w:
            continue
        for c in _CANDIDATES.get(alt, []):
            p = c.replace("C:/Windows", windir)
            if Path(p).is_file():
                return p
    for p in _scan_dirs(w):
        return p
    for p in _fc_list():
        return p
    return None


def require_font(weight: str = "black") -> str:
    """解析中文字体，找不到则抛出带自包含安装指引的 SystemExit。"""
    p = resolve_font(weight)
    if p:
        return p
    raise SystemExit(
        "[err] 找不到中文字体，无法绘制中文标注/封面。\n"
        "  解决方式（任选其一）：\n"
        "    1) 设环境变量 WHITEBOARD_CJK_FONT 指向任意中文字体文件（.ttf/.otf/.ttc）；\n"
        "    2) Windows：安装「微软雅黑」或「黑体」；\n"
        "       Linux：sudo apt install fonts-noto-cjk；\n"
        "       macOS：系统自带苹方，无需额外安装。"
    )


def load_font(weight: str = "black", size: int = 32):
    """返回 PIL ImageFont 对象。"""
    from PIL import ImageFont  # noqa: PLC0415
    return ImageFont.truetype(require_font(weight), size)


def ffmpeg_fontfile(weight: str = "black") -> str:
    """返回 ffmpeg drawtext 可用的 fontfile 值（处理 Windows 盘符冒号）。"""
    return require_font(weight).replace("\\", "/").replace(":", "\\:")
