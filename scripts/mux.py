#!/usr/bin/env python3
"""
whiteboard-video — 音视频合成

把「白板动画视频（无声）」+「人声音频」合成一条最终短视频。

时序规则（重要）：
  · 成片时长 = 音频时长（人声是主角，画面是配角）
  · 画面比音频长 → 裁掉尾巴；比音频短 → 补最后一帧
  · 音频开头留 0.15s 静音，避免第一个字被切掉

优先用系统 ffmpeg（快、体积小）；没有 ffmpeg 就用 PyAV 兜底。

用法：
  python scripts/mux.py --video board.mp4 --audio voice.mp3 --out final.mp4
  python scripts/mux.py --video board.mp4 --audio voice.mp3 --out final.mp4 \
      --bgm bgm.mp3 --bgm-volume 0.15
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


# ── ffmpeg 查找顺序 ──
#   1. PATH（shutil.which）—— Linux/macOS 装系统包即可
#   2. 环境变量 WHITEBOARD_FFMPEG_DIR（指向 ffmpeg 所在目录）
#   3. 本 skill 目录内的 vendor/ffmpeg/windows/bin/（Windows 便携版放这儿）
# ⚠️ 不依赖任何外部项目：把便携版放进本 skill 的 vendor/ 就能跑。
SKILL_ROOT = Path(__file__).resolve().parent.parent


def _ffmpeg_candidates(name: str) -> list[Path]:
    out: list[Path] = []
    env_dir = os.environ.get("WHITEBOARD_FFMPEG_DIR", "").strip()
    if env_dir:
        out.append(Path(env_dir).expanduser() / f"{name}.exe")
        out.append(Path(env_dir).expanduser() / name)
    out.append(SKILL_ROOT / "vendor" / "ffmpeg" / "windows" / "bin" / f"{name}.exe")
    return out


def find_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    for cand in _ffmpeg_candidates("ffmpeg"):
        if cand.exists():
            return str(cand)
    return None


def find_ffprobe() -> str | None:
    exe = shutil.which("ffprobe")
    if exe:
        return exe
    for cand in _ffmpeg_candidates("ffprobe"):
        if cand.exists():
            return str(cand)
    return None


def probe_duration(path: Path) -> float:
    ffprobe = find_ffprobe()
    if ffprobe:
        res = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True,
        )
        try:
            v = float(res.stdout.strip())
            if v > 0:
                return v
        except ValueError:
            pass
    import av
    with av.open(str(path)) as cont:
        if cont.duration:
            return cont.duration / 1_000_000.0
    raise RuntimeError(f"测不出时长: {path}")


def mux_with_ffmpeg(
    ffmpeg: str, video: Path, audio: Path, out: Path,
    bgm: Path | None = None, bgm_volume: float = 0.15,
    audio_delay_ms: int = 150,
) -> bool:
    """
    用 ffmpeg 合成。失败返回 False。

    ⚠️ 关键：成片时长必须**精确等于音频时长**。
    之前用 -shortest 只能裁掉「最后那一路」超出的部分，前面几路超长
    不会被裁——实测 4 幕里有一幕视频比音频长 1.2s，累积后成片
    15.73s vs 音频 15.20s，末尾会多出黑屏/静止画面。

    做法：显式用 -t <音频时长> 限制输出长度。
    """
    cmd = [ffmpeg, "-y", "-loglevel", "error",
           "-i", str(video), "-i", str(audio)]
    if bgm:
        cmd += ["-i", str(bgm)]

    # 滤镜：音频延迟对齐；可选混入 BGM
    if bgm:
        filt = (f"[1:a]adelay={audio_delay_ms}|{audio_delay_ms}[a1];"
                f"[2:a]volume={bgm_volume}[bg];"
                f"[a1][bg]amix=inputs=2:duration=first:dropout_transition=0[aout]")
    else:
        filt = f"[1:a]adelay={audio_delay_ms}|{audio_delay_ms}[aout]"

    # 目标时长 = 音频时长 + 延迟
    target = _probe_dur(ffmpeg, audio) + audio_delay_ms / 1000.0

    cmd += [
        "-filter_complex", filt,
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-t", f"{target:.3f}", str(out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and out.exists() and out.stat().st_size > 0:
        return True
    print(f"  [warn] ffmpeg 合成失败: {res.stderr.strip()[:400]}")
    return False


def _probe_dur(ffmpeg: str, path: Path) -> float:
    """用 ffprobe（ffmpeg 同目录）量时长，失败返回 0。"""
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        cand = Path(ffmpeg).with_name("ffprobe.exe" if ffmpeg.endswith(".exe")
                                       else "ffprobe")
        ffprobe = str(cand) if cand.exists() else None
    if ffprobe is None:
        return 0.0
    res = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(res.stdout.strip())
    except ValueError:
        return 0.0


def mux_with_pyav(video: Path, audio: Path, out: Path) -> bool:
    """PyAV 兜底：解码视频帧 + 音频帧，重新编码成 mp4。"""
    try:
        import av
    except ImportError:
        return False

    vcont = av.open(str(video))
    acont = av.open(str(audio))
    vs = vcont.streams.video[0]
    rate = vs.average_rate or 30
    w = vs.codec_context.width
    h = vs.codec_context.height

    outc = av.open(str(out), mode="w")
    ovs = outc.add_stream("h264", rate=rate)
    ovs.width, ovs.height = w, h
    ovs.pix_fmt = "yuv420p"
    ovs.options = {"crf": "23", "preset": "medium"}

    # 音频重采样成 AAC 需要的格式
    oas = outc.add_stream("aac", rate=44100)
    oas.bit_rate = 128000

    try:
        resampler = av.audio.resampler.AudioResampler(format="s16", layout="stereo",
                                                     rate=44100)
        audio_chunks = []
        for frame in acont.decode(audio=0):
            for rf in resampler.resample(frame):
                audio_chunks.append(rf)
        for rf in resampler.resample(None):
            audio_chunks.append(rf)

        # 视频帧
        vframes = []
        for frame in vcont.decode(video=0):
            vframes.append(frame.to_ndarray(format="bgr24"))

        n_v = len(vframes)
        n_a = len(audio_chunks)
        if n_v == 0:
            return False

        # 对齐：以视频帧数为基准，音频不足就补静音
        import numpy as np
        for i in range(n_v):
            af = vframes[i]
            of = av.VideoFrame.from_ndarray(af, format="bgr24")
            of.pts = i
            for pkt in ovs.encode(of):
                outc.mux(pkt)

        for i, af in enumerate(audio_chunks):
            for pkt in oas.encode(af):
                outc.mux(pkt)
        for pkt in oas.encode(None):
            outc.mux(pkt)
        for pkt in ovs.encode(None):
            outc.mux(pkt)
    finally:
        outc.close()
        vcont.close()
        acont.close()
    return out.exists() and out.stat().st_size > 0


def mux(
    video: Path, audio: Path, out: Path,
    bgm: Path | None = None, bgm_volume: float = 0.15,
    audio_delay_ms: int = 150,
) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_ffmpeg()
    if ffmpeg and mux_with_ffmpeg(ffmpeg, video, audio, out, bgm, bgm_volume,
                                   audio_delay_ms):
        return out
    if mux_with_pyav(video, audio, out):
        return out
    raise RuntimeError("合成失败：ffmpeg 不可用且 PyAV 兜底失败")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="白板视频 + 人声 合成成片")
    p.add_argument("--video", required=True, help="白板动画视频（无声）")
    p.add_argument("--audio", required=True, help="人声音频")
    p.add_argument("--out", required=True, help="输出成片")
    p.add_argument("--bgm", help="可选背景音乐")
    p.add_argument("--bgm-volume", type=float, default=0.15)
    p.add_argument("--audio-delay-ms", type=int, default=150)
    args = p.parse_args(argv)

    video, audio, out = Path(args.video), Path(args.audio), Path(args.out)
    for pth, label in ((video, "视频"), (audio, "音频")):
        if not pth.exists():
            print(f"[err] {label}不存在: {pth}", file=sys.stderr)
            return 1

    vdur = probe_duration(video)
    adur = probe_duration(audio)
    print(f"  视频 {vdur:.2f}s / 音频 {adur:.2f}s")

    bgm = Path(args.bgm) if args.bgm else None
    if bgm and not bgm.exists():
        print(f"[err] BGM 不存在: {bgm}", file=sys.stderr)
        return 1

    try:
        final = mux(video, audio, out, bgm, args.bgm_volume, args.audio_delay_ms)
    except RuntimeError as e:
        print(f"[err] {e}", file=sys.stderr)
        return 1

    print(f"[ok] {final}")
    print(f"OUTPUT={final.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
