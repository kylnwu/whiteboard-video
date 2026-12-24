# ✏️ whiteboard-video

**把一段口播文案，变成一条「白板手绘」风格的竖版短视频。**

![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)
![Output](https://img.shields.io/badge/Output-9%3A16%20MP4-orange.svg)

暖米黄纸底、深灰线稿、一支笔尖沿着笔迹**一笔一笔画出来，再慢慢上色**——
不是图文轮播，不是模板转场，而是「有人在你面前把这张白板画出来」的讲解感。
输入一段文字，输出成片、封面和发布文案。

---

## 一眼看懂它做了什么

```
口播文案（.txt）
   │
   ├─ ① 切句 + 克隆音色配音 ── ffprobe 量出每句真实时长
   ├─ ② 按真实时长分幕 ──────── 每幕只讲一个意思，画与话严格对齐
   ├─ ③ 逐幕生成线稿插图 ────── 暖米黄纸底 + 深灰线稿，人工审图确认
   ├─ ④ 识别墨迹与笔顺 ──────── 自动排出每一笔的揭示时序
   ├─ ⑤ 渲染手绘动画 ────────── 笔尖沿墨迹描绘 → 上色
   └─ ⑥ 合成交付 ───────────── 9:16 成片 + 无字封面底图 + 标题/简介/标签
```

**一次产出**：`成片 MP4` · `封面图` · `标题 / 简介 / 标签`，可直接发布。

---

## 它和普通「图文转视频」有什么不一样

| | 普通图文/模板视频 | whiteboard-video |
|---|---|---|
| 画面节奏 | 按字数估算，容易错位 | **ffprobe 量真实配音时长**，笔画到哪、话说到哪 |
| 呈现方式 | 淡入淡出 / 整图切换 | **笔尖沿笔迹一笔一笔画出**，再上色 |
| 出图控制 | 生成即采用 | **探针 + 人工审图闸门**，每幕都要你点头才继续 |
| 视觉一致性 | 每幕风格漂移 | 固定暖米黄纸底 + 深灰线稿 + 风格参考图约束 |
| 运行环境 | 常常绑死某个系统 | **Win / macOS / Linux 自动探测依赖**，自带离线体检 |

四个设计原则，也是它最值钱的地方：

1. **时长是量出来的，不是估的** —— 先合成音频、再用 `ffprobe` 测真实时长，然后才排分镜时间轴。
2. **笔画跟人声对齐** —— 白板画到哪一句，取决于人正好说到哪一句，而不是一个固定秒数。
3. **不跳过人的确认** —— 提示词、第 1 幕探针、每幕成图都有审批闸门，AI 不会自己判「合格」就往下跑。
4. **装完就能自检** —— `wb.py --doctor` 离线检查 Python / 字体 / 依赖 / ffmpeg / 图片资源；缺依赖自动安装，pip 源挂了自动回退官方 PyPI。

---

## 适合拿来做什么

| 场景 | 输入 → 输出 |
|---|---|
| **健康 / 医学科普** | 「为什么血压早上更高？」→ 60 秒手绘讲解 + 无字封面，可自行叠加「科普 · 不代替医生诊断」 |
| **知识口播 / 涨知识账号** | 「为什么有些短视频前三秒就划走？」→ 逐幕拆解的竖版白板动画，不用出镜、不用剪辑 |
| **课程与培训切片** | 一页讲义 / 一段讲稿 → 一笔一笔画出来的概念动画，适合课前导入或课后复盘 |
| **产品与流程讲解** | 复杂流程口播 → 线稿逐步揭示，观众跟着笔尖理解每一步 |
| **公众号 / 长文改视频** | 已有文字稿直接复用 → 一份稿子同时发图文和短视频，不重复写脚本 |

> 无字通用封面底图（1080×1440）已去掉固定文案与署名，标题、免责声明可按每条内容自由叠加。

**合规提醒**：声音克隆只用于你自己的声音，或已取得声音主体的书面授权；医疗、金融等专业内容请自行核对表述并加上必要提示。

---

## 快速开始

### 1. 环境要求

| 依赖 | 必需 | 官方下载 / 一键安装 |
|---|---|---|
| **Python ≥ 3.10** | ✅ | https://www.python.org/downloads/ · Win `winget install -e --id Python.Python.3.12` · macOS `brew install python@3.12` · Ubuntu `sudo apt-get install -y python3 python3-venv python3-pip` |
| **ffmpeg + ffprobe** | ✅ | https://ffmpeg.org/download.html · Win 静态包 https://www.gyan.dev/ffmpeg/builds/ 或 `winget install -e --id Gyan.FFmpeg` · macOS `brew install ffmpeg` · Ubuntu `sudo apt-get install -y ffmpeg` |
| **中文字体** | ✅ | Windows 微软雅黑 / macOS 苹方自带；Linux `sudo apt-get install -y fonts-noto-cjk`；可用 `WHITEBOARD_CJK_FONT` 指定 |
| **bun** | 仅 `--use-baoyu` | https://bun.sh · `winget install -e --id Oven.Bun` · `curl -fsSL https://bun.sh/install \| bash` |
| **两把 API key** | ✅ | 出图：阿里云百炼 TokenPlan 网关 key（`sk-sp-...`）；配音：DashScope 付费 key（`sk-...`）+ CosyVoice 克隆音色 |

> 渲染有 PyAV 兜底，但**音频拼接与 `ffprobe` 测真实时长**必须有系统 ffmpeg/ffprobe。
> 完整判定树与故障处理见 [`references/setup-guide.md`](references/setup-guide.md)。

### 2. 安装后四步

```bash
# ① 离线体检（不花钱、不联网，缺什么一目了然）
python scripts/wb.py --doctor

# ② 建虚拟环境并装齐 7 个 Python 库；末行输出 ENV_PY，后续命令都用它
#    默认 pip 源不可用时自动回退官方 PyPI https://pypi.org/simple
python scripts/prepare_env.py

# ③ 补齐 4 张外置图片资源（按 manifest 落回原路径并校验 SHA-256）
python scripts/fetch_assets.py --check
python scripts/fetch_assets.py --base-url <资源根 URL>   # 或设 WHITEBOARD_ASSETS_BASE_URL

# ④ 复检 + 复制配置模板，填两把 key
python scripts/wb.py --doctor
cp templates/config.template.json ~/.whiteboard-video/config.json
```

### 3. 安装路径与引用方式

- 虚拟环境默认在 `<skill目录>/.venv`，可用 `WHITEBOARD_VENV=<绝对路径>` 改位置；
  Windows 解释器 `<skill目录>\.venv\Scripts\python.exe`，macOS/Linux `<skill目录>/.venv/bin/python`。
- 第 ①② 步用系统 `python` 仅作引导；**之后所有流水线命令必须用 `prepare_env.py` 末行输出的 `ENV_PY`**：

```powershell
# Windows PowerShell
$env:ENV_PY = "<skill目录>\.venv\Scripts\python.exe"
& $env:ENV_PY scripts/wb.py plan --text-file script.txt --work work/demo
```

```bash
# macOS / Linux Bash
ENV_PY="<skill目录>/.venv/bin/python"
"$ENV_PY" scripts/wb.py plan --text-file script.txt --work work/demo
```

- 脚本内部一律以 `Path(__file__).resolve().parent.parent` 定位根目录、以 `sys.executable` 调子进程 ⇒
  **整个目录搬迁或改名都不影响引用**，但不要单独拷出某个 `.py`。
- ffmpeg：Win `winget install -e --id Gyan.FFmpeg` 或解压到 `C:\ffmpeg` 并把 `C:\ffmpeg\bin` 加入 PATH（`where ffmpeg` 验证）；
  macOS `brew install ffmpeg`；Linux `sudo apt-get install -y ffmpeg`。
- 配置文件 `~/.whiteboard-video/config.json`（`WHITEBOARD_CONFIG` 可覆盖），产物在 `<skill目录>/work/`。

`config.json` 结构（**两把 key 严格分离，不可混用**）：

```json
{
  "image": {
    "api_key": "sk-sp-...",
    "base_url": "https://token-plan.cn-beijing.maas.aliyuncs.com",
    "model": "qwen-image-3.0-pro"
  },
  "tts": {
    "api_key": "sk-...",
    "model": "cosyvoice-v3.5-plus",
    "voice_id": "cosyvoice-v3.5-plus-<你的音色名>-<hash>"
  }
}
```

音色也可写成 `voices.json`（模板见 `templates/voices.template.json`），放到 `userdata/voices.json` 或
`~/.whiteboard-video/voices.json`，用 `active_voice` 指定当前音色。所有凭据支持环境变量覆盖：
`BAILIAN_TOKEN_PLAN_API_KEY` / `DASHSCOPE_API_KEY` / `WHITEBOARD_VOICE_ID`。

**`voice_id` 怎么获得？** `cosyvoice-v3.5-plus` 不支持系统音色，必须先创建自定义音色：

```bash
python scripts/voice_setup.py --list                            # 查已有音色
python scripts/voice_setup.py --audio ref.wav --prefix myvoice  # 10~20 秒本人朗读音频复刻（CosyVoice 免费）
# 或不用录音：python scripts/voice_setup.py --design \
#   --voice-prompt "沉稳的中年男性，音色低沉浑厚" \
#   --preview-text "各位听众朋友们大家好，欢迎收听本期节目" --prefix announcer
```

也可以在百炼控制台「声音复刻 / 声音设计」零代码创建后复制 `voice_id`。参考音频规格、录音建议、
控制台点击路径与 418 排障详见 [音色创建指南](references/voice-creation-guide.md)。

### 4. 跑第一条视频

```bash
# 写一段 UTF-8 文案
cat > script.txt <<'EOF'
你有没有想过，为什么有些人的短视频一看就划走？
因为前三秒没抓住人。
EOF

# 先不花钱验证分镜
python scripts/wb.py plan --text-file script.txt --work work/demo

# 一条命令跑完全流程（plan → voice → prompts → images → annotate → review → render → mux）
python scripts/wb.py all --text-file script.txt --work work/demo
```

**推荐分阶段运行**（出图要花钱，每步之间可以确认）：

```bash
WORK=work/demo

python scripts/wb.py plan    --text-file script.txt --work $WORK   # ① 分镜（不花钱）
python scripts/wb.py voice   --text-file script.txt --work $WORK   # ② 配音 + 量真实时长

cp templates/prompts.source.json $WORK/prompts.source.json          # ③ 写提示词并校验
python scripts/wb.py prompts --text-file script.txt --work $WORK
python scripts/check_semantic.py --work $WORK

python scripts/probe_scene.py --work $WORK --scene 1                # ④ 第 1 幕探针 → 用户确认
python scripts/check_approval.py --work $WORK --approve \
    --confirmed-by "用户" --quote "用户确认时的原话"

python scripts/wb.py images   --text-file script.txt --work $WORK   # ⑤ 批量出图
python scripts/wb.py annotate --text-file script.txt --work $WORK   #    标注
python scripts/wb.py render   --text-file script.txt --work $WORK   #    渲染
python scripts/wb.py mux      --text-file script.txt --work $WORK   #    合成

python scripts/wb.py publish --work $WORK                           # ⑥ 封面 + 发布文案
```

> ⚠️ 除 `cover` 外所有 `wb.py` 阶段都要求 `--text` 或 `--text-file`；
> `--scenes` 是 `scenes.source.json` 的路径，限制幕号用 `--only-scenes`。完整规则与闸门见 [`SKILL.md`](SKILL.md)。

---

## 结果通知

每次出图 / 审图都会在 stdout 打印**绝对路径**、尺寸、体积，并写 `last_result.json`，
由 AI 直接把路径与文件展示给用户；不绑定任何特定 IM 平台。
需要外部发送时可设 `WHITEBOARD_NOTIFY_SENDER`（命令模板，支持 `{path}`）
或 `WHITEBOARD_NOTIFY_MODULE`（Python 模块，提供 `send(paths, note)`）。

---

## 项目结构

```
whiteboard-video/
├── SKILL.md              规则、不变量与完整工作流
├── README.md             本文件
├── LICENSE               MIT 许可证
├── scripts/              全部脚本（纯 Python；baoyu 出图路线额外需要 bun）
├── templates/            配置 / 音色 / 提示词 / 风格 / 平台模板
├── references/           安装 SOP、不变量全文、API 探测记录等
├── assets/manifest.json  4 张外置 PNG 的路径与 SHA-256 清单
└── vendor/               渲染器、baoyu-image-gen 副本
```

运行产物默认在 `work/<项目名>/`，最终交付物在 `work/outputs/<序号>/`。
`work/` 与 `.venv/` 是运行时生成的，不随技能包分发。

---

## 三个必须知道的坑

1. **时长是量出来的，不是估的**：先合成音频 → `ffprobe` → 再排时间轴，否则画面与人声错位。
2. **出图必须遵守视觉规范**：渲染器靠「找墨迹」画笔触，图里出现文字或大色块会崩；规范写死在 `scripts/gen_image.py` 的 `STYLE_RULES`。
3. **标注顺序要人眼过一遍**：`annotate.py` 找的是「墨迹在哪」，不是「谁在说话」；出完标注看一眼编号预览图：
   ```bash
   python vendor/render/render_annotation_preview.py \
       work/demo/images/scene-01.png \
       work/demo/images/scene-01.annotation.json \
       work/demo/images/scene-01-preview.png
   ```

---

## 许可证与致谢

MIT License

Copyright (c) 2026 IT老吴

渲染器来自 [geeklee/srt-whiteboard-animation](https://github.com/geeklee/srt-whiteboard-animation)（MIT），
见 `vendor/render/LICENSE.upstream`。
