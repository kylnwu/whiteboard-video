# 常见陷阱速查表

> 从 `SKILL.md` 拆出（原 §常见陷阱速查）。SKILL.md 只留指针，深度内容在这里。
>
> **方法论级规则见 `references/pipeline-invariants.md`**（通用不变量，与具体文案无关）。
> 本表是**症状级速查**：症状 → 根因 → 修法。
> **生产事故一律归到这里，不要按日期另开文件** —— 日期文件名会让 skill 退化成事故堆。

## 常见陷阱速查

| 症状 | 根因 | 修法 |
|---|---|---|
| 音画差 10-20 秒 | 对齐器的锚点被挪用 / 目标函数用全局比例 | 锚点绑定自己的边界 + 用段内字数比例（§B4）|
| 某幕只分到 3 秒 | 段内字数 off-by-one | `[w_lo:bound]` 不是 `[w_lo:bound-1]`（§B4）|
| 某幕字/秒 < 3 或 > 8 | 对齐或分幕有问题 | render 前先跑体检（§B6）|
| 成片末尾有静止画面 | 音频延迟每幕都加了 | 延迟只在第一幕加（§B2）|
| 画面主体是一条细带 | 缺 `composition` / 构图写「两侧留空」 | 加 composition + 跑 check_composition（§C6）|
| 主体被压小 | panel 是方图 | 复用前跑 check_panels_size（§C7）|
| 画面出现竖排日文 | 提示词写了否定句 | 否定词全放 negative_prompt（§C5）|
| 出了真人脸 + 真实手 | 风格模板没加人物硬约束 | `build_style_prompt()` 的全局硬约束（§C3）|
| 画面变成幼儿园感 | palette 高饱和全被用上 | 限定「at most TWO muted accents」（§C3）|
| 渲染出来是空白 | 深底风格，阈值找不到主体 | 浅底 + 深主体，load_templates 硬拦（§C3）|
| 画面彩色但画布米黄 | 换风格只改了一处 | 出图/拼贴/渲染三处同步（§C3）|
| 笔尖周围一大块黑 | clean_hand 用了 IMREAD_COLOR | 必须 IMREAD_UNCHANGED（§E8）|
| **改了 `target_hand_height` 没反应** | frozen dataclass | `dataclasses.replace()`（§E7）|
| **改了函数签名就崩调用点** | 新参数插在中间 → 位置参数整体错位 | 新参数加在**末尾** + 调用处用关键字传参（§0 纪律 8）|
| **边框和画的边缘对不齐** | 按固定格子画框 → 模型画的内容穿出框线 | 边框**默认关闭**；要开就按内容 bbox 画（§E6.8）|
| 输出只有 600×1080 | 直调渲染器时漏了 `--cap-long-edge` | 传 1920（`wb.py render` 默认已是 1920）（§E9）|
| 某幕视频比音频长 | 手写 durationMs 超预算 | annotate 会钳制（§E10）|
| 成片里混进旧图 | `--reuse-panels` 复用了上轮素材 | 验新鲜度（§E11）|
| **像素体检全过，人眼却全判不合格** | 墨迹/笔画/对比度/完整度量的是「碎片与形状」，量不出「线够不够粗」「像不像」 | 四层验收：L0 参照系 + L1 硬红线 + L2 基线 + **L3 裁 1:1 人眼**（§E6.11e）|
| **修「稀疏」改成「满页排线」，线反而变细** | 排线挤掉轮廓线 → 墨迹涨 4 倍、线宽中位 3.82px→2.34px、细线占比 8%→53% | 正解是「少而准」：轮廓主导 + 排线减量 + 色板定死（§E6.11e 铁律 2）|
| **各格颜色不统一、时有时无** | 每格涂色量随机（实测极差 5~54%）| `ONE fixed palette of exactly three accent colours` + `COLOUR BALANCE: every cell gets a comparable amount of colour`（§E6.11e 铁律 2）|
| **人物脸全空** | 全局约束 `simplified silhouettes with **no facial features**` = 命令模型别画脸 | 改成真人比例 + 真实五官（禁「照片级」，不是禁「脸」）（§E6.11e 铁律 3）|
| **人物太卡通（点眼睛圆脸）** | 去掉「不画脸」后直接跳到「加卡通脸」 | 下一步是「加真人脸」，不是「加卡通脸」（§E6.11e 铁律 3）|
| **整轮白干：一直在错的风格类型里调 prompt** | 没先确认用户认可的成片用哪套画法（底色一测就知道）| 选风格前先底色反推标杆画法（§C2 + §E6.11e 铁律 1）|
| **拿成片数值卡源图** | 渲染器把源图的墨重绘成笔触，两者不是一个量纲 | 源图只看画法，成片才量墨迹/线宽（§E6.11e 铁律 4）|
| **抽帧拿到「3 笔 / 0.4% 墨迹」的怪数据** | 抽到动画刚起笔的瞬间 | 抽**末帧**（画完态）当基线（§E6.11e 铁律 4）|
| **`wb.py images --only-scenes 1` 照样全刷** | `--only-scenes` **只在 render 阶段生效**，images 阶段忽略它 | 用 `scripts/redo_scenes.py --scenes 1`（§E6.11e）|
| **对比实验把正式目录的图覆盖了** | 变体直接写进 `images/` | 变体输出到独立目录 + 立刻备份到 work 目录 + **把绝对路径给用户**（§E6.11e）|
| **渲染报 `KeyError: 'reveal'`** | 手搓的 annotation.json 缺 `reveal`/`handPath` 时序字段 | 照正式 `scene-*.annotation.json` 的结构补全 11 个字段（§E6.11e）|
| 提示词条数不匹配 | 后续阶段重建了分镜，幕数漂移 | 锁 targetScenes，不重建（§A5）|
| 分幕漏句 / 断层 | agent 写的锚点没覆盖全文 | 脚本会直接报错并给候选句（§A1）|
| 某幕 40 秒塞不下画面 | 语义分幕时没看时长 | plan 会做时长体检，按提示拆（§A2）|
| 重建分镜后幕数变了 | 重建时没带 sceneSpecs | agent 分幕定义要存进 storyboard.json 并复用（§A1）|
| publish 后分镜全乱 | 忘了带 --final，mode 回落默认 | mode 从 storyboard.json 读（§F3）|
| 产物目录编号撞车 | 没扫目录实况 | 扫目录 + 水位文件取大者（产物节）|
| 409/404 at token-plan | 端点漏了 `/api/v1` 或 size 写成 9:16 | 见「出图端点与尺寸」（§配置节）|
| batch 行格式错误 | 合并 prompt 里有换行，把 spec 拆断了 | 写 spec 前 `" ".join(prompt.split())` 压成单行（§E6.4）|
| 合并图 region 定位不准 | 模型没把场景画在格子里 | 出图人眼检查；region 会贴格边（§E6.5）|

| **原图好看但渲染出来是断线鬼影** | 渲染器认墨迹用 `adaptiveThreshold` + `thresh_map < 10`（灰度局部对比），浅铅笔线认不出 | 合并模式加 `MERGED_QUALITY_EXTRA`（给像素宽度+颜色深度+禁止项）；验收看**渲染器墨迹占比 > 3%**（§E6.7b）|
| **合并模式没有阴影/色彩** | `SOLID_FILL_BAN` 含 "solid color mass" 会把色块一起压掉；负向词里的 "heavy shading" 会压掉排线 | 合并模式用 `MERGED_FILL_BAN`（只禁整个人涂实心）+ 负向词放开 shading（§E6.7b）|
| **加了安全区约束后画质腰斩** | 留白区写了 "no lines / no borders" → 否定「粗黑轮廓线」和「Clear cell boundaries」，模型弱化线条 | 留白只用正面表述（"stays as blank paper"）；安全区约束只说一次（§E6.8）|
| **内容被平台 UI 遮住** | 合并模式铺满 1080×1920，顶部/底部都贴边 | 安全区顶 220 / 底 288；prompt 比例约束 + `fit_to_safe_zone` 兜底（§E6.8）|
| **让 prompt 画格子边框 → 模型不画 + 画质掉** | 边框指令稀释「粗黑轮廓线」和「环境细节」，墨迹占比 6.30%→5.59% | 边框改由 `draw_cell_borders()` 脚本画（§E6.8）|
| **画框后 region 变成整格** | 框线在格子边界上，被 `ink_bbox_in` 当成墨迹 | `detect_regions(borders=True)` 内缩 5px（§E6.8）|
| **合并模式跑墨迹体检报「贯穿线」** | 脚本画的格子框（1040px 宽）被贯穿线判定误报 | `check_ink_render.py --ignore-cell-borders` 剔掉框线再判（§E6.8）|
| **提示词里出现「no lines / no borders」** | 否定式措辞会**否掉别的正向指令**（粗黑轮廓线、Clear cell boundaries）→ 墨迹占比腰斩，且肉眼审原图看不出来 | 改用正面表述（"stays as blank paper"）；改完跑 `check_prompt_negatives.py`（§C5）|
| **每次出图都拿默认素描测** | 自动选型一直在跑（`work/style.selected.json`），拿默认风格测等于测错对象 | 先读 `style.selected.json` 确认选中哪套（§C2）|
| **合并/拼贴的安全区对不上** | 两边各写一套常量会漂移 | 拼贴模式从 `merged_regions` 导入 `SAFE_TOP/SAFE_BOTTOM`（§E2）|
| **batch 文件没有有效条目** | batch 解析用 `startswith("#")` 判注释，把 `## Image Specifications` 开头的 prompt **整条当注释丢掉** | 注释判定改成「整行都是 # 才算注释」（§E6.9）|
| **背景归一化 ValueError: invalid literal for int() 'D7'** | hex 颜色按**十进制**解析（`int(h[4:6])`），`#F5EBD7` 的 B 分量是 `D7` | 改 `int(h[4:6], 16)` + 长度校验（§E6.9）|
| **合并模式模型不画多格 / 画成一团** | `NEGATIVE_PROMPT` 里有 `multiple panels, triptych, collage, storyboard, comic strip, grid layout, tiled` —— 在合并模式下这些词**正是要什么**，等于自己否定自己 | 合并模式用独立负向词 `MERGED_NEGATIVE_EXTRA`（§E6.9）|
| token-plan 额度耗尽（429）| 套餐配额按月，会整批失败 | 错误信息里带重置时间，**别重试**；要立刻出图走付费通道（§E6.7）|
| **合并模式首出图太淡（墨迹 2%）** | 模型出图随机性极大（同一 prompt 重出能差 5 倍）| 出图后跑 `check_ink_render.py`，不达标的幕用 `redo_scenes.py` 重出（§E6.11）|
| **「墨量不够」用像素占比判断 —— 判断不出来** | 占比分母含大片留白，占比最高的幕视觉可能最空 | 「淡」看**线条笔数**，「重」看**墨迹面积占比**（§E6.11c）|
| **体检 12 张全过，但成片轮廓不清** | `check_ink_render.py` **默认不带 `--min-strokes`**，只查占比 | 体检命令**必须**带 `--min-strokes 1500`；`wb.py render` 已有自动闸门兜底（§E6.11bis）|
| **拿线条数判「太重」，一次误杀十几张好图** | 笔画粗的图笔数多但占比不高（实测 7089 笔 / 6.12% 视觉完全清晰）| 「重」只看**墨迹面积占比**（>10%）；线条数只判「淡」（§E6.11c）|
| **重出时选了最重的那一版** | 择优规则是「取笔数最高」→ 越重越远 | `redo_scenes.py` 择优 = **最接近靶心 6.5% 墨迹占比**（§E6.11c）|
| **重出的图底色和其余幕不一致** | `redo_scenes.py` 没传 `--style` → 回退默认 `wb-sketch-cream` | **必须显式传 `--style <style_id>`**（§E6.11c）|
| **分幕数对不上（给 40 应有 1）** | `prompts` 阶段拿 **storyboard 的幕数**比对 entries 条数，storyboard 还是旧的 | 顺序 **plan → prompts → voice → images**（§E6.12）|
| **为重出几幕把整条 images 重跑** | `wb.py images` 只能全量重出 → 浪费额度 + 好幕被随机结果覆盖 | `scripts/redo_scenes.py --scenes ...` 只重指定幕（§E6.11bis）|
| **成片底色一半米黄一半淡绿** | 合并模式底色只看 `--style-template`，自动选型时回退成默认米黄 | 底色取 `resolve_style()` 的 `tpl["background"]`（§E6.11）|
| **报「panel1 缺 composition」36 条** | `prompts.source.json` 漏了 `"_schema": 2` → 静默走 v1 校验 | 加上 `"_schema": 2`（§E6.11）|
| **报「缺「抖音」的内容」** | `platform.source.json` 用了英文平台键 | 键名必须是中文：抖音/视频号/小红书/朋友圈（§E6.11）|
| **`--mode agent` 报 invalid choice** | `--mode` 的合法值只有 `sentence/duration/paragraph/target/final`；agent 语义分幕的入口是 **`--scenes <file>`** | 用 `--scenes`，且没有 `--scenes-source` 这个参数名（§A8）|
| **images 报「缺 durations.json」** | `images` 依赖 `voice` 阶段的产物 | 顺序 plan → voice → images；前两步不花图额度（§A8）|
| **prompts 校验报「key_action 不在文案里」** | 写了概括词（如「评论区还是分不清」） | 改成原文里出现的字串（如「搞不清楚」）（§A8）|
| **长文案跑完全部幕才发现风格不对** | 跳过了「先看一屏」 | 三闸门：方案 → 单幕样片 → 全量（§A8）|
| **成片里一帧笔尖手都没有** | 渲染时加了 `--bare-tip`（关笔尖手）| 该开关已从 vendor + wb.py 删除；**默认参数即定稿，不许自加改变画面的参数**（§I3）|
| **某一幕整幕退化成劣质线稿** | 格级提示词写了「细线淡彩」，与全局「粗墨线浓郁平涂」冲突，模型跟了格级 | 全局风格只定义一次，格级只能加强不能改写；`auto_audit.py` 扫冲突（§I1）|
| **画面角落出现 "PANEL 1"** | 模型自发加漫画格标，正向写 no captions 压不住 | 正向点名禁止 + 同步进负面词（§E6.9）|
| **老人被画成穿白大褂的医生** | `character_sheet` 里「老人 + 医院」语义触发 | 模板层全局禁医生制服；格层指定日常便装（§C3）|
| **罐子/海报上出现乱码文字** | 模型默认给道具加标签 | 模板层正面声明「物件表面空白无字」（§C3）|
| **人物站在秤旁边而不是秤上** | 提示词写 `standing beside`（beside = 旁边）| 用空间关系锚点：`standing ON the platform` + `both bare feet on the platform`（§E6.8）|
| **改了配音后有几幕字/秒飙到 19+** | 沿用了上一轮的时间轴文件（timeline / clause_timeline / scene_bounds）| 改配音 → 下游时间轴全部作废重跑（`check_pipeline.py --freshness`）（§I2）|
| **配音接口报超时（300s 上限）** | 文案零空行 → 按空行分段退化成单段 | 按「整幕合并」分组，段落末 = 幕末 = 精确锚点（§B4）|
| **墨迹闸门把彩色平涂图全判超标** | 10% 纯黑像素阈值是给黑白线稿定的 | 闸门按风格标定；彩色平涂用 `--skip-quality-gate` + 人工抽帧（§E6.11c）|
| **三格一起长出来，没有逐格揭示** | 合并图没跑 4 步后处理，自动标注把整图当 1 个元素 | 合并模式出图后必跑 4 步后处理再 annotate（§E6.9）|
| **报 `negative_prompt should be a valid string`** | `NEGATIVE_PROMPT` 隐式拼接多了一个尾逗号 → 静默变成 tuple | 改完字符串常量立刻断言类型 + 穷举调用分支（`check_pipeline.py --constants`）（§I7）|
| **封面做成了某一幕的 9:16 画面** | skill 里同时有两条封面路线，跑了 `wb.py meta` | 封面只走卡片路线（`make_cover_cards.py`）；「拿一幕当封面」已整条删除（§E6.14）|
| **打开 video-all.mp4 发现没声音** | 那是 mux 中间产物 = 纯视频轨，音频单独叠 | 交付物只在 `work/outputs/`（`check_pipeline.py --deliverables`）（§I4）|
| **publish 把新成片写进了带 _STALE 后缀的目录** | publish 按 manifest 指纹复用目录，不看目录名 | 交付目录不要改名加后缀（§F3）|
| **封面卡片被放进了另一个项目的交付目录** | 用 `ls -dt \| head -1` 猜目录 | 用工具实际打印的路径，不要用 shell 猜（§F3）|
| **分幕补音轨后每幕长 0.15s，累计差 2.5s** | 把 mux 的全局 150ms 延迟算进了每一幕 | 分幕音频直接取 `[start,end]`，长度精确等于该幕视频时长（`add_scene_audio.py`）（§B2）|
| **成片出现两条音轨** | 分幕带音轨后 concat 把音轨也拼进去了 | `_concat_video()` 固定 `-map 0:v:0 -an`（§B2）|
| **像素模板匹配查不出笔尖手** | 匹配到的不是手（无手版相关度 0.365 vs 有手版 0.373）| 内容检测优先用产出方的自证（sidecar）；像素法必须双向标定（§I5）|
| **预算闸门报超限，我改了检查器让它通过** | 把「超限」当成了「闸门错了」 | 🚨 超限只有一个动作：**压缩内容**；阈值写成常量、CLI 只能收紧；改闸门和提交被检查内容不能同一轮（§I14）|
| **预算闸门和生产路径报的长度对不上** | 闸门自己拼 prompt，和生产路径参数不同 | 闸门与生产路径共用同一构造函数 + 同一预算公式（§I15）|
| **一个检查器说「可以出图」，另一个说「签字失效」** | 两个文件各写了一套指纹算法 | 一套算法一个字段；`approve_prompts` 直接 import `check_approval.compute_fingerprint`（§I16）|
| **改了第 17 幕提示词，第 1 幕的签字仍然有效** | 指纹只覆盖第 1 幕，而实际送出去的是 17 幕 | 指纹覆盖范围 = 用户实际批准的范围（批一批 = 全部格）（§I16）|
| **压缩后核心语义整句消失** | 压缩器按词表打分，词表外的句子得分 0 被整句跳过 | 词表要覆盖通用视觉元素词 + `min_keep` 兜底 + 断链修复 + 压缩后跑要素 diff（§I13.1）|
| **压缩后比压缩前还长** | 「保首句」策略无上限，首句超长时硬塞 | 首句保底要有上限，超了整段丢弃（§I13.1）|
| **关系/替换元素没画出来（两个头像框并排，没有箭头）** | 关系描述放在长句末尾被稀释，缺位置/形状锚 | 位置锚 + 形状锚 + 方向锚 + 独立大写分句（§visual-prompt-authoring）|
| **核心概念写进了 prompt 但画面里没有** | 概念只写在 `meaning`/`why`/`intent`（不进 prompt）| 核心概念必须在 `subject` 里有可见载体；问「模型读得到吗」（§visual-prompt-authoring）|
| **图出了，agent 掉线，用户不知道图在哪** | 回执只由 agent 口述，agent 一断线产出物就成了孤儿 | 产出脚本自己输出**绝对路径**并写 `last_result.json`（`notify_adapter.py`，`gen_image.py` 挂钩）（§I21）|
| 改 `design_v2.py` 后整格 prompt 语法崩 | 用 index 定位再切片，把 dict 闭合和下一格的 `dict(`/``subject=`` 一起吃掉 | 整串替换 + `ast.parse` + 立刻跑生成器（见下节）|
| **对照表只有每格的原文片段，用户说「没原文案怎么对照」** | 表格只给「结果」（片段），没给「原文→幕→格」的对照链 | 表格顶部输出完整原文案（按幕切分 + 每幕标第 N~M 句），`make_review_table.py` 已内置 |
| **本地生成了对照表就自己登记审批，用户压根没看到** | 把「生成文件」当成「用户审过」；闸门只校验指纹不校验「展示给用户了吗」 | 对照表必须落盘 `work/review/` 并由 `notify_adapter.py` 输出路径、AI 展示给用户；审批 quote 只能是用户**对着这张表**说的话（§review-table-and-annotation）|
| **画面里凭空出现巨大刻度盘/秤/机械** | `environment` 只写「是什么场景」没写「什么东西」，模型自己填了个大件 | 场景写具体可数物件（摊车/蒸笼塔/布篷/砖墙）+ `must_not_include` 列禁大件（§review-table-and-annotation）|
| **图里有个方块用户看不懂** | 抽象几何体（空白标签卡/空方框）承担了解释功能 | 换成具象物（小碟子+油条+箭头）+ 用 `scripts/overlay_labels.py` 叠中文标签（带引线）|
| **中文标签全飞到别的格** | `merged_grid_cells()` 返回 (x0,y0,宽,高)，被当成 (x1,y1) ⇒ 格3 高度算成负数 | 显式转 `(x0,y0,x0+w,y0+h)`；合并图布局是「上排 2 格竖 + 下排 1 格横整宽」不是竖排 |
| **让模型写中文 → 满屏乱码** | 提示词里要求写字（模型画中文必糊，道具印刷字也糊）| 模型只画具象图，中文标签出图后用 PIL 叠加（`overlay_labels.py`）|
| **语义闸门报「取出体外/割切」类词但画面没切割** | R6 是子串匹配：chopsticks/sliced/surgical 都是无辜命中 | 改措辞（chopsticks→wooden eating sticks、sliced→whole、surgical→plaster），**不改闸门** |
| **一批出多幕，后一幕报「资源清单已变化」** | 第 1 幕落盘改了清单指纹 ⇒ 后续幕凭据过期（不是随机故障） | **已自动修**：`probe_scene.py` 批量循环 `finally` 里刷指纹（§I26）；兜底：`version_dir.py approve`|
| **用户定稿图进 annotate 后每幕只有 1 个元素** | 跳过 images 阶段 ⇒ 没有 `elements.json` ⇒ 整幕一笔画完无逐格揭示 | 跑 `scripts/fix_elements.py` 补 elements.json → 重跑 annotate（§I27）|
| **新鲜度闸门报 `script.para.txt — 不存在`（但配音已在）** | 配音阶段的中间产物没落盘 | 从 `script.txt` 按空行分段重建，并核对段数与 durations.json 的字数一致（§approved-images-handoff）|
| **墨迹闸门把彩色平涂图全判超标** | 10% 上界是给黑白线稿标的（基准 5.83~7.31%），彩色平涂天然重 | 先量**改动前备份**判定是「阈值不适配」还是「内容真坏」；前者 `--skip-quality-gate` + 人眼抽帧（§I25）|
| **闸门提示说「线条笔数 < 1500」但笔数其实很够** | 提示文案指错指标：拦的是**墨迹占比 > 10%**，笔数只判「淡」 | 去检查器里读实际判据，不读它打印的提示（§I25）|
| **给一眼能懂的画面加了中文旁白被退回** | 观众看炒油锅就懂，不需要解说 | 只给抽象示意图 / 看不懂的方块 / 需区分的相似物件加标（§chinese-label-overlay §5）|

---

---

## ⚠️ `execute_code` 报 `FileNotFoundError` 但文件明明在（**2026-12-11 两次**）

**现象**：`execute_code` 里 `open(path)` 抛 `FileNotFoundError`，
但同一个路径用 `terminal` 工具 `ls` **明明存在**。

**实例**：
- 12-11 12:48：`ls work/outputs/` 报目录不存在 → 几秒后又能看到（内容完好）
- 12-11 13:0x：`open('scripts/check_pipeline.py')` 报不存在 → terminal 里文件在（17KB）

**根因**：`execute_code` 的 kernel 进程持有**过期的目录视图**（长驻进程 + 路径缓存）。
不是文件被删、不是权限问题、不是 mount 问题。

**处理规矩**：
1. **看到"文件不存在"先 `terminal` 复核**，别急着下"被删了"的结论。
2. **改文件优先用 `terminal` + `python3 - <<'PYEOF'`**（干净环境），或用 `patch` 工具。
3. 同类已知问题：execute_code 里跑项目 venv 的 pytest 会假失败（`PYTHONPATH` 污染）
   —— 也是同一个成因族（execute_code 环境 ≠ terminal 环境）。

**⚠️ 代价**：我在 12:48 因为这个假警报，差点以为整批产物被 curator 删了，
白花了十几分钟排查。**先复核，再判断。**

⚠️ **这个假警报在 12-11 当天又出现 3 次**（terminal 里的 python 报
`prompts.source.json` 不存在、`ls` 同时显示文件在且 179KB）。
⇒ **同一路径反复报不存在时，不要只重复同一句命令** ——
换一种读法交叉验证（`ls -la` 看大小和 mtime、`os.path.exists()`、
换解释器、换工作目录），确认真伪再继续。
⇒ **反复出现时**不要开始怀疑“文件被删了”，也不要因此去建备份/回滚 ——
先交叉验证。真被删和看不见，两条命令的结果是完全不同的。

---

## ✂️ 改 `design_v2.py` 这类**结构化生成脚本**：只用整串替换，绝不用 index 切片

**现象**：替换一个字段后，`design_v2.py` 报
`SyntaxError: keyword argument repeated: action` 或
`closing parenthesis ')' does not match opening parenthesis '['` —— 整格 prompt 崩掉，
而报错行号指向的地方跟真正的错误点无关。

**根因**：用 `s.index(...)` / `s.find(...)` 定位再切片替换，**边界落在字符串内部的 `",` 上**：

```python
i = s.index('visual_analogy="…')          # 起点在字段名
end = s.index('",', i) + 2                 # ⚠️ 终点在「值」的结尾
s = s[:i] + new + s[end:]                  # ⇒ 漏掉了后面的 `),\n  dict(\n   subject=…`
```

⇒ **吃掉的是「下一个 panel 的 `dict(` 与 `subject=` 两行」** ⇒ 语法错在**远处**，
排查成本极高（本次靠从备份整体重建那一格才修好）。

**修法**：

1. **整串替换**：`old = '完整原文片段'` → `s.replace(old, new, 1)`。
   `old` 要**长到唯一**（前后各带一个字段名）。
2. 改完立刻 `ast.parse(text)` —— 语法错当场暴露，不留到跑生成器时。
3. 再跑一次生成器（`python design_v2.py`），确认写出的 `prompts.source.json` 格数对。
4. 改生成脚本前先 `cp` 备份；出了事**从备份整体重建那一格**，不要手工补洞。

⚠️ **为什么 index 定位省不了多少字**：它把「边界在哪」从**声明式**降级成
**隐式的字符位置猜测** —— 原文里一旦出现同类 `",`（中文引号 / 嵌套引号 / f-string），
边界就错，而且**不报错**。

⚠️ **同类通则**：任何「按位置切一段文本再拼回去」的编辑，在**代码文件**上都是高危动作。
改代码 = 完整字符串 + 解析器校验 + 跑一遍生成器。
