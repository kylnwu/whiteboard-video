# 参考图与风格锚点（agent 必读）

## 0. 这份文件解决什么问题

用户（用户）认可的**唯一风格基准**。
以后生成这个风格的图片，**先看参考图 + 读这份记录**，再动手。

| 项 | 值 |
|---|---|
| **参考图** | `assets/reference/style-ref-wb-sketch-cream-colour-rich.png` |
| **对应提示词** | `assets/reference/style-ref-wb-sketch-cream-colour-rich.prompt.txt`（12611 字符，全文） |
| **风格模板 id** | `wb-sketch-cream`（`templates/styles.json`） |
| **出图模型** | `qwen-image-3.0-pro`（走 token-plan 网关 multimodal-generation 端点） |
| **画布** | 9:16（1080×1920） |

---

## 1. 参考图怎么用（已实测跑通）

### 1.1 API 机制（踩过的坑都在这）

多模态端点支持带参考图出图，**格式必须是**：

```json
{"input": {"messages": [{"role": "user", "content": [
    {"image": "data:image/png;base64,<...>"},
    {"text": "<提示词>"}
]}]}}
```

⚠️ **三个必须记对的点**：

1. **字段名是 `image`，不是 `image_url`**
   用 `image_url` → API 报 `Either 'text' or 'image' must be provided, but not both.`
2. **`image` 和 `text` 必须拆成两个 content 项**
   放进同一个 `{"text":..., "image":...}` → 同样报上面那个错
3. **参考图放前面**（先给图，再给指令）

⚠️ **排查技巧**：用**非法 size**（如 `1024*WRONG`）探参数校验，
不消耗出图额度就能区分「结构非法」和「只是 size 写错」。
返回 `Expected format: '<width>*<height>'` = 结构 OK，只是 size 错。

### 1.2 命令行用法

```bash
python scripts/gen_image.py \
    --batch /path/batch.txt \
    --outdir /path/out \
    --style-template wb-sketch-cream \
    --ref-image assets/reference/style-ref-wb-sketch-cream-colour-rich.png
```

代码位置：
- `gen_image._build_content(prompt, ref_image)` —— 构造 content
- `gen_image._request_image(..., ref_image=)` —— 塞进 payload
- `gen_image.generate_one(..., ref_image=)` —— 透传
- `gen_image.main()` 的 `--ref-image` CLI 参数

### 1.3 参考图确实有效（实测）

用参考图生成「一个红苹果」，产出继承了：
米黄纸底、彩色铅笔排线笔触、深色轮廓 + 投影排线、暖调红棕配色。

---

## 2. 质量关键点（用户认可的真正原因）

⚠️ **不是"提示词写得好"这么简单 —— 是三样东西叠加**：
**参考图锚定 + COLOUR-RICH 指令 + 写实人物约束**。

### 2.1 画面感：COLOUR-RICH（这是最关键的一条）

用户反馈：「v3 的色彩填充的饱和度都比较好，最后给的 v1 也是很好的，
就是色彩不像 v3 那么多样丰富」。

**实测数据（成片/源图都可量）**：

| 指标 | v3（认可·色彩好） | 旧第2幕（色彩不足） | **定稿版** |
|---|---|---|---|
| 彩色像素占比 | 49.1% | 20.6% | **53.2%** |
| 饱和中位 | 68 | 51 | **69** |
| 高饱和(>120)占比 | 21.4% | 14.9% | 17.7% |
| 色相桶数（30°/桶，越少越和谐） | 4/12 | 5/12 | **3/12** |
| 墨迹占比 | 21.11% | 19.33% | **15.46%** |
| 细线占比(<2.5px) | 44.6% | 39.2% | **37.2%** |

**⇒ 目标值：彩色占比 45~55%、饱和中位 65~72、色相桶 ≤4。**

⚠️ **上色面积是第一杠杆**，不是饱和度。
「加饱和度」只会让少量点缀变扎眼；「上色面积翻倍」才是画面感。

⚠️ **「每格均衡」比「整体丰富」更重要**：
旧第2幕左上格只有 15.8%、右上 43.3% —— 用户看到的就是「不统一、不稳定」。
定稿版 50% / 80% / 72%，虽然也有差，但每格都在**半色以上**。

### 2.2 人物：写实，不是卡通

**两次翻车记录**：

| 版本 | 约束 | 结果 |
|---|---|---|
| 原始 | `simplified silhouettes with no facial features` | 人脸全空 ❌ |
| 试错 | `simple cartoon figures ... two eyes (dots or short strokes)` | **太卡通**（点眼睛圆脸）❌ 用户明确否 |
| **定稿** | `lifelike human faces ... eyes with lids and visible pupils, eyebrows, a nose with a bridge and nostrils, and a mouth with a lip line` | 真人比例 + 真实五官 ✅ |

⚠️ **去掉「不画脸」之后，下一步不是「加卡通脸」，是「加真人脸」。**
中间那步纯属浪费一轮生图额度。

⚠️ **禁的应该是「照片级」，不是「脸」**：
`no photorealistic skin texture, no rendered 3D shading on the face, no chibi or anime proportions`

### 2.3 线条：粗黑连续，但**别过度**

**关键事实：成片线宽恒为 3.82px**（渲染器统一），源图线宽不影响成片。
⇒ **源图的「加粗轮廓」指令对成片无效**。

真正要调的是**墨迹密度**：定稿版 15.46%（v3 是 21.11%）——
墨太多会糊成一团，反而丢画面感。

⚠️ **「填满细节」过头 = 反向翻车**（实测）：
下「每处都要有影调、纹理、排线」的指令 → 墨迹 21~23%、笔画 669~949、
**线宽反而从 3.82 掉到 2.34px**（排线把轮廓挤成细丝）、细线占比 43~53%。
**正解是「少而准」**：轮廓主导 + 排线只做轻微暗示 + 色块每格等量。

### 2.4 变格数：链路上每一层都要传 n（⚠️ 最隐蔽）

`composition_merged(n)` 的 n=1/n=2 文案必须对：
- n=1：**不能提 grid / cell boundaries / mini-scenes / tall cells**
  （否则和「Draw no frame, no border, no grid」矛盾 → 模型画出 3 格网格）
- n=2：必须是**上下堆叠全宽**（不是「上+下一高一矮」）

⚠️ 变格数是「**按 n 分叉**」的逻辑，**每一层都要传 n**：
内容层分叉了、风格层没分叉 = 前半段白做。已改 6 处（见 SKILL.md §2.13.0 + 铁律 5）。

---

## 3. 记录方法论（比这份 prompt 本身更重要）

### 3.1 基准要跟「成片」比，不是跟「源图」比

渲染器把源图的墨**重绘成笔触**，源图天然比成片「墨多、线细」。
两者**不是一个量纲**。拿成片数值卡源图必然误杀。

### 3.2 像素统计量不出「像不像」

墨迹占比/笔画数/对比度/轮廓完整度**全都能让不合格的图拿高分**。
实测：我的图四项全平或优于认可成片，人眼全判不合格。

**像素指标只能当硬红线（挡废图）**，最终判定必须 1:1 人眼复核。

### 3.3 L3 必须裁 1:1 原图看，且裁对位置

⚠️ **实证（2026-12-02）**：缩略图上判定「医生手指畸形」，
裁 1:1 特写后 —— **手完全正确**（5 指齐全、解剖合理、有指甲和皮肤褶皱）。
**差点把好图判成废图，还差点因此改 prompt 走偏。**

⚠️ **裁切位置也要对**：第一刀裁到白大褂（根本无从判断手），
要按主体位置裁到**手本身**才有效。

### 3.4 定位参照系用「底色反推」，一分钟出结果

已发布成片的**画布底色** = 风格模板的 `background`。

| 底色 | 风格模板 | line_art | 画法 |
|---|---|---|---|
| `#F5EBD7` | `wb-sketch-cream` | true | 墨线 + 彩色铅笔 |
| `#F0E5EC` / `#E8F0E8` | `wb-nature-organic` | false | 扁平色块 + 留白 |
| `#F0E0D0` / `#F0E8D0` | `wb-screen-print` / `wb-watercolor-warm` | false | 暖砂色块 |
| `#F5F6D3` | `wb-watercolor-warm` | false | 暖米色块 |

⚠️ **在错的风格类型里把 prompt 调到极致 = 整轮白干**。
（本项目踩过：选了 4 条认可成片都不是的风格，改 6 处 prompt、出 7 个变体，全废。）

---

## 4. 出图前自检清单

- [ ] **先跑 L0 定位参照系**：`check_image_quality.py --work $W --tone`
      → 底色对不上就**换模板**，不要改 prompt
- [ ] 参考图路径存在，且 `--ref-image` 传了
- [ ] 风格模板 = `wb-sketch-cream`
- [ ] `COLOUR-RICH` + `roughly half of every cell` + `COLOUR BALANCE` 三条都在 prompt 里
- [ ] 人物约束是 **real human faces**（不是 cartoon，不是 no facial features）
- [ ] 墨迹占比目标 12~18%（>20% 偏糊，<10% 偏空）
- [ ] 彩色占比目标 45~55%
- [ ] 变格数：prompt 里的格数描述 = 实际格数
- [ ] **先出 1 张验证再批量**（12 张 = 12 次额度）
- [ ] 1:1 复核后再报「合格」

### 4.1 一条成片的完整闸门顺序（照做，跳一步烧一轮额度）

| 阶段 | 动作 | 判据 | 不做的后果 |
|---|---|---|---|
| 出图前 | L0 定位参照系 | 底色 → 模板对得上 | 在错的风格里调 prompt = 整轮白干 |
| 出图前 | 渲染前体检 | 每幕字/秒在 3~8 | 对齐错，渲完才发现 = 白跑 36 分钟 |
| 出图 | 先验 1 张 | 人眼过 | 12 张全跑 = 12 次额度赌运气 |
| 出图后 | L1 硬红线 | 上色面积 ≥40%、色相桶 ≤6/12 | 色彩不足 / 色相过散 |
| 出图后 | **L3 人眼** | 裁 1:1 原图逐格看 | 像素全过但人眼全不合格 |
| 渲染 | 生产参数 | `--cap-long-edge 1920 --hand-height 300` | 画布砍半、画笔手抢戏 |
| 渲染后 | 逐段裁剪 | 按 `alignment.json` 逐段 `-t` | 每段多留 500ms，累计差 6 秒 |
| 交付 | 混音总长 | 与原音频差 < 0.2s | 音画越走越偏 |


---

## 5. 渲染阶段的两个时长坑（2026-12-02 踩过）

### 5.1 单格时长 = 幕总时长 / 格数（**别搞反**）

⚠️ **实测翻车**：我拿旧 annotation 的 `elements[0].reveal.durationMs`（= 单格时长 4287ms）
当成了**幕总时长**，再除以格数 → 每格只有 1429ms →
**渲染出来每段只有 7.0 秒，而音频要求幕1 是 13.7 秒、幕3 是 18.1 秒**，
**动画比配音短一半**。

**正解**：
```python
total_ms = int(alignment[f"scene-{i:02d}"]["durationSec"] * 1000)  # 幕总时长
per     = total_ms // n_cells                                     # 单格时长
# 每格 startMs = (j-1) * per
# annotation["sceneDurationMs"] = total_ms
```
⚠️ **校验**：各幕 `durationSec` 之和必须 ≈ 原音频总长（171.0s）。
差太多 = 时长算错了。

### 5.2 渲染后必须核对每段时长

```bash
for f in /path/scene-*.mp4; do
  printf '%s ' $(basename $f .mp4)
  ffprobe -v error -show_entries format=duration -of csv=p=0 $f
done
```
逐段对比 `alignment.json` 的 `durationSec`，**每段误差 < 0.1s** 才算对齐。


---

## 6. 画布尺寸与画笔手（2026-12-02 踩过，最容易忽略）

### 6.1 `--cap-long-edge` —— 直调渲染器时必须传 1920

渲染器第 83 行 `self.out_w, self.out_h = w, h`（用源图尺寸），
外层 `vendor/render/render_stream_whiteboard.py` 的 `--cap-long-edge`
**默认值是 `None`（不裁剪）**。

⚠️ **`wb.py render` 的默认已经是 1920**（`wb.py:1550`），
所以走主入口不用管。但**直调 `scripts/render_wb.py` 时如果不传**，
就会落到 vendor 的默认行为 ⇒ 竖版 1080×1920 被缩成 608×1080，
画笔手看着大一倍（用户认可的成片全是 1080×1920）。

⇒ **直调时显式传 `--cap-long-edge 1920`**（= 不缩放）。

### 6.2 画笔手大小要按**占画布高的比例**比，不是按像素比

同样 300px 的手：
- 在 1920 高的画布上 = **15.6%**（认可成片区间 9.2%~20.7% ✅）
- 在 1080 高的画布上 = **27.8%**（明显抢戏 ❌）

⚠️ **所以先定画布尺寸，再定手高**。顺序反了会一直觉得"手太大"。

### 6.3 量基准要跟「认可成片」比

```python
# 肤色检测量手高（画笔手素材是肤色 + 高饱和）
hsv = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)
skin = ((hsv[:,:,0]>=8)&(hsv[:,:,0]<=28)&(hsv[:,:,1]>60)&(hsv[:,:,2]>150)).astype(np.uint8)
skin = cv2.morphologyEx(skin, cv2.MORPH_OPEN, np.ones((5,5), np.uint8))
n,lab,st,_ = cv2.connectedComponentsWithStats(skin, 8)
big = [i for i in range(1,n) if st[i, cv2.CC_STAT_AREA] > 1200]
mx = max(st[i, cv2.CC_STAT_HEIGHT] for i in big)
print(f"手高 {mx}px = 画布高 {100*mx/h:.1f}%")
```

⚠️ **有些成片根本没有画笔手**（`做直销必过的` 检出 0 个肤色块）——
那种是用 `--bare-tip` 或没传手素材。**不是所有成片都有手。**


---

## 附：合规词表 = 单一真实来源（原 SKILL.md 正文，已下沉到本文件）

### C2. 风格模板库（11 套）

⚠️ **默认行为**：
- **合并模式是默认**（用 `--no-merge-panels` 退回分开出图 + 拼贴）
- `--panels` 默认 **3**
- 两种模式用**同一套平台安全区**（顶 220 / 底 288），
  拼贴模式不再用旧的顶 323 / 底 173
- **格子边框两种模式都默认关闭**（用户拍板：无边框更协调）
  → `--cell-borders` 开启、`--border-gray N` 调深浅

模板库 `templates/styles.json`，字段：
`id / name / fit / moods / moods_strong / style / palette / rendering /
background / canvas / ink / prompt / negative_extra / line_weight / line_art`
（`line_art` **必填**）。

| id | 名称 | 底色 | 适合 |
|---|---|---|---|
| wb-sketch-cream | 米黄手绘 | #F5EBD7 | 通用/方法论/干货 |
| wb-ink-notes | 墨水笔记 | #FFFFFF | 认知/锐评/误区 |
| wb-vector-flat | 扁平矢量 | #EFF6FF | 商业/变现/增长 |
| wb-watercolor-warm | 水彩温暖 | #F5E6D3 | 个人故事/情感 |
| wb-notion-minimal | 极简手绘 | #FAFAFA | 工具/SaaS/效率 |
| wb-retro-pixel | 像素复古 | #F5F0E6 | 趣味/怀旧/轻松 |
| wb-screen-print | 丝网海报 | #F5E6D0 | 观点/态度/争议 |
| wb-blueprint-tech | 蓝图技术 | #F8F9FA | 技术/AI/系统 |
| wb-nature-organic | 自然有机 | #F0F5EC | 健康/营养/生态 |
| wb-fantasy-story | 动画绘本 | #FFF8E7 | 故事/寓言/想象 |
| xhs-sticker-cream | 小红书贴纸卡片 | #FDFAF1 | 封面卡片/科普卡片（**只服务 §E6.14 封面路线**，不进白板墨迹渲染器）|

⚠️ **默认是 `wb-sketch-cream`，但不是每条文案都该用它** ——
用户明确要求「根据文案特点匹配风格」。自动选型**本来就在跑**
（`work/style.selected.json` = 选型结果 + 理由）。

⚠️⚠️⚠️ **选风格前，先确认「用户认可的成片用的是哪套画法」** ——
底色反推，一分钟出结果：
```bash
python scripts/check_image_quality.py --work $W --tone
```
抽 `work/outputs/*/*.mp4` 的**末帧** → 取众数像素的 hex → 反查模板 `background`。
底色对上还要再比**画法**（满页排线 vs 扁平色块+大面积留白）。

⚠️ **实测踩过最贵的一次**：4 条已发布成片全是 `line_art=false` 彩色风格，
而我从头到尾用 `wb-sketch-cream`（`line_art=true`）—— **底色跟认可成片全都不一样**。
于是在错的风格类型里改 prompt、出 7 个变体，每一张都烧真实额度。
⚠️ **别用手上的画风去猜标杆** —— 正确参照 = **用户自己发布过的东西**。
⚠️ **选风格类型比调 prompt 重要一个数量级。**
详见 §E6.11e 铁律 1 + `references/style-anchor-reference.md`。

⚠️ **彩色风格（line_art=false）在合并模式下已实测通过**（水彩/扁平色块），
但**大块平涂色区**走的是「墨迹=色块」那条链路 → 成片里可能是实心色块，**观感未验**。
→ 换风格出图后**必须**跑墨迹体检（§C3b）。


**选型规则**（`style_templates.auto_select_style`）：
1. **参选门槛**：只有命中 ≥1 个 `moods_strong`（强特征词）的模板才有参选资格
2. 主分 = 强特征命中数 ×3 + 普通词命中数 ×0.5
3. 全场没人命中 strong → 兜底 `wb-sketch-cream`
4. 优先级：`--style-template` > `work/style.selected.json` > 自动选

⚠️ **普通词（moods）只在「参选者之间」排序用**，不能决定谁参选 ——
600 字文案里「成长/朋友/客户」能命中好几套，数量没有区分度。
⚠️ **strong 词的标准：出现即代表该情绪**，不能是「随口提一句」的词。
泛词（收入/市场/客户/效率/朋友/家人/温暖/轻松/身体/说白了/机制/本质）
必须降级到 moods —— 长文案里必然出现的词不能当 strong。
虚词（自己/我们/这个）全部不计入。

**踩过的坑（都是实测出来的，别改回去）**：
| 坑 | 现象 | 修法 |
|---|---|---|
| 计数逻辑是坏的 | 内层 `if fit in words and ...: continue` 永远不成立，所有模板同分 | 重写成按模板自己的词打分 |
| 共有词决定选型 | 观点文里的「系统」→ 误选蓝图技术 | 分强弱权重，只有 strong 计分 |
| 普通词堆量压过强特征 | 600 字文案里叙事类靠数量堆分赢 | 没命中 strong 的模板直接出局 |
| 泛 strong 词锁死选型 | 「收入」出现 6 次 → 锁死商业风格（跟文案调性完全不对味） | 泛词降级到 moods |
| **全局约束抹平风格** | 把「线稿骨架」做成全局的，10 套风格被压平成同一种味道 | 改成**按模板分级**（见下） |

⚠️ **改 moods 词表后必须跑回归**：
`python scripts/test_style_select.py` —— 13 条用例（含 600 字真实项目文案），要求 13/13。

---

## 7. 项目级风格覆盖（全局模板禁了某个角色，但本篇必须画他）

**场景**：全局 `templates/styles.json` 的 `character_sheet` 为了防某个事故，
把某个角色**整个禁掉**了（例如「no one is a doctor, nurse or scientist」——
因为上次有角色被画成白大褂医生）。而**本篇文案的主题恰好就是那个角色**
（医生 vs 养生）。

**两条路，只有一条对**：

| 路 | 做法 | 判断 |
|---|---|---|
| ❌ 改全局 `templates/styles.json` | 直接改 `character_sheet` | **污染所有项目** —— 别的项目本来不需要这个角色，改了全局就都带上了（I1 单一真源：全局是所有项目的约定）|
| ✅ **项目级覆盖** | 复制一份到 `work/<proj>/styles.local.json`，只改这一份，用环境变量指过去 | **只影响本项目**，全局一个字不动 |

### 做法

```bash
# ① 复制全局模板库到项目目录
cp templates/styles.json work/<proj>/styles.local.json

# ② 只改副本里的 character_sheet / negative_extra
#    character_sheet：解除禁令 + 写死这个角色的固定造型（颜色、眼镜、随身物）
#    negative_extra：把「禁这个角色」改成「禁这个角色的错误形态」
#                     例：a doctor in a white coat, white lab coat,
#                         white clinical gown, a stethoscope,
#                         a doctor wearing any white garment

# ③ 出图时用环境变量指过去
export WHITEBOARD_STYLES_FILE=$PWD/work/<proj>/styles.local.json
```

`style_templates.TEMPLATES_FILE` 读这个环境变量；**不设就是原来的全局默认**
（向后兼容，其它项目不受影响）。

### ⚠️ 覆盖时的三条硬规矩

1. **全局文件一个字都不许改。**（用户明确的全局资产）
2. **解除禁令 ≠ 放弃防护** —— 把「禁白大褂」从「禁医生」改成
   「禁医生的白衣服」，并**把正确造型写死**（否则模型会自己加眼镜、
   下格又去掉，角色漂移）。
3. **覆盖文件的 `_readme` 里写清「这是哪个项目的覆盖、为什么」** ——
   否则下一个接手的人会以为它是全局库。

### ⚠️ 覆盖后必须验证「真的生效了」，不要靠看提示词猜

```bash
python -c "
import sys; sys.path.insert(0,'scripts')
from style_templates import TEMPLATES_FILE, get_template
print('TEMPLATES_FILE =', TEMPLATES_FILE)
print(get_template('<style_id>')['character_sheet'][-200:])
"
```
打印出来的路径必须指向 `work/<proj>/styles.local.json`，
且 `character_sheet` 尾部必须能看到你写的锁定造型。
