#!/usr/bin/env python3
"""whiteboard-video — 安装冒烟自检（纯标准库，不花钱、不联网、不读凭据内容）。

用法：
    python scripts/doctor.py
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import cjk_font  # noqa: E402
import wb_config  # noqa: E402

DEPS = ("cv2", "numpy", "av", "PIL", "requests", "dashscope", "pytest")


def main() -> int:
    ok = True
    print("=== whiteboard-video 安装自检 ===")
    v = sys.version_info
    py_ok = (v.major, v.minor) >= (3, 10)
    print(f"[{'OK' if py_ok else 'FAIL'}] Python {v.major}.{v.minor}.{v.micro}（要求 >= 3.10）")
    ok &= py_ok

    font = cjk_font.resolve_font("black")
    print(f"[{'OK' if font else 'FAIL'}] 中文字体: {font or '未找到'}")
    if not font:
        print("      → 设 WHITEBOARD_CJK_FONT 指向任意中文字体文件")
    ok &= bool(font)

    h = wb_config.health()
    print(f"[{'OK' if h['exists'] else 'INFO'}] 配置文件: {h['config_path']}")
    if not h["exists"]:
        print(f"      → 复制 {wb_config.TEMPLATE_PATH} 到该路径并填入两把 key")
    for label, key in (("出图 key", "image_key"), ("出图 base_url", "image_base"), ("配音 key", "tts_key")):
        print(f"[{'OK' if h[key] else 'INFO'}] {label}: {'已配置' if h[key] else '未配置'}")
    for issue in h["issues"]:
        print(f"      ⚠️ {issue}")

    tc = wb_config.tts_config()
    voice_ready = bool(tc["voice_id"])
    print(f"[{'OK' if voice_ready else 'INFO'}] 配音音色: "
          f"{'已配置 ' + tc['voice_id'][:48] if voice_ready else '未配置（cosyvoice-v3.5-plus 无系统音色，须先创建）'}")
    if not voice_ready:
        print("      → python scripts/voice_setup.py --list 或 --audio ref.wav --prefix myvoice")
        print("      → 详见 references/voice-creation-guide.md")

    missing = [d for d in DEPS if importlib.util.find_spec(d) is None]
    print(f"[{'OK' if not missing else 'INFO'}] 第三方依赖: "
          f"{'全部就绪' if not missing else '缺 ' + ', '.join(missing)}")
    if missing:
        print("      → 用 python scripts/prepare_env.py 建立虚拟环境并自动补依赖")

    for exe in ("ffmpeg", "ffprobe"):
        p = shutil.which(exe)
        print(f"[{'OK' if p else 'INFO'}] {exe}: {p or '不在 PATH（渲染有 PyAV 兜底，合成需要 ffmpeg）'}")

    manifest = SKILL_ROOT / "assets" / "manifest.json"
    assets_missing: list[str] = []
    if manifest.exists():
        entries = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        assets_missing = [e["path"] for e in entries if not (SKILL_ROOT / e["path"]).exists()]
        print(f"[{'OK' if not assets_missing else 'INFO'}] 图片资源: "
              f"{'全部就绪' if not assets_missing else '缺 ' + str(len(assets_missing)) + ' 项'}")
        if assets_missing:
            print("      → python scripts/fetch_assets.py --base-url <资源根 URL>")
            print("      → 详见 references/setup-guide.md §5，清单见 assets/manifest.json")

    print("\n=== 下一步 ===")
    step = 1
    if missing:
        print(f"{step}. python scripts/prepare_env.py   # 记下末行 ENV_PY")
        step += 1
    if assets_missing:
        print(f"{step}. python scripts/fetch_assets.py --base-url <资源根 URL>  # 补齐图片资源")
        step += 1
    if not h["exists"] or h["issues"]:
        print(f"{step}. 复制 {wb_config.TEMPLATE_PATH} → {h['config_path']} 并填 key")
        step += 1
    if h["tts_key"] and not voice_ready:
        print(f"{step}. python scripts/voice_setup.py --list        # 创建/选取 CosyVoice 自定义音色")
        step += 1
    print(f"{step}. python scripts/wb.py plan --text-file script.txt --work work/demo  # 不花钱")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
