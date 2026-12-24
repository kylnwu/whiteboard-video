#!/usr/bin/env python3
"""
baoyu-image-gen 调用 wrapper（**不修改 baoyu 源码**）。

背景：
用户要求「参考 baoyu-skills 里适合的绘图技能来生图，但 base_url 和 api_key
要改成 token_plan 专属的，不要直接改 baoyu-skills 的源码，
要新建一个调用的脚本来修改」。

可行性（已实测）：
baoyu-image-gen 的 dashscope provider 请求路径是
    `${DASHSCOPE_BASE_URL}/api/v1/services/aigc/multimodal-generation/generation`
**跟 token-plan 的图像端点完全一致**，且 key/base_url 都从环境变量读
（`DASHSCOPE_API_KEY` / `DASHSCOPE_BASE_URL`）。
所以**只要用环境变量覆盖，就能直接复用 baoyu 的 provider**，
一个字的源码都不用动。

本脚本做三件事：
  1. 从统一配置 ~/.whiteboard-video/config.json 取 token-plan 的 key + host
  2. 设 DASHSCOPE_BASE_URL / DASHSCOPE_API_KEY 环境变量
  3. 调 bun 跑 baoyu 的 main.ts

⚠️ 关键：.env 里原本的 `DASHSCOPE_BASE_URL` 指向的是**付费 maas**
（compatible-mode/v1），不是图像端点。本脚本必须用 token-plan 的 host 覆盖它，
否则请求会打到付费端点 —— 而付费 key 调图像端点会 403 FreeTierOnly。

用法：
  python scripts/gen_image_baoyu.py --prompt "..." --out a.png [--size 1080x1920]
  python scripts/gen_image_baoyu.py --batch specs.txt --outdir work/images
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

# 统一配置中心（单一事实来源）
import wb_config  # noqa: E402

# ── baoyu 生图脚本位置 ──
# 使用本 skill 目录内的副本（vendor/baoyu-image-gen/），整个包自包含
SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_BAOYU_DIR = SKILL_DIR / "vendor" / "baoyu-image-gen"
DEFAULT_MODEL = "qwen-image-3.0-pro"


def find_baoyu_dir() -> Path:
    """找 baoyu-image-gen 目录（本 skill 内的自包含副本）。"""
    cands = [DEFAULT_BAOYU_DIR, Path(os.environ.get("WHITEBOARD_BAOYU_DIR", "") or "")]
    for c in cands:
        if c and (c / "scripts" / "main.ts").exists():
            return c
    raise SystemExit(
        "[err] 找不到 baoyu-image-gen 目录（需要 scripts/main.ts）。\n"
        f"      找过：{DEFAULT_BAOYU_DIR}\n"
        "      可用 WHITEBOARD_BAOYU_DIR 指定外部路径。")


def find_bun() -> str:
    bun = shutil.which("bun")
    if bun:
        return bun
    env_bun = os.environ.get("WHITEBOARD_BUN", "").strip()
    if env_bun and Path(env_bun).exists():
        return env_bun
    raise SystemExit(
        "[err] 找不到 bun。baoyu-image-gen 是 TypeScript，需要 bun 运行。\n"
        "      安装：https://bun.sh  ，或设 WHITEBOARD_BUN 指向 bun 可执行文件。")


def token_plan_env() -> dict[str, str]:
    """
    构造指向 token-plan 的环境变量。

    ⚠️ **必须覆盖 DASHSCOPE_BASE_URL**：
    config.json 的 tts.base_url 指向付费 DashScope，不是图像端点。
    """
    cfg = wb_config.image_config()
    key = cfg["api_key"]
    base = cfg["base_url"]
    if not key:
        raise SystemExit("[err] 找不到出图 key：" + str(wb_config.config_path()))
    if not base:
        raise SystemExit("[err] 找不到出图 base_url：" + str(wb_config.config_path()))

    host = wb_config.strip_app_path(base)
    return {
        "DASHSCOPE_BASE_URL": host,
        "DASHSCOPE_API_KEY": key,
        "DASHSCOPE_IMAGE_MODEL": DEFAULT_MODEL,
    }


def run_baoyu(prompt: str, out: Path, size: str, model: str,
              extra_env: dict[str, str] | None = None) -> None:
    baoyu = find_baoyu_dir()
    bun = find_bun()
    env = dict(os.environ)
    env.update(token_plan_env())
    if extra_env:
        env.update(extra_env)

    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        bun, str(baoyu / "scripts" / "main.ts"),
        "--provider", "dashscope",
        "--model", model,
        "--prompt", prompt,
        "--image", str(out),
        "--size", size,
    ]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        print(r.stdout[-2000:], file=sys.stderr)
        print(r.stderr[-2000:], file=sys.stderr)
        raise SystemExit(f"[err] baoyu 出图失败（退出码 {r.returncode}）")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="通过 baoyu-image-gen 出图（走 token-plan）")
    p.add_argument("--prompt", help="提示词")
    p.add_argument("--out", help="输出图片")
    p.add_argument("--size", default="1080*1920", help="尺寸 width*height")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--batch", help="批量规格文件，每行 prompt::out[::size]")
    p.add_argument("--outdir", help="批量输出目录")
    args = p.parse_args(argv)

    if args.batch:
        outdir = Path(args.outdir or "work/images")
        outdir.mkdir(parents=True, exist_ok=True)
        lines = [l.strip() for l in
                 Path(args.batch).read_text(encoding="utf-8").splitlines()
                 if l.strip() and not l.strip().startswith("#")]
        for i, line in enumerate(lines, 1):
            parts = line.split("::")
            if len(parts) < 2:
                raise SystemExit(f"[err] batch 行格式错误: {line}")
            prompt, name = parts[0], parts[1]
            size = parts[2] if len(parts) > 2 else args.size
            dest = outdir / name
            print(f"[{i}/{len(lines)}] baoyu 出图 -> {dest} ({size})", file=sys.stderr)
            run_baoyu(prompt, dest, size, args.model)
            print(f"  [ok] {dest}", file=sys.stderr)
        return 0

    if not args.prompt or not args.out:
        raise SystemExit("[err] 需要 --prompt 和 --out")
    run_baoyu(args.prompt, Path(args.out), args.size, args.model)
    print(f"[ok] {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
