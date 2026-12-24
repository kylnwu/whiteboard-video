#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成每格的中文版画面细节描述（detail_zh）

🔴 2026-12-09 用户要求：
> 「画面的细节描述提示词我没看到中文版，我不知道你有没有写具体，
>   如果没有环境细节、光影细节、表情细节等提高画面美观度的提示词，要加上」

中文描述涵盖四层（英文提示词里没有的这层可读性）：
  ① 环境细节   ② 背景细节   ③ 光影细节   ④ 表情/姿态细节

用法：
  python scripts/make_detail_zh.py --work $W [--dry-run]
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

# ── 通用底子 ────────────────────────────────────────────────
PAPER_BASE = (
    "米黄纸面打底，纸纹轻微可见，边缘留一圈空白"
)
LIGHT_BASE = (
    "光线是左上方窗户洒进来的柔和均匀顶光，"
    "投影短而淡落在右下，不打硬光、不做戏剧化打光"
)
INK_BASE = (
    "线条统一为粗重近黑的墨线，"
    "色彩只点缀在主体关键部位，整体配色统一为米黄加低饱和马卡龙色"
)

# ── 示意图类（身体/部件示意）────────────────────────────────
SCHEMATIC = (
    "{paper}；画面中央是{subject_cn}，{detail_cn}；"
    "主体下方压一条手绘细基准线，右下角放一张空白小标签卡；"
    "背景保持大面积留白，只有一道极淡的水平辅助线和轻微纸纹，不跟主体抢注意力；"
    "{light}；{ink}"
)

# ── 场景类（有人物和真实空间）───────────────────────────────
SCENE = (
    "{paper}；{scene_cn}；{detail_cn}；"
    "背景{background_cn}；{light}；{ink}"
)

# ── 人物特写（表情是重点）──────────────────────────────────
PORTRAIT = (
    "{paper}；{scene_cn}；{detail_cn}；"
    "背景{background_cn}；{light}；{ink}"
)

# 每格的中文补充说明（主体中文 + 细节中文 + 场景中文）
# key = (幕, 格)
DETAIL: dict[tuple[int, int], dict[str, str]] = {
    (1, 1): dict(
        subject_cn="三个各说各话的成年人一字排开",
        detail_cn="年轻女性双手一摊在抱怨，四十多岁男人一手叉腰一脸困惑，六十多岁女性摇头叹气，三个对话气泡分别悬在各自头顶",
        scene_cn="三人站在米黄纸面上，脚边一个体重秤，前面一张矮桌上放着空盘子",
        background_cn="只有淡淡的纸纹和一道极淡水平线",
    ),
    (1, 2): dict(
        subject_cn="一台体重秤",
        detail_cn="指针落在低位刻度线上，指针下方有一道淡淡的刻度阴影",
        scene_cn="秤孤零零放在纸面中央偏右",
        background_cn="留白，只有纸纹",
    ),
    (1, 3): dict(
        subject_cn="白盘里的红瘦肉和一只装满水的玻璃杯",
        detail_cn="瘦肉画成带纹理的暗红色块，玻璃杯里的水面画一条清楚的横线，杯壁有一道细高光",
        scene_cn="盘子和杯子并排摆在体重秤旁边",
        background_cn="留白，只有纸纹",
    ),
    (2, 1): dict(
        subject_cn="一个男人和一整面电视屏幕墙",
        detail_cn="男人半侧身，眉头微皱，屏幕上画满花花绿绿的小人头像",
        scene_cn="男人站在一排发光屏幕前",
        background_cn="屏幕墙向外渐渐虚化，只留屏幕的模糊光斑",
    ),
    (2, 2): dict(
        subject_cn="一个人垂下的手臂和一道向下的箭头",
        detail_cn="手臂松松垮垮地垂着，手指微微张开没力气，箭头从肩膀高度指向地面",
        scene_cn="人物站在秤旁边，身体重心偏向一侧",
        background_cn="留白，只有纸纹",
    ),
    (2, 3): dict(
        subject_cn="三个罐子并排",
        detail_cn="糖罐装满白色方糖、油罐装满淡黄油面、第三个罐子空着敞口，罐子旁边地上放着几个红色蛋白块",
        scene_cn="三罐一字排开，第三个罐口正对观众",
        background_cn="留白，只有纸纹",
    ),
    (3, 1): dict(
        subject_cn="人体轮廓里的肝、脂肪细胞和肌肉",
        detail_cn="肝和脂肪细胞填满暖黄色，肌肉部位只画稀疏的红色小块并配一个空着的网格格",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (3, 2): dict(
        subject_cn="一扇关着的闸门和一个空篮子",
        detail_cn="闸门是关死的，门口画一个向内指的禁止符号，篮子里空空的只有一道编织纹",
        scene_cn="闸门和篮子并排放在纸面上",
        background_cn="留白，只有纸纹",
    ),
    (3, 3): dict(
        subject_cn="一个站立的人体轮廓，大腿肌肉画成红色",
        detail_cn="红色肌纤维里的方块正在碎成更细的小点，细点沿一条细箭头往躯干方向走，一侧大腿明显比另一侧细",
        scene_cn="人体轮廓正面站立，箭头全程在身体里面",
        background_cn="留白，只有纸纹",
    ),
    (4, 1): dict(
        subject_cn="一个人体轮廓里最大的那几块红色肌肉",
        detail_cn="大腿和上臂的红色肌肉块画得又大又厚，占据身体轮廓最大面积",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (4, 2): dict(
        subject_cn="红黄分区的人体轮廓",
        detail_cn="心脏大脑肝肾画成鲜红并配一把小锁图标，四肢肌肉胃和皮肤画成暖黄并配一个向下的箭头图标",
        scene_cn="人体轮廓正面站立，两类器官都完整保留",
        background_cn="留白，只有纸纹",
    ),
    (4, 3): dict(
        subject_cn="一个人体轮廓",
        detail_cn="双臂、腹肌、大腿整片填成饱和的红，其余部位保持纸白，只有红色块上有淡淡的内阴影",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (5, 1): dict(
        subject_cn="一个侧脸头部轮廓",
        detail_cn="头影里画一个空掉的粮仓和一只空饭碗，碗口上方画一小段空空的空气线，全画里没有火",
        scene_cn="头部轮廓侧对观众",
        background_cn="留白，只有纸纹",
    ),
    (5, 2): dict(
        subject_cn="一条 DNA 双螺旋和它下面一条很短的时间条",
        detail_cn="双螺旋画成规整的梯形线段，时间条短得几乎看不见，条尾有一小段涂成深色表示远古",
        scene_cn="双螺旋居中，时间条贴在下方",
        background_cn="留白，只有纸纹",
    ),
    (5, 3): dict(
        subject_cn="一面有缺口的砖墙",
        detail_cn="右边墙上一个明显的缺口，缺口的形状对应左边墙上被取走的那块砖轮廓",
        scene_cn="砖墙横贯画面，左边完整右边有洞",
        background_cn="墙面之外留白，只有纸纹",
    ),
    (6, 1): dict(
        subject_cn="人体轮廓旁边一圈很厚的黄色脂肪层",
        detail_cn="黄色脂肪层在腰腹处堆出明显的厚度，边缘画成柔软的波浪线",
        scene_cn="人体轮廓侧对观众，突出腰腹厚度",
        background_cn="留白，只有纸纹",
    ),
    (6, 2): dict(
        subject_cn="中间一条竖线，左红右黄两个对比块",
        detail_cn="左边红色肌肉束上画两个首尾相接的弯箭头一进一出，右边黄色脂肪块只有一个朝外的箭头",
        scene_cn="左右两块等高并排",
        background_cn="留白，只有纸纹",
    ),
    (6, 3): dict(
        subject_cn="一部只剩一格红电量的手机和旁边的人体轮廓",
        detail_cn="手机屏上电量条只剩一小截红，屏幕角上一片小叶子省电图标，人体一侧大腿肌肉明显细于另一侧",
        scene_cn="手机竖握在左，人体轮廓在右",
        background_cn="留白，只有纸纹",
    ),
    (7, 1): dict(
        subject_cn="人体轮廓里的红色肌肉和白色免疫细胞",
        detail_cn="肌肉碎成一撮细小红点，红点沿细箭头走向一小簇白色细胞和一个红心，全在身体轮廓里",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (7, 2): dict(
        subject_cn="一簇白色免疫细胞",
        detail_cn="白细胞围成半圈，前面竖着一面白色小盾牌，盾牌外圈有细小的锯齿边",
        scene_cn="细胞群和盾牌居中",
        background_cn="留白，只有纸纹",
    ),
    (7, 3): dict(
        subject_cn="左边一颗红心，右边一个鼓鼓的黄色脂肪细胞",
        detail_cn="红心有跳动的同心弧线，细小红点正落进心里，黄色脂肪细胞画得饱满圆润只有一个朝外箭头",
        scene_cn="两个元素左右并排等高",
        background_cn="留白，只有纸纹",
    ),
    (8, 1): dict(
        subject_cn="人体轮廓里的大腿肌肉和胸口",
        detail_cn="大腿的红色肌肉碎成小方块，方块沿一条上行箭头流向胸口一块淡粉色的新生组织",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (8, 2): dict(
        subject_cn="人体轮廓、跳动的红心和一根低能量条",
        detail_cn="心画成带律动弧线的红形，四肢有小弧线表示还在动，能量条只剩一格浅色",
        scene_cn="人体轮廓正面站立，能量条贴在旁边",
        background_cn="留白，只有纸纹",
    ),
    (8, 3): dict(
        subject_cn="人体轮廓、碎成小块的肌肉和压低的能量条",
        detail_cn="大腿肌肉碎成小方块沿箭头流向心脏，能量条被压到只剩一点浅色但没有空",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (9, 1): dict(
        subject_cn="一个举起旧裤子的男人",
        detail_cn="男人一手拎着一条明显宽松的旧裤子，另一手扶着腰带，脸上有自嘲的笑",
        scene_cn="男人站在纸面中央，裤子展开在身侧",
        background_cn="留白，只有纸纹",
    ),
    (9, 2): dict(
        subject_cn="地铁车厢里扶杆打瞌睡的男人",
        detail_cn="男人闭着眼头往后靠在立杆上，肩膀塌下来嘴唇微张，车厢座椅整排空着",
        scene_cn="车厢内一排空座位和一根立杆",
        background_cn="车窗外一片淡白透光，车厢壁有轻微纸纹",
    ),
    (9, 3): dict(
        subject_cn="扶杆睡着的男人和旁边变细的人体示意",
        detail_cn="男人头往后仰，旁边的示意轮廓里红色肌肉细了一截，红色小点在轮廓内部往上走",
        scene_cn="车厢场景占左，示意图占右",
        background_cn="车窗透光，车厢壁轻微纸纹",
    ),
    (10, 1): dict(
        subject_cn="一个人体轮廓，四肢肌肉明显变细",
        detail_cn="手臂和腿的红色比正常细一圈，细红点沿箭头从四肢流向躯干",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (10, 2): dict(
        subject_cn="一个变小的身体轮廓和一根压低的能量条",
        detail_cn="身体轮廓整体缩小一圈，姿态安静收拢，能量条压到很低但没到底",
        scene_cn="小人居中，能量条贴在旁边",
        background_cn="留白，只有纸纹",
    ),
    (10, 3): dict(
        subject_cn="一个餐盘和一个变粗的腰围",
        detail_cn="盘里四个食物块三个画淡并打勾，剩下一个箭头指向变粗的黄色腰围圈",
        scene_cn="餐盘在左，人体腰围在右",
        background_cn="留白，只有纸纹",
    ),
    (11, 1): dict(
        subject_cn="一台指针来回摆动的体重秤和一个快空了的盘子",
        detail_cn="指针停在同一低位刻度上，画一道很淡的往返弧线表示反复，盘里只剩一小口",
        scene_cn="秤和盘并排",
        background_cn="留白，只有纸纹",
    ),
    (11, 2): dict(
        subject_cn="一根被拉长又弹回的皮筋和一条裤子",
        detail_cn="皮筋拉长的位置画得又长又细，弹回的位置画成松弛的圈，裤子腰围明显松垮",
        scene_cn="皮筋在上，裤子在下",
        background_cn="留白，只有纸纹",
    ),
    (11, 3): dict(
        subject_cn="一个敞开的储物箱",
        detail_cn="箱盖打开，箱里塞进几个红蛋白块，箭头从外向箱内指",
        scene_cn="箱子居中，箭头从右上指向箱内",
        background_cn="留白，只有纸纹",
    ),
    (12, 1): dict(
        subject_cn="一个揉着膝盖的老人和一副哑铃",
        detail_cn="老人眉头紧锁一手按膝盖，哑铃上贴一条进度条卡在最开头",
        scene_cn="老人坐在矮凳旁，哑铃放脚边",
        background_cn="留白，只有纸纹",
    ),
    (12, 2): dict(
        subject_cn="一个两条腿粗细不一的人体轮廓",
        detail_cn="一侧大腿肌肉细一截，旁边留一条更淡的轮廓线表示原来饱满的样子",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (12, 3): dict(
        subject_cn="一副哑铃、一束肌肉和一条年龄线",
        detail_cn="散开的纤维小段被拼成一整束，箭头从哑铃指向肌肉束，年龄线上三十岁以后那段涂深",
        scene_cn="哑铃在右，肌肉束在左，箭头朝左",
        background_cn="留白，只有纸纹",
    ),
    (13, 1): dict(
        subject_cn="一块红色肌肉和一条走到顶后逐级往下掉的台阶曲线",
        detail_cn="曲线先爬到最高点，之后每一步都矮一格，台阶边缘画成细黑线",
        scene_cn="曲线横贯画面，肌肉块放在顶点旁",
        background_cn="留白，只有纸纹",
    ),
    (13, 2): dict(
        subject_cn="一个人体轮廓，一端褪色一端分解",
        detail_cn="左半边由红褪成灰白，右半边肌肉碎成红点沿箭头流向身体另一处",
        scene_cn="人体轮廓正面站立",
        background_cn="留白，只有纸纹",
    ),
    (13, 3): dict(
        subject_cn="斜坡上的年轻人和中年人",
        detail_cn="年轻人站在坡顶，篮子装满红块，中年人在坡下，篮子空着，肌肉颜色也淡",
        scene_cn="斜坡从右上到左下",
        background_cn="留白，只有纸纹",
    ),
    (14, 1): dict(
        subject_cn="一个老人轮廓和一道挡在面前的屏障",
        detail_cn="细红碎片堆在屏障外侧堆成一小堆，屏障画成一道竖着的厚墙纹路",
        scene_cn="老人在墙后，碎片在墙前",
        background_cn="留白，只有纸纹",
    ),
    (14, 2): dict(
        subject_cn="两个并排的人体轮廓和一束肌肉",
        detail_cn="碎片顺畅穿过左边年轻人轮廓却卡在右边老人轮廓的入口处，肌肉束画成一束竖着的纤维",
        scene_cn="年轻轮廓在左，老人轮廓在右",
        background_cn="留白，只有纸纹",
    ),
    (14, 3): dict(
        subject_cn="一个越堆越高的餐盘和一杆秤",
        detail_cn="盘子一层层叠高，顶上的蛋白块比盘子还高出一截，秤盘上放着一小堆块",
        scene_cn="餐盘居中，秤在旁边",
        background_cn="留白，只有纸纹",
    ),
    (15, 1): dict(
        subject_cn="一个人形轮廓和堆到刻度线的蛋白块",
        detail_cn="红色蛋白块一层层叠到一条带刻度的标尺线，块与块之间有细白的缝",
        scene_cn="人形在左，蛋白块堆在右",
        background_cn="留白，只有纸纹",
    ),
    (15, 2): dict(
        subject_cn="肉蛋奶豆制品排成一行和一个肠胃通道",
        detail_cn="四种食物各画一个可辨形状，箭头穿过一条圆筒通道指向末端一个小红块",
        scene_cn="食物横排在下，通道横穿中部",
        background_cn="留白，只有纸纹",
    ),
    (15, 3): dict(
        subject_cn="一罐蛋白粉、一杯水和一个老人",
        detail_cn="罐口有细小粉末撒落，杯里水面画一条横线并有一道高光，老人坐在桌边看向杯子",
        scene_cn="桌面一角，罐子和杯子在老人手边",
        background_cn="室内一角，墙面轻微纸纹",
    ),
    (16, 1): dict(
        subject_cn="一份带红印章的文件和一个拄拐站起的老人",
        detail_cn="印章画成红色圆形带一圈细字圈，老人一手扶拐一手撑腿站起，手臂上那块红肌肉画得清晰",
        scene_cn="文件在左，老人在右",
        background_cn="室内一角，墙面轻微纸纹",
    ),
    (16, 2): dict(
        subject_cn="四个图标接成的环",
        detail_cn="摔倒、轮椅、卧床、再摔倒四个小图标首尾相接成一个闭环，环心留空",
        scene_cn="闭环居中",
        background_cn="留白，只有纸纹",
    ),
    (16, 3): dict(
        subject_cn="一个在桌前摊开笔记本的男人",
        detail_cn="男人低头写字，眉头放松，嘴角带一点笑意，桌上有一杯水和一支笔",
        scene_cn="桌面视角，笔记本摊在正中",
        background_cn="室内一角，墙面轻微纸纹",
    ),
    (17, 1): dict(
        subject_cn="两个碗，一满一空",
        detail_cn="满碗里米饭堆得冒尖并有红色蛋白块，空碗只有一层薄薄的白",
        scene_cn="两只碗并排",
        background_cn="留白，只有纸纹",
    ),
    (17, 2): dict(
        subject_cn="年轻人举粗肌肉条、老人举细肌肉条和一辆轮椅",
        detail_cn="年轻人动作轻松，肌肉条画得饱满；老人手臂有细线条，肌肉条明显细一圈",
        scene_cn="两人左右对峙，中间下方停一辆空轮椅",
        background_cn="留白，只有纸纹",
    ),
    (17, 3): dict(
        subject_cn="一个带着温暖笑容的人，旁边一个头像和一杆秤",
        detail_cn="人物嘴角上扬、眼角有笑纹、肩膀放松，和旁边冷冰冰的头像和秤形成反差",
        scene_cn="人在右，头像和秤在左",
        background_cn="留白，只有纸纹",
    ),
}


def kind_of(env: str, subject: str) -> str:
    el = (env or "").lower()
    scene_markers = ("armchair", "subway", "carriage", "bathroom", "tiled",
                     "television", "screen", "kitchen", "bedroom", "wardrobe",
                     "table", "room", "wall", "floor", "counter", "cupboard",
                     "chair", "sofa", "bed", "shelf")
    if any(k in el for k in scene_markers):
        return "scene"
    return "schematic"


def build_detail(sc: int, pc: int, env: str) -> str:
    d = DETAIL.get((sc, pc))
    if not d:
        return ""
    kind = kind_of(env, "")
    if kind == "scene":
        tpl = SCENE
        kw = dict(paper=PAPER_BASE, scene_cn=d.get("scene_cn", ""),
                  detail_cn=d.get("detail_cn", ""),
                  background_cn=d.get("background_cn", "留白，只有纸纹"),
                  light=LIGHT_BASE, ink=INK_BASE)
    else:
        tpl = SCHEMATIC
        kw = dict(paper=PAPER_BASE,
                  subject_cn=d.get("subject_cn", ""),
                  detail_cn=d.get("detail_cn", ""),
                  light=LIGHT_BASE, ink=INK_BASE)
    return tpl.format(**kw)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    dk = work / "design_v2.py"
    src = dk.read_text(encoding="utf-8")
    lines = src.split("\n")

    cells = {}
    scene = None
    cno = 0
    cur = None
    for idx, l in enumerate(lines):
        ms = re.match(r"^D\[(\d+)\] = \[$", l)
        if ms:
            scene, cno = int(ms.group(1)), 0
            continue
        if l.strip() == "dict(" and scene is not None:
            cno += 1
            cur = idx
            continue
        if l.strip() == ")," and scene is not None and cur is not None:
            cells[(scene, cno)] = (cur, idx)
            cur = None

    n = 0
    miss = []
    for key in sorted(cells.keys(), reverse=True):
        sc, pc = key
        cs, ce = cells[key]
        body = lines[cs:ce + 1]
        env_val = ""
        for l in body:
            m = re.match(r'^\s*environment=(?:f?"|\')(.*?)(?:"|\')\s*,?\s*$', l)
            if m:
                env_val = m.group(1)
        det = build_detail(sc, pc, env_val)
        if not det:
            miss.append(f"幕{sc}格{pc}")
            continue
        # 去掉已有的 detail_zh
        body = [l for l in body if not re.match(r'^\s*detail_zh=', l)]
        # 插到 meaning 之前
        idx2 = next((i for i, l in enumerate(body)
                     if re.match(r'^\s*meaning=', l)), len(body) - 1)
        body.insert(idx2, f'  detail_zh="{det}",')
        lines[cs:ce + 1] = body
        n += 1

    new_src = "\n".join(lines)
    ast.parse(new_src)
    print(f"✓ 生成中文细节描述 {n} 格")
    if miss:
        print(f"⚠️ 缺 {len(miss)} 格（没有手写内容）：{miss}")
    if args.dry_run:
        print("[dry-run] 不写盘")
        return 0
    dk.write_text(new_src, encoding="utf-8")
    print(f"→ 已写 {dk}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
