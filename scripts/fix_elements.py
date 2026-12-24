#!/usr/bin/env python3
"""
给**已有**的合并图补齐 elements.json（逐格 region + 每格时长）。

⚠️ 为什么需要这个（2026-12-15 实测）：
   wb.py 的 images 阶段里，出图后会做
     ① normalize_merged_image（底色归一化到风格模板的纸色）
     ② fit_to_safe_zone（内容缩到平台 UI 安全区）
     ③ detect_regions（逐格测墨迹 bbox → region）
     ④ 写 scene-XX.elements.json（带每格 durationMs）
   但本项目的图是**手动放进 images/** 的（用户逐张审过后自己挪的），
   没走 images 阶段 ⇒ 没有 elements.json ⇒
   annotate 阶段只能「整图一个元素」，渲染时整幕一笔画完，没有逐格揭示。

用法：
  python scripts/fix_elements.py --work work/xxx --style-template wb-sketch-cream
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--style-template", default="wb-sketch-cream")
    ap.add_argument("--panels", type=int, default=3)
    # 🔴 2026-12-15 用户：「不要修安全边界」
    #    —— 缩放会把包子纹理、油条盘子轮廓、细箭头全部糊掉。
    #    所以默认**不动像素**，只读 region 坐标。
    ap.add_argument("--fit-safe-zone", action="store_true",
                    help="开启才缩放到平台安全区（默认关：会糊掉细节）")
    ap.add_argument("--normalize-paper", action="store_true",
                    help="开启才把底色归一化到模板纸色（默认关：会改像素）")
    args = ap.parse_args(argv)

    work = Path(args.work)
    idir = work / "images"

    from merged_regions import (detect_regions, fit_to_safe_zone,
                                normalize_merged_image)
    from scene_paths import list_scene_pngs  # noqa: PLC0415
    from style_templates import get_template

    tpl = get_template(args.style_template)
    paper = tpl.get("background") or tpl.get("canvas") or "#F5EBD7"

    # 每幕格数（来自 prompts.source.json —— 变格数图）
    src = work / "prompts.source.json"
    scene_panels: dict[int, int] = {}
    if src.exists():
        data = json.loads(src.read_text(encoding="utf-8"))
        entries = data.get("entries") or []
        for si, e in enumerate(entries, 1):
            scene_panels[si] = len(e.get("panels") or [])

    # 每格时长（timing.json）
    timing = {}
    tf = work / "timing.json"
    if tf.exists():
        timing = json.loads(tf.read_text(encoding="utf-8"))

    # 每幕字幕（prompts.panels.txt）
    subs: dict[int, str] = {}
    pf = work / "prompts.panels.txt"
    if pf.exists():
        for ln in pf.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln.startswith("[幕"):
                try:
                    si = int(ln.split("/")[0].replace("幕", ""))
                except (ValueError, IndexError):
                    continue
                subs[si] = ln.split("]", 1)[1].strip()

    imgs = list_scene_pngs(work)
    if not imgs:
        print(f"[err] {idir} 里没有 scene-*.png")
        return 1

    for img in imgs:
        try:
            si = int(img.stem.split("-")[1])
        except (IndexError, ValueError):
            continue
        n = scene_panels.get(si, args.panels)
        # ⚠️ 默认**不改像素** —— 缩放/归一化会糊掉细节（用户 2026-12-15 退回）
        if args.normalize_paper:
            normalize_merged_image(img, paper)
            print(f"  幕{si:>2} 底色已归一化")
        if args.fit_safe_zone:
            fit = fit_to_safe_zone(img)
            if fit.get("action") == "rescaled":
                print(f"  幕{si:>2} 安全区修正: 缩放 {fit['scale']} → 放置于 {fit['placed']}")
        regs = detect_regions(img, n, borders=False)
        per_ms = (timing.get(str(si)) or {}).get("perPanelMs")
        sub = subs.get(si, "")
        elems = []
        for r in regs:
            e = {"label": r["label"],
                 "narrativeRole": "按文案顺序依次揭示",
                 "subtitle": sub,
                 "region": r["region"]}
            if per_ms:
                e["durationMs"] = int(per_ms)
            elems.append(e)
        # 🔴 sidecar 必须跟图在**同一个目录**（approved/ 的图，坐标也放 approved/）
        out = img.parent / f"scene-{si:02d}.elements.json"
        out.write_text(json.dumps({"elements": elems},
                                  ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        print(f"  幕{si:>2} region: "
              + " | ".join(f"{r['label']}({r['region']['width']}×"
                           f"{r['region']['height']})" for r in regs)
              + (f"  每格 {per_ms}ms" if per_ms else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
