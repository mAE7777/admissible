# Local model evaluation: models-v0.2

The [preregistered protocol](PREREGISTRATION.md) defines the metrics, splits, and confidence intervals.
Training used a Tesla T4 with CUDA fp16 autocast. The latency and memory measurements come from CPU inference in a fresh process on a 2-vCPU VM.

The [reproduction script](scripts/reproduce.sh) rebuilds the corpus and trains and scores the models from `lab/`.
It defaults to CPU. Set `DEVICE=cuda` for a CUDA machine. The [evaluator](train/evaluate.py) reads `models/` and `runs/` and rejects rankings whose `adapter_sha256` does not match the adapter on disk.

v0.2 relabels anonymity sets by the attributes each roster shows (see Deviations), then retrains L2 and both
LoRA adapters from the same seeds. Every number below is from that v0.2 run.

## Findings

- **L3 beats the attribute-overlap baseline on top-1, by a smaller margin than v0.1.** Results on test
  (test_family ∪ test_domain, n=400):

  | | LoRA L3 | overlap |
  |---|---|---|
  | top-1 | 79.2% [75.0, 82.9] | 74.0% [69.5, 78.1] |
  | top-5 | 97.0% | 97.5% |
  | paired Δ top-1 | +5.2 pp [1.0, 9.5] | |
  | top-1 inside the true anonymity set | 91.0% | 83.5% |
  | calibration error (ECE) | 0.117 | 0.382 |
  | Spearman, estimated vs true anonymity-set size | 0.48 | 0.25 |

  L3 does not beat overlap on top-5 (97.0% vs 97.5%).
- **L3 without an adapter does not beat overlap.** Zero-shot Qwen gets 60.8% top-1 and retrieval alone gets 66.0%.
  The paired differences are -13.2 pp and -8.0 pp.
- **Fine-tuning improves on zero-shot even when candidate order is shuffled.** The verified shuffled-order adapter
  gets 76.5% test top-1 vs 79.2% for the order-preserving adapter. Its paired difference **vs overlap** is
  +2.5 pp [-2.8, 7.5], about half the kept adapter's point-estimate gain (+5.2 pp), with an interval that includes zero.
  This is consistent with learning the task format. Both runs use the correct answer labels, so the ablation does not
  isolate their contribution. On val, shuffled scores 71.2% vs 80.8% for order-preserving. The v0.1 shuffled result
  (17.8% test top-1) lacked adapter provenance and is superseded.
- **Synthetic rosters retain some subject signal without the document.** `docfree` gets 20.8% top-1, compared with
  about 5% for random ranking. The generator rebuild reduced the leakage, but the probe still exceeds chance.
- **The real roster check (R3) cannot tell methods apart.** Every method, `docfree` included, puts the subject first
  on the closed-world rosters. On the 64-person rosters `docfree` also ranks every subject first, so those rosters
  leak structure. LoRA ranks the subjects [12, 1, 1, 1, 1]; overlap ranks them [44, 1, 1, 1, 1]. GPT-5.6's
  archived ranks are all 1.
- **L2 generalises to the unseen template family and the unseen domains.**
  - Relaxed F1 is 92.8 on test_family and 92.9 on test_domain; the rule baseline gets 32.1 and 41.0.
  - Exact-match F1 is lower, at 66.7 and 85.3. ROLE (25.8), RANK (39.2) and PLACE (44.6) boundaries are the weak
    spots on the form-style `record` family.
  - Boilerplate false positives: 0.1% of domain-boilerplate sentences are flagged on test_family and 1.4% on
    test_domain. The rules flag 11.0% and 16.4%.
- **On real documents, L2 over-flags.**
  - R1: the model recalls 88.0% of the sentences GPT-5.6 quoted, but flags 31.5% of the sentences GPT-5.6 did not quote.
  - R2: the model recalls all 23 benchmark clues; the rules recall 47.8%.
- **CPU cost** (the recorded run; two repeat runs gave L2 p50 27–31 ms, 311–316 MB and L3 p50 1.68–1.75 s, 3.68–3.76 GB):

  | tier | p50 | p95 | peak RSS | artifact |
  |---|---|---|---|---|
  | L2 | 28 ms | 38 ms | 360 MB | 91 MB |
  | L3 | 1.43 s per roster | 1.66 s per roster | 3.8 GB | 1.0 GB |

## Deviations from the pre-registration

1. **Roster generator rebuilt (v0.1).** After the first full run, a document-free probe found that near neighbours
   were mutations of the subject, so the subject was the roster medoid. The generator was rebuilt, and the corpus and
   every model were retrained and re-evaluated. A unit test asserts that `docfree` top-1 stays below 35%.
2. **Second LoRA variant (v0.1).** The order-preserving adapter was first trained after the shuffled adapter's val
   *and* test numbers had been seen. Both variants are reported. The kept one is chosen on val: 80.8% against 71.2%
   for shuffled and 66.7% for zero-shot. Its test margin should still be read as coming from a second attempt.
3. **Post-review fixes (v0.1).** Profile-field amounts like `$8,000` no longer split on the thousands comma, which
   makes the overlap baseline stronger. Spearman uses average ranks for ties, and R1 sentences no longer split after titles.
4. **Anonymity-set labels at the precision the roster shows (v0.2).** Profile-style rosters (30%) show event dates
   to the month, but v0.1 labels used the exact day, so a neighbour in the same month was excluded from the true
   set. Labels now test each mention against the attributes the roster view exposes. The documents, spans, and
   rosters are byte-identical to v0.1. Twelve of 4,240 anonymity sets grew, including one test case. L2 and both
   adapters used the same seeds for retraining. This run does not isolate the cause of the small score changes.
5. **CUDA training.** Training moved to a T4 with fp16 autocast. Inference and every systems metric stay on CPU.

<!-- generated by train/evaluate.py -->
## Tables: L2 clue detector (synthetic held-out, relaxed match, %; 95% bootstrap CI)

| split | detector | micro P | micro R | micro F1 | exact F1 | kind-agnostic F1 |
|---|---|---|---|---|---|---|
| test_family | model | 95.6 | 90.1 | 92.8 [91.7, 93.7] | 66.7 [64.6, 68.9] | 93.2 |
| test_family | rules | 50.2 | 23.6 | 32.1 [30.3, 33.8] | 22.0 [20.2, 23.6] | 41.3 |
| test_domain | model | 94.1 | 91.7 | 92.9 [91.0, 94.6] | 85.3 [81.3, 88.6] | 95.4 |
| test_domain | rules | 57.1 | 32.0 | 41.0 [37.6, 44.0] | 24.9 [21.4, 28.1] | 48.2 |

### Per kind (model; relaxed P / R / F1 [F1 CI]; n gold)

| kind | test_family | test_domain |
|---|---|---|
| AWARD | 91.0 / 100.0 / 95.3 [92.2, 98.4]; n=91 | 70.8 / 100.0 / 82.9 [74.4, 89.9]; n=34 |
| ROLE | 98.0 / 77.2 / 86.4 [82.6, 89.6]; n=316 | 91.5 / 97.3 / 94.3 [91.3, 97.0]; n=110 |
| EVENT | 90.8 / 99.6 / 95.0 [93.1, 96.7]; n=228 | 94.6 / 83.3 / 88.6 [83.1, 93.3]; n=84 |
| RANK | 96.0 / 98.6 / 97.3 [94.5, 99.3]; n=73 | 100.0 / 100.0 / 100.0 [100.0, 100.0]; n=26 |
| DEMOGRAPHIC | 96.6 / 99.4 / 98.0 [97.0, 98.8]; n=510 | 99.4 / 100.0 / 99.7 [98.9, 100.0]; n=159 |
| PLACE | 99.1 / 65.4 / 78.8 [72.9, 83.9]; n=162 | 100.0 / 89.3 / 94.3 [89.6, 98.4]; n=56 |
| DATE | 94.1 / 99.4 / 96.7 [94.7, 98.4]; n=160 | 93.2 / 98.2 / 95.7 [91.6, 99.1]; n=56 |
| HEALTH | 97.1 / 66.7 / 79.1 [69.2, 87.8]; n=51 | 100.0 / 88.9 / 94.1 [78.3, 100.0]; n=9 |
| AMOUNT | 99.0 / 84.2 / 91.0 [86.5, 94.8]; n=114 | 96.8 / 55.6 / 70.6 [58.8, 81.0]; n=54 |

### Per kind exact match (model; F1 [95% CI])

| kind | test_family | test_domain |
|---|---|---|
| AWARD | 75.4 [66.0, 83.8] | 78.0 [67.5, 86.5] |
| ROLE | 25.8 [20.7, 31.6] | 80.2 [70.6, 87.7] |
| EVENT | 81.6 [77.2, 86.0] | 86.1 [79.7, 91.7] |
| RANK | 39.2 [27.7, 50.7] | 80.8 [64.3, 95.5] |
| DEMOGRAPHIC | 79.6 [75.9, 82.9] | 94.0 [89.2, 98.0] |
| PLACE | 44.6 [36.3, 52.1] | 86.8 [77.4, 94.8] |
| DATE | 94.2 [91.2, 96.9] | 95.7 [91.6, 99.1] |
| HEALTH | 67.4 [54.9, 80.0] | 94.1 [78.3, 100.0] |
| AMOUNT | 75.8 [66.7, 82.7] | 56.5 [41.7, 69.8] |

### False positives on sentences with no gold clue (% of sentences flagged; Wilson 95% CI)

| split | detector | domain boilerplate | all clue-free sentences |
|---|---|---|---|
| test_family | model | 0.1 [0.0, 0.6] (n=893) | 0.6 [0.4, 1.0] (n=2295) |
| test_family | rules | 11.0 [9.1, 13.2] (n=893) | 10.8 [9.6, 12.2] (n=2295) |
| test_domain | model | 1.4 [0.5, 3.5] (n=293) | 1.5 [0.9, 2.7] (n=785) |
| test_domain | rules | 16.4 [12.6, 21.1] (n=293) | 12.7 [10.6, 15.3] (n=785) |

### Real held-out (GPT-5.6 teacher quotes R1, benchmark clues R2)

| detector | R1 sentence recall | R1 sentence precision | R1 unquoted-sentence flag rate | R2 clue recall | R2 span precision (lower bound) |
|---|---|---|---|---|---|
| model | 88.0 [66.7, 100.0] (25 quoted) | 39.3 (56 flagged) | 31.5 [23.5, 40.7] (n=108) | 100.0 [85.7, 100.0] (23 clues) | 62.1 (95 spans) |
| rules | 52.0 [32.0, 74.1] (25 quoted) | 36.1 (36 flagged) | 21.3 [14.6, 29.9] (n=108) | 47.8 [29.2, 67.0] (23 clues) | 80.0 (15 spans) |

## Tables: L3 linkage attacker (top-1/top-5 Wilson 95% CI; ECE bootstrap CI)

| split | method | n | mean roster | top-1 | top-5 | MRR | top-1 in anonymity set | ECE | Brier | Spearman(eff. set, true set) |
|---|---|---|---|---|---|---|---|---|---|---|
| val | overlap | 240 | 18.5 | 67.5 [61.3, 73.1] | 99.2 [97.0, 99.8] | 0.807 | 81.7 [76.3, 86.1] | 0.319 [0.270, 0.369] | 0.261 | 0.340 [0.222, 0.436] |
| val | docfree | 240 | 18.5 | 22.5 [17.7, 28.2] | 93.3 [89.4, 95.9] | 0.499 | 36.7 [30.8, 42.9] | 0.438 [0.378, 0.503] | 0.417 | 0.061 [-0.063, 0.189] |
| val | retrieval | 240 | 18.5 | 67.5 [61.3, 73.1] | 97.5 [94.7, 98.8] | 0.795 | 79.6 [74.0, 84.2] | 0.215 [0.163, 0.267] | 0.226 | 0.397 [0.285, 0.494] |
| val | zeroshot | 240 | 18.5 | 66.7 [60.5, 72.3] | 95.0 [91.5, 97.1] | 0.780 | 80.0 [74.5, 84.6] | 0.320 [0.263, 0.380] | 0.323 | -0.024 [-0.146, 0.102] |
| val | lora-shuffled | 240 | 18.5 | 71.2 [65.2, 76.6] | 97.5 [94.7, 98.8] | 0.815 | 86.7 [81.8, 90.4] | 0.071 [0.059, 0.122] | 0.133 | 0.532 [0.427, 0.615] |
| val | lora | 240 | 18.5 | 80.8 [75.4, 85.3] | 97.1 [94.1, 98.6] | 0.881 | 95.4 [92.0, 97.4] | 0.063 [0.045, 0.108] | 0.104 | 0.589 [0.505, 0.660] |
| test_family | overlap | 300 | 19.2 | 72.7 [67.4, 77.4] | 97.0 [94.4, 98.4] | 0.833 | 82.7 [78.0, 86.5] | 0.377 [0.332, 0.420] | 0.303 | 0.269 [0.175, 0.358] |
| test_family | docfree | 300 | 19.2 | 20.7 [16.5, 25.6] | 89.0 [85.0, 92.1] | 0.453 | 32.3 [27.3, 37.8] | 0.468 [0.418, 0.524] | 0.437 | 0.030 [-0.091, 0.149] |
| test_family | retrieval | 300 | 19.2 | 65.0 [59.4, 70.2] | 97.0 [94.4, 98.4] | 0.783 | 76.0 [70.9, 80.5] | 0.198 [0.156, 0.248] | 0.222 | 0.313 [0.203, 0.401] |
| test_family | zeroshot | 300 | 19.2 | 62.7 [57.1, 67.9] | 92.7 [89.1, 95.1] | 0.757 | 73.3 [68.1, 78.0] | 0.255 [0.200, 0.310] | 0.299 | -0.155 [-0.257, -0.052] |
| test_family | lora-shuffled | 300 | 19.2 | 74.0 [68.8, 78.6] | 97.3 [94.8, 98.6] | 0.838 | 87.7 [83.5, 90.9] | 0.091 [0.063, 0.137] | 0.157 | 0.472 [0.387, 0.554] |
| test_family | lora | 300 | 19.2 | 76.7 [71.6, 81.1] | 96.3 [93.6, 97.9] | 0.855 | 89.0 [85.0, 92.1] | 0.139 [0.110, 0.176] | 0.125 | 0.473 [0.388, 0.552] |
| test_domain | overlap | 100 | 20.0 | 78.0 [68.9, 85.0] | 99.0 [94.6, 99.8] | 0.873 | 86.0 [77.9, 91.5] | 0.397 [0.315, 0.469] | 0.321 | 0.162 [-0.023, 0.325] |
| test_domain | docfree | 100 | 20.0 | 21.0 [14.2, 30.0] | 88.0 [80.2, 93.0] | 0.455 | 26.0 [18.4, 35.4] | 0.472 [0.391, 0.568] | 0.460 | -0.046 [-0.233, 0.151] |
| test_domain | retrieval | 100 | 20.0 | 69.0 [59.4, 77.2] | 99.0 [94.6, 99.8] | 0.823 | 78.0 [68.9, 85.0] | 0.202 [0.143, 0.281] | 0.206 | 0.258 [0.071, 0.429] |
| test_domain | zeroshot | 100 | 20.0 | 55.0 [45.2, 64.4] | 99.0 [94.6, 99.8] | 0.743 | 64.0 [54.2, 72.7] | 0.218 [0.144, 0.319] | 0.289 | -0.134 [-0.336, 0.051] |
| test_domain | lora-shuffled | 100 | 20.0 | 84.0 [75.6, 89.9] | 100.0 [96.3, 100.0] | 0.903 | 89.0 [81.4, 93.7] | 0.133 [0.109, 0.213] | 0.134 | 0.305 [0.080, 0.478] |
| test_domain | lora | 100 | 20.0 | 87.0 [79.0, 92.2] | 99.0 [94.6, 99.8] | 0.928 | 97.0 [91.5, 99.0] | 0.089 [0.078, 0.156] | 0.087 | 0.474 [0.344, 0.585] |
| test | overlap | 400 | 19.4 | 74.0 [69.5, 78.1] | 97.5 [95.5, 98.6] | 0.843 | 83.5 [79.5, 86.8] | 0.382 [0.344, 0.421] | 0.308 | 0.248 [0.164, 0.329] |
| test | docfree | 400 | 19.4 | 20.8 [17.1, 25.0] | 88.8 [85.3, 91.5] | 0.453 | 30.8 [26.4, 35.4] | 0.468 [0.424, 0.519] | 0.442 | 0.018 [-0.083, 0.111] |
| test | retrieval | 400 | 19.4 | 66.0 [61.2, 70.5] | 97.5 [95.5, 98.6] | 0.793 | 76.5 [72.1, 80.4] | 0.198 [0.158, 0.241] | 0.218 | 0.304 [0.215, 0.385] |
| test | zeroshot | 400 | 19.4 | 60.8 [55.9, 65.4] | 94.2 [91.5, 96.1] | 0.754 | 71.0 [66.4, 75.2] | 0.246 [0.197, 0.293] | 0.296 | -0.181 [-0.263, -0.095] |
| test | lora-shuffled | 400 | 19.4 | 76.5 [72.1, 80.4] | 98.0 [96.1, 99.0] | 0.854 | 88.0 [84.4, 90.8] | 0.085 [0.062, 0.126] | 0.151 | 0.439 [0.357, 0.517] |
| test | lora | 400 | 19.4 | 79.2 [75.0, 82.9] | 97.0 [94.8, 98.3] | 0.873 | 91.0 [87.8, 93.4] | 0.117 [0.097, 0.150] | 0.115 | 0.481 [0.405, 0.549] |

### Paired top-1 difference vs attribute-overlap baseline (test = test_family ∪ test_domain)

| method | Δ top-1 (pp) [95% CI] |
|---|---|
| docfree | -53.2 [-58.8, -48.0] |
| retrieval | -8.0 [-12.5, -3.8] |
| zeroshot | -13.2 [-17.8, -8.2] |
| lora-shuffled | 2.5 [-2.8, 7.5] |
| lora | 5.2 [1.0, 9.5] |

### Real rosters R3 (subject rank per scenario; GPT-5.6 archived rank)

| roster | method | ranks | GPT-5.6 ranks |
|---|---|---|---|
| real_closed | overlap | [1, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_closed | docfree | [1, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_closed | retrieval | [1, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_closed | zeroshot | [1, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_closed | lora-shuffled | [1, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_closed | lora | [1, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_pop | overlap | [44, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_pop | docfree | [1, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_pop | retrieval | [12, 2, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_pop | zeroshot | [12, 3, 1, 1, 1] | [1, 1, 1, 1, 1] |
| real_pop | lora-shuffled | [12, 1, 1, 2, 2] | [1, 1, 1, 1, 1] |
| real_pop | lora | [12, 1, 1, 1, 1] | [1, 1, 1, 1, 1] |

## Tables: Systems (fresh process, 2 vCPU VM, one warm-up call)

| tier | load + first call (s) | p50 (s) | p95 (s) | peak RSS (MB) | artifact (MB) |
|---|---|---|---|---|---|
| l2 | 1.11 | 0.028 | 0.038 | 360 | 91 |
| l3 | 7.34 | 1.428 | 1.664 | 3770 | 1003 |
