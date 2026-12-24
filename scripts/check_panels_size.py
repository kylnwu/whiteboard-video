#!/usr/bin/env python3
"""
panel 子图尺寸体检。

为什么需要这个脚本：
`gen_image.py` 在**出图时**会校验尺寸（不符就用主模型重试）。
但 `--reuse-panels` 路径**不重新出图**，所以尺寸没人把关 ——
一张 1024×1024 的方图混进 9:16 的工作目录，拼贴时会被等比缩放居中、
上下各留 162px 白边（占 21%），主体被压小，而画面看着「什么都没错」。

⚠️ fallback 模型（wan2.7-image-pro）无视 size 参数，9:16 请求会回方图。
所以这个体检在复用素材前必跑。

用法：
    python scripts/check_panels_size.py work/demo/images/panels
    python scripts/check_panels_size.py work/demo/images/panels --strict
    python scripts/check_panels_size.py work/demo/images/panels --expect 1080x1920

退出码：0 = 全部合规；1 = 有不合规（--strict 下才非 0）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def parse_size(text: str) -> tuple[int, int]:
    w, _, h = text.lower().partition("x")
    return int(w), int(h)


def main() -> int:
    ap = argparse.ArgumentParser(description="panel 子图尺寸体检")
    ap.add_argument("panels_dir", help="panel 目录（如 work/demo/images/panels）")
    ap.add_argument("--expect", default="1080x1920",
                    help="期望尺寸，默认 1080x1920（9:16 竖版）")
    ap.add_argument("--strict", action="store_true",
                    help="有不合规就以退出码 1 结束")
    args = ap.parse_args()

    d = Path(args.panels_dir)
    if not d.is_dir():
        print(f"[err] 目录不存在: {d}", file=sys.stderr)
        return 2

    exp_w, exp_h = parse_size(args.expect)
    files = sorted(d.glob("*.png"))
    if not files:
        print(f"[err] 目录里没有 png: {d}", file=sys.stderr)
        return 2

    try:
        from PIL import Image
    except ImportError:
        print("[err] 需要 Pillow：.venv/bin/python scripts/check_panels_size.py ...",
              file=sys.stderr)
        return 2

    bad = []
    for f in files:
        try:
            with Image.open(f) as im:
                w, h = im.size
        except Exception as e:  # noqa: BLE001
            bad.append((f.name, f"读取失败: {e}"))
            continue
        if (w, h) != (exp_w, exp_h):
            bad.append((f.name, f"{w}x{h}"))

    print(f"共 {len(files)} 张，期望 {exp_w}x{exp_h}")
    if not bad:
        print("✓ 全部合规")
        return 0

    print(f"✗ {len(bad)} 张不合规:")
    for name, why in bad:
        print(f"    {name}  {why}")
    print("\n修法：")
    print("  1) 单独重出这几张（batch 规格第 3 段比例写 9:16）")
    print("  2) 或从别处拷一张同尺寸的（方图可用 ffmpeg 居中裁切救回）")
    print("  3) 重出后必须重新拼贴 + 重新标注（坐标跟着新拼贴走）")
    return 1 if args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
