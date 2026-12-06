#!/usr/bin/env bash
# Rebuild data, models and EVAL numbers from scratch on CPU (about 4 h on 2 vCPU). Run from lab/.
set -euo pipefail
uv sync --all-groups
uv run python train/corpus.py
uv run --project ../backend python train/build_real.py
uv run python train/train_l2.py --out models/l2
uv run python train/prepare_l3.py models
uv run python train/l3_run.py train --n 600
uv run python train/l3_run.py epsilon --adapter
for split in val test_family test_domain real_closed real_pop; do
  for method in overlap retrieval zeroshot lora; do
    uv run python train/l3_run.py rank --method "$method" --split "$split"
  done
done
uv run python train/evaluate.py
