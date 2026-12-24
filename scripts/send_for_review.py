#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
出图后打包发用户审（2026-12-08 新增）

⚠️ 为什么需要：
> 「你在看图的时候，要把图同步发给我审，不要你自己判断是否合格」

把「出图结果交用户审」变成出图的固定动作，不再依赖 agent 自己判定。
产物落盘到 work/review/，由 notify_adapter 统一输出路径与清单。

用法：
  python scripts/send_for_review.py --work $W --from-scene 1 --to-scene 5
  python scripts/send_for_review.py --work $W --scenes 3,6,8
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import cjk_font  # noqa: E402
import notify_adapter  # noqa: E402

# 审图产物统一落盘到 work/review/（不依赖任何个人目录）
SCRATCH = SKILL_DIR / "work" / "review"


def build_boards(files: list[Path], group: int = 5):
    """每 group 幕做一张 2 列并排总览图。"""
    from PIL import Image
    out = []
    for start in range(0, len(files), group):
        grp = files[start:start + group]
        thumbs = []
        for f in grp:
            im = Image.open(f).convert("RGB")
            im.thumbnail((540, 960))
            thumbs.append(im)
        wt = max(t.width for t in thumbs)
        ht = max(t.height for t in thumbs)
        cols = 2
        rows = (len(thumbs) + cols - 1) // cols
        canvas = Image.new("RGB", (wt * cols + 30, ht * rows + 30), (255, 255, 255))
        for i, im in enumerate(thumbs):
            canvas.paste(im, ((i % cols) * (wt + 10) + 10, (i // cols) * (ht + 10) + 10))
        p = SCRATCH / f"总览_{grp[0].stem.split('-')[-1].split('.')[0]}-" \
                     f"{grp[-1].stem.split('-')[-1].split('.')[0]}.png"
        canvas.save(p)
        out.append(p)
    return out


def build_boards_with_text(files: list[Path], cells, prompts, group: int = 3):
    """图 + 每格文案 + 载体 并排对照图（用户审图必需）。"""
    from PIL import Image, ImageDraw, ImageFont
    font_path = cjk_font.resolve_font("bold")
    if font_path:
        f1 = ImageFont.truetype(font_path, 26)
        f2 = ImageFont.truetype(font_path, 22)
        f3 = ImageFont.truetype(font_path, 30)
    else:
        f1 = f2 = f3 = ImageFont.load_default()

    def wrap(draw, text, font, maxw):
        lines, cur = [], ""
        for ch in text:
            t = cur + ch
            if draw.textlength(t, font=font) > maxw:
                lines.append(cur); cur = ch
            else:
                cur = t
        if cur:
            lines.append(cur)
        return lines

    def one_scene(s, img_path):
        CW, CH = 560, 995
        im = Image.open(img_path).convert("RGB")
        im = im.resize((CW - 40, int(im.height * (CW - 40) / im.width)))
        blocks = []
        for k in range(3):
            txt = cells[s - 1]["cells"][k]["text"].strip()
            car = prompts["entries"][s - 1]["panels"][k]["carrier"]
            blocks.append((f"格{k+1}", txt, car))
        tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        th = 0
        for tag, txt, car in blocks:
            th += 40 + len(wrap(tmp, txt, f2, CW - 90)) * 30 + 28
        h = im.height + th + 60
        canvas = Image.new("RGB", (CW, h), (255, 255, 255))
        d = ImageDraw.Draw(canvas)
        d.rectangle([0, 0, CW - 1, h - 1], outline=(210, 210, 210), width=2)
        d.text((20, 12), f"幕 {s}", font=f3, fill=(20, 20, 20))
        canvas.paste(im, (20, 52))
        y = 52 + im.height + 10
        for tag, txt, car in blocks:
            d.text((20, y), tag, font=f1, fill=(200, 60, 40)); y += 40
            for l in wrap(d, txt, f2, CW - 90):
                d.text((70, y), l, font=f2, fill=(40, 40, 40)); y += 30
            d.text((70, y), f"[画面应有] {car}", font=f2, fill=(60, 110, 180)); y += 28
        return canvas

    outs = []
    ids = [int(f.stem.split("-")[-1]) for f in files]
    for start in range(0, len(ids), group):
        grp = ids[start:start + group]
        canvases = []
        for s in grp:
            p = next((f for f in files if int(f.stem.split("-")[-1]) == s), None)
            if p:
                canvases.append(one_scene(s, p))
        if not canvases:
            continue
        wt = max(c.width for c in canvases)
        ht = sum(c.height for c in canvases) + 10 * len(canvases)
        out = Image.new("RGB", (wt, ht), (245, 245, 245))
        y = 0
        for c in canvases:
            out.paste(c, (0, y)); y += c.height + 10
        p = SCRATCH / f"对照_{grp[0]:02d}-{grp[-1]:02d}.png"
        out.save(p)
        outs.append(p)
    return outs


def build_md_table(files: list[Path], cells, prompts) -> str:
    """紧凑 md 表格：一幕一行，三格文案 + 载体清单。"""
    L = ["| 幕 | 图 | 格1 文案 | 格2 文案 | 格3 文案 | 画面该有的东西 |",
         "|---|---|---|---|---|---|"]
    for f in files:
        s = int(f.stem.split("-")[-1])
        txts = []
        for k in range(3):
            t = cells[s - 1]["cells"][k]["text"].strip()
            txts.append(t[:34] + ("…" if len(t) > 34 else ""))
        cars = []
        for k in range(3):
            pa = prompts["entries"][s - 1]["panels"][k]
            cars.append(pa.get("carrier", ""))
        L.append(f"| **{s}** | scene-{s:02d}.png | {txts[0]} | {txts[1]} | {txts[2]} | "
                 f"{'；'.join(cars)} |")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--from-scene", type=int, default=0)
    ap.add_argument("--to-scene", type=int, default=0)
    ap.add_argument("--scenes", default="")
    ap.add_argument("--group", type=int, default=5)
    args = ap.parse_args(argv)

    global SCRATCH
    work = Path(args.work).resolve()
    SCRATCH = work / "review"
    SCRATCH.mkdir(parents=True, exist_ok=True)
    idir = work / "images"
    if not idir.exists():
        print(f"[err] {idir} 不存在")
        return 2

    from scene_paths import list_scene_pngs  # noqa: PLC0415
    all_files = sorted(list_scene_pngs(work),
                        key=lambda p: int(p.stem.split("-")[-1]))
    if args.scenes.strip():
        want = {int(x) for x in args.scenes.replace("，", ",").split(",") if x.strip()}
        files = [f for f in all_files if int(f.stem.split("-")[-1]) in want]
    else:
        lo = args.from_scene or 1
        hi = args.to_scene or (int(all_files[-1].stem.split("-")[-1]) if all_files else 0)
        files = [f for f in all_files if lo <= int(f.stem.split("-")[-1]) <= hi]

    if not files:
        print("[err] 没有匹配到图")
        return 2

    print(f"[send] 待发 {len(files)} 张：{[f.stem for f in files]}")
    boards = build_boards(files, args.group)
    print(f"[send] 生成总览 {len(boards)} 张")

    # ① 文案对照 → 生成紧凑 md 表格落盘，供 AI 直接展示给用户
    cells_p = work / "cells.json"
    prompts_p = work / "prompts.source.json"
    result_files = list(boards)
    if cells_p.exists() and prompts_p.exists():
        cells = json.loads(cells_p.read_text(encoding="utf-8"))
        prompts = json.loads(prompts_p.read_text(encoding="utf-8"))
        md = build_md_table(files, cells, prompts)
        mdp = SCRATCH / "对照表.md"
        mdp.write_text(md, encoding="utf-8")
        result_files.append(mdp)
        print(f"[send] 生成对照表 {mdp}（{len(files)} 幕）")
    else:
        print("[send] ⚠️ 找不到 work/cells.json / work/prompts.source.json")

    # ② 统一走通知适配器（默认 stdout + last_result.json，可选外部发送器）
    notify_adapter.notify(result_files, note="审图材料已生成，请用户确认后再继续")
    print(f"[send] 原图目录：{idir}")
    print("[send] ⏸ 等用户审 —— 不要自己判合格、自己决定重出")
    return 0 if ok == len(boards) else 1


if __name__ == "__main__":
    sys.exit(main())
