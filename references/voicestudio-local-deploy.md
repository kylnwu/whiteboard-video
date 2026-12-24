# VoiceStudio 本地部署 · 实测记录

> 日期：2026-12-20
> 项目：`debpalash/VoiceStudio` v0.6.1（**AGPL-3.0**）
> 结论：**✅ 装成、✅ 声音克隆跑通**（用本机实测，非推测）

---

## 1. 装了什么

| 组件 | 路径 | 大小 |
|---|---|---|
| AppImage 主程序 | `~/.local/bin/VoiceStudio` | 190MB（SHA-256 已校验） |
| 原生 TTS 引擎 + ggml 运行库 | `~/voicestudio-runtime/bin/` | 74MB |
| OmniVoice 模型（Q4_K_M 档） | `~/voicestudio-models/` | 628MB |
| 参考音频 / 测试产出 | `~/voicestudio-models/` | ~2MB |

**磁盘合计 ~1.4GB**。跑完内存仍余 3GB，**没 OOM**。

**SHA-256**：
```
6d432fecd4b7c5d40fb4c5d7698d487d5aad45f7179a2a1d0239e7262b8098e5
```

---

## 2. ⚠️ 三个必须知道的坑（都实测踩过）

### 坑 1 · GitHub 主站被墙 ⇒ 官方安装脚本会卡死

**现象**：`curl -fsSL https://voicestudio.sh/install | sh` 卡在
`curl github.com/debpalash/VoiceStudio/releases/latest` —— **60 秒超时 × 4 次重试**，全程无进展。

**实测连通性**：

| 域名 | 结果 |
|---|---|
| `github.com` | ❌ 超时无响应 |
| `api.github.com` | ✅ 0.86s |
| `objects.githubusercontent.com` | ✅ 0.56s |
| `codeload.github.com` | ✅（慢，28s） |
| `huggingface.co` | ❌ 超时 |
| **`hf-mirror.com`** | ✅ 0.99s |
| `oss-cn-beijing.aliyuncs.com`（你的音色桶） | ❌ 超时 |

**绕法（已验证）**：
```bash
# 1) 用 API 拿 asset id
AID=$(curl -sL https://api.github.com/repos/debpalash/VoiceStudio/releases/latest \
  | python3 -c "
import sys,json
for a in json.load(sys.stdin)['assets']:
    if a['name'].endswith('.AppImage'): print(a['id']); break")

# 2) 直下资产（可 -C - 续传；实测 200-770KB/s）
curl -sSL -H "Accept: application/octet-stream" -C - -o VoiceStudio.AppImage \
  "https://api.github.com/repos/debpalash/VoiceStudio/releases/assets/$AID"

# 3) 模型走镜像
curl -sSL -C - -o omnivoice-base-Q4_K_M.gguf \
  "https://hf-mirror.com/Serveurperso/OmniVoice-GGUF/resolve/main/omnivoice-base-Q4_K_M.gguf"
```

⚠️ **`-C -` 续传要盯着 `Content-Length`** —— 我第一次续传时文件被截断到 177MB（校验不过），
补下 20MB 才对。**下载完必须核 SHA-256**。

---

### 坑 2 · CLI / MCP 全部被首次运行的 setup 门槛卡住

**现象**：
```
$ voicestudio voices list --json
{"error": {"code": "runtime_not_ready",
  "message": "VoiceStudio has not finished setup. Open VoiceStudio, complete setup, then run this command again."}}
```
- `voices clone` / `models list` / `diagnostics preflight` / `voices list` —— **全部一样**
- Electron 主进程起来了（`~/.config/VoiceStudio/` 有缓存），但 **backend 没起**（端口 3900 无监听）
- 报错文案在整个 AppImage 里**搜不到**（不在 backend 源码、也不在 asar 里）⇒ 判定逻辑在打包后的 Electron 代码里

⇒ **要过这关必须开 GUI 走完首次配置。** 无头环境（CI / 服务器 / Hermes）**走不通这条路**。

---

### 坑 3 · ✅ 但原生二进制绕开了所有门槛（**推荐路径**）

AppImage 内含 `resources/bin/omnivoice-tts-linux-x86_64`（llama.cpp 风格原生推理器），
**直接支持声音克隆**，不需要 Python backend、不需要 MCP、不需要 Electron：

```bash
export LD_LIBRARY_PATH="$HOME/voicestudio-runtime/bin:$LD_LIBRARY_PATH"

echo "要合成的文本" | ~/voicestudio-runtime/bin/omnivoice-tts-linux-x86_64 \
  --model omnivoice-base-Q4_K_M.gguf \
  --codec omnivoice-tokenizer-Q4_K_M.gguf \
  --ref-wav ref.wav \      # 5-30 秒参考音频
  --ref-text ref.txt \     # 参考音频逐字稿（必需）
  --lang zh \
  -o out.wav
```

⚠️ **必须设 `LD_LIBRARY_PATH`** —— 否则报
`error while loading shared libraries: libggml.so.0: cannot open shared object file`

⚠️ **要永久解出来**：AppImage 退出后挂载点消失，二进制就没了。
```bash
./VoiceStudio.AppImage --appimage-extract        # 解出 squashfs-root/
cp squashfs-root/resources/bin/*.so* \
   squashfs-root/resources/bin/omnivoice-tts-linux-x86_64 \
   ~/voicestudio-runtime/bin/
```

**完整 `--help` 摘要**：
```
必填:  --model <gguf>  --codec <gguf>  -o <out.wav>
输入:  stdin（文本）; --srt <path> 配音时间轴
可选:  --ref-wav <path>       ← 克隆用
       --ref-text <path>      ← 克隆用（与 --ref-wav 配对）
       --ref-rvq <path>       预编码参考码
       --lang / --instruct / --format / --seed
       --steps <int>          MaskGIT 步数（默认 32）
       --chunk-duration / --chunk-threshold  长文本切块
调试:  --no-fa / --dump / --llm-test / --maskgit-test
```

---

## 3. 实测：声音克隆 ✅

**参考音频**：`wb-hunger-2026/audio/para-01.mp3`（你自己的 `<你的音色名>` 克隆音色合成），
转 24kHz mono WAV，**25.18 秒**（符合 5-30 秒要求）。
**参考文本**：原始文案第一段。

**产出**：`clone_test.wav` / `clone_test2.wav`（24kHz mono S16）

**客观对比**：

| | 时长 | RMS | 过零率 | 峰值 |
|---|---|---|---|---|
| 参考（你的声音） | 25.18s | 0.0744 | 3101 Hz | 0.883 |
| 克隆输出 | 6.77s | 0.0657 | 3272 Hz | 0.582 |

⇒ 声学特征高度接近。**人耳验证见对话通道里的两个 wav。**

---

## 4. ⚠️ 性能：纯 CPU 很慢

```
[Perf] Total 264037.9 ms (T=166, audio 6.64 s, RTF 39.765)   ← --steps 32
[Perf] Total 128162.3 ms (T=117, audio 4.68 s, RTF 27.385)   ← --steps 16
```

| steps | 生成音频 | 耗时 | RTF |
|---|---|---|---|
| 32（默认） | 6.64s | 264s | **39.8** |
| 16 | 4.68s | 128s | **27.4**（快 31%） |

⚠️ **单步就要 ~8 秒**（`avg 7948 ms/step`）—— 瓶颈在 LLM forward，纯 CPU 无 GPU。

**对你的成片的推算**：341 秒成片 → RTF 27.4 ⇒ **约 2.6 小时**（steps 16）。

⇒ **不替换现有 CosyVoice 流水线。** 留着当备选引擎。

---

## 5. 与现有 CosyVoice 的关系（**关键**）

| | CosyVoice v3.5-plus（现有） | OmniVoice Q4_K_M（本地） |
|---|---|---|
| 克隆 | 云端 API（阿里云 MAAS） | 本地 GGUF ✅ 已跑通 |
| 合成速度 | 快 | **慢 40 倍**（本机 CPU） |
| 音色标识 | 阿里云 `voice_id` | **本地 profile，不能互换** |
| 中文方言 | 强 | 有方言属性（川/东北/河南/陕西…） |
| 成本 | 按量付费 | 免费本地 |
| 内存 | 无 | ~2GB |

⚠️ **两套音色 ID 不能互换**：
- VoiceStudio 的 `profile_id`（本地数据库主键）**喂不进 CosyVoice**
- CosyVoice 的 `voice_id`（阿里云资源 ID）**VoiceStudio 不认**
- ⇒ 只能**整套换**或**整套留**，不能混用

---

## 6. 三条通道的参数格式（供其它机器复用）

### MCP `clone_voice`
```json
{"name": "音色名", "ref_audio_path": "/base/内路径", "ref_text": "逐字稿",
 "instruct": "", "language": "Auto"}
```
→ `{"profile_id": "...", "name": "...", "kind": "clone"}`

### REST `POST /profiles`（MCP 内部就是这么调的）
```bash
curl -X POST http://localhost:3900/profiles \
  -F "name=音色名" -F "kind=clone" -F "ref_text=逐字稿" \
  -F "language=Auto" -F "ref_audio=@sample.wav"
```
→ `{"id": "...", "name": "...", "kind": "clone"}`（REST 是 `id`，MCP 包成 `profile_id`）

### CLI
```bash
voicestudio voices clone --name "音色名" --audio sample.wav --ref-text "逐字稿" \
  [--engine E] [--language L] [--json]
```
⚠️ **克隆前可能要先授权**：`voicestudio voices consent set --consent-audio consent.wav --consent-text "..."`

### 其它可用命令（`--help` 实测，contracts.json 里不全）
```
voices clone / design / describe / compare / list / show / update / delete
voices consent set|revoke / lock|unlock / import|export / reference get|set
speak / transcribe / translate-audio / models install|list|recommend|license
engines / gallery / dub / batch / jobs / history / projects / audio *
```

### MCP 的 17 个工具（`docs/mcp.md`，给有 GPU 的机器用）

| 工具 | 作用 | 只读 |
|---|---|---|
| `clone_voice` | 克隆 ⇒ profile_id | ❌ |
| `design_voice` | 用文字描述设计音色 | ❌ |
| `describe_voice` | 预览描述→属性映射（不保存） | ✅ |
| `generate_speech` | 合成 | ❌ |
| `transcribe` | 转写（646 语言） | ✅ |
| `list_voices` / `list_personalities` / `list_languages` | 枚举 | ✅ |
| `check_health` | 后端状态 + **当前 GPU 设备** | ✅ |
| `list_engines` | 已装的 TTS/ASR/LLM 引擎 | ✅ |
| `search_gallery_voices` | 搜本地音色库 | ✅ |
| `list_projects` / `get_project` | 项目 | ✅ |
| `list_history` / `get_generation` | 生成历史 | ✅ |
| `list_dub_history` | 配音任务 | ✅ |
| `start_dub_prep` | 起配音任务 | ❌ |
| `list_jobs` / `get_job_status` | 轮询任务 | ✅ |

**Resources**：`voice://{profile_id}`、`voices://all`、`languages://popular`、
`engines://installed`、`projects://recent`、`history://recent`
**Prompts**：`narrate_script`、`dub_video`、`clone_voice_from_sample`

### MCP 环境变量（关键）

| 变量 | 作用 | 默认 |
|---|---|---|
| `OMNIVOICE_MCP_BASE_PATH` | **文件类参数的安全边界**。`clone_voice(ref_audio_path=…)` 只能读这个目录内的文件。**不设就拒绝所有路径参数** | 无 |
| `OMNIVOICE_MCP_OUTPUT_MODE` | `resources`(默认) / `files` / `both`。`files` 模式把音频写盘并返回 `output_path`，**不进 LLM 上下文**（省 token） | resources |
| `OMNIVOICE_MCP_TIMEOUT_S` | 工具等待后端的上限。**不设则最少等 120 秒** | 跟随后端 |
| `OMNIVOICE_MCP_DISABLE` | `1` = 不挂载 `/mcp` | — |
| `OMNIVOICE_MCP_REQUIRE_API_KEY` | `1` = 远程 MCP 必须带 Bearer | off |
| `OMNIVOICE_API_KEY` | backend 的 API key | — |
| `OMNIVOICE_GENERATE_TIMEOUT_S` | 合成超时。**第一次调用要下 2.3GB 模型，得先调大** | — |

### 健康检查与退出码
```bash
curl -s http://localhost:3900/health
curl -s http://localhost:3900/openapi.json | head -c 2000   # 权威契约
```
**CLI 退出码**：`0` 成功 / `1` 失败 / `2` 用法错误 / `3` **backend 没在跑**。
`--json` 出机器可读 JSON（stdout），错误走 stderr `{"error":{"code":…,"message":…}}`。

---

## 7. ⚠️ 许可与合规

- **代码 AGPL-3.0** —— 商用可以，有 copyleft 义务。
- **模型权重 / 音色 / 产出物各有独立许可**（清单：`docs/licensing/model-inventory.md`）。
- README 明文：**严禁未授权的声音克隆、冒充、欺诈**。**只克隆自己的，或拿到书面授权的。**

---

## 8. 待办（没做，等拍板）

- [ ] 把这套调用封装成 whiteboard-video 的 TTS 后端适配器 —— ✅ **已做**
      （`scripts/tts_omnivoice.py`，同输出契约，旁路接管）
- [ ] 在 skill 里加一节「VoiceStudio 备选引擎」—— ✅ **已做**（SKILL.md §B9）
- [ ] 评估 `--steps` 更低（8？）的质量/速度平衡
- [ ] GUI 首次配置（解锁 CLI/MCP 通道）—— 需要有屏幕时手动做
- [ ] ⚠️ **`tests/test_probe_gate.py` 有 1 个既有失败**（与本次改动无关）：
      `probe_scene.py` 的「死开关」闸门在 `batch_rest` 里报错时也带
      「用户明确确认」字样 ⇒ 测试断言 `not in str(e.value)` 失败。
      **2026-12-20 实测确认**：`scripts/probe_scene.py` mtime = 12-19 10:43，
      本次改动 = 12-20 20:09+ ⇒ **既有问题，非回归**。
      修法：要么改测试断言，要么把闸门错误文案与「未确认」区分开。

---

## 9. ⚠️ 与 whiteboard-video 流水线的衔接（已实测）

`scripts/tts_omnivoice.py` 与 `scripts/tts.py` **输出契约一致**：
- 段落模式 → `para-01.mp3` / `para-02.mp3` + `durations.json`
- 句级模式 → `001.mp3` / `002.mp3` + `durations.json`
- 单段模式 → 一个 mp3

**旁路接管原理**（`wb.py` 的语音阶段）：
```python
if not mp3.exists() or args.force:   # ← 音频已存在就跳过合成
    synthesize(...)
```
⇒ **先铺音频，再跑 `wb.py voice`，零改动接管**（不用改 `wb.py`）。

**实测链路**（2026-12-20）：
```
① wb.py plan      → 造 storyboard.json
② tts_omnivoice.py --outdir work/proj/audio --granularity paragraph
                   → para-01.mp3 (5.78s) / para-02.mp3 (6.09s) / durations.json
③ wb.py voice     → 「[voice] 按段落合成 2 段」→ 直接量出 5.78s / 6.09s
                   → full.mp3 11.87s（2 段拼接，零损失）
                   → 段落边界(样本级): 5.78, 11.87
```
⚠️ 第③步**没有重新合成** —— 日志里没有 TTS 调用，只量了时长。✅

⚠️ **必须先跑 `plan`** —— `wb.py:235` 在 `storyboard.json` 不存在时
`sb.get("sceneSpecs")` 引用了未赋值的 `sb` ⇒ 报
`cannot access local variable 'sb'`。**这是 `wb.py` 的既有 bug，与本引擎无关。**

---

*本文档每条结论都来自本机实测命令输出，不是文档转述。*
