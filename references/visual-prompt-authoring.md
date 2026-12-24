# 画面提示词逐字段写法（agent 用）

`prompts.source.json` 每幕一条。**校验会拦下的问题，脚本会明确指出哪条哪个字段**，
改完重跑即可。

## 字段速查（schema v2）

⚠️ **以 SKILL.md §17e 的 `V2_REQUIRED` 为准**（那是校验器真正强制的清单）。
本表是写的时候的手感说明；两边不一致时以 §17e 为准，并回来修本表。

| 字段 | 作用 | 写错的后果 |
|---|---|---|
| `text` | 该幕文案，照抄分镜 | key_action 校验基准错位 |
| `key_action` | 这句最关键的中文动作词（逐字在 text 里） | 画面抓错重点 |
| `subject` | 主体：谁/什么，几个 | 泛化描述，语义脱钩 |
| `action` | **可见动作**：正在做什么 | 抽象词混进来，模型只能瞎猜 |
| `posture` | 该动作的**英文姿态 + 朝向** | **画面姿态反了**（最高频坑） |
| `relationship` | 主体之间的关系，**用可见动作表达** | 模型画不出「依赖」这种关系 |
| `environment` | 场景环境（**具体场所 + 场景基底物件 + 材质**） | 只写文案里有的 → 被黑名单逼成 `plain cream paper background`，画面**没有场景** |
| `background` | **背景细节**：远景层次/墙面材质/留白辅助线 | 背景漂移，每格像不同的视频 |
| `detail_zh` | **中文版画面细节描述**（环境/背景/光影/表情四层） | 用户审提示词时看不出细节写没写 |
| `shot` | close/medium/wide + eye level/high angle | 主体太小（手机上是一条细带） |
| `emotion_visual` | 情绪的视觉表达，**只用姿态/光影暗示** | 抽象情绪直接进画面 |
| `mood` | **氛围 + 光线色温 + 情绪**（**一个字都不许碰画风**） | 写画风 = 与全局 style 段打架 → 模型随机取舍 → 每次出图不一样 |
| `intent` | 对应原文哪一句（**机器校验用**） | 反向校验表没锚点 |
| `why` | 一句话画面决策理由（**人看的**） | 复盘时不知道为什么这么画 |
| `must_include` | 必须出现的元素（逐字在 text 里） | 脑补的主力防线，漏了画面会空 |
| `must_not_include` | 明确不要出现的（防脑补） | — |
| `coexistence` | **元素同框契约**：哪些元素必须同框 + 连接关系 + 接触锚点 + 相对尺度 | 同格元素互相挤掉（人站到地上、秤不见了） |
| `no_figure` | 纯物体格（齿轮组/台阶），跳过姿态检查 | 误报 |

⚠️ **v1 的 `elements` / `composition` 字段已经不在 v2 必填里** ——
竖版构图改由 `shot` + `environment` + 风格模板的构图规范控制，
信息量改由 `subject` + `action` 显式写出。

## posture：姿态必须带朝向

只写动作不够——**必须写清朝向**，否则模型自由发挥：

| key_action | posture 必须含（任一） |
|---|---|
| 立 / 站 | standing upright, upright, vertical, erect, standing, on its feet |
| 躺 | lying, reclining, lying down, horizontal, flat on the ground |
| 靠 | leaning, resting against, propped, braced against |
| 踩 | standing on, stepping on, treading on |
| 托 / 扶 | holding up, supporting, carrying, steadying |
| 举 | holding up, raising, lifted up, held aloft |
| 推 / 拉 | pushing, shoving / pulling, dragging, hauling |
| 扔 / 掉 | throwing, tossing, dropped on the ground / falling, dropping |
| 倒 | fallen over, collapsed, toppled, tipped over |
| 抱 | hugging, holding, embracing |
| 挂 / 悬 | hanging, suspended / suspended, floating above, hovering |
| 沉 / 陷 | sinking, sunken, submerged |
| 裂 / 断 | cracked, split, broken apart / broken, snapped, severed |
| 起 / 升 / 降 | getting up, rising / rising, ascending / descending |
| 跨 / 跳 | stepping over, striding over / jumping, leaping |
| 转 / 自转 | rotating, turning, spinning / rotating on its own, spinning by itself |
| 重复 | repeating, looping, the same box again, going round again |
| 围 / 堵 / 漏 | surrounding, encircling / blocked, choked, plugged / leaking, escaping through |

⚠️ 词典在 `scripts/gen_prompts.py` 的 `POSTURE_LEXICON`（**已扩到 70+ 词**）。
**加新词要同时加进词典**——否则该词不触发校验，等于没校验。

⚠️ **词典同义词要写宽**：太窄会把正确表达判成没体现动作
（"pass the item" ≠ "passing"、"patting" ≠ "扶"），逼 agent 改用词表里的
标准说法——这反而是好事（用词统一，模型更容易识别）。
但**泛词别进 strong 词典**：命中了也说明不了什么。

### 姿态反了的具体案例

文案「主心骨要立得住」→ 画面里人靠着的石板是**斜躺**的。

❌ 坏：
```json
{"key_action": "立",
 "posture": "a person leaning against a tilted stone slab lying at an angle"}
```
→ 校验报 `posture 没体现动作 '立'`

✅ 好：
```json
{"key_action": "立",
 "posture": "a person standing upright and vertical, feet planted firmly on a vertical stone pillar",
 "subject": "a person standing tall and straight on a vertical stone pillar"}
```

## subject：画具体的东西，不画字面翻译

| 文案 | ❌ 字面/泛化 | ✅ 视觉隐喻 |
|---|---|---|
| 以为自己缺流量 | a single cat sitting by a window | 人拿筛网接水，水从网眼漏下去 |
| 可重复跑的内容系统 | a hand holding a smartphone | 环形轨道 + 方块循环 + 箭头 |
| 拆成三十个片段 | a stack of video clips | 原木 + 锯子 + 切好的整齐木板 |

原则：**用具体的物件/动作表达抽象概念**，让观众一眼能连上意思。

## elements：列出来才提信息量

只写主体时模型经常只画一样东西，画面空。显式列 2-3 个元素（都在同一格里）。

## composition：填满竖版

> ⚠️ 这是 **v1 的竖版构图字段**（主体占多大 + 补竖向元素）。
> **同格元素必须共存的场景，用 `coexistence` 字段，不要复用 `composition`** ——
> 两义混用会把竖版构图文案当成契约前置到 Subject 段。
> → `references/element-coexistence.md` §二

只写主体时模型按**物体真实比例**画——「一辆自行车」主体只占画面高度
**22%**，上下各空 35%，手机上就是一条细带。

写法要含：主体占多大 + 主体在画面哪个位置 + 怎么补竖向元素。

```
"tall vertical frame, the figure and pillar filling most of the height, small margin above and below"
```

横扁的物体（自行车/桌子/车）要**主动加竖向元素**（灯柱/门框/竖直支架）。

出图后用 `python scripts/check_composition.py <images目录>` 量：
高占比 < 0.45 = 主体太小，必须改 composition 重出。

### 构图体检的阈值与实测标定

阈值是标定出来的，不是拍的（算墨迹像素包围盒 ÷ 画布尺寸）：

| 指标 | 合格区间 |
|---|---|
| 宽占比 | 0.55 - 0.85 |
| 高占比 | 0.45 - 0.85 |
| 垂直中心 | 0.40 - 0.60 |
| 上/下留白 | 各 0.05 - 0.30 |

实测样例：

| 图 | 宽占比 | 高占比 | 垂直中心 | 上留白 | 下留白 | 判定 |
|---|---|---|---|---|---|---|
| 自行车（无 composition） | 0.94 | **0.22** | 0.53 | 0.42 | 0.35 | ❌ 主体太小 |
| 飞轮（有 composition） | 0.72 | **0.49** | 0.47 | 0.23 | 0.28 | ✅ |
| 人登三级台阶 | 0.59 | 0.41 | 0.42 | 0.22 | 0.37 | 偏小 |
| 柱子撑横梁 | 0.81 | 0.70 | 0.55 | 0.20 | 0.10 | ✅ |
| 齿轮组 | 0.63 | 0.56 | 0.49 | 0.21 | 0.23 | ✅ |
| 伸手递绳 | 0.73 | 0.57 | 0.45 | 0.16 | 0.27 | ✅ |

**关键对比**：同一句「上级不在市场照样能跑」，
无 composition → 自行车（横扁）→ 高占比 0.22；
有 composition → 飞轮（竖直）→ 高占比 0.49。

**根因**：模型按物体的**真实比例**画，不考虑画布是 9:16 竖版。

## 六要素：每格画面必须写全（缺一项 = 出图不稳）

| # | 要素 | 放哪 | 字段 |
|---|---|---|---|
| ① | 主物体（或人物） | **每格** | `subject` + `action` |
| ② | 环境细节 | **每格** | `environment` |
| ③ | 背景细节 | **每格** | `background` |
| ④ | 光影效果 | **全局** | 模板 `lighting` |
| ⑤ | 色彩统一 | **全局** | 模板 `palette_note` |
| ⑥ | 人物形象一致性 | **全局** | 模板 `character_sheet` |

⚠️ **④⑤⑥ 必须是跨幕统一的，所以只能放模板层**
（`templates/styles.json`，由 `build_style_prompt()` 拼进每张图的提示词）。
每格各写一遍 = 每格各画一遍不同光影、不同人物 → 整条视频散架。

⚠️ **①②③ 不能只写「a plain cream paper background」** ——
那等于没写环境。示意图类也要给：地面平面 + 基准线 + 标签卡 + 留白辅助线 + 纸纹。
场景类要给：具体场景物件（车厢/厨房桌/卧室）+ 远景层次 + 墙面材质。

## 提示词质量三轴：分镜感 / 场景感 / 物件真实性

> 🔴 **2026-12-11 用户指出的最大漏项**：
> 「每一格的生图提示词写的有问题，**没有视频分镜的效果和场景、物品真实性**等问题，
> 改了无数遍」—— 复盘时只盯了「风格矛盾」「乱码」这类**显性缺陷**，
> 漏掉了**提示词本身写得不够好**这件**更大的事**。

**为什么显性缺陷查得出来，质量问题查不出来**：
风格矛盾会画成肉眼可见的「劣质线稿」，一眼能看出；
但「每一格都是中景」「物件没材质」「场景是空白」——
每一格单看都「还行」，拼起来就是一条**没有分镜节奏的平铺视频**。
⇒ **必须用指标查，不能靠看单格。**

### 轴 1 · 分镜感（景别 + 角度要有节奏）

**景别单一 = 没有视频分镜效果。** 51 格全是 `medium shot`，
出来就是一段「同一个机位反复推近拉远」，不是分镜。

| 指标 | 合格线 | 怎么破 |
|---|---|---|
| 同一景别占比 | **< 50%** | 关键物件给 `close shot`，交代环境给 `wide shot` |
| 角度分布 | 至少 2 种（eye level / high angle / low angle） | 俯视看器物、平视看人、仰视看对比 |
| 「重点格」密度 | 每幕至少 1 格 `close` 或 `extreme` | 数字/结论/关键道具 → 特写 |

⚠️ **`shot` 合法 ≠ 分镜好。** `close/medium/wide` + `eye level/high angle` 只过格式校验；
全是 `medium shot` 照样过。⇒ 景别分布要**单独查**（`prompt_integrity.py` 的 R3）。

### 轴 2 · 场景感（每格都要「在哪儿」）

**画面没场景 = 模型画了张漂浮的图。** 根因不是「写少了」，
是「写了也会被拦」——加戏道具黑名单把桌子/椅子/手机/台灯全当脑补道具，
于是 `environment` 只剩 `plain cream paper background`。

⇒ **黑名单必须分级**（`gen_prompts.py`）：

| 级别 | 内容 | 判定 |
|---|---|---|
| `PROPS_BLACKLIST_STRICT` | 咖啡机/投影仪/盆栽/白板/花瓶/便利贴 | **FAIL**（真加戏，暗示别的生活方式）|
| `PROPS_BLACKLIST_SCENE` | 桌子/椅子/手机/台灯/床/书本/杯子 | **只提示，不阻断**（场景基底，任何房间都有）|

**每格 environment 要给三样**（场景类）：
① 具体场所（客厅角落 / 厨房台面 / 地铁车厢）
② 场景基底物件 + **材质**（木桌带木纹、编织篮、搪瓷杯）
③ 远景层次 + 墙面材质

### 轴 3 · 物件真实性（材质词）

**没有材质词 = 物件画成符号。** 一张没有 `grain`/`woven`/`glossy`/`seam`
的桌子，出来就是「桌子的符号」，不是一张真实的桌子。

每格的 `environment` / `subject` 至少 1 个材质/结构词：
`grain`（木纹）· `woven`（编织）· `brushed` / `glossy` / `matte`（金属质感）·
`rounded edge` · `seam` · `stitch` · `scratch` · `chipped` · `transparent`

⚠️ **示意图类例外**（纯图表格）：要「地面平面 + 基准线 + 标签卡 + 留白辅助线 + 纸纹」，
不要求材质词。

### 轴 4 · 可画性：画面里每样东西都要是**真实世界里存在的**

**症状**：出图「手不像手、肌肉不像肌肉」，抽象概念**根本没落到画面**，
用户看了「很不舒服」—— 但写提示词时每一项都觉得「写到了」。

**根因**：提示词写了一个**物理寓言式操作**（把 A 从 B 里抽出来、飘向 C），
它**在真实世界里不存在** ⇒ 模型没有可参照的对象 ⇒ 只能画成符号堆砌。

❌ 不可画（物理寓言）：
```
several thick red muscle bundles being drawn one by one out of the arm
and floating towards the ledger, leaving shallow dents in the arm
```

✅ 可画（现实场景）：
```
a young man sits on a chair beside a wooden dining table, his short sleeve
rolled up above the elbow, his bare upper arm held out and turned toward the
viewer, the arm drawn in natural skin colour with a clearly rounded biceps
bulge and two soft curved contour lines that follow the real shape of the arm,
and his other hand is raised with the index finger touching that upper arm,
the hand drawn as a real human hand with five clearly separated fingers,
a visible thumb, rounded knuckles and short fingernails curling naturally,
and on the table in front of him lies an open paper account book whose two
pages show only plain horizontal ruled lines, every line ending in one bold
hand-drawn cross mark and no writing or letters anywhere, with a ballpoint
pen resting across the edge of the right-hand page
```

**判定问句（写每一格都问一遍）**：**这张图能拍出来吗？** 拍不出来 ⇒ 不可画。

#### 抽象概念怎么落到现实

| 概念 | ❌ 物理寓言 | ✅ 现实表达（同处一室，互相印证）|
|---|---|---|
| 跟你算肌肉 | 肌肉块从手臂飘进账本 | 他用手指着自己上臂的肌肉 + 桌上账本已打好勾 |
| 亏一顿欠一顿 | 东西被抽走留下凹痕 | 账本上一行行勾记号 + 空着的碗 |
| 蛋白质被消耗 | 蛋白块被吸走体外 | 肌肉线条变细 + 箭头在**体内**沿轮廓流动 |

⇒ **规则**：抽象概念 = **一个现实物件（账本）+ 一个现实动作（指/勾/记）+ 同一空间**。
不要拿「符号之间的物理转化」当表达。

#### 人体部位必须写真实解剖特征

只写 `a hand` / `a bare arm` ⇒ 模型给符号。必须给：

| 部位 | 必须写到的特征 |
|---|---|
| 手 | `five clearly separated fingers` · `a visible thumb` · `rounded knuckles` · `short fingernails` · `curling naturally` |
| 上臂 / 肌肉 | `natural skin colour` · `a clearly rounded biceps bulge` · `curved contour lines that follow the real shape of the arm` |
| 脸 | `genuine recognisable human features` · `never a cartoon face or a blank oval` |

#### 审片加一条「不适感」

身体被拆解 / 被抽出 / 解剖示意 / 悬浮的器官块 ⇒ **直接判不合格**。
「看着不舒服」不是风格偏好，是硬伤。

⚠️ **闸门**：`prompt_integrity.py` 的 **R6 · 超现实身体操作扫描**（与 `METAPHOR_TRAPS` 并列，
**不看文案**）—— 画面槽位出现 `drawn out of the arm` / `pulled out of` /
`floating towards` / `leaving dents` / `chunks of muscle` / `extracted from` ⇒ **FAIL**。

⚠️ **`METAPHOR_TRAPS` 只在「文案里有比喻词」时才触发** ⇒ 文案写「跟你算肌肉」、
画面写「肌肉被抽出来」⇒ **拦不住**（真实漏网）⇒ 身体类超现实操作必须**无条件拦**。

### 中英必须同向（审查面 = 执行面）

**用户审的是中文 `detail_zh`，模型读的是英文 prompt。**
两边说反了 ⇒ 用户看不出问题 ⇒ 只能出图试错 ⇒ **改了无数遍**。

⇒ 中文写了「线条统一为粗重近黑的墨线」，英文里就不能出现 `thin outlines`。
⇒ 闸门 `prompt_integrity.py` 的 R5 专查这一条。

⚠️ **写中文画风句时只写「画风句式」**：`线条统一为XXX` / `线条是XXX`。
「细基准线」「肌肉条变细」是**草图元素**和**叙事内容**，不是画风 —— 检查器会排除。

## 关系/替换类视觉：模型只会画「东西」，不会自己补「关系」

**症状**：该有的箭头/连线/替换关系没画出来，只剩并排的两个物件。
画面看着「有东西」，但**语义完全错了**（灰头像→彩头像的替换，变成了两张并排相框）。

### 三层锚定（缺一层就掉一层）

| 层 | 作用 | 写法 |
|---|---|---|
| **位置锚** | 东西在哪 | `floating directly above that person's head`（不是「上面」而是「头顶正上方」）|
| **形状锚** | 是什么形态 | `A LARGE THICK BOLD BLACK ARROW ... WITH A BIG SOLID TRIANGULAR ARROWHEAD` |
| **方向锚** | 朝哪 | `POINTING RIGHT FROM THE GREY FRAME TO THE COLOURFUL FRAME` |

⚠️ **光有方向不够**：写 `one thick arrow drawn from the grey frame across to the colourful one`
—— 这句放在长句末尾、被前面多个分句稀释，模型给了它很低的权重，直接不画。
**位置锚 + 形状锚 + 独立强调**（大写关键词 / 单独分句 / 放在描述主体的**后面但独立成句**）
三者齐了才稳。

### 替换关系 vs 并排关系：句式必须能区分

```json
❌ "two round profile picture frames side by side, the left frame holding X and the right frame holding Y"
   → 模型读成：两个相框并排摆着

✅ "two round profile picture frames side by side, the left frame holding X and the right frame holding Y,
    AND BETWEEN THE TWO FRAMES A LARGE THICK BOLD BLACK ARROW POINTING RIGHT FROM THE GREY FRAME TO THE COLOURFUL FRAME"
   → 模型读成：左边那个被箭头指向右边那个
```

⚠️ **“AND” 开头的大写分句**是这里的有效手法：它把关系从句从「补充描述」提升为
「并列的核心元素」，模型不会当修饰语省掉。

### 🔴 关键画面信息必须落在**模型看得见的字段**里

`subject` / `action` / `environment` / `posture` / `shot` 会进 prompt；
`meaning` / `why` / `intent` / `carrier` / `visual_analogy` **不会**。

⇒ 文案里的核心概念（「不减十斤不换头像」）如果只写在 `meaning` 里，
**出图里必然没有**。⇒ 核心概念必须在 `subject` 里有对应的**可见载体**。
⇒ 审查时要问的是：「这句话，模型读得到吗？」而不是「这条信息写下来了吗」。

## 中文版画面细节描述（`detail_zh`）

英文提示词是给模型的，**用户审的是中文** —— 对照表里必须有一列中文的画面细节说明，
否则用户看不出「环境/光影/表情细节」到底写没写。

四层，顺序固定：

```
① 环境细节  ② 背景细节  ③ 光影细节  ④ 表情/姿态细节
```

写法（示意图类样例）：

```
米黄纸面打底，纸纹轻微可见，边缘留一圈空白；画面中央是{主体}，{主体细节}；
主体下方压一条手绘细基准线，右下角放一张空白小标签卡；背景保持大面积留白，
只有一道极淡的水平辅助线和轻微纸纹，不跟主体抢注意力；光线是左上方窗户
洒进来的柔和均匀顶光，投影短而淡落在右下，不打硬光、不做戏剧化打光；
线条统一为粗重近黑的墨线，色彩只点缀在主体关键部位，整体配色统一为
米黄加低饱和马卡龙色
```

⚠️ **主体细节必须逐格手写** —— 模板套话会让画面一样、审起来没信息量。
「三个人各说各话」和「地铁里扶杆打瞌睡」的主体细节必须不同。

闸门：`scripts/check_prompt_elements.py --work $W`（①-③ 逐格查，④-⑥ 查模板），
已接进 `scene_pipeline.py`。

## 比喻守卫：比喻绝不画成字面物

文案里的比喻词，画成它**字面对应的东西**就是画错了意思。

| 文案词 | ❌ 字面物（会被拦） | ✅ 该画什么 |
|---|---|---|
| 打鸡血 | 针管 / 注射器 | 独自大步前行，身边无人推 |
| 主心骨 | 脊椎骨 / 骨架 | 双脚分开站稳、脊背挺直 |
| 挑起来 | 扁担 / 竹竿 | 以他为中心主持一场小活动 |
| 盘子做大 | 盘子 / 托盘 | 三级向上的台阶 |
| 拉车 | 拉着带轮子的车 | 一前一后扛东西 |
| 打气 | 打气筒 / 气球 | 鼓起来的轮廓 |
| 上发条 | 拧发条钥匙 | 齿轮开始转 |
| 躺平 | 脸朝下趴着 | 往后一靠、双手一摊 |
| 取/拆/砍肌肉 | 蛋白块被抽出来、用刀割 | 肌肉**变细** + 碎片**在体内**沿箭头流向别处 |
| 闹饥荒 | 一堆篝火 | 空粮仓 + 空饭碗（**火=有热量=不饥荒，语义相反**） |
| 非生命器官可牺牲 | 灰色部分被削掉 | 生命器官标红+锁标记，非生命器官标黄+向下标记，**两类都完好** |

🔴 **生理类比喻的判断标准：这个动作在真实生理里会发生吗？发生在内部还是外部？**

科普讲的是身体内部代谢时，画「取出体外 / 用刀割 / 碎片飞离身体」一律是错的
—— 身体是把自身肌肉里的蛋白质**分解成氨基酸**，在**体内**运到需要的地方用。
判据：❌ 抽出体外、刀割、剪切、被挖走一块、碎片飞离身体；
✅ 肌肉变细变小 + 细小碎片始终在轮廓**内**沿箭头流动。

⚠️ 语义类科普还有一类反向错误：**把「还在的东西」画成空的**。
原文说「脂肪只能提供能量、没那么多额外好处」→ 脂肪**还在**，
画面要画它**饱满但只被取用**，不能画成空桶（那等于说脂肪被用光了）。

**两道防线**：
1. 校验器 `METAPHOR_TRAPS`（`scripts/gen_prompts.py`）——
   文案有比喻词 + 画面槽位有对应字面物 → **直接报错**
2. 负向词兜底：`needle, syringe, spine, vertebra, carrying pole, platter`

⚠️ 校验只查**画面槽位**（subject/action/posture/relationship/environment/mood），
不查 `intent`/`why`（那是中文说明，允许提比喻词）。

⚠️ **词边界匹配**：`plate` 不能命中 `template`。
新增比喻词时，同步加进 `METAPHOR_TRAPS` **和**负向词。

## 分镜三条手法

**① 一格只承载一个核心视觉动作**
画面塞多件事就乱。「客户沟通/服务做好/学习组织」三件事塞一格 → 模型三个都画不好。
要么拆成多格，要么用简洁符号概括成「一人独立处理事务」一格。

**② 首尾对照 —— 同一张脸，只换姿态**
线稿里最吃香的手法，因为反差比文字有力。拆镜时**主动找**：

| 文案 | 画面 |
|---|---|
| 「主心骨要立住」 | 正面站立，双脚分开与肩同宽，脊背挺直，目光坚定向前 |
| 「他不愿意自己站起来」 | 瘫坐在地面，耷拉脑袋不肯起来（**跟开头首尾呼应**）|
| 「靠别人哄、催、拉着走」 | 前面一人耷拉脑袋肩膀垮，后面一人伸手推他后背催促 |
| 「真正有本事的人」 | 同一个人独自大步前行，抬头挺胸，身边空无一人 |

**③ 抽象概念 → 大家都认得的几何符号**

| 概念 | 画面 | 符号 |
|---|---|---|
| 运营能自己转 | 三个咬合齿轮，一只手轻搭齿轮上，齿轮运转 | 齿轮 |
| 上级不在也能跑 | 人背向画面走远，身后是运转中的循环箭头圆环 | 圆环箭头 |
| 每天每周每月有节奏 | 横向流程轨道 + 规律节点标记，人沿轨道从容走 | 轨道 + 节点 |
| 三道坎 | 三级向上的台阶，台阶通向画面高处 | 台阶 |

⚠️ 符号必须**简洁线条**，复杂插画线稿画不出来。

## 多画面模式（--panels N）

每幕写 `panels` 数组，**每个 panel** 填 v2 那套槽位
（`subject`/`action`/`posture`/`relationship`/`environment`/`shot`/
`emotion_visual`/`intent`/`mood`/`why`；`text`/`key_action` 留在 entry 层），且：

- **各 panel 主体不能雷同**（雷同 = 白画，校验会拦）
- **每格一个核心视觉动作**（见上「分镜三条手法」）
- 顺序 = 文案出现顺序（画面按顺序依次揭示）
- 子图用**方形画布 1:1 + 方形构图规范**（prompt 里要写
  "fill the square frame, touching near all four edges"），
  沿用竖版构图会让模型画成瘦长条

## 用户指出一个错的格子 → 必须重审全部格子

用户只会举一个例子（「这只是一个举例」），但**同类错误几乎必然存在于其他格**。
只改被点名的那格 = 下一轮还会被指出来。

流程：
1. 把被点名的那格**归类**（字面照搬？过程方向反了？载体缺失？细节缺失？）
2. **按类扫全部 N 格**（写脚本做，不要靠眼睛）
3. 一次性改完 + 报告改了几处

实操：写一个 `apply_prompt_fixes.py` 式的批量替换（old→new 精确字符串），
避免手改几十格改漏。**改的是 `design_v2.py` 的 D 块**（唯一真源），
改完重跑 `design_v2.py` 再跑全部闸门。

⚠️ **替换必须用「完整字符串匹配」，不许用 `index()` + 定长切片定位。**
`design_v2.py` 是 `dict(...)` 结构，用 `index()` 找到起点后按固定长度截断，
一旦原文长度与预期不一致，就会**连带吃掉相邻行**
（实测：吃掉了下一个 panel 的 `dict(` 和 `subject=` 两行 ⇒ 语法错误 ⇒ 整个 D 块报废）。

**改结构化数据的自检三连**（缺一不可）：
1. `ast.parse()` —— 语法过
2. 重跑生成器（`python design_v2.py`）—— **真正写出 17 幕 × 3 格**
3. 关键要素 diff（核心载体词还在不在）

**改坏了怎么回滚（别在手搓坏文件上逐行修，越修越乱）**：
1. 本项目无 git ⇒ 用 `design_v2.py.bak.*` 做基线恢复；
2. 基线恢复后，**从 `prompts.source.json.bak.*` 重建整块** ——
   source 里每格的 subject/action/posture/environment 全字段都在，
   按 `design_v2.py` 的字段顺序拼回 `dict(...)`；
   比在坏文件上修快，也比凭记忆重写安全；
3. 重建后**必须**再跑一遍「自检三连」。

## 标题 / 概要 / 标签

`meta.source.json`：

| 字段 | 硬约束 |
|---|---|
| `title` | ≤16 个汉字；归纳主旨 + 有钩子/抓手；不能编造文案里没有的信息 |
| `summary` | 30-50 个汉字；讲清讲什么 + 观众能得到什么；不用 emoji |
| `tags` | 5 个，每个 `#` 开头，空格隔开；覆盖主题领域 + 人群 + 收益方向 |

⚠️ **这里没有 `cover_scene`** —— 2026-12-11 用户定，
**封面不再用「某一幕画面」**。封面一律走 `make_cover_cards.py` 的卡片路线
（3:4 + 不规则虚线边框 + 四角贴图 + 中间大号字体标题），
规格写在 `cover_specs.json`（`title` / `corners` / `caption` / `tag`）。

## 审片标准

`review prepare` 出清单 → agent 逐幕看图填 `score/issues/suggestion`：

| 分 | 判据 |
|---|---|
| 1.0 | 精准表达文案核心意思，姿态也完全对 |
| 0.8 | 表达对了，个别细节含糊 |
| 0.6 | 大方向对，姿态或细节有出入 |
| 0.4 | 画面偏题，只沾边 |
| 0.2 | 跟文案无关 |

低于 0.6 → agent 决定是否改提示词重出（`wb.py images --force`）。

**时间轴也要查**：这一幕该出现的东西有没有跑到别的幕去？
后面的画面不要提前出现在前面。