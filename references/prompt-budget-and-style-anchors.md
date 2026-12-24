# Prompt 长度预算 + 风格锚点固定（合并出图的工程细节）

> 背景：qwen-image-3.0-pro **最大 4.5k token 输入**。合并出图（一次画 3 格）的
> prompt 很容易超过这个上限，**服务端直接截断** —— 被截掉的那一格内容模型
> 完全收不到，于是自由发挥（自造场景、自造中文气泡）。这类故障看起来像
> "模型不听话"，实际是"指令没送到"。

---

## 1. 长度预算：安全线与实测

| 口径 | 值 |
|---|---|
| 模型硬上限 | 4.5k token（阿里云官方） |
| 中英混合换算 | ≈ 3 字符/token |
| 合并出图实测可用 | **≤ 11000 字符**（11012 字符实测未被截断，三格内容全对） |
| 保守起步值 | 8000 字符（内容多时不够用，但一定安全） |

检查器（**出图前必跑**）：

```bash
python scripts/check_prompt_budget.py --work $W --max-chars 11000
```

输出每幕 prompt 字符数；超上限直接 FAIL。**不要靠肉眼估**。

---

## 2. 预算怎么分配（合并 3 格 ≈ 11000 字符）

| 段 | 预算 | 说明 |
|---|---|---|
| style 段（`build_style_prompt`） | ~4500 | 风格锚点 + 构图说明 + 人物一致性 |
| head + layout（`build_merged_prompt`） | ~1200 | 规格头 + 网格说明 + 参考图声明 |
| 每格 Subject | ~700 | 主体 + 动作 + 环境首句 + 光影首句 |
| 每格 Treatment | ~5 字段 × 30 字符 | posture / relationship / environment / background / lighting |
| 每格 text_zh | 不压 | 中文气泡原文，**必须完整** |
| 每格 Do not include | ~40 | |

`shot` / `emotion_visual` / `mood` 三个 Treatment 字段信息密度低，预算紧张时先砍。

---

## 3. 压缩器的契约（写压缩器时必须满足）

1. **子句级切分**（按 `,` `;` 切），不是句级、更不是字符截断。
   字符截断会把 `DASHED RED OUTLINE` 这类画面词切成半句 → 模型收不到。
2. **绝不截断句子**：超长的子句再按 `,` `;` 拆；拆不动就整句保留并放弃它。
3. **关键词优先入选 + 按原顺序输出**：入选时按关键词打分，输出时保持原文顺序
   （先按分数排会让主句开头丢失，输出成 `so the arrow reads as ...`）。
4. **用压缩后的文本拼回去**。用原段拼回去 = 压缩完全失效（白改一场）。
5. **长 prompt 里优先放画面元素句**，解释句（`so that ... read as ...`）先砍。

---

## 4. 风格锚点：**必须手写固定**，不能靠压缩保留

压缩模板 prompt 时，靠后的段落会被整段砍掉。下面这些是"用户认可的那版风格"
的骨架，被砍掉就会漂成淡雅水彩（而不是粗黑墨线 + 浓郁平涂）：

| 锚点 | 丢了会怎样 |
|---|---|
| `LINE CONTRAST`（粗重近黑墨线） | 线条变细灰 |
| `COLOUR-RICH`（约一半格子真实彩色块） | 色彩变淡 |
| `FOCAL HIERARCHY` / `FACE FIRST` | 主体不突出、脸糊 |
| `VOLUME`（排线阴影规则） | 没有排线阴影 |
| `ENVIRONMENT & PROPS` | 背景空 |

**做法**：把这些写成一个**手写常量**（如 `style_templates.STYLE_ANCHORS`），
直接拼在 style 段**最前面**，不经过压缩器。

同一份 style 段里还有两个必须改的：

- `No text anywhere. No letters, no words...` → **会压制中文气泡**。
  改成：`Write text ONLY where a cell instruction explicitly asks for it,
  rendering exactly those characters in Chinese and nothing else; no other
  lettering, no captions, no labels, no numbers.`
- `colour appears only as small sparse accents` → 与"一半格子真实彩色块"**自相矛盾**。
  改成：`colour appears as clean flat washes over roughly half of the cell`。

---

## 5. 负向词会压掉画面里**真实存在**的东西

`negative_prompt` 是独立 API 字段（不占 token 预算），但它压得很狠：

| 负向词 | 实际压掉了什么 |
|---|---|
| `chinese characters` | **画面里的中文气泡** |
| `multiple characters, group of people, crowd, many people` | **画面里的三个人** |
| `real human hand` | 画面里的手 |
| `text, letters, words, numbers` | 所有要求写文字的格 |

**规则**：往负向词里加东西之前，先问"这一格会不会真的画出它"。
要保留的（气泡文字、多人场景）**必须从负向词里删掉**，
并用正向约束替代（style 段那句 `Write text ONLY where...`）。

反过来，负向词是压淡雅风的最省事杠杆（不花 token）：
`thin grey pencil lines, soft airbrushed shading, pastel watercolour,
smooth gradient shading, flat vector art, low saturation, delicate fine line art`。

---

## 6. 格内几何：竖格 vs 宽格

合并 3 格的版式是 **上排两个竖窄格 + 下方一个宽格**。

- 竖格：构图纵向展开，人物全身站姿合适。
- **宽格：画面内部必须横向铺开（16:9 方向）**。
  只在 layout 层写"格 3 是宽格"**不够** —— 模型会在宽格里画一个竖直居中的人
  + 两侧空墙，等于把竖构图塞进宽格。必须写进 Subject：
  `a WIDE HORIZONTAL scene laid out across the full width of the cell:
  <主体 A> on the LEFT ... <主体 B> on the RIGHT ... ,
  the whole picture spread left to right in a landscape composition
  rather than a tall narrow one`

---

## 7. 诊断工具（省额度）

```bash
# 单格探针：只出某一幕的某一格，成本约 1/3、时间约 1/3
python scripts/probe_panel.py --work $W --scene 1 --panel 3 --dry-run

# 整幕出图（成片路线）
python scripts/probe_scene.py --work $W --scene 1 --style wb-sketch-cream --panels 3 \
    --ref-image assets/reference/<白名单里的参考图> --no-send
```

**单格是诊断手段，不是成片路线** —— 每格单独出 = API 调用 3 倍，额度扛不住。
生产必须走"3 格合并成 1 幕提交"。
