# TTS 粒度实测配方（换音色/换模型/换文案后自己量一遍）

⚠️ **本文件只讲「怎么自己量」** —— 选粒度的结论和对比表在
`SKILL.md §B1`（默认「按段落」，理由与数据都在那里）。
⚠️ 换音色、换模型、换 TTS 服务后**必须重测一遍**（语气切断点是主观体验，
   不同音色的表现可能不同）。

## 一句话原理

**主指标 =「语气切断点数量」= 独立合成段数 − 1**，不是段间静音秒数。
静音秒数只是辅助信号 —— 用户纠正过这个方向：
「不是中间气口的问题，是语音的阴阳顿挫的感觉、感情表达的连续性等方面的差别」。

## 量四项指标（缺一不可）

### ① 总时长

```bash
ffprobe -v error -show_entries format=duration -of csv=p=0 audio/scene-01.mp3
```

### ② 字/秒 —— 判断内容有没有丢

`总字数 / 总时长`。**各粒度之间必须基本一致**（±2%）。
某一组明显偏低 = 那组**被截断了**（内容丢了），不是「更省时间」。

### ③ 语气切断点数量 —— 流畅度的主指标

**= 独立合成段数 − 1**。这个数直接决定听感断裂次数，是选粒度时最该看的量。

```bash
# 拼成一条（每行一个文件路径，concat demuxer 要的是 file '...' 格式）
printf "file '%s'
" $W/audio/*.mp3 > $W/list.txt
ffmpeg -v error -f concat -safe 0 -i $W/list.txt -c copy -y $W/joined.mp3
ffmpeg -v info -i $W/joined.mp3 -af silencedetect=noise=-35dB:d=1.0 -f null - 2>&1 \
  | grep -cE "silence_start"
```
⚠️ 段间静音时长只是**辅助**信号（和「语气是否断裂」没有一一对应关系）。

### ④ 尾部能量 —— 判断最后一句有没有被切掉

```bash
ffmpeg -v error -i whole.mp3 -ar 16000 -ac 1 -c:a pcm_s16le -y whole.wav
python - <<'PY'
import wave, struct, math
w = wave.open("whole.wav"); n = w.getnframes(); sr = w.getframerate()
w.setpos(max(0, n - int(sr*0.4)))
raw = w.readframes(int(sr*0.4))
v = struct.unpack("<%dh" % (len(raw)//2), raw)
print("tail RMS =", math.sqrt(sum(x*x for x in v)/max(1,len(v)))/32768)
PY
```

**> 0.005 = 尾部有声 = 没被截断**；接近 0 = 最后一句丢了，必须重出。

## 判定表

| 字/秒一致？ | 尾部有声？ | 结论 |
|---|---|---|
| ✓ | ✓ | 这组内容完整，可以选它 |
| ✗ | ✓ | 服务端截断/漏字，别用 |
| ✓ | ✗ | 尾部被切，重出或换粒度 |
| ✗ | ✗ | 服务端问题，换粒度重试 |

## 选粒度的决策规则

1. **语气连贯度优先** → 切断点越少越好（整篇 0 > 按段落 4 > 按幕 11 > 按句 29）。
   ⚠️ **别用「总时长接近」代替它** —— 按幕只比整篇多 1.5 秒，但切断点差 7 个。
2. **次要约束：单次请求不能超时** —— 合成约 58ms/字，HTTP read timeout 300 秒
   → 单次安全上限约 5000 字。按段落（150-350 字/段）天然规避。
3. **画面天然对齐**（每幕一段音频 = 每幕一段动画）只在「按幕」时免费拿到；
   按段落/整篇需要从音频反推幕边界（见 `references/tts-continuity-and-alignment.md`）。
4. **段数 = 幕数** → mux 直接用，不用拼句子。
5. **段数 > 幕数** → mux 要按句范围拼（必须输出 WAV，见 SKILL.md §B2）。

## ⚠️ 拿句级时间轴的两种方式

- **TTS 侧拿不到** —— 流式协议事件里有 `sentence: {index, words}`，
  但 index 恒为 0、words 恒空 → 没有可用的句级时间轴。
- **ASR 要先探测** —— 先跑 `python scripts/asr_probe.py <音频>` 探测本环境 ASR 可用性
  （一次验完 file:// 与流式、全部候选模型名）。**探测返回 0 句 = 不可用**，
  此时别再手工试别的模型名。

## ⚠️ `storyboard.json` 的结构坑

- `sb["sentences"]` 是 **dict 列表**（每项含 `text` 等字段），**不是字符串列表**
  → `"".join(sb["sentences"])` 会报 `TypeError: sequence item 0: expected str instance, dict found`
- 要按幕取文本，用 **`sb["scenes"][i]["text"]`**（已经是整幕拼好的文本）
- 要按句取区间，用 `sb["scenes"][i]["sentenceRange"]`（1-based 闭区间）
