# 出图提示词写作教训（2026-12-22 wb-doctor-2026 实测）

> 用户审图后的原话：
> 「不是提取原文某个对应的关键词就写提示词，是要表达原文的意境，
> 有很强的画面感才行，有丰富的细节才行。」
>
> ⇒ **提示词 = 一幅画，不是文案的翻译。**

---

## 一、先定「形象锁」，再写提示词

同一篇文案里反复出现的人，必须在**每一格**逐字重复同一套描述，
否则模型每格重新发挥 ⇒ 观众看到的是不同的人。

**本次锁死的两套形象：**

| 角色 | 逐字重复的描述 |
|---|---|
| 叙述者 / 营养师 | `a middle-aged Chinese nutritionist in his forties with short black hair in a plain light grey t-shirt and blue jeans` |
| 医生 | `a recurring male doctor in his forties with short black hair and thin-rimmed glasses in a faded blue-grey button-up shirt with sleeves rolled to the elbow and dark grey trousers` |

🔴 **眼镜是必写项** —— 不写模型就自己发挥（本次先给细框、后变圆黑框）。
🔴 **"recurring" 这个词要写** —— 告诉模型这是同一个人。

## 二、每格要有真实生活场景 + 环境陈设

❌ 反例（v1 被否）：`a man pointing a finger at a man holding a bowl of rice`
—— 谁在哪儿？背景是什么？全空。观众读不出"小区门口被质问"。

✅ 正例：`...on a narrow residential lane holding a big ceramic bowl heaped with
white rice, a glossy braised pork piece and bright green leafy vegetables,
while a second ordinary man in a beige shirt leans forward and jabs an index
finger at his chest, the lane behind them lined with low brick apartment blocks,
a bicycle leaning on a wall and laundry hanging on a balcony rail`

**必备成分**：地点 + 前景动作 + 物件材质/颜色 + 背景陈设 2~3 处。

## 三、食物必须是「一桌好饭」，不是「一碗白米饭」

营养师/养生主题里，**画白米饭 = 没画**。用户明确要求：
> 「营养师不要拿着一碗白米饭，需要拿着一碗有饭、有菜、有肉的食物丰富、营养丰富的饭菜」
> 「营养师教吃饭，不是只有白米饭，需要是一桌看着就美味的饭菜」

**标准配置**：白米饭 + 红烧肉/鸡腿（glossy braised pork）+ 绿叶菜 + 汤 + 煮蛋。
**关键**：写进 `subject`（模型只读英文槽位），且 `must_not_include` 加
`a plain bowl of white rice only` 双重保险。

## 四、「不是对立」用身体语言画，不用文字

| 语义 | ✅ 画法 | ❌ 画法 |
|---|---|---|
| 不是对立 | 握手 / 擦肩而过 / 并排同向走 / 各忙各的 | 两人对峙 / 分屏对立 / 背对背 |
| 谁也离不开谁 | 互相扶对方手肘（路窄处） | 空手拉手摆拍 |
| 都在被误解 | 远远分开 + 中间隔一个路人 | 两人吵架 |

用户反馈：格3「两个人傻傻的站着，没有任何背景、环境细节，这是怎么回事呢？
还有表达医生和营养师不是对立的关系，那就让他们两个人握手，不是更好吗？」

## 五、🔴 三个反复咬人的坑

### 坑 1：分栏用太多次
本次左右分栏用了 4 次（幕1格2 / 幕2格2 / 幕5格2 / 幕4格2），
其中幕1格2 和 幕2格2 构图几乎相同 ⇒ 看片会觉得是同一张图。
**规则**：同一篇里分栏 ≤2 次，其余用「同一空间并列 / 前后景 / 四小景」。

### 坑 2：模型会凭空造道具
幕4格1 提示词只写了「灶台 + 煎锅 + 窗」，模型自己画出一个**巨大的机械秤盘**
（把「拧燃气阀」理解成仪表盘）。
**规则**：prompt 里出现的每个物件都要是文案里有的；
用 `must_not_include` 显式排除模型爱脑补的东西。

### 坑 3：颜色系统失控
本次红色出现在：路人红衣 / 消防车 / 红衣病人 / 西装路人 / 红棕砖墙 / 病历夹棕皮
⇒ 全片"红点太多"，互不呼应。
**规则**：同篇里主色 ≤3 个（浅灰蓝=医生、浅灰=营养师、米黄=纸）；
**红色只留给"着火"这一处**，路人一律灰/米/藏青。

## 六、🔴 文字/道具会连累下游（必须提前防）

- **病历夹上被画出��写文字**（幕4格2）⇒ 渲染器认不了文字，渲染色块或崩。
  写 `a blank paper medical chart with no writing on it` + `must_not_include` 加
  `a printed report sheet`。
- **刀（knife）在 _DANGER_VISUAL 黑名单** ⇒ "切肉"这种正常画面也会被误判。
  写 `a cutting board with half a tomato still on it`，别写刀。

## 七、闸门顺序（2026-12-22 实测跑通）

```
1. wb.py plan --scenes ...        # 分幕
2. wb.py voice                     # 配音（改分段后必须先归档旧 para-*.mp3）
3. sentence_timeline.py            # 实测句时间轴
4. make_timing.py                  # timing.json（每格作画时长 + 幕末定格）
5. check_timing.py                 # 时长闸门
6. gen_prompts.py --from-json --variable-panels   # schema v2 + prompt_integrity
7. check_semantic.py               # 语义闸卡
8. approve_prompts.py --note "..." # 提示词审核登记
9. version_dir.py approve --quote "..."  # 出图计划登记
10. probe_scene.py --scene N       # 出图 + 发对话通道
```

🔴 **第 9 步的指纹每出一张图就刷新** ⇒ 下一张图必须重新 `version_dir.py approve`，
否则报「没有出图计划确认凭据」。

🔴 **第 2 步**：改配音分段后，`audio/para-*.mp3` 和 `timeline/scene_bounds/alignment`
全部作废，且 `wb.py voice` 会**复用已存在的旧 mp3**（不重新合成）⇒
必须先把旧音频**移走归档**（不要删），再重跑 voice。

## 八、🔴 2026-12-22 修的 3 个 skill bug

| 文件 | 症状 | 根因 | 修法 |
|---|---|---|---|
| `scripts/gen_prompts.py` | 必现 `[warn] prompt_integrity 未跑起来: name 'SKILL_DIR' is not defined` | `SKILL_DIR` 从未定义 ⇒ **提示词完整性这道闸门从来没运行过** | 顶部加 `SKILL_DIR = Path(__file__).resolve().parent.parent` |
| `scripts/check_semantic.py` | 误报「字段打架：counter vs table」 | 子串匹配：`"table"` 命中 `"tab**lets**"` | 改 `\bword\b` 整词匹配 |
| `scripts/check_semantic.py` | 误报「提示词含取出体外/割切类词 ['chop']」 | 子串匹配：`"chop"` 命中 `"chop**sticks**"` | 改 `\bword\b` 整词匹配 |

## 九、🔴 项目级风格覆盖（全局模板不动）

某篇文案要画**全局模板禁掉的角色**（例：全局 `wb-sketch-cream` 的
character_sheet 写着 "no one is a doctor" —— 上次事故留下的全局一刀切），
**不能改全局文件**（会污染其它项目）。

**做法**：
```bash
cp templates/styles.json work/<proj>/styles.local.json
# 改 styles.local.json 里该模板的 character_sheet / negative_extra
export WHITEBOARD_STYLES_FILE=work/<proj>/styles.local.json
```
`style_templates.TEMPLATES_FILE` 已支持读这个环境变量（默认仍是全局文件）。

🔴 覆盖时**保留**原有的禁项，只改要放开的那一条：
> 本次覆盖保留了「no white coat / no lab coat / no stethoscope」，
> 只把「no one is a doctor」改成「医生穿浅灰蓝便装衬衫」。
