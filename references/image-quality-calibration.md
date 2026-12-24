# 画面质量标定与验收（agent 用）

出图和渲染的画质判断。**核心命题：像素统计量不出「像不像」** ——
墨迹占比、笔画数、对比度、轮廓完整度全都能让「不合格」的图拿高分。

⚠️ **验收权在用户，不在 agent。** 交付质量由**用户**判断；
agent 自己看完就往下批量推进 = 越权（花钱的批量生成尤其致命）。
任何花额度的批量动作前，先出 **1 张**给用户确认（见 §7）。

## 0. 先定位参照系，再动任何参数

**动 prompt 之前，先确定「用户认可的成片用的是哪套画法」。**
拿自己的画风当参照 = 越修越怪。

### 底色反推法（最快，一分钟出结果）

已发布成片的**画布底色**就是风格模板的 `background`（渲染器铺底时按模板取色）。
抽末帧 → 取众数像素的 hex → 反查模板。

**直接用脚本（推荐，含容差与对照表）**：

```bash
# ⭐ 出图前第一步，1 分钟，不烧任何额度
python scripts/check_image_quality.py --work $W --tone
```

输出（实测已认可成片 4 条）：
```
成片末帧 20261028-001   #F4ECD4  wb-sketch-cream
成片末帧 20261028-002   #F4E4D4  wb-sketch-cream
成片末帧 20261117-001   #ECF4EC  wb-nature-organic
成片末帧 20261125-001   #ECF4EC  wb-nature-organic
```

**底色 → 模板对照表（成片末帧实测值）**：

| 底色 | 风格模板 | line_art | 画法 |
|---|---|---|---|
| `#F4ECD4` / `#F4E4D4` | `wb-sketch-cream` | true | 墨线 + 彩色铅笔 |
| `#ECF4EC` | `wb-nature-organic` | false | 扁平色块 + 留白 |
| `#F0E5EC`… `#E8F0E8` | `wb-nature-organic` | false | 扁平色块 + 留白 |
| `#F0E0D0` / `#F0E8D0` | `wb-screen-print` / `wb-watercolor-warm` | false | 暖砂色块 |
| `#F5F6D3` | `wb-watercolor-warm` | false | 暖米色块 |
| `#EFF6FF` | `wb-vector-flat` | false | 扁平矢量 |

⚠️ **底色对不上 = 风格类型选错了 → 换模板，不是改 prompt。**
在错的风格类型里把 prompt 调到极致 = 整轮白干（改 6 处 prompt、出 7 个变体全废）。

⚠️ **底色必须量「成片末帧」，不能量源图** —— 两者**不是一个量纲**：
源图底色是模型输出的白纸底（`#FCF4E4`），成片底色是渲染器铺的纸底（`#F4ECD4`），
同一个图差 8~16 个通道值。拿源图底色去比模板 = 永远匹配不上。

⚠️ **匹配容差必须 ≤12（三通道和）** —— 放宽到 36 会把源图底色误判成
`wb-nature-organic`（实测距离 24）。

⚠️ **底色对上不等于画法对上** —— 同色系好几套模板，要再比画法：
抽一帧人眼看「是满页排线，还是扁平色块 + 大面积留白」。

### 两条方向相反的解法，先选对再动手

| 症状 | `line_art=true`（线稿） | `line_art=false`（彩色） |
|---|---|---|
| 画面空 | 加笔画、加排线 → **天花板是满页排线** | 色块本身就是墨 → 画面感天然足 |
| 线条不清 | 加粗轮廓、禁发丝线 | 色块边界即轮廓 |
| 适合 | 方法论、工具、白板笔记感 | 观点、人物、故事 |

⚠️ **在错的风格类型里把 prompt 调到极致 = 整轮白干**（改 6 处 prompt、
出 7 个变体、每一张都烧真实额度，结果方向从一开始就是错的）。
**选风格类型比调 prompt 重要一个数量级。**

## 1. 源图侧指标（画法健康度）

量的是**画法对不对**，不是绝对好坏。`line_art=false` 彩色风：

| 指标 | 健康区间 | 异常含义 |
|---|---|---|
| 彩色像素占比（HSV S>40） | **< 60%** | 96%+ = 整片上色糊掉（丝网风常见） |
| 底色 | 等于模板 `background` | 偏色 = 底色没跟风格走 |
| 留白 | 有大片留白 | 满页排线 = 排线挤细了轮廓 |

`line_art=true` 线稿风另看：主体占比、线宽分布（见下）。

## 2. 成片侧指标（墨迹与线的实际观感）

⚠️ **只能在成片上量，源图和成片不是一个量纲** —— 渲染器把源图的墨
**重绘成笔触**，源图天然比成片「墨多、线细」。拿成片数值卡源图必然误杀。

在**成片末帧**（画完态）上量，用渲染器同款取墨算法
（`adaptiveThreshold(...,C=10)` 后 `<10` 为墨）：

| 指标 | 已认可成片的实测区间 | 含义 |
|---|---|---|
| 墨迹占比 | **2% ~ 6%** | 稠到 20%+ = 糊 |
| 笔画宽度中位 | **3.82px** | 掉到 2.4px = 排线把轮廓挤成细丝 |
| 细线占比（<2.5px） | **8% ~ 12%** | 40%+ = 一片发丝线 |
| 各格彩色占比极差 | **≤ 27%** | 差 50%+ = 每格涂色量随机，用户看到「不统一」 |

⚠️ **墨迹区间是「按风格」的，不同风格差一个量级** —— 上表的 2%~6% 是
`wb-nature-organic` 的实测值。`wb-sketch-cream` 彩色平涂风实测
**4.71% ~ 12.15%**（同风格已认可成片 wb-protein-2026 / wb-stent-2026，18 张）。
⇒ 判「太重」之前先确认参照的是**哪个风格**的已认可成片，
别拿线稿风的上界去卡彩色平涂（详见 `pipeline-invariants.md` 的 I25 补充节）。

⚠️ **抽帧必须取末帧或画完态**。抽到动画刚起笔的瞬间会得到
「3 笔 / 0.4% 墨迹」的怪数据 —— 拿它当基线，任何阈值都失去意义。

### 2.1 「线宽」不用管，渲染器会统一（实测）

**成片线宽恒为 3.82px**，与源图线宽无关（源图 2.3~2.7px → 成片仍 3.82px）。
⇒ **源图的「加粗轮廓」指令对成片线宽无效**。
**真正要调的只有两个：墨迹密度 + 彩色占比**，都由源图画法决定。

### 2.2 彩色风格减彩 = 改风格模板 prompt，不是改 MERGED_QUALITY_EXTRA

`MERGED_QUALITY_EXTRA` 里的「轮廓主导/排线减量/色量一致」是 **`line_art=true` 专用**，
彩色风（`line_art=false`）下**完全不生效**。彩色风要减彩，得在
`templates/styles.json` 的模板 prompt 里写：

```
KEEP THE PAPER CLEAR: colour is used sparingly, on a few key objects only
(a shirt, a bowl, a plant pot), while most of every surface stays bare
cream paper. Do not flood the picture with colour and do not tint large areas.
```

⚠️ 减彩的实测效果（暖色水彩，`wb-watercolor-warm`）：
成片彩色占比 **54.3% → 27.9%**（GOLD 区间 17~30% ✅），墨迹 **10.71% → 8.86%**。

⚠️ **主体放大**也是写在风格模板/构图层：
`88-95% of that cell's height ... Fill the cell edge to edge - the subject is
LARGE, cropped close, and there is no wide empty margin around it.`
（否则底格人物只占一小块，成片看着空）

## 3. 四层验收，各管一件事

| 层 | 管什么 | 手段 | 能否单独用 |
|---|---|---|---|
| **L0 风格参照系** | **底色对不对 → 模板选没选错** | `--tone` 量**成片末帧**底色 → 建议模板 | ✅ **出图前第一步** |
| **L1 硬红线** | 客观缺陷 | 每格墨量 / 发丝线 / 墨色深度 / 主体占比 / **上色面积** / **色相桶** | 能，挡废图 |
| **L2 基线对比** | 明显低于已认可成片 | 抽 `work/outputs/*/*.mp4` 末帧算基线 | 只能告警 |
| **L3 人眼复核** | **像不像、够不够好** | **裁 1:1 原尺寸逐格看** | **不可替代** |

```bash
# L0：定位参照系（出图前）
python scripts/check_image_quality.py --work $W --tone
# L1 + L2
python scripts/check_image_quality.py --work $W
# L2 单独出基线
python scripts/check_image_quality.py --work $W --baseline
```

⚠️ **L1 全过 ≠ 可以交付**。L1 只挡客观缺陷；「线条太浅」「画面像草稿」
这类主观缺陷**只有 L3 能抓**。反之，L1 判不过 = 一定有客观缺陷，必改。

⚠️ **L1 全过也不能交付 —— 像素统计量不出「像不像」**：
实测有图的墨迹占比、笔画数、对比度、轮廓完整度**四项全平或优于**已认可成片，
人眼**全判不合格**。像素指标只能当**硬红线（挡废图）**，合格与否永远由 L3 定。

### 3.1 L1 的 COLOUR-RICH 红线（以认可参考图实测标定）

| 指标 | 阈值 | 认可参考图实测 | 含义 |
|---|---|---|---|
| 上色面积（彩色像素占比） | **≥ 40%** | 53.2% | **第一杠杆** |
| 色相桶数（30°/桶） | **≤ 6/12** | 3/12 | 越少越和谐 |

⚠️ **上色面积是第一杠杆，不是饱和度**。「加饱和度」只会让少量点缀变扎眼；
「上色面积翻倍」才是画面感。实测旧版第 2 幕彩色仅 20.6% 被否，
加上 COLOUR-RICH 指令后 53.2% 通过。

⚠️ **每格均衡 > 整体丰富** —— 用户说的「不统一、不稳定」指的就是每格涂色量不齐。

⚠️ **L3 必须裁 1:1 原图看，不能看缩略图** —— 缩放会把细线平均掉。
缩略图上「看不清」的线，1:1 下可能正常；反过来 1:1 下「细得离谱」，
缩略图上看着还挺正常。**只看过缩略图就下结论必然翻车。**

⚠️ **实证案例（2026-12-02）**：缩略图上我判定「医生手指畸形」，
裁 1:1 特写后 —— **手完全正确**（5 指齐全、解剖合理、有指甲和皮肤褶皱），
连白大褂纽扣、领口、袖口褶皱都画得很细。
**差点把一张好图判成废图，还差点因此去改 prompt 走偏。**
⇒ **裁切位置也要对**：第一刀裁到的是白大褂（判断"手畸形"其实是无从判断），
要按主体位置裁到**手本身**才有效。

## 4. 变体对比工作流（不覆盖 + 报路径）

用户要「几个版本对比」时：

```bash
# ① 同一份 prompt 出 N 个变体 → 输出到独立目录，绝不碰正式目录
mkdir -p /tmp/variants
python - <<'PY'
import json, sys
S = "${CODEBUDDY_SKILL_DIR}"
sys.path.insert(0, S + "/scripts")
from gen_prompts import build_merged_prompt, merge_shared_subject
from gen_image import build_prompt
src = json.loads(open(S + "/work/<work>/prompts.source.json", encoding="utf-8").read())
e = src["entries"][0]
merged = build_merged_prompt(e["panels"], merge_shared_subject(e["panels"]))
one = " ".join(build_prompt(merged, "", False, "<style_id>", merged=True).split())
open("/tmp/variants/batch.txt", "w").write(
    "\n".join(f"{one}::v{i}.png::9:16::merged" for i in range(1, 5)))
PY
python scripts/gen_image.py --batch /tmp/variants/batch.txt \
    --outdir /tmp/variants --style-template <style_id>
```

⚠️ **spec 必须压成单行**（`" ".join(prompt.split())`）—— prompt 里的换行会把
batch spec 拆断。

⚠️ **正式目录的图不许被对比实验覆盖**。变体一律输出到独立目录，
成图后**立刻备份到 work 目录**（`/tmp` 会被清）：

```bash
mkdir -p $W/variants && cp /tmp/variants/*.png $W/variants/
```

⚠️ **把绝对路径给用户**（含目录清单），否则用户找不到图、无法对比。
拼对比图用 1:1 裁切拼，别用缩略图拼。

## 5. 单幕重出：用 redo_scenes，不要用 images --only-scenes

⚠️ **`--only-scenes` 只在 `render` 阶段生效，`images` 阶段完全忽略它** ——
`wb.py images --only-scenes 1` 会从 scene-01 开始**全量重刷**，
kill 之前已经白跑多张（每张都是真金白银的额度）。

```bash
# ✅ 只重出指定幕
python scripts/redo_scenes.py --work $W --scenes 1 --style <style_id> --panels 3 --max-try 1
```

⚠️ `redo_scenes.py` **必须显式传 `--style`**，否则回退默认 `wb-sketch-cream`，
重出的图底色/画风跟其余幕不一致。

⚠️ **单幕重出后必须重跑 annotate**，否则渲染用的是旧坐标。

## 6. 渲染源图与成片用的图不是同一张

渲染一帧验证方向，**不花生图额度**，但要自己拼齐标注：

```bash
# 标注（region + reveal 时序 + handPath，缺 reveal 会 KeyError）
python scripts/render_wb.py <img> <ann.json> <out.mp4> \
    vendor/assets/drawing-hand.png --canvas-hex "<模板background>"
```

`annotation.json` 每个 element 必须有：`id / sequence / type / region /
reveal{startMs,durationMs,direction,maskPaddingPx} / handPath`。
`reveal` 缺了渲染器直接 `KeyError: 'reveal'`。

## 7. 生图与成片的门禁顺序（省额度的执行序）

每一步都是**用户拍板点**。跳一步 = 一轮真金白银的返工。

| # | 门禁 | 命令 / 判定 | 不通过就 |
|---|---|---|---|
| 0 | **定位参照系**（不花钱） | `check_image_quality.py --work $W --tone` | 底色对不上 → **换模板**，别改 prompt |
| 1 | **探针 1 张** | `probe_scene.py --work $W --scene 1` | 自动发用户 → **停下来等确认** |
| 2 | **批量其余** | `probe_scene.py --work $W --batch-rest --from-scene 2 --user-approved` | 缺 `--user-approved` 直接报错退出 |
| 3 | **渲染前体检**（不花钱） | 每幕字/秒 ∈ [3,8]；画布 `--cap-long-edge 1920 --hand-height 300` | 对齐错/参数错 → 别开渲染（12 幕 @1080p ≈ 36 分钟） |
| 4 | **渲染后核对** | 逐段时长 vs `alignment.json` 误差 <0.05s；抽末帧 1:1 看；总长差 <0.2s；成片 ≤30MB | 超差 → 裁剪/重压，别直接交付 |

⚠️ **第 0 步漏了 = 整轮白干**：在错的风格类型里把 prompt 调到极致，
改 6 处 prompt、出 7 个变体全废。**选风格类型比调 prompt 重要一个数量级。**
⚠️ **第 3 步漏了 = 白等一轮渲染**：实测踩过某幕字/秒算成 24.5（正常 5.7~6.1），
**渲染到 6/12 才发现**。
⚠️ **参考图锚定是风格统一的前提**：带参考图的产出色相桶与参考图完全一致，
不带就漂。⇒ 探针、单幕重出、批量出图**三者都要带同一个参考图**，
否则「探针 = 批量的真实预览」这个前提不成立。

⚠️ **「结构对 + 色彩不对」照样被否**：粗黑轮廓和真实五官都到位，
但上色面积只有 20% → 一样不合格。**结构与色彩必须同时过关。**

## 8. 画面不合格的排查顺序（按根因频率排序）

先按顺序查，**不要跳过前一步直接调 prompt** —— 顺序错 = 在错的维度上返工。
每步都有**不花钱的先查手段**，别急着重新出图。

| 序 | 症状 | 根因 | 先查什么（不花额度）|
|---|---|---|---|
| 1 | 画面风格整体不对 | **风格类型选错**（底色/画法与认可成片不符）| `--tone` 底色反推 → **换模板**（§0）|
| 2 | 三格之间风格不统一 | 公共人物描述提取失败 / 每格独立随机 | 提取失败就别写 "the SAME character"；每格色彩量对齐（§3.1）|
| 3 | 线条太浅、轮廓不清 | 排线挤细了轮廓（「填满细节」过头）| 成片末帧量墨迹占比 + 笔画宽度中位（§2）|
| 4 | 人脸全空 / 太卡通 | 人物约束写错 | 禁的是「照片级」不是「脸」；要真人五官（SKILL.md 铁律 3）|
| 5 | 画面空、主体太小 | 主体占比不够 | 主体占自己格的 80~90%（§2.2）|
| 6 | 画面寡淡 | 上色面积不够 | 彩色占比 ≥40%（§3.1）|

⚠️ **第 1 步跳过 = 整轮白干**：在错的风格类型里把 prompt 调到极致，
改 6 处 prompt、出 7 个变体，每一张都烧真实额度，**方向从一开始就错**。
**选风格类型比调 prompt 重要一个数量级。**

⚠️ **结构与色彩是两道独立的关**：结构对（粗黑轮廓 + 真实五官）而色彩不足
（上色面积 20%）照样被否。**两道关都要过。**

⚠️ **人物约束是三步跳**：原始全局约束「不画脸」→ 人脸全空；改成「加卡通脸」
→ 太卡通被否；**正解是直接上「真人脸」**（真实五官 + 真人比例）。
⚠️ **禁的应该是「照片级」，不是「脸」** —— 保留「别变照片」的底线。


---

## 附：合规词表 = 单一真实来源（原 SKILL.md 正文，已下沉到本文件）

> 🚨 **判定顺序以 `references/image-judgement-standard.md` 为准**：
> **表达层（文案说清楚了没有）→ 观感层（构图/主体/细节/光影/风格统一/意境/干净）
> → 量化层（墨迹/笔数/色域，只体检不拦截）**。
> 本文件的 L1/L2 指标属于**量化层** —— 它们能挡废品，但**不能**决定重出。

### E6.11e ⚠️⚠️ 画面质量判断体系 v4（**推翻 v1~v3 全部像素判据**）

**深度内容在 `references/image-quality-calibration.md`** —— 本节只留必读规则。

#### 铁律 1：先定位参照系，再动任何参数

**像素统计量不出「像不像」。** 墨迹占比/笔画数/对比度/轮廓完整度全都能让
不合格的图拿高分（实测：我的图四项全平或优于认可成片，人眼全判不合格）。

**动 prompt 前先确定「用户认可的成片用的是哪套画法」** —— 底色反推，
一分钟出结果：抽 `work/outputs/*/*.mp4` 末帧 → 取众数像素 hex → 反查模板
`background`。⚠️ 底色对上还要比画法（满页排线 vs 扁平色块+留白）。

⚠️ **在错的风格类型里把 prompt 调到极致 = 整轮白干**（改 6 处、出 7 个变体、
每一张都烧真金白银额度，方向从一开始就错）。
**选风格类型比调 prompt 重要一个数量级。**

#### 铁律 2：画面稀疏和画面过密是两个方向相反的病

修「稀疏」时下「每处都要有影调/纹理/排线」→ **实测爆表**：
墨迹占比 2~6% → 21~23%、笔画数 24~356 → 669~949、
**笔画宽度中位 3.82px → 2.34px（反而变细）**、细线占比 8~12% → 43~53%、
各格彩色占比差 1~27% → 5~54%。

**机理**：排线一多，轮廓线被排线挤成细丝；色块一多，每格涂色量随机
→ 用户看到「不统一、不稳定」。

**正解是「少而准」**（写进 prompt）：
`the OUTLINE is always the darkest, heaviest mark` /
`at most a few parallel hatch lines on ONE side` + `Never dense cross-hatching` +
`hatching must never swallow the contour lines` /
`ONE fixed palette of exactly three accent colours`（写死色值）/
`COLOUR BALANCE: every cell gets a comparable amount of colour` /
`colour appears only as small flat patches on key objects`。

⚠️ **判据要跟认可的成片对齐**：先量基线，再定目标。拿 22% 去交付 = 稠到发糊。

#### 铁律 3：人物约束要「真人脸」，不是「卡通脸」

⚠️ 原始全局约束 `simplified silhouettes with **no facial features**` =
**直接命令模型别画脸** → 人脸全空。
去掉它之后，**下一步不是「加卡通脸」，是「加真人脸」** ——
用户要「像真人」，不是「有脸就行」。

✅ 最终写法：`believable human figures with real human proportions ... eyes with
lids and visible pupils, eyebrows, a nose with a bridge and nostrils, and a
mouth with a lip line`。
⚠️ **禁的应该是「照片级」，不是「脸」**：
`no photorealistic skin texture, no rendered shading on the face, no chibi or
anime proportions` —— 保留「别变照片」的底线，五官按真实解剖画。

#### 铁律 4：基准要跟「成片」比，不是跟「源图」比

渲染器把源图的墨**重绘成笔触**，源图天然比成片「墨多、线细」，
**两者不是一个量纲**。源图侧只看画法对不对；成片侧才量墨迹/线宽/细线占比。
⚠️ 抽帧必须取**末帧（画完态）** —— 抽到动画起笔瞬间会得到「3 笔 / 0.4% 墨迹」
的怪数据，拿它当基线任何阈值都失去意义。

#### 铁律 4.8：**生产渲染参数（9:16 竖版，已实测）**（2026-12-02）

```bash
python scripts/render_wb.py <src.png> <ann.json> <out.mp4> \
    vendor/assets/drawing-hand.png \
    --canvas-hex "#F5EBD7" \
    --hand-height 300 \
    --cap-long-edge 1920
```

⚠️ **直调 `render_wb.py` 时必须传 `--cap-long-edge 1920`** ——
不传会落到 vendor 默认，竖版 1080×1920 变 608×1080，画笔手看着大一倍。
**走 `wb.py render` 不用管**（`wb.py:1550` 默认已是 1920）。

⚠️ **`--hand-height 300`**：在 1920 高的画布上 = 15.6%，落在你认可成片区间内。

⚠️ **画笔手占画布高的比例**（认可成片基准 9.2% / 14.7% / 20.7%）。
⚠️ **别用肤色检测量手高** —— 会把人物的脸和手臂一起算进去（实测误报 22.6%，
1:1 裁图实测真实约 10%）。**量手必须裁图人眼看。**

⚠️ **对话通道上传上限 30MB**：48MB 原始成片发不出去。
压缩命令（画质损失可接受，同帧平均像素差 2.51）：
```bash
ffmpeg -v error -y -i final.mp4 -c:v libx264 -crf 28 -preset medium \
       -pix_fmt yuv420p -c:a aac -b:a 80k -movflags +faststart out.mp4
```

#### 铁律 4.7：**渲染后必须逐段核对时长**（2026-12-02）

⚠️ **渲染器每段结尾会多留 500ms**（`gaze_until = max(total_ms, cur_ms + 500)`）——
这是设计好的"结尾停留"，但**不裁的话 12 段累计多 6 秒**，音画越走越偏。

**正解**：拼接前按 `alignment.json` 的 `durationSec` 逐段裁剪：
```bash
ffmpeg -v error -y -i scene-NN.mp4 -t "<durationSec>" -c:v libx264 -crf 20 \
       -pix_fmt yuv420p -an trimmed-NN.mp4
```
裁完拼 concat，再 mux 混音。

⚠️ **校验**：每段裁剪后误差 < 0.05s，总长与原音频差 < 0.2s。

#### 铁律 4.9：🔥 **成片交付 = 三件套，缺一不可**（2026-12-03 用户要求）

**成片 + 封面 + 标题简介标签.txt —— 三个一起交付，缺一不可。**

⚠️ **视频生成完 ≠ 交付完成。** 不要停在成片上等用户开口要封面/文案。

| 产物 | 命令 | 完成判据 |
|---|---|---|
| 封面 | `make_cover_cards.py --stage all` | 1:1 裁图看过：文字无错/不断行、贴纸不越界、水印完整 |
| txt | `output_manager.write_result_txt()` | **4 个平台都过** `publish_copy.py --check`（钩子≥1、剧透≤1、合规、字数、标签数）|

⚠️ **封面要 1:1 裁图人眼看** —— 缩略图会骗人（手会畸形、碎片会看不见）。
⚠️ **txt 简介的任务是「让人点开」不是「说清内容」** —— 复述内容 = 剧透 = 判不合格。
⚠️ 三个文件**一次发对话通道**，别分三次发。
⚠️ **交付前必跑** `scripts/check_delivery.py --work $W`（缺件 → exit 1，挡住交付）。

#### 铁律 4.6：**风格定稿 = 参考图 + 提示词 + 质量目标值**（2026-12-02，用户认可版）

用户反馈：「scene-02-colour-rich.png 的效果非常好，就保存这张图片和对应的
提示词作为这种风格的参考图，以后生成这种风格的图片时，都要先看这张图片和
对应的提示词，再进行统一风格的创作」。

**资产**（已入库）：
```
assets/reference/style-ref-wb-sketch-cream-colour-rich.png      ← 参考图
assets/reference/style-ref-wb-sketch-cream-colour-rich.prompt.txt ← 全文提示词(12611字)
assets/reference/META.json                                      ← SHA256 + 质量目标值
references/style-anchor-reference.md                             ← 完整方法论
```
`templates/styles.json` 的 `wb-sketch-cream` 已挂 `reference_image` 字段，
`wb.py` 出图时**自动带上**（合并/分开模式都改了）。

**质量目标值（用用户认可的参考图标定）**：

| 指标 | 目标 | 参考图实测 | 含义 |
|---|---|---|---|
| 彩色像素占比 | 45~62% | 53.2% | **上色面积是第一杠杆**（不是饱和度） |
| 饱和中位 | 60~85 | 69.0 | |
| 色相桶数(30°/桶) | ≤4 | 3 | 越少越和谐 |
| 墨迹占比 | 10~18% | 15.46% | >20% 糊，<10% 空 |
| 细线占比(<2.5px) | ≤42% | 37.2% | |

⚠️ **「每格均衡」比「整体丰富」更重要** —— 用户看到「不统一、不稳定」就是指这个。
⚠️ **「上色面积翻倍」才是画面感**，「加饱和度」只会让少量点缀变扎眼。
⚠️ **「填满细节」过头 = 反向翻车**（墨 21%+ / 线宽掉到 2.34px / 细线 43~53%）。

#### 铁律 4.5：**参考图锚定**（2026-12-02 新增，能力已落地）

用户认可的画风**光靠提示词复现不稳** —— 必须**带参考图**。
`gen_image.py` 已支持 `--ref-image`（走 multimodal-generation 端点）。

**API 格式（实测，踩过坑）**：
```json
{"input": {"messages": [{"role": "user", "content": [
    {"image": "data:image/png;base64,<...>"},
    {"text": "<提示词>"}
]}]}}
```
⚠️ **字段名是 `image`（不是 `image_url`）**；
⚠️ **`image` 和 `text` 必须拆成两个 content 项**（同项会报
`Either 'text' or 'image' must be provided, but not both.`）。

⚠️ **探参数用非法 size**（`1024*WRONG`）—— 不烧额度就能区分
「结构非法」和「只是 size 写错」（返回 `Expected format: '<width>*<height>'` = 结构 OK）。

**参考图资产**：`assets/reference/style-ref-wb-sketch-cream-colour-rich.png`、`style-ref-wb-single-ink.png`
（+ 同名 `.prompt.txt` 全文）—— **用户亲口认可的定稿版**。
**生成这种风格前必须先看它 + 读 `references/style-anchor-reference.md`。**

实测带参考图的产出与参考图**色相桶完全一致（3/12）**、饱和中位 71 vs 69 → 锚定有效。

#### 铁律 5：变格数时，**风格层的构图描述也必须跟着 n 变**（2026-12-02）

⚠️ **最隐蔽的静默出错**：变格数只改了 `gen_prompts`（内容层），
**风格层 `style_templates.composition_merged()` 里的构图描述还写死 3 格**。

实测单图幕（幕6）的最终 prompt 里**同时**有：
- ✅ `Grid: single-panel` + `Draw no frame, no border, no grid, no dividing lines`
- ❌ `Composition: ... holds 3 separate mini-scenes in a fixed grid` + `CELL 1/2/3` + `Clear cell boundaries`

→ 模型自相矛盾，**会画出 3 格网格**，单图幕直接废掉。
（几何层 `merged_grid_cells()` 是对的 → 渲染时 region 也对 → 所以**肉眼看图才发现**，
跑测试全绿也发现不了。）

**修法（3 处，缺一不可）**：
1. `composition_merged(n)` 的 **n=1 / n=2 分支文案**要对（原来 n=2 写「上+下一高一矮」，
   实际是**上下堆叠全宽**；n=1 掉进通用分支写「two across the top」）
   —— n=1 的 tail 也不能提 `cell boundaries / mini-scenes / tall cells`
2. `build_style_prompt(..., n_cells=n)` + `build_prompt(..., n_cells=n)` **透传格数**
3. `gen_image.py` 的 batch 循环**从 prompt 自身推断格数**（`_infer_n_cells()`，
   特征串 `**Grid**: triptych/dual-row/single-panel`）——
   batch 规格第 4 段只有 `panel`/`merged` 标记，**没有格数**

⚠️ **凡是「按 n 分叉」的逻辑，链路上每一层都要传 n**。
内容层分叉了、风格层没分叉 = 前半段白做。**这是变格数功能的第 6 个必改点**
（前面 5 个见 §2.13.0）。

#### 四层验收（`scripts/check_image_quality.py`）

| 层 | 管什么 | 手段 | 能否单独用 |
|---|---|---|---|
| **L0 风格参照系** | **底色对不对 → 模板选没选错** | `--tone` 量**成片末帧**底色 → 建议模板 | ✅ **出图前第一步** |
| **L1 硬红线** | 客观缺陷 | 每格墨量 / 发丝线 / 墨色深度 / 主体占比 / **上色面积** / **色相桶** | 能，挡废图 |
| **L2 基线对比** | 明显低于已认可成片 | 抽 `work/outputs/*/*.mp4` 末帧算基线 | 只能告警 |
| **L3 人眼复核** | **像不像、够不够好** | **裁 1:1 原尺寸逐格看** | **不可替代** |

⚠️ **L1 全过 ≠ 可以交付**（L1 只挡客观缺陷）；**L3 必须裁 1:1 看** ——
缩放会把细线平均掉，缩略图看着正常的线 1:1 下可能细得离谱。

⚠️⚠️⚠️ **L0 是 2026-12-02 白干 6 轮的根因所在，必须在出图前跑**：

```bash

### E6.11bis ⚠️ 渲染前**质量闸门**（wb.py 自动执行，别手动绕）

**问题根因**：`check_ink_render.py` **默认不带 `--min-strokes`**，
只查「墨迹占比」—— 而占比量不出「画面画得空」这一类问题。

**翻车链条**：体检命令漏了 `--min-strokes` → **12 张全过** →
弱幕（笔数 930~1206）被放行进渲染 → 成片轮廓看不清。

⚠️ **判据见 §E6.11c —— 「重」和「淡」用两个不同指标，别混用**：
- 太淡 → **线条笔数**（画面画得空）
- 太重 → **墨迹面积占比**（糊成一片）
⚠️ 拿线条数判「重」会**一次误杀十几张好图**（笔画粗的图笔数多但占比不高）。

**闸门当前实际检查的两个方向**（`check_ink_render.py` 内部已实现）：

| 方向 | 判据 | 闸门阈值 | 出处 |
|---|---|---|---|
| 太淡 | 线条笔数 | **< 1500** 硬拦（§E6.11bisbis）| `--min-strokes` |
| 太重 | 墨迹面积占比 | **> 10%** 硬拦 | `MAX_INK_RATIO` |
| 线条数上界 | — | 12000（仅极端兜底，**不参与判重**）| `MAX_STROKES` |

⚠️ **1500 和 2200 不是一回事**：
- **1500 = 硬底线**（低于此图一定是废图，闸门直接拦）
- **2200 = 重出目标**（`redo_scenes.py` 的默认下界 —— 1500~2200 之间的图能渲染但偏空，值得重出）
- **6.5% = 靶心**（墨迹占比，重出时择优往它靠）

⚠️ **为什么占比是错的判据**：占比 = 墨迹面积 ÷ 全图，**分母含大片留白**。
一幅「线条细但铺满画面」的图占比低；一幅「只有几条粗线」的图占比反而高。
成片观感取决于**笔触条数**（每条线变一笔）→ 必须量连通块数。

**✅ 已落地：`wb.py render` 会自动跑闸门，不通过直接退出**

```
[gate] ❌ 质量闸门未通过（2 张图线条笔数 < 1500）—— 渲染出来会是一堆看不清轮廓的图。
[gate] 修复：只重出不达标的幕，别整条重出（省额度）：
[gate]   python scripts/redo_scenes.py --work <work> --scenes <幕号...>
[gate] 然后重新跑 wb.py annotate（必须，否则用旧坐标）→ render。
[gate] 实在要先看效果：加 --skip-quality-gate。
```

⚠️ **逃生阀 `--skip-quality-gate`**：明知要手动画歪了 / 只想先看效果时才用。
⚠️ **闸门在 `wb.py annotate` 之后、`stage_render` 之前执行** —— 重出改图后
必须先 `wb.py annotate`（否则用旧坐标），闸门会拦住没重标注的版本。

**完整流程（合并模式，出图 → 成片）**：

```bash

### E6.11c ⚠️⚠️ 「重」和「淡」用**两个不同指标**（别混用）

> 🚨 **本节已被 I28 降级为「体检参考」，不再是判决依据。**
> 完整判定顺序（表达层 → 观感层 → 量化层）见
> `references/image-judgement-standard.md`。
> **任何单一数字都不构成重出的理由**；本节只用来在数字异常时提醒你
> 「这张值得仔细看」。**尤其：不许拿某一格的数字当基准反推其它格**
> （每格内容不同，不存在「必须一致」）。

40 幕实战踩出来的**判据纠错**（这次差点把 13 张好图全误杀）。

| 现象 | 判「淡」 | 判「重」 |
|---|---|---|
| 指标 | **线条条数**（连通块数）| **墨迹面积占比** |
| 原理 | 画面画得空 → 笔少 | 糊成一片 → 面积占比高 |
| 硬底线 | < **1500** 笔 → 闸门拦下（`wb.py render` 自动）| > **10%** → 闸门拦下 |
| 重出目标 | < **2200** 笔 → 值得重出（`redo_scenes.py` 默认下界）| 靶心 **6.5%** |
| 基准区间（wb-nature-organic）| 2200 ~ 12000 笔 | **5.8% ~ 8.4%** |

⚠️⚠️ **实测反例（必须记住）**：
| 图 | 线条数 | 面积占比 | 视觉 |
|---|---|---|---|
| scene-01（用户认可）| 3250 | 5.83% | ✓ 干净清晰 |
| scene-12 | **7089** | **6.12%** | ✓ **完全清晰**（笔画粗、线条少）|
| scene-26 | 7154 | **12.06%** | ✗ 真·糊成一片 |

→ **线条条数高 ≠ 重**！笔画粗的图笔数多但占比不高。
拿线条数判「重」会把大量好图误杀（这次一次误杀 13 张）。

✅ **最终判据**（`check_ink_render.py` 现在就是这么实现的）：
- 太淡：`strokes < 2200`（且不看占比）—— 占比量不出「空」
- 太重：`ink_ratio > 10%` —— 面积占比量「糊」
- 线条数上界只留 **12000** 作极端兜底
- 基准区间（wb-nature-organic）：**5.8% ~ 8.4%**，靶心 **6.5%**

⚠️ `redo_scenes.py` 的择优 = **最接近靶心 6.5%**（不是取最高！）。
⚠️ ⚠️ **`redo_scenes.py` 必须显式传 `--style`**：
`style.selected.json` 可能是默认的 `wb-sketch-cream`，
不传 `--style` 就会用米黄底重出 → 整批图风格和其余幕不一致 ⚠️⚠️
