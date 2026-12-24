#!/usr/bin/env python3
"""whiteboard-video — 环境引导

职责：
  1. 建立隔离虚拟环境（默认 skill 目录内 .venv，可用 WHITEBOARD_VENV 覆盖）
  2. 核对运行所需第三方库是否可导入
  3. 自动补齐缺失的库
  4. 末行打印 ENV_PY=<解释器路径>，供上层捕获

用法：
  python scripts/prepare_env.py          # 建环境 + 补依赖，输出 ENV_PY
  python scripts/prepare_env.py --check  # 仅探测；未初始化时提示先运行上面的命令（退出码 0）
"""
from __future__ import annotations

import os
import subprocess
import sys
import venv
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
VENV_ROOT = (Path(os.environ["WHITEBOARD_VENV"]).expanduser()
             if os.environ.get("WHITEBOARD_VENV", "").strip()
             else SKILL_ROOT / ".venv")

# 解释器导入名 -> pip 安装名
DEPS: dict[str, str] = {
    "cv2": "opencv-python",
    "numpy": "numpy",
    "av": "av",            # PyAV：H.264 编码，渲染不依赖系统 ffmpeg
    "PIL": "Pillow",       # 区域编号预览图（含中文标签）
    "requests": "requests",  # DashScope 出图 / TTS HTTP 通道
    "dashscope": "dashscope",  # CosyVoice WebSocket TTS
    "pytest": "pytest",    # 自带测试
}


def interpreter_path() -> Path:
    if sys.platform.startswith("win"):
        return VENV_ROOT / "Scripts" / "python.exe"
    return VENV_ROOT / "bin" / "python"


def ensure_venv(check_only: bool) -> Path | None:
    py = interpreter_path()
    if VENV_ROOT.exists() and py.exists():
        print(f"[ok] 复用现有虚拟环境: {VENV_ROOT}")
        return py
    if check_only:
        print(f"[info] 虚拟环境尚未建立: {VENV_ROOT}")
        print(f"[info] 先运行一次：python scripts/prepare_env.py")
        return None
    print(f"[..] 建立虚拟环境: {VENV_ROOT}")
    try:
        venv.create(str(VENV_ROOT), with_pip=True)
    except Exception as e:  # noqa: BLE001
        print(f"[err] 建立虚拟环境失败: {e}", file=sys.stderr)
        return None
    print("[ok] 虚拟环境就绪")
    return py


def can_import(py: Path, import_name: str) -> bool:
    probe = subprocess.run(
        [str(py), "-c", f"import {import_name}"], capture_output=True,
    )
    return probe.returncode == 0


FALLBACK_INDEX = "https://pypi.org/simple"


def install(py: Path, packages: list[str]) -> bool:
    if not packages:
        return True
    print(f"[..] 安装依赖: {', '.join(packages)}")
    attempts = [
        ("默认 pip 源", [str(py), "-m", "pip", "install", "--quiet", *packages]),
        ("官方 PyPI", [str(py), "-m", "pip", "install", "--quiet",
                       "-i", FALLBACK_INDEX, *packages]),
    ]
    last_err = ""
    for label, cmd in attempts:
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            last_err = f"{label}: 超时（>600s）"
            print(f"[warn] {label} 安装超时，尝试下一个源", file=sys.stderr)
            continue
        if res.returncode == 0:
            print(f"[ok] 依赖安装完成（{label}）")
            return True
        last_err = f"{label}:\n{res.stderr[-1500:]}"
        print(f"[warn] {label} 安装失败，尝试下一个源", file=sys.stderr)

    print(f"[err] 全部安装源均失败:\n{last_err}", file=sys.stderr)
    print(
        "[hint] 常见原因与处理：\n"
        "  1) 全局 pip 镜像不可达 → 本脚本已自动回退官方 PyPI；仍失败请检查网络/代理；\n"
        "  2) 公司离线环境 → 用内网 PyPI 源或离线 wheel，设 PIP_INDEX_URL；\n"
        "  3) 想换虚拟环境位置 → 设 WHITEBOARD_VENV 后重新运行本脚本。",
        file=sys.stderr,
    )
    return False


def main() -> None:
    check_only = "--check" in sys.argv
    py = ensure_venv(check_only)
    if py is None:
        if check_only:
            print("ENV_PY=")
            return
        sys.exit(1)

    missing: list[str] = []
    for import_name, pip_name in DEPS.items():
        if can_import(py, import_name):
            print(f"[ok] {pip_name}")
        else:
            print(f"[miss] {pip_name}")
            missing.append(pip_name)

    if missing:
        if check_only:
            print(f"\n[info] 缺 {len(missing)} 个依赖: {', '.join(missing)}")
            print("[info] 运行 python scripts/prepare_env.py 自动补齐")
            sys.exit(1)
        if not install(py, missing):
            sys.exit(1)

    print(f"\nENV_PY={py}")


if __name__ == "__main__":
    main()
