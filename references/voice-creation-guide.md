# 音色创建指南（CosyVoice 自定义音色）

## 为什么必须先创建音色

本 skill 的配音模型是 `cosyvoice-v3.5-plus`。按阿里云百炼的官方音色列表：
**`cosyvoice-v3.5-plus` 与 `cosyvoice-v3.5-flash` 不支持系统音色**，必须先为所用模型创建
「复刻音色」或「设计音色」，再把返回的 `voice_id` 填进配置才能合成语音。

直接填 `longxiaochun`、`longanhuan` 等系统预置音色会报 `Error code: 418`；
另外，克隆音色绑定创建时的 `target_model`，用 `v3.5-plus` 创建的音色不能用 `v3-plus` 播放，
否则同样报 418。**创建与配音必须用同一个模型名**（默认 `cosyvoice-v3.5-plus`）。

> 合规：声音复刻只用于你自己的声音，或已取得声音主体的书面授权。

---

## 渠道一：百炼控制台（零代码，推荐新手）

1. 打开阿里云百炼控制台 → 模型体验 / 语音合成，选中 **CosyVoice-v3.5-Plus**。
2. 点击「立即运行」并完成 API-KEY 授权（需要 DashScope 付费 key，`sk-` 开头，
   与出图网关的 `sk-sp-...` 是两把不同的 key）。
3. 在体验区右上角点击音色名称，选择：
   - **复刻音色**：上传 10~20 秒本人清晰朗读音频，填 `prefix`（仅字母/数字，≤10 字符），
     系统生成 `{target_model}-{prefix}-{唯一标识}` 形式的 `voice_id`；
   - **设计音色**：无需音频，用一句话描述音色（如「沉稳的中年男性，音色低沉浑厚」）
     加试听文本，生成 `{target_model}-vd-{prefix}-{唯一标识}`。
4. 复制生成的完整 `voice_id`，按下文「填入配置」保存。

**费用**：CosyVoice 系列创建音色**免费**；Qwen 系列复刻 0.01 元/个、设计 0.2 元/个（失败不计费）。
音色默认长期有效；可在控制台音色列表查询、更新参考音频或删除。

官方页面：
- 声音复刻及声音设计实践：https://help.aliyun.com/zh/model-studio/voice-cloning-and-voice-design
- 音色列表：https://help.aliyun.com/zh/model-studio/multimodal-timbre-list

---

## 渠道二：一条命令自动创建（推荐可复现）

`scripts/voice_setup.py` 用标准库直连百炼定制接口，复用 `~/.whiteboard-video/config.json`
里的 `tts.api_key` / `tts.base_url` / `tts.model`，创建后自动把 `voice_id` 写回配置（和音色库）。

### 1) 查看账号下已有音色（不花钱，先跑这个）

```bash
python scripts/voice_setup.py --list
```

若已经有 `status=OK` 的 `cosyvoice-v3.5-plus-...` 音色，直接复制它的 `voice_id`
填入配置即可，不必重复创建。

### 2) 用参考音频复刻音色

```bash
python scripts/voice_setup.py --audio ref.wav --prefix myvoice
```

- `--prefix` 仅允许英文字母和数字，≤10 字符；
- 脚本会先校验 WAV 采样率/时长/体积，再上传 Base64 Data URI，并轮询直到 `status=OK`；
- 成功时打印 `VOICE_ID=...` 与 `VOICE_READY=1`，并自动写入 `tts.voice_id`。

### 3) 用文字描述设计音色（没有录音也能用）

```bash
python scripts/voice_setup.py --design \
  --voice-prompt "沉稳的中年男性，音色低沉浑厚，语速适中" \
  --preview-text "各位听众朋友们大家好，欢迎收听本期节目" \
  --prefix announcer --preview-out preview.wav
```

`--preview-text` 需 15~200 字符，`--voice-prompt` 不超过 500 字符，支持中英文。

### 4) 其他参数

| 参数 | 说明 |
|---|---|
| `--status <voice_id>` | 查询单个音色当前状态（`OK` / `DEPLOYING` / `UNDEPLOYED`） |
| `--api-key` / `--base-url` | 覆盖默认凭据与端点；业务空间专属域名形如 `https://<WorkspaceId>.cn-beijing.maas.aliyuncs.com/api/v1` |
| `--model` | 目标模型，默认 `cosyvoice-v3.5-plus`；**必须与 `tts.model` 一致** |
| `--language zh\|en` | 辅助识别样本语种，默认 `zh` |
| `--voices-file <路径>` | 顺带更新指定 `voices.json` |
| `--no-save` | 只打印 `voice_id`，不改动任何配置文件 |

官方 API 参考：
- 音色复刻 HTTP API：https://help.aliyun.com/zh/document_detail/3027318.html
- 音色设计 HTTP API：https://help.aliyun.com/zh/model-studio/voice-design-api-references

---

## 参考音频要求（复刻音色）

| 项目 | 要求 |
|---|---|
| 格式 | WAV（16-bit）、MP3、M4A |
| 时长 | 推荐 10~20 秒，最长不超过 60 秒，至少 5 秒连续清晰朗读 |
| 体积 | ≤ 10 MB |
| 采样率 | ≥ 16 kHz |
| 声道 | 单声道或双声道；双声道仅处理首声道，首声道须含有效人声 |
| 内容 | 正常语速朗读，短暂停顿 ≤ 2 秒；无背景音乐、环境噪声、他人声，不唱歌，不含敏感词 |
| 语种 | `cosyvoice-v3.5-plus` 支持普通话及多地方言、英法德日韩俄葡泰印尼越语 |

录音建议：安静的小房间（≤10 ㎡、有窗帘/地毯/吸音材料），距麦克风约 10 厘米避免喷麦，
语速一致、带自然情绪，不要用歌曲或带 BGM 的录音。音频质量直接决定音色相似度。

---

## 填入配置

拿到 `voice_id` 后有三种等价写法（脚本自动写入前两种）：

**方式 A：`config.json`**（`~/.whiteboard-video/config.json`，`WHITEBOARD_CONFIG` 可覆盖）

```json
{
  "tts": {
    "api_key": "<DashScope 付费 key，sk-...>",
    "base_url": "https://dashscope.aliyuncs.com/api/v1",
    "model": "cosyvoice-v3.5-plus",
    "voice_id": "cosyvoice-v3.5-plus-myvoice-xxxxxxxx"
  }
}
```

**方式 B：音色库 `voices.json`**（`<SKILL_DIR>/userdata/voices.json` 或
`~/.whiteboard-video/voices.json`，模板见 `templates/voices.template.json`）

```json
{
  "version": "1.0",
  "active_voice": "myvoice",
  "voices": {
    "myvoice": {
      "label": "我的克隆音色",
      "prefix": "myvoice",
      "voice_id": "cosyvoice-v3.5-plus-myvoice-xxxxxxxx",
      "model": "cosyvoice-v3.5-plus",
      "status": "ready"
    }
  }
}
```

**方式 C：环境变量**（优先级最高，适合临时换音色）
`WHITEBOARD_VOICE_ID=<音色ID>`，以及 `DASHSCOPE_API_KEY`。

`scripts/tts.py` 的取值顺序：`WHITEBOARD_VOICE_ID` → 音色库 `active_voice` →
第一个 `status=ready` 的音色 → `config.json` 的 `tts.voice_id`。

---

## 常见故障

| 现象 | 原因 | 处理 |
|---|---|---|
| `Engine return error code: 418` | 音色与 `model` 不匹配，或用了系统预置音色 | 确认音色是用 `cosyvoice-v3.5-plus` 创建的，且 `tts.model` 同为 `cosyvoice-v3.5-plus` |
| `InvalidParameter` / 音频相关报错 | 采样率 <16kHz、时长 <5s 或 >60s、体积 >10MB、含 BGM | 重新录一段 10~20 秒干净人声，WAV 16-bit |
| `--prefix` 被拒 | 含中文、下划线或超过 10 字符 | 改成纯字母数字，如 `myvoice2` |
| 创建后仍不能配音 | 音色处于 `DEPLOYING` / 审核中 | 运行 `python scripts/voice_setup.py --status <voice_id>`，等 `status=OK` |
| `401` / `403` | 用错 key 或没开 CosyVoice 权限 | 用 DashScope 付费 key（`sk-`），不要用出图网关 key（`sk-sp-`） |
| 备选：本地克隆不出本机 | 不想上传音频到云端 | 见 `references/voicestudio-local-deploy.md`（OmniVoice 本地备选引擎，音色 ID 与 CosyVoice 不通用） |
