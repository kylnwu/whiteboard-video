#!/usr/bin/env python3
"""跨平台结果通知适配器（默认 stdout + last_result.json，不依赖任何 IM 平台）。

设计：
  - 默认行为：把结果的**绝对路径 / 尺寸 / 体积 / 说明**打印到 stdout，
    并写入 last_result.json，供 WorkBuddy / AI 直接展示给用户。
  - 可选外部发送：设置 WHITEBOARD_NOTIFY_SENDER 为命令模板，
    其中 {path} 会被替换为文件绝对路径。例如：
        WHITEBOARD_NOTIFY_SENDER='my-sender --file {path}' python scripts/...
    或设置 WHITEBOARD_NOTIFY_MODULE 为 Python 模块名，要求模块提供
    send(paths: list[str], note: str) -> None。

不硬编码任何 chat_id、个人目录或第三方平台凭证。
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

MAX_SEND_MB = 30  # 通用 IM 传输参考上限，仅作提示，不写死平台行为


def file_info(path: Path) -> dict:
    info: dict = {
        "path": str(path.resolve()),
        "name": path.name,
        "exists": path.is_file(),
        "bytes": path.stat().st_size if path.is_file() else 0,
        "size_mb": round(path.stat().st_size / 1024 / 1024, 2) if path.is_file() else 0,
    }
    if path.is_file() and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        try:
            from PIL import Image  # noqa: PLC0415
            with Image.open(path) as im:
                info["width"], info["height"] = im.size
        except Exception:  # noqa: BLE001
            pass
    return info


def write_last_result(paths: list[Path], note: str = "", out_dir: Path | None = None) -> Path:
    """写 last_result.json（默认写到第一个文件的父目录）。"""
    target_dir = out_dir or (paths[0].parent if paths else Path.cwd())
    target_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "note": note,
        "files": [file_info(p) for p in paths],
    }
    dest = target_dir / "last_result.json"
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dest


def _external_send(paths: list[Path], note: str) -> bool:
    cmd_tpl = os.environ.get("WHITEBOARD_NOTIFY_SENDER", "").strip()
    if cmd_tpl:
        for p in paths:
            cmd = shlex.split(cmd_tpl.replace("{path}", str(p.resolve())))
            if not cmd:
                continue
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[warn] 外部通知发送失败: {r.stderr.strip()[:300]}", file=sys.stderr)
                return False
        return True
    mod_name = os.environ.get("WHITEBOARD_NOTIFY_MODULE", "").strip()
    if mod_name:
        import importlib  # noqa: PLC0415
        mod = importlib.import_module(mod_name)
        mod.send([str(p.resolve()) for p in paths], note)
        return True
    return False


def notify(paths: list[Path] | Path, note: str = "", out_dir: Path | None = None) -> dict:
    """通知结果：默认 stdout + last_result.json；可选外部发送器。"""
    items = [paths] if isinstance(paths, (str, Path)) else list(paths)
    items = [Path(p) for p in items]
    infos = [file_info(p) for p in items]
    last = write_last_result(items, note, out_dir)
    sent = _external_send(items, note) if (os.environ.get("WHITEBOARD_NOTIFY_SENDER")
                                          or os.environ.get("WHITEBOARD_NOTIFY_MODULE")) else False

    print("[notify] 结果文件：")
    for it in infos:
        dim = f"  {it['width']}x{it['height']}" if it.get("width") else ""
        over = f"  ⚠️ >{MAX_SEND_MB}MB，建议直接给路径或另存传输版" if it["size_mb"] > MAX_SEND_MB else ""
        print(f"  - {it['path']}{dim}  {it['size_mb']}MB{over}")
    if note:
        print(f"[notify] 说明：{note}")
    print(f"[notify] 清单：{last.resolve()}")
    if sent:
        print("[notify] 已调用外部发送器")
    return {"files": infos, "last_result": str(last.resolve()), "external_sent": sent}


def main(argv=None) -> int:
    import argparse  # noqa: PLC0415
    p = argparse.ArgumentParser(description="跨平台结果通知（默认 stdout + last_result.json）")
    p.add_argument("paths", nargs="+", help="要通知的文件路径")
    p.add_argument("--note", default="", help="附加说明")
    args = p.parse_args(argv)
    notify([Path(x) for x in args.paths], args.note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
