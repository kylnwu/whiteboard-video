#!/usr/bin/env python3
"""
**单幕重出 + 择优** —— 只重出指定的幕，其余幕不动。

为什么需要这个脚本
------------------
合并模式出图的**随机性极大**（同一份 prompt、同一套模板，线条笔数能差 5 倍），
所以「一次出完 N 幕」里必然有几幕画得太空。

⚠️ 重新跑 `wb.py images` 会把**全部**幕重出 → 额度浪费 + 好幕被随机结果覆盖。
✅ 本脚本只重出指定幕，**逐次体检 + 择优**，只把最好的那版写回 images/。

⚠️ **重出后必须重跑 annotate**（region 变了，标注坐标跟着变），
     渲染那几幕也要重跑 —— 但**只跑这几幕**，别整条重渲染。

判据：线条笔数（墨迹连通块数），不是墨迹占比
------------------------------------------------
占比 = 墨迹面积/全图，**分母含大片留白** → 细线铺满的图占比反而低，
只有几条粗线的图占比反而高。成片观感取决于**笔触条数**（每条线变一笔）。
实测标定（12 幕）：用户点名的弱幕全部 < 1250，没问题的幕全部 > 2000。

用法
----
    # 重出第 3、4 幕，择优阈值 2000 笔，最多试 4 次
    .venv/bin/python scripts/redo_scenes.py --work $W --scenes 3 4

    # 阈值收紧
    .venv/bin/python scripts/redo_scenes.py --work $W --scenes 1 6 7 --min-strokes 2500

    # 只重出、不写回（先看看）
    .venv/bin/python scripts/redo_scenes.py --work $W --scenes 9 --dry-run

它做什么（每一幕）
------------------
1. 从 work/prompts.source.json 重建合并 prompt（不依赖中间产物）
2. 出图到 work/redo_tmp/
3. 跑**渲染器真实算法**量线条笔数
4. 不达标就重试（最多 --max-try 次）；达标就采用，
   仍不达标则采用**笔数最高**的那版
5. 写回 work/images/scene-XX.png
6. 跑合并模式后处理：背景归一化 → fit_to_safe_zone → detect_regions
   → 重写 scene-XX.elements.json（否则标注会用旧坐标）

退出码：0 = 全部幕都采用了版本；1 = 有幕失败。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = SKILL_ROOT / "scripts"


def _add_scripts_to_path() -> None:
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))


def ink_ratio(path: Path, cap_long_edge: int = 1920) -> float:
    """墨迹**面积占比**（渲染器算法：先缩到渲染尺寸再判）。

    ⚠️ 「重」看面积占比，「淡」看线条条数 —— 两个指标别混用
       （线条多但笔画粗的图，占比不高、视觉清晰，别误杀）。
    """
    import cv2

    img = cv2.imread(str(path))
    if img is None:
        return 0.0
    h, w = img.shape[:2]
    sc = cap_long_edge / float(max(h, w))
    if sc < 1.0:
        img = cv2.resize(img, (max(1, int(w * sc)), max(1, int(h * sc))),
                         interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    th = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                               cv2.THRESH_BINARY, 15, 10)
    return float((th < 10).mean())


def renderer_strokes(path: Path, cap_long_edge: int = 1920) -> int:
    """
    线条笔数 = 渲染器真实算法下的墨迹连通块数。

    ⚠️ 复刻渲染器的「缩放 → 灰度 → 自适应阈值」链路
       （`adaptiveThreshold(gray,255,GAUSSIAN_C,BINARY,15,10)` + `thresh<10`），
       不缩放算出来的数跟渲染器认的不一样。
    """
    import cv2
    import numpy as np

    img = cv2.imread(str(path))
    if img is None:
        raise FileNotFoundError(path)
    h0, w0 = img.shape[:2]
    scale = cap_long_edge / max(h0, w0)
    w = int(round(w0 * scale)) // 10 * 10
    h = int(round(h0 * scale)) // 10 * 10
    resized = cv2.resize(img, (max(10, w), max(10, h)),
                         interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    th = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                               cv2.THRESH_BINARY, 15, 10)
    n, _lab, _st, _c = cv2.connectedComponentsWithStats(
        (th < 10).astype(np.uint8), 8)
    return int(n - 1)


def build_merged_spec(work: Path, scene: int, style_id: str,
                       panels: int) -> str:
    """从 prompts.source.json 重建某一幕的合并 prompt（单行 batch spec）。

    ⚠️ 2026-12-01 变格数图：**格数取自这一幕自己的 panels 数组**，
    不是全局 --panels（--panels 现在只是上限）。
    """
    _add_scripts_to_path()
    from gen_prompts import build_merged_prompt, merge_shared_subject
    from gen_image import build_prompt

    src = json.loads((work / "prompts.source.json").read_text(encoding="utf-8"))
    entries = src.get("entries") if isinstance(src, dict) else src
    e = entries[scene - 1]
    plist = e.get("panels") or []
    n = len(plist)
    if n < 1 or n > panels:
        raise SystemExit(f"幕{scene} 有 {n} 个 panel，应为 1~{panels} 个")
    # 🔴 2026-12-11：出图 prompt 的**总预算守卫** ——
    #   生图模型 8000 字符是服务端硬边界（用户明确纠正：这是不可原谅的错误）。
    #   ⇒ 格级内容预算 = 8000 - style 块 - INK 头尾 - 余量。
    from style_templates import build_style_prompt, get_template as _gt
    _style_len = len(build_style_prompt(_gt(style_id), panels=False,
                                        merged=True, n_cells=len(plist)))
    _budget = max(2000, 8000 - _style_len - 450)
    merged = build_merged_prompt(plist, merge_shared_subject(plist),
                                 max_chars=_budget)
    final = build_prompt(merged, "", False, style_id, merged=True)
    # ⚠️ 必须压成单行 —— prompt 里的换行会把 batch spec 拆断
    return " ".join(final.split()) + f"::scene-{scene:02d}.png::9:16::merged"


def _paper_of(style_id: str) -> str:
    """底色必须跟风格模板走 —— 手动重出时最容易漏这一步，
    结果新旧图底色不一致，成片一半米黄一半淡绿。"""
    _add_scripts_to_path()
    try:
        from style_templates import get_template
        tpl = get_template(style_id)
        return tpl.get("background") or tpl.get("canvas") or "#F5EBD7"
    except Exception:  # noqa: BLE001
        return "#F5EBD7"


def style_of(work: Path, override: str | None) -> tuple[str, str]:
    """返回 (style_id, paper_hex)。风格优先级：命令行 > work/style.selected.json。"""
    if override:
        return override, _paper_of(override)
    sel = work / "style.selected.json"
    if sel.exists():
        data = json.loads(sel.read_text(encoding="utf-8"))
        sid = data.get("style_id")
        if sid:
            return sid, _paper_of(sid)
    return "wb-sketch-cream", _paper_of("wb-sketch-cream")


def _default_ref_for_style(style_id: str) -> Path | None:
    """风格模板 → 该风格的参考图（没有就 None）。

    ⚠️ **参考图锚定是风格统一的前提**（2026-12-02 实测）：
    带参考图的产出色相桶与参考图完全一致（3/12），不带就漂。
    ⇒ 单幕重出如果丢了参考图，重出的图跟批量那批**不是一个风格**。

    优先读 `templates/styles.json` 里该模板的 `reference_image` 字段，
    路径相对技能根目录。
    """
    try:
        from style_templates import load_templates
        for t in load_templates():
            if t.get("id") == style_id:
                ref = t.get("reference_image")
                if ref:
                    p = Path(ref)
                    if not p.is_absolute():
                        p = SKILL_ROOT / ref
                    if p.exists():
                        return p
    except Exception:
        pass
    return None


def post_process(work: Path, scene: int, img: Path, paper: str,
                 panels: int) -> list[dict]:
    """合并模式后处理：归一化 → 安全区兜底 → region 检测 → elements.json。

    ⚠️ 2026-12-01 变格数图：region 检测按**这一幕自己的**格数，
    否则单图幕会按 3 格去找 region → 找不到 → 静默出空标注。
    """
    _add_scripts_to_path()
    from merged_regions import (detect_regions, normalize_merged_image,
                                fit_to_safe_zone)

    # 这一幕实际有几格 → 读 prompts.source.json（--panels 只是上限）
    n_cells = panels
    src = work / "prompts.source.json"
    if src.exists():
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
            entries = data.get("entries") if isinstance(data, dict) else data
            plist = entries[scene - 1].get("panels") or []
            if plist:
                n_cells = len(plist)
        except (OSError, json.JSONDecodeError, IndexError):
            pass

    normalize_merged_image(img, paper)
    fit = fit_to_safe_zone(img)
    regs = detect_regions(img, n_cells, borders=False)

    sub = ""
    pt = work / "prompts.panels.txt"
    if pt.exists():
        for ln in pt.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln.startswith(f"[幕{scene}/1]"):
                sub = ln.split("]", 1)[1].strip()
                break
    (work / "images" / f"scene-{scene:02d}.elements.json").write_text(
        json.dumps({"elements": [
            {"label": r["label"],
             "narrativeRole": "按文案顺序依次揭示",
             "subtitle": sub,
             "region": r["region"]} for r in regs]},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"   幕{scene:>2} 兜底 {fit.get('action')} scale={fit.get('scale')} "
          + "| region: " + " | ".join(
              f"{r['label']}({r['region']['width']}×{r['region']['height']})"
              for r in regs))
    return regs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="单幕重出 + 择优（只动指定幕）")
    ap.add_argument("--work", required=True, help="work 目录")
    ap.add_argument("--scenes", nargs="+", type=int, required=True,
                    help="要重出的幕号（1 基）")
    ap.add_argument("--style", default=None,
                    help="风格模板 id（默认读 work/style.selected.json）")
    ap.add_argument("--ref-image", default=None,
                    help="参考图路径（风格锚点）。⚠️ 不传会自动用该风格模板的 "
                         "reference_image —— 单幕重出丢参考图 = 风格跟批量那批不一致")
    ap.add_argument("--min-strokes", type=int, default=2200,
                    help="下界：低于此判太淡")
    ap.add_argument("--max-strokes", type=int, default=12000,
                    help="上界：高于此判太重（用户：不能再重，也不要太低）")
    ap.add_argument("--max-ink", type=float, default=None,
                    help="墨迹面积占比上界：超过 = 画面太重。"
                         "🔴 默认 None = 不设上界（**不参与判定**）。"
                         "墨迹占比只做体检，判重看表达层/观感层"
                         "（见 references/image-judgement-standard.md §0x03）。"
                         "要按画风设上界就显式传值。")
    ap.add_argument("--target-ink", type=float, default=None,
                    help="基准幕的墨迹占比（择优靶心）。"
                         "🔴 默认 None = 不按墨迹择优，改按笔数居中择优"
                         "（避免拿单一画风的绝对数字卡所有画风）。"
                         "要按画风择优就显式传值。")
    ap.add_argument("--max-try", type=int, default=4,
                    help="每幕最多尝试次数（默认 4）")
    ap.add_argument("--panels", type=int, default=3, help="每幕几格（默认 3）")
    ap.add_argument("--cap-long-edge", type=int, default=1920)
    ap.add_argument("--dry-run", action="store_true",
                    help="只出图择优，不写回 images/")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    idir = work / "images"
    tmp = work / "redo_tmp"
    if not idir.exists():
        raise SystemExit(f"[err] 没有 images 目录: {idir}")
    tmp.mkdir(parents=True, exist_ok=True)

    style_id, paper = style_of(work, args.style)
    print(f"[redo] 风格 {style_id} | 底色 {paper} | "
          f"阈值 {args.min_strokes} 笔 | 最多 {args.max_try} 次/幕")

    py = sys.executable
    failed = 0
    for scene in args.scenes:
        best = None  # (strokes, path)
        for attempt in range(1, args.max_try + 1):
            spec_file = tmp / f"spec_{scene:02d}.batch"
            spec_file.write_text(
                build_merged_spec(work, scene, style_id, args.panels) + "\n",
                encoding="utf-8")
            cmd = [py, str(SCRIPT_DIR / "gen_image.py"),
                   "--batch", str(spec_file), "--outdir", str(tmp),
                   "--work", str(work),
                   "--model", "qwen-image-3.0-pro",
                   "--style-template", style_id]
            # ⚠️⚠️ 参考图锚定（2026-12-02 补）：单幕重出**必须**带 --ref-image，
            #    否则重出的图跟批量那批**不是一个风格**（实测：带参考图色相桶 3/12
            #    与参考图完全一致；不带就漂）。风格统一 > 画面对比。
            ref = getattr(args, "ref_image", None)
            if not ref:
                ref = _default_ref_for_style(style_id)
            if ref:
                cmd += ["--ref-image", str(ref)]
            subprocess.run(cmd, check=True, capture_output=True)
            out = tmp / f"scene-{scene:02d}.png"
            if not out.exists():
                print(f"   幕{scene} 第{attempt}次出图失败")
                continue
            strokes = renderer_strokes(out, args.cap_long_edge)
            ink = ink_ratio(out)
            ok = (args.min_strokes <= strokes <= args.max_strokes
                  and (args.max_ink is None or ink <= args.max_ink))
            # ⚠️ 择优 = **最接近基准**（不是最高！）——
            #    用户：「墨迹量不能再重，也不要再低了」。
            #    原来取最高 = 越重越远，正好相反。
            # 🔴 2026-12-19：--target-ink 的默认值 0.065 是照**一种画风**标的。
            #    跨画风不成立（11 套画风墨迹天然不同）⇒ 默认值改成 None，
            #    None 时**不按墨迹择优**，改为按「笔数居中」择优（同样是相对量，
            #    不依赖某个画风的绝对数字）。要按画风择优就显式传 --target-ink。
            if args.target_ink is not None:
                dev = abs(ink - args.target_ink)
            else:
                mid = (args.min_strokes + args.max_strokes) / 2
                dev = abs(strokes - mid) / max(mid, 1)
            why = "" if ok else ("✗太淡" if strokes < args.min_strokes
                                 else ("✗太重" if (args.max_ink is not None
                                                  and ink > args.max_ink)
                                       else "✗超上限"))
            print(f"   幕{scene} 第{attempt}次: {strokes} 笔 / 墨迹 {ink*100:.2f}% "
                  f"{'✓在区间内' if ok else why}", flush=True)
            if best is None or dev < best[0]:
                shutil.copy(out, tmp / f"best_{scene:02d}.png")
                best = (dev, tmp / f"best_{scene:02d}.png", strokes, ink)
            if ok:
                break
        if best is None:
            print(f"⚠ 幕{scene} {args.max_try} 次都没出成")
            failed += 1
            continue
        dev, src, strokes, ink = best
        basis = (f"（基准 {args.target_ink*100:.2f}%，偏差 {dev*100:.2f}%）"
                 if args.target_ink is not None
                 else f"（按笔数居中择优，偏差 {dev*100:.2f}%）")
        print(f"✓ 幕{scene} 采用 {strokes} 笔 / 墨迹 {ink*100:.2f}% 的版本{basis}")
        if args.dry_run:
            print(f"   （dry-run，不写回；成品在 {src}）")
            continue
        # 🔴 写回位置 = **图现在在哪**（approved/ 的图写 approved/，
        #    绝不覆盖用户已确认过的那张）
        from scene_paths import find_scene_png  # noqa: PLC0415
        cur = find_scene_png(work, scene)
        dst = cur if cur.exists() else (idir / f"scene-{scene:02d}.png")
        if cur.exists() and cur.parent.name == "approved":
            print(f"   ⚠️ 幕{scene} 已确认过（approved/），新图另存不覆盖")
            dst = cur.with_name(f"scene-{scene:02d}.new.png")
        shutil.copy(src, dst)
        post_process(work, scene, dst, paper, args.panels)

    if failed:
        print(f"\n{len(args.scenes)} 幕，失败 {failed}")
        return 1
    print(f"\n{len(args.scenes)} 幕全部处理完成。"
          f"⚠️ 接下来必须：① 重跑 annotate（region 变了）"
          f" ② 只重渲染这几幕 ③ mux + publish")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
