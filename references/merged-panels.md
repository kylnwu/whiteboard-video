# 合并模式：一次提交画 N 格（省 token-plan 额度）

**何时看这份**：**合并模式是默认**，所以跑任何多画面任务都要看这份；
要改合并模式的提示词 / region 检测 / 负向词 / 安全区 / 边框时也看。
只有退回分开出图（`--no-merge-panels`）时才不需要。

**一句话结论**：qwen-image-3.0-pro **完全能按 triptych 网格落笔** —— 3 格零重叠、
region 全部落格、轮廓线清晰。之前的失败是**提示词写法问题**，不是模型能力上限。

⚠️ **合并模式是默认**（用 `--no-merge-panels` 退回分开出图）。

---

## 1. 为什么合并

token-plan 按**提交次数**计费，不是按张数。
N 张子图分 N 次提交 = N 份额度；合并成 1 次提交 = 1 份额度。

12 幕 × 3 格 = **36 次提交 → 12 次提交（省 2/3）**。

代价：每格像素变少（安全区内约 505×700 vs 铺满的 540×960）→ 细节偏细，
靠 §7 的质量块补回来。

---

## 2. 提示词模板（baoyu 范式）

⚠️ **完整示例见 SKILL.md §E6 的「合并后的实际 prompt」** —— 那里有完整的
`## Image Specifications` / `## Layout` / `## Content`（Cell 1/2/3）三段。
本文件不重复贴，避免两处不同步。

### ⚠️「画边框」：**别在 prompt 里写边框指令**

baoyu 的 `comic-strip` 布局明确写 **"Panel borders clearly defined"**，
`bento-grid` 写 **"Clear cell boundaries"** —— 它靠边框帮模型分格。
**用户也明确要「每部分有边框」**。

⚠️⚠️ 但**照抄进 prompt 是错的** —— 实测 v7：要求模型画边框，
它**根本不画**，而且画质从 6.30% 掉到 **5.59%**（边框指令稀释了
「粗黑轮廓线」和「环境细节」）。
✅ 边框由**脚本**画（`draw_cell_borders()`）→ 见 §10。

⚠️ prompt 里只留 `Clear cell boundaries, separated by narrow empty-paper gaps`。
⚠️⚠️ **绝对不要写** `no dark frames / no boxes / no heavy borders` 这类否定式措辞
—— 见 §8.2 的铁律，实测会让画质腰斩。

## 4. ⚠️ 3 个合并模式专属 bug

这三个**只在多格路径触发**（分开模式的 prompt 不是 `##` 开头、颜色也不走这里），
所以分开模式永远碰不到 —— 改合并模式时必须自己想到。

### 4.1 batch 解析把 prompt 当注释丢掉

**症状**：`[err] batch 文件没有有效条目`（文件明明有内容、格式也对）。

**根因**：`_batch_items()` 用 `line.startswith("#")` 判注释行 →
合并 prompt 第一行是 `## Image Specifications` → **整条 prompt 被跳过**。

**修法**：注释判定必须是「整行都是 #」：
```python
if line.startswith("#") and not line.startswith("##"):
    continue
```

### 4.2 hex 颜色按十进制解析

**症状**：`ValueError: invalid literal for int() with base 10: 'D7'`。

**根因**：`int(h[4:6])` 对 `#F5EBD7` 的 B 分量 `"D7"` 必炸（十进制解析）。

**修法**：16 进制 + 长度校验：
```python
h = paper_hex.strip().lstrip("#")
if len(h) != 6:
    raise ValueError(f"paper_hex 必须是 6 位 hex（RRGGBB），收到: {paper_hex!r}")
target = np.array([int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)], dtype=np.uint8)
```

## 5. 跑法

### 5.1 先离线体检（不花钱）

```bash
# ⚠️ 参数是 **prompts.source.json**（结构化槽位），不是 prompts.panels.txt
python scripts/check_merge_panels.py $W/prompts.source.json --n 3
```

体检内容：prompt 合并 + baoyu 式分节结构 + 分层 + 公共描述提取 +
batch spec 单行 + 字段数 + region 定位（合成图）。

⚠️ **体检必须在出图前跑** —— prompt 拼错、spec 被拆断这类问题离线就能发现，
别拿额度试错。

### 7.3 质量块（`MERGED_QUALITY_EXTRA`）—— 现行版本

✅ **现行版本已改为 COLOUR-RICH**（2026-12-02 定稿）：约 HALF 画面带真实色彩，
暖陶土橙/鼠尾草绿/灰蓝/砖红/暖奶油色板，**每格均衡**。
⚠️ 旧的「稀疏淡雅」调参法（v1~v6 六轮迭代）已作废 —— 
模板里的 `few lines and lots of white space` 已删除。
现行完整内容见 `assets/reference/style-ref-wb-sketch-cream-colour-rich.prompt.txt`。

## 8. 平台 UI 安全区（合并模式）

**为什么要**：竖版短视频播放时平台叠一层 UI，遮住画面上下。

| 区域 | 遮挡物 | 预留 |
|---|---|---|
| 顶部 | 状态栏 + 关注/推荐切换 + 搜索 | **220px**（11.5%）|
| 底部 | 账号名 / 文案 / 话题 / 音乐条 / 按钮组 | **288px**（15%）|

⚠️ 底部取 **15%**（用户拍板），不是四平台并集的 24%（461px）——
后者太保守，画面会被压小。顶部 220px 是状态栏硬遮挡，不能压。

⚠️ **拼贴模式的老常量有问题**：`compose_scene.TOP_MARGIN=323 /
BOTTOM_MARGIN=173` → 底部只有 173px，**比平台遮挡少 115px**，
分开模式拼贴的成片底部会被压。
✅ **2026-11-07 已统一**：`compose_scene` 现在从 `merged_regions`
导入 `SAFE_TOP=220 / SAFE_BOTTOM=288`（防两处漂移），
再 + `_ANNOTATE_PAD=23` → 实际留白 顶 243 / 底 311，
内容区 1366。两种模式同一套安全区。

⚠️ **拼贴模式的边框也是默认关闭**（`compose_scene.compose(border_gray=None)`），
和合并模式一致；`--border-gray N` 才画。

## 9. 合并模式现状

| 项 | 状态 |
|---|---|
| 1 次提交画 3 格，region 全部落格 | ✅ 已实测 |
| 画质（线条/阴影/色彩/背景）| ✅ 已达标（v6，墨迹 7.69%）|
| 平台安全区 | ✅ 已实现（顶 220 / 底 288，**拼贴模式也已统一**）|
| 边框 | ⚠️ **默认关闭**（用户拍板：无边框更协调）；`--cell-borders` 开启 |
| 切默认 | ✅ **已切**（用 `--no-merge-panels` 退回）|
| 公共描述提取失败的分支 | ❌ **未出图验过**（剩这一条）|

⚠️ **还没验的那条分支**：某一幕第 3 格主体本来就是另一个人 →
此时不写 "the SAME character"（§3 的合并规则 2）。

⚠️ **彩色风格（line_art=false）+ 合并模式**：出图已实测通过
（`wb-watercolor-warm` 墨迹 9.68%），但**完整渲染还没跑过** ——
大块平涂色区会走「墨迹=色块」链路，成片观感待验（见 SKILL.md 附录）。

---

## 10. 格子边框（脚本画，不是 prompt）—— ⚠️ 默认**关闭**

⚠️ **用户拍板（2026-11-07）：边框默认关闭，不做检测分支。**
原话：「没有边框已经很好了，不需要在边框这个问题上再浪费时间了」
「不用设计检测分支了，不靠谱」

理由：
1. 按**固定格子**画框 → 模型画的内容**穿出框线**（素描版：女人的椅子、门都越过）→ 不协调
2. 模型自发画的框**随机性大**（v3 画了 / v6 没画 / v7 没画 / wc 画了），
   还会和脚本框**叠成双框** → 检测方案不可靠，已删除 `has_model_borders()`

| 做法 | 结果 |
|---|---|
| v3：不管它，模型自发画 | 有边框，但**不可靠** |
| v7：prompt 明确要求 | **模型还是不画** ❌ 画质 6.30% → **5.59%** |
| ✅ 脚本按**内容 bbox** 画 | 好（贴着画走不穿框），三框大小不一 |
| ❌ 脚本按**固定格子**画 | 内容穿框，不协调 |

⚠️ 开启（`--cell-borders`）时只做一件事：按**每格内容 bbox** 画浅灰细框，
`padding=10`（墨迹 bbox 不含淡色晕染，不外扩会切掉边缘浅色）。
⚠️ **模型自发的框不要动** —— 它和模型自己的画贴合，反而好看。

### 10.2 region 检测要内缩

框线在格子边界上 → `ink_bbox_in` 会把框线当墨迹 → bbox 变成整格。
→ `detect_regions(borders=True)` 检测时**内缩 5px**。

```python
detect_regions(img, n, borders=True)   # 默认 True
```

### 10.3 边框颜色是取舍

⚠️ **默认不画边框**（两种模式都是）。要开就 `--cell-borders`，
深浅用 `--border-gray N` 调。

| 灰度 | 原图 | 渲染成片 |
|---|---|---|
| 170（默认）| 清晰可见 | **有漫画格框线**（会被当墨迹）|
| 225+ | 几乎看不见 | 完全不干扰 |

CLI：`--cell-borders` 开启 + `--border-gray N` 调深浅（**默认都不画**）。

---

## 11. ⚠️「画面画得空」的判据 = 笔画数，不是墨迹占比

### 11.1 为什么占比量不出来

占比 = 墨迹面积 ÷ 全图，**分母含大片留白**。所以：

- 线条细、但铺满整幅画面 → 占比**低**
- 只有几条粗线、大片空白 → 占比**高**

实测：同一批图里**占比最高的那幕（17.25%）视觉上恰恰最空**。
而成片观感取决于**笔触条数**（每条线变成一笔）→ **必须量连通块数**。

### 11.2 实测标定（12 幕）

| 类别 | 笔画数（连通块数）|
|---|---|
| 视觉偏空的幕 | **930 ~ 1206** |
| 分界线 | **1250 ~ 2000** |
| 达标的幕 | **2065 ~ 6503** |
| **闸门阈值** | **1500** |

⚠️ 分界线很干净 —— 比「占比」这个指标好用得多。

### 11.3 出图随机性很大，必须体检 + 重出择优

同一份 prompt、同一套模板，重出的笔画数能差好几倍：

| 幕 | 首出 | 重出 |
|---|---|---|
| 幕4 | 1206 | **13345** |
| 幕10 | 1035 | **8966** |
| 幕9 | 930 | **5878** |
| 幕6 | 1192 | **5191** |
| 幕7 | 1038 | **4400** |
| 幕8 | 1113 | **3741** |

⚠️ **首出偏空不是「prompt 写错了」** —— 是模型随机性。
✅ 重出一次通常就全部达标（每幕一次提交）。

⚠️ **别为重出几幕而整条重出**：`wb.py images` 只能全量重出
→ 浪费额度 + 好幕被随机结果覆盖。
✅ 用 `scripts/redo_scenes.py --scenes ...` 只重指定幕（它会自动重算 elements.json）。


---

## 附：合规词表 = 单一真实来源（原 SKILL.md 正文，已下沉到本文件）

### E6.8 ✅ 平台 UI 安全区（合并模式）

**为什么**：竖版短视频播放时平台会叠一层 UI，遮住画面上下：

| 区域 | 遮挡物 | 预留 |
|---|---|---|
| 顶部 | 状态栏 + 「关注/推荐」切换 + 搜索入口 | **220px**（11.5%）|
| 底部 | 账号名 / 文案 / 话题 / 音乐条 / 按钮组 | **288px**（15%）|

⚠️ **底部按用户拍板取 15%（288px）**，不是四平台并集的 24%（461px）——
24% 是单发抖音用不着的极端保守值，画面会被压得太小。
⚠️ 顶部 220px 是硬遮挡（状态栏），不能压。

⚠️ **拼贴模式已统一到同一套安全区**：`compose_scene` 现在从
`merged_regions` 导入 `SAFE_TOP=220 / SAFE_BOTTOM=288`（防两处漂移），
再 + `_ANNOTATE_PAD=23` → 实际留白 顶 243 / 底 311。
**两处实现**（缺一不可）：

1. **prompt 约束**（`gen_prompts.build_merged_prompt` 的 Layout 节）：
   - 位置用**比例**表达（模型对比例比对像素敏感）：
     `draw all 3 cells within the central 73% band of the canvas.
     The top 11% and the bottom 15% stay as blank paper.`
   - 格子尺寸按安全区重算（`style_templates.composition_merged`）：
     上排两格竖 505×700，下排一格横 1040×682
2. **后处理兜底**（`merged_regions.fit_to_safe_zone`）：
   - 用**墨迹 bbox 实测**内容范围 → 等比缩放 + 居中到安全区
   - ⚠️ **只缩不放**（已在安全区内时不动）→ 不白白丢像素
   - 实测 v4：模型画的 bbox 是 y 375~1641（底部超 101px）→
     兜底只平移不缩放（scale=1.0）→ 最终 y 246~1512 ✓ **零像素损失**

⚠️ **格子定义要换**：`merged_regions.merged_grid_cells()`（按安全区）
≠ 旧的 `grid_cells()`（铺满画布）。`detect_regions(safe=True)` 默认用新的。

**出图后跑安全区体检**（不花额度）：
```bash
python scripts/check_safe_zone.py $W --cells 3
```
查 5 件事：内容 bbox 越过安全区上下 / 某格是空的 / region 中心跑出自己格子 /
内容墨迹占比过低 / 格子框没画。

⚠️ **内容越界肉眼看原图看不出来** —— 图本身是完整的，
只有发到手机上被平台 UI 压住才发现。所以必须靠脚本量。

⚠️ 合并模式跑 `check_ink_render.py` 要加 `--ignore-cell-borders`：
脚本画的格子框（1040px 宽）会被贯穿线判定**误报**成「画面被划一刀」。

#### ⚠️⚠️ 坑：安全区措辞不能带 "no lines / no borders"

实测 v4（我第一次写安全区约束）**画质腰斩**：

| 版本 | 安全区措辞 | 渲染器墨迹占比 |
|---|---|---|
| v3 | 无安全区约束 | 6.67% |
| **v4** | `"leave the top 11% and the bottom 19% ... with **no drawing, no lines, no borders and no marks**"` | **3.39%** ❌ |
| v5 | `"draw all 3 cells within the central 73% band. The top 11% and the bottom 15% stay as blank paper."` | 5.49% ✅ |

⚠️ **根因**：`no lines` / `no borders` **直接否定了**两条关键指令 ——
「粗黑轮廓线」(LINE CONTRAST) 和「Clear cell boundaries」——
模型收到矛盾指令 → 整体弱化线条 → 人物变成断线飞白。

⚠️ **两条铁律**：
1. **留白区只用正面表述**（"stays as blank paper"），
   **禁止** "no lines / no borders / no drawing / no marks"
2. **安全区约束只说一次**（merged prompt 的 Layout 节）——
   在 `composition_merged` 里重复会稀释其他指令

⚠️ 质量块里同理：**禁止**在别的段落出现否定线条的词。

#### ⚠️ 格子边框：由**脚本**画，不要让 prompt 画

用户要「每部分有边框」（漫画分格感）。实测：

| 做法 | 结果 |
|---|---|
| v3：不管它，模型自发画 | 有边框，但**不可靠**（v6/v7 都没画）|
| v7：prompt 明确要求 "each cell is enclosed by a thin light-grey rectangular border" | **模型还是不画** ❌ 且画质从 6.30% 掉到 **5.59%**（指令稀释）|
| ✅ **脚本画**（`merged_regions.draw_cell_borders`）| **100% 可靠** + 不占 prompt 预算 + 不稀释画质 |

⚠️ **顺序不能错**：`出图 → fit_to_safe_zone（缩放居中）→ draw_cell_borders（画框）→ detect_regions`。
画框必须在安全区修正**之后** —— 否则缩放后框和内容错位。

⚠️ **画框会污染 region 检测**：框线正好在格子边界上，
`ink_bbox_in` 会把框线当墨迹 → bbox 变成整格 → region 失去意义。
→ `detect_regions(borders=True)` 检测时**内缩 5px** 排除框线。

#### ⚠️ 边框默认**关闭**（2026-11-07 用户拍板）

用户反馈：「边框和画的边缘不一致，不协调」。
实测确认：按**固定格子**画框时，模型画的内容会穿出框线
（素描版：女人的椅子、门都越过框线）→ 看着别扭。

✅ **边框默认关闭**，`--cell-borders` 开启。

⚠️⚠️ **用户拍板：不做「检测模型自发框」的分支**（2026-11-07）。
理由：模型自发框**随机性大**（实测 v3 画了 / v6 没画 / v7 没画 / wc 画了，
同一套 prompt），而且会和脚本框**叠成双框** → 不可靠。
→ 曾实现的 `has_model_borders()` 已**删除**，别再加回来。

⚠️ 开启时只做一件事：按**每格内容 bbox** 画浅灰细框（`padding=10`，
墨迹 bbox 不含淡色晕染，不外扩会把边缘浅色切在框外）。
⚠️ 代价：三个框大小不一（每格内容量不同）。

⚠️ **模型自发的框（画布自带）不要去动它** —— 它和模型自己的画贴合，
反而好看。真出现双框时，是**脚本框**该退让（默认关闭就解决了）。

⚠️ **边框颜色是取舍**（仅在 `--cell-borders` 开启时生效）：
- 灰度 170 → 原图可见分格，**渲染器也会把它当墨迹**（成片有漫画格框线）
- 调到 **225 以上** → 原图几乎看不见，渲染时**完全不干扰**
- `--border-gray N` 可调

⚠️ **最终成片是「一只手拿笔把画逐笔画出来」**（用户明确要求）——
这是白板手绘风格的**核心**，任何改动都不能破坏它。
⚠️ 边框（默认关闭）开的话，框线在成片里会变成**笔触画的框**。

### E6.11 ⚠️ 合并模式实战踩坑（2026-11-17，12 幕实战）

#### ① 出图**随机性极大** —— 同一份 prompt 重出的墨迹占比能差 5 倍

（实测 12 幕：首出 2.08~2.44% → 重出 9.17~11.56%）
⇒ **必须体检 + 重出择优**，不能盲信一次出图的结果。

#### ② ⚠️⚠️ 合并模式的底色**不能**只看 `--style-template`

`stage_images` 的合并分支原来写的是：

```python
paper = "#F5EBD7"
if getattr(args, "style_template", None):   # ← 自动选型时这里是 None！
    paper = get_template(args.style_template).get("background", paper)
```

⚠️ **自动选型时命令行没这个参数** → 底色回退成米黄 `#F5EBD7`，
而渲染阶段用的是 `style.selected.json` 里的 `canvas`（淡绿 `#F0F5EC`）
→ **成片底色跳色**（一半米黄一半淡绿）。
✅ 修法：底色直接取 `resolve_style()` 已经拿到的 `tpl`：

```python
paper = tpl.get("background") or tpl.get("canvas") or "#F5EBD7"
```

⚠️ **手动重出某几幕时更要注意**：重出脚本自己归一化，
底色必须跟 `style.selected.json` 的 `background` 一致，
否则新旧图底色不一致。

#### ③ ⚠️ `prompts.source.json` 必须写 `"_schema": 2`

漏了会静默走 **v1 校验**（要 `composition` 字段），
报「panel1 缺 composition」36 条 —— 但你根本没缺，是走错校验器了。

#### ④ `platform.source.json` 用**中文平台键**

```json
{"titles": ["…3 个候选…"],
 "platforms": {"抖音": {...}, "视频号": {...}, "小红书": {...}, "朋友圈": {...}}}
```

⚠️ 用英文键（`douyin`/`shipinhao`）→ 报「缺「抖音」的内容」。
⚠️ 朋友圈简介硬约束：**≤6 行 × ≤18 字/行**（超了直接报错）。

#### ⑤ `wb.py plan` 的 mode 是 `agent`，不是 `target`

agent 写 `scenes.source.json` 后，plan 阶段 mode 落成 `agent`，
后续阶段会「沿用 plan 阶段的分幕模式」→ **命令行再给 `--target-scenes`
会被忽略**（这是好事：防止幕数漂移）。
