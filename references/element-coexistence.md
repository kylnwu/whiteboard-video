# 元素同框与收敛（composition coexistence）

> 适用：模型漏画/画错画面里的某个元素，或提示词越改越乱、反复重出仍不对。
> 关联：SKILL.md 铁律 4.23（箭头方向）/ 4.41-4.45。

---

## 核心通则

**模型漏画一个元素，第一反应不该是「再写一句强调它」——先查提示词里有没有哪一句把它挤掉了。**

加约束可能比不加更糟：同一格里两个句子争夺画面主权时，模型会让其中一个独占，
另一个被裁掉。「人物站在地上没有秤」这类症状，根因常在提示词自身，
不在模型的听话程度。

**收敛的正确形态是加确定性关卡（结构化字段 + 检查器），不是继续改散文。**
提示词是自由文本，每一版都可能引入新的冲突；契约字段 + 脚本判定才是可复现的。

---

## 一、挤元素措辞黑名单

下列措辞会让某个元素独占画面，同格其他元素被挤掉。**写提示词时避开，出图前扫描**：

| 措辞 | 后果 |
|---|---|
| `fills the upper/lower half of the cell` | 该元素独占半格 → 同格其他元素被裁掉 |
| `fills the entire cell` | 其余元素无处安放 |
| `close-up` / `zoomed in on` | 周围物体与人物被裁掉 |
| `dominates the cell/frame` | 其余元素被弱化到看不见 |

扫描器已内置：`scripts/check_coexistence.py`。

**替代写法**：不写「某元素占多大」，写「**哪些元素必须同框 + 彼此什么关系**」。

---

## 二、`coexistence` 契约字段（元素同框的强制声明）

### 字段名规范

用 **`coexistence`**，不要用 `composition`。

`composition` 在 v1 schema 里已占用，含义是「怎么把主体填满 9:16 竖版」
（见 `references/visual-prompt-authoring.md` §composition）。
两义混用会让 v1 竖版构图文案被当成契约前置到 Subject 段最前。

兼容性：`scripts/gen_prompts.py` 读 `coexistence`；仅当 `composition`
的字符串含 `MUST SHOW TOGETHER` 标记时才按契约处理（v1 竖版文案不会含此标记）。

### 写法

契约写的是**元素关系**，不是「请画出 X」：

```
coexistence="MUST SHOW TOGETHER IN THIS ONE CELL: a complete bathroom floor scale made of a
round white numbered dial mounted on a short neck above a flat square metal weighing platform,
AND a man standing on that weighing platform with both bare feet on it, the whole scale small
enough to fit in the cell with the man on top of it, the dial about the size of the man's head,
seen from the side so the platform under his feet is clearly visible, "
```

四要素缺一不可：
1. **元素清单** —— 必须同时出现在同一格的东西
2. **连接关系** —— 谁装在谁上面（A mounted on B / A standing on B）
3. **接触锚点** —— `both bare feet on it`（缺这句人就会站到地上）
4. **相对尺度** —— `the dial about the size of the man's head`（防某元素独占）

### 契约必须独立于压缩

契约与 `subject` 一起被压缩 = 等于没有。
`gen_prompts._panel_to_visual_element` 里契约走独立通道，插在 Subject 段**最前**：

```python
_comp = str(p.get("coexistence", "") or "").strip().rstrip(",").strip()
if not _comp:
    _legacy = str(p.get("composition", "") or "").strip()
    if "MUST SHOW TOGETHER" in _legacy:
        _comp = _legacy.rstrip(",").strip()
subject = " ".join(x for x in ((_comp + " ") if _comp else "", subj, ...))
```

⚠️ `prompts.source.json` 的写出逻辑必须带上该字段，否则 `gen_prompts` 拿不到 → 契约静默丢失。

---

## 三、箭头方向：钟点定位 + 单向声明

模型对**相对位置推理**（「从 78 绕到 65」「从高到低」）的可靠性差，
对**绝对空间锚点**的可靠性好。

| 场景 | ❌ 会画错 | ✅ 可靠 |
|---|---|---|
| 圆盘/仪表 | `curving anticlockwise round to the black needle at 65` | `the numeral 78 at the TEN o'clock position on the upper LEFT of the dial and the numeral 65 at the SEVEN o'clock position on the lower LEFT` |
| 箭头落点 | `sweeping down from the high ghost needle to the low solid needle` | `its plain tail at the ten o'clock mark beside the 78 and its ONE arrowhead at the seven o'clock end pointing down at the 65` |
| 方向词 | 只写 `anticlockwise` | `running ANTICLOCKWISE down the left edge of the dial face` |
| 箭头位置 | `around the dial face` | `ON the white dial face`（`around` 会被读成「盘外一圈」，箭头画到盘外墙上） |

**单向必须双写**：写 `ONE arrowhead` + 写清另一端是 `plain tail`。
只写「单向」不够，模型仍会画双头。

**双针要用高对比色**（黑 + 红）。`pale grey` / `faint` / `ghosted` 这类词
会让第二根针被当成阴影忽略掉 —— 必须画两根针时别用淡色。

全局负向词已含：`double-headed arrow, two-headed arrow, bidirectional arrow, arrowheads on both ends`。

---

## 四、负向词会压掉画面里真实存在的东西

负向词不是「越全越安全」。**每一条都在压真实元素**：

| 负向词 | 会压掉 |
|---|---|
| `chinese characters` | 画面里的中文气泡 |
| `multiple characters, group of people, crowd` | 画面里的第二/第三个人 |
| `real human hand` | 画面里的手 |
| `text, letters, words, numbers` | 画面里的刻度数字、标签 |

**改法**：把负向词表逐条对照「这一稿要画什么」审。
要显示中文 → 删 `chinese characters`，只保留禁「不该有的文字」
（`watermark, signature, logo, typography, subtitle, title`）；
文字本身由正向提示词的「只在格子指令明确要求处写字」控制。

**负向词是独立 API 字段，不占正向 prompt 的 token 预算** ——
压画风漂移时优先往负向词加，比往正向提示词堆形容词划算：

```
thin grey pencil lines, soft airbrushed shading, pastel watercolour,
faded washed-out colour, thin sketchy strokes, blurry outlines, low saturation,
smooth gradient shading, soft blended shadows, digital airbrush, flat vector art,
delicate fine line art, pale washed-out illustration
```

---

## 五、参考图：形态不决定画风，笔触强度才决定

| 试法 | 结果 |
|---|---|
| 3 格分镜参考图 → 换成单幅参考图 | 画风不变（模型照样把单幅当风格参考） |
| **参考图自身做对比/饱和/锐化增强** | 粗重墨线 + 平涂浓郁色块 + 排线阴影全部回来 |

**模型继承的是参考图的墨线重量与色彩饱和度，不是版式，也不是「整体风格」这种抽象说法。**
参考图淡 → 出来就淡。

```python
from PIL import Image, ImageEnhance, ImageFilter
img = ImageEnhance.Color(img).enhance(1.45)
img = ImageEnhance.Contrast(img).enhance(1.35)
img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=108, threshold=2))
```

⚠️ **不要用正文强调句怼画风** ——「MATCH THE REFERENCE'S FINISH EXACTLY: heavy dark ink
outlines…」这类句子实测无效。改参考图像素才有效。

---

## 六、压缩器会吃掉关键词密度低的关键句

合并多格出图时提示词要压到模型的输入上限内，压缩器**按关键词命中数打分选句**。
关键句如果关键词密度低就会被整段丢掉，模型完全没收到该指令。

**改法**：
- 关键信息**拆成独立高密度短句**，不要塞在长句中间
- 把该概念的关键词加进压缩器的 KEY 表
  （例：箭头 → `arc / arrowhead / one arrowhead / o'clock / dial face / 78 / 65`）
- **每次改完必查**：最终 prompt 里关键短语是否还在（`check_prompt_budget.py` 旁自查）

⚠️ 压缩按**子句**切、**不截断句子**。压到一半的句子会毁掉画面词
（`DASHED RED OUTLINE` / `ANTICLOCKWISE` 被切掉 → 模型自由发挥）。

---

## 七、收敛五步法（提示词改不对时照这个顺序走）

1. **读最终 prompt**（不是读 design 源码）—— 元素描述到底进没进去
2. **跑检查器** —— `check_coexistence.py`（挤元素措辞 / 契约丢失 / 接触锚点）
3. **找冲突句** —— 哪一句让某个元素独占画面
4. **加结构化契约**，而不是加散文强调句
5. **只改一个变量**再出图（别同时改风格 + 构图 + 箭头）

⚠️ **一次只改一个变量**。同时改三处，出图对了也不知道是哪处生效的；
不对也不知道是哪处改坏的。

⚠️ **检查器不许报假警报**。第一版把「人站在客厅地板上」也报出来 —— 12 条假警报
会让检查器变成噪音，以后谁都不看它。
规则必须**条件触发**：只有提示词明确要求「站在某道具上」时才要求接触锚点。

---

## 八、批量出图韧性

出图接口会长时间超时（单次读超时上限 300s，重试 3 次）。

- **单幕失败不得中断整批** —— `subprocess.run(..., check=True)` 会让一幕失败、
  后面十几幕一张都出不来。改成捕获异常、记录失败幕、继续下一幕。
- **每张单独落盘**，失败只丢那一张，不要整批回滚。
- **必须后台跑** + 完成通知，否则会撞超时把会话卡住。
- **重试上限就一次**（`gen_image.py` 自带 3 次），不要再在外面套一层（会叠成 9 次）。

---

## 九、常见错法速查

| 症状 | 真因 | 改法 |
|---|---|---|
| 人站在地上没有秤 | 提示词里有元素独占半格的句子 | 删冲突句 + 加 `coexistence` 契约 |
| 箭头方向反了 | 相对位置推理 | 改钟点/绝对方位锚点 |
| 箭头画到物体外面 | `around X` 被读成环绕外部 | 改 `ON the X face` |
| 箭头成了双头 | 只写了「单向」 | 写 `ONE arrowhead` + 另一端 `plain tail` |
| 第二根指针不见了 | 淡色词（pale/faint/ghosted）被当阴影 | 换高对比色 |
| 画面里该有的中文变英文 | 负向词含 `chinese characters` | 删该负向词 |
| 多人只出来一个 | 负向词含 `multiple characters / crowd` | 删该负向词 |
| 画风比预期淡 | 参考图本身淡 | 增强参考图像素 |
| 某格的指令完全没生效 | 压缩器吃掉了那句 | 拆成高密度短句 + 加 KEY + 查最终 prompt |
| 同一元素被画成两个（箭头双头） | 同一元素在 subject 和 action 各详述了一遍 | 一处详述 + 一处引用（见 §十） |
| 人物站在秤**旁边**而不是秤**上** | 提示词写的就是 `standing beside` | 关系动词必须与 carrier 对齐（见 §十一） |
| 每格左上角冒出 "PANEL 1 / ..." 英文条 | 模型对「多格网格」的漫画惯例（见 §十二） | 负向词加 `panel header`；出图后目视复查 |
| 同一批里第 1 张和第 3 张画风明显不同 | 同批多张独立采样，风格有方差 | 并排比对首末张，漂了就单张重出（见 §十二） |

---

## 十、同一元素描述两次 = 模型画成两个

**症状**：要一个单向箭头，出来两个箭头尖（双头）；要一个人，出来两个人。

**真因**：同一个元素在 `subject` 和 `action` 里各被**完整详述**了一遍。
模型读到两处描述 → 理解为「两个元素」→ 画出两个。

**改法：一处详述，另一处只引用。**

```python
# ✅ subject —— 唯一详述处
subject = "... a single thin black curved arrow drawn ON the white dial face along the
            left edge of the dial, this ONE arrow is a plain shaft with a rounded START end
            at the ten o'clock mark beside the 78 and a single pointed arrowhead ONLY at
            its lower end beside the 65, so the arrow travels down from the big number to
            the small number"

# ✅ action —— 引用，不重述
action  = "... the one curved arrow on the dial reading as the value travelling down
            from the big number to the small number"
```

**只查「箭头实体描述」的重复**。指针出现两次是对的（本来就要两根），
虚线出现两次也正常（一处 subject 一处 relationship）。
**检查器把「正常的重复」也报出来 = 假警报 = 检查器废掉。**

---

## 十一、关系动词必须与 carrier 对齐

**症状**：要「人站在秤上」，出来人站在秤**旁边**；要「门在墙后」，画到墙前。

**真因**：提示词写的就是 `standing beside`。模型严格照做了 —— **不是模型不听话，
是你让它那样画的**。

**判据**：写关系动词前，先问「carrier 和文案要的是哪一种」：

| carrier / 文案要的 | 提示词该写 | ❌ 别写 |
|---|---|---|
| 人**在**秤上（承重、读数） | `standing ON the weighing platform, both bare feet on it` | `standing beside the scale` |
| 人**在**秤旁（对比、旁观） | `standing beside the scale` | `standing ON ...`（会画出脚悬空） |

**「在旁」和「在上」是两件事，不是同义词。** 承重关系一定要带**接触锚点**
（`both bare feet on it`）—— 只写 `on` 脚也可能悬空。

⚠️ 同样的道理适用于：前/后、上/下、内/外、贴/靠、跨/跨过。
**每一个方位词都是硬指令。**

---

## 十二、合并出图的两个副作用

### 12.1 漫画格标污染（English panel headers）

合并 3 格出图时，模型偶尔给每格左上角加一条深色底的英文标
（`PANEL 1 / SCREEN WALL`、`PANEL 2 / WEIGHT DOWN`）。

- **不是从参考图复制的** —— 参考图是 2 格无标签版式。
- **是模型对「N 格网格」的漫画版式惯例**：`3 separate mini-scenes in a fixed grid`
  这个措辞会唤起「漫画分页 → 每格有标题」的先验。
- **逐格不一致**：同一批里有的幕有、有的没有（随机种子差异）。
  ⇒ **不能靠一次观察下结论，必须每张都看。**

**负向词加**（独立 API 字段，不占 prompt 预算）：

```
panel header, panel title, panel label, panel number, comic panel caption,
section label, caption box, title bar
```

**出图后必查**：每格左上角有没有不属于文案的多余文字。

### 12.2 同批内风格漂移

同一批 3 张，出来的笔触/上色/阴影强度可能明显不同 —— 每张是独立采样，
风格有方差。**参考图锁不住全部变量**（它锁的是笔触强度，不是色相分布和阴影硬度）。

**做法**：每批出完，**把首张和末张并排放一起比**。
漂了（色相偏、线条变细、阴影变硬）→ 只重出漂的那张（`redo_scenes.py`），
不要整批重来。

**风格判据**：粗重近黑墨线 + 浓郁平涂色块 + 米黄纸底 + 排线阴影。
出现「扁平矢量风」「硬边投影」「纯白底」= 漂了。

---

## 十三、批量出图操作规程

### 13.1 三件套（缺一件就又会陷入死循环）

| # | 脚本 | 拦什么 | 什么时候跑 |
|---|---|---|---|
| 1 | `scripts/check_coexistence.py` | 挤元素措辞 / 契约丢失 / 元素重复描述 / 接触锚点缺失 | 改完提示词立刻 |
| 2 | `scripts/auto_audit.py` | 关键元素词没进最终 prompt / style 段被压掉 / 中文丢失 | 出图后批量扫全表 |
| 3 | `scripts/check_prompt_budget.py` | prompt 超 4.5k token → 服务端截断 → 后面的格全丢 | 出图前 |

**标准流程（每批）**：

```
1. 改 design_v2.py（只改一个变量）
2. python design_v2.py                      # 重生成 prompts.source.json
3. python check_coexistence.py --work $W
4. python auto_audit.py --work $W
5. python check_prompt_budget.py --work $W
6. 既有六道检查
7. 重新登记两套签字（§13.3）
8. probe_scene.py --batch-rest --user-approved --from-scene A --to-scene B --dry-run
9. 同上，去掉 --dry-run → 后台跑 + notify_on_complete
10. auto_audit 再跑一遍 → 发用户审
```

### 13.2 先 dry-run 再真跑

`--dry-run` 会走完参数绑定、生成 spec、打印批次范围，**不烧额度**。
上面那个「函数签名和调用点参数个数不一致」的 TypeError 就是 dry-run 一步抓出来的
—— 真跑才发现的话，前面已经烧掉的额度全白花。

### 13.3 两套独立签字，缺一不可

`--batch-rest` 被两道门拦，**两套签字文件不同名、内容不同、TTL 独立**：

| # | 脚本 | 文件 | 拦什么 |
|---|---|---|---|
| 1 | `check_prompts_approval.py` | `prompts_approval.json` | 提示词是否经用户审过（指纹 = 对照表 + prompts.source.json 联合哈希） |
| 2 | `check_approval.py` | `approval.json` | 第 1 幕探针图是否经用户确认 |

```bash
# ① 提示词审核（提示词一改指纹就变，必须重登）
python scripts/approve_prompts.py --work $W --note "<用户原话>"

# ② 第 1 幕探针图确认（只认第 1 幕）
python scripts/check_approval.py --work $W --approve \
    --confirmed-by "用户" --quote "<用户原话>" --scene 1
```

**改过 `prompts.source.json`（哪怕一个字）→ 两套签字全部作废。**

### 13.4 CLI 参数改动的纪律

新增 CLI 参数必须同步改**三处**：argparse 定义 → 函数签名 → 调用点。
函数体里引用了但签名里没有的变量，**报错发生在「一切看起来正常」之后**，
按批次范围都打印完了才炸。

### 13.5 auto_audit 的证据词表

- **覆盖全表**：每一格都要有证据词，不只查第 1 幕（人工肉眼扫 51 格不现实）。
- **关键词照实际提示词抄，不凭中文载体直译**。我第一版凭直觉写，12 条误报：

  | 直译写的 | 提示词实际用的 |
  |---|---|
  | `pedometer` | `step counter` |
  | `elastic band` | `rubber band` |
  | `box` | `storage chest` |
  | `fragment` | `amino-acid specks` |
  | `energy bar` | `vertical bar` |

- **同一概念的不同说法 → ANY（任一命中即过）**；
  **并列且都要在场的东西 → ALL**（用标签后缀 `(全部)` 标记）。
- **假警报比没检查器更糟**：检查器一旦报噪音，以后谁都不看它。
- **自动自检通过 ≠ 画面合格**。它只判提示词层面的低级错误；
  画面好不好、语义到不到位、风格漂没漂 —— **必须用户看**。
  汇报时必须带上这句。

### 13.6 耗时与韧性

- 单张出图 **2-5 分钟**；遇水印自动重出 + 遇读超时（300s）自动重试时更久。
  **一批 3 幕 ≈ 15-25 分钟**，16 幕全跑 ≈ 1.5-2.5 小时。
- 出图接口读超时上限 300s、重试 3 次；**重试上限就一次**，别在外面再套一层（会叠成 9 次）。
- **单幕失败不得中断整批**：捕获异常、记录失败幕、继续下一幕，
  失败的那幕单独重跑（不要整批回滚）。
- **必须后台跑 + 完成通知**，否则撞超时把会话卡住。
- 每张单独落盘；探针图落 `work/probe/`，批量落 `work/images/`。
