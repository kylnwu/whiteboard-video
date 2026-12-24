#!/usr/bin/env python3
"""whiteboard-video — 图片资源引导下载（纯标准库，不下代码、只补资源）。

SkillHub 发布包不接受图片文件，因此 4 张 PNG 不随包分发，
但所有代码中的相对路径引用保持不变：本脚本按 assets/manifest.json
把它们下载回原位置，并逐项校验 SHA-256 与字节数。

用法：
  python scripts/fetch_assets.py --check                 # 只检查，不联网
  python scripts/fetch_assets.py --base-url <资源根 URL>   # 从远程下载
  python scripts/fetch_assets.py --local-dir <目录>       # 从本地目录复制

远程模式 URL 规则：<base-url>/<manifest 中的 path>
可用环境变量 WHITEBOARD_ASSETS_BASE_URL 代替 --base-url。

退出码：0 = 全部就绪；1 = 校验失败/下载失败；2 = 缺少来源参数。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = SKILL_ROOT / "assets" / "manifest.json"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(path: Path, entry: dict) -> tuple[bool, str]:
    if not path.exists():
        return False, "缺失"
    actual_size = path.stat().st_size
    if actual_size != entry["bytes"]:
        return False, f"体积不符({actual_size} != {entry['bytes']})"
    actual_sha = sha256_of(path)
    if actual_sha != entry["sha256"]:
        return False, "SHA-256 不匹配"
    return True, "OK"


def download_one(url: str, dest: Path, entry: dict, retries: int = 2) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    last_err = ""
    for attempt in range(retries + 1):
        req_url = url
        if attempt > 0 and url.startswith(("http://", "https://")):
            sep = "&" if "?" in url else "?"
            req_url = f"{url}{sep}wb_cache={int(time.time())}_{attempt}"
        try:
            req = urllib.request.Request(req_url, headers={"User-Agent": "whiteboard-video-assets/1.0"})
            with urllib.request.urlopen(req, timeout=90) as resp, part.open("wb") as out:
                shutil.copyfileobj(resp, out)
            ok, why = verify(part, entry)
            if ok:
                os.replace(part, dest)
                return True
            last_err = why
            part.unlink(missing_ok=True)
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            last_err = str(e)
            part.unlink(missing_ok=True)
        if attempt < retries:
            time.sleep(1)
    print(f"  [err] {url} -> {last_err}", file=sys.stderr)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="whiteboard-video 图片资源引导下载")
    ap.add_argument("--check", action="store_true", help="只检查资源是否齐全且校验通过，不联网")
    ap.add_argument("--base-url", default="", help="资源根 URL（可用 WHITEBOARD_ASSETS_BASE_URL）")
    ap.add_argument("--local-dir", default="", help="从本地目录按相同相对路径复制")
    ap.add_argument("--force", action="store_true", help="已存在也重新获取")
    args = ap.parse_args()

    if not MANIFEST.exists():
        print(f"[err] 找不到资源清单: {MANIFEST}", file=sys.stderr)
        return 1
    entries = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
    base = (args.base_url or os.environ.get("WHITEBOARD_ASSETS_BASE_URL", "")).strip().rstrip("/")
    local_dir = Path(args.local_dir).expanduser() if args.local_dir else None

    if not args.check and not base and local_dir is None:
        print("[err] 缺少资源来源。三选一：", file=sys.stderr)
        print("  1) 设 WHITEBOARD_ASSETS_BASE_URL=<你的 GitHub Release 下载根 URL>", file=sys.stderr)
        print("  2) 运行 python scripts/fetch_assets.py --base-url <URL>", file=sys.stderr)
        print("  3) 运行 python scripts/fetch_assets.py --local-dir <本地素材目录>", file=sys.stderr)
        print("详见 references/setup-guide.md §5。", file=sys.stderr)
        return 2

    todo = []
    for entry in entries:
        dest = SKILL_ROOT / entry["path"]
        ok, why = verify(dest, entry)
        if ok:
            print(f"  [ok]   {entry['path']}")
            continue
        print(f"  [miss] {entry['path']} ({why})")
        todo.append(entry)

    if not todo:
        print("\nASSETS_READY=1")
        return 0

    if args.check:
        print(f"\nASSETS_MISSING={len(todo)}")
        print("→ 运行 python scripts/fetch_assets.py --base-url <资源根 URL> 补齐")
        return 1

    ok_count = 0
    for entry in todo:
        dest = SKILL_ROOT / entry["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        if local_dir is not None:
            src = local_dir / entry["path"]
            if not src.exists():
                print(f"  [err] 本地目录缺少 {src}", file=sys.stderr)
                continue
            shutil.copy2(src, dest)
            good, why = verify(dest, entry)
            print(f"  {'[ok]  ' if good else '[err] '} {entry['path']} ({why})")
            ok_count += int(good)
        else:
            url = f"{base}/{entry['path']}"
            if download_one(url, dest, entry):
                print(f"  [ok]   {entry['path']} (下载并校验通过)")
                ok_count += 1

    left = len(todo) - ok_count
    if left:
        print(f"\nASSETS_MISSING={left}", file=sys.stderr)
        return 1
    print("\nASSETS_READY=1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
