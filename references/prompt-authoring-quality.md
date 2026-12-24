# 逐格提示词的写法：写意境，不是提取关键词

> 这份文件管的是**怎么写 `prompts.source.json` 里每一格的画面**。
> 判据不是「过没过闸门」，是**「这张图有没有把文案那句话演出来」**。
>
> ⚠️ 本文件的每一条都来自一次真实的返工：提示词**全过了闸门**，
> 出图也**出了**，但用户看了说「两个人傻傻的站着，没有任何背景、环境细节」。

---

## 0. 一句话

**提示词不是文案的关键词查表，是一幕戏的场面描述。**

文案说这篇视频在讲什么；画面要说**观众眼睛看到的东西**。
如果一格画面可以靠「从原文里 grep 一个名词」生成出来，那这格画面**还没活**。

| | 关键词式（死的） | 意境式（活的） |
|---|---|---|
| 文案说「教你吃药，教你吃饭」 | `a bowl of white rice` | `a big ceramic bowl heaped with white rice, a glossy braised pork piece and bright green leafy vegetables` |
| 文案说「不是对立的关系」 | `two men standing side by side` | `their right hands clasped in a firm handshake at chest height between them` |
| 文案说「各有各的作用」 | `two figures in a plain empty field` | `a doctor walking toward a ward door and a nutritionist walking the other way carrying a full meal, passing each other` |

⚠️ **左列全过闸门**（schema ✅ 语义 ✅ 实体覆盖 ✅ 材质词 ✅），
**右列才是用户要的**。闸门查结构，不查审美 —— 查不出「活没活」。

---

## 1. 五条硬要求

### R1 场景要有地方和陈设

`environment` 写 `a plain empty cream paper field with nothing else in frame`
⇒ 画面里人就**站在虚空里** ⇒ 观感是「摆拍」不是「场景」。

**每个 environment 必须点名地点 + 2~3 件具体陈设**：

| 差的 | 好的 |
|---|---|
| `a plain empty cream paper field` | `a bright clinic reception area with a tall window, a row of waiting chairs and two seated patients behind the pair` |
| `a plain outdoor street` | `a narrow residential lane between low brick apartment blocks, a bicycle against a wall and laundry on a balcony rail` |
| `a plain kitchen` | `a warm home kitchen with a gas stove, a wok, a wooden cutting board on the counter and steam on the window` |

⚠️ 这些陈设**不能是文案里没提过的「加戏道具」**（白板/投影仪/盆栽/咖啡机是硬拦的），
但**场景基底物件（桌/椅/床/窗/自行车/晾衣绳）是允许的**，只报软提示。
⚠️ 软提示不是免死金牌 —— 逐条确认「这个陈设跟这一格的情景一致吗」。

### R2 载体必须**代表**那个主张

**载体不是「提到那个名词」，是「拿出证据」。**

营养师这个角色的全部说服力 = 他懂**怎么把饭吃好**。
所以他手上/桌上必须是**看着就好吃、丰盛、有菜有肉的饭菜** ——
一碗白米饭**在替文案的反面说话**（"我教你吃的就是这个？"）。

| 主张 | 弱载体（在替文案反着说） | 强载体 |
|---|---|---|
| 营养师教吃饭 | `a bowl of white rice` | `a large ceramic bowl of white rice, a plate of glossy braised pork, a dish of bright green vegetables and a bowl of hot soup` |
| 医生看疾病 | `a medical chart` | `his index finger pointing down at a blister pack of pills on the bed sheet` |
| 消防员来灭火 | `a firefighter` | `a firefighter gripping a hose with both hands and pushing a white water jet up into the orange flames` |
| 各管一摊各管一段 | `three people` | `a household rubbish bin in the foreground, a cleaner pushing a wheeled trolley in the middle distance, a sanitation truck on the road behind` |

⚠️ **一条自检**：这个载体**换成别的行当的人拿，还成立吗**？
成立 ⇒ 它没表达任何东西。

⚠️ **反向也要查**：承载不了主张的画面 = 表达失败 ⇒ 按 `pipeline-invariants.md` I28
判定为「表达层不过」⇒ **直接重出，不问用户**。

### R3 人物形象**逐格写全**

模板 `character_sheet` 是**兜底**，不是某个具体角色的真源。

同一个角色出现在 N 格 ⇒ **N 格都写全**：
年龄 / 发型 / **眼镜（模型会自己加！）** / 上衣颜色 / 袖子状态 / 裤子 / 手里的东西。

⚠️ **实测**：模型自发给医生加了**细框眼镜**。这一格看着对，
下一格没写它 ⇒ 眼镜消失 ⇒ **角色漂移**。

⇒ 眼镜一旦出现，就是这个角色的一部分，**后续每格都要写**。

⚠️ 写全了会占字符（见 §3 预算），但**省不下来** —— 少写的代价是角色漂移。

#### 🔴 「写全了」还漂 ⇒ **用参考图锁同一张脸**（这是唯一可靠解）

逐格写全是**必要不充分**：描述写得再全，模型每次仍会重新掷一次「同一个人」的骰子。
实测一整轮 6 幕 16 格全部写全了「40多岁 / 短黑发 / 浅灰T恤 / 蓝牛仔裤」，
结果仍是 **6 个不同的人**（卷发的、戴帽的、老年的、女的）——
因为每一格是**独立的生成请求**，模型之间没有「同一个人」的共享状态。

✅ **可靠解：把该角色单独出一张参考图，之后每格都带上它。**
⇒ 出图入口必须支持**第二张参考图**（角色脸）——现有 `--ref-image` 只接**一张**。

⚠️ 落地前先查清：① `--ref-image` 能不能给多张 ② 不能的话是不是该加参数 ③
加参数属**改共享脚本**（I8），先确认再动。
⇒ **在锁脸方案落地前，如实告诉用户「人物会漂，要不要先做角色参考图」**，
不要出完整轮才说（I6：风险要提前报，不是出完才报）。

#### ⚠️ 「医生的形象要固定」= 不只是穿什么，是**脸 + 体型 + 气质**三项同源

用户说「形象固定」时，指的是**同一个人**，不是「同一件衣服」。
⇒ 每格除服装外，还要锁：**发型形状 + 眼镜款式（方框/圆框）+ 脸型气质 + 身高体态**。
⚠️ 漏掉眼镜的**款式**（细框 vs 圆框）= 没锁 —— 实测同一角色在格1 细框、格3 圆框。

#### ⚠️ 「不要出现白大褂」≠「不要出现医生」

两个是**不同的约束**：
- ❌「不要白大褂」= **服装**禁项（进 `must_not_include`）
- ❌「不要医生」= **角色**禁项（会把整个角色从画面删掉）

用户说「不要白大褂，但医生这个角色要出现」时 ⇒
**改服装描述**（浅灰蓝衬衫 / 卷袖 / 细框眼镜 / 深灰长裤），
**不删角色**；同时在模板层把 `a doctor in a white coat` 保持为负面词。
⚠️ 用「大夫/医学」等**中性词**替代角色名会削弱画面可识别性 ——
**保持角色清晰，只换服装**。

### R4 关系用**动作**表达，不用**站位**

「不是对立」「谁也离不开谁」「各有各的作用」——
这些是**关系**，关系的唯一画法是**人跟人之间的具体动作**。

| 关系 | ❌ 站位（读不出） | ✅ 动作（读得出） |
|---|---|---|
| 不是对立 | `standing side by side` | `their right hands clasped in a firm handshake` |
| 谁也离不开谁 | `two people standing together` | `each holding the other's forearm where the path narrows` |
| 各有各的作用 | `two men in one frame` | `the doctor striding toward his ward door while the nutritionist walks past in the opposite direction carrying his full meal, the two passing each other without collision` |
| 各自被误解 | `two men far apart` | `an office worker in a dark suit walking between them ignoring both` |

⚠️ **「并排站着」= 没有信息**。观众看到两个人站在那，判断不出任何事。

### R5 细节要**可数 + 有材质**

模糊名词 → 符号；可数的具体物 → 东西。

`food` → `white rice` / `one glossy braised pork piece` / `several green leaves`
`a container` → `a small plain unlabelled bottle with a glass body and a matte plastic cap`
`a trolley` → `a wheeled rubbish trolley with a scratched metal frame`
`a chart` → `a plain paper medical chart with a folded corner and a stiff cardboard back`

⚠️ 材质词是 `prompt_integrity.py` R4 的硬要求（grain/woven/glossy/seam/rim…），
但**有材质词 ≠ 有细节** —— 机制词只证明「画风对」，不证明「内容活」。

---

## 2. 写完自检

> **一个看不见文案的人，看完这张图，能不能说出这一幕在讲什么、为什么重要？**
> 需要文案才能懂 ⇒ 这格是「配了张图的字幕」，不合格。

逐格问四句：

- [ ] **地点具体吗**？能不能说出「这是哪儿」？（R1）
- [ ] **载体有说服力吗**？换成别的行当的人拿，还成立吗？（R2）
- [ ] **角色写全了吗**？眼镜/发型/衣服颜色/手里东西，别的格也是这个吗？（R3）
- [ ] **关系是动作吗**？观众不用读文案就能看出这两人什么关系？（R4）

⚠️ 这四问**闸门一条都查不出来** —— 闸门查「字段齐不齐、实体在不在、抽象词有没有」，
查不出「这张图活不活」。**只能自己问 / 只能人眼判**（I6 / I28）。

---

## 3. 预算：写细了会撑爆，得靠别处省

R1~R5 全写上，一格 `subject` 大约 **450~600 字符**（原来 200 左右）。

合并出图的预算是硬上限（`check_prompt_budget.py`，MAX 写死 8000）。
⇒ **核心表达放 `subject` 前半段**（压缩按关键词打分，lead 句子才活下来；见 I13）。

省字符的顺序：
1. 通用规则写 style 段 / `character_sheet`，一句管所有格（不逐格重复）；
2. `detail_zh` 写中文细节时**别把英文再抄一遍**；
3. `must_not_include` 挑真正会退化的形态，**不堆同义否定**。

---

## 4. 顺手加一条：点名退化形态

新写的漂亮画面，模型**下一格可能退回去**。
⇒ 在 `must_not_include` 里**点名它退化成什么样**：

```
"a plain bowl of white rice only"      ← 防「丰盛饭菜」退化成「一碗白饭」
"fighting", "a fight", "arguing"        ← 防「握手」退化成「对峙」
"a doctor in a white coat", "a stethoscope"
```

⚠️ 这不是穷举所有可能性，是**只防你亲眼见过的那种退化**。

---

## 5. 与其它文件的关系

- `prompt-failure-modes.md` —— 出图翻车的**症状→根因→修法**；本文件是**写之前就按这个写**
- `review-gates-and-lexicon.md` —— 闸门链 + 三层词典（实体 hint 字符串是契约）
- `image-judgement-standard.md` —— 图出来后怎么判（表达层 → 观感层 → 量化层）
- `pipeline-invariants.md` I28 —— 判定顺序：表达不过 ⇒ 直接重出
