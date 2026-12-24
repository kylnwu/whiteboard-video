#!/usr/bin/env python3
"""
**探针出图 + 用户确认门** —— 出 1 张，发给用户，停下来等确认。

为什么需要这个
--------------
生图**花真金白银的额度**。2026-12-02 实测教训：
一次出 12 幕 → 用户全否 → 白跑 12 次额度。

⚠️ **验收权在用户，不在 agent**：
用户原话「我要的是由我来验证确认后再继续」。
所以这个脚本的职责是：**出 1 张 → 立刻输出路径与审图清单 → 停住**，
不许 agent 自作主张批量出剩下的。

用法
----
    # ① 探针：出第 1 幕，输出审图清单，停住等确认
    python scripts/probe_scene.py --work $W --scene 1

    # ② 换一幕再探
    python scripts/probe_scene.py --work $W --scene 6

    # ③ 只落盘、不输出通知清单（本地调试）
    python scripts/probe_scene.py --work $W --scene 1 --no-send

    # ④ 批量出剩下的（**用户确认之后**才跑）
    python scripts/probe_scene.py --work $W --batch-rest --from-scene 2

⚠️ **--batch-rest 必须由用户在对话里明确同意后才能跑**，
脚本会要求显式传 --user-approved 才放行（防 agent 自作主张）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import notify_adapter  # noqa: E402


def send_to_user(path: Path, note: str = "探针图已生成，请用户确认后再批量出图") -> dict:
    """输出审图结果（默认 stdout + last_result.json，可选外部发送器）。"""
    return notify_adapter.notify([path], note=note)


# 🔴 铁律 4.27.2：参考图只允许来自 assets/reference/，
#    禁止指向历史结果目录（用户：「不要去遍历以前的所有历史结果目录」）
_REF_ROOT = SKILL_ROOT / "assets" / "reference"


def _ref_for_style(style_id: str) -> Path | None:
    """风格模板 → 参考图（风格锚定，缺了就出不了统一的风格）。

    ⚠️ 严格白名单：只接受 assets/reference/ 下的文件。
    历史上有人把参考图指向某个 work/*/images/ 的成图 —— 那会让下一次
    沿用上一次的画风，而用户每次要求的风格都可能不同。
    """
    try:
        from style_templates import load_templates
        for t in load_templates():
            if t.get("id") == style_id:
                ref = t.get("reference_image")
                if not ref:
                    continue
                p = Path(ref)
                if not p.is_absolute():
                    p = SKILL_ROOT / ref
                try:
                    p = p.resolve()
                    p.relative_to(_REF_ROOT.resolve())
                except ValueError:
                    print(f"[warn] ⚠️ 风格 {style_id} 的参考图不在 assets/reference/ 下，"
                          f"已拒绝（防止沿用历史成图的画风）: {p}")
                    return None
                if p.exists():
                    return p
                print(f"[warn] ⚠️ 风格 {style_id} 的参考图不存在: {p}")
                return None
    except Exception:
        pass
    return None


def _style_of(work: Path, override: str | None) -> str:
    if override:
        return override
    sel = work / "style.selected.json"
    if sel.exists():
        try:
            sid = json.loads(sel.read_text(encoding="utf-8")).get("style_id")
            if sid:
                return sid
        except Exception:
            pass
    return "wb-sketch-cream"


def _plan_gate(work: Path) -> None:
    """🔴 出图前强制前置（2026-12-11 用户要求）：
       ① 先把本地现有图片资源清单打印出来（强制了解现有资源）
       ② 必须有用户对该清单的确认凭据 —— 指纹不符 = 清单变了 = 重新确认
    ⇒ 不通过 = 一张图都不许出（挡住无谓的 token 浪费）。
    """
    from version_dir import print_manifest, check_plan_approved
    print_manifest(work)
    ok, why = check_plan_approved(work)
    if not ok:
        raise SystemExit(
            "\n[gate] 🔒 出图前强制前置未通过 —— 一张图都不许出。\n"
            f"     {why}\n"
            "     流程：\n"
            "       1. 把上面这份资源清单发给用户看（尤其标 ⚠️ 的非正式目录）\n"
            "       2. 等用户明确确认\n"
            "       3. .venv/bin/python scripts/version_dir.py approve \\\n"
            "            --work <W> --quote \"用户确认时的原话\"\n")
    print(f"[gate] ✅ 出图前置已确认：{why}")


def probe_one(work: Path, scene: int, style_id: str, panels: int,
              ref: Path | None, dry_run: bool) -> Path:
    """出 1 幕（不写回正式 images/，先给你看）。"""
    from redo_scenes import build_merged_spec
    tmp = work / "probe_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    spec = tmp / f"probe_{scene:02d}.batch"
    spec.write_text(build_merged_spec(work, scene, style_id, panels) + "\n",
                    encoding="utf-8")
    cmd = [sys.executable, str(SCRIPT_DIR / "gen_image.py"),
           "--batch", str(spec), "--outdir", str(tmp),
           "--work", str(work),
           "--model", "qwen-image-3.0-pro",
           "--style-template", style_id]
    if ref:
        cmd += ["--ref-image", str(ref)]
        print(f"[probe] 参考图: {ref.name}")
    if dry_run:
        print(f"[probe] dry-run，spec 已生成: {spec}")
        return spec
    subprocess.run(cmd, check=True)
    out = tmp / f"scene-{scene:02d}.png"
    if not out.exists():
        raise SystemExit(f"[err] 出图失败: {out}")
    # 备份（/tmp 会被清）
    keep = work / "probe"
    keep.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out, keep / f"scene-{scene:02d}.png")
    return keep / f"scene-{scene:02d}.png"


def batch_rest(work: Path, style_id: str, panels: int, ref: Path | None,
               from_scene: int, user_approved: bool,
               to_scene: int | None = None,
               scenes: str = "",
               dry_run: bool = False) -> None:
    """批量出剩下的幕（**必须用户已确认**）。

    ⚠️ **分批出图**（2026-12-08 用户要求）：
    > 「不要一次性提交给生图大模型，要分批次提交，每次 2-3 幕，
    >   等返回了再提交下一批次。」

    一次性提交 11 幕的问题：
      - 出错要全部重来，额度白烧
      - 中途才发现画风漂移/语义偏差，改了也来不及
    所以 `--to-scene` 限定本批范围，**一批一批来，每批返回后自检再发下一批**。
    """
    if not user_approved:
        raise SystemExit(
            "[err] ❌ 批量出图必须用户明确确认后才跑。\n"
            "     加 --user-approved 表示「用户已在对话里确认探针图 OK」。\n"
            "     ⚠️ 12 幕 = 12 次额度，不能自作主张。")

    # ── 🔒 死开关：必须有落盘的用户确认签字 ──
    # 2026-12-07 用户反馈：「第一幕的效果图必须发给我确认之后才能进行
    # 后续的批量生图。这是一个死开关，绝对不允许跳过。」
    # 光有 --user-approved 参数不够（agent 可能自己加），
    # 必须存在 check_approval.py 落盘的签字，且内容指纹没变。
    from check_approval import is_valid
    ok, why = is_valid(work)
    if not ok:
        raise SystemExit(
            "[err] 🔒 死开关拦下了：没有有效的用户确认签字。\n"
            f"     原因：{why}\n"
            "     流程：\n"
            "       1. probe_scene.py --work $W --scene 1   （出第 1 幕探针）\n"
            "       2. 把探针图发给用户，等用户明确确认\n"
            "       3. check_approval.py --work $W --approve \\\n"
            "            --confirmed-by \"用户\" --quote \"用户原话\"\n"
            "     没签字之前，一张图都不许出。")
    print(f"[batch] 🔓 死开关已开：{why}")

    _plan_gate(work)
    src = work / "prompts.source.json"
    if not src.exists():
        raise SystemExit(f"[err] 缺 {src}")
    entries = json.loads(src.read_text(encoding="utf-8"))["entries"]
    from redo_scenes import build_merged_spec
    # 🔴 2026-12-11 用户要求：「统一在每次任务目录下的images目录中创建
    #   必要的子目录保存出图结果」+「禁止删除或覆盖，用版本号区分」
    #   ⇒ 出图写进 images/vNNN/，**永不覆盖** images/ 根的正式版。
    from version_dir import next_version
    idir = next_version(work / "images")
    print(f"[batch] 本批出图目录（版本）: {idir}")
    tmp = work / "batch_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    if scenes.strip():
        want = [int(x) for x in scenes.replace("，", ",").split(",") if x.strip()]
        want = [x for x in want if 1 <= x <= len(entries)]
        if not want:
            raise SystemExit(f"[err] --scenes {scenes} 里没有合法幕号")
        todo = want
        print(f"[batch] 本批范围：第 {'、'.join(str(x) for x in todo)} 幕"
              f"（共 {len(todo)} 幕，不连续）")
    else:
        last = to_scene if to_scene else len(entries)
        if last > len(entries):
            last = len(entries)
        if from_scene > last:
            raise SystemExit(f"[err] --from-scene {from_scene} > --to-scene {last}")
        todo = list(range(from_scene, last + 1))
        print(f"[batch] 本批范围：第 {from_scene} ~ {last} 幕（共 {len(todo)} 幕）")
    ok_scenes, bad_scenes = [], []
    from version_dir import refresh_for_batch as _refresh_batch
    for i, e in enumerate(entries, 1):
        if i not in todo:
            continue
        spec = tmp / f"b_{i:02d}.batch"
        spec.write_text(build_merged_spec(work, i, style_id, panels) + "\n",
                        encoding="utf-8")
        cmd = [sys.executable, str(SCRIPT_DIR / "gen_image.py"),
               "--batch", str(spec), "--outdir", str(idir),
               "--work", str(work),
               "--model", "qwen-image-3.0-pro",
               "--style-template", style_id]
        if ref:
            cmd += ["--ref-image", str(ref)]
        print(f"[batch] 幕 {i}/{len(entries)}")
        if dry_run:
            print(f"[batch] dry-run：跳过出图（spec 已生成 → {spec}）")
            continue
        # 🔴 2026-12-09 铁律 4.44：DashScope 出图接口会长时间超时。
        #    原来 check=True → **一幕失败整批全停** → API 抖一下，
        #    后面十几幕一张都出不来。改成：单幕失败只记下来，继续下一幕。
        try:
            subprocess.run(cmd, check=True)
            ok_scenes.append(i)
        except subprocess.CalledProcessError as e:
            bad_scenes.append((i, e.returncode))
            print(f"[batch] ⚠️ 幕 {i} 失败（rc={e.returncode}）—— 继续下一幕，"
                  f"失败的这幕稍后单独重跑")
        finally:
            # 🔴 2026-12-19 根因修复（I26）：**本幕落盘之后**刷新清单指纹。
            #   指纹随新图落盘而变 ⇒ 不刷新的话：
            #     · 下一幕的 gen_image 内置闸门会把本批后续的幕全拦掉；
            #     · 本批结束时的凭据是「陈」的 ⇒ **下一批的 _plan_gate
            #       在批次开始前就把自己卡死**（实测：批 3-5 跑完，
            #       批 6-10 直接报「资源清单已变化」一张没出）。
            #   刷新只在**已授权的批量循环内**进行，用户原话原样保留，
            #   每次刷新留审计条目；批次之外的任何改动照样会被拦住。
            _refresh_batch(work, f"批量出图第 {i} 幕落盘后自动刷新")
    if bad_scenes:
        print(f"[batch] ❌ 失败幕：{[b[0] for b in bad_scenes]}（其余已落盘 {idir}）")
    else:
        print(f"[batch] ✅ 全部成功 → {idir}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="探针出图 + 用户确认门")
    ap.add_argument("--work", required=True)
    ap.add_argument("--scene", type=int, help="要探的幕号（1 基）")
    ap.add_argument("--style", default=None)
    ap.add_argument("--panels", type=int, default=3)
    ap.add_argument("--ref-image", default=None)
    ap.add_argument("--receive-id", default="", help="兼容旧参数（已忽略，通知走 notify_adapter）")
    ap.add_argument("--no-send", action="store_true", help="不输出通知清单（仅本地落盘）")
    ap.add_argument("--dry-run", action="store_true", help="只生成 spec 不出图")
    ap.add_argument("--batch-rest", action="store_true",
                    help="批量出剩下的幕（需 --user-approved）")
    ap.add_argument("--from-scene", type=int, default=1)
    ap.add_argument("--to-scene", type=int, default=None,
                    help="本批到第几幕为止（分批出图用，如 --from-scene 2 --to-scene 4）")
    ap.add_argument("--scenes", default="",
                    help="指定不连续的幕号，逗号分隔，如 3,6,8（优先于 from/to）")
    ap.add_argument("--skip-prompts-check", action="store_true",
                    help="跳过提示词审核检查（仅供调试，默认禁止）")
    ap.add_argument("--user-approved", action="store_true",
                    help="用户已在对话里确认探针图 OK")
    args = ap.parse_args(argv)

    work = Path(args.work)
    style_id = _style_of(work, args.style)
    ref = Path(args.ref_image) if args.ref_image else _ref_for_style(style_id)
    if not ref:
        print("[warn] ⚠️ 该风格没有参考图 —— 风格可能不统一。"
              "建议先配 assets/reference/ 下的参考图。")

    # 🔴 铁律 4.27.1：提示词审核死开关 —— 没审过不许出图
    if not args.skip_prompts_check:
        chk = SCRIPT_DIR / "check_prompts_approval.py"
        if chk.exists():
            import subprocess as _sp
            r = _sp.run([sys.executable, str(chk), "--work", str(work)],
                        capture_output=True, text=True)
            out = (r.stdout + r.stderr).strip()
            for line in out.splitlines():
                print(f"[gate] {line}")
            if r.returncode != 0:
                print("[gate] 🔒 提示词未审 —— 出图被拒绝")
                raise SystemExit(2)

    if args.batch_rest:
        batch_rest(work, style_id, args.panels, ref,
                   args.from_scene, args.user_approved, args.to_scene,
                   args.scenes, args.dry_run)
        return 0

    if not args.scene:
        ap.error("要探哪一幕？加 --scene N（或用 --batch-rest）")

    print(f"[probe] 幕 {args.scene} | 风格 {style_id} | {args.panels} 格")
    out = probe_one(work, args.scene, style_id, args.panels, ref, args.dry_run)
    if not args.dry_run and not args.no_send:
        send_to_user(out)
        print("\n" + "=" * 60)
        print("⏸  已停在这里 —— 等用户确认这 1 张。")
        print("   用户说 OK → 跑 --batch-rest --user-approved 出剩下的。")
        print("   用户说改 → 调 prompt/参考图后再探一次。")
        print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
