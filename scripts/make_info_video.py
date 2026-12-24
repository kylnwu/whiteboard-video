#!/usr/bin/env python3
"""
信息图卡片 → 竖版短视频（样片验证版）

⚠️ 为什么不能直接用 whiteboard-video 的墨迹 mask 渲染器：
   那条路线把图片当「墨迹」逐笔画出 —— 信息图是色块 + 文字，
   色块会被判成「实心墨块」(check_ink_render.py)、
   文字会被当成笔画乱画。这条路线是给线稿/素描/水彩设计的。

本脚本走**信息图专用路线**：
    静态卡片 → Ken Burns 缓慢推拉（让静态图有呼吸感）
            → 底部字幕条（Noto Sans CJK Black）
            → xfade 转场
            → 配音（cosyvoice，tts.py）

用法：
    python make_info_video.py --work $W --cards a.png,b.png --texts t1.txt,t2.txt --out out.mp4
"""
from __future__ import annotations

import argparse
import math
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import cjk_font  # noqa: E402


def sh(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f"[err] {' '.join(cmd[:3])} ...\n{r.stderr[-1500:]}", file=sys.stderr)
        raise SystemExit(r.returncode)


def tts(text: str, out: Path, voice: str | None = None) -> float:
    """合成配音，返回时长（秒）。"""
    cmd = [sys.executable, str(SCRIPTS / "tts.py"), "--text", text, "--out", str(out)]
    if voice:
        cmd += ["--voice-id", voice]
    sh(cmd)
    d = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(out)],
        capture_output=True, text=True)
    return float(d.stdout.strip())


def ken_burns(img: Path, out: Path, dur: float, w: int = 1080, h: int = 1920,
              fps: int = 30, zoom: float = 1.10, drift: str = "in") -> None:
    """
    缓慢推拉（Ken Burns）。

    ⚠️ 用 `zoompan` 的 d=1 + 逐帧 z 表达式（不是 d=总帧数）：
    d=总帧数时 zoompan 只处理第一帧再拉伸 → 画面会卡住不动。
    """
    n = max(1, int(dur * fps))
    # z 从 1.0 线性升到 zoom（in）或降到 1.0（out）
    z_expr = (f"min(1+({zoom}-1)*on/{n},{zoom})" if drift == "in"
              else f"max({zoom}-({zoom}-1)*on/{n},1)")
    # x/y 在缩放后的画面里慢慢平移（幅度小，避免晃）
    x_expr = f"(iw-iw/zoom)/2 + (on/{n})*(iw-iw/zoom)*0.5"
    y_expr = f"(ih-ih/zoom)/2"
    # ⚠️ 卡片原生就是 9:16（1080×1920），**按宽度等比缩放即可铺满**，
    #    不要裁（裁会切掉底部横幅），也不要留黑边（留黑边画面像 PPT 不像短视频）。
    #    字幕靠「出图时预留底部安全区」解决，不靠裁图。
    vf = (
        f"scale={w*2}:-2:flags=lanczos,"
        f"crop={w*2}:{h*2}:0:0,"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
        f"d=1:s={w}x{h}:fps={fps},"
        f"format=yuv420p"
    )
    sh(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-t", f"{dur:.3f}",
        "-i", str(img), "-vf", vf, "-r", str(fps), "-c:v", "libx264",
        "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", str(out)])


def subtitle(img: Path, out: Path, text: str, dur: float, w: int = 1080,
             h: int = 1920, fps: int = 30, band: int = 0) -> None:
    """底部字幕条。

    ⚠️ band > 0：画面先 vpad 到 h（底部补一条纯黑带），字幕画进黑带里。
       **不要**用半透明字幕压在图上 —— 小红书卡片的底部往往就有文字
       （比如底栏标语），压上去会挡字（实测踩过）。
    """
    txt = (text.replace("\\", "\\\\").replace(":", "\\:")
           .replace("'", "").replace("%", "\\%"))
    font = cjk_font.ffmpeg_fontfile("black")
    if band > 0:
        vf = (
            f"pad=w={w}:h={h}:x=0:y=0:color=black,"
            f"drawtext=fontfile='{font}':text='{txt}':"
            f"fontsize=52:fontcolor=white:x=(w-text_w)/2:y=h-{band + 40}:"
            f"line_spacing=14"
        )
    else:
        # 卡片**出图时已预留底部安全区**（底部 18% 纯黑），
        # 字幕直接落在安全区里 → 用柔和的半透明底，不压卡片主体
        vf = (
            f"drawtext=fontfile='{font}':text='{txt}':"
            f"fontsize=52:fontcolor=white:x=(w-text_w)/2:y=h-190:"
            f"box=1:boxcolor=black@0.55:boxborderw=26:line_spacing=14"
        )
    sh(["ffmpeg", "-y", "-loglevel", "error", "-i", str(img),
        "-vf", vf, "-r", str(fps), "-c:v", "libx264", "-preset", "medium",
        "-crf", "20", "-pix_fmt", "yuv420p", "-t", f"{dur:.3f}", str(out)])


def concat(clips: list[Path], audios: list[Path], out: Path,
           trans: str = "fade", tdur: float = 0.5) -> None:
    """xfade 转场拼接 + 音频拼接。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    n = len(clips)

    # 输入顺序：前 n 个是视频，后 n 个是音频
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for c in clips:
        cmd += ["-i", str(c)]
    for a in audios:
        cmd += ["-i", str(a)]

    # ── 视频链：xfade 逐个接 ──
    if n == 1:
        vchain = "[0:v]null[vout]"
    else:
        segs = []
        for i in range(n - 1):
            off = sum(dur_of(clips[j]) for j in range(i)) - tdur * i
            segs.append(f"[{i}:v][{i+1}:v]xfade=transition={trans}:"
                         f"duration={tdur}:offset={off:.3f}[vx{i}]")
        segs.append(f"[vx{n-2}]copy[vout]")
        vchain = ";".join(segs)

    # ── 音频链：concat 滤镜（无转场），索引从 n 开始 ──
    achains = "".join(f"[{n + i}:a]" for i in range(n))
    achain = f"{achains}concat=n={n}:v=0:a=1[aout]"

    cmd += ["-filter_complex", f"{vchain};{achain}",
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
            "-ar", "44100", str(out)]
    sh(cmd)


_DURS: dict[str, float] = {}


def dur_of(p: Path) -> float:
    if str(p) not in _DURS:
        d = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(p)], capture_output=True, text=True)
        _DURS[str(p)] = float(d.stdout.strip())
    return _DURS[str(p)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--cards", required=True, help="逗号分隔的图片路径")
    ap.add_argument("--texts", required=True, help="逗号分隔的字幕文本")
    ap.add_argument("--voice-texts", default="", help="逗号分隔的配音文本（默认=字幕）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--voice-id", default=None)
    ap.add_argument("--transition", default="fade")
    ap.add_argument("--transition-dur", type=float, default=0.5)
    ap.add_argument("--min-dur", type=float, default=3.0)
    ap.add_argument("--subtitle-band", type=int, default=0,
                    help="底部字幕带高度（px），0 = 半透明字幕压在图上")
    args = ap.parse_args()

    W = Path(args.work)
    (W / "audio").mkdir(parents=True, exist_ok=True)
    (W / "clip").mkdir(parents=True, exist_ok=True)
    cards = [Path(p) for p in args.cards.split(",")]
    texts = args.texts.split(",")
    vtexts = (args.voice_texts.split(",") if args.voice_texts else texts)
    assert len(cards) == len(texts) == len(vtexts), "cards/texts/voice-texts 数量要一致"

    clips, audios = [], []
    for i, (card, sub, vt) in enumerate(zip(cards, texts, vtexts), 1):
        print(f"[{i}/{len(cards)}] 配音 + 动效 + 字幕：{sub[:20]}…")
        mp3 = W / "audio" / f"seg-{i:02d}.mp3"
        dur = tts(vt, mp3, args.voice_id)
        dur = max(dur, args.min_dur)
        kb = W / "clip" / f"kb-{i:02d}.mp4"
        band = args.subtitle_band
        ken_burns(card, kb, dur, h=1920 - band,
                  drift="in" if i % 2 else "out")
        withsub = W / "clip" / f"sub-{i:02d}.mp4"
        subtitle(kb, withsub, sub, dur, band=band)
        clips.append(withsub)
        audios.append(mp3)

    print("[concat] xfade 拼接 + 音频合并…")
    concat(clips, audios, Path(args.out), args.transition, args.transition_dur)
    d = dur_of(Path(args.out))
    print(f"✓ 成片 {args.out}  {d:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
