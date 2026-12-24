#!/usr/bin/env python3
"""
whiteboard-video — 配音合成（CosyVoice v3.5-plus · 自定义克隆音色）

两件事：
  1. 用克隆音色把文案合成 mp3
  2. 量出每段真实时长（交给 storyboard 做时间轴）

为什么必须用真实时长：白板动画里"笔画画到哪里"要和"人说到哪里"
对齐。估算的字/秒会在语速变化时错位——短句读得慢、长句读得快，
估算值根本对不上。所以这里的时长必须是 ffprobe 量出来的。

─── 凭证来源（统一由 wb_config.py 管理）───
TTS 走**付费 DashScope key**，不是 token-plan 网关 key：

| 用途 | 环境变量 | config.json 字段 |
|---|---|---|
| TTS | `DASHSCOPE_API_KEY` | `tts.api_key` |
| 出图 | `BAILIAN_TOKEN_PLAN_API_KEY` | `image.api_key` |

⚠️ 两把 key **不能混用**：token-plan 的 sk-sp-... key 调 CosyVoice
WebSocket 会鉴权失败；付费 key 调出图端点会 403 FreeTierOnly。

音色 ID 从**音色库文件 voices.json** 提取（`voices.<名称>.voice_id`），
优先 `active_voice`，其次第一个 `status=ready` 的条目。文件位置见
VOICES_FILE_CANDIDATES；模板见 templates/voices.template.json。

用法：
  python scripts/tts.py --text "文案" --out a.mp3
  python scripts/tts.py --text-file script.txt --outdir work/audio
        # 会按句子切分，逐段合成，输出 001.mp3 002.mp3 ... + durations.json
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wb_config  # noqa: E402

# ── 默认配置 ──
DEFAULT_MODEL = wb_config.DEFAULT_TTS_MODEL
PUBLIC_HTTP = wb_config.DEFAULT_TTS_HTTP
PUBLIC_WS = wb_config.DEFAULT_TTS_WS
# ── 音色库文件（克隆音色的来源）────────────────────────────
# 查找顺序（第一个可用的即用）：
#   1. 环境变量 WHITEBOARD_VOICES_FILE
#   2. config.json 的 tts.voices_file（或顶层 voices_file）
#   3. 本 skill 目录内 userdata/voices.json   ← 标准位置
#   4. ~/.whiteboard-video/voices.json（用户级覆盖，可选）
SKILL_DIR = Path(__file__).resolve().parent.parent
VOICES_FILE_CANDIDATES = (
    SKILL_DIR / "userdata" / "voices.json",
    Path.home() / ".whiteboard-video" / "voices.json",
)


def load_config() -> dict:
    """读取配音配置（严格只读 tts/dashscope 段，不会拿到出图 key）。"""
    return wb_config.tts_config()


def get_api_key() -> str:
    """TTS 用的**付费 DashScope key**，缺配置时给出自包含引导。"""
    k = load_config()["api_key"]
    if not k:
        raise SystemExit(
            "[err] 找不到配音用的 DashScope key。设 DASHSCOPE_API_KEY，或在 "
            f"{wb_config.config_path()} 的 tts.api_key 里填写。\n"
            f"  配置模板：{wb_config.TEMPLATE_PATH}\n"
            "  ⚠️ 出图的 sk-sp-... key 不能用于配音。"
        )
    return k


def get_voice_id() -> str:
    """
    音色 ID。

    优先级：环境变量 WHITEBOARD_VOICE_ID > voices.json 的 active_voice
            > voices.json 第一个 status=ready 的条目 > config.json 的 voice_id
    """
    v = os.environ.get("WHITEBOARD_VOICE_ID", "").strip()
    if v:
        return v
    for entry in _iter_voice_entries():
        vid = str(entry.get("voice_id") or "").strip()
        if vid and not vid.startswith("<"):
            return vid
    cfg = load_config()
    v = str(cfg.get("voice_id") or "").strip()
    if v and not v.startswith("<"):
        return v
    raise SystemExit(
        "[err] 找不到音色 ID。设 WHITEBOARD_VOICE_ID 环境变量，或在 "
        f"{wb_config.config_path()} 的 tts.voice_id 填写，或把克隆好的 "
        f"voices.json 放到 {VOICES_FILE_CANDIDATES[0]}（模板见 "
        "templates/voices.template.json）"
    )


def _voices_files() -> list[Path]:
    """音色库文件候选路径（按优先级）。"""
    out: list[Path] = []
    env = os.environ.get("WHITEBOARD_VOICES_FILE", "").strip()
    if env:
        out.append(Path(env).expanduser())
    cf = load_config().get("voices_file", "")
    if cf:
        out.append(Path(cf).expanduser())
    out.extend(VOICES_FILE_CANDIDATES)
    seen: set[str] = set()
    uniq: list[Path] = []
    for q in out:
        k = str(q)
        if k not in seen:
            seen.add(k)
            uniq.append(q)
    return uniq


def _iter_voice_entries() -> list[dict]:
    """遍历候选音色库，按 active_voice → ready → 任意 的优先级返回音色条目。"""
    found: list[dict] = []
    for path in _voices_files():
        if not path.exists():
            continue
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        voices = d.get("voices") or {}
        if not isinstance(voices, dict):
            continue
        active = str(d.get("active_voice") or "").strip()
        # 也支持扁平格式 {"my_voice": {...}}
        if "voice_id" in d and isinstance(d.get("voice_id"), str):
            found.append(d)
            continue
        if active and isinstance(voices.get(active), dict):
            found.append(voices[active])
        for entry in voices.values():
            if isinstance(entry, dict) and entry and entry not in found:
                if str(entry.get("status") or "").lower() == "ready":
                    found.append(entry)
        for entry in voices.values():
            if isinstance(entry, dict) and entry and entry not in found:
                found.append(entry)
    return found


def get_model() -> str:
    """
    TTS 模型。

    ⚠️ **必须和克隆时的 target_model 一致** —— 用 `cosyvoice-v3-plus`
    播 `cosyvoice-v3.5-plus-*` 克隆出来的音色会报 418。
    所以优先从音色库文件里那条音色记录读 model。
    """
    m = os.environ.get("WHITEBOARD_TTS_MODEL", "").strip()
    if m:
        return m
    for entry in _iter_voice_entries():
        if entry.get("model"):
            return str(entry["model"]).strip()
    m = str(load_config().get("model") or "").strip()
    return m or DEFAULT_MODEL


def _endpoints() -> tuple[str, str]:
    """
    返回 (http_base, ws_base)。

    优先用环境变量 DASHSCOPE_BASE_*，其次 config.json 的 tts.base_url，
    最后退回官方公网端点。

    ⚠️ 只取 host 部分：`.../compatible-mode/v1` 是 OpenAI 兼容的 LLM 路径，
    CosyVoice WebSocket 要用同一个 host 下的 `/api-ws/v1/inference`。
    """
    cfg = load_config()
    http = os.environ.get("DASHSCOPE_BASE_HTTP_API_URL", "").strip()
    ws = os.environ.get("DASHSCOPE_BASE_WEBSOCKET_API_URL", "").strip()
    raw = os.environ.get("DASHSCOPE_BASE_URL", "").strip() or str(cfg.get("base_url", "")).strip()
    if raw and not (http and ws):
        host = wb_config.strip_app_path(raw)
        for p in ("https://", "http://", "wss://", "ws://"):
            if host.lower().startswith(p):
                host = host[len(p):]
                break
        host = host.split("/", 1)[0]
        if host:
            http = http or f"https://{host}/api/v1"
            ws = ws or f"wss://{host}/api-ws/v1/inference"
    return http or PUBLIC_HTTP, ws or PUBLIC_WS


def find_ffprobe() -> str | None:
    """找 ffprobe：PATH > WHITEBOARD_FFMPEG_DIR > 本 skill 的 vendor/。
    找不到就退回 PyAV 量时长。"""
    exe = shutil.which("ffprobe")
    if exe:
        return exe
    for cand in (
        Path.home() / ".whiteboard-video" / "ffmpeg" / "ffprobe.exe",
        Path(__file__).resolve().parent.parent / "vendor" / "ffmpeg" / "windows" / "bin" / "ffprobe.exe",
    ):
        if cand.exists():
            return str(cand)
    return None


def probe_duration(path: Path) -> float:
    """量音频真实时长（秒）。优先 ffprobe，退回 PyAV。"""
    ffprobe = find_ffprobe()
    if ffprobe:
        res = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True,
        )
        try:
            val = float(res.stdout.strip())
            if val > 0:
                return val
        except ValueError:
            pass
    # PyAV 兜底
    try:
        import av
        with av.open(str(path)) as cont:
            if cont.duration:
                return cont.duration / 1_000_000.0
            s = cont.streams.audio[0]
            if s.duration and s.time_base:
                return float(s.duration * s.time_base)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"无法测量音频时长: {path} ({e})") from e
    raise RuntimeError(f"无法测量音频时长: {path}")


def synthesize(
    text: str,
    out: Path,
    model: str | None = None,
    voice_id: str | None = None,
    api_key: str | None = None,
    speech_rate: float = 1.0,
) -> Path:
    """合成一段语音到 mp3。"""
    import dashscope
    from dashscope.audio.tts_v2 import SpeechSynthesizer, AudioFormat

    key = api_key or get_api_key()
    model = model or get_model()
    voice = voice_id or get_voice_id()
    _http, _ws = _endpoints()

    dashscope.api_key = key
    if _ws != PUBLIC_WS:
        dashscope.base_http_api_url = _http
        dashscope.base_websocket_api_url = _ws

    out.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            synth = SpeechSynthesizer(
                model=model,
                voice=voice,
                format=AudioFormat.MP3_22050HZ_MONO_256KBPS,
                speech_rate=speech_rate,
            )
            data = synth.call(text)
            if not data:
                raise RuntimeError("TTS 返回空")
            out.write_bytes(data)
            return out
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt < 3:
                wait = 2 ** attempt
                print(f"  [warn] TTS 失败({attempt}/3): {str(e)[:120]}，{wait}s 后重试",
                      file=sys.stderr)
                time.sleep(wait)
                continue
            raise RuntimeError(f"TTS 合成失败: {last_err}") from last_err


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="文案配音 + 时长测量")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--text", help="要合成的文本")
    g.add_argument("--text-file", help="文本文件（UTF-8）")
    p.add_argument("--out", help="输出 mp3（单段模式）")
    p.add_argument("--outdir", help="输出目录（分段模式）")
    p.add_argument("--split", action="store_true",
                   help="按句切分，逐段合成并输出 durations.json")
    p.add_argument("--model", help="TTS 模型")
    p.add_argument("--voice-id", help="音色 ID")
    p.add_argument("--speech-rate", type=float, default=1.0)
    args = p.parse_args(argv)

    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8-sig")
    else:
        text = args.text or ""

    if not text.strip():
        print("[err] 文本为空", file=sys.stderr)
        return 1

    if args.split:
        if not args.outdir:
            print("[err] --split 需要 --outdir", file=sys.stderr)
            return 1
        # 复用 storyboard 的切句逻辑，保证切分口径一致
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from storyboard import split_sentences  # noqa: PLC0415

        sents = split_sentences(text)
        if not sents:
            print("[err] 切不出句子", file=sys.stderr)
            return 1
        outdir = Path(args.outdir)
        outdir.mkdir(parents=True, exist_ok=True)
        durations: list[float] = []
        for i, s in enumerate(sents, 1):
            mp3 = outdir / f"{i:03d}.mp3"
            print(f"[{i}/{len(sents)}] 合成 {s[:30]}...", file=sys.stderr)
            synthesize(s, mp3, args.model, args.voice_id,
                       speech_rate=args.speech_rate)
            dur = probe_duration(mp3)
            durations.append(round(dur, 3))
            print(f"  -> {mp3.name}  {dur:.2f}s", file=sys.stderr)
        manifest = {
            "sentences": sents,
            "durations": durations,
            "totalSec": round(sum(durations), 3),
            "model": args.model or get_model(),
            "voiceId": args.voice_id or get_voice_id(),
        }
        mf = outdir / "durations.json"
        mf.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
        print(f"\n[ok] {len(sents)} 段，总时长 {manifest['totalSec']:.1f}s")
        print(f"DURATIONS={','.join(str(d) for d in durations)}")
        print(f"MANIFEST={mf.resolve()}")
        return 0

    if not args.out:
        print("[err] 单段模式需要 --out", file=sys.stderr)
        return 1
    out = Path(args.out)
    synthesize(text, out, args.model, args.voice_id, speech_rate=args.speech_rate)
    dur = probe_duration(out)
    print(f"[ok] {out}  {dur:.2f}s")
    print(f"DURATION={dur}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
