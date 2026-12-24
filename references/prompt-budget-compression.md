# prompt 长度预算与压缩（agent 必读）

> 适用：qwen-image-3.0-pro（走 token-plan 网关）出图。
> 核心问题：模型**最大 4.5k token 输入**，超了**服务端静默截断** ——
> 尾部那几格的内容根本没送到模型，模型按先验自由发挥，
> 表现为「第3格画成完全无关的场景 / 自己编中文气泡 / 无视 environment」。

---

## 1. 预算表（每幕合并出图）

中英混合 ≈ 2.2~3 字符/token → **安全线 8000 字符**（约 3.5k token）。
实测可用上限：10459 字符仍能完整送达，但**别贴着上限跑**。

| 段 | 预算 | 压缩方式 |
|---|---|---|
| `STYLE_ANCHORS`（风格骨架） | **手写固定 ~1900** | ❌ 不压缩，见 §3 |
| 模板 `tpl['prompt']` 其余部分 | 250 | 按句压缩 |
| `Line-art skeleton` | 300 | 按句压缩 |
| `consistency`（Lighting/Colour/Character） | **手写固定 ~420** | ❌ 不压缩，见 §3 |
| `composition_merged(n)` | **手写固定 ~420** | ❌ 不压缩，见 §3 |
| `MERGED_QUALITY_EXTRA` | 150 | 按句压缩 |
| 尾部固定段（focal subject / real place / text rule） | ~500 | 按句压缩 |
| ref_note（参考图只作风格板声明） | ~250 | 手写 |
| `_layout_body` | 560 | 截断 |
| 每格 Subject | 640 | **子句级**压缩，见 §2 |
| 每格 Action | 160 | 子句级压缩 |
| 每格 Treatment 5 字段 | 40/字段 | 取首句 |
| 每格 Do-not-include | 45 | 截断 |
| 每格 Cell 标题 | 60 | 截断 |

**总量 ≈ 8500 字符**。检查器：

```bash
python scripts/check_prompt_budget.py --work $W --max-chars 9000
```

超了直接 FAIL，不许出图。

---

## 2. 压缩器三条红线

| 红线 | 违反后果（实测） |
|---|---|
| **句子绝不截断** | 截一半 → 提示词成碎片。`DASHED RED OUTLINE` 被切掉 → 虚线不画 |
| **绝不打乱语序** | 按分数重排 → 主句开头丢失 → 输出成 `so the arrow reads as...`，模型收不到主体 |
| **关键词句优先，但不丢顺序** | 实现：按分数选句 → **按原序号输出** |

### 2.1 为什么用「子句级」而不是「句级」

句级压缩（按 `.` 切）会把一整句 180 字符的画面描述整句丢掉
（`a DASHED RED OUTLINE drawn just outside each upper arm...`）。
**子句级**（按 `,` `;` `:` 切）每个子句都是完整短语，
按「画面元素词表」筛（meat / glass / dashed / needle / bubble / floor / bed …），
既保住所有要画的东西，又砍掉解释性从句（`so that ... read as the muscle and water that were lost`）。

### 2.2 实现要点

```python
# 按子句切 → 评分 → 预算内尽量多装 → 按原顺序输出
sents = re.split(r"(?<=[,;])\s+", text)
keep  = {i: s for i, s in sorted(sents, key=score, reverse=True) if fits_budget}
return ", ".join(sents[i] for i in sorted(keep))
```

⚠️ 压缩器**必须返回截断后的文本**。写成 `keep.add(i)` + `join(paras[i] for i in keep)`
（取原段）→ 压缩完全失效，白改一场。

---

## 3. 哪些段必须**手写固定**（不许压缩）

压缩是「按预算砍」，而**风格骨架恰好排在模板靠后位置** → 被整段砍掉：

```
LINE CONTRAST    ✗ 被砍  ← 「粗重近黑墨线 5-8px」没了 → 线变细
COLOUR-RICH      ✗ 被砍  ← 「约一半格子真实彩色块」没了 → 色彩变淡
FOCAL HIERARCHY  ✗ 被砍
FACE FIRST       ✗ 被砍
```

⇒ 这四段 + `VOLUME` + `ENVIRONMENT & PROPS` 写成常量 `STYLE_ANCHORS`，
**固定在 style 段最前面**（`style_templates.py`）。
同理 `consistency` 三项、`composition_merged(n)` 也手写 ——
压缩器会优先砍**排在最后**的项。

### 3.1 composition 必须写死格位比例

3 格幕：上排两格**竖构图**，下排宽格**横构图**。
`Inside the wide bottom cell compose horizontally` 被压缩掉 →
宽格里的横向元素（肉+水+人物并排）被摆成竖的。

手写版要点：格位名（CELL 1/2/3）、宽格跨满宽度、
tall cell 竖 / wide cell 横、每格一个自足画面、主体占约 90% 格高。

---

## 4. 负向词会和目标元素打架

`templates/styles.json` 的 `negative_extra` 是**全局**的，对每幕生效。

⚠️ `negative_extra` 里出现 `a large round dial meter` 时，
要画**体重秤表盘**的那一格表盘被压掉。
⇒ **加任何负向词前，先确认本片没有那个元素要画**（仪表盘 / 白大褂 / 办公椅 / 植物…）。

⚠️ 模板里的 `No text anywhere. No letters, no words...`
**会压制中文气泡**。要画中文的片子必须改成：

```
Write text ONLY where a cell instruction explicitly asks for it,
rendering exactly those characters in Chinese and nothing else;
no other lettering, no captions, no labels, no numbers.
```

---

## 5. 排查顺序（改了 3 次没进展就别再改措辞）

1. **先量**：`check_prompt_budget.py` —— 超了就是超了，改措辞无用
2. **再查送达**：确认每格的 Subject 在 prompt 里的**字符位置** < 截断线
3. **再查骨架**：`LINE CONTRAST` / `COLOUR-RICH` / `compose horizontally` 等关键词
   **是否还在最终 prompt 里**（用脚本 grep，不要靠眼扫）
4. **再单格探针**：`scripts/probe_panel.py --scene N --panel K`
   （1/3 成本、1/3 时间，**只作诊断**，不作成片路线）
5. **最后才改措辞**

⚠️ 症状对照：

| 症状 | 大概率病因 |
|---|---|
| 前两格对、后几格完全自由发挥 | **超长被截断** |
| 模型自己编中文气泡 | 没收到「画什么」 |
| 画面细线淡彩、不是要的浓郁墨线 | **风格骨架被压缩砍掉** |
| 宽格里元素排成竖的 | `compose horizontally` 被砍 |
| 表盘/秤不出现 | 负向词把它压掉了 |


---

## 附：合规词表 = 单一真实来源（原 SKILL.md 正文，已下沉到本文件）

### C5. ⚠️ 提示词里绝对不能写否定句

万相会把 "NOT a character sheet"、"NOT multiple people" 这类否定描述
当成要画的内容。实测写了 "ONE character only. NOT a character sheet..."，
画面上直接出现竖排日文。

正确写法：**正向提示词只说「要什么」**，用
`Exactly ONE single X, the only subject in the image` 这种祈使句式；
强否定词全放 `negative_prompt`。
另外中文「一个人」会被理解成「人物设定表」（输出多个重复人物排成网格），
必须用英文 `Exactly ONE single person`，并把 `character sheet / grid layout`
写进负向提示词。

⚠️⚠️ **否定措辞会跨节废掉别的正向指令** —— 不只是「被当成要画的内容」，
而是**把另一条指令直接否掉**。实测：留白区写
`no drawing, no lines, no borders and no marks` → 正好否定了
「粗黑轮廓线」和「Clear cell boundaries」→ 渲染器墨迹占比从 6.67% 掉到
**3.39%**（人物变成断线飞白）。

⚠️ **两条铁律**：
1. 任何段落里都**不写**否定线条 / 否定画面的词
   （包括「留白区别画框」这类约束句 —— 约束句里出现否定词照样废指令）
2. 约束用**正面表述**（"the top 11% ... stay as blank paper"），
   强否定词只放 `negative_prompt`

A/B 迭代脚本：`scripts/ab_test_prompt.py`。

⚠️ **改完提示词必跑否定词体检**（不花额度，退出码非 0 = 别出图）：
```bash
python scripts/check_prompt_negatives.py $W/prompts.merged.txt
```
⚠️ **改任何提示词都要重跑** —— 否定词会让画质腰斩且**肉眼审原图看不出来**
（画面照样有内容、只是线条断了）。
