#!/usr/bin/env python3
"""
幕边界反推探针（alignment probe）。

回答：「如果配音改成整篇/段落级一次提交，音画还能不能对齐？」

做法：整篇音频的静音段 = 候选切点；DP 给每个幕边界选一个切点，
最小化「实际切点 − 按字数比例推算的目标切点」的偏差。

为什么必须切在静音段中点：
- 切在停顿中间 → 不爆音、不切字
- 切点落在句中 → 字被切一半，听感比 0.4s 的位置误差更糟

用法：
    python scripts/align_probe.py --audio whole.mp3 --storyboard work/demo/storyboard.json
    python scripts/align_probe.py --audio whole.mp3 --storyboard sb.json --json out.json

⚠️ 这是**评估探针**，不是管线的一部分 —— wb.py 尚未接入这条路线。
   先跑它拿实测数字，再决定要不要改 TTS 粒度。
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from storyboard import split_paragraphs  # noqa: E402


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def detect_silences(path: Path, noise_db: float = -35.0,
                    min_sil: float = 0.12) -> list[tuple[float, float]]:
    """返回 [(静音中点, 静音时长)]，按时间升序。"""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af",
         f"silencedetect=noise={noise_db}dB:d={min_sil}", "-f", "null", "-"],
        capture_output=True, text=True)
    out = proc.stderr
    segs = []
    for m in re.finditer(r"silence_start: ([\d.]+)\s*\n?.*?silence_end: ([\d.]+)",
                         out):
        s, e = float(m.group(1)), float(m.group(2))
        if e > s:
            segs.append(((s + e) / 2.0, e - s))
    segs.sort()
    return segs


def dp_align(cands: list[tuple[float, float]],
             targets: list[float]) -> list[tuple[float, float]] | None:
    """
    给 len(targets) 个边界，各选一个候选切点（严格递增），最小化 Σ|实际-目标|。
    返回 [(切点时间, 命中静音时长)]，失败返回 None。
    """
    n = len(cands)
    K = len(targets)
    if n == 0 or K == 0 or n < K:
        return None
    INF = float("inf")
    dp = [[INF] * n for _ in range(K)]
    bk = [[-1] * n for _ in range(K)]
    for j in range(n):
        dp[0][j] = abs(cands[j][0] - targets[0])
    for i in range(1, K):
        for j in range(i + 1, n):
            best, bj = INF, -1
            for k in range(i - 1, j):
                if dp[i - 1][k] < INF:
                    c = dp[i - 1][k] + abs(cands[j][0] - targets[i])
                    if c < best:
                        best, bj = c, k
            dp[i][j] = best
            bk[i][j] = bj
    last = min(range(K - 1, n), key=lambda j: dp[K - 1][j])
    if dp[K - 1][last] == INF:
        return None
    path = [last]
    for i in range(K - 1, 0, -1):
        path.append(bk[i][path[-1]])
    path.reverse()
    return [(cands[j][0], cands[j][1]) for j in path]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True, help="整篇/段落级音频文件")
    ap.add_argument("--storyboard", required=True, help="storyboard.json")
    ap.add_argument("--json", help="把结果写到该文件")
    ap.add_argument("--noise-db", type=float, default=-35.0)
    ap.add_argument("--min-silence", type=float, default=0.12)
    args = ap.parse_args()

    audio = Path(args.audio)
    sb = json.loads(Path(args.storyboard).read_text(encoding="utf-8"))
    scenes = sb["scenes"]
    total = probe_duration(audio)

    sents = [s["text"] if isinstance(s, dict) else s for s in sb["sentences"]]
    weights = [max(1, len(s)) for s in sents]
    cumw = []
    acc = 0
    for w in weights:
        acc += w
        cumw.append(acc)
    totw = acc or 1

    # 幕边界 = 除最后一幕外，每幕最后一句的句号位置（1-based 句号）
    bounds = [sc["sentenceRange"][1] for sc in scenes[:-1]]
    # 目标切点：按字数比例（不能用「按句合成时长」当目标，会带进系统性漂移）
    targets = [total * cumw[b - 1] / totw for b in bounds]

    sils = detect_silences(audio, args.noise_db, args.min_silence)
    print(f"音频时长 {total:.2f}s | 静音段 {len(sils)} 个（>={args.min_silence}s）")
    if sils:
        ds = [d for _, d in sils]
        print(f"  静音时长：最短 {min(ds):.3f} 中位 {sorted(ds)[len(ds)//2]:.3f} "
              f"最长 {max(ds):.3f}")
    print(f"幕边界 {len(bounds)} 个 → {bounds}")

    picked = dp_align(sils, targets)
    if picked is None:
        print("❌ 候选静音点不足，无法对齐 → 音画对齐不可行")
        return 1

    errs = []
    print("\n=== 幕边界对齐 ===")
    for i, (b, (at, sil)) in enumerate(zip(bounds, picked)):
        tgt = targets[i]
        err = at - tgt
        errs.append(abs(err))
        print(f"  句{b:>2}末 目标 {tgt:7.2f}s  实际 {at:7.2f}s  "
              f"偏差 {err:+5.2f}s  静音 {sil:.3f}s  「…{sents[b-1][-12:]}」")

    es = sorted(errs)
    print(f"\n偏差：最大 {max(errs):.2f}s | 中位 {es[len(es)//2]:.2f}s | "
          f"平均 {sum(errs)/len(errs):.2f}s")
    for th in (0.3, 0.5, 0.8, 1.2):
        print(f"  <{th}s: {sum(1 for e in errs if e<th)}/{len(errs)}")

    # 对照：静音时长区分不了句号与逗号 —— 这是精度天花板的根因
    non_boundary = [b for b in range(1, len(sents))
                    if b not in bounds and b < len(sents)]
    def nearest_sil(b):
        t = total * cumw[b - 1] / totw
        return min(sils, key=lambda c: abs(c[0] - t))
    nb = [nearest_sil(b) for b in non_boundary]
    if nb and picked:
        print(f"\n对照：幕边界命中静音中位 "
              f"{sorted(d for _, d in picked)[len(picked)//2]:.3f}s vs "
              f"非幕边界 {sorted(d for _, d in nb)[len(nb)//2]:.3f}s")
        print("  → 两者接近 = 静音时长区分不了句号/逗号，DP 本质是按比例猜，"
              "精度天花板就在这个量级")

    if args.json:
        Path(args.json).write_text(json.dumps(
            {"total": total, "bounds": bounds,
             "targets": targets,
             "picked": [{"time": at, "silence": sil}
                        for at, sil in picked],
             "errors": errs}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8")
        print(f"\n已写 {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
