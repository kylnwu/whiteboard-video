#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
**单格批量出图 + 自动拼幕** —— 4.5k token 限制下的唯一可行成片路线。

> 🔴 2026-12-09 用户：「该改的地方查不出来，不该动的地方一直在变。」
> 真凶链（全部实测）：
>   1. qwen-image-3.0-pro **最大 4.5k token 输入**（阿里云官方文档）
>   2. 3 格合并 prompt 一度 27667 字符 → **服务端截断**
>   3. 第3格的 Subject 在第 8940 字符处 → **整段没送到模型**
>      → 模型自由发挥：画「晨走步道跑步」+ 自己编两个中文气泡
>   4. 格1/格2 正确，只是因为它们碰巧在截断线之前
>   5. 我却一直改提示词措辞（运动联想词/否定词/撞衫…）—— **全打错了地方**
>
> 结论：**3 格合并 + 完整环境细节 = 超预算 = 不可行**；
>      **单格（7530 字符）在预算内**，且实测内容 100% 正确、画风更接近参考图。
>
> 本脚本：**每格单独出图 → 按幕版式拼接**（内容零丢失、风格统一）。

用法：
  python scripts/probe_scene_split.py --work $W --scene 1 \
      --ref-image assets/reference/style-ref-wb-sketch-cream-colour-rich.png \
      [--no-send] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent


def _canvas_box(im):
    """返回画布内容区（去掉模型自己留的白边）。"""
    bg = (243, 236, 216)
    W_, H_ = im.size
    px = im.load()
    ys = []
    for y in range(0, H_, 3):
        nb = 0
        for x in range(0, W_, 10):
            r, g, b = px[x, y]
            if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) > 60:
                nb += 1
        if nb > 1:
            ys.append(y)
    return (min(ys), max(ys)) if ys else (0, H_)


def compose(cells, out_path: Path, paper=(243, 236, 216)):
    """cells: [(PIL.Image, 位置)] 位置 ∈ {'tl','tr','bw'} → 拼成 9:16 幕图。"""
    from PIL import Image

    W_, H_ = 1080, 1920
    TOP = BOT = 56
    CONTENT = H_ - TOP - BOT
    H1 = 1020
    H2 = CONTENT - H1
    out = Image.new("RGB", (W_, H_), paper)
    for im, pos in cells:
        if pos == "bw":
            y0, y1 = _canvas_box(im)
            c = im.crop((0, y0, im.size[0], y1)).resize((W_, H2), Image.LANCZOS)
            out.paste(c, (0, TOP + H1))
        else:
            y0, y1 = _canvas_box(im)
            c = im.crop((0, y0, im.size[0], y1)).resize((540, H1), Image.LANCZOS)
            out.paste(c, (0 if pos == "tl" else 540, TOP))
    out.save(out_path)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--scene", type=int, required=True)
    ap.add_argument("--style", default="wb-sketch-cream")
    ap.add_argument("--ref-image", default=None)
    ap.add_argument("--model", default="qwen-image-3.0-pro")
    ap.add_argument("--no-send", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(SCRIPT_DIR))
    work = Path(args.work).resolve()
    from gen_prompts import build_merged_prompt
    from gen_image import build_prompt

    src = json.loads((work / "prompts.source.json").read_text(encoding="utf-8"))
    entries = src.get("entries") if isinstance(src, dict) else src
    e = entries[args.scene - 1]
    plist = e.get("panels") or []
    n = len(plist)
    pos_seq = ["tl", "tr", "bw"] if n == 3 else (["bw"] if n == 1 else ["tl", "bw"])

    outdir = work / "probe_tmp"
    outdir.mkdir(parents=True, exist_ok=True)
    spec = outdir / f"split_{args.scene:02d}.batch"
    lines = []
    for i in range(n):
        merged = build_merged_prompt([plist[i]], "")   # 单格 → 无 "same character"
        final = build_prompt(merged, "", False, args.style, merged=True, n_cells=1)
        name = f"split-{args.scene:02d}-{i+1:02d}.png"
        lines.append(" ".join(final.split()) + f"::{name}::9:16::merged")
        print(f"[格{i+1}] prompt {len(final)} 字符 {'✓' if len(final) <= 8000 else '✗超预算'}")
    spec.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[split] 幕{args.scene} → {n} 张单格, spec={spec}")
    if args.dry_run:
        return 0

    cmd = [sys.executable, str(SCRIPT_DIR / "gen_image.py"),
           "--batch", str(spec), "--outdir", str(outdir),
           "--work", str(work),
           "--model", args.model, "--style-template", args.style]
    if args.ref_image:
        cmd += ["--ref-image", args.ref_image]
    subprocess.run(cmd, check=True)

    from PIL import Image
    cells = []
    for i in range(n):
        p = outdir / f"split-{args.scene:02d}-{i+1:02d}.png"
        if not p.exists():
            print(f"[split] 缺 {p.name}")
            return 1
        cells.append((Image.open(p).convert("RGB"), pos_seq[i]))
    final_p = work / "probe" / f"scene-{args.scene:02d}-split.png"
    final_p.parent.mkdir(parents=True, exist_ok=True)
    compose(cells, final_p)
    print(f"[split] ✓ 拼成 {final_p}")

    if not args.no_send:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import notify_adapter  # noqa: PLC0415
        notify_adapter.notify([final_p], note="单格探针拼图已生成，请用户确认")
    return 0


if __name__ == "__main__":
    sys.exit(main())
