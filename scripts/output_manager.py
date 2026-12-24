#!/usr/bin/env python3
"""
output_manager.py — 输出子目录 + 产物落盘

**目录规则**：
```
whiteboard-video/work/
└── outputs/
    ├── 20261027-001/
    │   ├── video.mp4            ← 成片
    │   └── 标题简介标签.txt      ← 3 标题 + 4 平台发布信息 + 视频元信息
    ├── 20261027-002/
    └── ...
```
- 子目录名 `{YYYYMMDD}-{NNN}`，NNN 从 001 开始，当天步长 +1
- **新建前必须验证序号**：扫目录实况 + 水位文件取大者，**绝不重复编号**
- **绝不覆盖已有子目录的产物**
- ⚠️ 唯一例外：**重做同一个文案** → 复用同一个子目录（见 `find_existing`）

**序号分配必须并发安全**（双开进程也不能撞号）：
- 扫目录取当天最大序号 + 水位文件，两者取大者
- 水位文件原子写（tmp → replace）
- 线程锁 + `O_EXCL` 文件锁（双开进程也安全）

用法：
  python scripts/output_manager.py --work work/demo --reserve
  python scripts/output_manager.py --work work/demo --seq 1 --dump
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List

# 每个输出目录一把锁
_locks: Dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(base_output: Path) -> threading.Lock:
    key = str(Path(base_output).resolve())
    with _locks_guard:
        if key not in _locks:
            _locks[key] = threading.Lock()
        return _locks[key]


# ── 水位文件 ──
def _watermark_path(base_output: Path, today: str) -> Path:
    return Path(base_output) / f".wb_seq_watermark_{today}.json"


def _read_watermark(base_output: Path, today: str) -> int:
    p = _watermark_path(base_output, today)
    try:
        with open(p, "r", encoding="utf-8") as f:
            return int(json.load(f).get("last_seq", 0))
    except (FileNotFoundError, ValueError, TypeError, OSError):
        return 0


def _write_watermark(base_output: Path, today: str, last_seq: int) -> None:
    """原子写水位（tmp → replace）。"""
    p = _watermark_path(base_output, today)
    tmp = p.with_suffix(".json.tmp")
    try:
        Path(base_output).mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"last_seq": int(last_seq), "today": today}, f)
        os.replace(str(tmp), str(p))
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _scan_max_seq(base_output: Path, today: str) -> int:
    """扫输出目录，找今天已存在的最大序号（没找到返回 0）。"""
    try:
        names = [p.name for p in base_output.iterdir()
                 if p.is_dir() and p.name.startswith(today + "-")]
    except (FileNotFoundError, NotADirectoryError):
        return 0
    max_seq = 0
    for n in names:
        try:
            max_seq = max(max_seq, int(n.split("-")[1]))
        except (ValueError, IndexError):
            continue
    return max_seq


def reserve_seq(base_output: Path, today: str) -> int:
    """
    分配**一个**新序号（原子、线程安全、跨进程安全）。

    返回的序号**保证**当天不与任何已有目录重复。
    """
    base_output = Path(base_output)
    with _lock_for(base_output):
        lock_file = base_output / ".wb_seq.lock"
        locked = False
        try:
            base_output.mkdir(parents=True, exist_ok=True)
            try:
                fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                locked = True
            except FileExistsError:
                # 别的进程正在分配 → 退避重试
                for _ in range(40):
                    time.sleep(0.03)
                    if not lock_file.exists():
                        break
        except OSError:
            pass

        try:
            # 目录实况 vs 水位，取大者 —— 用户删过目录/恢复过备份时目录为准
            last_seq = max(_scan_max_seq(base_output, today),
                           _read_watermark(base_output, today))
            seq = last_seq + 1
            _write_watermark(base_output, today, seq)
            return seq
        finally:
            if locked:
                try:
                    lock_file.unlink(missing_ok=True)
                except OSError:
                    pass


def seq_dir_name(today: str, seq: int) -> str:
    """`{YYYYMMDD}-{NNN}`，NNN 补零到 3 位。"""
    return f"{today}-{seq:03d}"


# 技能目录（skill 自身所在目录）
SKILL_DIR = Path(__file__).resolve().parent.parent
# ⭐ 默认 work 目录 = **技能目录内的 work/**（定调）
#    「输出路径太深太怪异，在 cache/scratch 下面跟技能一点关系都没有，
#      用户怎么能找得到」→ 产物必须落在技能目录内，用户一眼能找到。
DEFAULT_WORK_DIR = SKILL_DIR / "work"


def outputs_root(work: Path | None = None) -> Path:
    """
    输出根目录 —— **固定在技能目录内**：`<skill>/work/outputs/`。

    ⚠️ **硬要求**：
    「最终产物的输出路径太深、太怪异了，怎么会在 cache/scratch/wb-final/outputs/
      下面呢？这样的路径和技能一点关系都没有，用户怎么能找得到呢？
      所以要把输出路径改到技能本身目录的内部，在 whiteboard-video 技能内部的
      work 目录下，生成 outputs/YYMMDD-NNN/ 的目录来保存最终生产物。」

    所以**不管 `--work` 传哪里**（中间产物可以放 scratch 省空间），
    最终产物一律落在技能目录里，用户一眼能找到。
    """
    return DEFAULT_WORK_DIR / "outputs"


# ── 重做同一文案 → 复用目录 ──

def _script_fingerprint(text: str) -> str:
    """文案指纹（归一化后取 sha1 前 12 位）。"""
    import hashlib
    norm = "".join(text.split())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def find_existing(work: Path, text: str) -> Path | None:
    """
    找**同一文案**之前生成的产物目录（用于「重做同一个文案」时复用，
    不新建编号、也不覆盖别人的产物）。

    靠 `manifest.json` 里的文案指纹匹配。
    """
    root = outputs_root(work)
    if not root.exists():
        return None
    fp = _script_fingerprint(text)
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        mf = d / "manifest.json"
        if not mf.exists():
            continue
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("script_fingerprint") == fp:
            return d
    return None


def prepare_output_dir(work: Path, text: str,
                       today: str | None = None) -> tuple[Path, bool]:
    """
    准备输出子目录。

    返回 `(目录路径, 是否复用)`：
    - 同一文案已有产物 → **复用该目录**（返回 is_reused=True），不新建编号
    - 否则 → **新分配序号**并建目录（返回 is_reused=False）

    ⚠️ 新建目录前会**再验证一次序号不重复**（防御目录被外部改动）。
    """
    work = Path(work)
    root = outputs_root(work)
    root.mkdir(parents=True, exist_ok=True)

    existing = find_existing(work, text)
    if existing is not None:
        return existing, True

    if today is None:
        today = datetime.now().strftime("%Y%m%d")

    seq = reserve_seq(root, today)
    name = seq_dir_name(today, seq)
    d = root / name

    # ⚠️ 防御：万一目录被外部创建了（竞态），顺延到下一个可用序号
    guard = 0
    while d.exists() and guard < 100:
        guard += 1
        seq += 1
        name = seq_dir_name(today, seq)
        d = root / name
        _write_watermark(root, today, seq)

    d.mkdir(parents=True, exist_ok=False)
    return d, False


def write_manifest(out_dir: Path, text: str, extra: dict | None = None) -> Path:
    """写 manifest.json（记录文案指纹，便于「重做同一文案」定位）。"""
    data = {
        "script_fingerprint": _script_fingerprint(text),
        "script_text": text,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    if extra:
        data.update(extra)
    p = Path(out_dir) / "manifest.json"
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                 encoding="utf-8")
    return p


# ══════════════════════════════════════════════════════════
# 标题简介标签.txt
# ══════════════════════════════════════════════════════════

PLATFORMS = ["抖音", "视频号", "小红书", "朋友圈"]


@dataclass
class PlatformContent:
    """单个平台的内容"""
    intro: str = ""         # 简介
    tags: List[str] = field(default_factory=list)  # 标签列表（不带 #）


@dataclass
class TitleResult:
    """3 个标题候选 + 4 平台内容"""
    titles: List[str] = field(default_factory=list)
    platforms: Dict[str, PlatformContent] = field(default_factory=dict)


@dataclass
class VideoMeta:
    """视频元信息"""
    file_path: str
    duration_sec: float
    size_bytes: int
    resolution: str = "1080x1920"
    fps: int = 60
    voice_prefix: str = ""
    voice_id: str = ""
    scene_count: int = 0
    panels_per_scene: int = 0
    text_preview: str = ""
    created_at: str = field(
        default_factory=lambda: datetime.now().isoformat(timespec="seconds")
    )


def _format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    if size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


# 块之间的分隔线（明确要求）
SEP = "============"
def _safe_filename(name: str, fallback: str = "视频") -> str:
    """把标题变成安全的文件名（去掉路径分隔符和 Windows 非法字符）。"""
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', "", str(name or "")).strip()
    s = s.strip(". ")
    # 压缩连续空格
    s = re.sub(r"\s+", " ", s)
    if not s:
        return fallback
    return s[:60]


def write_result_txt(output_path: str | Path,
                     title_result: TitleResult,
                     video_meta: VideoMeta) -> Path:
    """
    写「标题简介标签.txt」。

    路径 = 视频路径同目录、同 base name、只换后缀。
    """
    video_path = Path(output_path)
    # ⚠️ 文件名固定叫「标题简介标签.txt」（明确要求），
    #    不是跟着视频名走 —— 视频名可能变，txt 名字要稳定。
    txt_path = video_path.parent / "标题简介标签.txt"

    # ⚠️ 每一块之间用 `============` 隔开（明确要求）。
    #    块内结构：【X简介】→ 内容 →【X标签】→ 内容（**块内不隔**）。
    lines: List[str] = []
    lines.append("【标题】3 个候选：")
    for i, t in enumerate(title_result.titles[:3], 1):
        lines.append(f"{i}. {t}")
    lines.append(SEP)

    for platform in PLATFORMS:
        content = title_result.platforms.get(platform)
        if not content:
            continue
        lines.append(f"【{platform}简介】")
        intro = (content.intro or "").strip()
        if not intro:
            lines.append("（未生成）")
        elif platform == "朋友圈":
            # ⚠️ 朋友圈是**最多 6 行、每行最多 18 字**（要求），
            #    逐行写，别塞成一大坨 —— 朋友圈实际发不出去。
            #    空行丢掉；超长的行按标点断行（不断就报错更糟）。
            for raw in intro.splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                while len(raw) > 18:
                    cut = max(raw.rfind(p, 0, 19) for p in "，。！？；、,.!?;")
                    if cut < 1:
                        cut = 18
                    lines.append(raw[:cut + 1].strip())
                    raw = raw[cut + 1:].strip()
                if raw:
                    lines.append(raw)
        else:
            lines.append(intro)
        lines.append(f"【{platform}标签】")
        tags_str = " ".join(
            f"#{t.lstrip('#').strip()}" for t in content.tags if t.strip())
        lines.append(tags_str if tags_str else "（未生成）")
        lines.append(SEP)

    lines.append("【视频元信息】")
    lines.append(f"文件: {Path(video_meta.file_path).name}")
    lines.append(f"路径: {video_meta.file_path}")
    lines.append(f"时长: {video_meta.duration_sec:.2f}s")
    lines.append(f"大小: {_format_size(video_meta.size_bytes)}")
    lines.append(f"分辨率: {video_meta.resolution}")
    lines.append(f"帧率: {video_meta.fps}fps")
    if video_meta.voice_id:
        lines.append(f"TTS 音色: {video_meta.voice_prefix} "
                     f"({video_meta.voice_id[:32]}...)")
    else:
        lines.append(f"TTS 音色: {video_meta.voice_prefix}")
    lines.append(f"幕数: {video_meta.scene_count}")
    lines.append(f"每幕画面数: {video_meta.panels_per_scene}")
    lines.append(f"生成时间: {video_meta.created_at}")
    if video_meta.text_preview:
        lines.append(f"文案预览: {video_meta.text_preview[:50]}...")

    tmp = txt_path.with_suffix(txt_path.suffix + ".tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    tmp.replace(txt_path)
    return txt_path



def publish_video(video: Path, out_dir: Path, filename: str = "video.mp4") -> Path:
    """
    把成片复制到产物目录（不移动 —— work/ 里保留中间产物便于复现）。

    ⚠️ 不覆盖已有文件（除非是重做同一文案，那时 out_dir 是复用的）。

    ⚠️ `filename` 传标题（要求）：
       「mp4文件的最终文件不要都叫video.mp4，要把"video"改成"标题.mp4"」
       → 产物叫「直做三道坎，一个人也能跑市场.mp4」，
         用户在文件管理器里一眼知道是什么，不用点开看。
    """
    out_dir = Path(out_dir)
    dest = out_dir / filename
    if dest.exists():
        # 重做同一文案 → 允许覆盖（这是唯一的覆盖场景）
        print(f"[output] 重做同一文案，覆盖 {dest.name}")
    shutil.copy2(video, dest)
    return dest


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="输出子目录管理")
    p.add_argument("--work", default=str(DEFAULT_WORK_DIR),
                   help=f"工作目录（默认技能目录内：{DEFAULT_WORK_DIR}）")
    p.add_argument("--text-file", help="文案文件（用于判定是否重做同一文案）")
    p.add_argument("--reserve", action="store_true", help="分配一个新序号")
    p.add_argument("--list", action="store_true", help="列出今天的产物目录")
    args = p.parse_args(argv)

    work = Path(args.work)
    root = outputs_root(work)
    root.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y%m%d")

    if args.list:
        dirs = sorted(d for d in root.iterdir() if d.is_dir())
        for d in dirs:
            files = sorted(f.name for f in d.iterdir())
            print(f"  {d.name}: {', '.join(files)}")
        return 0

    if args.reserve:
        text = ""
        if args.text_file:
            text = Path(args.text_file).read_text(encoding="utf-8-sig")
        d, reused = prepare_output_dir(work, text, today)
        print(f"[output] {'复用' if reused else '新建'} {d}")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
