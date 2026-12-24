# 出图审批关卡 + 词典三层架构

> `SKILL.md` 只留现行规则；这里是这两块的完整方法与脚本用法。
> 触发场景：① 要把一篇新文案做成白板视频 ② 语义关卡报错 ③ 要改 `check_semantic.py` 的词表。

---

## 1. 谁来判合格：用户判，agent 只报事实

**agent 不做合格判定，不自己决定重出。**

| 允许 | 禁止 |
|---|---|
| 「格 2 两个火焰一样大」（事实描述） | 「格 2 不合格」（判定） |
| 「格 3 缺红色蛋白块」（事实描述） | 「格 3 错了」（判定） |
| 「幕 8 画风跟幕 7 不一样」（事实描述） | 「幕 8 漂移了，得重出」（判定 + 动作） |

**重出哪些幕由用户说。** agent 可以建议，但必须标明这是建议。
agent 自判的代价：用户全程不知道图出了，也不知道 agent 替他做了什么判断 → 白烧额度。

自查时只 vision_analyze **自己怀疑有技术问题的格**（画风漂移、箭头方向、载体缺失），
其余写进 md 表格交给用户判断 —— 逐张看图很贵。

---

## 2. 交付格式：md 表格，不拼图

| 内容 | 形式 | 理由 |
|---|---|---|
| 文案对照 | **md 表格**，落盘 `work/review/图文对照表.md`，由 AI 展示给用户 | 用户要的是对照，不是好看的图 |
| 纯图审阅 | 原图 `scene-XX.png` 或 5 幕一组的总览图 | 用户要的是看画面 |
| 对照拼图（图文并排 PNG） | ❌ 不要 | 费 token、对话通道里看不清、收益为负 |

⚠️ 大文件传输有大小上限（约 30MB）→ **按 5 幕一组发总览图，不要打包 zip**；
超限时直接把绝对路径交给用户。

---

## 3. 现行关卡链（顺序不能变）

```
① 分析文案 → 定幕数 / 每幕格数 / 每格承载几句
        ↓
② 写每格的「画面该有 + 载体 + 英文提示词」
        ↓
③ 🔴 生成「图文对照表.md」→ 发用户审核【死开关：没过一张图都不许出】
        ↓
④ 用户回「通过」→ approve_prompts.py 登记（绑指纹，改提示词自动失效）
        ↓
⑤ 选风格（只从预设模板选）+ 读参考图（只从 assets/reference/）
        ↓
⑥ 出第 1 幕探针 → 发用户确认风格/墨迹量/色彩深浅度【死开关】
        ↓
⑦ 分批出图（每批 2-3 幕，后台跑）
        ↓
⑧ 每批出完 → 只报客观事实 + 发图给用户
        ↓  （等用户审核期间，继续出下一批，不干等）
⑨ 汇总所有需重出的 → 发用户 → 按用户修改意见重出
```

### ③ 图文对照表 = 提示词审核的唯一凭据

**表有三段，缺一段表就失去对照价值：**

| 段 | 内容 | 为什么必须有 |
|---|---|---|
| **一、完整原文案（按幕切分）** | 全文按幕切成段，每段标出它在全文里的**句号范围**（如「第 3~7 句」） | 用户要的是「这段文案 → 哪几幕 → 哪几格」的整体对照。只有逐格片段，用户得自己在脑子里拼全文 |
| **二、全局要素** | 光影 / 色彩 / 人物一致性（指向 `templates/styles.json`） | 跨幕统一项写一遍，不逐格重复 |
| **三、逐幕逐格对照** | 每幕先重复该幕整段原文 → 表格 6 项 → 英文提示词全文 | 每格 6 项：**① 念的原文 ② 画面该有什么 ③ 载体 ④ 视觉比喻 ⑤ 英文提示词 ⑥ 画面细节（中文）** |

没有对照表，用户没法判断图是否合格 —— 早期就是漏了这一步，
agent 自己判了十几幕「合格」才发现画面全偏。

📌 **对照表是给用户审「每一格画面写对没有」的**，
所以每格必须带上「载体 + 中文画面细节 + 英文提示词」这三样，
否则用户看到的就是一堆英文，看不出画面长什么样。
⚠️ 但**对照表本身过闸门 ≠ 画面活** —— 闸门查结构，查不出「两个人傻傻站着」。
写每一格的标准见 `prompt-authoring-quality.md`。

⚠️ **第 ⑥ 项（中文画面细节）不能省** —— 用户要看的不是英文，是
「环境/光影/表情细节到底写没写」。只给英文提示词 = 用户无法核对画面美观度。

⚠️ **「完整原文案」那段是硬要求**（用户原话：「对照表没有原文案，怎么对照呢？」）
—— 只给逐格片段，用户无法判断分幕切得对不对。`make_review_table.py` 已内置这三段。

🔴 **生成本地文件 ≠ 用户看到了。** 第 ③ 步的完成标志是：
`notify_adapter.py` 已输出对照表的绝对路径、`last_result.json` 已落盘，
且 AI 已把对照表内容/路径展示给用户并拿到回复。不是 `work/` 里躺着一个 md 文件。
自检：`make_review_table.py` 打印的「→ 发给用户审核全部提示词」是**待办**，
不是**完成**。本地生成完就自己 `approve_prompts.py` = 跳过死开关。

生成：`scripts/make_review_table.py --work $W` → `python scripts/notify_adapter.py "$W/review/图文对照表.md"` → 等用户确认。

### ③′ 幕格数不等时（变格数图）：提示词校验必须带 `--variable-panels`

一篇文章里每幕格数可以不同（2/3/2/3…）。不带这个开关时，校验器会拿第 1 幕的格数
去校验所有幕 ⇒ 报「第 2 条 panels 数量不符：给 3，应有 2 个」。

**两个入口都支持了**：

```bash
# 主入口
python scripts/wb.py prompts --text-file $W/script.txt --work $W \
    --panels 3 --variable-panels --style-template <style_id>

# 直接调校验器（同样要带）
python scripts/gen_prompts.py --from-json $W/prompts.source.json \
    --out $W/prompts.txt --variable-panels
```

⚠️ `--panels` 是**上限**不是定值；变格数图不加这个 flag 必然被拦。

### ④ 审核签字 = 绑指纹的死开关

```bash
python scripts/approve_prompts.py --work $W --note "用户原话"
```

指纹覆盖 `prompts.source.json` + 对照表内容 → **改过提示词签字自动失效，必须重新审**。
出图入口 `probe_scene.py` 会跑 `check_prompts_approval.py`，未登记直接退出码 2。

⚠️ **指纹覆盖全部格**（I16）⇒ 改第 17 幕也会让第 1 幕的签字失效 —— 这是设计意图
（签字语义 = 「用户看过**这批要出的**全部提示词」）。

**改任何一格后的完整重登顺序**（漏一步就被闸门拦，漏一步就是白跑）：

```bash
# ① 改完 → 重生成对照表 → 发用户 → 等用户回「OK」
python scripts/make_review_table.py --work $W --out $W/图文对照表.md
# ② 用户回「OK」后，登记三样（缺一不可）
python scripts/approve_prompts.py --work $W --note "<用户原话>"
python scripts/check_approval.py --work $W --approve --confirmed-by "用户" --quote "<用户原话>"
python scripts/version_dir.py approve --work $W --quote "<用户原话>"
```

⚠️ **版本目录凭据绑的是「工作区图片清单指纹」** ⇒ 每出一批新图、每删一张旧图，
指纹就变 ⇒ **下一批出图前必须重新 `version_dir.py approve`**。
闸门报「资源清单已变化」时，把新清单发给用户确认再登记，别自己签。

⚠️ **两套签字的文件名不同、内容不同、TTL 独立** —— 只登一套，另一套照样拦你
（见 `prompt-failure-modes.md` §6.2）。

### ⑤ 参考图白名单（防沿用历史画风）

参考图**只允许**来自 `assets/reference/`：

```python
# ✅ 唯一允许
SKILL/assets/reference/style-ref-<style_id>-*.png
# ❌ 禁止
glob("work/*/images/*.png")      # 遍历所有历史结果
listdir("outputs/")              # 遍历历史输出
```

**为什么**：每次要求的风格可能不同，历史成图会误导风格选择。
`_ref_for_style()` 已加白名单校验，指向历史目录会拒绝并告警。

风格按**模板 + 文案内容**匹配，不按历史：`scripts/pick_style.py --work $W`
（强特征词打分 + 无参考图的模板降权；结果写 `work/<name>/style.selected.json`）。

### ⑥⑦ 分批 + 并行推进

- 每批 2-3 幕，**后台跑**（`background=True, notify_on_complete=True`）——
  前台超时 = 整批白烧。
- **每批出完立刻发用户审**，不等下一批。
- 等用户审核结果期间 → **继续出下一批**，不要干等。

#### 🔴 一批出多幕时，**第 2 幕起必然被资源清单闸门拦下**

**症状**：`--from-scene 3 --to-scene 4` 出完幕 3 后，幕 4 报 `rc=1` 失败，
而提示词、日志都看不出任何问题。

**根因**：出图前置凭据绑定的是「工作区图片清单指纹」（I22）。
第 1 幕落盘 ⇒ 清单变了 ⇒ 指纹失效 ⇒ 第 2 幕被拦。
**这不是偶发，是「一批 N 幕」的结构性问题** —— 第 1 幕永远会让第 2 幕失效。

**解法（两种，择一）：**

```bash
# A. 逐幕出（推荐）：每幕之间重新登记凭据
python scripts/version_dir.py approve --work $W --quote "<用户原话>"
python scripts/probe_scene.py --work $W --batch-rest --from-scene N --to-scene N --user-approved
# 下一幕 → 再 approve 一次

# B. 批量出，失败的那幕单独重跑（先 approve 再重跑那一幕）
python scripts/probe_scene.py --work $W --batch-rest --from-scene 3 --to-scene 4 --user-approved
# → 幕 3 成功、幕 4 失败 → approve → 只重跑幕 4
```

⚠️ 幕 4 失败时 `gen_image.py` 的报错**不直说原因**（只抛 `CalledProcessError`），
真实原因在闸门输出里 ⇒ 排查失败先跑一遍 `gen_image.py` 看完整输出。

⚠️ **重跑失败的那幕可能落在 `probe_tmp/`**（临时目录）而不是 `images/vNNN/` ——
出图后**核对文件位置**，必要时拷回正式版本目录。

---

## 4. 词典三层（通用性硬规则）

代码里的常量 = 隐含的「所有文案都适用」承诺 = 必然在某些领域出错。

| 层 | 位置 | 内容 | 维护方式 |
|---|---|---|---|
| **L1 通用** | `assets/lexicon/zh_en.json` | 中文 → 英文**译名**（纯翻译，跨领域成立：齿轮→gear 对任何文案都对） | 一次性维护 |
| **L2 工程** | `work/<name>/lexicon.json` | meaning 里的实体 → **这个领域该画成什么**（领域知识） | **每篇文案重新生成，绝不沿用** |
| **L3 机制** | 代码 `_PROCESS_RULES` | 过程类结论 → 画面需要什么**变化信号**（不映射具体物） | 领域无关，通用 |

**检查器优先级：L2 > L1。**
**实体检查范围 = L2.entities 的 key** —— L2 里没有的实体**不被检查**
（而不是拿别的领域的映射去凑）。

```
营养科普 L2：热量 → energy bar / food cube
热学文案 L2：热量 → flame / heat        ← 不可互换
```

### 为什么必须分层

抽象概念没有天然视觉物 → 必须挑一个「看起来相关」的词 →
当时挑了直觉最像的（燃烧=供能、计量=消耗、组装=合成）→
那些恰好都是工业/物理词 → 检查器逼提示词写 burner/gauge/assembly →
画面跑进工厂车间。

**只改提示词不改词表 = 白改**：检查器会把正确的提示词判成不合格。

### 三条硬规矩

**① L1 只放直接译名**
「齿轮→gear」是翻译 ✓；「热量→flame」是领域判断 ✗（属于 L2）。

**② L2 每篇文案专属，绝不沿用**
沿用 = 反向误导（该画人体却被迫画火焰）。

**③ L3 只写「画面语言」，不写具体物体**
写 `smaller / faded / arrow / one full one empty` ✓
写 `flame / burner / gauge` ✗（又变回词映射）

### 实体表 vs 过程表

| | 映射是否唯一 | 结论 |
|---|---|---|
| 实体：肌肉→muscle、胃→stomach | ✅ 就是它本身 | **保留，FAIL 阻断** |
| 过程：消耗→burner、合成→assembly | ❌ 一个过程一百种画法 | **废除** |

**实体表只放名词性实体**（有唯一正确视觉物的）：
肌肉、脂肪、水份、蛋白、秤、心脏、大脑、肝肾、胃、皮肤、四肢、糖、油、细胞……
❌ 不许放：热量、消耗、合成、消化、吸收、免疫、标准、失能、反弹、程度、水平、状态。

**过程类改用机制信号检查，且只报 WARN 不阻断。**

```python
_PROCESS_RULES = {
  "减少类": ("smaller","thinner","reduced","faded","hollow","turned down",...),
  "增加类": ("more","growing","building up","joining","full","thicker",...),
  "持续类": ("still","keeps","continues","beating","moving","motion marks",...),
  "对比类": ("compared","beside","whereas","split","one full","one empty",...),
  "转移类": ("arrow","travelling","flowing","into","feeds","supplying",...),
}
```

⚠️ **误报率是这类检查的生命线。**
粗正则（单字「多」「流」「掉」）误报 15/51 格 → 收紧成精准词组后 4/51。
**高误报的阻断检查比没有检查更糟** —— 它逼人改本来正确的提示词。

> 判别标准：**改完提示词是因为检查器说得对，还是因为说得通？**
> 说得通 ≠ 说得对 → 这种一律降级为 warn。

---

## 5. 换文案时怎么做词典（不许跳过）

```bash
# ① 生成候选草稿（自动抽词）
python scripts/make_lexicon.py --work $NEW_WORK
#   → work/<NEW_WORK>/lexicon.draft.json（候选，不是生效版）
#   ⚠️ 自动抽词粒度粗：载体按顿号/逗号切（人工清单，最准），
#      meaning 只取通用词典里已有译名的词（否则会切出「手机的人」这种碎片）

# ② 人工/agent 筛选 + 补领域映射 → 写生效版 work/<NEW_WORK>/lexicon.json
#    - 删掉量词/泛词（两个、三个、东西、状态…）
#    - 补领域映射（这是领域判断，必须想清楚，不是查词典）
#    - 🔴 绝不能复制上一条文案的 lexicon.json

# ③ 自审（查 L1 有无领域污染、L2 是否存在、代码里是否又有硬编码领域表）
python scripts/check_hints_table.py --work $NEW_WORK
```

`lexicon.json` 结构：

```json
{
  "topic": "蛋白质 / 肌肉流失 / 营养科普",
  "entities": { "热量": ["energy bar", "food cube"], "肌肉": ["muscle", "muscle bundle"] },
  "implied": { "肌肉量": ["muscle amount", "thinning"] },
  "entities_todo": ["还缺译名的实体"]
}
```

`entities` = meaning 里点名的实体（**要检查**画面有没有画）；
`implied` = 只是隐含表达的兜底（如「肌肉量」→ 下降曲线），**不作为实体去查**（否则误报）。

---

## 6. 比喻必须翻译回领域原意，绝不画字面

字面照搬比喻 = 画面看着对、意思全反。

| 原文的字面 | ❌ 画的字面 | ✅ 画的原意 |
|---|---|---|
| 可以烧的材料 | 可燃物、炉子 | 肌肉提供能量和力量 |
| 压低能耗 | 旋钮拧小 | 降低基础代谢水平（身体变小、安静不动） |
| 燃料不够 | 火焰、燃料块 | 身体能量不足，但心脏还在跳、四肢还在动 |
| 现造来不及 | 工厂组装架 | 来不及造，只能拆现成的肌肉 |
| 存不住 | 冰箱 | 身体没有库存，从自己肌肉里取 |
| 取/拆肌肉 | 蛋白块被抽出来、用刀割 | 肌肉**变细** + 碎片**在体内**沿箭头流向别处 |
| 闹饥荒 | 一堆篝火 | 空粮仓 + 空饭碗（**火=有热量=不饥荒，语义相反**） |
| 非生命器官可牺牲 | 灰色部分被削掉 | 生命器官标红+锁标记，非生命器官标黄+向下标记，**两类都完好** |

**自查口诀：这条科普讲的是身体，画面里就必须有人体。**
出现工厂 / 机器 / 仪表 / 炉子 / 齿轮 = 翻译错了，回炉重写。

🔴 **判断标准：这个动作在真实生理里会发生吗？发生在内部还是外部？**
生理过程发生在**体内**时，画成取出体外 / 刀割 / 碎片飞离身体一律是错的。
反向错误也要查：原文说「脂肪只能提供能量、没那么多额外好处」→ 脂肪**还在**，
画面要画它**饱满但只被取用**，不能画成空桶。

⚠️ 载体中文名**不要跟着改英文提示词一起改** —— 检查器按中文载体名去词表找英文。
改载体名 → 要同步补词表，否则语义关卡报「载体在画面里找不到」。
⚠️ 载体名要用**简短实体名**（「氨基酸碎片」「肌肉」），不要用复合描述
（「只出不进的黄色脂肪细胞」「变小的人体」）—— 复合词在词表里切不开 → 误报。

### 🔴 L2 实体 hint 是**字面契约**：检查器要的就是那几个词

实体检查报「载体未画出 / 关键实体缺失」时，**不是让你换画面，是让你把
`lexicon.json` 里那条 hint 的字面搬进 `subject`**。

实测（语义关卡报错 → 改法）：
| 报错 | 词表 hint | 提示词原写法 | 为什么判不过 | 改法 |
|---|---|---|---|---|
| 关键实体缺失 | `a burning house` | `a burning two-storey house` | hint 是**整串**匹配，插进「two-storey」就断了 | 写成 `a burning house with a rough brick wall` |
| 关键实体缺失 | `rubbish bins` | `a household bin` | 单复数/词序不一致 | `household rubbish bins` |
| 关键实体缺失 | `a garbage truck` | `a large municipal sanitation truck` | 换了同义词 | 直接用 `a garbage truck` |
| 关键实体缺失 | `sleeping in bed` | `lies asleep in a bed` | 同义改写 | `sleeping in bed on his side` |
| 关键实体缺失 | `a calm relaxed face` | `his calm relaxed face` | 少了冠词 a | `a calm relaxed face fills the frame` |

⇒ **读 lexicon.json 里那条 hint 的原文，把它原封不动嵌进 `subject` 的一句里**，
其余描述再围着它展开。**不改词表**（词表是为文案定制的，改了就漂了）。

### 🔴 反向：语义关卡报的「实体缺失」也可能是 `meaning` 写多了

`meaning` 是**你写给审阅者的一句话**，不是画面清单。
如果 `meaning` 提到了一个**这一格画面里根本没有的角色/物体**（例：
这一格是营养师被质问，医生没出场，但 meaning 写了「医生」），检查器会报
「meaning 提到医生，但画面里没有医生」—— **它没错，是 meaning 写超了**。

⇒ 修法：**改 meaning，别改画面**。把没出场的人从 meaning 里去掉，
或者把该角色加进画面（如果原文确实需要他）。
⚠️ 同理：「着火」「垃圾」这类**语义关键词**（不是角色）出现在 meaning 里，
就必须让画面真的有它（`a burning house`）—— 那种情况该改画面。

⇒ **分辨方法**：实体是**这一格画面本该有、但没画出来** → 改画面；
实体是**这一格根本不该有** → 改 meaning。

### ⚠️ 检查器自身的误报要修**检查器**，不是改内容

实测三类**子串误报**（内容是对的，判据是错的）：
| 命中 | 实际含义 | 修法 |
|---|---|---|
| `counter` 里的 `table` | 厨房台面，不是「桌子 vs 餐台」互斥家具 | 互斥家具检查改**整词匹配**（`\btable\b`）|
| `chopsticks` 里的 `chop` | 筷子，不是「外科手术」 | 危险词检查改**整词匹配** |
| `sliced pork` 里的 `slice` | 切猪肉片，不是「切开心体」 | 同上（改措辞或整词匹配，取决于误报面）|

⇒ **判据比作品更严 → 先怀疑判据**（与 `cover-cards-route.md` 「校验器比作品更严」同族）。
⚠️ 但**改判据前先确认内容真的对**：把匹配改成整词后仍报 ⇒ 是内容问题，回去改内容。

---

## 7. 领域词污染画风（工业词 → 写实插画）

模型看到这些词会自动切到「工业概念插画」模式，把白板手绘锚点盖掉：

```
factory line / conveyor / belt / assembly   → 工厂写实插画
machine / gauge / panel / oven / boiler      → 工业仪表质感
gear / cog / metal / engine                  → 机械质感
```

**白板化替换 + 强锚点：**

| 原来的词 | 白板化说法 |
|---|---|
| factory line / conveyor / belt | a short platform resting on two plain circles |
| assembly frame | an empty rectangular frame with nothing inside it |
| machine / oven / boiler | a plain rectangular box drawn with thin black lines |
| gauge / dial | a round dial on its front |
| gears / cogs | three plain circles in a row |
| burner | a shallow tray below it |

```
a simple flat whiteboard sketch with clean thin black outlines and soft pastel fills,
no shading and no realistic rendering, showing ...
```

出图前跑 `scripts/check_style_drift.py --work $W`（扫所有
subject/action/environment 的工业词，命中就报出来）。51 格里通常只命中几格 ——
**排查成本极低，能省掉整批返工的额度。**

---

## 8. 箭头方向：`from A to B` 模型会画反

`with a small arrow from the dumbbell into the muscle bundle` → 画成「肌肉 → 哑铃」。
因果箭头画反 = 科普反了，比画风漂移更严重。

**用箭头头部的空间方位描述：**

```
a black dumbbell standing on the RIGHT side and a red muscle bundle on the LEFT side,
and a small arrow between them whose ARROWHEAD points LEFT toward the red muscle bundle
```

action 里再补一遍 `the small arrow drawn with its arrowhead pointing LEFT into ...`。

关键词：`ARROWHEAD points LEFT` / `points RIGHT`。

自查必查项：**箭头方向对不对**（尤其「刺激→反应」「来源→去向」）。

---

## 9. 新增 CLI 参数必须实测它生效

`--dry-run` 曾只在单幕探针 `probe_one()` 里判断，批量 `batch_rest()` 完全没接 →
**批量模式真的出图烧额度**。

**验证方式用文件 md5 变化，不看 stdout 有没有 "dry-run" 字样：**

```bash
BEFORE=$(md5sum images/scene-03.png | cut -d' ' -f1)
... --dry-run ...
AFTER=$(md5sum images/scene-03.png | cut -d' ' -f1)
[ "$BEFORE" = "$AFTER" ] && echo "✓ 没动图" || echo "✗ 又出图了"
```

测批量命令优先用**不存在的幕号**（`--scenes 99`），既不烧额度又能验证参数解析。

---

## 10. 脚本速查

| 脚本 | 作用 |
|---|---|
| `make_review_table.py` | 生成图文对照表.md（提示词审核凭据，6 列） |
| `apply_prompt_fixes.py` | 按 JSON 映射批量改 design_v2.py 的 D 块（用户指出错格后回炉） |
| `check_prompt_elements.py` | 六要素闸门（主物体/环境/背景 逐格 + 光影/色彩/人物 查模板） |
| `fill_scene_elements.py` | 批量补 environment + background（示意图类/场景类分别处理） |
| `make_detail_zh.py` | 生成逐格中文画面细节描述（四层） |
| `approve_prompts.py` | 登记提示词已审（绑指纹，72h 有效） |
| `check_prompts_approval.py` | 出图前的提示词审核死开关（未审 → 退出码 2） |
| `pick_style.py` | 按文案内容从预设模板选风格（不读历史目录） |
| `send_for_review.py` | 每批出完发用户审（md 表格 + 总览图） |
| `make_lexicon.py` | 生成工程词典候选草稿 |
| `check_hints_table.py` | 三层词典结构自审（L1 无领域污染 / L2 存在 / 代码无硬编码领域表） |
| `check_style_drift.py` | 画风漂移预检（工业词） |
| `check_design.py` | design_v2.py 块结构 + 与 prompts.source.json 一致性 |
| `check_semantic.py` | 语义关卡（实体查 L2/L1，过程查机制信号） |
| `scene_pipeline.py` | 分幕一条命令跑完全流程 |
