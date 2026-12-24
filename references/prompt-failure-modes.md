# 提示词失效模式手册（出图翻车 → 根因 → 修法）

出图「翻车」几乎都是**提示词的机制性问题**，不是措辞运气。
本手册按**失效现象**组织：现象 → 根因 → 修法。

⚠️ 每条都是实测得出的，改提示词前先查这里，**不要靠反复试措辞碰运气**。

📌 **本手册是「图已经翻车了」才查的**。
**写之前**就要按标准写 ⇒ `prompt-authoring-quality.md`
（写意境不写关键词：场景有陈设 / 载体代表主张 / 人物逐格写全 / 关系用动作 / 细节可数有材质）。

---

## 一、风格类：画面看着不像要的风格

### 1.1 整幅变成「劣质线稿」（细线 + 淡雅色）

**根因：同一格里塞了两套互相矛盾的风格指令。**

```python
subject = "... with heavy near-black outlines and clean flat colour washes ...,   # 外层：要的
           ... drawn in a simple flat instructional diagram style with clean thin
               black outlines and soft pastel fills on cream paper, ...           # 内层：灾难
```

模型在内层/外层之间**选了内层** → 细线 + 淡雅 → 劣质线稿。

**⚠️ 为什么所有检查器都发现不了**：提示词长度正常、style 段要素齐全、
关键元素都在 —— 「要素在不在」和「要素之间冲不冲突」是两件事。

**修法**：内层措辞必须与外层**同向**：
```python
"drawn in the same bold marker style with heavy near-black outlines
 and clean flat saturated colour washes on cream paper"
```

**自动检查**（`scripts/auto_audit.py`，每格都跑）：
```python
CONTRADICT_STYLE = [
    (r"thin black outlines|clean thin|fine thin outlines", "细线（与粗重墨线矛盾）"),
    (r"soft pastel|pastel fills|pale pastel|light pastel",     "淡雅色（与浓郁平涂矛盾）"),
    (r"watercolor|water colour|soft gradient shading",        "水彩（与平涂矛盾）"),
]
```

⚠️ **检查器必须排除否定语境**。style 段原话是
`"never delicate hairline strokes"`（**禁令**）——
正则不排除否定前缀 → 全 51 格误报。**假警报比没检查器更糟**。

### 1.2 人物全身深色，跟其它幕不统一

**根因：不在格提示词里，在模板 `character_sheet`。**

```json
"character_sheet": "... a plain dark t-shirt for the narrator ..."
```

**绝大多数格不写衣服**（实测 51 格里 44 格靠模板兜底）⇒ 模板写 `dark` 就 44 格全黑。

**修法（模板层统一，不要逐格改）**：
```json
"character_sheet": "... a plain LIGHT GREY t-shirt and blue jeans ...
 Every character's clothing is drawn in a LIGHT mid tone - pale grey, cream,
 faded blue, soft beige or muted pastel - never solid black, never dark navy,
 never charcoal"
```

⚠️ **关键**：不仅要正面写浅色，还要加一句「禁止深色」兜底 ——
模型对否定词的权重低于正面描述，只写「不要深色」不够。

⚠️ **改模板 = 影响全部幕**：已出的图逐幕看「有没有穿衣服的人物」——
裸体解剖图/示意图不涉及衣服色不用重出，穿衣服的必须重出。

---

### 1.3 参考图里的内容会「长」进画面（背景物件 + 人物年龄）

**症状（两个独立故障，同一个根因）：**

| 现象 | 用户看到的 |
|---|---|
| 背景凭空多一个**巨大刻度盘/仪表盘** | 「爆出来一个那么大的刻度盘是怎么回事？」 |
| 要求「六十多岁老头老太太」→ 画出**黑发中年人** | 「人物形象和年龄不对」 |

**根因：全局参考图 `assets/reference/style-ref-<style>.png` 的画面内容会一起进 prompt。**

参考图不只提供画风，模型同时在学它画了**什么**：
- 参考图右上角有个大刻度盘 ⇒ 每一幕都有概率复刻一个巨大刻度盘（哪怕该格是早点摊）；
- 参考图里是黑发青年 ⇒ 模板 `character_sheet` 也写「40多岁黑发男旁白」
  ⇒ **参考图 + 模板双重覆盖**格提示词里的「六十多岁白发」。

⚠️ 格提示词里写 `in her sixties with short grey hair` **不够** ——
它是一句**元描述**，模型的注意力在**可视特征**（黑发 vs 白发）上。
⇒ 要写**看得见的特征**：`grey hair streaked with white`、`deep wrinkles`、
`sunken cheeks`、`wrinkled hands`、`a slightly stooped frame`。

**修法（按优先级）：**

1. **首查参考图** —— 出图前 `vision_analyze` 一次参考图，看有没有：
   - 与本片场景无关的大型物件（刻度盘/仪表/机械）⇒ 会到处复刻；
   - 与本片人物设定冲突的人物（年轻/黑发/白大褂）⇒ 会拉低年龄与形象。
2. **改用本项目专属参考图**：从**已通过的那一幕**裁一格出来当参考图
   （`probe_scene.py --ref-image <裁好的图>`），画风一致、人物正确、场景正确。
   ⚠️ 这不违反「参考图只从 `assets/reference/` 读」——那条规则防的是**沿用历史成片选风格**，
   而这里用的是**当前项目刚出的、用户已认可的图**，风格与人物都对。
3. **参考图不可改时**（全局参考图是用户批准的）⇒ 只能靠更强的格级特征词 + 负面词兜底
   （`a young woman in her forties`, `a woman with black hair`, `smooth unlined skin`）。
4. **负面词点名退化形态**：`a large round dial`, `a clock`, `a weighing scale`,
   `machinery`, `a banana shape`。

⚠️ **不要擅改全局 `templates/styles.json` 的 `character_sheet` 或参考图** ——
那是用户批准的全局资产，影响所有项目。要改先问。

---

## 二、结构类：格数不对 / 元素被挤掉

### 2.1 3 格被画成 4 格

**根因**：某格要素过多（4 个主体还要横排）→ 模型塞不下 → 自己加一格。

**修法**：
- 格 3 要素上限：**主体 ≤ 3 个 + 箭头 ≤ 1 个**
- ⚠️ **「split / side by side / on one side ... on the other side」= 让模型画隔断。**
  同一格里对比两个东西，用「center + beside」代替「split + opposite side」。

### 2.2 同一元素被画成双向 / 多重

**根因：同一个元素在 subject 和 action 里各详述一遍** → 模型理解为「两个」。

```python
# ❌ subject 和 action 各写一遍箭头 → 两端各一个箭头尖
# ✅ subject 详述，action 只引用
subject = "a single thin black curved arrow ... its ONE arrow is a plain shaft
           with a rounded START end at the ten o'clock mark and a single pointed
           arrowhead ONLY at its lower end beside the 65 ..."
action  = "the one curved arrow on the dial reading as the value travelling down
           from the big number to the small number"
```

⚠️ **病根在「出现次数」，不在措辞**。加 `ONE arrowhead`、加 `ANTICLOCKWISE`、
改钟点定位 —— 改措辞全都没用。

**自动检查**（`scripts/check_coexistence.py`）：只查**箭头实体描述**的重复。
指针出现多次是正常的（本来就要两根），虚线出现两次也正常 —— **报假警报 = 检查器废掉**。

### 2.3 人站在地上，秤不见了

**根因**：格提示词写了「站在某道具上」但没有接触锚点。

```python
"standing ON the weighing platform of a bathroom scale"       # ← 不够
"standing ON the weighing platform ... both bare feet on the platform"  # ← 够
```

**⚠️ 检查器锚点是「提示词必须命中」的固定串**（如 `both feet on` / `on the platform`）。
措辞不命中 → 检查器报警。**改措辞去迁就检查器，不要放宽检查器** ——
检查器是给常见错误设的哨兵，放宽它 = 哨兵失效。

### 2.4 通用规则逐格写 → 撑爆 token 预算

**修法：写在版式段（`composition_merged` 的手写固定段），一句管所有格。**

⚠️ **陷阱**：合并模式下 `comp` 被**手写固定段覆盖**，
`composition_merged()` 的返回值**根本没用上**。
只改函数不改手写段 = 规则没生效。**两处都要改。**

### 2.5 画面里凭空出现一双手，没有人

**症状**：格子的主体是一双正在撕东西的手，但**看不到这个手属于谁** ——
没有身体、没有脸、没有所在场景。观众看到的是「一双悬空的手」，像恐怖片。

**根因**：`subject` 只写了动作部位（`two wrinkled elderly hands tearing open
a white steamed bun`），**没写人物本体**。模型照字面画 = 只画手。

⚠️ **写 `hands` / `fingers` 不等于写了人。** 判断标准很简单：
> **这双手是谁的？** 答不上来 ⇒ 主体写漏了。

**修法**：`subject` 里把**人**写成主语，手只是他的动作器官：

```python
# ❌ 主体是「手」
"subject": "a close view of two wrinkled elderly hands tearing open a white steamed bun ..."

# ✅ 主体是「人」，手是他的动作
"subject": "an elderly Chinese woman in her sixties with short grey hair and a
 lined face, wearing a dark blue floral blouse, seated at a round wooden dining
 table holding a white steamed bun broken open in both hands with the dense white
 crumb facing the camera, and beside her an elderly Chinese man in his sixties
 ... leaning in with one hand reaching toward the bun"
```

配套：
1. **`must_not_include` 加上防线**：
   `a pair of disembodied hands`, `hands without a person`,
   `a person cropped out of the frame`, `a floating hand`。
2. **景别别太紧** —— `close shot` 容易把人切掉，只剩手。
   要局部特写就给「半身入镜」而不是「一双手」。
3. **关系写进 `relationship`**：谁和谁、谁在给谁看。

⚠️ **只写「手上有皱纹/老年皮肤」不算写了人** —— 那仍然是一双无主的手。

---

### 2.6 重出一格 = 整幕重画 ⇒ 旁边那格会被连累

**症状**：用户只让重出第 1 格（因为第 1 格有问题），重出后**第 3 格变差了** ——
原本画成「一根剖开的血管」，变成「两根弯曲的管子」（像香蕉）。
第 3 格本来是用户已经认可的。

**根因**：合并出图是**整幕一次生成**（`probe_scene.py --batch-rest`），
重出第 1 幕 = 第 1 幕的 3 格**全部重掷**。用户说「重出格 1」时，
「格 1」是**幕里的第几格**，不是「只重画这一格」。

**规则**

1. **重出前先说清楚「重出这一幕的 N 格都会重画」**，
   并把当前幕的其它格现状报给用户，让他知道可能连累。
2. **重出后逐格对比旧版**（不是只看被点名的那格）——
   裁出每格与上一版并排看，退化了就再调那格的提示词。
   ⚠️ 用户夸过的格子，要在重出后**主动复核**，别默认它还在。
3. **「只重画一格」用 `scripts/probe_panel.py`**（单格探针）——
   但它只用于**诊断**，不能直接当成片（版式不同，同幕风格会不一致）。
4. **保住好格的关键 = 把它的构图写死**。血管那格从「一根管子」退化成
   「两根香蕉」，是因为 environment 里塞了太多东西（碟子+箭头+小图），
   模型把注意力分给了配角，主体的形态就糊了。
   ⇒ **主体占画面主体 + 配角缩到角落 + 负面词点名退化形态**
   （`two separate curved tubes`, `a banana shape`, `a closed cylinder without an opening`）。

⚠️ **重出后旧图不能删**（I22：版本目录只增不覆盖不删除）——
   退化时直接回退到上一版目录，不用重出第二次。

### 3.1 漫画格标（`PANEL 1 / SCREEN WALL`，或纯数字 `1` `2` `3`）

**根因**：模型看到 `"3 separate mini-scenes in a fixed grid"` → 以为这是漫画分格
→ 自动加漫画格标（漫画就是这么标的）。

**已有的 `"no captions, no labels"` 压不住** —— 它禁的是"文字内容"，
不禁"分格结构符号"。

**修法：双管齐下，且必须点名 comic panel caption。**

正向（style 段）：
```
"The cells are separated only by narrow blank paper gaps - there is no comic
 panel caption, no panel number, no panel title, no dark caption bar, no label
 box and no heading text in any corner of any cell; the top-left corner of
 every cell is plain drawing on paper, not a caption plate."
```
负面（`NEGATIVE_PROMPT`）：
```
"panel caption, panel number, panel title, comic caption, caption bar,
 caption plate, label box, header text, corner label, "
```

⚠️ **格标有两形态**：
| 形态 | 触发 | 禁令效果 |
|---|---|---|
| `PANEL 1 / SCREEN WALL`（词+描述） | 漫画感强 | ✅ 点名后有效 |
| 纯数字 `1` `2` `3` | **网格感强、元素塞不下** | ❌ 点名仍会漏 |

**⇒ 纯数字格标是「结构压力」的告警信号，不是「文字欲望」的信号。**
看到数字格标 → 先查那格是不是要素过多，别只加禁令。
禁纯数字要另加：`no digit, no numeral, no figure number, no index number,
no ordering mark, no enumeration mark in any corner of any cell`

### 3.2 物件上的乱码文字（罐子标签 `Pepteln Proteinet`、文件上「疗出番」）

**根因**：模型画「罐子/文件/书/海报」这类物件时**默认加标签**（现实世界里它们都有）。
负面提示词的 `text, letters, words` **压不住** —— 模型不是在"写文字"，
是在"画一个带标签的罐子"。

**修法：正面说「表面是空白的」，不是「不要有字」。**
```
"Every object surface is blank and unmarked: tins, jars, bottles, boxes, books,
 papers, documents, posters, charts and signs are all plain unmarked surfaces
 with no lettering, no characters, no numbers, no logo and no scribbled marks
 on them."
```
写在 style 段 = 一句管 51 格。

⚠️ **仍然有效的规则**：画面需要显示文字时**一律直接提交中文文字**，
并在对应格的 action 里点名要写什么。**没要求文字的格 → 物件表面必须空白。**

### 3.3 老人被画成穿白大褂的医生

**根因：联想，不是随机。** 提示词里三个元素同时出现：
```
"an elderly person with grey hair and wrinkles"
+ "a tin of protein powder"（药罐形状）
+ "a column of measured red protein cubes"（像药瓶）
```
→ 模型脑补「穿白大褂的医生在配药」。

**修法（模板层 + 格层双管）**：
- 模板 `character_sheet`（全局）：
  ```
  "No character in the picture wears a white coat, a lab coat, a doctor's coat,
   a stethoscope or any medical uniform - ordinary people wear ordinary everyday
   clothing only, and no one is a doctor, nurse or scientist"
  ```
- 格 subject 里点名：
  ```
  "dressed in an ordinary light beige cardigan and dark grey trousers
   - not a doctor, no white coat, no stethoscope -"
  ```

⇒ **凡是「人 + 药/补剂/器械」组合，都要显式排除医疗制服。**

### 3.4 概念定义格画成了「气氛图」—— 信息量为零

**症状**：某一幕的任务是**引出一个新术语**（如「隐性饥饿」），那一格却画成了
「夜里一扇亮着的窗 + 一个问号」—— 有气氛、有悬念，**没有把术语的含义画出来**。
用户判词：「完全没有理解这个词，没有表达出细胞隐性饥饿的表现」。

**根因**：把「引出术语」理解成「营造悬念」⇒ 画了一个**承载情绪的符号**，
而不是**承载信息的机制**。观众看完只知道「后面有话说」，不知道这个词指什么。

### 判据（一句话）

**这一格是「解释这个词」还是「让人好奇后面讲什么」？**
前者必须画出**机制本身**；后者才是悬念图。两者不能互换。

### 修法

1. **概念格 = 机制的可数对比同框** —— 两个互相矛盾的状态**同时出现在一幅画里**，
   观众一眼看懂「它们同时存在」（例：一只**饱满**的胃 + 几个**瘦小饥饿**的细胞）。
   不是「一暗一亮」的气氛，不是「一个问号」。
2. **术语本身不写进画面**（模型写中文必糊）⇒ 用**具象对比**承载含义；
   中文标签用 `overlay_labels.py` 后置叠加。
3. **对比要「可数」而非「堆量」** —— 一个饱满主体 vs **几个**瘦小主体（写死数量，
   如 `exactly six`），不要写 `dozens of`：堆量会把画面压重、把主体淹没
   （见 `pipeline-invariants.md` 的 I25「画面重的三个根因」）。
4. **概念格的构图密度**跟其它格一个量级 —— 概念格不是「重点所以画满」的借口。

### 自检

概念格有没有**两个互相矛盾的状态同框**？只有**一个主体 + 气氛** = 不合格，
返工重画（把提示词从「气氛」改成「机制对比」）。

---

## 四、质感类：画面空、没有体积

### 4.1 纯图表格没有真实场景 → 扁平矢量

**观察**：

| 幕 | 格里的真实场景 | 结果 |
|---|---|---|
| A | 砖墙 + 窗 | ✅ 有质感 |
| B | 沙发 / 木桌 / 书 / 台灯 | ✅ 有质感 |
| C | **全是漂浮图表元素，0 环境** | ❌ 劣质线稿 |

**机理**：模型画「示意图」→ 输出扁平矢量（无光照、无体积、无场景）；
模型画「场景里的东西」→ 输出有厚度的插画。
**光说「粗重墨线+浓郁色块」不够，还要给「在哪」。**

**修法（优先写 style 段，一句管所有格）**：
```
"Every cell sits in a real place: a wall, a wooden desk, a window, a counter,
 a bed, a sofa or a lamp is always visible behind or beside the main subject,
 with a floor line and cast shadows, so the cell reads as a finished picture
 in a room rather than a floating flat diagram."
```
需要时再在格 subject 里点名具体场所（`pinned to a study wall above a wooden desk`）。

---

## 五、压缩类：核心表达被砍

**根因**：`build_merged_prompt` 会压缩提示词，**按关键词打分优先保留** ⇒
`action` 段末尾的核心对比经常整句消失。

**症状**：source.json 里有，最终 prompt 里搜不到。

**修法：核心表达放 `subject` 前半段（高权重区），不放 `action`。**

```python
# ❌ 放 action —— 会被压缩砍掉
action = "... while the muscle area inside the body outline stays unshaded"

# ✅ 放 subject 前半段 + 大写强调限定词
subject = "... the MUSCLE area inside that outline left completely UNSHADED
            and plain white, ..."
```

**判据**：这格的**核心对比/核心因果**在哪个字段？
在主体长什么样（subject）而不是动作（action）→ 放 subject 前半段。

⚠️ **大写强调是关键**（`MUSCLE` / `UNSHADED`）—— 打分优先保留大写词。

---

## 六、流程类：批处理与签字

### 6.1 批处理入口的参数与函数签名不同步

```python
def batch_rest(work, style_id, panels, ref, from_scene, user_approved,
               to_scene=None, scenes="") -> None:   # ❌ 函数体用了 dry_run，签名没有
    ...
batch_rest(work, style_id, panels, ref, from_scene, user_approved,
           to_scene, scenes, dry_run)               # ❌ 传了 9 个
# → TypeError: takes from 6 to 8 positional arguments but 9 were given
```

**报错发生在「死开关已开、批次范围已打印」之后** —— 看起来一切正常，实际一张图都没出。

**修法**：新增 CLI 参数时**同步改三处**：argparse 定义 → 函数签名 → 调用点。
改完先跑 `--dry-run`（能过参数绑定、生成 spec、不烧额度）再真跑。

### 6.2 批处理有两套独立签字，缺一不可

| 脚本 | 文件 | 拦什么 |
|---|---|---|
| `check_prompts_approval.py` | `prompts_approval.json` | **提示词**是否经用户审过 |
| `check_approval.py` | `approval.json` | **第 1 幕探针图**是否经用户确认 |

**两套文件名不同、内容不同、TTL 独立。** 只登一套 → 批处理仍被另一套拦下。

```bash
python scripts/approve_prompts.py --work $W --note "<用户原话>"
python scripts/check_approval.py --work $W --approve \
    --confirmed-by "用户" --quote "<用户原话>" --scene 1
```

⚠️ **提示词一改，签字立即失效**（指纹 = 对照表 + prompts.source.json 联合哈希）。
顺序永远是：**改提示词 → 跑全部闸门 → 重登两套签字 → dry-run → 真跑**。

---

### 6.3 校验器误报：把「取/切/割」类词用在非身体语境

**症状**：语义审查报「提示词含『取出体外/割切』类词」，但画面里根本没有身体 ——
写的是**切葱花 / 煮鸡蛋 / 病房里的白色小方贴**。

**根因**：R6 的扫描词表（`chopped` / `chop` / `slice` / `surgical` / `knife` …）
是照着「把肌肉从体内取出」那类身体操作写的，遇到厨房/医疗语境就误报。
⚠️ 子串匹配：`chopsticks`（筷子）里也含 `chop` —— 这是最容易踩的一个。

**修法分两种，别混**：

| 撞词 | 性质 | 动作 |
|---|---|---|
| `chopsticks`（筷子）| **误报** —— `chop` 只是子串 | **修扫描器**：加词边界 `\bchop\b`；别逼文案改词 |
| `tablets`（药板）| **误报** —— `table` 只是子串 | 同上（`check_field_consistency` 的互斥场景组同病）|
| `chopped scallion` / `sliced boiled eggs` | **真命中** —— 真的在画切割动作 | **改提示词**：`small green onion flakes` / `whole boiled eggs` |
| `surgical dressing` | **真命中** —— 真的在画医疗处置 | **改提示词**：`a small square white plaster` |
| `knife` | **真命中** —— 画面里就是刀 | **改提示词**：换成不画刀的备餐细节 |

**判据：这个词单独出现时是不是违规？**
是 ⇒ 真命中，改文案；否（只是长单词的一部分）⇒ 误报，**修扫描器加词边界**。

⚠️ **别用 `--skip` / 放宽阈值绕过去** —— 那是真的把门拆了。
⚠️ **但也别为了「不改扫描器」逼文案写别扭词** —— 误报是**规则写错了**，
不是内容错了（见 `media/sop-enforcement` S5：误报要修规则，不是删规则，
也不是逼产出方绕）。改扫描器 ≠ 改闸门：加词边界是**把规则写准**，
放宽阈值才是**把门拆了**。

---

## 七、收敛三件套（别再靠改散文碰运气）

| # | 工具 | 拦什么 | 什么时候跑 |
|---|---|---|---|
| 1 | `scripts/check_coexistence.py` | 挤元素措辞 / 契约丢失 / 元素重复描述 / 接触锚点缺失 | 改完提示词立刻 |
| 2 | `scripts/auto_audit.py` | 关键元素词没进最终 prompt / **风格自相矛盾** / 关键内容缺失 | 出图后批量扫全部格 |
| 3 | `scripts/check_prompt_budget.py` | prompt 超 token 上限 → 服务端截断 → 后面的格全丢 | 出图前 |

**标准流程（每批）**：
```
1. 改 design_v2.py（一次只改一个变量）
2. python design_v2.py                     # 重生成 prompts.source.json
3. python check_coexistence.py --work $W
4. python auto_audit.py --work $W          # 关键内容 + 风格矛盾
5. python check_prompt_budget.py --work $W
6. 其余闸门 + approve_prompts.py
7. 出图 → auto_audit 再跑一遍 → 发用户审
```

### 两条纪律

- **一次只改一个变量** —— 风格、构图、箭头同时改，出了新问题也不知道是谁的锅
- **检查器不能报假警报** —— 假警报比没检查器更糟（用户会直接不看它）

### ⚠️ 自动自检要覆盖**全部**格，不能只查第一幕

关键元素表按每格的中文载体逐格建（`KEY_ELEMENTS`）。
**关键词必须照实际提示词抄**，不能凭中文载体直译成英文：

| 直译会写的 | 提示词实际用的 |
|---|---|
| `pedometer` | `step counter` |
| `elastic band` | `rubber band` |
| `box` | `storage chest` |
| `fragment` | `amino-acid specks` |
| `energy bar` | `vertical bar` |

**同一概念常有多种写法 ⇒ 证据词列表是「任一命中即通过」**，
不是全部命中。但「核心对比」这种必须是 ALL —— 用标签后缀 `(全部)` 标记。

### ⚠️ 自动自检的边界

- ✅ 能判：关键元素在不在最终 prompt / style 段有没有被压掉 / 共存规则在不在 / 风格矛盾
- ❌ **不能判**：画面对不对、语义传达到不到位、风格漂没漂 → **必须用户看**

**「自动自检通过」≠「画面合格」。** 汇报时必须带上这句。
