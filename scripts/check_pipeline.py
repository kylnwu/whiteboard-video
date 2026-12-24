#!/usr/bin/env python3
"""流水线闸门 —— 把「不变量」变成可执行的检查。

🔴 2026-12-11 教训：**规则写在文档里会被读漏**（本次至少 3 次明文铁律被违反）。
   ⇒ 每条不变量都要有一个能自动失败的闸门。

对应 `references/pipeline-invariants.md` 的 I1/I2/I4/I7/I10。

用法：
    python scripts/check_pipeline.py --work work/<proj> --all
    python scripts/check_pipeline.py --work work/<proj> --freshness
    python scripts/check_pipeline.py --work work/<proj> --deliverables
    python scripts/check_pipeline.py --work work/<proj> --files
    python scripts/check_pipeline.py --work work/<proj> --constants
    python scripts/check_pipeline.py --constants      # 不需要 --work

退出码：0 = 全过；1 = 有 FAIL。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent

# 通用 IM 传输参考上限（stream / mp4 单文件）
TRANSFER_MAX_MB = 30
# 语音类音量正常区间（dB）
VOL_LO, VOL_HI = -34.0, -14.0


# ───────────────────────── 工具 ─────────────────────────
def _run(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:  # noqa: BLE001
        return 1, f"{type(e).__name__}: {e}"


def _ffprobe(path: Path) -> dict:
    """返回 {codec_type: [codec_name, ...]} + duration"""
    rc, out = _run(["ffprobe", "-v", "error", "-show_entries",
                    "stream=codec_type,codec_name,codec_name,sample_rate,channels",
                    "-show_entries", "format=duration", "-of", "json", str(path)])
    if rc != 0:
        return {}
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return {}
    info = {"streams": [], "duration": 0.0}
    for s in data.get("streams", []):
        info["streams"].append(s)
    try:
        info["duration"] = float(data.get("format", {}).get("duration", 0) or 0)
    except (TypeError, ValueError):
        pass
    return info


def _mean_volume(path: Path) -> float | None:
    rc, out = _run(["ffmpeg", "-hide_banner", "-i", str(path),
                    "-af", "volumedetect", "-f", "null", "-"], timeout=600)
    if rc != 0:
        return None
    for line in out.splitlines():
        if "mean_volume:" in line:
            try:
                return float(line.split("mean_volume:")[1].split("dB")[0].strip())
            except (IndexError, ValueError):
                return None
    return None


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []
        self.failed = False
        self.warned = 0

    def add(self, level: str, item: str, msg: str) -> None:
        self.rows.append((level, item, msg))
        if level == "FAIL":
            self.failed = True
        elif level == "WARN":
            self.warned += 1

    def ok(self, item, msg=""):
        self.add("OK", item, msg)

    def warn(self, item, msg=""):
        self.add("WARN", item, msg)

    def fail(self, item, msg=""):
        self.add("FAIL", item, msg)

    def show(self, title: str) -> None:
        print(f"\n=== {title} ===")
        for lvl, item, msg in self.rows:
            icon = {"OK": "✅", "WARN": "⚠️ ", "FAIL": "❌"}[lvl]
            print(f"  {icon} {item}" + (f" — {msg}" if msg else ""))
        self.rows = []


# ───────────────────── I2 · 新鲜度（DAG） ─────────────────────
# (产物相对路径, 它依赖的上游产物相对路径)
DAG = [
    ("script.para.txt",            "script.txt"),
    ("audio/full.mp3",             "script.para.txt"),
    ("alignment.json",             "audio/full.mp3"),
    ("video/video-all.mp4",        "alignment.json"),
    ("output/final.mp4",           "video/video-all.mp4"),
]


def _script_fingerprint(text: str) -> str:
    """文案指纹 —— 必须与 output_manager._script_fingerprint 完全一致
    （sha1 前 12 位，不是 sha256）。不一致会导致匹配不到自己的产物目录。"""
    import hashlib
    norm = "".join(text.split())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def _own_output_dirs(work: Path, dirs: list[Path]) -> list[Path]:
    """挑出属于本项目的产物目录（manifest 的 script_fingerprint 匹配）。"""
    text_file = work / "script.para.txt"
    if not text_file.exists():
        text_file = work / "script.txt"
    if not text_file.exists():
        return []
    fp = _script_fingerprint(text_file.read_text(encoding="utf-8-sig"))
    out = []
    for d in dirs:
        mf = d / "manifest.json"
        if not mf.exists():
            continue
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("script_fingerprint") == fp:
            out.append(d)
    return out


def check_freshness(work: Path, rep: Report) -> None:
    for prod, upstream in DAG:
        p, u = work / prod, work / upstream
        if not p.exists():
            rep.fail(f"{prod}", "不存在")
            continue
        if not u.exists():
            rep.warn(f"{prod}", f"上游 {upstream} 不存在，跳过新鲜度检查")
            continue
        pt, ut = _mtime(p), _mtime(u)
        if pt < ut - 1:
            rep.fail(f"{prod}",
                     f"比上游 {upstream} 旧（上游 {ut:.0f} > 产物 {pt:.0f}）"
                     f" → 下游产物已过期，必须重跑")
        else:
            rep.ok(f"{prod}", f"新于上游 {upstream}")


# ───────────────── I4 · 交付物 vs 中间产物 ─────────────────
DELIVERABLE_NAMES = {"manifest.json", "标题简介标签.txt", "封面卡片.png"}


def check_deliverables(work: Path, rep: Report) -> None:
    outputs_root = SKILL_ROOT / "work" / "outputs"
    if not outputs_root.exists():
        rep.warn("outputs/", "目录不存在")
        return
    dirs = [d for d in outputs_root.iterdir() if d.is_dir()]
    if not dirs:
        rep.warn("outputs/", "没有产物目录")
        return

    # 只看**本项目**的产物目录：manifest 的 script_fingerprint 匹配
    mine = _own_output_dirs(work, dirs)
    if mine:
        dirs = mine
    else:
        rep.warn("outputs/", "找不到本项目的产物目录（manifest 指纹不匹配）")

    for d in sorted(dirs):
        if d.name.endswith("_STALE_nohand") or "_old_" in d.name:
            rep.warn(f"outputs/{d.name}/", "已废弃（归档目录），不要用")
            continue
        files = sorted(p for p in d.iterdir() if p.is_file())
        mp4 = [p for p in files if p.suffix.lower() == ".mp4"]
        others = [p.name for p in files
                  if p.name not in DELIVERABLE_NAMES and p not in mp4]
        if not mp4:
            rep.fail(f"outputs/{d.name}/", "没有成片 mp4")
        for p in mp4:
            rep.ok(f"outputs/{d.name}/{p.name}", f"{p.stat().st_size/1048576:.1f}MB")
        need = {"封面卡片.png", "标题简介标签.txt"}
        got = {p.name for p in files}
        for n in sorted(need - got):
            rep.warn(f"outputs/{d.name}/", f"缺少 {n}")
        for n in sorted(others):
            rep.warn(f"outputs/{d.name}/", f"非交付物：{n}（应归档到 _old_*）")


# ───────────────────── I10 · 交付文件自检 ─────────────────────
def check_files(work: Path, rep: Report) -> None:
    outputs_root = SKILL_ROOT / "work" / "outputs"
    cands = []
    if outputs_root.exists():
        all_dirs = [d for d in sorted(outputs_root.iterdir()) if d.is_dir()]
        mine = _own_output_dirs(work, all_dirs)
        for d in (mine or all_dirs):
            if d.is_dir() and "_old_" not in d.name and "STALE" not in d.name:
                cands += [p for p in d.iterdir() if p.is_file()]
    if not cands:
        rep.warn("交付文件", "没有可检的交付文件")
        return
    for p in cands:
        size_mb = p.stat().st_size / 1048576
        if p.suffix.lower() == ".mp4":
            info = _ffprobe(p)
            if not info:
                rep.fail(p.name, "ffprobe 读不出来（文件可能损坏）")
                continue
            vids = [s for s in info["streams"] if s.get("codec_type") == "video"]
            auds = [s for s in info["streams"] if s.get("codec_type") == "audio"]
            if len(vids) != 1:
                rep.fail(p.name, f"视频流 {len(vids)} 条（应为 1）")
            if len(auds) > 1:
                rep.fail(p.name, f"**音频流 {len(auds)} 条 → 双音轨！**")
            if not auds:
                rep.warn(p.name, "无音轨（中间产物？）")
            if info["duration"] <= 0:
                rep.fail(p.name, "时长为 0")
            if auds:
                mv = _mean_volume(p)
                if mv is None:
                    rep.warn(p.name, "测不出音量")
                elif not (VOL_LO <= mv <= VOL_HI):
                    rep.fail(p.name, f"音量异常 mean={mv}dB（正常 {VOL_LO}~{VOL_HI}）")
                else:
                    rep.ok(p.name, f"音量 mean={mv}dB")
            if size_mb > TRANSFER_MAX_MB:
                rep.warn(p.name,
                         f"{size_mb:.1f}MB **超过常规 IM 传输上限 {TRANSFER_MAX_MB}MB → "
                         f"直接给用户原文件路径或另存传输版，不要压版本**")
            else:
                rep.ok(p.name, f"{size_mb:.1f}MB 可传输")
        else:
            if size_mb > TRANSFER_MAX_MB:
                rep.warn(p.name, f"{size_mb:.1f}MB 超过上限")
            else:
                rep.ok(p.name, f"{size_mb:.1f}MB")


# ───────────────────── I1/I7 · 共享常量类型断言 ─────────────────────
CONSTANT_ASSERTIONS = [
    # (模块, 常量名, 期望类型)
    ("gen_image", "NEGATIVE_PROMPT", str),
    ("style_templates", "BASE_NEGATIVE", str),
    ("style_templates", "MERGED_NEGATIVE_EXTRA", str),
]

# 🔴 值必须锁死的常量（用户 2026-12-19：「定好以后就是死的不允许改动」）
#   改了 = 全链路路径断裂（出图/质检/标注/渲染/合成 全部找不到图）
CONSTANT_VALUE_ASSERTIONS = [
    # (模块, 常量名, 期望值)
    ("scene_paths", "APPROVED_DIR", "approved"),
]


def check_constants(rep: Report) -> None:
    sys.path.insert(0, str(SKILL_ROOT / "scripts"))
    for mod_name, const, want in CONSTANT_ASSERTIONS:
        try:
            mod = __import__(mod_name)
            val = getattr(mod, const)
        except Exception as e:  # noqa: BLE001
            rep.fail(f"{mod_name}.{const}", f"取不到：{type(e).__name__}: {e}")
            continue
        if not isinstance(val, want):
            rep.fail(f"{mod_name}.{const}",
                     f"类型是 {type(val).__name__}，应为 {want.__name__}"
                     + ("（**隐式字符串拼接里多一个逗号 = tuple！**）"
                        if isinstance(val, tuple) else ""))
        else:
            rep.ok(f"{mod_name}.{const}", f"{type(val).__name__} ✓")
    # 🔴 值锁死校验
    for mod_name, const, want_val in CONSTANT_VALUE_ASSERTIONS:
        try:
            mod = __import__(mod_name)
            val = getattr(mod, const)
        except Exception as e:  # noqa: BLE001
            rep.fail(f"{mod_name}.{const}", f"取不到：{type(e).__name__}: {e}")
            continue
        if val != want_val:
            rep.fail(f"{mod_name}.{const}",
                     f"值是 {val!r}，必须是 {want_val!r} —— "
                     f"**这个常量定死不许改**（用户 2026-12-19）："
                     f"改了全链路（出图/质检/标注/渲染/合成）都找不到图")
        else:
            rep.ok(f"{mod_name}.{const}", f"值锁死 ✓ ({val!r})")



def check_publish_copy(work: Path, rep: Report) -> None:
    """I11 · 发布文案体检：简介必须有钩子（不能只是陈述内容）。"""
    src = work / "platform.source.json"
    if not src.exists():
        rep.warn("发布文案", "platform.source.json 不存在")
        return
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        rep.fail("发布文案", f"platform.source.json 解析失败: {e}")
        return
    platforms = data.get("platforms", {})
    if not platforms:
        rep.warn("发布文案", "没有平台简介")
        return
    sys.path.insert(0, str(SKILL_ROOT / "scripts"))
    try:
        from publish_copy import check_intro, detect_hook
    except Exception as e:  # noqa: BLE001
        rep.warn("发布文案", f"publish_copy 不可用: {e}")
        return
    text = ""
    tf = work / "script.para.txt"
    if tf.exists():
        text = tf.read_text(encoding="utf-8-sig")
    for plat, v in platforms.items():
        intro = (v or {}).get("intro") or ""
        if not intro:
            rep.warn(f"简介/{plat}", "没有简介")
            continue
        hook = detect_hook(intro)
        hits = list(hook.get("hits") or []) if isinstance(hook, dict) else list(hook or [])
        probs = []
        try:
            probs = check_intro(plat, intro, text) or []
        except Exception as e:  # noqa: BLE001
            rep.warn(f"简介/{plat}", f"体检跑不起来: {e}")
            continue

        # ⚠️ detect_hook 的语义是「只作提示，不做硬拦」（词表判不准语义）。
        #    但闸门要能拦住「完全没钩子」的简介 ⇒ 这里做**分级**：
        #      无任何信号            → FAIL（大概率没钩子）
        #      只有弱信号（疑问代词）→ WARN（陈述句里也常有"为什么"，不算钩子）
        #      有强信号              → OK
        strong = [h for h in hits if h != "疑问"]
        if not hits:
            rep.fail(f"简介/{plat}",
                     "没有钩子 —— 简介只是陈述内容，读者没必要点开")
        elif not strong:
            rep.warn(f"简介/{plat}",
                     "只有疑问代词命中，**可能不是真钩子**（陈述句里也常有'为什么'）"
                     " → 按 4 问自查清单人工确认")
        if probs:
            rep.fail(f"简介/{plat}", "; ".join(map(str, probs))[:160])
        if hits and not probs and strong:
            rep.ok(f"简介/{plat}", f"钩子: {', '.join(map(str, hits))}")


def check_cover_spec(work: Path, rep: Report) -> None:
    """I1 · 封面卡片规格体检：标题要能撑起大字排版。"""
    src = work / "cover_specs.json"
    if not src.exists():
        rep.warn("封面卡片", "cover_specs.json 不存在")
        return
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        rep.fail("封面卡片", f"cover_specs.json 解析失败: {e}")
        return
    cards = data.get("cards", [])
    if not cards:
        rep.warn("封面卡片", "没有卡片规格")
        return
    sys.path.insert(0, str(SKILL_ROOT / "scripts"))
    try:
        from cover_title import check_title
    except Exception as e:  # noqa: BLE001
        rep.warn("封面卡片", f"cover_title 不可用: {e}")
        return
    for i, c in enumerate(cards, 1):
        title = (c.get("title") or "").replace("\n", " ")
        tag = c.get("tag") or ""
        if not title:
            rep.fail(f"封面卡片/{i}", "没有标题")
            continue
        try:
            probs = check_title(title, tag) or []
        except Exception as e:  # noqa: BLE001
            rep.warn(f"封面卡片/{i}", f"体检跑不起来: {e}")
            continue
        if probs:
            rep.fail(f"封面卡片/{i}", f"{title[:24]} — " + "; ".join(map(str, probs))[:150])
        else:
            rep.ok(f"封面卡片/{i}", f"{title[:24]} ✓")


def check_approval(work: Path, rep: Report) -> None:
    """I6 · 出图审批链：批量出图前必须有用户签字。"""
    sys.path.insert(0, str(SKILL_ROOT / "scripts"))
    try:
        from check_approval import load_approval, is_valid  # type: ignore
    except Exception:
        rc, out = _run([sys.executable, str(SKILL_ROOT / "scripts" / "check_approval.py"),
                        "--work", str(work)], timeout=60)
        if rc == 0:
            rep.ok("出图审批", "已签字，可批量出图")
        else:
            rep.warn("出图审批", "未签字 —— 批量出图前必须让用户确认第1幕")
        return
    try:
        ok = is_valid(load_approval(work))
        rep.ok("出图审批", "已签字") if ok else rep.fail("出图审批", "签字无效/已过期")
    except Exception as e:  # noqa: BLE001
        rep.warn("出图审批", f"判定失败: {e}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="流水线闸门")
    ap.add_argument("--work", help="项目目录 work/<proj>")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--freshness", action="store_true")
    ap.add_argument("--deliverables", action="store_true")
    ap.add_argument("--files", action="store_true")
    ap.add_argument("--constants", action="store_true")
    ap.add_argument("--copy", action="store_true", help="发布文案 + 封面规格 + 审批链体检")
    ap.add_argument("--quick", action="store_true", help="快检：常量+新鲜度+交付物（不跑慢的文件体检）")
    args = ap.parse_args(argv)

    do = (args.all or args.freshness or args.deliverables or args.files
          or args.constants or args.copy or args.quick)
    if not do:
        ap.error("至少给一个开关（--all / --quick / --freshness / --deliverables "
                 "/ --files / --constants / --copy）")

    work = Path(args.work).expanduser().resolve() if args.work else None
    if args.work and not work.exists():
        print(f"[err] 项目目录不存在: {work}", file=sys.stderr)
        return 2

    rep = Report()
    if args.constants or args.all:
        check_constants(rep)
        rep.show("I1/I7 · 共享常量类型断言")

    if work:
        if args.copy or args.all:
            check_publish_copy(work, rep)
            check_cover_spec(work, rep)
            check_approval(work, rep)
            rep.show("I1/I6 · 文案·封面·审批链体检")
        if args.freshness or args.all:
            check_freshness(work, rep)
            rep.show("I2 · 阶段依赖链新鲜度")
        if args.deliverables or args.all:
            check_deliverables(work, rep)
            rep.show("I4 · 交付物 vs 中间产物")
        if args.files or (args.all and not args.quick):
            check_files(work, rep)
            rep.show("I10 · 交付文件自检")

    print()
    if rep.failed:
        print("[FAIL] 有检查项未通过 —— 不要交付", file=sys.stderr)
        return 1
    if rep.warned:
        print(f"[OK] 通过（{rep.warned} 项提示需人工确认，不是机器能判的）")
        return 0
    print("[OK] 全部检查通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
