#!/usr/bin/env python3
"""
🔒 **出图死开关** —— 第一幕未获用户确认，禁止任何批量出图

用户反馈（2026-12-07）
------------------------
> 「第一幕的效果图必须发给我确认之后才能进行后续的批量生图。
>   这是一个死开关，绝对不允许跳过。」

为什么必须是脚本而不是口头纪律
------------------------------
「死开关」的含义是：**技术上不可能跳过**，不是「记得别跳过」。
所以这条规则必须落在代码里：
- agent 想批量 → 必须先跑探针 → 必须拿到用户确认 → 必须落盘签字
- 没签字就调批量 → **进程直接退出，一张图都出不了**
- 额度是真金白银，白烧 11 次额度 = 用户说的「白干 6 轮」

工作流
------
    ① 跑语义审查        check_semantic.py  → 不过不许出图
    ② 出第 1 幕探针      probe_scene.py --scene 1
    ③ 输出审图路径给用户确认   probe_scene.py --work $W --scene 1
    ④ 用户回复「可以/OK/继续」→ agent 落盘签字：
         python scripts/check_approval.py --work $W --approve \
             --confirmed-by "用户" --quote "原话引用"
    ⑤ 批量出图          probe_scene.py --batch-rest --from-scene 2
                         （内部强制检查 approval.json，没有就退出）

用法
----
```bash
# 查状态（只读）
.venv/bin/python scripts/check_approval.py --work $W

# 落盘签字（用户明确确认后）
.venv/bin/python scripts/check_approval.py --work $W --approve \
    --confirmed-by "用户" --quote "可以，就这个风格"

# 撤销签字（改图/改风格后必须撤销）
.venv/bin/python scripts/check_approval.py --work $W --revoke
```

退出码：0 = 有有效签字；1 = 无签字（禁止批量）；2 = 参数/文件错误。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

APPROVAL_FILE = "approval.json"

# 签字有效期：超过这个时间（小时），需重新确认
# （改了画风/分幕/提示词之后老早的确认就不算了）
DEFAULT_TTL_HOURS = 72.0


def approval_path(work: Path) -> Path:
    return work / APPROVAL_FILE


def load(work: Path) -> dict | None:
    p = approval_path(work)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def is_valid(work: Path, ttl_hours: float = DEFAULT_TTL_HOURS) -> tuple[bool, str]:
    """检查签字是否有效。返回 (是否有效, 说明)。"""
    data = load(work)
    if not data:
        return False, "没有签字文件（approval.json）—— 用户还没确认过第 1 幕探针图"
    if not data.get("approved"):
        return False, f"签字文件里 approved 不是 true：{data}"
    if not data.get("confirmed_by"):
        return False, "签字文件缺 confirmed_by"
    ts = data.get("approved_at_epoch")
    if not ts:
        return False, "签字文件缺 approved_at_epoch"
    age_h = (time.time() - float(ts)) / 3600.0
    if age_h > ttl_hours:
        return False, (f"签字已过期（{age_h:.0f} 小时 > {ttl_hours:.0f} 小时）—— "
                       f"改了画风/分幕/提示词之后必须重新请用户确认")
    # 指纹：签字时的分幕+提示词摘要变了 → 签字失效
    fingerprint = data.get("fingerprint")
    current = compute_fingerprint(work, data.get("confirmed_scene", 1) or 1)
    if fingerprint and current and fingerprint != current:
        return False, (f"被审批的那一幕（{data.get('confirmed_scene', 1)}）内容改过了"
                       f"（指纹 {fingerprint[:12]} → {current[:12]}）"
                       f"—— 改完必须重新请用户确认")
    return True, f"已由 {data.get('confirmed_by')} 确认（{age_h:.1f} 小时前）"


def compute_fingerprint(work: Path, scene: int = 1) -> str:
    """对「被审批的那一幕 + 风格」取指纹 —— 改了就失效。

    ⚠️ 2026-12-08 修正（原实现对整个文件取指纹）：
       原实现把 scenes.source.json + prompts.source.json 整份哈希，
       结果**改第 3 幕的提示词也会让第 1 幕的签字失效** ——
       而签字的语义是「用户看过并认可第 1 幕的图」。
       只要第 1 幕没变，其他幕怎么改都不该作废审批。

    所以：指纹只覆盖**第 1 幕的提示词 + 分幕信息 + 风格**。
    """
    import hashlib
    h = hashlib.sha256()
    # ① **全部 51 格的关键内容**（2026-12-11 修正）
    #   ⚠️ 原实现只覆盖「第 1 幕」—— 那是 2026-12-08 的设计（签字语义=
    #   「用户看过第 1 幕的图」）。但 2026-12-11 实际发生的事：
    #   **改了第 17 幕的提示词，第 1 幕指纹不变 ⇒ 签字没失效 ⇒ 出图放行**
    #   ⇒ 用户根本没看过新提示词就出了图。
    #   ⇒ 现在的语义是「用户看过并认可**这批要出的提示词**」⇒ 必须全覆盖。
    #   闸门要拦的是「改了没让用户看」，不是「改了第几幕」。
    src = work / "prompts.source.json"
    if src.exists():
        try:
            data = json.loads(src.read_text(encoding="utf-8"))
            for ent in (data.get("entries") or []):
                for pnl in (ent.get("panels") or []):
                    h.update(json.dumps(
                        {k: pnl.get(k) for k in
                         ("subject", "action", "posture", "relationship",
                          "environment", "background", "lighting",
                          "emotion_visual", "shot", "text_zh")},
                        ensure_ascii=False, sort_keys=True).encode("utf-8"))
                    h.update(b"|cell|")
                h.update(b"|scene|")
        except (OSError, json.JSONDecodeError, TypeError):
            h.update(src.read_bytes())
    # ② 第 1 幕的分幕信息（幕边界变了 = 画面内容变了）
    sc = work / "scenes.source.json"
    if sc.exists():
        try:
            data = json.loads(sc.read_text(encoding="utf-8"))
            scenes = data.get("scenes") or []
            if 0 < scene <= len(scenes):
                h.update(json.dumps(scenes[scene - 1], ensure_ascii=False,
                                    sort_keys=True).encode("utf-8"))
        except (OSError, json.JSONDecodeError, TypeError):
            h.update(sc.read_bytes())
    # ③ 风格
    sel = work / "style.selected.json"
    if sel.exists():
        h.update(sel.read_bytes())
    return h.hexdigest()


def cmd_status(work: Path) -> int:
    ok, why = is_valid(work)
    data = load(work)
    print("=" * 68)
    print("出图死开关 —— 第一幕确认签字")
    print("=" * 68)
    print(f"  work: {work}")
    print(f"  签字文件: {approval_path(work)}")
    if ok:
        print(f"  状态: ✅ {why}")
        print(f"  确认人: {data.get('confirmed_by')}")
        print(f"  引用: {data.get('quote', '')}")
        print()
        print("  → 可以批量出图")
        return 0
    print(f"  状态: 🔒 {why}")
    print()
    print("  → 禁止批量出图。流程：")
    print("    1. .venv/bin/python scripts/probe_scene.py --work $W --scene 1")
    print("    2. 把探针图发给用户，等用户明确确认")
    print("    3. .venv/bin/python scripts/check_approval.py --work $W \\")
    print("         --approve --confirmed-by \"用户\" --quote \"用户的原话\"")
    return 1


def cmd_approve(work: Path, confirmed_by: str, quote: str,
                scene: int, ttl_hours: float,
                note: str = "") -> int:
    # 探针图必须真的存在 —— 没出图就签字 = 空头支票
    probe_dir = work / "probe"
    if not probe_dir.exists() or not any(probe_dir.glob("scene-*.png")):
        print("[err] 还没有探针图 —— 签字必须基于真实存在的探针图", file=sys.stderr)
        print(f"      先跑 probe_scene.py --work {work} --scene {scene}", file=sys.stderr)
        return 2
    # 用户确认的必须是第 1 幕（用户的要求）
    if scene != 1:
        print(f"[err] 死开关只认第 1 幕探针图的确认（你传的是第 {scene} 幕）",
              file=sys.stderr)
        return 2
    if not confirmed_by.strip():
        print("[err] --confirmed-by 不能为空", file=sys.stderr)
        return 2
    if not quote.strip():
        print("[err] --quote 不能为空（记录用户确认时的原话，方便复盘）",
              file=sys.stderr)
        return 2

    data = {
        "approved": True,
        "confirmed_by": confirmed_by.strip(),
        "quote": quote.strip(),
        "confirmed_scene": scene,
        "approved_at_epoch": time.time(),
        "approved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "fingerprint": compute_fingerprint(work, scene or 1),
        "ttl_hours": ttl_hours,
    }
    # 🔴 2026-12-19 审计字段：重新签字时**必须**说明改了什么、为什么改。
    #   指纹覆盖全部 40 格 ⇒ 改任何一幕的提示词都会让签字失效（这是对的，
    #   闸门要拦的是「改了没让用户看」）。但重新签字时如果只留一句旧原话，
    #   账本上看不出「这次改的是哪几格」⇒ 复盘时无法判断这次授权覆盖了什么。
    #   ⇒ note 字段落盘「改了什么 + 依据」；quote 仍然是用户原话，不伪造。
    if note.strip():
        data["change_note"] = note.strip()
        data["change_note_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    approval_path(work).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ 已落盘签字 → {approval_path(work)}")
    print(f"   确认人: {data['confirmed_by']}")
    print(f"   引用: {data['quote']}")
    print(f"   指纹: {data['fingerprint'][:16]}")
    if data.get("change_note"):
        print(f"   变更说明: {data['change_note']}")
    print()
    print("   → 现在可以批量出图了")
    return 0


def cmd_revoke(work: Path) -> int:
    p = approval_path(work)
    if p.exists():
        p.unlink()
        print(f"✅ 已撤销签字 → {p}")
        return 0
    print("[warn] 本来就没有签字")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="出图死开关（第一幕确认签字）")
    ap.add_argument("--work", required=True)
    ap.add_argument("--approve", action="store_true", help="落盘签字")
    ap.add_argument("--revoke", action="store_true", help="撤销签字")
    ap.add_argument("--confirmed-by", default="", help="确认人")
    ap.add_argument("--quote", default="", help="用户确认时的原话")
    ap.add_argument("--note", default="",
                    help="重新签字时说明改了什么/为什么改（落盘审计用）")
    ap.add_argument("--scene", type=int, default=1, help="被确认的幕号（只认第1幕）")
    ap.add_argument("--ttl-hours", type=float, default=DEFAULT_TTL_HOURS)
    args = ap.parse_args(argv)

    work = Path(args.work)
    if not work.exists():
        print(f"[err] work 目录不存在: {work}", file=sys.stderr)
        return 2

    if args.approve:
        return cmd_approve(work, args.confirmed_by, args.quote,
                           args.scene, args.ttl_hours, args.note)
    if args.revoke:
        return cmd_revoke(work)
    return cmd_status(work)


if __name__ == "__main__":
    raise SystemExit(main())
