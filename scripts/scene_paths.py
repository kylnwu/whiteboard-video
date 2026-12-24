#!/usr/bin/env python3
"""图路径解析：**优先 `images/approved/`（用户确认过的），回落 `images/` 根目录**。

🔴 用户 2026-12-19 规则：
  「我确认过的图片，在images目录中移动到下一级的一个特定的，确认过的图片目录中去。
    方便最后生成视频的时候使用。其他过程中的图片先不删除。」

⇒ 所有下游脚本（质检 / fix_elements / annotate / render / mux / review）**不能**
  再直接拼 `work/images/scene-NN.png`，必须走这里，否则确认过的图会被漏掉。

用法：
    from scene_paths import find_scene_png, find_scene_sidecar, list_scene_pngs
    p = find_scene_png(work, 3)          # → images/approved/scene-03.png 或 images/scene-03.png
    q = find_scene_sidecar(work, 3, "elements.json")
    for p in list_scene_pngs(work): ...
"""
from __future__ import annotations

from pathlib import Path

# 🔴 确认过的图片目录名 —— **定死，不允许改动**（用户 2026-12-19 定）
#
#   work/<proj>/images/approved/scene-NN.png
#
#   ⇒ 所有脚本必须走 `scene_paths.find_scene_png()` 等函数找图，
#     **不许**再自己拼 `work/images/scene-NN.png`。
#   ⇒ 改这个常量 = 全链路路径断裂 ⇒ 由 check_pipeline --constants 闸门守住。
APPROVED_DIR = "approved"


def approved_dir(work: Path) -> Path:
    return Path(work) / "images" / APPROVED_DIR


def find_scene_png(work: Path, idx: int) -> Path:
    """第 idx 幕的图（1-based）：approved/ 优先，根目录回落。

    返回的路径**可能不存在** —— 调用方自己判断。
    """
    name = f"scene-{idx:02d}.png"
    ap = approved_dir(work) / name
    if ap.exists():
        return ap
    return Path(work) / "images" / name


def find_scene_sidecar(work: Path, idx: int, suffix: str) -> Path:
    """第 idx 幕的附属文件（elements.json / annotation.json）。

    ⚠️ sidecar **必须跟图在同一个目录**，否则坐标会跟图对不上。
    ⇒ 找图在哪，sidecar 就在哪找；approved/ 没有就回落根目录。
    """
    name = f"scene-{idx:02d}.{suffix}"
    ap = approved_dir(work) / name
    if ap.exists():
        return ap
    root = Path(work) / "images" / name
    if root.exists():
        return root
    # 图在哪，sidecar 就该在哪（可能还没生成）
    png = find_scene_png(work, idx)
    return png.with_suffix("." + suffix)


def list_scene_pngs(work: Path) -> list[Path]:
    """工作区里所有正式版图（approved/ 优先，根目录补齐未确认的），按幕号排序。"""
    images = Path(work) / "images"
    seen: dict[int, Path] = {}
    for p in sorted(images.glob("scene-*.png")):
        try:
            idx = int(p.stem.split("-")[1])
        except (IndexError, ValueError):
            continue
        seen[idx] = p
    ap = approved_dir(work)
    if ap.is_dir():
        for p in sorted(ap.glob("scene-*.png")):
            try:
                idx = int(p.stem.split("-")[1])
            except (IndexError, ValueError):
                continue
            seen[idx] = p          # approved 覆盖根目录
    return [seen[i] for i in sorted(seen)]
