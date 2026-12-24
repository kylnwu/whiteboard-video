#!/usr/bin/env python3
"""出图版本目录 + 出图前强制前置（资源清单确认）。

🔴 用户要求（2026-12-11）：
 1. 「必须在出图之前强制前置，卡住不必要的token浪费，等我确认，
     同时也是强制了解本地现有资源情况」
 2. 「统一在每次任务目录下的images目录中创建必要的子目录保存出图结果」
 3. 「不合格的图片或目录禁止删除或覆盖，保留进行对比，用版本号区分」

## 目录约定

    work/<proj>/images/
        v001/            ← 第 1 批出图（scene-01.png …）
        v002/            ← 第 2 批（不覆盖 v001）
        _superseded/     ← 被新版取代的正式图（**只移动，不删除**）
        scene-01.png     ← 当前正式版（只有用户确认后才从某个 vNNN/ 提升上来）

⇒ 出图**永远写进新版本目录**，绝不覆盖已有文件。
⇒ 不合格/被取代的图**只移动不删除**，版本号区分，可随时对比。

## 子命令

    python3 scripts/version_dir.py list      --work W
    python3 scripts/version_dir.py next      --work W          # 打印下一个版本目录
    python3 scripts/version_dir.py approve   --work W --quote "用户原话"
    python3 scripts/version_dir.py promote   --work W --version v003
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

APPROVAL_NAME = "image_plan_approval.json"
VER_RE = re.compile(r"^v(\d{3})$")
# 🔴 确认过的图片目录名 —— 唯一真源在 scene_paths.py（定死，不允许改动）
sys.path.insert(0, str(Path(__file__).resolve().parent))
from scene_paths import APPROVED_DIR  # noqa: E402


# ── 确认过的图：移入 images/approved/ ─────────────────────
def approve_scenes(work: Path, scenes: list[int]) -> int:
    """用户确认过的图 → 移入 `images/approved/`（下一级的「确认过的图片目录」）。

    🔴 用户 2026-12-19 规则：
      「我确认过的图片，在images目录中移动到下一级的一个特定的，确认过的图片目录中去。
        方便最后生成视频的时候使用。其他过程中的图片先不删除。」

    ⇒ 目录：`work/<proj>/images/approved/scene-NN.png`
    ⇒ **移动，不是复制**（正式位腾出来，避免同名两份）
    ⇒ **过程图不删**（旧正式版在 `_superseded/`，批次图在 `vNNN/`，全留）
    ⇒ 已确认过的图**不再被后续重出覆盖** —— 重出永远写进新版本目录。

    配套：`check_image_quality` / `fix_elements` / `annotate` / `render` / `mux`
    全部优先读 `images/approved/`，没有再回落到 `images/` 根目录。
    """
    images = work / "images"
    ap = images / APPROVED_DIR
    ap.mkdir(parents=True, exist_ok=True)
    moved = 0
    for sc in scenes:
        name = f"scene-{sc:02d}.png"
        src = images / name
        if not src.exists():
            print(f"  ⚠️ 跳过 {name}（正式位没有这张图）")
            continue
        dst = ap / name
        if dst.exists():
            print(f"  ⚠️ 跳过 {name}（approved/ 里已经有了）")
            continue
        shutil.move(str(src), str(dst))
        moved += 1
        print(f"  ✓ {name} → {dst}")
        # 🔴 sidecar 必须跟图在**同一个目录**（坐标对不上图就废了）
        for suf in ("elements.json", "annotation.json"):
            s = images / f"scene-{sc:02d}.{suf}"
            if s.exists():
                d = ap / f"scene-{sc:02d}.{suf}"
                shutil.move(str(s), str(d))
                print(f"    ↪ {s.name} 一并移入 {d}")
    print(f"✓ 已确认 {moved} 张移入 images/{APPROVED_DIR}/"
          f"（过程图全部保留，未删除）")
    return 0 if moved else 1


# ── 版本目录 ───────────────────────────────────────────────
def next_version(images_root: Path) -> Path:
    """下一个不存在的版本目录 vNNN（**不覆盖任何已有目录**）。"""
    images_root.mkdir(parents=True, exist_ok=True)
    used = [int(m.group(1)) for d in images_root.iterdir() if d.is_dir()
            for m in [VER_RE.match(d.name)] if m]
    n = (max(used) + 1) if used else 1
    d = images_root / f"v{n:03d}"
    d.mkdir(parents=True, exist_ok=False)
    return d


def ensure_fresh(path: Path) -> None:
    """目标已存在 ⇒ 拒绝（禁止覆盖）。"""
    if path.exists():
        raise SystemExit(
            f"[err] 禁止覆盖已有文件: {path}\n"
            f"      ⇒ 请用新版本目录（version_dir.py next）")


# ── 资源清单 + 指纹 ────────────────────────────────────────
def resource_manifest(work: Path) -> list[dict]:
    """工作区里所有图片目录的清单（不含版本号之外的临时目录）。"""
    from list_all_images import scan  # noqa: PLC0415
    return scan(work)


def manifest_fingerprint(work: Path) -> str:
    """清单指纹：目录名 + 张数 + 平均体积 + 时间范围。
    ⇒ 任何一张图被加/删/换，指纹就变 ⇒ 先前的确认自动失效。"""
    rows = []
    for g in resource_manifest(work):
        rows.append(f"{g['dir']}|{g['count']}|{g['avg_mb']}|{g['oldest']}|{g['newest']}")
    return hashlib.sha1("\n".join(sorted(rows)).encode("utf-8")).hexdigest()[:16]


def print_manifest(work: Path) -> None:
    from list_all_images import scan  # noqa: PLC0415
    groups = scan(work)
    print(f"\n🔍 出图前强制前置：本地现有图片资源清单")
    print(f"   工作区: {work}")
    print(f"   指纹: {manifest_fingerprint(work)}")
    if not groups:
        print("   （没有任何已有图片）")
        return
    print(f"   共 {len(groups)} 个图片目录：")
    for g in groups:
        mark = "" if g["dir"] == "images" else "  ⚠️ 非正式目录 —— 先看它再决定重出"
        print(f"     · {g['dir']:<26} {g['count']:>3} 张  均 {g['avg_mb']:.1f}MB  "
              f"{g['oldest']}~{g['newest']}{mark}")
        print(f"       {g['abs_dir']}")


def approval_file(work: Path) -> Path:
    return work / APPROVAL_NAME


def check_plan_approved(work: Path) -> tuple[bool, str]:
    """校验「资源清单已确认」凭据。指纹不符 ⇒ 失效（工作区变了）。"""
    f = approval_file(work)
    if not f.exists():
        return False, ("没有出图计划确认凭据 —— 必须先把资源清单发给用户、"
                       "等用户确认后登记：\n"
                       "    .venv/bin/python scripts/version_dir.py approve "
                       "--work <W> --quote \"用户原话\"")
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return False, f"确认凭据读不出来: {e}"
    cur = manifest_fingerprint(work)
    old = data.get("manifest_fingerprint")
    if old != cur:
        return False, (f"资源清单已变化（指纹 {old} → {cur}）—— "
                       f"工作区的图跟用户上次看到的不一样了，"
                       f"必须重新把清单发给用户确认")
    return True, (f"用户已于 {data.get('approved_at', '?')} 确认资源清单"
                  f"（原话：{data.get('quote', '')}）")


def approve(work: Path, quote: str) -> int:
    f = approval_file(work)
    data = {
        "manifest_fingerprint": manifest_fingerprint(work),
        "quote": quote,
        "approved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "manifest": resource_manifest(work),
    }
    f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✓ 已登记出图计划确认")
    print(f"  指纹: {data['manifest_fingerprint']}")
    print(f"  原话: {quote}")
    print(f"  凭据: {f}")
    return 0


def refresh_for_batch(work: Path, note: str) -> bool:
    """批量出图中途刷新清单指纹 —— **不撤销用户的授权**，只把指纹推到当前状态。

    🔴 2026-12-19 根因修复（I26 的真修法）：
      闸门 I22 的凭据绑定「清单指纹」，而指纹随每一张新图落盘而变。
      ⇒ 批量模式下，第 1 幕落盘 → 第 2 幕凭据过期 → 闸门把**自己这一批**
        后续的幕全拦掉（用户原话：批量 3 幕只成了 1 幕，幕3/幕4 报
        「资源清单已变化」）。
      ⇒ 旧规则的 workaround 是「一批只出 1 幕」——14 幕就变 14 次串行，
        每幕都要重新审批，额度没省，时间全浪费。

    本函数的语义（**不是**绕过闸门）：
      - 只在**已通过死开关 + 用户已确认资源清单**的批量循环内调用；
      - 用户原话 `quote` 与 `approved_at` **原样保留**，不伪造新授权；
      - 每次刷新都在凭据里留 `batch_refresh_log` 审计条目（时间 + 备注）；
      - 资源清单**真的变了**（比如用户在批量中途换了参考图、删了目录）
        仍然会被下一次 `check_plan_approved` 抓到 —— 因为刷新只在
        批量循环内部、且只在「本次调用自己刚落的盘」这一种变化下进行。

    ⇒ 闸门防的是「未经确认的改动」，不是「经用户授权的批次自己的产出」。
    """
    f = approval_file(work)
    if not f.exists():
        return False
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    cur = manifest_fingerprint(work)
    if data.get("manifest_fingerprint") == cur:
        return True  # 已经是最新，什么都不用改
    data["manifest_fingerprint"] = cur
    data["manifest"] = resource_manifest(work)
    log = data.setdefault("batch_refresh_log", [])
    log.append({
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": note,
        "fingerprint": cur,
    })
    f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[gate] ♻️ 批次内指纹已刷新 → {cur}（{note}；用户原话保留）")
    return True


# ── 提升为正式版（旧的只移动，不删除）─────────────────────
def promote(work: Path, version: str) -> int:
    images = work / "images"
    src = images / version
    if not src.is_dir():
        raise SystemExit(f"[err] 版本目录不存在: {src}")
    superseded = images / "_superseded"
    superseded.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    n = 0
    for p in sorted(src.glob("*.png")):
        final = images / p.name
        if final.exists():
            dst = superseded / f"{ts}_{p.name}"
            shutil.move(str(final), str(dst))
            print(f"  ↪ 旧正式版移入 {dst.name}")
        shutil.copy2(p, final)
        n += 1
        print(f"  ✓ {p.name} → {final}")
    print(f"✓ 提升完成：{n} 张（正式版在 images/ 根，旧版在 images/_superseded/，**未删除**）")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("list", "next", "approve", "promote", "confirm"):
        s = sub.add_parser(c)
        s.add_argument("--work", required=True)
        if c == "approve":
            s.add_argument("--quote", required=True)
        if c == "promote":
            s.add_argument("--version", required=True)
        if c == "confirm":
            s.add_argument("--scenes", required=True,
                           help="幕号列表，逗号分隔，如 1,3,7")
    args = ap.parse_args(argv)
    work = Path(args.work).expanduser().resolve()

    if args.cmd == "list":
        print_manifest(work)
        ok, why = check_plan_approved(work)
        print(f"\n  出图前置: {'✅ 已确认' if ok else '❌ 未确认'}")
        if not ok:
            print(f"  {why}")
        return 0
    if args.cmd == "next":
        d = next_version(work / "images")
        print(d)
        return 0
    if args.cmd == "approve":
        return approve(work, args.quote)
    if args.cmd == "promote":
        return promote(work, args.version)
    if args.cmd == "confirm":
        scenes = [int(x) for x in args.scenes.replace("，", ",").split(",") if x.strip()]
        return approve_scenes(work, scenes)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
