# 出图 + TTS 的可用端点（2026-10-27 全量重测）

⚠️ **本文档在 2026-10-27 全量重测过一遍**。旧版本里
「token-plan 网关不代理 image 端点」的结论**已被推翻**——网关是代理的，
只是路径挂载位置不同。见下文 §3。

## 0. 两把 key 的边界（先看这个，混用必错）

| 用途 | key（.env 变量） | base_url | 端点 |
|---|---|---|---|
| **TTS** | `DASHSCOPE_API_KEY`（`sk-9884b...`，付费） | maas workspace `llm-ls22ya6zb7zl1nie.cn-beijing.maas.aliyuncs.com` | `wss://<host>/api-ws/v1/inference` |
| **出图（套餐内）** | `BAILIAN_TOKEN_PLAN_API_KEY`（`sk-sp-...`，网关） | `token-plan.cn-beijing.maas.aliyuncs.com` | `https://<host>/api/v1/services/aigc/multimodal-generation/generation` |
| **出图（付费按次）** | `DASHSCOPE_API_KEY`（`sk-9884b...`，付费） | `dashscope.aliyuncs.com`（**官方公网**） | `https://<host>/api/v1/services/aigc/multimodal-generation/generation` |

**实测的混用后果（都真跑过）**：

| 场景 | 结果 |
|---|---|
| 付费 key → workspace 出图端点 | `403 AllocationQuota.FreeTierOnly`（免费额度用完） |
| 付费 key → workspace `/compatible-mode/v1/...multimodal-generation` | `404` |
| token-plan key → 官方出图端点 `text2image/image-synthesis` | `400 url error` |
| token-plan key → token-plan `/compatible-mode/v1/images/generations` | `400 url error` |

**两把 key 在各自的端点上不能互换。** 脚本里已物理隔离：
`gen_image.py` 默认只读 `BAILIAN_TOKEN_PLAN_API_KEY`，
`tts.py` 只读 `DASHSCOPE_API_KEY`。

⚠️ **但付费 key 走「官方公网」端点能出图**（见 §1-biside）——
「两把 key 不能互换」只针对**网关/workspace 那两条路**。
token-plan 套餐额度耗尽时，付费公网是唯一能立刻出图的通道（按次计费）。

---

## 1. 出图：token-plan 网关的 multimodal-generation

**端点**：`POST https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation`

```python
import requests

url = "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
payload = {
    "model": "wan2.7-image-pro",          # 或 qwen-image-3.0-pro
    "input": {
        "messages": [
            {"role": "user", "content": [{"text": PROMPT}]}
        ]
    },
    "parameters": {
        "size": "1080*1920",              # ⚠️ 必须是 <width>*<height>
        "n": 1,
        "watermark": False,
        "negative_prompt": "text, watermark, logo, ...",
    },
}
r = requests.post(url, headers={
    "Authorization": f"Bearer {TOKEN_PLAN_KEY}",
    "Content-Type": "application/json",
}, json=payload, timeout=300)
r.raise_for_status()
img_url = r.json()["output"]["choices"][0]["message"]["content"][0]["image"]
```

### ⚠️ 三条铁律

**1. `size` 只能是 `<width>*<height>` 格式。**
- `"9:16"` → `InvalidParameter: expected format: width*height`
- `"2K"` → qwen-image 报 `Expected format: '<width>*<height>'`
- 竖版短视频 = **`1080*1920`**（正好是成片分辨率，渲染器不用缩）

**2. multimodal-generation 必须挂在 `/api/v1` 下，不能挂 `/compatible-mode/v1`。**
实测：`/compatible-mode/v1/services/aigc/multimodal-generation/generation`
返回 `url error`。网关的 `/compatible-mode/v1` 是 **OpenAI 兼容的 LLM 聊天路**
（`chat/completions` 通、`models` 通、`images/generations` 不通）。

**3. 付费 key 走 **token-plan 网关** 会 403**（网关只认网关 key）。
但付费 key 走**官方公网**端点可以出图 —— 见 §1-biside。

### 官方 SDK 也能用（实测通过）

```python
import dashscope
from dashscope.aigc.image_generation import ImageGeneration
from dashscope.api_entities.dashscope_response import Message

dashscope.base_http_api_url = "https://token-plan.cn-beijing.maas.aliyuncs.com/api/v1"
msg = Message(role="user", content=[{"text": PROMPT}])
rsp = ImageGeneration.call(
    api_key=TOKEN_PLAN_KEY, messages=[msg],
    model="wan2.7-image-pro", size="1080*1920", n=1,
    watermark=False, negative_prompt=NEG,
)
# 取图：rsp.output.choices[0].message.content[0].image
```

SDK 内部就是调上面那个 multimodal-generation 端点，payload 已 hook 验证
（`parameters` 里 `watermark:false` / `negative_prompt` 都在）。

### 模型对比（实测 4 张）

| 模型 | 尺寸 | 观察 |
|---|---|---|
| `wan2.7-image-pro` | 1080×1920 ✅ | 画面干净，但**偶尔（4 次里 1 次）左下角长出圆形水印**，即使传了 `watermark:false` |
| `qwen-image-3.0-pro` | 1080×1920 ✅ | 4/4 无水印、无长文字，线稿更干净 —— **默认推荐** |

`watermark:false` 参数是**正确透传的**（hook SDK payload 确认过），
wan2.7 的水印属于模型随机行为，靠参数压不住。**出图必须人眼检查。**

**图片 URL 是 OSS 临时地址（约 24 小时有效），立刻下载。**

### chat/completions 那条路（不推荐出图用）

`POST https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions`
也能出图（`messages[].content` 传 `[{"type":"text","text":...}]`），
但：**size 必须包在 `parameters` 里**（放顶层无效，忽略后返回 2048×2048），
而且 qwen-image 会返回 1792×2400、wan2.7 返回 2048×2048，**都不是 9:16**。
所以出图一律走 multimodal-generation。

---

## 1-biside. ⭐ 付费公网通道（按次计费）+ 免计费探测法

**端点**：`POST https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation`
**key**：`DASHSCOPE_API_KEY`（付费，`sk-9884b...`）

⚠️ **base_url 传不带 `/api/v1` 的 host**（`https://dashscope.aliyuncs.com`）——
调用方自己拼 `/api/v1/...`。传错会变成 `.../api/v1/api/v1/...` → 404。

**模型可用性（实测）**：

| 模型 | 结果 |
|---|---|
| `qwen-image-3.0-pro` | ✅ **可用**，正常出图（1080×1920） |
| `wan2.7-image-pro` | ❌ `403 AllocationQuota.FreeTierOnly`（免费额度用完；要付费需在控制台充值或关掉「仅用免费额度」）|
| `qwen-image` | ❌ `404 Model not exist` |

### ⭐ 免计费探测法：先验通，再花钱

**故意传一个非法 `size`** → 服务端会先报参数错 → 说明
**key / 端点 / 模型名全部打通**，但**不会真的生成图**（不产生费用）。

```python
r = requests.post(url, headers=h, json={
    "model": "qwen-image-3.0-pro",
    "input": {"messages": [{"role": "user", "content": [{"text": "ping"}]}]},
    "parameters": {"size": "__INVALID__", "n": 1, "watermark": False},
}, timeout=60)
```

**按报错码分诊**：

| 返回 | 含义 | 下一步 |
|---|---|---|
| `400 InvalidParameter: Expected format: '<width>*<height>'` | ✅ **key+端点+模型全通**，只是 size 写错 | 换成合法 size 再真出图 |
| `403 AllocationQuota.FreeTierOnly` | 该模型只走免费层 | 换模型，或去控制台充值 |
| `404 Model not exist` | 模型名在这个端点不存在 | 换模型名 |
| `401` | key 无效 | 换 key |

⚠️ **这个探测法对任何按次计费的生图端点都适用** ——
比"直接出一张图看报错"省一整次调用。

⚠️ **正式出图是按次计费的付费 API** —— 用之前要用户明确同意（花钱）。

### 实测：合并模式（一次提交画 3 格）出图成功

付费公网 + `qwen-image-3.0-pro` + 结构化分节 prompt →
**3 格零重叠、region 全部落格**（详见 `references/merged-panels.md`）。

---

## 2. TTS：`cosyvoice-v3.5-plus` + <你的音色名> 克隆音色

```python
import dashscope
from dashscope.audio.tts_v2 import SpeechSynthesizer, AudioFormat

dashscope.api_key = DASHSCOPE_API_KEY          # 付费 key
dashscope.base_http_api_url = "https://<maas-host>/api/v1"
dashscope.base_websocket_api_url = "wss://<maas-host>/api-ws/v1/inference"
synth = SpeechSynthesizer(
    model="cosyvoice-v3.5-plus",
    voice="cosyvoice-v3.5-plus-<你的音色名>-<hash>",
    format=AudioFormat.MP3_22050HZ_MONO_256KBPS,
)
data = synth.call("要合成的文本")
```

**实测**：付费 key + maas workspace + <你的音色名> → 成功，54843 bytes。

### ⚠️ 模型名必须和克隆时的 target_model 一致

| model | voice | 结果 |
|---|---|---|
| `cosyvoice-v3.5-plus` | `cosyvoice-v3.5-plus-<你的音色名>-...` | ✅ |
| `cosyvoice-v3-plus` | `cosyvoice-v3.5-plus-<你的音色名>-...` | ❌ 418 |
| `cosyvoice-v3-plus` | `longxiaochun`（预置） | ❌ 418 |

**规则**：克隆音色是在某个 `target_model` 下创建的，TTS 时必须用**同一个**
model 名去播。`v3.5-plus` 克隆出来的音色，用 `v3-plus` 播不了。

**报错长这样**（SDK 包过的）：
```
dashscope.common.error.RequestFailure: Request failed, request_id: ...,
http_code: 44 error_name: InvalidParameter,
error_message: [cosyvoice:]Engine return error code: 418
```
注意 `http_code: 44` 和 `error code: 418` 是**两个不同的码**——外层是 SDK
的映射，内层才是服务端真因。看内层。

**预置音色**（`longxiaochun` 等）在这个 key 上全部 418 —— 官方音色列表已确认：
`cosyvoice-v3.5-plus` / `cosyvoice-v3.5-flash` **不支持系统音色**，必须先创建复刻或设计音色。
**不要在预置音色上浪费时间，直接用自定义音色。**

### 音色怎么创建、ID 从哪来

创建渠道（控制台零代码 / `scripts/voice_setup.py` 自动化）、音频要求与 418 排障见
`references/voice-creation-guide.md`。下面仅记本 skill 读取 `voice_id` 的取值链：

`scripts/tts.py` 的取值链：

1. 环境变量 `WHITEBOARD_VOICE_ID`
2. 音色库文件（`WHITEBOARD_VOICES_FILE` → config `voices_file` →
   `~/.whiteboard-video/voices.json` → 兼容兜底路径）→ `voices.<名称>.voice_id`
3. `~/.whiteboard-video/config.json` 的 `voice_id`

model 也从同一份 voices.json 的 `voices.<你的音色名>.model` 取，
保证克隆音色重做后自动跟上。

---

## 3. ⚠️ 别再下「网关不代理 image 端点」的结论（曾被推翻）

曾错误地下过结论「网关只通 LLM、image/speech 全是 `url error`」。
**2026-10-27 实测推翻**：网关**是**代理 multimodal-generation 的，
挂在 `/api/v1` 下即可（见 §1）。

真实原因不是「网关不代理」，而是**路径挂错位置**：
- ✅ `/api/v1/services/aigc/multimodal-generation/generation` → 200 出图
- ❌ `/compatible-mode/v1/services/aigc/multimodal-generation/generation` → url error
- ❌ `/compatible-mode/v1/images/generations` → url error
- ❌ `/api/v1/services/aigc/text2image/image-synthesis` → url error（老端点不代理）

**教训**：看到 `url error` 先怀疑路径，不要直接下「网关不代理 X」的结论。
本 skill 已经在 §1 记下了正确路径，别再走回头路。

---

---

## 5. ⚠️ 全管线 E2E 实测结论（已抽成规则，原始跑通记录已删）

跑通过一次完整管线（短视频 / 长文案 / 合并模式各一次），**结论已全部落进本文件其他章节**：

| 结论 | 现在在哪 |
|---|---|
| 出图端点 + size 格式 | §1 三条铁律 |
| 模型名必须匹配克隆音色 | §2 |
| `cap-long-edge` 必须 1920 | §E9（SKILL.md） |
| 长文案要分幕 + 音频拼接 | §B（SKILL.md） |
| 构图要脚本量 | §C6（SKILL.md） |
| 水印检测参数 | `scripts/detect_watermark.py` |
| 成本量级 | §7 |

⚠️ **原始跑通记录已删除** —— 需要时重跑一次即可，不必留历史表格。

## 6. token-plan 的 LLM（**只是兜底**；主路径是 agent 自己写提示词）

⚠️ **运行时注入的 `DASHSCOPE_*` 会被 Hermes 重定向到 token-plan**（实测）：
运行时环境里 `DASHSCOPE_BASE_URL` = token-plan host、
`DASHSCOPE_API_KEY` = `sk-sp-...`（网关 key），**覆盖了 .env 里的付费端点值**。

所以：
- 要用**付费**端点 → 只能读 `.env` 文件 / `~/.whiteboard-video/config.json`
  的 `llm` 段，**不能信 `os.environ`**
- 顺带一个坑：token-plan 的 chat 路径是 `/compatible-mode/v1/chat/completions`，
  拿付费端的 base 去拼 `{base}/chat/completions` 会 **404**
- `gen_prompts.py` 的 `get_llm_base_url()` 已加防呆：
  base_url 里含 `token-plan` 直接报错

同一个网关 key 也能调 LLM，走 OpenAI 兼容端点：

```
POST https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions
```

**实测可用的模型（逐个跑过，都能输出且能过校验）**：
`qwen3.6-flash`、`qwen3.7-plus`、`qwen3.8-flash`、`qwen3.7-max`、`qwen3.8-max`

`GET /compatible-mode/v1/models` 能列出来的就是这个集合。

⚠️ **别只信 models 列表** —— 之前踩过「列得出来但调不通」的坑，
所以 `gen_prompts.py` 的 fallback 链上的每个模型都实测过一遍（5/5 通过）。

`qwen3.6-flash` 的返回里带 `reasoning_content` 字段（思考过程），
真正要的内容在 `choices[0].message.content`。

`scripts/gen_prompts.py` 保留这个 LLM 路径，但**只作为兜底**：
主路径是 agent 自己写 `prompts.source.json`（用户明确要求
「提示词需要你 hermes-agent 来生成，不是走付费 LLM」）。
走 LLM 时输出**必须过脚本校验**（条数 / 禁用词 / 长度 / 姿态一致），
不通过就带反馈重试、再不过就换下一个模型，全失败才报错——不静默降级。

### 5 个模型对同一句文案的输出差异（都是筛网/漏水类隐喻）

| 模型 | 幕1「以为缺流量」的画法 |
|---|---|
| qwen3.6-flash | 人拿筛网看着水漏下去 |
| qwen3.7-plus | 人盯着小水流，无视大阀门 |
| qwen3.8-flash | 人往漏水的桶里倒水 |
| qwen3.7-max | 人拿裂开的桶站在瀑布下 |
| qwen3.8-max | 人拿倒扣的漏斗站在河边 |

都能用。**默认用 `qwen3.6-flash`**（最快最便宜），
语义拿不准时可以在命令行用 `--llm-model` 换更强的。

## 7. 成本参考

一条 60 秒的片子（2-3 幕）：

- 出图：2-3 次（token-plan 网关，每次一张 1080×1920）
- TTS：5-8 次（付费 key，逐句合成，每句一次）
- 文案语义分析：1 次（token-plan 网关 LLM，套餐内）

**注意**：token-plan 的额度是套餐制（不额外按次计费），
付费 key 只用于 TTS —— 这是当前配置的最大成本点。

⚠️ **token-plan 额度是按月配额，会耗尽**（实测：`Throttling.AllocationQuota`,
"Your token-plan 1-month quota has been exhausted"）。
出图批量跑到一半会整批失败——两个模型（qwen/wan）都会 429。
配额耗尽时**不要重试**，直接告知用户等配额重置（错误信息里带重置时间）。

⚠️ **额度耗尽 ≠ 不能出图** —— 付费公网通道（§1-biside）能立刻出图，
但**按次计费**，所以必须先得到用户同意再跑。
探路用「免计费探测法」（非法 size），别拿真出图试错。

---

## 8. 复用 baoyu-image-gen 的 provider 出图（不改它的源码）

`vendor/baoyu-image-gen`（本 skill 内副本）的 dashscope provider 请求路径是
`${DASHSCOPE_BASE_URL}/api/v1/services/aigc/multimodal-generation/generation`
——**跟 token-plan 的图像端点完全一致**，且 key/base_url 都从环境变量读
（`DASHSCOPE_API_KEY` / `DASHSCOPE_BASE_URL`）。

**所以覆盖两个环境变量就能直接复用它的 provider，一个字的源码都不用改。**

本 skill 的做法（`scripts/gen_image_baoyu.py`）：
1. 从 profile `.env` 取 token-plan 的 key + host（剥掉 `/apps/xxx`）
2. 设 `DASHSCOPE_BASE_URL` = token-plan host（**必须覆盖**——
   `.env` 里那个指向付费 maas 的 `compatible-mode/v1`，不是图像端点）
   和 `DASHSCOPE_API_KEY` = token-plan key
3. 用 bun 跑它的 `scripts/main.ts`（bun 在 `<bun 安装路径>`）

实测命令（可用）：
```bash
DASHSCOPE_BASE_URL=https://token-plan.cn-beijing.maas.aliyuncs.com \
DASHSCOPE_API_KEY=<token-plan key> \
bun vendor/baoyu-image-gen/scripts/main.ts \
    --provider dashscope --model qwen-image-3.0-pro \
    --prompt "..." --image out.png --size 1080x1920
```

⚠️ **尺寸格式不同**：baoyu 认 `WxH`（它自己转成 `W*H`），
`gen_image.py` 认 `W*H`。`wb.py --use-baoyu` 会按走哪条路给对应格式。

⚠️ **size 校验逻辑不同**：baoyu 对 `qwen-image-3.0-pro` 走 `family: "legacy"`
分支，会把 `1080x1920` 原样转成 `1080*1920` 发出——与 `gen_image.py` 一致，
实测出图成功、质量一致（米黄底、深墨线、竖版饱满、无文字）。

⚠️ **batch 规格第 4 段（`panel` 标记）baoyu 不支持**——
方形构图靠 prompt 里已拼进去的 panel 规范 + 方形画布（1:1）保证。


---

## 附：合规词表 = 单一真实来源（原 SKILL.md 正文，已下沉到本文件）

### E6.10 付费通道跑法（token-plan 额度耗尽时）

⚠️ token-plan 按**提交次数**计费，额度用尽 → 429。
额度耗尽时可用**付费 DashScope 官方通道**（key 在 profile .env）：

```bash
KEY=$(python3 -c "
import os
p = os.path.expanduser('~/.whiteboard-video/config.json')
for ln in open(p, encoding='utf-8'):
    ln = ln.strip()
    if ln.startswith('DASHSCOPE_API_KEY='):
        print(ln.split('=', 1)[1].strip().strip('\"')); break
")

scripts/gen_image.py --batch <spec> --outdir <dir> \
  --model qwen-image-3.0-pro \
  --api-key "$KEY" \
  --base-url https://dashscope.aliyuncs.com \
  --style-template wb-sketch-cream
```

⚠️ **base-url 不带 `/api/v1`**（脚本自己拼 `/api/v1/services/aigc/...`）。
⚠️ `--api-key` 是后加的（默认仍取 token-plan key）。
⚠️ 付费通道**只有 qwen-image-3.0-pro 可用** ——
`wan2.7-image-pro` 报 `403 AllocationQuota.FreeTierOnly`（免费额度耗尽，
需在控制台充值或关掉「仅用免费额度」）。

**付费通道探测技巧**（不产生图、不计费）：
传**非法 size**（如 `__INVALID__`），端点会先报参数错 ——
说明 key + 端点 + 模型名都通：

```
qwen-image-3.0-pro  400  Expected format: '<width>*<height>'   ← 全通
qwen-image          404  Model not exist.
wan2.7-image-pro    403  AllocationQuota.FreeTierOnly
```
