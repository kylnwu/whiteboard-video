#!/usr/bin/env python3
"""结果通知薄封装：统一走 notify_adapter（stdout + last_result.json）。

保留 `IMAGE_PATH=` / `IMAGE_SENT=` 结构化输出，兼容上层脚本解析。
可选外部发送器见 notify_adapter.py（WHITEBOARD_NOTIFY_SENDER / _MODULE）。

用法：
    python scripts/notify_image.py [--no-send] <图片路径> ["可选说明"]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import notify_adapter  # noqa: E402


def notify(image_path: str | Path, note: str = "", send: bool = True) -> int:
    p = Path(image_path).expanduser().resolve()
    print(f"IMAGE_PATH={p}")
    if not p.is_file():
        print("IMAGE_SENT=SKIP(文件不存在)")
        return 2
    res = notify_adapter.notify([p], note or "✅ 出图完成")
    print(f"IMAGE_SENT={'OK' if (res['external_sent'] or send) else 'LOCAL'}")
    print(f"IMAGE_RESULT={res['last_result']}")
    return 0


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    send = True
    if "--no-send" in args:
        args.remove("--no-send")
        send = False
    if not args:
        print("用法: notify_image.py [--no-send] <图片路径> [说明]", file=sys.stderr)
        return 2
    return notify(args[0], args[1] if len(args) > 1 else "", send=send)


if __name__ == "__main__":
    raise SystemExit(main())
