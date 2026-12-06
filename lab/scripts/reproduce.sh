#!/usr/bin/env bash
# Rebuild data, models and EVAL numbers from scratch. Run from lab/.
# DEVICE=cuda trains and scores on a GPU (about 1.5 h on a T4; CPU-only takes many hours). Latency is always CPU.
set -euo pipefail
DEVICE="${DEVICE:-cpu}"
uv sync --all-groups
uv run python train/corpus.py
uv run --project ../backend python train/build_real.py
uv run python train/train_l2.py --out models/l2 --device "$DEVICE"
uv run python train/prepare_l3.py models
uv run python train/l3_run.py train --n 3600 --accum 8 --device "$DEVICE"
uv run python train/l3_run.py epsilon --adapter
for split in val test_family test_domain real_closed real_pop; do
  for method in overlap docfree retrieval zeroshot lora; do
    uv run python train/l3_run.py rank --method "$method" --split "$split" --device "$DEVICE"
  done
done
uv run python train/evaluate.py
