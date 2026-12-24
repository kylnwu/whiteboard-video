# Few-shot 范例 —— 出图提示词拆解粒度锚点

> **给 agent 看**：填 `prompts.source.json` 之前先读这个。
> 规则写得再多，例子管用。下面的例子展示**怎么把抽象文案拆成能画的东西**。

---

## 例 1：抽象情绪 → 可画动作

**文案**：「主心骨要立住，团队跟着你才不会晃。」

❌ **错的填法**（抽象词直接进画面槽位，模型只能瞎猜）：
```json
{
  "subject": "a leader with strong core",
  "action": "being confident and stable",
  "posture": "confident",
  "emotion_visual": "strong and reliable"
}
```

✅ **对的填法**（每个抽象词都换成了看得见的东西）：
```json
{
  "subject": "a single person standing tall and straight",
  "action": "planting both feet firmly and holding the body upright",
  "posture": "standing upright and vertical, feet planted flat on the ground, shoulders squared",
  "relationship": "the figure standing independently on its own, not touching anything else",
  "environment": "empty plain ground, no other objects",
  "shot": "medium shot, eye level",
  "emotion_visual": "steady and still, level gaze, calm posture",
  "must_include": ["立住"],
  "must_not_include": ["leaning on anything", "sitting", "lying down", "other people"],
  "intent": "主心骨要立住"
}
```

**关键变化**：
- 「有主心骨」→ 双脚踩实、肩膀端平
- 「稳」→ 站着不动、目光平视
- 「不靠别人」→ 身边没有任何东西、没碰着任何物体

---

## 例 2：关系 → 可见动作

**文案**：「配合是一起把事干成，依赖是把自己的日子押在别人身上。」

❌ **错的填法**：
```json
{
  "subject": "two people with different relationships",
  "relationship": "one depends on the other"
}
```

✅ **对的填法**：
```json
{
  "subject": "one upright person supporting another who leans heavily on him",
  "action": "one figure pushing a cart forward while the other shoves from behind",
  "posture": "the front figure leaning into the load, the rear figure bent forward with arms extended",
  "relationship": "the two figures side by side, both hands on the same cart, moving together in the same direction",
  "environment": "a plain path, nothing in the background",
  "shot": "medium shot, eye level",
  "emotion_visual": "both figures leaning into the same effort, even weight distribution",
  "must_include": ["配合", "依赖"],
  "must_not_include": ["one person standing idle", "carrying another person on their back", "fighting"],
  "intent": "配合是并肩，依赖是押上自己"
}
```

**关键变化**：
- 「配合」→ 两个人手扶同一个车、往同一个方向使劲
- 「依赖」→ 一个人把重物整个压到另一个人身上、后者弯腰失衡

---

## 例 3：一句话 → 3 幅递进的画面

**文案**：「自己转起来，不用天天催。」

三幅画要**有递进**，不能是同一个意思画三遍：

| 幅 | 主体 | 动作 | 意图 |
|---|---|---|---|
| 1 | 一个齿轮组 | 第一个齿轮开始转动 | 从零开始 |
| 2 | 一个人推着齿轮 | 推了一把后齿轮自己转起来 | 启动一下 |
| 3 | 空椅子 + 自己转的齿轮 | 人已经离开，齿轮还在转 | 不用人管了 |

**主体雷同 = 白画**（校验会拦）。三幅必须换主体或换视角。

---

---

## 例 3：比喻 → 视觉转译（参考方案）

⚠️ **比喻绝不能画成字面物**。这是最容易画错意思的地方。

| 文案里的词 | ❌ 字面物（错） | ✅ 该画什么（对） |
|---|---|---|
| 打鸡血 | 针管 / 注射器 | 一个人独自大步前行，身边无人推 |
| 主心骨 | 脊椎骨 / 骨架 | 双脚分开站稳、脊背挺直 |
| 挑起来 | 扁担 / 竹竿 | 以他为中心主持一场小活动 |
| 盘子做大 | 盘子 / 托盘 | 台阶 / 规模递增的图形 |
| 站起来 | 从地上爬起来 | 直立站稳（除非文案真在说摔倒） |

**校验器会拦**（`METAPHOR_TRAPS`）：文案出现比喻词 → 画面槽位出现对应字面物 → 直接报错。
负向词里也加了 `needle, syringe, spine, vertebra, carrying pole, platter` 双保险。

---

## 例 4：首尾对照（线稿最吃香的手法）

⚠️ 同一张脸、**不同姿态**，前后一放，反差比文字有力。

| # | 文案 | 画面 | 意图 |
|---|---|---|---|
| A | 「主心骨要立住」 | 一个人正面站立，双脚分开与肩同宽，脊背挺直，目光坚定看向前方 | 立得住 |
| B | 「他不愿意自己站起来」 | 一个人瘫坐在地面，耷拉脑袋不肯起来 | 站不起来 |

**A 和 B 首尾呼应** —— 结尾的 B 让开头的 A 有分量。
拆镜时**主动找这种对照点**：同一主体、同一种类物件，只换姿态。

**对照的另一种用法**（被推 vs 独自）：

| # | 文案 | 画面 |
|---|---|---|
| A | 「靠别人哄、催、拉着走」 | 前面一人耷拉脑袋肩膀垮下，后面一人伸手推着他后背催促 |
| B | 「真正有本事的人」 | 同一个人独自大步向前走，抬头挺胸，身边空无一人 |

---

## 例 5：抽象概念 → 简洁图形符号

抽象的「体系 / 运转 / 循环」不画抽象，**画成大家都认得的几何符号**：

| 文案概念 | ✅ 画面 | 用什么符号 |
|---|---|---|
| 运营能自己转 | 三个互相咬合的线条齿轮，一只手轻搭在齿轮上，齿轮在运转 | 齿轮 |
| 上级不在也能跑 | 一个人背向画面走向远处离开，身后是运转中的循环箭头圆环 | 圆环箭头 |
| 每天每周每月有节奏 | 一条整齐排列的横向流程轨道，规律分布的节点标记，人沿轨道从容走 | 流程轨道 + 节点 |
| 三道坎 | 三级向上的台阶，台阶通向画面高处 | 台阶 |

⚠️ 符号要**简洁线条**，不要复杂插画（线稿风格下才画得出来）。

---

## 填写的六条铁律

1. **抽象词不许进画面槽位**
   ❌ 努力 / 奋斗 / 缘分 / 焦虑 / 效率 / 瓶颈 / 成长 / 价值 / 状态 / 氛围
   ✅ 全部翻译成身体动作、姿态、光影、道具

2. **只画文案里有的东西**
   `must_include` 的每个中文短语**必须逐字出现在文案里**。
   文案没提到咖啡、显示器、加班灯，就一个都别画。

3. **关系用动作写，不用名词写**
   ❌ relationship: "dependency"（模型画不出依赖）
   ✅ relationship: "the second figure leaning heavily on the first, off balance"

4. **姿态要能被检查**
   「立住」→ `standing upright, feet planted flat on the ground`
   校验器查的就是这个词典，词不在词典里就拦下。

5. **比喻不画字面物**（见例 3）
   校验器会拦，负向词也双保险。

6. **一格只承载一个核心视觉动作**
   画面里塞多件事就乱 —— 拆成两格，或用简洁符号概括。
   例：「客户沟通 / 服务做好 / 学习组织」三件事 → 聚焦「一人独立处理事务」一格。

**另外两个必填槽位**（参考方案补充）：
- `mood` —— 画面**整体氛围**（色调/空气感）。
  ⚠️ 跟 `emotion_visual` 的区别：
  `emotion_visual` = 单个主体的情绪（用姿态表达）
  `mood` = 整幅画面的气氛（氛围/色调）
- `why` —— 一句话**画面决策理由**（人看的，方便复盘为什么这么画）。

---

## 镜头怎么选

| shot | 用在什么时候 |
|---|---|
| `close shot, eye level` | 只有一个关键动作特写（比如攥紧的手） |
| `medium shot, eye level` | 一到两个人 + 关系（**默认选这个**） |
| `wide shot, eye level` | 强调「独自 / 空旷 / 全貌」 |
| `wide shot, high angle` | 强调「渺小 / 被压 / 无力」 |

**别用** `high angle` 除非文案真的在说「被压制」——镜头角度本身也是叙事。
