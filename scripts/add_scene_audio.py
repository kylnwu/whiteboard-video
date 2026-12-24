#!/usr/bin/env python3
"""给分幕视频补上对应配音（逐幕音轨）。

为什么需要：渲染器只出画面，音频是 mux 第二步才合的 —— 所以
`video/scene-NN-whiteboard.mp4` 和 `video/video-all.mp4` **本来就没声音**。
用户逐幕审片时想听声音，就用这个脚本补。

原理（细节见 references/tts-continuity-and-alignment.md §八）：
- 音频取 `full.mp3` 的 [start, end]（alignment.json 的幕边界）
- **长度精确等于该幕视频时长** —— 不要把 mux 的全局 0.15s 延迟算进每幕，
  否则每幕多 0.15s，17 幕累计多 2.55s，边界全错
- 视频流 `-c:v copy`，不重编码

用法：
    python scripts/add_scene_audio.py --work work/<proj>
    python scripts/add_scene_audio.py --work work/<proj> --check-only

⚠️ 补完之后 **mux 必须重跑**（`wb.py mux`）：
   分幕带音轨时 concat 若不只取视频轨，成片会出双音轨。
   wb.py 的 _concat_video() 已固定带 `-map 0:v:0 -an`。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

VOICE_MEAN_LO_DB = -35.0
VOICE_MEAN_HI_DB = -12.0
DUR_TOLERANCE_SEC = 0.05


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("找不到 ffmpeg")
    return exe


def _probe(path: Path) -> dict:
    """返回 {'duration': float, 'streams': [codec_type,...]}"""
    r = subprocess.run(
        ["ffprobe", "-v", "error",
         "-show_entries", "format=duration",
         "-show_entries", "stream=codec_type",
         "-of", "json", str(path)],
        capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe 失败 {path}: {r.stderr[:200]}")
    data = json.loads(r.stdout)
    dur = float(data.get("format", {}).get("duration") or 0.0)
    streams = [s.get("codec_type") for s in data.get("streams", [])]
    return {"duration": dur, "streams": streams}


def _mean_volume_db(path: Path) -> float | None:
    r = subprocess.run(
        [_ffmpeg(), "-hide_banner", "-i", str(path),
         "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True)
    for line in r.stderr.splitlines():
        if "mean_volume:" in line:
            try:
                return float(line.split("mean_volume:")[1].split("dB")[0].strip())
            except (IndexError, ValueError):
                return None
    return None


def add_audio(work: Path, dry_run: bool = False) -> int:
    vdir = work / "video"
    audio = work / "audio" / "full.mp3"
    al_file = work / "alignment.json"

    if not audio.exists():
        print(f"❌ 找不到整篇配音 {audio}", file=sys.stderr)
        return 2
    if not al_file.exists():
        print(f"❌ 找不到对齐文件 {al_file}", file=sys.stderr)
        return 2

    scenes = json.loads(al_file.read_text(encoding="utf-8")).get("scenes", [])
    if not scenes:
        print("❌ alignment.json 里没有 scenes", file=sys.stderr)
        return 2

    added, skipped, failed = 0, [], []
    for sc in scenes:
        n = sc["sceneIndex"]
        start, end = float(sc["start"]), float(sc["end"])
        dur = end - start
        src = vdir / f"scene-{n:02d}-whiteboard.mp4"
        if not src.exists():
            failed.append((n, "分幕视频不存在"))
            continue
        if "audio" in _probe(src)["streams"]:
            skipped.append(n)
            continue
        if dry_run:
            added += 1
            continue
        tmp = vdir / f"_tmp_audio_{n:02d}.mp4"
        cmd = [_ffmpeg(), "-y", "-loglevel", "error",
               "-i", str(src),
               "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(audio),
               "-map", "0:v:0", "-map", "1:a:0",
               "-c:v", "copy",
               "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "1",
               "-movflags", "+faststart", str(tmp)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not tmp.exists():
            failed.append((n, r.stderr[:150]))
            continue
        shutil.move(str(tmp), str(src))
        added += 1

    print(f"[add_audio] 新增 {added} 幕，跳过(已有音轨) {len(skipped)} 幕，失败 {len(failed)} 幕")
    if failed:
        for n, msg in failed:
            print(f"  ❌ 幕{n}: {msg}", file=sys.stderr)
    if dry_run:
        return 0
    return 1 if failed else 0


def check(work: Path) -> int:
    vdir = work / "video"
    al_file = work / "alignment.json"
    scenes = json.loads(al_file.read_text(encoding="utf-8")).get("scenes", [])
    bad = []
    print(f"{'幕':>3}  {'音轨':<4} {'容器时长':>9} {'对齐时长':>9} {'音量mean':>10}")
    for sc in scenes:
        n = sc["sceneIndex"]
        f = vdir / f"scene-{n:02d}-whiteboard.mp4"
        if not f.exists():
            print(f"{n:>3}  ❌文件缺失")
            bad.append((n, "文件缺失"))
            continue
        info = _probe(f)
        has_audio = "audio" in info["streams"]
        mv = _mean_volume_db(f)
        exp = float(sc["durationSec"])
        dur_ok = abs(info["duration"] - exp) <= DUR_TOLERANCE_SEC
        vol_ok = mv is not None and VOICE_MEAN_LO_DB <= mv <= VOICE_MEAN_HI_DB
        flag = "✅" if (has_audio and dur_ok and vol_ok) else "❌"
        print(f"{n:>3}  {'有' if has_audio else '无':<4} "
              f"{info['duration']:>9.2f} {exp:>9.2f} "
              f"{(f'{mv:.1f}dB' if mv is not None else 'n/a'):>10}  {flag}")
        if not (has_audio and dur_ok and vol_ok):
            bad.append((n, f"音轨={has_audio} 时长差={info['duration']-exp:+.2f}s 音量={mv}"))
    print()
    if bad:
        print(f"[FAIL] {len(bad)}/{len(scenes)} 幕不达标：", file=sys.stderr)
        for n, msg in bad:
            print(f"       幕{n}: {msg}", file=sys.stderr)
        return 1
    print(f"[OK] {len(scenes)} 幕全部达标（音轨在 + 时长对齐 + 音量正常）")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="给分幕视频补配音 / 验收")
    ap.add_argument("--work", required=True, help="work/<proj> 目录")
    ap.add_argument("--check-only", action="store_true", help="只验收不修改")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    work = Path(args.work)
    if args.check_only:
        return check(work)
    rc = add_audio(work, dry_run=args.dry_run)
    if rc:
        return rc
    return check(work)


if __name__ == "__main__":
    raise SystemExit(main())
