#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
**单格探针出图** —— 只出某一幕的某一格，用来诊断"这一格画不出来"到底是谁的锅。

> 2026-12-09 用户：「该改的地方查不出来，不该动的地方一直在变。」
> 用户批评我拿「整幕 3 格出图（8-10 分钟 + 烧额度）」去试提示词假设。
> 正解：**单格出图**成本约 1/3、时间约 1/3，而且**版式不同 → 参考图的
> 逐格复刻惯性消失**，能干净地验证「这一格的提示词本身能不能画出来」。

用法：
  python scripts/probe_panel.py --work $W --scene 1 --panel 3 \
      --ref-image assets/reference/style-ref-wb-sketch-cream-colour-rich.png \
      --out $W/probe_tmp/panel-01-03.png [--dry-run]

⚠️ 只用于**诊断**，不用于成片（成片必须整幕合并出，保证同幕风格一致）。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--scene", type=int, required=True)
    ap.add_argument("--panel", type=int, required=True, help="第几格（1 基）")
    ap.add_argument("--style", default=None)
    ap.add_argument("--ref-image", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--model", default="qwen-image-3.0-pro")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(SCRIPT_DIR))
    work = Path(args.work).resolve()

    from gen_prompts import build_merged_prompt
    from gen_image import build_prompt
    from style_templates import get_template

    style_id = args.style or "wb-sketch-cream"
    src = json.loads((work / "prompts.source.json").read_text(encoding="utf-8"))
    entries = src.get("entries") if isinstance(src, dict) else src
    e = entries[args.scene - 1]
    plist = e.get("panels") or []
    if not (1 <= args.panel <= len(plist)):
        print(f"[err] 幕{args.scene} 只有 {len(plist)} 格，取不到第 {args.panel} 格")
        return 2
    one = [plist[args.panel - 1]]

    # 🔴 单格：shared_subject 传空 —— 绝不能声明"同一角色出现在所有格"
    merged = build_merged_prompt(one, "")
    final = build_prompt(merged, "", False, style_id, merged=True)

    out = Path(args.out) if args.out else work / "probe_tmp" / f"panel-{args.scene:02d}-{args.panel:02d}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    spec = work / "probe_tmp" / f"probe_panel_{args.scene:02d}_{args.panel:02d}.batch"
    spec.parent.mkdir(parents=True, exist_ok=True)
    spec.write_text(" ".join(final.split()) + f"::{out.name}::9:16::merged\n",
                    encoding="utf-8")
    print(f"[panel] 幕{args.scene} 格{args.panel} | 风格 {style_id} | 单格 1 格居中")
    print(f"[panel] prompt {len(final)} 字 → {spec}")
    if args.dry_run:
        print("[panel] dry-run，不出图")
        return 0

    cmd = [sys.executable, str(SCRIPT_DIR / "gen_image.py"),
           "--batch", str(spec), "--outdir", str(out.parent),
           "--work", str(work),
           "--model", args.model, "--style-template", style_id]
    if args.ref_image:
        cmd += ["--ref-image", args.ref_image]
        print(f"[panel] 参考图: {Path(args.ref_image).name}")
    subprocess.run(cmd, check=True)
    print(f"[panel] → {out}")
    return 0 if out.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
