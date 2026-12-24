#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量重写 environment + lighting（2026-12-09 用户）

> 用户反馈：「除了以上说的这些以外的环境、背景等细节完全没画出来，
>   你自己看看图片先，为什么会这样呢？」
> 「整体画面的风格、色彩搭配、色彩深度，都偏离了之前的版本」

🔴 根因（已查实）：
  ① 38/51 格的 environment 是同一句**自动填充的占位符**
     "a flat cream paper surface as the ground plane, with one thin hand-drawn
      horizontal baseline rule running under the main subject and a small blank
      rectangular label card lying beside it"   ← 等于没写环境
  ② 模板 prompt 被简化，丢了 ENVIRONMENT & PROPS / DETAIL & SHADOW 两段

🔴 本脚本的写法标准（照参考图 assets/reference/…prompt.txt 的两段抄）：
  environment 必须是**具体场景**：地面线 + 背景表面 + 1~2 个道具 + 材质/颜色
  lighting   必须写全 4 件：光源方向 / 阴影落向 / 阴影软硬 / 接触阴影或反光

用法：
  python scripts/rewrite_env_1209.py --work $W [--batch 1|2|3] [--dry-run]
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

# ─────────────────────────────────────────────────────────────
# 第一批：幕 2–6（15 格）
# ─────────────────────────────────────────────────────────────
BATCH1: dict[tuple[int, int], tuple[str, str]] = {
(2, 1): (
 "a dark living room at night with a whole wall of television screens mounted side by side above a low media console, dozens of small glowing screens all showing different talking heads, a remote control and a half-empty cup on the console, a sofa back in the foreground",
 "cold blue television glow washing over the room from the screen wall, hard-edged reflections of the many screens scattered across the console top, a faint rim of light along the sofa edge, everything else in the room falling into deep shadow"),
(2, 2): (
 "a quiet corner of a home at dusk: a wooden desk by a window with a closed laptop, a mug of tea and a small desk lamp, a stack of unopened books at the edge, a curtain half drawn on one side",
 "warm lamp light from the desk lamp falling on the tabletop, the window behind giving a cool dim blue edge light, short soft shadows behind the mug and the book stack, the desk surface catching a faint sheen"),
(2, 3): (
 "a pantry shelf in a kitchen: three glass storage jars of different sizes standing on a wooden shelf, two of them filled nearly to the top with golden and pale yellow contents, the third standing empty and open with its lid beside it, a few dried beans and a paper label card on the shelf",
 "soft daylight entering from the left across the shelf, the two full jars throwing small curved highlights on the glass and casting short soft shadows to the lower right, the empty jar casting a thin open shadow, light refracting faintly through the filled jars"),
(3, 1): (
 "a study wall where a large hand-drawn anatomical chart is pinned up beside a wooden desk, a stack of books and an open notebook on the desk, a potted plant on the window sill, a floor line running under the desk",
 "soft daylight from the window on the upper left falling across the pinned chart, a gentle shadow under the desk and the book stack, the chart paper lifting slightly at one corner with a soft curl shadow"),
(3, 2): (
 "a storage room corner with a heavy wooden shelf: a closed padlocked gate across the middle of the shelf and one empty wicker basket waiting on the lower board, a folded sack and a coil of rope lying beside it, dust in the air",
 "dim cool light falling from a high window onto the top of the shelf, the gate casting a barred shadow across the boards, the empty basket lit only along its rim, the corners of the room dropping into soft shadow"),
(3, 3): (
 "a bedroom corner at night with a wooden bed frame and a rumpled blanket at the side, a pair of slippers on the floor, a bedside table with a small lamp and a glass of water, a floor board line running across the room",
 "the bedside lamp throwing a warm pool of light onto the blanket and the glass, the rest of the room dropping into soft shadow, a faint shadow cast by the bed frame across the floor boards"),
(4, 1): (
 "a home gym corner: a rolled exercise mat on the floor, a pair of dumbbells standing against the wall, a water bottle on the floor beside the mat, a towel hanging on a hook, a floor line running under the mat",
 "daylight entering from a window on the upper left, the dumbbells casting short solid shadows onto the wall behind them and the mat casting a long soft shadow to the lower right, the water bottle catching a small bright highlight"),
(4, 2): (
 "a quiet study with a large anatomical poster pinned to the wall above a wooden desk, a desk lamp, an open notebook and a pen on the desk, a bookcase edge with a few books on the left, a floor line under the desk",
 "the desk lamp casting a warm cone of light up the poster from below, the notebook and pen throwing short crisp shadows on the desk, the bookcase edge in half shadow, the wall behind kept flat and uncluttered"),
(4, 3): (
 "the same study corner seen wider: a wooden desk with a lamp and an open notebook, a plain wall with a pinned anatomical poster, a chair standing at an angle away from the desk, a floor line running across, a plant pot on the sill",
 "daylight from the upper left window mixing with the warm desk lamp, the chair casting a long soft shadow across the floor line, the notebook throwing a small hard shadow, the plant leaves catching light on their upper edges"),
(5, 1): (
 "a bare larder room: a tall empty wooden granary bin with its lid swung open showing nothing inside, an empty clay bowl turned upside down on the floor, a bare branch leaning against the wall, cracked earth showing through a broken floorboard",
 "harsh thin daylight from a single high window falling into the empty bin, a long cold shadow of the open lid across the floor, the bare branch casting a spindly shadow, most of the room in dim shadow"),
(5, 2): (
 "a laboratory bench with a coiled double helix model standing upright in a small brass holder, a microscope pushed to one side, a row of labelled sample tubes in a rack, a notebook lying open at the edge",
 "clean even daylight from above falling on the metal holder and throwing a sharp little shadow on the bench, the microscope casting a long soft shadow across the bench surface, the glass tubes catching small bright glints"),
(5, 3): (
 "an old plastered wall inside a room: one section of brickwork broken open with a clean rectangular hole in it, a single brick removed and lying on the floor, a trowel and a bucket of mortar beside the hole, a plaster crack running away from it",
 "raking daylight from the left throwing the hole's shadow deep into the wall, the loose brick casting a small hard shadow on the floor, the plaster wall mottled with soft uneven shading"),
(6, 1): (
 "a living room corner with a sofa, a low coffee table holding a plate and a glass, a framed picture on the wall and a floor lamp in the corner, a rug edge and a floor line running under the table",
 "warm lamplight from the corner floor lamp falling across the table and the rug, a soft-edged shadow of the table cast to the lower right, the sofa cushions showing gentle shading along their folds"),
(6, 2): (
 "a study desk with an open notebook, a pencil and an eraser, a mug of tea, a desk lamp and a chair, a plain wall with a small framed chart, a floor line under the desk",
 "warm desk lamp light pooling on the open notebook page, short crisp shadows from the pencil and the eraser, the wall behind falling off into soft shadow at the edges"),
(6, 3): (
 "a desk at night with a smartphone lying flat on the wood showing a battery bar with a single red sliver, a small power-saving icon glowing on the screen, a closed notebook and a cold cup of tea beside it, a wall socket and a cable behind",
 "the phone screen throwing a cold blue-white glow onto the notebook and the tea cup, a hard-edged rectangle of that light on the wood, the rest of the desk in warm dim shadow, a faint reflection of the screen in the mug"),
}

# ─────────────────────────────────────────────────────────────
# 第二批：幕 7–11（15 格）
# ─────────────────────────────────────────────────────────────
BATCH2: dict[tuple[int, int], tuple[str, str]] = {
(7, 1): (
 "a soft interior cross-section of a body: a blood vessel drawn as a broad pale tube running across the cell, the wall of the vessel hatched, a plate of muscle on one side and a white shield shape on the other, a floor line under the whole section",
 "even diffuse light filling the cell with no hard source, gentle shading inside the vessel wall giving it thickness, a soft contact shadow under the section, the red fragments carrying their own soft glow"),
(7, 2): (
 "a plain pale wall of the body interior with a white shield standing in the middle, its surface divided into panels, a red fragment flying toward it and landing on the shield face, small scattered fragments around it",
 "cool even light with a soft gradient from the upper left, the shield casting a gentle shadow on the wall behind it, the red fragments picking up a faint warm highlight against the cool ground"),
(7, 3): (
 "a plain interior wall with a drawn heart shape on the left and a cluster of fat cells on the right, a red fragment reaching the heart and a small yellow energy droplet leaving the fat cells, a floor line under the whole scene",
 "soft even interior light, the heart and the fat cells each casting a faint shadow on the wall behind, the yellow droplet dimmer than the red fragment so the contrast in value is clear"),
(8, 1): (
 "a living room at night with a sofa, a low table and a cup, a wide window showing darkness outside, a wall picture, a rug and a floor line, the red fragments moving from the leg area up toward the chest across the cell",
 "a single warm lamp casting a soft pool of light over the sofa and the table, the window behind staying dark and flat, the red fragments lit warmly against the darker room"),
(8, 2): (
 "a home bedroom at night: a bed with a person under a blanket whose chest is rising, an armchair, a lamp on a side table, a pair of slippers on the floor, a floor line running under the bed",
 "the bedside lamp casting a warm low glow over the bed and the raised chest, long soft shadows from the bed frame and the slippers across the floor, the far corner of the room in deep shadow"),
(8, 3): (
 "the same bedroom corner seen from the foot of the bed: the bed, the armchair, the side lamp, a wall picture and a floor line, the red fragments travelling from the legs toward the heart, a low energy bar beside the bed",
 "warm lamplight falling across the bed and the floor, the armchair casting a long soft shadow, the energy bar lit with a dull glow that shows only a small remaining charge"),
(9, 1): (
 "a bedroom with an open wardrobe: a pair of old trousers held up on a hanger in front of a full-length mirror, a folded shirt and a leather strap on the wardrobe shelf, a pair of trainers on the floor, a floor line running across",
 "daylight from a window on the upper left falling on the trousers and the mirror, the figure casting a soft shadow on the wardrobe door behind, the trainers casting small hard shadows on the floor"),
(9, 2): (
 "the inside of a subway car: a row of empty plastic seats along one side, chrome grab poles and hanging straps, a route map above the doors, a scratched floor and a window showing a dark tunnel",
 "cold fluorescent light from the ceiling running the length of the car, hard reflections along the chrome poles, the empty seats casting a row of short shadows on the floor, the tunnel window completely dark"),
(9, 3): (
 "the same subway car further down the aisle: more empty seats, a standing handrail, a wall advertisement frame, a scratched floor and a dark tunnel window, a man standing with his eyes closed holding the pole, his head nodding down",
 "cold fluorescent light from overhead, a hard shadow of the pole falling across the floor and the man's shoes, his face lit flatly from above with a soft shadow under his brow"),
(10, 1): (
 "a living room corner with a sofa and a coffee table, a floor lamp, a framed picture and a floor line, the red fragments moving from the arms and legs toward the torso",
 "warm lamplight over the sofa and the table casting soft-edged shadows to the lower right, the wall behind in gentle gradient, the red fragments catching a warm highlight"),
(10, 2): (
 "a sofa corner in a quiet flat: a person curled up small on the sofa with knees drawn in, a blanket half pulled over, a low coffee table with a cold plate, a floor lamp switched off at the side, a floor line",
 "very little light, only a thin grey daylight line from a half-closed curtain falling across the table and the edge of the blanket, long soft shadows everywhere, most of the room in dim shadow"),
(10, 3): (
 "a kitchen table seen from above at an angle: a dinner plate with four separate food portions on it, three of them drawn pale and ticked with a small check mark, one still full and coloured, a waistband drawn round a chair back beside it",
 "even overhead kitchen light falling on the plate, each food portion casting a small soft shadow onto the plate, the pale ticked portions visibly drained of colour, the waistband catching a warm highlight"),
(11, 1): (
 "a bathroom corner again: a tiled floor, a round scale with its dial turned toward the viewer, a bathroom cabinet, a folded towel, a floor line running across the tiles, a nearly empty plate beside the scale",
 "flat bathroom light from above, the scale casting a soft-edged shadow on the tiles, the plate catching a faint highlight along its rim, the cabinet door throwing a thin shadow"),
(11, 2): (
 "a bedroom in front of an open wardrobe: a pair of trousers hanging loose where they used to be tight, a coiled elastic band stretched and released on a chair back, a mirror on the wardrobe door, a floor line",
 "daylight from the upper left falling across the loose trousers, the elastic band casting a thin coiled shadow on the chair, the mirror door reflecting a pale rectangle of light"),
(11, 3): (
 "a storage corner of a flat: an open wooden chest with its lid raised, a folded blanket and a spare blanket inside, an arrow of items being pushed in, a cardboard box and a folded carton beside it, a floor line",
 "a window on the upper left throwing a bright rectangle of light onto the open chest and the floor, the raised lid casting a hard-edged shadow across the wall, the blankets inside lit on their top edges"),
}

# ─────────────────────────────────────────────────────────────
# 第三批：幕 12–17（18 格）
# ─────────────────────────────────────────────────────────────
BATCH3: dict[tuple[int, int], tuple[str, str]] = {
(12, 1): (
 "a corner of a living room used as a small workout area: a pair of dumbbells on the floor, a rolled mat, a folded towel, a low stool, a window and a floor line running under the mat",
 "daylight from the window on the upper left falling across the mat, the dumbbells casting short solid shadows on the floor, an old person kneeling and rubbing a knee with the soft shadow under the knee on the mat"),
(12, 2): (
 "a small gym corner with a weight bench, a barbell resting on the floor, a wall clock and a folded towel on the bench, a floor line running across, one bare leg drawn in close-up beside it",
 "even overhead light across the bench and the barbell, the barbell casting a long soft shadow, the wall clock lit flatly, the close-up leg shaded inside the thigh to show the reduced volume"),
(12, 3): (
 "a gym corner with a pair of dumbbells on a mat, a chalkboard on the wall with a long age scale drawn across it and the part past thirty years drawn darker, a water bottle on the floor, a floor line",
 "cool daylight from the upper left across the dumbbells, the chalkboard lit evenly, the dumbbells casting small hard shadows on the mat, the fibres of the muscle bundle catching a warm rim light"),
(13, 1): (
 "a study wall with a large hand-drawn chart of descending steps pinned up above a wooden desk, an open notebook, a pencil and a mug on the desk, a window sill with a plant, a floor line under the desk",
 "soft daylight from the upper left across the pinned chart, the mug and the notebook throwing short crisp shadows on the desk, the chart paper casting a soft shadow on the wall behind it"),
(13, 2): (
 "a living room with a sofa, a low table, a window and a floor line, one end of a drawn figure fading into pale outline while the other end breaks into red fragments travelling away",
 "warm daylight across the sofa and the table, the faded end washed out with almost no shading, the red fragments bright against the muted room"),
(13, 3): (
 "an outdoor path on a slope: a steep bank of steps rising on one side and a long slope descending away on the other, a railing along the top, bushes at the foot, a young man with a full basket at the top and a middle-aged man with an empty basket at the bottom",
 "late afternoon sunlight coming from the upper left, the railing casting long striped shadows down the slope, both baskets catching the sun on their upper rims, the lower slope falling into shadow"),
(14, 1): (
 "a plain clinical-toned wall of the body interior: a drawn barrier membrane standing like a fence across the cell, a pile of red fragments stopped on the near side of it, a pale muscle shape on the far side, a floor line",
 "cool even light with a slight gradient, the barrier casting a thin vertical shadow on the wall behind, the fragments outside the barrier lit brighter than the muted muscle beyond it"),
(14, 2): (
 "a room with two drawn body outlines side by side, the left one young and upright on a park bench, the right one older and stooped on a chair with a walking stick, a window and a potted plant between them, a floor line",
 "soft daylight from the upper left falling on the young figure's shoulders, the older figure lit flatter and greyer, both casting soft shadows on the floor behind them"),
(14, 3): (
 "a kitchen table stacked with food: a plate piled higher and higher with egg, milk, meat and bean portions, a scale with a weight mark beside it, a glass of water, a table edge and a floor line",
 "even kitchen light from above, the pile of food casting a growing soft shadow across the plate, the scale catching a bright edge highlight, the water glass refracting a small band of light"),
(15, 1): (
 "a kitchen counter with a digital scale showing a weight mark, an older person standing beside it, a stack of small red protein blocks piled up to a marked line on the scale tray, a kettle and a cutting board behind",
 "daylight from a window on the upper left across the counter, the protein blocks casting a stack of small soft shadows, the scale face lit evenly, the kettle catching a bright metal highlight"),
(15, 2): (
 "a kitchen table with a row of food items laid out in a line: a slab of red meat, two eggs, a jug of milk and a bowl of beans, an arrow leading from them through a drawn stomach and intestine to a small red block, a wooden board and a jar behind",
 "daylight across the table from the upper left, each food item casting a small short shadow, the meat slab the darkest and most saturated, the stomach drawn with gentle inner shading"),
(15, 3): (
 "a home dining table with a chair standing away from the table, a glass of water, a bowl and a spoon, a tin of protein powder standing open on the table beside a mug, an older woman seated with the mug in both hands, a window and a cupboard behind",
 "warm daylight from the upper left falling on the table and the open tin, the tin casting a hard-edged shadow, the mug steam catching the light, the woman's face lit softly from the side"),
(16, 1): (
 "a desk with a thick official document open on it, a red round stamp pressed on the page and a pen beside it, an older person with a walking stick standing and pushing themselves up from the chair, a window and a bookshelf behind",
 "daylight from the upper left falling across the open document so the red stamp reads clearly, the document casting a thin shadow on the desk, the standing figure casting a long soft shadow on the floor"),
(16, 2): (
 "a flat living room seen from above: a rug, a low table, a walking stick fallen on the floor, a folded bed frame pushed against the wall, a lamp and a window, four icons drawn in a circle on the rug",
 "flat overhead daylight filling the room, the walking stick casting a thin hard shadow on the rug, the bed frame throwing a broad soft shadow against the wall, the lamp lit but weak"),
(16, 3): (
 "a home desk in the evening with a notebook open and a pen in the man's hand, a cup of tea, a small stack of notes, a desk lamp and a chair, a window showing dusk outside, a floor line",
 "the desk lamp casting a warm pool of light over the notebook and the hand, short sharp shadows from the pen, the window behind a dim blue rectangle, the rest of the room in shadow"),
(17, 1): (
 "a kitchen table with two bowls side by side, one heaped full and one scraped empty, a spoon in the empty one, a dish cloth and a plain wooden board behind, a window sill with a plant, a floor line under the table",
 "daylight from the upper left across the two bowls, the full bowl casting a round soft shadow, the empty bowl catching light on its clean inner curve, the table edge in gentle shading"),
(17, 2): (
 "a park path in the afternoon: a paved walkway, a bench, a young man holding up a thick bar and an older man holding up a thin one, an empty wheelchair parked beside the bench, trees casting dappled shade",
 "warm afternoon sunlight from the upper left, the trees casting dappled patches of light and shade across the path, both bars catching the sun along their top edges, the wheelchair casting a thin shadow"),
(17, 3): (
 "a street outside a building in the morning: a young person standing with a relaxed warm smile, a phone in one hand, a shopfront and a doorway behind, a bicycle leaning on the wall, a pavement line running across",
 "clear morning sunlight from the upper left casting a crisp shadow of the bicycle and the figure onto the pavement, the shopfront glass catching a soft reflection, the face lit warmly from one side"),
}

BATCHES = {1: BATCH1, 2: BATCH2, 3: BATCH3}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--batch", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    work = Path(args.work).resolve()
    dk = work / "design_v2.py"
    src = dk.read_text(encoding="utf-8")

    data = BATCHES.get(args.batch)
    if data is None:
        print(f"[err] 没有 batch {args.batch}")
        return 2

    # 按 D 块顺序定位：第 N 个 dict = 第 N 格（幕 = (N-1)//3 + 1）
    blocks = list(re.finditer(r"dict\(\n(.*?)\n\s*\),", src, re.S))
    if len(blocks) != 51:
        print(f"[err] 找到 {len(blocks)} 个 D 块（应为 51）")
        return 2

    # 从后往前替换，避免偏移
    edits = []
    for (sc, pc), (env, lit) in sorted(data.items()):
        idx = (sc - 1) * 3 + (pc - 1)
        if idx >= len(blocks):
            print(f"[err] 幕{sc}格{pc} 越界")
            return 2
        m = blocks[idx]
        body = m.group(1)
        # 🔴 逐字段解析（字段顺序各块不同，且末尾字段可能没逗号）
        fields = []          # [(name, value)]，value 不含引号
        others = []
        for ln in body.split("\n"):
            fm = re.match(r'  (\w+)="((?:[^"\\]|\\.)*)",?$', ln)
            if fm:
                fields.append([fm.group(1), fm.group(2)])
            elif ln.strip():
                others.append(ln)
        names = [f[0] for f in fields]
        if "environment" not in names:
            print(f"[err] 幕{sc}格{pc} 没有 environment 字段")
            return 2
        for f in fields:
            if f[0] == "environment":
                f[1] = env
            elif f[0] == "lighting":
                f[1] = lit
        if "lighting" not in [f[0] for f in fields]:
            ei = [f[0] for f in fields].index("environment")
            fields.insert(ei + 1, ["lighting", lit])
        nb = "\n".join(
            f'  {n}="{v}"' + ("," if i < len(fields) - 1 else "")
            for i, (n, v) in enumerate(fields)
        )
        if others:
            nb = nb + "\n" + "\n".join(others)
        edits.append((m.start(), m.end(), nb))

    for start, end, nb in sorted(edits, reverse=True):
        src = src[:start] + "dict(\n" + nb + "\n  )," + src[end:]

    ast.parse(src)
    print(f"✓ batch {args.batch}: 重写 {len(edits)} 格的 environment + lighting")
    if args.dry_run:
        print("[dry-run] 不写盘")
        return 0
    dk.write_text(src, encoding="utf-8")
    print(f"→ 已写 {dk}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
