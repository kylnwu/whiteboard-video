# 一格提示词的解剖：6 要素 / 1-2-3 格版式 / 定格算式 / 审核表格式

> 用途：写每一格的画面提示词时照着填；决定这一幕用几格；
> 算幕长与定格；出审核表给用户过。
> 关联：SKILL.md 铁律 4.27 / 4.31 / 4.32。

---

## 常驻规则（每次出图都要记住）

1. **每格只承载核心意思，不逐句翻译。**
   常识句、抽象句、过渡句**可以不画** —— 靠嘴念，画面定格。
   不要为了「画面覆盖每一句」把一格塞成小作文。
2. **检查器只能验证形式约束，创作决策不许外包给代码。**
   一旦提示词里出现不属于这条文案的东西（火焰、齿轮、仪表盘、账单、机器），
   **先怀疑检查器的词表，不是先怀疑提示词**。
   为了过检而改坏提示词 = 把审查器变成了创作者。
3. **每格必须写全 6 要素**（见下），光影/色彩/人物一致性在模板层。
4. **幕末定格 ≥2 秒、≤4 秒**，且必须是显式 `hold_ms`。
5. **审核表用 Markdown 表格**，不要拼图。
6. **画面里要出现文字 → 一律把中文原文写进 `text_zh`**，不许让模型自己编英文。
7. **过程类结论必须画成动态**（两个位置 + 箭头），不能只画静态结果。
8. **比喻词要先还原成真实机制再画**（体内分解 ≠ 取出体外）。
9. **同一格要多个元素同框时，声明 `coexistence` 契约**（元素清单 + 连接关系 +
   接触锚点 + 相对尺度），并用 `scripts/check_coexistence.py` 扫描挤元素措辞。
   → `references/element-coexistence.md`

---

## 一、6 要素：哪些是格级，哪些是全局

> 用户原话（规则本体）：「每一格画面都必须主物体（或人物）+环境细节+背景细节+
> 光影效果+色彩统一+人物形象一致性……这些都需要在画面提示词中准确写出来。」

| # | 要素 | 放哪 | 字段 |
|---|---|---|---|
| ① | 主物体（或人物） | **每格** | `subject` + `action` |
| ② | 环境细节 | **每格** | `environment` |
| ③ | 背景细节 | **每格** | `background` |
| ④ | 光影效果 | **全局** | 模板 `lighting` |
| ⑤ | 色彩统一 | **全局** | 模板 `palette_note` |
| ⑥ | 人物形象一致性 | **全局** | 模板 `character_sheet` |

⚠️ **④⑤⑥ 必须放模板层**（`templates/styles.json`）。
每格各写一遍 = 每格各画一遍不同光影、不同脸 → 整条视频散架。

全局三要素进最终提示词的位置：`style_templates.build_style_prompt()`
在 `Line weight` 之后拼入 `Lighting / Colour / Character consistency` 三段。

---

## 二、每格 environment / background 怎么写

### 示意图类（身体 / 部件示意）

```
environment: a flat cream paper surface as the ground plane, with one thin
  hand-drawn horizontal baseline rule running under the main subject and a
  small blank rectangular label card lying beside it

background: the far background is empty cream paper with a faint horizontal
  guide line crossing it and a subtle smudged paper texture, nothing else
  competing for attention so the main subject stays the only focus
```

### 场景类（真实场景）

```
environment: a subway carriage with rows of seats and grab poles   ← 保留原场景描述

background: the far background of the carriage is the row of windows above
  the seats with pale light coming through and a light smudged paper texture
```

⚠️ **场景类不要用示意图模板覆盖** —— 会丢掉「扶手椅」「厨房桌」这类真实场景物件。

**分类判据只看 `environment` 字段**里有没有具体场景名词
（armchair / subway / carriage / bathroom / kitchen / bedroom / room / table /
wall / floor / counter / shelf …）。
⚠️ 不要拿 `subject` 一起判 —— 示意图的 subject 里常出现
"room"/"table" 这类词，会把纸面示意图误判成场景。

批量补齐：

```bash
python scripts/fill_scene_elements.py --work $W [--dry-run]
```

⚠️ 它只改 `design_v2.py` 的 D 块 —— **先备份 design_v2.py**（那是唯一真源）。
改完必须重跑 `design_v2.py` 重生成 `prompts.source.json`。

6 要素闸门：

```bash
python scripts/check_prompt_elements.py --work $W   # 缺任一项 → 退出码 2
```

---

## 三、每幕格数（1 / 2 / 3）与版式

| 幕型 | 格数 | 版式 | 幕长窗口 | 适用 |
|---|---|---|---|---|
| 单图幕 | **1** | 单格居中，满安全带，**无格子线无边框** | 8.25–12.25s | 一句话一画面、金句、转折、结尾定帧 |
| 双格幕 | **2** | **上下堆叠的全宽格**（不是一高一矮） | 14.25–20.25s | 因果、前后对比、两步走 |
| 三格幕 | **3** | 上方两窄格（左+右）+ 下方一宽格 | 20.25–28.25s | 完整段落、三个并列要点 |

### 版式措辞（模型对措辞敏感，抄这几段）

```
n=3  two tall narrow cells side by side across the TOP of the safe band
      (each about 26% of the canvas width and 36% of the canvas height)
      and ONE wide cell filling the BOTTOM of the safe band
      (about 96% of the canvas width and 30% of the canvas height)

n=2  TWO full-width cells stacked VERTICALLY, the upper cell above the
      lower cell, each about 96% of the canvas width and 30% of the canvas
      height

n=1  ONE single tall illustration filling the whole safe band, centred,
      with NO grid and NO dividing lines
```

⚠️ **n=1 绝对不能在提示词里提 grid / cell boundaries / dividing lines**
（`gen_prompts` 同时会写 "Draw no frame, no border, no grid"，
两处矛盾 → 模型会真的画出格子边框）。

代码：`style_templates.composition_merged(n)` + `gen_prompts._CELL_POS` / `_GRID_SPEC`。

### 变格数的分幕

```bash
python scripts/solve_scenes.py --work $W --panels 3 --allow-mixed-cells
```

DP 对**每一幕**枚举可用格数，该段文案落在哪个时长窗口就用哪个格数；
同等条件下偏好格数少的（画面更简洁有力）。
每幕格数写进 `scene_bounds.json` 的 `panelsPerScene` 和
`scenes.source.json` 每幕的 `panels` 字段。

下游配套改动（都已落地）：
`gen_prompts` 校验放宽为「1~3 格」、`check_design` 不再强制 `scenes×3`、
`check_semantic` 按每幕实际格数遍历、`check_timing` 按每幕实际格数算每格时长。

---

## 四、定格：幕末静止的画面

```
幕长 = 格数 × 每格作画 + 起笔(0.25s) + 定格(2~4s)
每格作画 ∈ [6, 8] 秒
定格 ∈ [2, 4] 秒
```

**定格是幕间对齐的调节阀**：文案念完还有余 → 加长定格（画面停住等念稿）；
念稿很快 → 取下限 2 秒。

⚠️ **定格必须是一个显式的 `hold_ms` 参数，不能是「幕长减去别的」的剩余量** ——
按剩余量算出来实际定格可能只有 0.6 秒，规则等于没生效。

落地：
- `annotate.build_annotation(..., hold_ms=...)` —— 时间轴按它扣
- `wb.py` 渲染时从 `work/timing.json` 的 `freezeSec` 读出来传进去
- `check_timing.py` 校验定格 ∈ [2, 4] 秒
- `solve_scenes.py` 的 `FREEZE_MIN/MAX` 决定 DP 窗口

---

## 五、审核表格式（给用户过提示词用）

```bash
python scripts/make_review_table.py --work $W
```

**用 Markdown 表格，不要拼图、不要渲染成图片** —— 拼图浪费 token，
而且用户要的是能逐条对照的文本。

结构：

1. 顶部：幕数 / 格数分布 / 总格数
2. **全局要素表**（光影 / 色彩统一 / 人物一致性）—— 只列一次，指向模板字段
3. 每幕：
   - 小表格：`格 | 念的原文 | 画面该有什么 | 载体 | 视觉比喻`
   - 下面每格一个代码块：完整英文提示词
     （subject / action / posture / relationship / environment / background /
     shot / emotion_visual）

⚠️ 审核表的**列**要能回答「这格画的是不是文案真正讲的那件事」——
`画面该有什么`（meaning）和 `载体`（carrier）必须并排出现，
否则用户无从判断画面有没有偏移。

---

## 六、每格承载的是「核心意思」，不是逐句翻译

一格画面只承载它那段文案的**核心结论**（`meaning` 字段就是这件事）。
常识句、抽象句、过渡句**可以不画** —— 靠嘴念，画面定格。

不要为了「画面覆盖每一句」把一格塞成小作文；一格能表达一个结论就够。
画面表达不了的句子 → 用幕末定格吸收（念稿继续，画面停住）。

---

## 七、大师级提示词标准（环境 / 光影 / 中文文字 / 动态 / 锚点）

> 用户原话（规则本体）：「参考 baoyu-skills 或官方示例认真写生图提示词……
> 你应该知道用什么样有绘画功底的大师级角色来写这个提示词。」
> 「我说的"环境细节"你还是没有理解，没有在提示词里体现，所以大模型生成的画面还是那么单调。」

参考 `baoyu-article-illustrator/references/prompt-construction.md` 的分区结构
（FOCAL POINT / ATMOSPHERE / MOOD / LABELS / COLORS / STYLE）后得到的差距清单。
**字段落位**：`environment` / `background` / `lighting` / `text_zh` 四个字段，
由 `gen_prompts._panel_to_visual_element` 拼进 Treatment。

### ① environment 必须有「物件 + 材质 + 质感」

```
❌ a flat cream paper surface as the ground plane
✅ a domestic living room corner drawn in ink and colour on cream paper:
   a low wooden coffee table with visible grain and a rounded edge, a woven
   floor basket beside it with a folded cloth over the rim, a pair of house
   slippers on the floor, and a skirting board along the base of the back wall
```

判据：**能看出这是哪儿、有哪些东西、是什么质地**。只写「白纸 + 主体」= 单调。

### ② lighting 必须写全四件事

**光源方向** + **阴影落向** + **阴影软硬** + **接触阴影/反光**

```
✅ soft daylight entering from the window on the upper left, casting gentle
   short shadows to the lower right of each person, a faint shadow under the
   coffee table and the woven basket, and a soft contact shadow where each foot
   meets the floor; no harsh contrast and no dramatic spotlight
```

### ③ 画面里要出现文字 → 写中文原文

qwen-image 系列能渲染中文，但**必须把原文内容写进提示词**，否则模型自己编英文。

```
text_zh="the young woman's speech bubble contains the handwritten Chinese text
「我喝水都能胖」, the man's speech bubble contains the handwritten Chinese text
「我好久不吃饭了体重还是不动」"
```

`gen_prompts` 会自动追加约束：「渲染成中文手写体，不要翻译成英文、不要编别的词」。

### ④ 过程类结论 → 画成动态

> ⚠️ **圆盘/指针类必须用钟点定位**（相对位置推理会画反）——
> 详见 `references/element-coexistence.md` §三。

```
✅ TWO needles on that one dial: a solid BLACK needle pointing at the 65 at the
   SEVEN o'clock position on the lower LEFT of the dial and a DARK RED needle
   pointing at the 78 at the TEN o'clock position on the upper LEFT of the dial,
   ONE bold black arc arrow ON the white dial face, its plain tail at the ten
   o'clock mark beside the 78 and its ONE arrowhead at the seven o'clock end
   pointing down at the 65, the arc running ANTICLOCKWISE down the left edge of
   the dial face from the larger number to the smaller number
❌ one needle resting at the bottom
❌ a curved arrow drawn sweeping down from the high ghost needle to the low
   solid needle        ← 相对位置推理，模型会把箭头画反
❌ one pale ghosted needle resting high around the 78 mark
                       ← 淡色针会被当成阴影忽略，第二根针直接消失
```

**通则：变化类结论 = 「两个位置 + 箭头」，不是「一个结果」。**

**通则：箭头方向写绝对方位（钟点/左/右），不写相对推理（「从 A 绕到 B」）。**
单向箭头要双写：`ONE arrowhead` + 另一端 `plain tail`。

### ⑤ subject 开头必须有白板锚点句

```
a simple flat whiteboard sketch with clean heavy black outlines and soft pastel
colour fills, no shading and no realistic rendering, showing ...
```

缺锚点 → 画面漂到写实插画风（`check_style_drift.py` 会拦）。

---

## 八、语义忠实：比喻词先还原成真实机制

> 用户原话（规则本体）：「"取肌肉""拆肌肉"是指把肌肉分解掉提供给身体里的
> 其它地方使用，不是真的取出体外，不是用"刀"等工具割下来，
> 是身体自身把肌肉分解成氨基酸。」

**通则**：写每一格前先问一遍 ——

> **这个画面动作，在真实生理里会发生吗？会发生的话，是内部还是外部？**

| 原文动词 | 正确画法 | 错误画法 |
|---|---|---|
| 取 / 拆 / 砍 / 消耗（肌肉） | 肌肉**变细** + 细小碎片在**体内**沿箭头流动 | 抽出体外、刀割、剪切、被挖走一块、碎片飞离身体 |
| 切掉（器官）—— 原文在讲器官**性质** | 画**标记**（可牺牲 / 不可动），两类都完好 | 画「正在被切掉」的动作 |
| 存进肝糖原 / 脂肪细胞 | 容器**装满** | —— |
| 没有库存（蛋白质） | 空容器 + 旁边的散块 | —— |
| 闹饥荒 / 没吃的 | 空的容器 | **火 / 篝火**（语义相反：火=有热量=不饥荒） |

⚠️ 比喻载体（如「拆东墙补西墙」用砖墙）可以，但要**同时给本体线索**，
否则观众以为你在讲盖房子。

### 危险词扫描（`check_semantic.py` 已内置）

`pulled out` / `cut off` / `knife` / `chipped away` / `drifting off` /
`lifted out` / `removed from` … —— 命中即拦，提示词要改成
「肌肉变细 + 碎片在体内沿箭头流动」。

### 通用教训

**语义理解的错误不会自己暴露**：机器形式检测全绿，文案原意照样是错的。
每篇文案交付前，**逐格把动词过一遍**。


---

## 附：合规词表 = 单一真实来源（原 SKILL.md 正文，已下沉到本文件）

### C1. 提示词 schema v2 —— 强制逐槽位填写，脚本负责拼装
agent **不写整段提示词**，只写「画面决策」。

v1 的病根：LLM 自由写一整段提示词，把抽象叙事（情绪、关系、因果）原样塞进去，
而生图模型只认「主体+动作+场景+镜头」这种具象描述 → 跑偏。

每格必填槽位：

| 槽位 | 内容 |
|---|---|
| `subject` | 主体：谁/什么，有几个 |
| `action` | 可见动作：正在做什么（抽象词不许进） |
| `posture` | 身体姿态：可画的具体状态 |
| `relationship` | 关系：用**可见动作**表达（❌"依赖" ✅"leaning heavily on"）|
| `environment` | 场景环境（只能写文案里有的） |
| `shot` | 镜头：close/medium/wide + eye level/high angle/low angle |
| `emotion_visual` | 情绪的视觉表达：**只用姿态/光影暗示** |
| `intent` | 对应原文哪一句（中文，**机器校验用**）|
| `mood` | 画面整体氛围（色调/空气感） |
| `why` | 一句话画面决策理由（中文，**人看的**）|

可选：`key_action`（本格动作词，覆盖 entry 层）、`must_include`、
`must_not_include`、`no_figure`（纯物体格，跳过姿态检查）。

⚠️ `emotion_visual` vs `mood`：前者 = 单个主体的情绪（姿态表达），
后者 = 整幅画面的气氛（氛围/色调）。
⚠️ `intent` vs `why`：前者 = 对应原文哪一句（机器校验/反向校验表的锚点），
后者 = 为什么这么画（人看的，复盘用）。

**硬拦 8 类问题**（`validate_panels_v2`）：
1. 缺必填槽位
2. `key_action` 不在文案里
3. `action`+`posture` 没体现 `key_action` 的姿态（查 `POSTURE_LEXICON`）
4. `must_include` 的元素不在文案里 ← **防脑补的主力**
5. 画面槽位出现抽象词 ← 中英双语黑名单
6. `environment` 出现「加戏道具」（电脑/咖啡/手机…）
7. 各 panel 主体雷同
8. **比喻被画成字面物**（`METAPHOR_TRAPS`，见 C4）

**校验器的 3 次修正**（都是被误报逼出来的）：
| 初版 | 问题 | 现在 |
|---|---|---|
| 只查 posture 槽位 | 动作词写在 **action** 里 → 误报 20 条 | action + posture 一起查 |
| environment 里任何不在文案的词都报 | 把「三道坎→石头台阶」这种**必要视觉化**当脑补 | 只查 `PROPS_BLACKLIST`（加戏道具） |
| 子串匹配 | `"open"` 里含 `"pen"` → 误报 | 词边界 `\b...\b` |

⚠️ **词边界匹配**和**词典同义词宽度**都很重要：词典太窄会把
"pass the item" 判成没体现「送」，逼 agent 用词表里的标准说法 ——
这反而是好事（用词统一，模型更容易识别）。

**反向校验**（零 LLM 成本）：`wb.py prompts` 额外生成 `prompts.reverse.json`，
把每格的「文案 ↔ 锚点 ↔ 意图 ↔ 最终提示词」列成对照表，
一眼看出哪格在自说自话。

**few-shot 范例**：`templates/prompts.fewshot.md`（5 组范例）。
⚠️ **词典要跟着文案扩**（v1 只有 38 个动作词，v2 扩到 70+）：
每个词都要配**可见动作**的英文同义词，不能是抽象状态。

⚠️ **别手写最终 prompt**：绕开槽位拼装 = 抽象词有机会混进画面描述。
显式写出动作和关系是**提高画面信息量**的关键 —— 只写主体时模型经常只画一样东西。

视觉规范（纸底色、禁文字、禁写实…）由 `gen_image.py` 的 `STYLE_RULES`
和 `NEGATIVE_PROMPT` 自动附加，**不要在提示词里重复写**（重复写互相干扰）。

### C3. ⚠️ 线稿骨架 = 渲染器的物理约束，不是审美偏好

渲染原理（`vendor/render/render_stream_whiteboard.py`）：
① 原图的**暗区**被当墨迹涂黑 → ② 再用**原图颜色**刷回去。
所以原图是**实心色块/水彩** → 墨迹=整个色块 → 渲出**实心色块人**，白板感彻底丢失。

**解法（按风格分级，不是全局统一）**：模板字段 `line_art`（true/false，**必填**）。

| line_art | 风格 | 渲染出来是 |
|---|---|---|
| **true** | sketch-cream / ink-notes / notion-minimal / blueprint-tech | **白板线稿**（墨迹=线条）|
| **false** | vector-flat / retro-pixel / screen-print / watercolor-warm / nature-organic / fantasy-story | **彩色手绘动画**（墨迹=色块，保留该风格质感）|

- `line_art=true` → 拼上 `Line-art skeleton` 段，负向词加
  `solid silhouette fill / opaque fill / flat poster art / colored blob`
- `line_art=false` → **不套这两条**，保留该风格本来的质感

⚠️ 加新风格模板时**必须显式写 `line_art`**（校验器会报错提醒）。

**颜色的链路（实测自渲染器源码）**：
1. 墨迹阶段：铺**原图灰度**（黑）
2. 上色阶段：`_color_stamp` 用**原图颜色**刷回去 → 主体原色被保留
3. 背景：`_match_original_background()` 换成画布底色

所以**彩色风格是可行的**，只要浅底。
实测：`wb-vector-flat` 深色轮廓+彩色块完整渲染出来 ✓；
`wb-watercolor-warm` 主体完整、背景正确替换 ✓。

⚠️ **硬约束：浅底 + 深主体**（不是审美，是渲染器的物理约束）。
`cv2.adaptiveThreshold` 找暗像素当墨迹，底深主体浅（黑板粉笔、夜景）阈值分不开
→ **画出空白**。所以 `style_templates.load_templates()` 会**硬拦**深底模板
（背景亮度 < 150 或墨色不比背景暗 → 直接报错）。

**墨迹块数体检**（改风格后跑，渲染器吃 adaptiveThreshold 的连通块）：
```bash
python -c "
import cv2,numpy as np
from pathlib import Path
for f in sorted(Path('DIR').glob('*.png')):
    g=cv2.cvtColor(cv2.imread(str(f)),cv2.COLOR_BGR2GRAY)
    th=cv2.adaptiveThreshold(g,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY,15,10)
    n=cv2.connectedComponentsWithStats(((th<128)*255).astype(np.uint8),8)[0]-1
    print(f.name,n,round((th<128).mean()*100,1))"
```
基准：sketch-cream 约 6 块 / 1.5%。**几十块以内正常，上千块要警惕**（碎成噪点）。

### C6. ⚠️ 构图必须用脚本量，不能靠肉眼

「画面空不空」肉眼看没有记忆点，也无法比较两次出图。
只写主体描述时，模型会按**物体的真实比例**画 ——
「一辆自行车」→ 主体只占画面高度 **22%**，上下各空 35%，
手机上就是一条细带浮在空白纸上。

解法：每幕给 `composition` 字段（怎么把主体填满竖版画面），
脚本拼装时拼到 prompt 末尾。模型还会因此**换掉不合适的主体** ——
「自行车」（横扁）自动变成「飞轮」（竖直），天生适合 9:16。

实测对比（同一句「上级不在市场照样能跑」）：

| | 主体 | 构图 | 画面高度占比 |
|---|---|---|---|
| 无 composition | 自行车 | — | 0.22 ❌ |
| 有 composition | 飞轮 | 飞轮主导画面中央，轴对齐画框 | 0.65+ ✅ |

体检脚本：
```bash
python scripts/check_composition.py work/demo/images          # 报告
python scripts/check_composition.py work/demo/images --strict # 超标退出码 1
```
⚠️ 典型超标：**高占比 < 0.45** = 主体太小。修法是改该幕的 `composition`，
必要时**换主体**（横扁的自行车 → 竖直的飞轮）。
阈值与实测标定表见 `references/visual-prompt-authoring.md`。

⚠️ **构图指令禁止写「两侧留空」**：过度留白让主体在源图里就小，
缩进格子后更小，整屏「画面空」。
正确写法：**主体占 70-85% 高 / 75-90% 宽，四周只留 10-15% 匀称边距**，
并禁止 "subject small and floating in a large empty frame"。
`style_templates.COMPOSITION_PANEL` 与 `gen_image.PANEL_STYLE_EXTRA`
**两处必须同步**，否则两条指令打架。
