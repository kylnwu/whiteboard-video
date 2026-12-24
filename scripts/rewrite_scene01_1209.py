#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
幕1 三格提示词重写 —— 2026-12-09 用户审图后指正

> 用户反馈（节选）：
> 「格1点3个人说话文字都是英文，qwen3-image-pro是支持中文显示的，
>   以后画面中需要显示文字的都一律提交中文文字给大模型。」
> 「格2的问题是画面太空了，秤指针在地位，不应该在0位置，而且在地位是一个静止状态，
>   可以在秤的刻度里画上从高位到低位，带箭头指示的两个指针，表示一个动态变化的过程，
>   而且秤上完全可以再画一个人，站在秤上，看到数值在变小的场景。
>   我说的"环境细节"你还是没有理解，没有在提示词里体现。」
> 「格3也应该是画一个人体，双臂和双腿变细，肱二头肌部位和大腿部位画一条虚线在外面，
>   表示变瘦了。然后旁边放一块肉和一杯水，表示减掉的都是肌肉和水份。」

🔴 本次确立的提示词标准（后续 48 格照此执行）：
  ① environment 必须是**有物件有材质有质感**的具体场景，不能是
     "a plain cream paper background"
  ② background 要写到**远景有什么 + 光从哪来**
  ③ lighting 必须写**光源方向 + 阴影落向 + 阴影软硬 + 接触阴影**
  ④ 画面里要出现的文字 → 必须把**中文原文**写进 text_zh
  ⑤ 过程类画面 → 必须画出**动态**（两个位置 + 箭头），不能只画静态结果

用法：
  python scripts/rewrite_scene01_1209.py --work $W [--dry-run]
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

# 幕1 三格的新 D 块内容（完整替换）
NEW_CELLS: dict[tuple[int, int], list[tuple[str, str]]] = {

    (1, 1): [
        ('subject="three different adults drawn side by side on cream paper: a young woman, a man in his forties and a woman in her sixties, each with a lifelike human face and a drawn speech bubble above the head, with a bathroom scale standing on the floor beside them and an empty dinner plate on a low table in front, drawn as a flat sketch on cream paper"',
         'subject="three different adults drawn side by side on cream paper, each with a lifelike human face: a young woman in her late twenties with shoulder-length black hair in a cream jumper, a man in his forties with short cropped hair in a grey t-shirt and jeans, and a woman in her sixties with short grey hair in a muted blue cardigan. Each person has a hand-drawn rounded speech bubble floating above their head. A round bathroom floor scale stands on the floor to the left and a low wooden coffee table with an empty dinner plate sits in front of them"'),
        ('action="the three adults each talking with a different expression while their three drawn speech bubbles float above them, the scale needle staying still at the same mark and the empty plate sitting untouched"',
         'action="the three adults are talking at the same time with three different expressions: the young woman shrugs with both palms turned up and her eyebrows raised, the man in his forties scratches the back of his head with a puzzled grimace, the older woman waves one hand dismissively with her mouth turned down. The scale needle stays still on the same mark and the empty plate on the table is untouched"'),
        ('posture="the three adults standing upright facing the viewer, the young woman shrugging with open hands, the man in his forties looking puzzled with one hand on his hip, the older woman shaking her head"',
         'posture="the three adults stand upright facing the viewer, the young woman with her weight on one hip and both hands open, the man in his forties with one hand on his hip and the other at the back of his head, the older woman standing straight with one hand raised in a dismissive wave"'),
        ('relationship="each speech bubble belongs to the person directly beneath it as that person\'s own complaint, with the scale and the empty plate shared beside all three"',
         'relationship="each speech bubble sits directly above the person it belongs to, a short tail pointing down to that person\'s mouth, so each bubble reads as that person\'s own complaint; the scale and the empty plate are shared props beside all three"'),
        ('environment="a flat cream paper surface as the ground plane, with one thin hand-drawn horizontal baseline rule running under the main subject and a small blank rectangular label card lying beside it"',
         'environment="a domestic living room corner drawn in ink and colour on cream paper: a low wooden coffee table with visible grain and a rounded edge, a woven floor basket beside it with a folded cloth over the rim, a pair of house slippers on the floor, and a skirting board running along the base of the back wall. A round bathroom floor scale with a white dial face stands on the floor at the left"'),
        ('background="the far background is empty cream paper with a faint horizontal guide line crossing it and a subtle smudged paper texture, nothing else competing for attention so the main subject stays the only focus"',
         'background="the far background is a plain wall with a small light-switch plate and one soft-edged rectangular window on the upper left, the wall kept flat and uncluttered with only a subtle smudged paper texture, so the three figures and their speech bubbles stay the focus"'),
        ('lighting="soft even daylight from the upper left, gentle short shadows to the lower right, no hard contrast, no spotlight"',
         'lighting="soft daylight entering from the window on the upper left, casting gentle short shadows to the lower right of each person, a faint shadow under the coffee table and the woven basket, and a soft contact shadow where each foot meets the floor; no harsh contrast and no dramatic spotlight"'),
        ('shot="medium shot, eye level"',
         'shot="medium shot, eye level, the three people framed from the knees up"'),
        ('emotion_visual="a slightly worried expression, brows drawn together, calm flat sketch lighting"',
         'emotion_visual="three distinct everyday expressions of frustration and puzzlement, brows drawn, mouths mid-sentence, no exaggerated cartoon faces"'),
        ('text_zh=""',
         'text_zh="the young woman\'s speech bubble contains the handwritten Chinese text 「我喝水都能胖」, the man\'s speech bubble contains the handwritten Chinese text 「我好久不吃饭了体重还是不动」, and the older woman\'s speech bubble contains the handwritten Chinese text 「我可能就是易胖体质吧」"'),
        ('meaning="是不是总能听到这样的话“我喝水都能胖，怎么办啊”，“我已经好久都不吃饭了，但是我的体重就是不动”，“我可能就是易胖体质吧”——三个不同的人各说各的抱怨，一个共同的问题"',
         'meaning="是不是总能听到这样的话“我喝水都能胖，怎么办啊”，“我已经好久都不吃饭了，但是我的体重就是不动”，“我可能就是易胖体质吧”——三个不同的人各说各的抱怨，气泡里是中文原话，一个共同的问题"'),
        ('carrier="三个各说各话的人、三个对话气泡、体重秤、空餐盘"',
         'carrier="三个各说各话的人、三个写着中文的对话气泡、体重秤、空餐盘"'),
    ],

    (1, 2): [
        ('subject="a bathroom floor scale with a round dial and a needle, standing on a tiled bathroom floor"',
         'subject="a round bathroom floor scale drawn large in the centre of the cell, its big white dial face marked with a numbered scale around the rim and a glass cover over it. A man in his forties with short cropped hair, wearing a plain grey t-shirt and shorts, stands barefoot on the scale platform, seen from a low three-quarter angle"'),
        ('action="the scale needle staying still at the same mark"',
         'action="TWO needles are drawn on the same dial: one solid dark needle resting low on the dial around the 65 mark, and one pale ghosted needle resting high around the 78 mark, with a curved arrow drawn sweeping down from the high ghost needle to the low solid needle so the falling value is shown as a movement. The man stands on the scale looking down at the dial with a slightly tense, resigned expression, one hand resting on his own hip"'),
        ('posture="the figure standing upright on the scale, shoulders slightly slumped"',
         'posture="the man stands barefoot and upright on the scale with his shoulders slightly slumped, his chin tipped down to look at the dial, his weight shifting onto one leg"'),
        ('relationship="the scale under the man\'s feet is the only object that matters, the dial reads the number his body has dropped to"',
         'relationship="the man\'s feet are planted on the scale platform and his eyes are on the dial, so the two needles and the arrow on the dial read as the change happening to his own body"'),
        ('environment="a tiled bathroom floor with a plain wall behind"',
         'environment="a tiled bathroom corner: square pale floor tiles with clear grout lines running to the back, the chrome edge of a bath mat at the left, the base of a white ceramic sink at the right edge, and a folded towel hanging on a small wall hook"'),
        ('background="the far background is the plain tiled wall with a faint horizontal grout line and a soft smudged paper texture"',
         'background="the far background is a plain tiled wall with one horizontal grout line and a soft smudged paper texture, plus a small frosted window at the upper left corner letting in pale daylight"'),
        ('lighting="soft even daylight from the upper left, gentle short shadows to the lower right, no hard contrast, no spotlight"',
         'lighting="soft daylight coming in from the frosted window at the upper left, throwing a soft-edged shadow of the man and the scale body to the lower right across the tiles, a bright contact shadow directly under the scale base and under each bare foot, a faint sheen reflection on the chrome bath mat and a soft glare on the dial glass"'),
        ('shot="medium shot, eye level"',
         'shot="low three-quarter view from just above floor level, the dial face large and readable in the upper half of the cell"'),
        ('emotion_visual="a slightly worried expression, brows drawn together, calm flat sketch lighting"',
         'emotion_visual="a quiet resigned expression, the man looking down at the dial with lips pressed together and shoulders down"'),
        ('meaning="你真不吃的那几天，体重肯定会掉的——秤指针落在低位"',
         'meaning="你真不吃的那几天，体重肯定会掉的——人站在秤上，刻度盘上两个指针从高位落到低位，箭头说明数值在往下走"'),
        ('carrier="体重秤、指针"',
         'carrier="站在体重秤上的人、刻度盘上的高低两个指针、向下的弧形箭头、浴室环境"'),
    ],

    (1, 3): [
        ('subject="a white plate holding a slab of red lean meat and a clear glass filled with water, on a table beside a bathroom floor scale"',
         'subject="a full-body human figure drawn front-on, the upper arms and the thighs drawn noticeably thinner than normal, and OUTSIDE each upper arm and each thigh a dashed outline in the same red colour marking the fuller shape that limb used to have. Beside the figure, a white plate holding a slab of red lean meat and a clear glass filled with water"'),
        ('action="the meat and water sitting untouched beside the thinning figure"',
         'action="the figure stands with the arms slightly away from the sides so the dashed outlines read clearly against the paper, the head drawn small and the chest hollowed, one hand resting on the edge of the white plate and the other hanging beside the glass of water, showing what the lost weight actually was: muscle and water"'),
        ('posture="the figure standing upright, arms held slightly away from the body"',
         'posture="the figure stands upright and front-on with both arms held a little away from the body and the hands relaxed, the legs close together, the whole pose looking thin rather than sickly"'),
        ('relationship="the dashed red outlines sit outside the real limbs to show the shape that has been lost, while the meat and the glass of water sit beside the figure as the things that were lost"',
         'relationship="each dashed red outline sits just outside the matching upper arm or thigh, so the gap between the solid limb and the dashed line shows exactly how much muscle is gone, and the plate of meat and the glass of water sit right next to the figure as the muscle and the water that were lost"'),
        ('environment="a table surface in a simple room"',
         'environment="a simple bedroom corner: a drawn wooden floor board line running across, the edge of a bed with a folded blanket at the left, a pair of slippers on the floor, and a small bedside surface where the plate and the glass stand"'),
        ('background="the far background is a plain wall with a soft smudged paper texture, kept empty so the main subject stays the focus"',
         'background="the far background is a plain wall with a soft smudged paper texture and one faint horizontal guide line high up, kept sparse so the figure and the dashed outlines stay the focus"'),
        ('lighting="soft even daylight from the upper left, gentle short shadows to the lower right, no hard contrast, no spotlight"',
         'lighting="soft daylight from the upper left, casting a soft-edged shadow of the figure to the lower right on the floor, a short soft shadow under the plate and under the glass, and gentle shading inside the upper arms and thighs so their reduced volume is readable"'),
        ('shot="medium shot, eye level"',
         'shot="straight on full-body front view, the whole figure from head to feet inside the cell"'),
        ('emotion_visual="a calm matter-of-fact explanation, no self-pity"',
         'emotion_visual="a calm matter-of-fact look on the figure\'s face, plain and untroubled, no distress"'),
        ('meaning="掉的更多的是水份和肌肉。当然，体重不掉的话，那你肯定是吃零食了，只是三餐没有正经吃而已，这不叫“真不吃”啊！"',
         'meaning="掉的更多的是水份和肌肉——人体双臂双腿都变细，肱二头肌和大腿外侧画出原来的虚线轮廓，旁边一块肉和一杯水说明减掉的是什么"'),
        ('carrier="白盘、瘦肉、玻璃杯、体重秤"',
         'carrier="四肢变细的人体、肱二头肌和大腿外侧的红色虚线轮廓、一盘红瘦肉、一杯满水"'),
    ],
}


def _build_block(sc: int, pc: int) -> str:
    """从 NEW_CELLS 生成一个完整的 dict 块文本。"""
    pairs = NEW_CELLS[(sc, pc)]
    lines = [" dict("]
    for old, new in pairs:
        # new 形如 field="value"  或 field="value",
        m = re.match(r'^(\w+)="(.*)"(,?)$', new, re.S)
        assert m, new[:60]
        field, val = m.group(1), m.group(2)
        lines.append(f'  {field}="{val}",')
    lines.append(" ),")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    dk = work / "design_v2.py"
    src = dk.read_text(encoding="utf-8")
    lines = src.split("\n")

    # 定位 D[1] = [ ... ] 块
    start = None
    for i, l in enumerate(lines):
        if re.match(r"^D\[1\] = \[$", l):
            start = i
            break
    if start is None:
        print("[err] 找不到 D[1] 块")
        return 2
    end = None
    depth = 0
    for j in range(start, len(lines)):
        depth += lines[j].count("[") - lines[j].count("]")
        if j > start and depth == 0:
            end = j
            break
    if end is None:
        print("[err] D[1] 块没闭合")
        return 2

    old_block = lines[start + 1:end]
    new_block = []
    for pc in (1, 2, 3):
        new_block.extend(_build_block(1, pc).split("\n"))
    lines[start + 1:end] = new_block

    new_src = "\n".join(lines)
    ast.parse(new_src)
    print(f"✓ D[1] 整块替换：旧 {len(old_block)} 行 → 新 {len(new_block)} 行")

    if args.dry_run:
        print("[dry-run] 不写盘")
        return 0
    dk.write_text(new_src, encoding="utf-8")
    print(f"→ 已写 {dk}")
    print("   下一步：跑 design_v2.py → 各关卡 → approve_prompts → 出图")
    return 0


if __name__ == "__main__":
    sys.exit(main())
