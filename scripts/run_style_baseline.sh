#!/usr/bin/env bash
# 11 套画风各出 2 张基线图（同一内容，跨画风可比）
set -u
cd "$(dirname "$0")/../.."   # skill 根
W="$PWD/work/style-baseline"
B="$PWD/references/regression-set/meta/style-baseline.batch.txt"
PY="$PWD/.venv/bin/python"

STYLES=(wb-sketch-cream wb-ink-notes wb-vector-flat wb-watercolor-warm \
        wb-notion-minimal wb-retro-pixel wb-screen-print wb-blueprint-tech \
        wb-nature-organic wb-fantasy-story xhs-sticker-cream)

for s in "${STYLES[@]}"; do
  grep ":baseline-${s}-" "$B" > "$W/batch-$s.txt"
  n=$(wc -l < "$W/batch-$s.txt")
  echo "=== $s ($n 张) ==="
  EXTRA=""
  if [ "$s" = "wb-sketch-cream" ]; then
    EXTRA="--ref-image assets/reference/style-ref-wb-sketch-cream-colour-rich.png"
  fi
  $PY scripts/gen_image.py --batch "$W/batch-$s.txt" --work "$W" \
      --outdir "$W/images" --style-template "$s" --ar 9:16 --no-notify $EXTRA 2>&1 \
      | tail -4
done
echo "=== 全部完成 ==="
ls "$W/images"/*.png 2>/dev/null | wc -l
