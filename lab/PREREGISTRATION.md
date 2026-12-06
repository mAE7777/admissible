# Preregistered protocol for L2 and L3

This protocol records the plan before training. Read the [evaluation results](EVAL.md) alongside the
[deviations from this protocol](EVAL.md#deviations-from-the-pre-registration).

## Data and splits

- Synthetic corpus from `train/corpus.py` (seed 7). Clue spans and roster identity are known by construction.
  - `train` / `val`: domains employment, medical, asylum, credit, hr, insurance; template families `third`, `first`.
  - `test_family`: the same domains, held-out template family `record` (form-style lines, unseen phrasings).
  - `test_domain`: held-out domains housing and education, all families.
- Real held-out (never trained on, never used to pick thresholds):
  - R1: the five `evaluation/scenario-acceptance-*` scenarios. Text = the surrogated closed-world candidate;
    teacher labels = GPT-5.6 evidence quotes (closed-world and web-linkage tiers, union).
  - R2: the ten non-direct cases of `evaluation/benchmark-smoke-cases.json`; labels = `identifying_clues`.
  - R3 (L3): the five closed-world four-person rosters and the 64-person linkage populations rebuilt by
    `backend/scripts/scenario_acceptance.py`.
- Thresholds, checkpoints and the LoRA keep/drop decision are chosen on `val` only.

## L2 clue detector metrics

- Primary: micro span F1 on `test_family` and `test_domain`, relaxed match (same kind, any character overlap,
  each gold and predicted span matched at most once). Secondary: exact match (same start, end, kind) and
  kind-agnostic relaxed match. Per-kind precision, recall and F1 for all nine kinds.
- R1: sentence recall (share of GPT-5.6-quoted sentences holding at least one predicted span) and sentence
  precision (share of sentences with a predicted span that GPT-5.6 quoted).
- R2: clue recall (share of gold clue phrases overlapped by a predicted span); span precision (share of
  predicted spans overlapping a gold phrase; a lower bound, since gold lists are incomplete).
- Baseline: a rule detector (dates, money, ordinals/superlatives, award words, title-case runs).
- Intervals: 95% percentile bootstrap over documents, 1000 resamples.

## L3 linkage attacker metrics

- Primary: top-1 accuracy of the subject on `test_family` ∪ `test_domain`, compared with the attribute-overlap
  baseline by a paired bootstrap of the difference. "Beats the baseline" means the 95% interval of
  (L3 − baseline) top-1 lies above zero. If it does not, the report says so.
- Secondary: top-5 accuracy, MRR, top-1-in-anonymity-set (top guess is consistent with every mention, the
  best any attacker can do), expected calibration error of the top-1 probability (10 equal-width bins),
  Brier score, Spearman correlation between predicted effective anonymity-set size and the true set size.
- Proportions get Wilson 95% intervals; differences, ECE and correlations get bootstrap intervals.
- R3: subject rank and top-1 for each scenario, next to GPT-5.6's archived rank.

## Systems metrics (this VM: 2 vCPU, no GPU)

- CPU latency p50 / p95 per document (L2) and per roster query (L3), after one warm-up call.
- Peak resident memory of a fresh process that loads the model and runs the queries.
- Artifact size on disk.
