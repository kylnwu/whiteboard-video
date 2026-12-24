#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
语义修正 —— 2026-12-09 用户指正

> 用户反馈：「我对原文案中的"取肌肉""拆肌肉"等这一类词语的理解还是不对，
>   "取肌肉""炒肌肉"是指把肌肉分解掉提供给身体里的其他地方使用，
>   不是真的取出体外，不是用"刀"等工具割下来，
>   是身体自身把肌肉分解成氨基酸，明白了吗？」

🔴 修正后的统一原则：
  「取/拆/砍/消耗肌肉」= **身体把自身肌肉里的蛋白质分解成氨基酸，
                          在体内运到需要的地方用**
  ✅ 肌肉变细/变小 + 小碎片在**体内**沿箭头流动
  ❌ 抽出体外、刀割、剪切、被挖走一块、碎片飞离身体

用法：
  python scripts/fix_semantics_1209.py --work $W [--dry-run]
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

# (幕, 格) → [(old, new), ...]
FIXES: dict[tuple[int, int], list[tuple[str, str]]] = {

    # ── 幕1格1：原文只是三句抱怨，没有"刷手机" → 去掉脑补 ──
    (1, 1): [
        ('subject="a woman in her thirties with lifelike human features sitting on a sofa scrolling her phone, with three drawn speech bubbles beside her, a bathroom scale standing on the floor nearby, and an empty dinner plate on the low table in front of her, drawn as a flat sketch on cream paper"',
         'subject="three different adults drawn side by side on cream paper: a young woman, a man in his forties and a woman in her sixties, each with a lifelike human face and a drawn speech bubble above the head, with a bathroom scale standing on the floor beside them and an empty dinner plate on a low table in front, drawn as a flat sketch on cream paper"'),
        ('action="the woman scrolling her phone with one thumb while three drawn speech bubbles sit beside her, the scale needle staying still at the same mark and the empty plate sitting untouched"',
         'action="the three adults each talking with a different expression while their three drawn speech bubbles float above them, the scale needle staying still at the same mark and the empty plate sitting untouched"'),
        ('posture="a woman sitting upright on the sofa facing the viewer, one hand holding the phone"',
         'posture="the three adults standing upright facing the viewer, the young woman shrugging with open hands, the man in his forties looking puzzled with one hand on his hip, the older woman shaking her head"'),
        ('relationship="the three speech bubbles drawn beside the woman as the complaints she is reading, with the scale at her feet and the empty plate on the table"',
         'relationship="each speech bubble belongs to the person directly beneath it as that person\'s own complaint, with the scale and the empty plate shared beside all three"'),
        ('meaning="是不是总能听到这样的话“我喝水都能胖，怎么办啊”，“我已经好久都不吃饭了，但是我的体重就是不动”，“我可能就是易胖体质吧——三个抱怨一起指向一个刷手机的人"',
         'meaning="是不是总能听到这样的话“我喝水都能胖，怎么办啊”，“我已经好久都不吃饭了，但是我的体重就是不动”，“我可能就是易胖体质吧”——三个不同的人各说各的抱怨，一个共同的问题"'),
        ('carrier="刷手机的人、三个对话气泡、体重秤、空餐盘"',
         'carrier="三个各说各话的人、三个对话气泡、体重秤、空餐盘"'),
    ],

    # ── 幕3格3：核心错。「从自己身上取」= 体内分解成氨基酸，不是抽出体外 ──
    (3, 3): [
        ('subject="a schematic human body outline drawn in a simple flat instructional diagram style with clean thin black outlines and soft pastel fills on cream paper, showing a standing human body outline whose thigh and arm muscle areas are drawn in red, with several small red protein cubes sitting inside the red muscle areas, and one red cube drawn being pulled out of the thigh muscle along a small arrow that points outward from the body"',
         'subject="a schematic human body outline drawn in a simple flat instructional diagram style with clean thin black outlines and soft pastel fills on cream paper, showing a standing human body outline whose thigh muscle is drawn in red with several small red protein blocks sitting inside that red muscle, the blocks drawn shrinking into finer red specks, and a thin arrow leading from the thigh UP INTO the torso, entirely inside the body outline"'),
        ('action="one small red protein cube being drawn pulled out of the red thigh muscle, leaving the thigh muscle drawn thinner and emptier behind it"',
         'action="the red protein blocks inside the red thigh muscle drawn breaking down into finer red specks, the thigh muscle drawn thinner than the other leg, with the specks travelling along the arrow up into the torso"'),
        ('posture="the figure standing upright, the thigh muscle on one side drawn with a visible hollow where the cube was taken out"',
         'posture="the figure standing upright, the thigh muscle on one side drawn slimmer than the other, no hollow and no missing piece"'),
        ('relationship="the small red cube travels out of the red thigh muscle, so the body is shown taking the protein out of its own muscle rather than storing it"',
         'relationship="the red specks stay INSIDE the body outline the whole time, moving from the thigh muscle up into the torso, so the body is shown breaking its own muscle down inside itself and reusing the protein rather than storing it"'),
        ('meaning="吃再多也存不住，今天没吃够身体不会等明天补上，它只会从自己身上取——红色蛋白块从大腿肌肉里被抽出来，肌肉被抽走一块"',
         'meaning="吃再多也存不住，今天没吃够身体不会等明天补上，它只会从自己身上取——身体把自身大腿肌肉里的蛋白质分解成细小的氨基酸碎片，碎片留在体内沿箭头流向身体别处，大腿肌肉本身变细"'),
        ('carrier="人体轮廓、红色蛋白块、从肌肉里抽出的箭头"',
         'carrier="人体轮廓、红色肌肉块、在体内分解成细碎片、碎片流向躯干的箭头"'),
    ],

    # ── 幕4格2：原文说非生命器官"被切掉一部分也能活"= 性质说明，不是画面动作 ──
    (4, 2): [
        ('subject="a simple diagram of a human body outline with the heart, brain and kidneys drawn in bright red inside the upper torso, and the limb muscles, stomach and skin drawn in a pale grey tone around the outside, drawn as a flat sketch on cream paper"',
         'subject="a simple diagram of a human body outline with the heart, brain and kidneys drawn in bright red inside the upper torso and the limb muscles, stomach and skin drawn in warm yellow around the outside, a small drawn padlock badge next to each red organ and a small drawn downward badge next to each yellow part, drawn as a flat sketch on cream paper"'),
        ('action="the bright red organs held still inside the torso while the pale grey limb muscles around the outside are drawn being trimmed away"',
         'action="the bright red organs held still inside the torso with the small lock badges beside them, while the yellow limb muscles and stomach around the outside carry small downward badges marking them as the expendable ones"'),
        ('relationship="the red organs are drawn inside and untouched, the grey outer parts drawn outside and reduced"',
         'relationship="the red organs are marked as untouchable and the yellow outer parts marked as expendable, both shown intact on the same body outline"'),
        ('meaning="人就没了，所以不能动。那像四肢的肌肉、胃、皮肤等是人体的非生命器官——红色生命器官原封不动，灰色外围被削掉"',
         'meaning="人就没了，所以不能动。那像四肢的肌肉、胃、皮肤等是人体的非生命器官——心脏大脑肝肾标红并标上不可动，四肢肌肉胃和皮肤标黄并标上可牺牲，两类都完好地画在同一个人体上"'),
        ('carrier="人体轮廓、红色器官、灰色肌肉"',
         'carrier="人体轮廓、红色生命器官（带锁标记）、黄色非生命器官（带可牺牲标记）"'),
        ('visual_analogy="用**颜色**区分：三个器官是鲜红的，跟旁边灰白的非生命器官形成对比"',
         'visual_analogy="用**颜色+标记**区分：生命器官是鲜红配小锁标记（不能动），非生命器官是暖黄配向下标记（可牺牲）"'),
    ],

    # ── 幕5格1：篝火语义相反（火=有热量=不饥荒）→ 改成空粮仓/空碗 ──
    (5, 1): [
        ('subject="a schematic human head in profile with a small prehistoric campfire scene drawn inside the brain area, drawn as a flat instructional diagram on cream paper"',
         'subject="a schematic human head in profile with a small drawing inside the brain area showing an empty grain store and one empty rice bowl with a thin wisp of nothing inside it, absolutely no fire and no flame anywhere in the drawing, drawn as a flat instructional diagram on cream paper"'),
        ('action="the small campfire scene inside the head glowing softly while the head outline stays still"',
         'action="the small empty grain store and empty bowl inside the head drawn still and bare while the head outline stays still"'),
        ('posture="the head outline in profile facing the viewer, the campfire drawing small inside it"',
         'posture="the head outline in profile facing the viewer, the empty store and bowl drawing small inside it"'),
        ('relationship="the campfire drawing sits inside the head outline as what the brain imagines"',
         'relationship="the empty grain store drawing sits inside the head outline as what the brain imagines when it thinks there is no food left"'),
        ('emotion_visual="a calm flat instructional diagram, even lighting, the small warm glow inside the head"',
         'emotion_visual="a calm flat instructional diagram, even lighting, no glow inside the head"'),
        ('meaning="它只会认为你可能是遇到了什么灾难了，可能闹饥荒了——头影里有个小篝火"',
         'meaning="它只会认为你可能是遇到了什么灾难了，可能闹饥荒了——头影里是一个空掉的粮仓和空饭碗，什么都没有"'),
        ('carrier="头、篝火"',
         'carrier="头部轮廓、空粮仓、空饭碗（无火）"'),
    ],

    # ── 幕6格2：去掉火焰/盘子（工业诱导词 + 用户批过"炉子火焰旋钮"）──
    (6, 2): [
        ('subject="a split comparison diagram on cream paper with a vertical line down the middle: on the LEFT a red muscle bundle drawn with TWO curved arrows forming a closed loop, one arrow coming IN from a small plate of food and one arrow going OUT to a small flame; on the RIGHT a plain yellow fat blob drawn with NO arrows at all, standing completely still, drawn as a flat schematic on cream paper"',
         'subject="a split comparison diagram on cream paper with a thin vertical dividing line down the middle: on the LEFT a red muscle bundle drawn with TWO curved arrows forming a closed loop, one arrow pointing INTO the bundle and one arrow pointing OUT of it; on the RIGHT a plain yellow fat blob drawn with a single arrow pointing OUT of it only and NO arrow pointing in, drawn as a flat schematic on cream paper"'),
        ('action="the red muscle bundle on the left with its two-way loop arrows running in and out, while the yellow fat blob on the right stands alone with nothing pointing in and nothing pointing out of it"',
         'action="the red muscle bundle on the left with its two-way loop arrows, one in and one out, while the yellow fat blob on the right has only an outgoing arrow and nothing coming in"'),
        ('relationship="the vertical dividing line separating the busy two-arrow red muscle on the left from the still arrow-free yellow fat on the right"',
         'relationship="the vertical dividing line separating the two-way red muscle on the left from the one-way yellow fat on the right"'),
        ('meaning="肌肉既是供能大户也是耗能大户，脂肪只供能不耗能"',
         'meaning="肌肉既有进（吃进来）也有出（消耗掉），是双向的；脂肪只有出（供能出去），没有进 —— 所以它是单向的"'),
        ('carrier="红色肌肉、黄色脂肪、双向箭头、火焰、盘子、竖线"',
         'carrier="红色肌肉（双向闭环箭头）、黄色脂肪（只有出向箭头）、竖分隔线"'),
    ],

    # ── 幕6格3：不是"被削掉一块"，是被分解后变细 ──
    (6, 3): [
        ('subject="a schematic human body outline drawn in a simple flat instructional diagram style with clean thin black outlines and soft pastel fills on cream paper, showing a hand-held phone drawn with a battery icon on its screen showing only a small red bar of charge left and a small leaf symbol for power saving mode, and beside the phone a standing human body outline whose red thigh muscle is drawn with a chunk missing out of it while the yellow fat layer around the waist stays whole"',
         'subject="a schematic human body outline drawn in a simple flat instructional diagram style with clean thin black outlines and soft pastel fills on cream paper, showing a hand-held phone drawn with a battery icon on its screen showing only a small red bar of charge left and a small leaf symbol for power saving mode, and beside the phone a standing human body outline whose red thigh muscle is drawn noticeably thinner and smaller than the other thigh, while the yellow fat layer around the waist stays the same thickness"'),
        ('action="the phone screen showing a nearly empty red battery bar with the power saving symbol, while the red thigh muscle on the body beside it is drawn chipped away and the yellow waist fat is untouched"',
         'action="the phone screen showing a nearly empty red battery bar with the power saving symbol, while the red thigh muscle on the body beside it is drawn thinner and smaller and the yellow waist fat stays the same thickness"'),
        ('posture="the phone held upright in one hand, and the standing figure beside it with the thigh muscle visibly reduced"',
         'posture="the phone held upright in one hand, and the standing figure beside it with one thigh visibly slimmer than the other"'),
        ('relationship="the body beside the phone is the one dropping into power saving mode, and the red muscle is the part being cut down while the yellow fat is left whole"',
         'relationship="the body beside the phone is the one dropping into power saving mode, and the red muscle is the part being broken down and made thinner while the yellow fat is left as it was"'),
        ('meaning="先把耗能大户砍掉，就像手机快没电了开省电模式——手机屏幕显示电量只剩一条红杠和省电图标，旁边人体的红色大腿肌肉被削掉一块，黄色脂肪完好"',
         'meaning="先把耗能大户砍掉，就像手机快没电了开省电模式——手机屏幕显示电量只剩一条红杠和省电图标，旁边人体的大腿肌肉被分解后变细变少，黄色脂肪层完好没动"'),
        ('carrier="低电量手机、省电模式、人体肌肉被削掉"',
         'carrier="低电量手机、省电模式、变细变少的人体大腿肌肉、完好的黄色脂肪层"'),
        ('visual_analogy="用**完好 vs 被削减**的对比说明优先级：黄色脂肪完整，红色肌肉缺了一块"',
         'visual_analogy="用**完好 vs 变细**的对比说明优先级：黄色脂肪一层没少，红色肌肉被分解后明显变细"'),
    ],

    # ── 幕7格1：碎片 = 氨基酸小分子，在体内流动 ──
    (7, 1): [
        ('subject="a schematic human body outline with small red protein fragments flowing out of the muscle area and reaching a cluster of white immune cells, drawn as a flat instructional diagram on cream paper"',
         'subject="a schematic human body outline with the red muscle area drawn breaking into fine red amino-acid specks that travel along a thin arrow to a cluster of white immune cells and to a small red heart, every speck staying inside the body outline, drawn as a flat instructional diagram on cream paper"'),
        ('action="the small red fragments travelling from the red muscle area toward the white immune cells and beating a heart shape"',
         'action="the fine red specks travelling from the red muscle area along the arrow toward the white immune cells and the beating small red heart"'),
        ('relationship="the fragments travel from the muscle to the immune cells and the heart inside the same outline"',
         'relationship="the specks travel from the muscle to the immune cells and the heart inside the same body outline, never leaving the body"'),
        ('meaning="把肌肉拆成蛋白质，还是很好的氨基酸来源——红色碎片从肌肉流向白细胞和心脏"',
         'meaning="把肌肉拆成蛋白质，还是很好的氨基酸来源——肌肉被分解成细小的氨基酸碎片，在体内流向白细胞和心脏"'),
        ('carrier="肌肉、碎片、免疫细胞、心"',
         'carrier="红色肌肉、氨基酸小碎片、指向免疫细胞和心脏的体内箭头"'),
        ('visual_analogy="用**流动方向**说明来源：碎片从肌肉出发流向别处，不是静态摆着"',
         'visual_analogy="用**体内流动方向**说明来源：碎片从肌肉出发沿箭头流向需要的部位，全程不出身体"'),
    ],

    # ── 幕7格3：脂肪桶要"满"（脂肪还在，只是没那么多额外好处）──
    (7, 3): [
        ('subject="a split diagram with a heart shape on one side drawn in red, and on the other side a yellow fat cell beside a plain fuel barrel drawn in grey, drawn as a flat schematic on cream paper"',
         'subject="a split diagram with a small red heart on one side receiving fine red specks, and on the other side a plump yellow fat cell drawn full and intact with a single outgoing energy arrow and no specks arriving, drawn as a flat schematic on cream paper"'),
        ('action="the red heart shape beating with small red fragments arriving, the yellow fat cell standing idle while the grey barrel stays empty"',
         'action="the red heart beating with fine red specks arriving into it, while the plump yellow fat cell only gives energy out through its single arrow and receives no specks"'),
        ('relationship="the two are drawn as a matched pair, the heart supplied against the barrel with nothing to give"',
         'relationship="the two are drawn as a matched pair, the heart supplied with amino-acid specks against the fat cell that only gives energy out and gets nothing back"'),
        ('meaning="而脂肪只能提供能量，可没有这么多好处——心脏收到碎片，灰色油桶空空"',
         'meaning="而脂肪只能提供能量，可没有这么多好处——心脏收到氨基酸碎片，脂肪细胞只被取用能量、自身没有收到任何补充"'),
        ('carrier="心脏、油桶"',
         'carrier="收到氨基酸碎片的心脏、只出不进的黄色脂肪细胞"'),
    ],

    # ── 幕9格3：肌肉被分解变细，不是蛋白块被抽走 ──
    (9, 3): [
        ('subject="a man in his forties with lifelike human features standing in a subway carriage with his eyes closed and his head tipped back against a pole, and beside the carriage a simple diagram of a human outline with a red muscle bundle and red protein cubes being pulled away, drawn as a flat sketch on cream paper"',
         'subject="a man in his forties with lifelike human features standing in a subway carriage with his eyes closed and his head tipped back against a pole, and beside the carriage a simple diagram of a human outline whose red muscle bundle is drawn noticeably thinner and smaller than usual with fine red specks travelling inside the outline toward the torso, drawn as a flat sketch on cream paper"'),
        ('action="the man asleep standing against the pole while the red protein cubes and the red muscle bundle are drawn being pulled away from the outline beside him"',
         'action="the man asleep standing against the pole while the red muscle bundle on the outline beside him is drawn thinner with fine red specks moving inside the outline"'),
        ('relationship="the man alone in the carriage with the diagram drawn beside the carriage"',
         'relationship="the man alone in the carriage with the diagram drawn beside the carriage, and the specks staying inside that outline"'),
        ('meaning="站着都能睡着啊，而且还经常坐着睡过站啊……蛋白质没吃够，身体拆的就是我自己——站着睡着的男人，旁边人体轮廓里的红色肌肉被抽走"',
         'meaning="站着都能睡着啊，而且还经常坐着睡过站啊……蛋白质没吃够，身体拆的就是我自己——站着睡着的男人，旁边人体轮廓里的红色肌肉被分解后变细，碎片在体内流向躯干"'),
        ('carrier="男人、地铁、红肌肉、蛋白块"',
         'carrier="地铁里睡着的男人、人体轮廓、变细的红色肌肉、体内流动的氨基酸碎片"'),
    ],

    # ── 幕10格1：碎片在体内流动，不飘走；同时去掉 visual_analogy 里的"齿轮" ──
    (10, 1): [
        ('subject="a schematic human body outline drawn in a simple flat instructional diagram style with clean thin black outlines and soft pastel fills on cream paper, showing a standing human body outline whose red muscle areas on the arms, abdomen and thighs are drawn noticeably thinner and smaller than usual, with a few loose red fragments drawn lifted away from the body and fading out"',
         'subject="a schematic human body outline drawn in a simple flat instructional diagram style with clean thin black outlines and soft pastel fills on cream paper, showing a standing human body outline whose red muscle areas on the arms, abdomen and thighs are drawn noticeably thinner and smaller than usual, with fine red specks drawn travelling along thin arrows from the limbs up into the torso, entirely inside the outline"'),
        ('action="the red muscle on the arms, abdomen and thighs drawn reduced in size with red fragments drifting off the body"',
         'action="the red muscle on the arms, abdomen and thighs drawn reduced in size, with the fine red specks travelling along the arrows into the torso"'),
        ('relationship="the loose red fragments are shown coming off the body, so the figure is shown having given up part of its own muscle as the first step"',
         'relationship="the fine red specks stay inside the outline and travel from the limbs into the torso, so the figure is shown having broken down part of its own muscle and moved that protein to where it is needed as the first step"'),
        ('meaning="第一步，拆了自己的肌肉——双臂腹肌大腿的红色明显变少，红色小块从身上飘走"',
         'meaning="第一步，拆了自己的肌肉——双臂腹肌大腿的红色明显变少变细，分解出来的氨基酸碎片在体内流向躯干"'),
        ('carrier="人体轮廓、变小的红色肌肉、飘走的红色碎片"',
         'carrier="人体轮廓、变细变少的红色肌肉、在体内流向躯干的氨基酸碎片"'),
        ('visual_analogy="用**齿轮被拆走 + 下一个转慢**说明三步的先后，不是并列"',
         'visual_analogy="用**三格依次变淡的色块**说明三步的先后（第一步肌肉变少、第二步能耗压低、第三步恢复变差），不是并列"'),
    ],

    # ── 幕12格2：不是"被取走留空位"，是分解后变细留痕 ──
    (12, 2): [
        ('subject="a simple diagram of a human body outline with a red muscle bundle removed from the thigh leaving a pale empty socket, drawn as a flat sketch on cream paper"',
         'subject="a simple diagram of a human body outline whose thigh muscle on one side is drawn noticeably thinner than the other, with a faint pale contour line marking where the fuller muscle used to be, drawn as a flat sketch on cream paper"'),
        ('action="the red muscle bundle lifted out of the thigh and not coming back, the empty socket left behind"',
         'action="the red muscle on one thigh drawn slimmed down and staying slim, the faint pale outline of the fuller muscle still visible beside it"'),
        ('relationship="the empty socket drawn exactly where the red muscle bundle used to be"',
         'relationship="the faint pale outline of the fuller muscle sits exactly where the red muscle used to be, showing the muscle was broken down and has not grown back"'),
        ('meaning="真正狠的在后面。身体拆掉肌肉之后，它不会记得再给你长回来——大腿上那个被取走的红色肌肉块，空位留着"',
         'meaning="真正狠的在后面。身体拆掉肌肉之后，它不会记得再给你长回来——一侧大腿肌肉被分解后细了一截，原来饱满的位置只剩一条淡淡的轮廓线，没再长回来"'),
        ('carrier="人体轮廓、肌肉、空位"',
         'carrier="人体轮廓、变细的一侧大腿肌肉、原来饱满位置的淡淡轮廓线"'),
    ],

    # ── 幕13格2：不是"被抽走"，是自然流失 + 被分解调用（两头损失）──
    (13, 2): [
        ('subject="a simple diagram of a body outline losing red colour from one end while a separate red supply arrow points inward from the other end, drawn as a flat sketch on cream paper"',
         'subject="a simple diagram of a body outline fading from red to pale grey at one end while at the other end fine red specks travel along a thin arrow from the red muscle area toward another part of the same outline, drawn as a flat sketch on cream paper"'),
        ('action="the red fading out of one end of the outline while the inward arrow keeps feeding the other end"',
         'action="the red fading out of one end of the outline while at the other end the fine red specks move along the arrow to a different part of the same body"'),
        ('relationship="the outward loss and the inward supply act on the same body from opposite sides"',
         'relationship="the fading end and the specks travelling to another part act on the same body from opposite sides, so the body loses from two ends at once"'),
        ('meaning="它一边自然掉，一边还要拆掉补给别的地方用，两头损失，止损都难——身体一端褪色，另一端还在被抽走"',
         'meaning="它一边自然流失，一边还要拆掉补给别的地方用，两头损失，止损都难——身体一端褪色，另一端的肌肉被分解成碎片沿箭头送去别处"'),
        ('carrier="身体、褪色、箭头"',
         'carrier="人体轮廓、一端褪色、另一端分解出的氨基酸碎片流向别处的箭头"'),
    ],
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    dk = work / "design_v2.py"
    src = dk.read_text(encoding="utf-8")

    total = ok = 0
    missing = []
    for key, pairs in FIXES.items():
        for old, new in pairs:
            total += 1
            if old in src:
                src = src.replace(old, new, 1)
                ok += 1
            else:
                missing.append(f"幕{key[0]}格{key[1]}: {old[:60]}...")

    print(f"替换 {ok}/{total}")
    if missing:
        print(f"\n⚠️ 找不到 {len(missing)} 处（源文件可能已改）：")
        for m in missing:
            print(f"   {m}")

    ast.parse(src)
    if args.dry_run:
        print("[dry-run] 不写盘")
        return 0
    dk.write_text(src, encoding="utf-8")
    print(f"→ 已写 {dk}")
    print("   下一步：跑 design_v2.py 重生成 prompts.source.json，再跑各关卡")
    return 0 if not missing else 1


if __name__ == "__main__":
    sys.exit(main())
