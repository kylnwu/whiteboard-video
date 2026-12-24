#!/usr/bin/env python3
"""whiteboard-video — 统一配置中心（纯标准库，无第三方依赖）。

设计目标：
  1. 两把 key 严格分离，永不串用：
     - 出图：token-plan 网关 key（sk-sp-...），端点 token-plan 网关
     - 配音：DashScope 付费 key（sk-...），端点 DashScope 官方 WebSocket
  2. 唯一配置入口：~/.whiteboard-video/config.json（或 WHITEBOARD_CONFIG 指定）
  3. 兼容旧扁平/嵌套结构，但按用途定向读取，绝不"取第一个含 api_key 的段"
  4. 缺配置时给出自包含引导，不静默回落到任何个人网关

标准配置格式（见 templates/config.template.json）：
{
  "image": {"api_key": "sk-sp-...", "base_url": "https://...", "model": "..."},
  "tts":   {"api_key": "sk-...", "model": "cosyvoice-v3.5-plus", "voice_id": "..."}
}

兼容结构（老用户）：
  - 顶层 api_key / base_url / model / voice_id / voices_file  → 视为 TTS 配置
  - token_plan 段 → 视为出图配置
  - dashscope 段 / tts 段 → 视为 TTS 配置
"""
from __future__ import annotations

import json
import os
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path.home() / ".whiteboard-video" / "config.json"
TEMPLATE_PATH = SKILL_DIR / "templates" / "config.template.json"

# 默认值（仅公开端点，不含任何个人网关）
DEFAULT_IMAGE_BASE = "https://token-plan.cn-beijing.maas.aliyuncs.com"
DEFAULT_TTS_HTTP = "https://dashscope.aliyuncs.com/api/v1"
DEFAULT_TTS_WS = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
DEFAULT_TTS_MODEL = "cosyvoice-v3.5-plus"


def config_path() -> Path:
    env = os.environ.get("WHITEBOARD_CONFIG", "").strip()
    return Path(env).expanduser() if env else (Path.home() / ".whiteboard-video" / "config.json")


def load_raw() -> dict:
    """读取原始配置字典，失败返回 {}。"""
    p = config_path()
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _read_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def env_file_values() -> dict[str, str]:
    """可选：从 WHITEBOARD_ENV_FILE 指向的 .env 读取（老用户迁移用）。"""
    p = os.environ.get("WHITEBOARD_ENV_FILE", "").strip()
    return _read_env_file(Path(p).expanduser()) if p else {}


def _hint(purpose: str, missing: str) -> str:
    p = config_path()
    tpl = TEMPLATE_PATH
    return (
        f"[err] 找不到{purpose}所需的 {missing}。\n"
        f"  配置方式（二选一）：\n"
        f"    1) 把模板 {tpl} 复制为 {p}，填入对应字段；\n"
        f"    2) 或设置环境变量（出图 BAILIAN_TOKEN_PLAN_API_KEY / "
        f"配音 DASHSCOPE_API_KEY）。\n"
        f"  注意：出图（sk-sp-...）与配音（sk-...）是两把不同的 key，不可混用。\n"
        f"  查看配置说明：python scripts/wb.py --doctor"
    )


def image_config() -> dict:
    """出图配置：只读 image / token_plan 段与出图专用环境变量。"""
    raw = load_raw()
    env = env_file_values()
    sec = raw.get("image") if isinstance(raw.get("image"), dict) else {}
    if not sec and isinstance(raw.get("token_plan"), dict):
        sec = raw["token_plan"]
    if not isinstance(sec, dict):
        sec = {}
    return {
        "api_key": (
            os.environ.get("BAILIAN_TOKEN_PLAN_API_KEY", "").strip()
            or env.get("BAILIAN_TOKEN_PLAN_API_KEY", "").strip()
            or str(sec.get("api_key") or "").strip()
        ),
        "base_url": (
            os.environ.get("BAILIAN_TOKEN_PLAN_BASE_URL", "").strip()
            or env.get("BAILIAN_TOKEN_PLAN_BASE_URL", "").strip()
            or str(sec.get("base_url") or "").strip()
        ),
        "model": str(sec.get("model") or "").strip(),
        "llm_model": str(sec.get("llm_model") or "").strip(),
    }


def tts_config() -> dict:
    """配音配置：只读 tts / dashscope 段、顶层扁平字段与配音专用环境变量。"""
    raw = load_raw()
    env = env_file_values()
    sec = raw.get("tts") if isinstance(raw.get("tts"), dict) else {}
    if not sec and isinstance(raw.get("dashscope"), dict):
        sec = raw["dashscope"]
    if not isinstance(sec, dict):
        sec = {}
    # 顶层扁平字段（老格式）仅用于 TTS
    top = {k: v for k, v in raw.items() if k in ("api_key", "base_url", "model", "voice_id", "voice", "voices_file")}
    merged = dict(top)
    merged.update({k: v for k, v in sec.items() if v})
    return {
        "api_key": (
            os.environ.get("DASHSCOPE_API_KEY", "").strip()
            or env.get("DASHSCOPE_API_KEY", "").strip()
            or str(merged.get("api_key") or "").strip()
        ),
        "base_url": str(merged.get("base_url") or "").strip(),
        "model": (
            os.environ.get("WHITEBOARD_TTS_MODEL", "").strip()
            or str(merged.get("model") or "").strip()
        ),
        "voice_id": (
            os.environ.get("WHITEBOARD_VOICE_ID", "").strip()
            or str(merged.get("voice_id") or merged.get("voice") or "").strip()
        ),
        "voices_file": (
            os.environ.get("WHITEBOARD_VOICES_FILE", "").strip()
            or str(merged.get("voices_file") or "").strip()
        ),
    }


def get_image_key() -> str:
    k = image_config()["api_key"]
    if not k:
        raise SystemExit(_hint("出图", "BAILIAN_TOKEN_PLAN_API_KEY / image.api_key"))
    return k


def get_image_base() -> str:
    """出图网关 host；未配置时报错并给出引导，不静默回落个人网关。"""
    b = image_config()["base_url"]
    if not b:
        raise SystemExit(
            _hint("出图", "BAILIAN_TOKEN_PLAN_BASE_URL / image.base_url")
            + f"\n  公开默认端点参考：{DEFAULT_IMAGE_BASE}"
        )
    s = b.rstrip("/")
    if "/apps/" in s:
        s = s.split("/apps/", 1)[0]
    return s


def strip_app_path(url: str) -> str:
    s = url.rstrip("/")
    return s.split("/apps/", 1)[0] if "/apps/" in s else s


def health() -> dict:
    """无副作用的配置健康检查（供 --doctor / 自检使用）。"""
    ic, tc = image_config(), tts_config()
    issues = []
    if not ic["api_key"]:
        issues.append("出图 key 未配置")
    elif ic["api_key"].startswith("sk-") and not ic["api_key"].startswith("sk-sp-"):
        issues.append("出图 key 疑似 DashScope 付费 key（应以 sk-sp- 开头）")
    if not ic["base_url"]:
        issues.append("出图 base_url 未配置")
    if not tc["api_key"]:
        issues.append("配音 key 未配置")
    elif tc["api_key"].startswith("sk-sp-"):
        issues.append("配音 key 疑似 token-plan 网关 key（不可调 CosyVoice）")
    return {
        "config_path": str(config_path()),
        "exists": config_path().is_file(),
        "image_key": bool(ic["api_key"]),
        "image_base": bool(ic["base_url"]),
        "tts_key": bool(tc["api_key"]),
        "issues": issues,
    }
