#!/usr/bin/env python3
"""
渲染 wrapper —— 在**不改 vendor 源码**的前提下调整渲染参数。

为什么需要它：
`vendor/render/` 是上游代码，SKILL.md 铁律「渲染器是上游代码，别改」。
但有些参数必须调（比如笔尖手太大），上游 CLI 没暴露对应开关
（`--hand-height` 不存在，只有 `target_hand_height` 这个 Config 字段）。

做法：import 上游模块 → **运行时改类属性** → 再调它的 main()。
源文件一个字都不动，行为完全可回退。

用法：
  python scripts/render_wb.py <image> <annotation> <output> <hand.png> [上游参数...]

  --hand-height N   笔尖手素材的目标高度像素（上游默认 493，明显偏大）
  --canvas-hex HEX  画布底色（风格模板的 background，默认米黄 #F5EBD7）
  --ink-threshold N 墨迹判定阈值（上游 Config.ink_threshold，默认 10）。
                    彩色平涂风格需调大（深色填充块不算墨迹）。
  其余参数原样透传给 render_stream_whiteboard.py
"""
from __future__ import annotations

import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
VENDOR_RENDER = SCRIPT_DIR.parent / "vendor" / "render"

if str(VENDOR_RENDER) not in sys.path:
    sys.path.insert(0, str(VENDOR_RENDER))


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # 剥掉自己的参数，剩下的原样透传
    hand_height = None
    canvas_hex = None
    ink_threshold = None
    i = 0
    passthrough = []
    while i < len(argv):
        a = argv[i]
        if a == "--hand-height":
            i += 1
            if i >= len(argv):
                print("[err] --hand-height 需要一个数值", file=sys.stderr)
                return 1
            hand_height = int(argv[i])
        elif a.startswith("--hand-height="):
            hand_height = int(a.split("=", 1)[1])
        elif a == "--canvas-hex":
            i += 1
            if i >= len(argv):
                print("[err] --canvas-hex 需要一个色值", file=sys.stderr)
                return 1
            canvas_hex = argv[i]
        elif a.startswith("--canvas-hex="):
            canvas_hex = a.split("=", 1)[1]
        elif a == "--ink-threshold":
            i += 1
            if i >= len(argv):
                print("[err] --ink-threshold 需要一个数值", file=sys.stderr)
                return 1
            ink_threshold = int(argv[i])
        elif a.startswith("--ink-threshold="):
            ink_threshold = int(a.split("=", 1)[1])
        elif a == "--bare-tip" or a.startswith("--bare-tip="):
            # 🔴 2026-12-11 用户定：笔尖手是固定标配，不允许关闭。
            #    vendor 里这个开关已删除（传了 argparse 会报错），
            #    这里再拦一道，给出人话报错，避免出一版没手的片。
            print("[err] --bare-tip 已废弃：笔尖手是固定标配，不允许关闭。"
                  "（2026-12-11 用户定）", file=sys.stderr)
            return 1
        else:
            passthrough.append(a)
        i += 1

    import render_stream_whiteboard as R  # noqa: E402

    # 画布底色（风格模板）—— 跟 hand_height 一样用 dataclasses.replace，
    # 不改 vendor 源码。
    if canvas_hex is not None:
        import dataclasses
        orig_build_c = R._build_cfg

        def _patched_build_c(args, _orig=orig_build_c, _hex=canvas_hex):
            return dataclasses.replace(_orig(args), canvas_hex=_hex)

        R._build_cfg = _patched_build_c
        print(f"[render] 画布底色 → {canvas_hex}", file=sys.stderr)

    # 🔴 2026-12-11：彩色平涂风格的图，深色填充块会被当「墨迹」
    #    → 墨迹占比 10.6~15.9%，远超 10% 上界 → 闸门全挂。
    #    ink_threshold 越大 → 只有更深的像素算墨迹 → 大色块不算。
    #    同样用 dataclasses.replace，不动 vendor。
    if ink_threshold is not None:
        import dataclasses
        orig_build_t = R._build_cfg

        def _patched_build_t(args, _orig=orig_build_t, _t=ink_threshold):
            return dataclasses.replace(_orig(args), ink_threshold=_t)

        R._build_cfg = _patched_build_t
        print(f"[render] 墨迹阈值 → {ink_threshold}", file=sys.stderr)

    if hand_height is not None:
        # ⚠️ **两个坑都踩过**：
        #   1. 改类属性 `Config.target_hand_height` **无效** ——
        #      dataclass 生成 `__init__` 时把默认值固化进了函数签名。
        #   2. 改实例属性也**无效** —— `sr.Config` 是 frozen dataclass
        #      （FrozenInstanceError）。
        # 正确做法：`dataclasses.replace()` 造一个新实例。
        # 仍然不动 vendor 源文件 —— 只是运行时替换模块属性。
        import dataclasses

        orig_build = R._build_cfg

        def _patched_build(args, _orig=orig_build, _h=hand_height):
            return dataclasses.replace(_orig(args), target_hand_height=_h)

        R._build_cfg = _patched_build
        print(f"[render] 笔尖手高度 → {hand_height}px", file=sys.stderr)

    return R.main(passthrough)


if __name__ == "__main__":
    raise SystemExit(main())
