#!/usr/bin/env python3
"""whiteboard-video — 创建 / 查询 CosyVoice 自定义音色（纯标准库）。

为什么需要这一步：cosyvoice-v3.5-plus 不支持系统音色，必须先创建复刻音色
（提供 10~20 秒参考音频）或设计音色（自然语言描述），拿到 voice_id 才能配音。

渠道一（零代码）：阿里云百炼控制台 → 声音复刻 / 声音设计，详见
    references/voice-creation-guide.md
渠道二（一条命令）：本脚本直接调百炼 customization API，自动写入配置。

用法：
    python scripts/voice_setup.py --list
    python scripts/voice_setup.py --audio ref.wav --prefix myvoice
    python scripts/voice_setup.py --design --voice-prompt "沉稳的中年男性，音色低沉浑厚" \
        --preview-text "各位听众朋友们大家好，欢迎收听本期节目" --prefix announcer
    python scripts/voice_setup.py --status "cosyvoice-v3.5-plus-myvoice-xxxxxx"

可选参数：--api-key / --base-url / --model / --language / --no-save / --wait
凭据与端点默认复用 ~/.whiteboard-video/config.json 的 tts 段（见 wb_config.py）。
创建音色在 CosyVoice 系列模型下免费；参考音频合规要求见 references/voice-creation-guide.md。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wb_config  # noqa: E402

CUSTOMIZATION_PATH = "/services/audio/tts/customization"
AUDIO_SUFFIXES = {".wav": "wav", ".mp3": "mp3", ".m4a": "m4a"}
MAX_AUDIO_BYTES = 10 * 1024 * 1024
DEFAULT_WAIT_SECONDS = 150


def die(msg: str) -> None:
    print(f"[err] {msg}", file=sys.stderr)
    raise SystemExit(1)


def endpoint(base: str) -> str:
    b = base.strip().rstrip("/")
    if not b:
        b = wb_config.DEFAULT_TTS_HTTP
    if b.endswith(CUSTOMIZATION_PATH):
        return b
    if "/api-ws/" in b:
        b = b.replace("/api-ws/", "/api/")
    return b + CUSTOMIZATION_PATH


def resolve_credential(args: argparse.Namespace) -> tuple[str, str, str]:
    tc = wb_config.tts_config()
    api_key = (args.api_key or os.environ.get("DASHSCOPE_API_KEY", "").strip() or tc["api_key"]).strip()
    if not api_key:
        die(
            "缺少配音 API key（DashScope 付费 key，sk- 开头）。\n"
            f"  设置 DASHSCOPE_API_KEY，或填入 {wb_config.config_path()} 的 tts.api_key。"
        )
    if api_key.startswith("sk-sp-"):
        die("当前 key 是出图网关 key（sk-sp-...），配音需另外的 DashScope 付费 key（sk-...）。")
    return api_key, endpoint(args.base_url or tc["base_url"]), (args.model or tc["model"] or wb_config.DEFAULT_TTS_MODEL)


def call_api(url: str, api_key: str, payload: dict, timeout: int = 90) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "whiteboard-video-voice-setup/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            j = json.loads(raw)
            detail = j.get("message") or j.get("code") or raw[:300]
        except json.JSONDecodeError:
            detail = raw[:300]
        die(f"HTTP {e.code}: {detail}")
    except (urllib.error.URLError, TimeoutError) as e:
        die(f"网络请求失败：{e}")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        die(f"响应不是 JSON：{body[:300]}")
    return {}


def check_audio(path: Path) -> tuple[str, str]:
    if not path.is_file():
        die(f"找不到参考音频：{path}")
    ext = AUDIO_SUFFIXES.get(path.suffix.lower())
    if not ext:
        die(f"仅支持 WAV / MP3 / M4A，收到：{path.suffix}")
    size = path.stat().st_size
    if size > MAX_AUDIO_BYTES:
        die(f"参考音频超过 10 MB（{size / 1024 / 1024:.1f} MB）")
    if ext == "wav":
        try:
            with wave.open(str(path), "rb") as w:
                rate = w.getframerate()
                secs = w.getnframes() / rate if rate else 0
                channels = w.getnchannels()
        except (wave.Error, OSError) as e:
            die(f"WAV 解析失败：{e}")
        if rate < 16000:
            die(f"采样率 {rate} Hz 过低，要求 >= 16 kHz")
        if secs > 60:
            die(f"参考音频 {secs:.1f}s 超过 60 秒上限，请截取 10~20 秒清晰人声")
        if secs < 5:
            print(f"[warn] 参考音频仅 {secs:.1f}s，官方要求至少 5 秒连续清晰朗读，建议 10~20 秒")
        elif secs > 20:
            print(f"[info] 参考音频 {secs:.1f}s，推荐 10~20 秒（最长 60 秒）")
        else:
            print(f"[ok] 参考音频：{rate} Hz / {channels} 声道 / {secs:.1f}s / {size / 1024:.0f} KB")
        if channels == 2:
            print("[info] 双声道仅处理首声道，请确保首声道包含有效人声")
    else:
        print(f"[ok] 参考音频：{path.suffix} / {size / 1024:.0f} KB（官方要求 <=10MB、>=16kHz、10~20 秒）")
    uri = "data:audio/" + ext + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    return uri, ext


def status_of(url: str, api_key: str, voice_id: str) -> str:
    out = call_api(url, api_key, {"model": "voice-enrollment", "input": {"action": "query_voice", "voice_id": voice_id}})
    return str(((out.get("output") or {}).get("status")) or "UNKNOWN")


def wait_ready(url: str, api_key: str, voice_id: str, wait: int) -> None:
    deadline = time.time() + wait
    attempt = 0
    while time.time() < deadline:
        attempt += 1
        st = status_of(url, api_key, voice_id)
        if st == "OK":
            print(f"[ok] 音色已就绪（第 {attempt} 次查询，status=OK）")
            return
        if st not in ("DEPLOYING", "PENDING", "AUDITING", "UNKNOWN"):
            die(f"音色状态异常：{st}（voice_id={voice_id}）")
        print(f"[..] 音色处理中（status={st}），稍后复查…")
        time.sleep(4)
    print(f"[warn] 等待 {wait}s 后仍未就绪，请稍后运行：python scripts/voice_setup.py --status {voice_id}")


def save_voice_id(voice_id: str, model: str, label: str, prefix: str, args: argparse.Namespace) -> None:
    if args.no_save:
        print("[info] --no-save 已指定，未写入配置文件")
        return
    cfg_path = wb_config.config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    if not isinstance(cfg, dict):
        cfg = {}
    tts = cfg.get("tts") if isinstance(cfg.get("tts"), dict) else {}
    tts["voice_id"] = voice_id
    tts["model"] = model
    cfg["tts"] = tts
    tmp = cfg_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, cfg_path)
    print(f"[ok] 已写入 {cfg_path} → tts.voice_id")

    tc = wb_config.tts_config()
    voices_path = (
        Path(args.voices_file).expanduser() if args.voices_file
        else Path(tc["voices_file"]).expanduser() if tc["voices_file"]
        else None
    )
    if voices_path is None:
        for cand in (wb_config.SKILL_DIR / "userdata" / "voices.json", Path.home() / ".whiteboard-video" / "voices.json"):
            if cand.is_file():
                voices_path = cand
                break
    if voices_path and voices_path.is_file():
        try:
            vj = json.loads(voices_path.read_text(encoding="utf-8"))
            if not isinstance(vj, dict):
                vj = {}
            voices = vj.get("voices") if isinstance(vj.get("voices"), dict) else {}
            voices[prefix] = {
                "label": label,
                "prefix": prefix,
                "voice_id": voice_id,
                "model": model,
                "status": "ready",
            }
            vj["voices"] = voices
            vj["active_voice"] = prefix
            vtmp = voices_path.with_suffix(".json.tmp")
            vtmp.write_text(json.dumps(vj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(vtmp, voices_path)
            print(f"[ok] 已写入音色库 {voices_path} → active_voice={prefix}")
        except (OSError, json.JSONDecodeError) as e:
            print(f"[warn] 音色库更新失败（不影响 config.json）：{e}")
    else:
        print(f"[info] 若使用音色库，可复制 templates/voices.template.json 到 "
              f"{wb_config.SKILL_DIR / 'userdata' / 'voices.json'} 并填入上面的 voice_id")


def main() -> int:
    ap = argparse.ArgumentParser(description="whiteboard-video CosyVoice 音色创建与管理")
    ap.add_argument("--list", action="store_true", help="列出账号下已有自定义音色")
    ap.add_argument("--status", default="", help="查询指定 voice_id 的状态")
    ap.add_argument("--audio", default="", help="用本地参考音频复刻音色（WAV/MP3/M4A，10~20 秒）")
    ap.add_argument("--design", action="store_true", help="用文字描述设计音色（无需音频样本）")
    ap.add_argument("--voice-prompt", default="", help="声音描述（--design 必填，中英文，<=500 字符）")
    ap.add_argument("--preview-text", default="", help="试听文本（--design 必填，15~200 字符）")
    ap.add_argument("--preview-out", default="", help="保存 --design 返回的试听 WAV 到指定路径")
    ap.add_argument("--prefix", default="", help="音色名前缀，仅英文字母和数字，<=10 字符")
    ap.add_argument("--language", default="zh", help="语言提示：zh / en（默认 zh）")
    ap.add_argument("--api-key", default="", help="覆盖配音 API key")
    ap.add_argument("--base-url", default="", help="覆盖百炼 HTTP 端点（如 https://<WorkspaceId>.cn-beijing.maas.aliyuncs.com/api/v1）")
    ap.add_argument("--model", default="", help="目标模型，默认 cosyvoice-v3.5-plus（必须与配音模型一致）")
    ap.add_argument("--voices-file", default="", help="额外更新指定音色库文件")
    ap.add_argument("--wait", type=int, default=DEFAULT_WAIT_SECONDS, help="等待音色就绪秒数（默认 150）")
    ap.add_argument("--no-save", action="store_true", help="只打印 voice_id，不写入配置")
    args = ap.parse_args()

    api_key, url, model = resolve_credential(args)
    print(f"[info] 端点：{url}")
    print(f"[info] 目标模型：{model}")

    if args.list:
        out = call_api(url, api_key, {"model": "voice-enrollment", "input": {"action": "list_voice", "page_size": 50}})
        voices = (out.get("output") or {}).get("voice_list") or []
        if not voices:
            print("（暂无自定义音色）")
            print("→ 用 --audio 复刻或 --design 设计：python scripts/voice_setup.py --audio ref.wav --prefix myvoice")
            return 0
        for v in voices:
            print(f"  {v.get('status', '?'):<10} {v.get('voice_id', '')}  target_model={v.get('target_model', '')}")
        return 0

    if args.status:
        print(f"status={status_of(url, api_key, args.status)}  voice_id={args.status}")
        return 0

    if args.design and args.audio:
        die("--design 与 --audio 二选一")

    if not args.design and not args.audio:
        ap.print_help()
        print("\n提示：先确定渠道——有参考音频用 --audio，没有音频用 --design；也可先 --list 查看已有音色。")
        return 2

    prefix = args.prefix.strip()
    if not re.fullmatch(r"[A-Za-z0-9]{1,10}", prefix):
        die("--prefix 必须为 1~10 位英文字母或数字（如 myvoice）")

    payload_input: dict = {
        "action": "create_voice",
        "target_model": model,
        "prefix": prefix,
        "language_hints": [args.language],
    }
    label = prefix
    if args.audio:
        uri, ext = check_audio(Path(args.audio).expanduser())
        payload_input["audio"] = uri
        label = f"复刻音色 {prefix}"
    else:
        vp = args.voice_prompt.strip()
        pt = args.preview_text.strip()
        if not vp:
            die("--design 需要 --voice-prompt（如：沉稳的中年男性，音色低沉浑厚）")
        if len(vp) > 500:
            die(f"--voice-prompt 超过 500 字符（当前 {len(vp)}）")
        if not (15 <= len(pt) <= 200):
            die(f"--preview-text 需 15~200 字符（当前 {len(pt)}）")
        payload_input["voice_prompt"] = vp
        payload_input["preview_text"] = pt
        label = vp[:40]

    out = call_api(url, api_key, {"model": "voice-enrollment", "input": payload_input})
    result = out.get("output") or {}
    voice_id = str(result.get("voice_id") or "").strip()
    if not voice_id:
        die(f"未拿到 voice_id，响应：{json.dumps(out, ensure_ascii=False)[:400]}")

    if args.preview_out and result.get("preview_audio"):
        try:
            p = Path(args.preview_out).expanduser()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(base64.b64decode(result["preview_audio"]["data"]))
            print(f"[ok] 试听音频已保存：{p}")
        except (KeyError, OSError) as e:
            print(f"[warn] 试听音频保存失败：{e}")

    print(f"[ok] 已提交创建，voice_id: {voice_id}")
    wait_ready(url, api_key, voice_id, args.wait)
    save_voice_id(voice_id, model, label, prefix, args)
    print("\n=== 完成 ===")
    print(f"VOICE_ID={voice_id}")
    print("VOICE_READY=1")
    print("下一步：python scripts/wb.py voice --text-file script.txt --work work/demo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
