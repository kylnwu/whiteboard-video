# 自动墨迹分割会撞到的墙（结论存档）

> 2026-10-26 实测。目标：从一张白板图里自动找出「哪些区域是主体」。
> **结论：自动分割只能出初稿，最终区域必须由有视觉能力的 agent 看图后写死。**

## ⭐ 现行解法（已落地在代码里）

`scripts/merged_regions.py` 的 `detect_regions()`：
**先按固定布局切格子 → 在每格内做墨迹 bbox 检测 → 与格子取交集 + padding**。

⚠️ **为什么先切格子再找 bbox，而不是全图找连通块**：
合并模式下两个场景可能挨得近，全图连通块会把它们粘一起；
**格子是已知的**（布局固定）→ 格子内找 bbox 天然分开。

⚠️ **为什么不直接用格子当 region**：
渲染器按 region 分配笔触时长，格子比实际内容大 → 空白区空转 → 画面"卡住"。

⚠️ `borders=True` 时**内缩 5px**，排除 `draw_cell_borders()` 画的框线
（框线在格子边界上，不排掉的话 bbox 会变成整格 → region 失去意义）。

## ❌ 试过但行不通的四种 CV 方法（别再走回头路）

| 方法 | 为什么失败 |
|---|---|
| 连通块 + 聚类 | `MERGE_DIST_RATIO` 是两难：0.04 会把问号和扑克牌合并，0.012 会把同一主体的碎片分开。**没有万能值** ——「多近算同一个主体」是语义问题 |
| 列密度切缝 | 背景有竖线（窗框/柱子）时，切出来全是**贯通全高的竖条**，当 region 极糟 |
| 网格密度法 | 高密度背景列拉高均值 → 主体全被滤掉，只剩最大的一块 |
| 4/8 邻域网格合并 | 背景竖线让网格永远连通，**任何基于墨迹连通性的方法都会把主体粘一起**（实测 4x3/3x3/3x4/2x3 × 阈值 5%~13% × ratio 1.0/1.2 **全部返回 1 组**）|

### 根因：不要用 CV 硬解语义问题

上面四种方法本质都在问「哪几团墨迹是分开的」—— 但**「主体」是语义概念**：
窗框是背景、猫是主体，但它们的墨迹是**连着的**（猫坐在窗台上）；
三张扑克牌是三个元素还是一组？取决于叙事。
**任何纯像素方法都无法回答这些。**

## ⚠️ 米黄纸底不能用自适应阈值

`cv2.adaptiveThreshold` 的常数 `C=10` 是**按白底标定**的。
白板图底色 `#F5EBD7`（灰度≈235-246）套上去之后**整张纸被判成"暗"**。

实测症状：768x1344 的图只检测出 **3 个连通块**，最大的一个占满左边整条。

**正解**：用绝对亮度阈值，阈值从背景灰度动态推：

```python
def estimate_bg_gray(gray):
    # 背景是画面里最亮的那些像素（用百分位抗噪，不用均值——均值会被主体拉高）
    return float(np.percentile(gray, 90))

def ink_mask(gray):
    bg = estimate_bg_gray(gray)
    thresh = max(0, int(bg - 35))          # 纸底到墨迹的亮度差通常 > 40
    mask = (gray < thresh).astype(np.uint8)
    otsu_val, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu_thresh = 255 - int(otsu_val)
    if 0 < otsu_thresh < thresh:
        thresh = otsu_thresh
    return mask
```

实测：墨迹像素占比从「几乎全图」降到 **17.8%**，正常。
⚠️ **90 分位不是中位数** —— 画面大面积是纸底，90 分位更接近真实纸底色。

## 上游 `render_annotation_preview.py` 的跨平台 bug

上游写死了 Windows 字体路径 `C:/Windows/Fonts/msyh.ttc` → **Linux 上必然 OSError**。

修法：按优先级探测，找不到退回 `ImageFont.load_default()`（不崩，
标签可能显示成方块，但预览框和编号仍然正确）：

```python
candidates = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    # 再扫 /usr/share/fonts 等目录找 *CJK* / *wqy* / *NotoSansSC*
]
```

⚠️ **预览图是标注的验收工具**，它崩了整个「标注 → 复核」循环就断了，所以必须先修。

## ⚠️ 出图会自己长出文字

同一张测试图里，三张扑克牌上有 "A" 字母 —— 违反「绝对禁止文字」的规范。
⚠️ **出图后必须人眼检查**。负向提示词能降低概率，但消不掉。
