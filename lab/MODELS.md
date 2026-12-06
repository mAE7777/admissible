# Model cards: admissible local attacker ladder

Two on-device attacker tiers. Inference runs on CPU only: L2 uses ONNX Runtime, L3 uses transformers.
Weights are not in git. `python -m admissible_local.fetch DIR` downloads the `models-v0.1` prerelease
assets from `mAE7777/admissible` and checks their SHA-256 against `admissible_local/SHA256SUMS.json`.
Point `ADMISSIBLE_MODEL_DIR` at `DIR`. Numbers below come from [`EVAL.md`](EVAL.md), with 95% intervals.

```python
from admissible_local import detect_clues, rank_roster
detect_clues(text)          # -> [ClueSpan(start, end, kind, score)], code-point offsets
rank_roster(text, roster)   # -> LinkageResult(ranked=[(id, p)], anonymity_set_size, scored_by_model)
```

## L2 clue detector (`l2/`, 91 MB)

| | |
|---|---|
| Task | Tag quasi-identifying spans in a document that is already surrogated: `AWARD ROLE EVENT RANK DEMOGRAPHIC PLACE DATE HEALTH AMOUNT` |
| Base | `microsoft/deberta-v3-xsmall` (22M backbone + 98M embeddings), token classification with BIO tags over the 9 kinds |
| Training | 3,600 synthetic documents, 3 epochs, AdamW lr 5e-5, batch 8, trained on a T4 (277 s). The checkpoint and the 0.3 threshold were picked on `val` |
| Held-out result | Relaxed F1 92.6 (unseen family) and 93.3 (unseen domains). Exact F1 66.4 and 85.4. Flags 0.2–1.4% of boilerplate sentences |
| CPU cost | p50 26 ms, p95 32 ms, 315 MB peak RSS |
| Runtime | Dynamic int8 ONNX, 256-token windows with overlap, BIO decoding to code-point spans, score = mean tag probability |
| Output | Spans for the parts of the text that single the person out. Names, emails and phones are not tagged: the substitution stage already handles them |

**Data.** `train/corpus.py` (seed 7) builds structured personas and writes each document from a random
subset of the persona's attributes, using paraphrased surface forms. Every mention records its span and kind,
so the labels are exact by construction. Each document also has 2–4 domain boilerplate sentences and, in 60% of
documents, one decoy sentence about another roster member. Training data covers employment, medical, asylum,
credit, HR and insurance, in the `third` and `first` template families. Evaluation uses two held-out sets: the
`record` template family (form-style lines) and two unseen domains (housing, education). Two real held-out sets
are never trained on: the five scenario-acceptance documents, labelled with GPT-5.6's archived evidence quotes,
and the ten benchmark-smoke clue lists.

**Limits.**
- `val` F1 is 1.0: the synthetic `val` split is too easy to tell models apart. Read the held-out splits instead.
- ROLE and PLACE recall is lower on the unseen `record` family.
- Exact boundaries are weaker than detection, so exact-match F1 is well below relaxed F1.
- On the real documents, sentence precision is low: the model flags contract and policy sentences that GPT-5.6
  did not quote.
- English only. Spans are candidates for review. The model does not judge whether a span is identifying given
  outside knowledge; that question belongs to L3 and the cloud attacker.

## L3 roster linkage attacker (`l3/`, 1.0 GB)

| | |
|---|---|
| Task | Given a document and N candidate records (any flat dict, or `{"id", "profile"}`), rank every candidate and estimate the anonymity-set size. It never sees which record is the subject |
| Stage 1 | Attribute-overlap z-score plus `BAAI/bge-small-en-v1.5` cosine z-score (int8 ONNX). Orders all N candidates |
| Stage 2 | `Qwen/Qwen2.5-0.5B-Instruct` scores the top 8 in one forward pass: the option-letter logits A–H after a chat prompt, softmaxed. The rest of the roster shares ε = 0.01 of mass, in retrieval order. ε is the miss rate of stage 1 on `val` |
| Anonymity set | exp(entropy) of the final distribution, an effective count of plausible candidates |
| Adapter | LoRA r16/α32 on q,k,v,o projections, merged into the released weights. Candidates stay in retrieval order during training. CUDA fp16 autocast on a T4: 3,600 training rosters, 1 epoch, lr 2e-4, gradient accumulation 8, 20 min. Kept because it beat zero-shot on `val` (77.1% vs 65.4% top-1) |
| Held-out result | Test top-1 80.5% vs 74.0% for attribute overlap (+6.5 pp [1.8, 11.0]), top-5 98.0%, ECE 0.034 |
| CPU cost | p50 1.72 s and p95 1.87 s per roster, 3.7 GB peak RSS |

**Data.** Each synthetic roster holds 8–32 records:
- **Subject and near neighbours:** all are mutations of one unseen prototype, each differing on 1–3 attributes.
  The subject is therefore not the roster medoid.
- **Strangers:** fresh personas from the same domain.

Ground truth is the subject id plus the exact anonymity set: every record consistent with every mention in the
document. The real check (R3) uses the five scenario rosters, both the closed-world four-person version and the
64-person population version. Their archived GPT-5.6 ranks are shown next to the local ranks.

**Limits.**
- Synthetic rosters reward literal attribute matches, which is where the overlap baseline is strong.
- Without the adapter, the LM is worse than overlap. The historical shuffled-order ablation is unverified; see [EVAL.md](EVAL.md).
- The 64-person real rosters leak structure: the document-free probe ranks every subject first. One real subject is ranked 12th.
- Profile-style rosters (30%) show the event as year-month only. The true anonymity set can still exclude a neighbour whose event falls on a different day of the same month, so the 'top-1 inside the true anonymity set' metric is slightly strict for those rosters.
- Real rosters are tiny: 5 scenarios.
- CPU latency is seconds per roster: `rank_roster` is a batch audit tool, not an interactive one.
- The ranking says which record fits the document best. It does not prove that a real attacker could find that
  record.
