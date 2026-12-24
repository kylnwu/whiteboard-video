# 信息图路线（小红书卡片风）

> 从 `SKILL.md` 拆出（原 §E6.13）。SKILL.md 只留指针，深度内容在这里。

### E6.13 🔀 **信息图路线**（小红书卡片风，不是素描/水彩）

> ⚠️ 本节是**另一条路线**（卡片版式，自带标题字）。
> 铁律 4.15 说的是「白板线不做字幕」——本节的"字幕/文字"是卡片里的标题字，
> 不是叠加字幕，两回事。白板线（当前项目）**不适用**本节。

⚠️ **审美底线：低饱和。** 用户实测反馈过「颜色太艳了，不好配字幕」。
→ baoyu-xhs-images 的 preset 里 **bold / pop / retro / screen-print 都是高饱和**，
默认别用；优先 **fresh / warm / macaron palette** 这类柔和的。
⚠️ 排版上要**留白**：黑底+荧光黄那挂（bold preset）冲击力强但压暗，
软底+低饱和色块更耐看。

**什么时候用这条路线**：要的是**小红书爆款卡片 / 信息图**那种强烈视觉，
而不是手绘线稿。**不要**把信息图塞进白板的墨迹 mask 渲染器 —— 那条路线
把图片当「墨迹」逐笔画出，信息图是色块+文字：
- 色块会被 `check_ink_render.py` 判成「实心墨块」→ error
- 文字会被当成笔画乱画
- 而且它压根没有「整图淡入」这个模式

**走这条路线**：baoyu 的提示词体系 → qwen-image 出竖版卡片 → `make_info_video.py` 合成。

#### 出图：直接复用白板的 qwen 通道（已接好 token-plan）

```bash
python scripts/gen_image.py \
  --prompt "$(cat $W/prompts/01-xxx.md)" \
  --out $W/images/01-xxx.png --ar 9:16 --no-rules
```

⚠️ **`--no-rules` 必须加** —— 白板的强制视觉规范是
「只有稀疏线条、纸面留白、**禁文字**」，信息图正好要反着来。

⚠️ **提示词模板**（参考 baoyu-xhs-images 的 preset + base-prompt）：
`vendor/baoyu-image-gen/references/presets/<style>.md`
（12 style：bold/pop/fresh/warm/notion/chalkboard/screen-print/retro… ）×
`references/palettes/`（3 套）+ `vendor/baoyu-image-gen/references/layouts/`（21 layout）
⚠️ baoyu-xhs-images 在**主 profile**（`vendor/`），
baoyu-infographic 在 **shortvideo profile**（本地）。

⚠️ **必须写死底部安全区**（否则字幕压住卡片上的字）：
```
IMPORTANT COMPOSITION RULE: the bottom 18 percent of the image must be plain
solid black empty space with absolutely no text, no graphics, no banner —
this is a reserved subtitle safe area. All visible content must stay in the
upper 82 percent.
```
⚠️ 加了这条后，模型会把内容整体上收，底部留出纯黑带 → 字幕正好落在里面。

#### 合成：`scripts/make_info_video.py`

```bash
python scripts/make_info_video.py \
  --work $W \
  --cards $W/images/01.png,$W/images/02.png \
  --texts "字幕1,字幕2" \
  --voice-texts "配音1,配音2" \
  --out $W/output/final.mp4 \
  --voice-id cosyvoice-v3.5-plus-<你的音色名>-...
```

做的事：配音（cosyvoice）→ Ken Burns 缓慢推拉 → 底部字幕 → xfade 转场 → 音视频合并。

#### 踩过的坑（都在脚本注释里）

| 坑 | 现象 | 正解 |
|---|---|---|
| 字幕压住卡片字 | 半透明字幕盖在底部横幅上 | 出图时**预留底部安全区**，字幕落在黑带里 |
| 卡片被裁掉一截 | zoompan 直接裁 9:16 → 2:3，底部横幅没了 | 卡片**按宽度等比缩放铺满**（`scale=2160:-2` + `crop`），别裁 |
| 左右黑边像 PPT | 等比缩到高后左右补黑 | 卡片原生就是 9:16，**按宽度缩放**就不会有边 |
| 画面卡住不动 | zoompan 用 `d=总帧数` | 必须 `d=1` + `z='min(1+(zoom-1)*on/N,zoom)'` 逐帧算 |
| 滤镜图报错 | 音频没加进 `-i`，索引串了 | 前 n 个是视频、后 n 个是音频，音频链索引从 n 开始 |

⚠️ 中文字体：`/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc`（系统自带）。

#### ⚠️⚠️ 必须**锁定单一模型**（否则一支视频里两种画风）

`gen_image.py` 会在检测到水印时**自动切模型**：
```
[warn] 模型 qwen-image-3.0-pro 重出 2 次仍带水印，切到 wan2.7-image-pro
```
⚠️ **qwen 和 wan 的画风不一样** —— 一支视频里混着用 =
**视觉风格不统一**（用户要的就是「统一视觉风格」）。

✅ **做法：出图前显式 `--model` 锁死一个**，全片同一模型：

```bash
--model qwen-image-3.0-pro      # 或 wan2.7-image-pro，全片统一
```

⚠️ 跑完检查实际用了哪个模型：`gen_image.py` 输出里会打 `[warn] ... 切到 ...`。
⚠️ 若必须切模型 → **全片重出**，别混着用。
⚠️ 出完用 `detect_watermark.py --dir $W/images/` 验一遍（实测 3 张全干净）。
