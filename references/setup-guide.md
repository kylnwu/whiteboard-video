# 环境自动安装指南（给用户的 AI 看）

本文件面向**安装本 skill 的 AI 助手**：首次使用时按本页自动检测并补齐运行依赖，
不需要用户手工找下载站。全程不涉及任何私有路径或第三方 IM 平台。

---

## 0. 一句话流程

```bash
python scripts/wb.py --doctor          # ① 用系统 Python 离线体检：缺什么一目了然
python scripts/prepare_env.py          # ② 自动建 .venv + pip 装齐 7 个 Python 库
python scripts/wb.py --doctor          # ③ 用 ENV_PY 复检，直到必要项全部 OK
```

第 ①② 步的 `python` 是**系统 Python（仅用于引导）**；`prepare_env.py` 末行打印
`ENV_PY=<解释器绝对路径>`，第 ③ 步及之后**所有流水线命令都必须用 `ENV_PY`**，
具体写法见 §2.3。若默认 pip 源不可用，脚本会**自动回退官方 PyPI**（`https://pypi.org/simple`）。

---

## 1. 运行依赖清单与官方下载链接

| 依赖 | 必需性 | 官方下载 / 安装命令 | 检查命令 |
|---|---|---|---|
| **Python ≥ 3.10** | ✅ 必需 | https://www.python.org/downloads/<br>Windows：`winget install -e --id Python.Python.3.12`（安装时勾选 *Add Python to PATH*）<br>macOS：`brew install python@3.12`<br>Ubuntu/Debian：`sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip` | `python --version` |
| **ffmpeg + ffprobe** | ✅ 必需（合成/音频拼接） | 官方总页：https://ffmpeg.org/download.html<br>Windows 推荐静态包：https://www.gyan.dev/ffmpeg/builds/ （下载 `ffmpeg-release-essentials.zip`，解压后把 `bin` 加入 PATH）<br>Windows 快捷：`winget install -e --id Gyan.FFmpeg`<br>macOS：`brew install ffmpeg`<br>Ubuntu/Debian：`sudo apt-get update && sudo apt-get install -y ffmpeg` | `ffmpeg -version` |
| **中文字体** | ✅ 必需 | Windows 自带微软雅黑 / macOS 自带苹方，无需安装<br>Ubuntu/Debian：`sudo apt-get install -y fonts-noto-cjk`<br>Fedora：`sudo dnf install -y google-noto-sans-cjk-fonts`<br>或下载 Noto Sans CJK：https://github.com/notofonts/noto-cjk/releases | `python scripts/wb.py --doctor` 会直接报出解析到的字体路径 |
| **Python 第三方库** | ✅ 必需 | 由 `scripts/prepare_env.py` 自动安装：opencv-python、numpy、av、Pillow、requests、dashscope、pytest | `python scripts/prepare_env.py --check` |
| **bun** | ❌ 可选（仅 `--use-baoyu` 出图路线） | https://bun.sh<br>Windows：`winget install -e --id Oven.Bun`<br>macOS/Linux：`curl -fsSL https://bun.sh/install \| bash` | `bun --version` |

> **ffmpeg 为什么是必需**：渲染与视频拼接有 PyAV 兜底（无需系统 ffmpeg），
> 但**音频拼接与 `ffprobe` 量时长**仍依赖系统 ffmpeg/ffprobe。
> 没有 ffmpeg 时 `--doctor` 会标 INFO，真正跑到音频阶段会失败。

---

## 2. 安装路径与引用方式（关键）

### 2.1 各类路径的默认落点

| 对象 | 默认路径 | 覆盖方式 | 说明 |
|---|---|---|---|
| skill 根目录（下称 `<SKILL_DIR>`） | 技能安装目录，如 `~/.workbuddy/skills/whiteboard-video` | 可整体搬迁/改名 | 全部内部资源的根 |
| Python 虚拟环境 | `<SKILL_DIR>/.venv` | `WHITEBOARD_VENV=<绝对路径>` | 7 个库装在这里，**不污染系统 Python** |
| venv 解释器 · Windows | `<SKILL_DIR>\.venv\Scripts\python.exe` | 同上 | `prepare_env.py` 末行 `ENV_PY=` 打印此路径 |
| venv 解释器 · macOS/Linux | `<SKILL_DIR>/.venv/bin/python` | 同上 | 同上 |
| 系统 Python | Windows `winget` 自动入 PATH；macOS `/opt/homebrew/bin/python3` 或 `/usr/local/bin/python3`；Linux `/usr/bin/python3` | — | 只用于 bootstrap（建 venv），**不要直接跑流水线** |
| 系统 ffmpeg / ffprobe | Windows `winget` 自动入 PATH；手动解压建议 `C:\ffmpeg\bin`；macOS `/opt/homebrew/bin` 或 `/usr/local/bin`；Linux `/usr/bin` | 加入 PATH 即可 | 音频拼接与 `ffprobe` 量时长依赖 |
| 配置文件 | `~/.whiteboard-video/config.json` | `WHITEBOARD_CONFIG=<绝对路径>` | 两把 key 严格分离 |
| 音色库 | `<SKILL_DIR>/userdata/voices.json` 或 `~/.whiteboard-video/voices.json` | `WHITEBOARD_VOICES_FILE=<绝对路径>` | 用 `active_voice` 指定当前音色；**音色本身的创建方法见 §6** |
| 运行产物 | `<SKILL_DIR>/work/<项目名>/`，交付物在 `work/outputs/` | `wb.py --work <路径>` | 运行时生成，不随技能包分发 |

### 2.2 代码内部如何引用路径（不需要改任何配置）

- 所有脚本都用 `Path(__file__).resolve().parent.parent` 定位 `<SKILL_DIR>`，
  再拼接 `scripts/`、`templates/`、`assets/`、`vendor/`、`references/`；
- 脚本调用子脚本时统一用 `sys.executable`，保证子进程与父进程是同一个解释器；
- 因此**把整个 skill 目录拷到任意位置、改名、或换 `WHITEBOARD_VENV` 都不会破坏引用**；
  唯一前提是把目录整体搬走，不要单独拎出某个 `.py` 文件运行。

### 2.3 后续命令如何引用解释器（各平台可直接复制）

文档正文里的 `python scripts/...` 一律指 **`ENV_PY`（激活 venv 后的解释器）**，不是系统 Python。
`prepare_env.py` 末行会给出实际绝对路径，把它赋给变量即可：

**Windows PowerShell**

```powershell
$env:ENV_PY = "<SKILL_DIR>\.venv\Scripts\python.exe"   # 换成 prepare_env.py 末行打印的路径
& $env:ENV_PY scripts/wb.py --doctor
& $env:ENV_PY scripts/wb.py plan --text-file script.txt --work work/demo
```

也可只把 venv 目录临时放到 PATH 前面，之后照常写 `python`：

```powershell
$env:PATH = "<SKILL_DIR>\.venv\Scripts;" + $env:PATH
python scripts/wb.py --doctor
```

**macOS / Linux Bash**

```bash
ENV_PY="<SKILL_DIR>/.venv/bin/python"   # 换成 prepare_env.py 末行打印的路径
"$ENV_PY" scripts/wb.py --doctor
"$ENV_PY" scripts/wb.py plan --text-file script.txt --work work/demo
```

或 `source <SKILL_DIR>/.venv/bin/activate` 后直接 `python scripts/wb.py ...`。

### 2.4 ffmpeg 的 PATH 配置与验证

- **Windows（winget）**：`winget install -e --id Gyan.FFmpeg` 通常自动写入用户 PATH；
  重开终端后跑 `where ffmpeg` 和 `where ffprobe` 验证。
- **Windows（手动解压 gyan.dev 静态包）**：建议解压到 `C:\ffmpeg`（得到 `C:\ffmpeg\bin\ffmpeg.exe`），
  再执行：
  ```powershell
  [Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path","User") + ";C:\ffmpeg\bin", "User")
  ```
  重开终端后用 `where ffmpeg` 验证。
- **macOS**：`brew install ffmpeg` 后 `which ffmpeg`（Apple Silicon 为 `/opt/homebrew/bin/ffmpeg`）。
- **Linux**：`sudo apt-get install -y ffmpeg` 后 `which ffmpeg`（通常为 `/usr/bin/ffmpeg`）。
- `python scripts/wb.py --doctor` 会直接打印它实际找到的 `ffmpeg` / `ffprobe` 绝对路径。

---

## 3. 给 AI 的自动安装判定树

按顺序执行，**每步装完都复检**，不要一次全装：

1. 跑 `python scripts/wb.py --doctor`。
2. 若 `[FAIL] Python`：按上表装 Python ≥ 3.10 并确认 PATH；
   Windows 下若 `python` 指向 Microsoft Store 占位符，改用 `py -3.12`。
3. 若 `第三方依赖: 缺 xxx`：跑 `python scripts/prepare_env.py`。
   若报网络/PyPI 错误，检查代理或用 `PIP_INDEX_URL` 指向可达的 PyPI 镜像，再重跑。
4. 若 `[INFO] ffmpeg` 或 `ffprobe` 不在 PATH：按上表用系统包管理器或官方静态包安装，
   并把 `bin` 加入 PATH 后**重开终端**复检。
5. 若 `[FAIL] 中文字体`：设 `WHITEBOARD_CJK_FONT=<任意中文字体文件绝对路径>`，
   或按上表安装 Noto CJK。
6. 若 `图片资源: 缺 N 项`：按 §5 获取资源根 URL 后运行 `python scripts/fetch_assets.py --base-url <资源根 URL>`。
   缺图不影响 `--doctor`/`plan` 通过，但**出图参考图、封面底图、渲染笔尖手**都需要它们。
7. 全部必要项通过后，按 §2.3 切换为 `ENV_PY`，复制 `templates/config.template.json` 到
   `~/.whiteboard-video/config.json` 并填入两把 key（出图 key 与配音 key 不可混用），
   再跑 `"$ENV_PY" scripts/wb.py plan --text-file script.txt --work work/demo`（不花钱）验证。

---

## 4. 常见安装故障

| 现象 | 原因 | 处理 |
|---|---|---|
| `pip install` 报 `No matching distribution found` | 全局 pip 镜像失效 | `prepare_env.py` 已自动回退官方 PyPI；仍失败则检查网络/代理，或 `PIP_INDEX_URL=https://pypi.org/simple` |
| `python: command not found` | Python 未装或未入 PATH | 按 §1 安装，Windows 用 `py -3.12` |
| `ffmpeg: command not found` | 未装或 bin 未入 PATH | 按 §1 安装并重开终端 |
| `venv.create` 失败 / 新环境无 pip | 系统缺 ensurepip | Ubuntu/Debian 装 `python3-venv`，再重跑 `prepare_env.py` |
| 想换虚拟环境位置 | 默认在 skill 目录 `.venv` | 设 `WHITEBOARD_VENV=<绝对路径>` 后重跑 `prepare_env.py` |
| 装完依赖后仍报 `ModuleNotFoundError` | 命令用了系统 `python`，不是 `ENV_PY` | 按 §2.3 切到 `<SKILL_DIR>\.venv\Scripts\python.exe`（Windows）或 `<SKILL_DIR>/.venv/bin/python`（macOS/Linux） |
| 加了 PATH 仍找不到 ffmpeg | PATH 修改未生效或指向错误目录 | 重开终端后跑 `where ffmpeg` / `which ffmpeg`；确认 bin 目录含 `ffmpeg.exe` 与 `ffprobe.exe`，见 §2.4 |
| 图片校验失败 / 下载 404 | 资源根 URL 过早，或文件名/目录结构不对 | 确认 `<资源根 URL>/assets/reference/cover-base-3x4.png` 可直接访问；见 §5 |
| 无法访问 GitHub Release | 网络受限 | 把同样 4 张图改放任意可访问的静态托管或内网地址，换 `--base-url`，或用 `--local-dir` |

---

## 5. 图片资源外置与下载（发布者 / 用户两侧）

SkillHub 发布包**不接受图片文件**，且 4 张 PNG 共占 5.45 MB。
因此它们不随技能包分发；**全部 Python 代码、模板、文档仍完整在包内**（自包含，不触发远程代码审核），
只把这 4 个图片资源外置。清单见 `assets/manifest.json`（相对路径、SHA-256、字节数）。

### 发布者侧（上传图片）

1. 把 `whiteboard-video-assets/` 下的 4 张 PNG 按原相对路径上传到自己的 GitHub Release、
   SkillHub COS 图床或任意静态托管，保持文件名与目录结构不变：
   - `assets/reference/style-ref-wb-sketch-cream-colour-rich.png`
   - `assets/reference/style-ref-wb-single-ink.png`
   - `assets/reference/cover-base-3x4.png`
   - `vendor/assets/drawing-hand.png`
2. 记下「资源根 URL」——即拼上上面相对路径后能直接下载到文件的那个前缀，
   例如 GitHub Release 形如 `https://github.com/<owner>/<repo>/releases/download/<tag>`；
   用 GitHub raw 时，推荐把分支名换成具体 commit SHA
   （`https://raw.githubusercontent.com/<owner>/<repo>/<commit-sha>`），
   既避开 CDN 缓存旧文件，也保证下载内容与 `manifest.json` 的 SHA-256 永久对应。
3. 把该 URL 写进技能详情页说明，或引导用户设为 `WHITEBOARD_ASSETS_BASE_URL`。
   包内**不写死任何仓库地址**，避免绑定特定账号或触发包外资源检测。

### 用户侧（安装图片）

```bash
python scripts/fetch_assets.py --check                        # 检查是否齐全（不联网）
python scripts/fetch_assets.py --base-url <资源根 URL>          # 下载并逐项校验 SHA-256
# 或：export WHITEBOARD_ASSETS_BASE_URL=<资源根 URL> 后直接运行 python scripts/fetch_assets.py
# 离线场景：python scripts/fetch_assets.py --local-dir <本地素材目录>
```

脚本用标准库实现，**只下载图片、不下代码、不改任何引用**：按 `manifest.json` 把文件原子写入
原相对路径（如 `vendor/assets/drawing-hand.png`），全部代码零改动即可识别。
成功时末行打印 `ASSETS_READY=1`。

---

## 6. 音色创建（配音前置）

`cosyvoice-v3.5-plus` 没有系统音色，必须先用下面任一渠道创建自定义音色，拿到 `voice_id` 才能配音：

- **控制台零代码**：阿里云百炼控制台 → 选中 CosyVoice-v3.5-Plus → 立即运行并授权 →
  右上角音色名称 →「复刻音色」（10~20 秒本人朗读音频）或「设计音色」（自然语言描述）。CosyVoice 创建免费。
- **脚本自动化**：`python scripts/voice_setup.py --list` 查已有音色；
  `--audio ref.wav --prefix myvoice` 复刻；`--design --voice-prompt "..." --preview-text "..." --prefix ...` 设计。
  成功后自动把 `voice_id` 写入 `config.json`，末行打印 `VOICE_READY=1`。

音频要求、录音建议、配置写法与 418 等故障处理见 `references/voice-creation-guide.md`。
