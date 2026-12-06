# admissible

Redacting names from a sensitive document doesn't remove the clues that can identify someone.<br>
**Market signal:** 78% of surveyed AI users brought their own AI tools to work ([Microsoft/LinkedIn, 2024](https://news.microsoft.com/2024/05/08/microsoft-and-linkedin-release-the-2024-work-trend-index-on-the-state-of-ai-at-work/)).<br>
Admissible gives people and agents a local gate before they share a document: release a tested copy with a signed receipt, or hold it and explain why.

## Try the offline demo

From a checkout with [uv](https://docs.astral.sh/uv/), Node.js 22 and pnpm 10.17 on PATH:

```sh
uvx --from . admissible serve
```

Open <http://127.0.0.1:8787>. Pick **Watch the gate clear a document** or **Watch the gate hold a document**. Both are recorded synthetic runs: no API key, Ollama, or model downloads. The first build may fetch dependencies; the demo runs offline once installed.

[See a scoped clearance](evaluation/screenshots/verdict-live-desktop.png) · [See a hold](evaluation/screenshots/verdict-refusal-mobile.png)

## How it works

```mermaid
flowchart LR
    subgraph LOCAL["On your device · browser / CLI / MCP"]
        IN["Document + subject + task"] --> VAULT["Confirm identifiers and must-keep facts; replace identifiers locally"]
        VAULT --> L0["L0 · direct identifier rules"]
        L0 --> L1["L1 · spaCy named entities"]
        L1 --> L2["L2 · local contextual clue detector"]
        L2 --> L3["L3 · local linkage against an optional roster"]
        L3 --> GATE["Local controller · consent, exact spans, task facts, edit limits"]
        GATE --> RESULT["Scoped clearance + signed receipt, or hold"]
    end
    subgraph REMOTE["Outside your device"]
        L4["L4 · GPT-5.6 discovery + separate holdout"]
    end
    GATE -->|"Opt-in only: working copy before clearance"| L4
    L4 -->|"Ranked guesses + quoted clues"| GATE
```

The raw document, task, roster, vault, and restore operation stay local in the product. If you opt into L4, the working copy may still identify someone **when it is sent**. Remote guesses cannot edit it: a local Ollama model can propose a rewrite, but deterministic code authorizes the exact span, preserves task facts, and rolls back regressions. If an identifying fact is essential to the task, the gate holds and names the conflict.

## Evidence, not an anonymity claim

| Evidence | Result | What it supports |
|---|---|---|
| **Historical** · [15 authored public-figure cases](evaluation/benchmark-smoke-report.md) | Re-identified: **15/15** raw → **9/15** direct-redaction baseline → **5/15** Admissible | Earlier controller, July 2026. Small smoke set, not a release bar. |
| **Historical** · [5 fictional private-person scenarios](evaluation/scenario-acceptance-report.md) | Cleared: **5/5** text-only, **0/5** web + 64 synthetic records, **0/5** closed-world roster of four. Utility **94/100** mean, but only **1/5** strictly equivalent and **2/5** equal in practical value. | Whole workflow passed **0/5**. The text-only result did not survive auxiliary linkage. |
| **Current** · [offline replay and ladder](backend/tests/test_offline_evaluation.py) | **15 + 5** archived cases replay with **0** remote calls; ladder exercises **20** cases with fake L2/L3 adapters. | Archive integrity and integration, not effectiveness of the current controller or models. |
| **Current** · [browser verification](evaluation/playwright_ui_check.py) | **15** axe states, **0** violations; **35** requests, **0** unexpected origins. | Recorded and local live journeys exercised; not a comprehensive accessibility audit. |
| **Lab · [L2 clues](lab/EVAL.md)** | Held-out relaxed F1 **92.8 / 92.9** vs rules **32.1 / 41.0** (family / domain). CPU p50/p95 **28 / 38 ms**, **360 MB** peak RSS. | On real documents, L2 recalled **88.0%** of GPT-5.6-quoted sentences but flagged **31.5%** of unquoted sentences; it over-flags contracts and boilerplate. |
| **Lab · [L3 roster linkage](lab/EVAL.md)** | LoRA top-1 **79.2% [75.0, 82.9]** vs overlap **74.0% [69.5, 78.1]**, paired **+5.2 pp [1.0, 9.5]**; top-5 **97.0% vs 97.5%** (no gain). Anonymity-set Spearman **0.48 vs 0.25**. CPU p50/p95 **1.43 / 1.66 s**, **3.8 GB** peak RSS. | Adapter order chosen after seeing an earlier run's test results; the synthetic roster generator was rebuilt. Real 64-person rosters leak structure and cannot rank methods. |

L3 fine-tuning with shuffled candidate order still reaches **76.5%** top-1 (vs **60.8%** zero-shot). Its gain over overlap, **+2.5 pp [-2.8, 7.5]**, is about half the released adapter's point-estimate gain, with an interval that includes zero. Both adapters use correct answer labels, so this does not isolate the labels' contribution.

The next question is whether local models can catch linkage before egress without holding too many usable documents. See the [decision trail](docs/decisions.tsv) and [guidance ablation](evaluation/ablation/report.md).

## CLI, MCP and receipts

```sh
uvx --from . admissible check document.txt --subject "Mara Voss" --task "Summarize the report"
uvx --from . admissible verify receipt.json --candidate cleared.txt
uvx --from . admissible mcp
```

- **CLI:** exit `0` prints JSON with `cleared_text` and `receipt`; `2` is a hold with a reason and no cleared text; `1` is an error. The subject must match a local suggestion. Add `--roster people.csv` (columns `identity`, optional `profile`) or a JSON array with those keys. Only `--allow-remote` enables L4.
- **Receipt:** signing is supported on macOS and Linux only. On non-POSIX platforms, release holds without a receipt. Save the JSON `receipt` and the exact cleared UTF-8 bytes (no added newline), or download both from the UI. Ed25519 binds the candidate hash, policy and tier versions, outcomes, and limits to the local signing key. Without `--candidate`, verification authenticates the receipt only. Keep the signing key private and retain it to verify older receipts.
- **MCP:** launch the command above in a trusted local stdio client. Tools are `check`, `restore`, and `verify`. Restore uses the cleared session ID in the same process. The server cannot control what your MCP client sends to its model.
- **Readiness:** `uvx --from . admissible doctor` reports installed tiers, the configured loopback Ollama model and digest, key presence, port, and signing-key status as JSON. Exits: `0` ready, `2` degraded, `1` blocked.
- **Optional local models:** From the checkout, run `uv sync --extra local`. Intel Macs get L2 without PyTorch; L3 is unavailable there. Run `uv run --no-sync python -m admissible_local.fetch "$HOME/.local/share/admissible/models-v0.2"` (add `--only l2` for an L2-only installation). Set `ADMISSIBLE_MODEL_DIR` to that directory and use `uv run --no-sync admissible doctor` to test model loading. L3 holds on a top-five subject rank or estimated anonymity set below five. A supplied roster requires a working L3; receipts identify the verified artifact for each local model that ran.

## Limits

- One protected person per run; English only; at most 12,000 normalized Unicode code points. A supplied roster stays local and must be tested before release. Unavailable or skipped tiers are not passes.
- A clearance covers the exact tested bytes and checks. Unknown outside records, future attackers, and residual clues can change the result. A receipt is evidence of a check, not proof of anonymity.
- Live L4 needs an OpenAI key; the optional local rewrite path uses loopback Ollama (default `qwen3.5:4b`). The app never sends the released copy to your downstream AI for you.

[MIT license](LICENSE)
