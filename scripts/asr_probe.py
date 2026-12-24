#!/usr/bin/env python3
"""
ASR 可用性探测（DashScope）。

为什么有这个脚本：白板视频的「整篇一次生成 + 精确切回每句」方案
依赖 ASR 给句级时间戳。实测本环境 ASR 全部不可用（2026-10-29）。
写这个脚本是为了**一次性验完所有可用路径**，别再一条条试错。

用法：
    python scripts/asr_probe.py <音频文件> [输出json]

会依次尝试：
  A) file:// + paraformer-v2 / v1 / 8k-v2      → ModelNotFound（无权限）
  B) file:// + fun-asr-realtime               → 需 16k 采样率
  C) 流式喂帧 + fun-asr-realtime / paraformer-realtime-v2

实测结论（2026-10-29，cn-beijing maas + 公网付费 key）：
  全部返回 0 句。→ **ASR 不可用，走「按幕合成」方案**（见 SKILL.md §17i）。
"""
import json
import os
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dashscope  # noqa: E402
from dashscope.audio.asr import Recognition, RecognitionCallback  # noqa: E402

import tts  # noqa: E402


class CB(RecognitionCallback):
    def __init__(self):
        super().__init__()
        self.parts: list[dict] = []
        self.done = threading.Event()
        self.err: list[str] = []

    def on_result(self, resp, *a, **k):
        try:
            for s in resp.get_sentence() or []:
                self.parts.append({"text": s.get("text", ""),
                                   "begin": s.get("begin_time"),
                                   "end": s.get("end_time")})
        except Exception as e:  # noqa: BLE001
            print("  parse:", e)

    def on_error(self, resp, *a, **k):
        try:
            self.err.append(f"{resp.get('code')}: {str(resp.get('message'))[:150]}")
        except Exception:  # noqa: BLE001
            self.err.append(type(resp).__name__)
        self.done.set()

    def on_complete(self, *a, **k):
        self.done.set()


def _try_file(cb, model, path, fmt, sr):
    r = Recognition(model=model, callback=cb, format=fmt,
                    sample_rate=sr, result_format="full")
    r.start("file://" + path)
    cb.done.wait(timeout=120)


def _try_stream(cb, model, wav_path):
    w = wave.open(wav_path)
    sr = w.getframerate()
    n = w.getnframes()
    r = Recognition(model=model, callback=cb, format="wav",
                    sample_rate=16000, result_format="full")
    r.start()
    chunk = sr * 2
    pos = 0
    while pos < n:
        w.setpos(pos)
        data = w.readframes(min(chunk, n - pos))
        if not data:
            break
        r.send_audio_frame(data)
        pos += len(data) // 2
        time.sleep(0.01)
    r.stop()
    cb.done.wait(timeout=60)
    w.close()


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: asr_probe.py <音频> [输出json]")
        return 1
    src = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    dashscope.api_key = tts.get_api_key()

    # 统一转 16k 单声道 wav（fun-asr 只收 16k）
    wav = src.with_suffix(".16k.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src),
                    "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
                   check=True)

    trials = []
    for model in ["paraformer-v2", "paraformer-v1", "paraformer-8k-v2"]:
        trials.append(("file://", model, wav, "wav", 16000))
    for model in ["fun-asr-realtime", "paraformer-realtime-v2"]:
        trials.append(("stream", model, wav, "wav", 16000))

    ok = None
    for kind, model, path, fmt, sr in trials:
        cb = CB()
        try:
            if kind == "file://":
                _try_file(cb, model, str(path), fmt, sr)
            else:
                _try_stream(cb, model, str(path))
            print(f"{model:26s} sentences={len(cb.parts):3d} err={cb.err[:1]}")
            if cb.parts and ok is None:
                ok = cb.parts
        except Exception as e:  # noqa: BLE001
            print(f"{model:26s} EXC {type(e).__name__}: {str(e)[:120]}")

    if ok:
        print(f"\n✅ ASR 可用：{len(ok)} 句")
        if out:
            out.write_text(json.dumps(ok, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            print(f"   已写 {out}")
        return 0
    print("\n❌ ASR 全部路径都拿不到结果 → 用「按幕合成」方案（SKILL.md §17i）")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
