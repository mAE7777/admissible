#!/usr/bin/env bash
# Rebuild data, models and EVAL numbers from scratch. Run from lab/.
# DEVICE=cuda trains and scores on a GPU (about 1.5 h on a T4; CPU-only takes many hours). Latency is always CPU.
set -euo pipefail
DEVICE="${DEVICE:-cpu}"
uv sync --all-groups
uv sync --project ../backend --frozen
if [[ "$DEVICE" == cuda* ]]; then
  # The lockfile pins CPU torch; swap in the CUDA build and stop uv run from re-syncing it away.
  uv pip install --reinstall "torch==2.7.1" --index-url https://download.pytorch.org/whl/cu126
  export UV_NO_SYNC=1
fi
uv run python train/corpus.py
uv run --project ../backend python train/build_real.py
uv run python train/train_l2.py --out models/l2 --device "$DEVICE"
uv run python train/prepare_l3.py models
# Ablation: the shuffled-option-order adapter reported as lora-shuffled in EVAL.md.
uv run python train/l3_run.py train --n 3600 --accum 8 --device "$DEVICE" --order shuffle
for split in val test_family test_domain real_closed real_pop; do
  uv run python train/l3_run.py rank --method lora --split "$split" --device "$DEVICE"
  mv "runs/l3_lora_$split.jsonl" "runs/l3_lora-shuffled_$split.jsonl"
done
uv run python train/l3_run.py train --n 3600 --accum 8 --device "$DEVICE"
uv run python train/l3_run.py epsilon --adapter
for split in val test_family test_domain real_closed real_pop; do
  for method in overlap docfree retrieval zeroshot lora; do
    uv run python train/l3_run.py rank --method "$method" --split "$split" --device "$DEVICE"
  done
done
uv run python train/evaluate.py
