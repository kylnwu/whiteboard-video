#!/usr/bin/env python3
"""
whiteboard-video — 备选配音引擎（OmniVoice 本地克隆 · 纯 CPU）

═══════════════════════════════════════════════════════════════
⚠️ 这是**备选**，不是主路径。主路径是 `scripts/tts.py`（CosyVoice 云端）。
═══════════════════════════════════════════════════════════════

为什么需要它：
  - 主路径要钱、要 key、要联网。断网 / 欠费 / 隐私要求时完全没法用。
  - 声音克隆在**本地**完成，参考音频不出本机。
  - 以后上了带 GPU 的机器，它可以当主力。

⚠️ 代价（2026-12-20 实测）：
  - **慢 40 倍**。RTF 27~40（纯 CPU），341 秒成片要跑 **2.6 小时**。
  - 音色 ID 与 CosyVoice **不能互换**（本地 profile vs 阿里云资源 ID）。

─── 为什么不接进 wb.py ───
`wb.py` 的语音阶段是 `if not mp3.exists() or args.force:` 才合成
⇒ **只要 audio/para-XX.mp3 已经存在，它就跳过合成**，直接量真实时长。
所以本脚本是**旁路预生成**：先跑本脚本铺好 para-XX.mp3，
再跑 `wb.py voice` 就直接吃现成的音频，不会二次合成。

用法：
  # 单段
  python scripts/tts_omnivoice.py --text "文案" --out a.mp3

  # 按段落预生成（与 wb.py 的 paragraph 粒度对齐）
  python scripts/tts_omnivoice.py --text-file script.txt --outdir work/proj/audio \
      --granularity paragraph

  # 音画对齐用的句级时间轴
  python scripts/tts_omnivoice.py --text-file script.txt --outdir work/proj/audio \
      --granularity sentence

输出契约与 tts.py 一致：
  - 段落模式 → para-01.mp3 / para-02.mp3 / ... + durations.json
  - 句级模式 → 001.mp3 / 002.mp3 / ... + durations.json

─── 依赖（不在 skill 目录内，需单独装）───
  ~/voicestudio-runtime/bin/omnivoice-tts-linux-x86_64   # 引擎 + ggml 库
  ~/voicestudio-models/omnivoice-base-Q4_K_M.gguf        # 模型 388MB
  ~/voicestudio-models/omnivoice-tokenizer-Q4_K_M.gguf   # 模型 240MB
  安装步骤见 references/voicestudio-local-deploy.md

配置（config.json 的 omnivoice 段，或环境变量）：
  {
    "omnivoice": {
      "enabled": true,
      "runtime_dir": "~/voicestudio-runtime",
      "model_dir": "~/voicestudio-models",
      "ref_audio": "~/voicestudio-models/ref.wav",   // 参考音频（5-30s）
      "ref_text":  "~/voicestudio-models/ref.txt",    // 参考音频逐字稿
      "lang": "zh",
      "steps": 16          // 16=快31% / 32=默认质量
    }
  }
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent

# ── 配置来源（与 tts.py 同样的优先级逻辑）─────────────────────
CONFIG_CANDIDATES = (
    Path.home() / ".whiteboard-video" / "config.json",
    Path.home() / ".bailian" / "config.json",
)

# 引擎默认安装位置（可被 config / 环境变量覆盖）
DEFAULT_RUNTIME_DIR = Path.home() / "voicestudio-runtime"
DEFAULT_MODEL_DIR = Path.home() / "voicestudio-models"
ENGINE_BIN = "omnivoice-tts-linux-x86_64"

# 环境变量覆盖（便于 CI / 临时切换）
ENV_RUNTIME = "WHITEBOARD_OMNIVOICE_RUNTIME_DIR"
ENV_MODEL = "WHITEBOARD_OMNIVOICE_MODEL_DIR"
ENV_REF_AUDIO = "WHITEBOARD_OMNIVOICE_REF_AUDIO"
ENV_REF_TEXT = "WHITEBOARD_OMNIVOICE_REF_TEXT"


def load_config() -> dict:
    """读取 config.json 里的 omnivoice 段。"""
    for cand in CONFIG_CANDIDATES:
        if not cand.exists():
            continue
        try:
            d = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, json.JSONError):
            continue
        if isinstance(d.get("omnivoice"), dict):
            return d["omnivoice"]
    return {}


def _expand(p: str | Path) -> Path:
    """展开 ~ 和环境变量。"""
    return Path(os.path.expandvars(str(p))).expanduser()


def resolve_engine_paths(cfg: dict) -> tuple[Path, Path, Path]:
    """→ (引擎二进制, 模型目录, ggml 库目录)。找不到就报错退出。"""
    runtime = _expand(
        os.environ.get(ENV_RUNTIME)
        or cfg.get("runtime_dir") or DEFAULT_RUNTIME_DIR)
    model_dir = _expand(
        os.environ.get(ENV_MODEL)
        or cfg.get("model_dir") or DEFAULT_MODEL_DIR)

    binp = runtime / "bin" / ENGINE_BIN
    if not binp.exists():
        raise SystemExit(
            f"[err] 找不到 OmniVoice 引擎：{binp}\n"
            f"       安装步骤见 references/voicestudio-local-deploy.md")
    if not (runtime / "bin" / "libggml.so.0").exists():
        raise SystemExit(
            f"[err] 缺 ggml 运行库：{runtime}/bin/libggml.so.0\n"
            f"       需要把 AppImage 的 resources/bin/*.so* 一并复制过去")

    # 模型文件名：base = 主模型，tokenizer = 声码器
    base = model_dir / "omnivoice-base-Q4_K_M.gguf"
    codec = model_dir / "omnivoice-tokenizer-Q4_K_M.gguf"
    for m in (base, codec):
        if not m.exists():
            raise SystemExit(
                f"[err] 缺模型文件：{m}\n"
                f"       下载：https://hf-mirror.com/Serveurperso/OmniVoice-GGUF")
    return binp, model_dir, runtime / "bin"


def resolve_ref(cfg: dict) -> tuple[Path, Path]:
    """→ (参考音频 wav, 参考文本 txt)。克隆必需。"""
    ref_audio = os.environ.get(ENV_REF_AUDIO) or cfg.get("ref_audio")
    ref_text = os.environ.get(ENV_REF_TEXT) or cfg.get("ref_text")
    if not ref_audio or not ref_text:
        raise SystemExit(
            "[err] 克隆模式需要参考音频 + 逐字稿。\n"
            "       在 config.json 的 omnivoice 段设置 ref_audio / ref_text，\n"
            "       或设环境变量 "
            f"{ENV_REF_AUDIO} / {ENV_REF_TEXT}\n"
            "       参考音频要求：5-30 秒干净的单人说话。")
    ra = _expand(ref_audio)
    rt = _expand(ref_text)
    if not ra.exists():
        raise SystemExit(f"[err] 参考音频不存在：{ra}")
    if not rt.exists():
        raise SystemExit(f"[err] 参考文本不存在：{rt}")
    return ra, rt


def _find_ffmpeg() -> str | None:
    """找 ffmpeg（要把 wav 转 mp3）。优先系统，其次 skill 里的 find_ffmpeg。"""
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    try:
        sys.path.insert(0, str(SKILL_DIR / "scripts"))
        from mux import find_ffmpeg  # noqa: PLC0415
        return find_ffmpeg()
    except Exception:  # noqa: BLE001
        return None


def synthesize(text: str, out: Path, cfg: dict | None = None,
               steps: int | None = None, lang: str | None = None) -> Path:
    """
    合成一段语音到 mp3。

    ⚠️ 与 tts.py::synthesize 的**输出契约一致**（同参数名、同返回），
    但**音色 ID 不通用** —— 本引擎用参考音频克隆，不是 voice_id。
    """
    cfg = cfg if cfg is not None else load_config()
    binp, model_dir, libdir = resolve_engine_paths(cfg)
    ref_audio, ref_text = resolve_ref(cfg)

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ff = _find_ffmpeg()
    if not ff:
        raise RuntimeError("找不到 ffmpeg —— OmniVoice 输出 wav，需要转 mp3")

    base = model_dir / "omnivoice-base-Q4_K_M.gguf"
    codec = model_dir / "omnivoice-tokenizer-Q4_K_M.gguf"
    lang = lang or cfg.get("lang") or "zh"
    steps = steps or int(cfg.get("steps") or 16)

    with tempfile.TemporaryDirectory(prefix="omnivoice-") as td:
        wav = Path(td) / "out.wav"
        env = dict(os.environ)
        env["LD_LIBRARY_PATH"] = f"{libdir}:{env.get('LD_LIBRARY_PATH', '')}"
        cmd = [
            str(binp),
            "--model", str(base),
            "--codec", str(codec),
            "--ref-wav", str(ref_audio),
            "--ref-text", str(ref_text),
            "--lang", str(lang),
            "--steps", str(steps),
            "-o", str(wav),
        ]
        print(f"  [omnivoice] {' '.join(cmd[1:])}", file=sys.stderr)
        proc = subprocess.run(cmd, input=text.encode("utf-8"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=env, timeout=None)
        err = proc.stderr.decode("utf-8", "replace")
        # 只把有用的行打出来（引擎的 MaskGIT 进度刷屏）
        for line in err.splitlines():
            if any(k in line for k in ("[Perf]", "[TTS-Long]", "[WAV]", "[err]", "error")):
                print(f"  {line}", file=sys.stderr)
        if proc.returncode != 0 or not wav.exists():
            raise RuntimeError(
                f"OmniVoice 合成失败（exit {proc.returncode}）：\n"
                f"{err[-1500:]}")

        # wav → mp3（pipeline 契约是 mp3；采样率对齐 tts.py 的 22050Hz 单声道）
        subprocess.run(
            [ff, "-v", "error", "-y", "-i", str(wav),
             "-ar", "22050", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "128k",
             str(out)],
            check=True)
    return out


def probe_duration(path: Path) -> float:
    """量真实时长（秒）。与 tts.py 同口径：ffprobe。"""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        try:
            sys.path.insert(0, str(SKILL_DIR / "scripts"))
            from mux import find_ffprobe  # noqa: PLC0415
            ffprobe = find_ffprobe()
        except Exception:  # noqa: BLE001
            ffprobe = None
    if not ffprobe:
        raise RuntimeError("找不到 ffprobe，无法测量音频时长")
    r = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        return float(r.stdout.decode().strip())
    except ValueError as e:
        raise RuntimeError(f"无法测量音频时长: {path}") from e


def _split_paragraphs(text: str) -> list[str]:
    """按空行分段（与 wb.py 的段落口径一致：空行 = 段边界）。"""
    paras = [p.strip() for p in text.replace("\r\n", "\n").split("\n\n")]
    return [p for p in paras if p]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        description="备选配音引擎：OmniVoice 本地克隆（纯 CPU，慢 40 倍）")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--text", help="要合成的文本")
    g.add_argument("--text-file", help="文本文件（UTF-8）")
    p.add_argument("--out", help="输出 mp3（单段模式）")
    p.add_argument("--outdir", help="输出目录（分段模式）")
    p.add_argument("--granularity", choices=["paragraph", "sentence"],
                   default="paragraph",
                   help="paragraph=para-XX.mp3（对齐 wb.py 默认粒度）"
                        " / sentence=001.mp3")
    p.add_argument("--steps", type=int, help="MaskGIT 步数（默认取配置，默认 16）")
    p.add_argument("--lang", help="语言（默认 zh）")
    p.add_argument("--json", action="store_true", help="机器可读输出")
    args = p.parse_args(argv)

    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8-sig")
    else:
        text = args.text or ""
    if not text.strip():
        print("[err] 文本为空", file=sys.stderr)
        return 1

    cfg = load_config()
    if not cfg.get("enabled"):
        print("[warn] config.json 的 omnivoice.enabled 不为 true，"
              "仍按显式调用继续", file=sys.stderr)

    # ── 单段模式 ────────────────────────────────────────────────
    if not args.outdir:
        if not args.out:
            print("[err] 单段模式需要 --out", file=sys.stderr)
            return 1
        out = Path(args.out)
        print(f"[omnivoice] 合成单段 → {out}", file=sys.stderr)
        synthesize(text, out, cfg, steps=args.steps, lang=args.lang)
        dur = probe_duration(out)
        if args.json:
            print(json.dumps({"out": str(out), "durationSec": round(dur, 3)},
                             ensure_ascii=False))
        else:
            print(f"[ok] {out}  {dur:.2f}s")
        return 0

    # ── 分段模式 ────────────────────────────────────────────────
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    if args.granularity == "paragraph":
        segs = _split_paragraphs(text)
        names = [f"para-{i:02d}.mp3" for i in range(1, len(segs) + 1)]
    else:
        sys.path.insert(0, str(SKILL_DIR / "scripts"))
        from storyboard import split_sentences  # noqa: PLC0415
        segs = split_sentences(text)
        names = [f"{i:03d}.mp3" for i in range(1, len(segs) + 1)]
    if not segs:
        print("[err] 切不出分段", file=sys.stderr)
        return 1

    print(f"[omnivoice] 按{args.granularity}合成 {len(segs)} 段"
          f"（⚠️ 纯 CPU，慢 40 倍，耐心等）", file=sys.stderr)
    durations: list[float] = []
    for i, (seg, name) in enumerate(zip(segs, names), 1):
        out = outdir / name
        print(f"  [{i}/{len(segs)}] {seg[:28]}...", file=sys.stderr)
        synthesize(seg, out, cfg, steps=args.steps, lang=args.lang)
        d = round(probe_duration(out), 3)
        durations.append(d)
        print(f"    -> {name}  {d:.2f}s", file=sys.stderr)

    manifest = {
        "sentences": segs,
        "durations": durations,
        "totalSec": round(sum(durations), 3),
        "granularity": args.granularity,
        "engine": "omnivoice-local",
        "model": "omnivoice-base-Q4_K_M",
    }
    mf = outdir / "durations.json"
    mf.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                  encoding="utf-8")
    print(f"\n[ok] {len(segs)} 段，总时长 {manifest['totalSec']:.1f}s")
    print(f"MANIFEST={mf.resolve()}")
    print(f"\n下一步：跑 wb.py voice —— 它会跳过合成，直接吃现成的音频")
    return 0


if __name__ == "__main__":
    sys.exit(main())
