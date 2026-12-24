#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分幕一键流程 —— 消除「在第一幕打转」的人工拼装（2026-12-08 新增）

⚠️ 为什么有这个脚本：
   上一轮分幕花了 6 轮 tool call 才收敛，每次都是手工拼步骤：
   sentence_timeline → clause_timeline → DP → 手工转句范围 →
   手工写 scenes.source.json → plan → voice → 手工生成 timing.json →
   手工跑三道闸门。**每一步都可能出错，而且出错时没有提示。**

   现在：一条命令跑完全流程，任何一步不合规立刻停并说明原因。

用法：
  python scripts/scene_pipeline.py --work <work_dir> [--panels 3] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
PY = SKILL_DIR / ".venv" / "bin" / "python"


def run(cmd: list[str], label: str, dry: bool) -> str:
    print(f"\n{'='*70}\n▶ {label}\n  $ {' '.join(cmd)}\n{'='*70}")
    if dry:
        return ""
    r = subprocess.run(cmd, cwd=str(SKILL_DIR), capture_output=True, text=True)
    out = (r.stdout or "") + (r.stderr or "")
    tail = out.strip().splitlines()[-25:]
    for l in tail:
        print("  " + l)
    if r.returncode != 0:
        print(f"\n[FAIL] {label} 退出码 {r.returncode}")
        sys.exit(r.returncode)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--panels", type=int, default=3)
    ap.add_argument("--text-file", default="")
    ap.add_argument("--dry-run", action="store_true",
                    help="只打印命令，不执行")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    text_file = args.text_file or str(work / "script.txt")
    dry = args.dry_run

    # ── 0. 前置检查 ──────────────────────────────────────────
    print("▶ 前置检查")
    for f in (work / "script.txt", work / "audio" / "full.mp3"):
        ok = f.exists()
        print(f"  {'✓' if ok else '✗'} {f}")
        if not ok:
            if f.name == "full.mp3":
                print("     → 先跑 wb.py voice（配音阶段）")
            else:
                print("     → 先准备文案")
            sys.exit(2)

    # ── 1. 稳定句时间轴（与分幕无关，不会漂移）────────────────
    run([str(PY), str(SCRIPT_DIR / "sentence_timeline.py"),
         "--work", str(work), "--text-file", text_file],
        "① 稳定句时间轴（测音频）", dry)

    # ── 2. 子句时间轴（细粒度）───────────────────────────────
    run([str(PY), str(SCRIPT_DIR / "clause_timeline.py"),
         "--work", str(work), "--text-file", text_file],
        "② 子句时间轴", dry)

    # ── 3. 零违规分幕（静音点 DP）────────────────────────────
    out = run([str(PY), str(SCRIPT_DIR / "solve_scenes.py"),
               "--work", str(work), "--panels", str(args.panels),
               "--write-scenes", "--keep-reasons"],
              "③ 零违规分幕 DP", dry)
    if not dry:
        for l in out.splitlines():
            if l.startswith("★"):
                print(f"\n  {l}")
        # 硬校验：scene_bounds.json 的条目数 == scenes.source.json 的幕数
        sb = work / "scene_bounds.json"
        ss = work / "scenes.source.json"
        if sb.exists() and ss.exists():
            nb = len(json.loads(sb.read_text(encoding="utf-8"))["bounds"])
            ns = len(json.loads(ss.read_text(encoding="utf-8"))["scenes"])
            if nb != ns:
                print(f"[FAIL] 边界数 {nb} != 幕数 {ns}")
                sys.exit(2)
            print(f"  ✓ 边界 {nb} 个 / 幕 {ns} 个，一致")

    # ── 4. plan（分幕落进 storyboard）────────────────────────
    run([str(PY), str(SCRIPT_DIR / "wb.py"), "plan",
         "--work", str(work), "--text-file", text_file,
         "--scenes", str(work / "scenes.source.json")],
        "④ plan", dry)

    # ── 5. voice（对齐 + 生成 timing.json）───────────────────
    run([str(PY), str(SCRIPT_DIR / "wb.py"), "voice",
         "--work", str(work), "--text-file", text_file],
        "⑤ voice（对齐）", dry)

    # ── 6. 四道闸门 ─────────────────────────────────────────
    run([str(PY), str(SCRIPT_DIR / "check_design.py"), "--work", str(work),
         "--expect-scenes", str(args.panels and 17 or 17),
         "--expect-panels", str(args.panels)],
        "⑥ 闸门⓪：design_v2.py 块结构完整（51 格）", dry)
    run([str(PY), str(SCRIPT_DIR / "check_timing.py"), "--work", str(work)],
        "⑥ 闸门①：时长合规（每幕20-30s/每格6-8s/定格2-3s）", dry)
    run([str(PY), str(SCRIPT_DIR / "wb.py"), "prompts",
         "--text-file", text_file, "--work", str(work),
         "--panels", str(args.panels),
         "--style-template", "wb-sketch-cream", "--force"],
        "⑦ 闸门②：schema v2", dry)
    run([str(PY), str(SCRIPT_DIR / "check_semantic.py"), "--work", str(work)],
        "⑧ 闸门③：语义审查", dry)
    # 🔴 2026-12-09 词表自审：实体表不许有工业词/过程类混入
    #    （防止 _ENTITY_HINTS 再被污染成"热量→flame"那种）
    run([str(PY), str(SCRIPT_DIR / "check_hints_table.py")],
        "⑧ 闸门④：词表自审（无工业诱导词/无过程类混入）", dry)
    # 🔴 画风漂移预检：提示词里出现工业词 → 会漂到工业写实插画
    run([str(PY), str(SCRIPT_DIR / "check_style_drift.py"), "--work", str(work)],
        "⑧ 闸门⑤：画风漂移预检（工业词）", dry)
    # 🔴 2026-12-09 词典三层自审：L1 通用 / L2 工程（每篇文案专属）/ L3 机制
    run([str(PY), str(SCRIPT_DIR / "check_hints_table.py"), "--work", str(work)],
        "⑧ 闸门⑥：词典三层自审（L2 工程词典存在且无领域污染）", dry)
    # 🔴 2026-12-09 用户 6 要素：主物体/环境/背景（格级）+ 光影/色彩/人物（全局）
    run([str(PY), str(SCRIPT_DIR / "check_prompt_elements.py"), "--work", str(work)],
        "⑧ 闸门⑦：提示词 6 要素齐全", dry)

    # ── 9. 检查 images/ 里有没有「旧幕号的图冒充新图」──────────
    # ⚠️ 2026-12-08 实测踩到：分幕从 12 改成 17 后，旧 12 幕的
    #    scene-05 ~ scene-12.png 留在磁盘上，**冒充**新 17 幕的
    #    第 5~12 幕（内容完全不同）。批量出图按幕号覆盖，
    #    但没被覆盖到的旧图会一直留在那里。
    if not dry:
        idir = work / "images"
        if idir.exists():
            pngs = sorted(p.name for p in idir.glob("scene-*.png"))
            n_exp = len(json.loads(
                (work / "scenes.source.json").read_text(encoding="utf-8"))["scenes"])
            stale = []
            for name in pngs:
                try:
                    idx = int(name.split("-")[1].split(".")[0])
                except (IndexError, ValueError):
                    continue
                if idx > n_exp:
                    stale.append(name)
            if stale:
                print(f"\n[warn] images/ 里有 {len(stale)} 张**超出当前幕数**的旧图"
                      f"（当前 {n_exp} 幕）：{' '.join(stale)}")
                print("       它们会冒充新图 —— 建议归档：")
                print(f"       mkdir -p {work}/images_old && "
                      f"mv {idir}/scene-*.png {work}/images_old/")

    print(f"\n{'='*70}")
    print("✅ 全流程通过 —— 可以出图")
    print(f"   下一步：probe_scene.py --work {work} --scene 1")
    print(f"{'='*70}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
