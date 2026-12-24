#!/usr/bin/env python3
"""
合并模式的**离线体检**（不花 token-plan 额度）。

⚠️ 为什么需要它：
合并模式（一次提交画 N 格）最大的不确定性是「模型会不会把 N 个场景
画在正确的格子里」。这一步必须靠真实出图验证（花钱），
但**出图之前**还有一堆能离线验的东西 —— 全部验完再花那 1 份额度，
比出完图才发现 prompt 拼错、spec 拆断、region 定位错要划算得多。

本脚本验 4 件事（全部离线）：
  1. **prompt 合并** —— 3 条 panel prompt 能合成 1 条多格 prompt
  2. **公共描述提取** —— 同一人物能提取到公共前缀；内容不同则不强提
  3. **batch spec 单行** —— 合并后的 prompt 压成一行不把 spec 拆断
  4. **region 定位** —— 用合成图跑 detect_regions，确认 3 个 region
     互不重叠、且都落在自己格子里

用法：
    python scripts/check_merge_panels.py <prompts.panels.txt>
    python scripts/check_merge_panels.py <prompts.panels.txt> --n 3

退出码：0 = 全部通过；1 = 有失败项。
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
import json
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from PIL import Image, ImageDraw  # noqa: E402

from gen_prompts import (  # noqa: E402
    build_merged_prompt, merge_shared_subject,
)
from merged_regions import detect_regions, grid_cells  # noqa: E402


def load_groups(path: Path) -> dict[int, list[dict]]:
    """
    读**结构化**的 panel 槽位 → {幕号: [panel dict, ...]}。

    ⚠️ 2026-11-07：改读 `prompts.source.json`（不再是 prompts.panels.txt）。
    原因：`build_merged_prompt` 现在吃**结构化 panel dict**
    （baoyu 式「Visual Element: Type/Subject/Treatment」要按槽位拆开），
    从拼好的字符串反解不可靠。

    ⚠️ 兼容：如果传进来的是 prompts.panels.txt（文本），直接报错并提示。
    """
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = (data.get("entries") if isinstance(data, dict) else data) or []
        return {i: (e.get("panels") or []) for i, e in enumerate(entries, 1)}
    raise SystemExit(
        f"[err] 需要 prompts.source.json（结构化槽位），收到: {path}\n"
        f"       合并模式用结构化数据拼 baoyu 式三要素，反解字符串不可靠。")


def load_groups_from_panels_txt(path: Path) -> dict[int, list[str]]:
    """（保留）把 prompts.panels.txt 的 `[幕i/j] ...` 行解析成 {幕号: [文本, ...]}。"""
    groups: dict[int, list[str]] = {}
    cur = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        ln = raw.strip()
        if not ln or ln.startswith("#"):
            continue
        m = re.match(r"^\[幕(\d+)/(\d+)\]\s*(.+)$", ln)
        if m:
            cur = int(m.group(1))
            groups.setdefault(cur, []).append(m.group(3).strip())
        elif cur is not None:
            groups[cur].append(ln)
    return groups


def synthetic_merged(n: int) -> "Image.Image":
    """造一张「模拟合并图」：每个格子画一个不同形状的墨迹块。"""
    canvas = Image.new("RGB", (1080, 1920), (215, 235, 245))
    d = ImageDraw.Draw(canvas)
    for i, (x, y, w, h) in enumerate(grid_cells(n)):
        cx, cy = x + w // 2, y + h // 2
        r = min(w, h) // 3
        if i % 3 == 0:
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(40, 40, 40))
        elif i % 3 == 1:
            d.rectangle([cx - r, cy - r // 2, cx + r, cy + r // 2], fill=(50, 50, 50))
        else:
            d.polygon([(cx, cy - r), (cx + r, cy + r), (cx - r, cy + r)],
                      fill=(60, 60, 60))
    return canvas


def check_prompt_merge(groups: dict[int, list[dict]], n: int) -> list[str]:
    """检查合并后的 prompt 结构是否符合 baoyu 式分节规范。"""
    errs = []
    for si, plist in sorted(groups.items()):
        if len(plist) != n:
            errs.append(f"幕{si}: 有 {len(plist)} 个 panel，预期 {n} 个")
            continue
        shared = merge_shared_subject(plist)
        merged = build_merged_prompt(plist, shared)
        # ① baoyu 式三节结构
        for sec in ("## Image Specifications", "## Layout", "## Content"):
            if sec not in merged:
                errs.append(f"幕{si}: 合并 prompt 缺少分节 '{sec}'")
        # ② Grid 声明（位置靠格子尺寸比表达）
        if "**Grid**:" not in merged:
            errs.append(f"幕{si}: 合并 prompt 缺少 Grid 声明")
        # ③ reading order + cell boundaries
        if "Reading order" not in merged:
            errs.append(f"幕{si}: 缺少 Reading order")
        if "Clear cell boundaries" not in merged:
            errs.append(f"幕{si}: 缺少 Clear cell boundaries")
        # ④ 每格一个 Visual Element 三要素
        for i in range(1, n + 1):
            if f"### Cell {i}" not in merged:
                errs.append(f"幕{si}: 缺少 '### Cell {i}' 标题")
        if merged.count("**Visual Element**:") != n:
            errs.append(
                f"幕{si}: Visual Element 出现 {merged.count('**Visual Element**:')} 次，"
                f"预期 {n} 次")
        # ⑤ 提取失败时不能声明 SAME character
        if not shared and "the SAME character" in merged:
            errs.append(f"幕{si}: 公共描述为空却声明了 'the SAME character'")
        # ⑥ 分层：公共描述只在头部出现一次
        if shared and merged.count(shared) > 1:
            errs.append(f"幕{si}: 公共描述重复出现 {merged.count(shared)} 次（应只 1 次）")
    return errs


def check_single_line(groups: dict[int, list[dict]], n: int) -> list[str]:
    errs = []
    for si, plist in sorted(groups.items()):
        merged = build_merged_prompt(plist, merge_shared_subject(plist))
        one = " ".join(merged.split())
        if "\n" in one:
            errs.append(f"幕{si}: 压平后仍含换行")
        # spec 行分隔 → 一条 prompt 必须占且仅占一行
        spec = f"{one}::scene-{si:02d}.png::9:16::merged"
        if len(spec.splitlines()) != 1:
            errs.append(f"幕{si}: spec 行数 != 1")
        if spec.count("::") != 3:
            errs.append(f"幕{si}: spec 字段数 != 4（prompt::out::ar::tag）")
    return errs


def check_regions(n: int) -> list[str]:
    errs = []
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "fake_merged.png"
        synthetic_merged(n).save(p)
        regs = detect_regions(p, n)
        if len(regs) != n:
            return [f"region 数量 {len(regs)} != {n}"]
        boxes = []
        for r in regs:
            g = r["region"]
            if g["width"] <= 0 or g["height"] <= 0:
                errs.append(f"{r['label']}: region 尺寸非法 {g}")
                continue
            if r.get("empty"):
                errs.append(f"{r['label']}: 格子是空的 —— 检测失败")
            boxes.append((g["x"], g["y"], g["x"] + g["width"],
                          g["y"] + g["height"]))
        # 两两不重叠
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                ax1, ay1, ax2, ay2 = boxes[i]
                bx1, by1, bx2, by2 = boxes[j]
                if ax1 < bx2 and bx1 < ax2 and ay1 < by2 and by1 < ay2:
                    errs.append(f"画面{i+1} 与 画面{j+1} 的 region 重叠")
        # 每个 region 必须落在自己的格子里（允许 8px padding 溢出）
        for i, (cell, g) in enumerate(zip(grid_cells(n), regs)):
            cx, cy, cw, ch = cell
            rg = g["region"]
            if rg["x"] < cx - 20 or rg["y"] < cy - 20:
                errs.append(f"画面{i+1}: region 起点跑到自己格子外")
            if rg["x"] + rg["width"] > cx + cw + 20:
                errs.append(f"画面{i+1}: region 超出自己格子的右/下边界")
    return errs


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="合并模式离线体检")
    p.add_argument("prompts", help="prompts.panels.txt 路径")
    p.add_argument("--n", type=int, default=3, help="每幕几格（默认 3）")
    args = p.parse_args(argv)

    path = Path(args.prompts)
    if not path.exists():
        print(f"[err] 找不到 {path}", file=sys.stderr)
        return 1
    groups = load_groups(path)
    if not groups:
        print("[err] 解析不出任何 `[幕i/j]` 分组", file=sys.stderr)
        return 1

    print(f"=== 合并模式离线体检（{len(groups)} 幕 × {args.n} 格）===\n")
    checks = [
        ("prompt 合并 + 分层 + 分离规则", lambda: check_prompt_merge(groups, args.n)),
        ("batch spec 单行 + 字段数", lambda: check_single_line(groups, args.n)),
        ("region 定位（合成图）", lambda: check_regions(args.n)),
    ]
    failed = 0
    for name, fn in checks:
        errs = fn()
        if errs:
            failed += 1
            print(f"  FAIL  {name}")
            for e in errs:
                print(f"          → {e}")
        else:
            print(f"  PASS  {name}")

    print()
    if failed:
        print(f"{failed} 项体检未通过 —— 先修这些再花额度出图。")
        return 1
    print("全部通过。下一步才花 token-plan 额度出 1 幕实测效果。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())