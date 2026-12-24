# 已确认定稿图 → 成片：接手流程（跳过出图阶段）

**触发场景**：图已经由用户逐张审过并定稿，**不再出图**，直接走 annotate → render → mux。

⚠️ **定稿图现在住在 `images/approved/`（不是 `images/` 根目录）** ——
见 `references/pipeline-invariants.md` **I30**。
所有脚本都必须用 `scripts/scene_paths.py` 的解析器找图，不许自己拼路径：

```python
from scene_paths import find_scene_png, find_scene_sidecar, list_scene_pngs
img  = find_scene_png(work, 3)                    # approved/ 优先，根目录回落
elem = find_scene_sidecar(work, 3, "elements.json") # 跟图同目录
```

⚠️ **「跳过某个阶段」≠「只需补那个阶段的最终产物」** ——
被跳过阶段的**全部中间产物**都得补，否则下游会静默降级。

---

## 〇、确认过的图 = 成片的最终素材

```bash
# 用户逐张确认后，把图移进固定目录（sidecar 跟着一起搬）
python scripts/version_dir.py confirm --work work/<proj> --scenes 1,3,7

ls -la work/<proj>/images/approved/
# scene-01.png  scene-01.elements.json  scene-01.annotation.json  ...
```

- 目录名 `approved` 是**定死的常量**（`scene_paths.APPROVED_DIR`），
  由 `check_pipeline.py --constants` 的值锁死校验守住。
- **过程图一个不删**（旧正式版在 `_superseded/`，批次图在 `vNNN/`）——
  用户随时可能要求回滚到上一批。
- 已确认的图**不被后续重出覆盖**。

---

## 〇之二 · 用户从外部交付定稿图（zip / 文件夹）时怎么接手

用户会在管线跑到一半时把定稿图打包发过来。**接手顺序错了会丢图或让动画错位。**

### 1. 解压到临时目录，别直接写进 `work/`

```bash
mkdir -p /tmp/<proj>_approved && unzip -o -q <zip> -d /tmp/<proj>_approved
ls /tmp/<proj>_approved          # 确认张数与命名（scene-NN.png）
```

来源是外部交付物 ⇒ **原件留在临时目录**，`work/` 里放的是副本。

### 2. md5 比对，识别「换版」而不是「重发」

```bash
md5sum /tmp/<proj>_approved/scene-NN.png work/<proj>/images/approved/scene-NN.png
```

- md5 相同 ⇒ 用户重发了同一张 ⇒ **跳过，不覆盖**。
- md5 不同 ⇒ 才是换版 ⇒ 走第 3 步。

### 3. 换版前先归档旧图（旧图 + 它的 sidecar 一起）

```bash
# 版本目录名 = 现有最大编号 +1（`version_dir.py list` 可看现有目录）
mkdir -p "work/<proj>/images/vNNN"
cp -p work/<proj>/images/scene-*.png \
      work/<proj>/images/*.elements.json \
      work/<proj>/images/*.annotation.json \
      "work/<proj>/images/vNNN/"
```

**WHY**：旧图可能是用户更满意的那批（I20）；用户随时可能要求回滚。
**不删不覆盖**（I22）—— 归档目录名用下一个未占用编号，不自己编。

### 4. 新图复制进 `approved/`

```bash
cp -p /tmp/<proj>_approved/scene-NN.png work/<proj>/images/approved/
```

用**复制**不用移动：来源是外部交付物，临时目录那份是原件。

### 5. ⚠️ sidecar 必须重算，不许沿用旧的

`scene-NN.elements.json` 里的 region 坐标是**按这张图的像素**算出来的。
换图 ⇒ 旧坐标描述的是旧画面 ⇒ 渲染时按旧坐标描边，**动画位置错位且全程不报错**。

⇒ 换图后**必须**重跑 `fix_elements.py`（见下一节），并核对它打印的每幕格数
= 该幕实际格数；再跑 `wb.py annotate` 并确认元素数 = 格数。

⚠️ **新图常常是不同版本**：尺寸、格数、构图都可能变 ⇒ 旧的
`elements.json` / `annotation.json` **一律作废重算**，不要试图手工改坐标。

---

## 一、为什么必须补 `elements.json`

`wb.py images` 阶段在出图后做四件事：

| 步骤 | 作用 | 缺了会怎样 |
|---|---|---|
| ① `normalize_merged_image()` | 底色归一化到模板纸色 | 底色跳变 |
| ② `fit_to_safe_zone()` | 内容缩进平台 UI 安全区 | 顶部/底部被 UI 遮住 |
| ③ `detect_regions()` | 逐格测墨迹 bbox → region | **整幕一个元素** |
| ④ 写 `scene-XX.elements.json` | 带每格 `durationMs` | **整幕一笔画完，没有逐格揭示** |

图是**外部放进 `images/`** 的 ⇒ 没走 images 阶段 ⇒ 没有 `elements.json`
⇒ `annotate` 阶段自动检测退化成「整图一个元素」（region 覆盖整张画布）。

⇒ 症状：**成片里每一幕都是「唰」一下整张图出现，没有分格作画的感觉**。

---

## 二、接手步骤（按顺序）

### 0. 先核对文件

```bash
ls -la work/<proj>/images/approved/     # 定稿图（confirmed）
ls -la work/<proj>/images/              # 根目录：尚未确认的正式位
```

图在 `approved/` ⇒ 坐标与标注也必须在 `approved/`（sidecar 跟图同目录）。

### 1. 先备份

```bash
cp -r work/<proj>/images work/<proj>/images_backup_before_fix
```

⚠️ **任何会改像素的后处理之前都要备份**（I20：旧图可能是用户更满意的那批）。

### 2. 补 `elements.json`

```bash
python scripts/fix_elements.py --work work/<proj> --style-template <style_id>
```

脚本读 `prompts.source.json`（每幕格数，支持变格数图）+ `timing.json`（每格时长）
+ `prompts.panels.txt`（字幕），逐幕做 `detect_regions()` 并写
`scene-NN.elements.json`。

**输出示例**：
```
幕 1 region: 画面1(863×688) | 画面2(865×658)  每格 6975ms
幕 2 region: 画面1(430×687) | 画面2(422×688) | 画面3(873×670)  每格 6895ms
```

#### ⚠️ 默认**不改像素**（`--fit-safe-zone` / `--normalize-paper` 默认关）

缩放会把包子纹理、油条盘子轮廓、细箭头全部糊掉；底色归一化同样改像素。
用户已确认的定稿图**默认一像素都不动** —— 需要时显式开开关。

### 3. 重新 annotate（必须，否则用旧坐标）

```bash
python scripts/wb.py annotate --text-file work/<proj>/script.txt \
    --work work/<proj> --style-template <style_id>
```

✅ 看到 `[use] 显式区域 scene-NN.elements.json（N 个元素）` 才算对。
**元素数必须 = 该幕格数**（2/3/2/3/2/3/2 这种），全是 1 个 ⇒ elements.json 没生效。

### 4. 填 review 清单

`wb.py review` 生成 `review.checklist.json`（每幕的 score/issues/suggestion）。
分数按**用户实际的逐张确认**填，不要自己判合格（I6）。

### 5. render

```bash
python scripts/wb.py render --text-file work/<proj>/script.txt \
    --work work/<proj> --style-template <style_id> [--skip-quality-gate]
```

### 6. mux + 交付自检

```bash
python scripts/wb.py mux --text-file work/<proj>/script.txt --work work/<proj>
python scripts/check_pipeline.py --work work/<proj> --files
```

### 7. 交付三件套：成片 + 封面 + 标题简介标签.txt

```bash
python scripts/wb.py publish --text-file work/<proj>/script.txt --work work/<proj>
```

`publish` **自己**建交付目录（`outputs/<YYYYMMDD>-<NNN>/`）并按 manifest 复用 ——
**agent 不许手工建**（手工建 ⇒ 同一个成片落进两个目录）。见 `pipeline-invariants.md` I4。

#### 🔴 视频交付 = 原片 + **传输版**（对话通道 30MB 上限）

成片 74MB 起（5~6 分钟 1080×1920 H.264），**对话通道单文件上限 ≈30MB** ⇒
原片发不过去。而视频跟文档不一样：**文档超限用户可以自己去本地拿**，
**视频超限用户就根本看不了** —— 手机上看视频必须靠这条链路。

⇒ 交付**两个文件**：原片（留本地，可回滚）+ 传输版（<30MB，发对话通道）。

```bash
# 传输版：压到 30MB 以内，规格不变（1080x1920 / H.264 / yuv420p / 60fps）
ffmpeg -v error -i 原片.mp4 -c:v libx264 -crf 34 -preset slow \
  -pix_fmt yuv420p -movflags +faststart -c:a aac -b:a 64k 传输版.mp4
```

⚠️ **CRF 要一次到位**：`crf 30` 得到 39MB（仍超限）⇒ 要再压一遍；
`crf 34` 得到 28.6MB（✅）。**先量再定 CRF**，别一档一档试。

⚠️ **传输版必须在 `publish` 之后生成** —— `publish` 会清掉目录里
它不认识的 mp4（`清理旧成片 xxx.mp4`）⇒ 提前生成会被下次 publish 删掉。

⚠️ **传输版别留在交付目录根部** —— 交付目录的规矩是「三件套」
（成片 + 封面 + 标题简介标签.txt）。历史做法是压完发给用户后
把它挪进 `_old_transfer/`（历史交付目录里有这个子目录）。

⚠️ **跨零点会让同一条成片落进两个日期目录** ⇒ publish 跑完后
把旧目录里的产物**合并**进去，合并前 `md5sum` 确认同一份文件。

---

## 三、🔴 批量出图时：第 1 幕落盘会让第 2 幕的凭据失效

**症状**：一批出 2 幕，第 1 幕成功，第 2 幕报
「资源清单已变化（指纹 X → Y）—— 工作区的图跟用户上次看到的不一样了」。

**根因**：资源清单指纹绑定**工作区所有图片目录**。第 1 幕落盘 ⇒ 清单变了
⇒ 第 2 幕执行时凭据已过期。

**修法**（2026-12-19 起**已自动修好**，不用手工干预）：
- `probe_scene.py` 批量循环在**每幕落盘之后**自动调
  `version_dir.refresh_for_batch()` ⇒ 指纹跟着本批产出实时更新，
  用户原话与 `approved_at` 原样保留，每次刷新留审计条目
- 手工兜底（异常情况）：`version_dir.py approve --work $W --quote "<用户原话>"`
- ⚠️ 刷新**必须在落盘之后**（`finally` 块）——放成「下一幕之前」的话，
  本批能跑完但结束时凭据是陈的，**下一批会在批次开始前就把自己卡死**

⇒ 这个坑是 I22 闸门在批量模式下的结构性副作用，**根因已修**，
不再是「一批只出 1 幕」的硬约束。分批仍然推荐（每批 3-5 幕），
但那是为了中途能人眼看图，不是为了绕闸门。

---

## 四、🔴 `script.para.txt` 缺失会让新鲜度闸门 FAIL

`check_pipeline.py --freshness` 报 `❌ script.para.txt — 不存在`，
即使 `audio/full.mp3` 已经在（配音阶段早已跑完）。

`script.para.txt` = 按幕切分的文案（配音阶段的输入）。从 `script.txt` 按**空行**分段重建：

```bash
python3 - <<'PY'
from pathlib import Path
W = Path("work/<proj>")
paras = [p.strip() for p in (W/"script.txt").read_text(encoding="utf-8").split("\n\n") if p.strip()]
(W/"script.para.txt").write_text("\n\n".join(paras) + "\n", encoding="utf-8")
print("段数:", len(paras))
PY
```

**重建后必须核对段数与字数**和 `durations.json` 的 `paragraphs` 一致
（`chars` 应逐段吻合）—— 不一致说明配音的文案和当前 `script.txt` 不是同一版，
配音要重跑。

---

## 五、🔴 墨迹闸门对彩色平涂风格恒定超标

**症状**：render 前闸门报「墨迹占比 11.05% > 10.00% —— 画面太重，糊成一片」。

**真相**：10% 上界是照**黑白线稿**标的（基准幕 5.83%~7.31%）。
本 skill 的彩色平涂风格指标写着「彩色像素占比 45~55%」⇒ 墨迹天然重。

**判定方法（关键，别急着重出）**：

```bash
# 拿改动前的备份图跑同一个闸门
python scripts/check_ink_render.py work/<proj>/images_backup_before_fix \
    --cap-long-edge 1920 --min-strokes 1500
```

| 备份（改动前） | 当前 | 结论 |
|---|---|---|
| 6/7 张超标 | 4/7 张过 | **阈值标定问题**，不是你的问题；你的处理反而把它拉回线内 |
| 全过 | 部分超标 | 你的处理搞坏了 → 回退备份 |

**处理**：彩色平涂风格用 **人眼抽帧复核**（层次清楚、轮廓清晰、主体明确 = 合格）。
墨迹超限本身**已不拦**：`check_ink_render.py` 对墨迹只报 WARN 不判 FAIL
（输出形如 `[ ok ] … ! 墨迹占比 15.03% > 10.00% —— ⚠️ 仅体检项，不拦截`）。
`--skip-quality-gate` 只留给**另外的硬红线**（空白 / 贯穿线 / 水印乱码）。见 I25 / I28。

⚠️ **闸门提示文案会误导**：报「线条笔数 < 1500」，实际拦的是**墨迹占比 > 10%**
（笔数只判「淡」，占比才判「重」）。别照着提示去数笔。

---

## 六、与 I22 / I25 / I6 的关系

- **I22** 管出图前置闸门与产物版本化 —— 本条是它的**反向场景**（不出图时怎么办）
- **I25** 管「机检红灯 vs 用户已确认定稿」的取舍
- **I6** 管验收权在用户 —— 用户的逐张确认是本流程唯一的合格依据
