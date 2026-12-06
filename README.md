# Admissible

Removing names from a sensitive document does not remove the clues that identify someone. A job title, an award, and a date can still point to one person. That matters when people paste work into AI tools: 78% of surveyed AI users said they brought their own AI tools to work in the [2024 Microsoft and LinkedIn Work Trend Index](https://news.microsoft.com/2024/05/08/microsoft-and-linkedin-release-the-2024-work-trend-index-on-the-state-of-ai-at-work/).

Admissible checks **one document about one protected person for one downstream task**. You review the identifiers and the facts the task needs. Admissible replaces identifiers locally and tests the resulting copy. It releases the exact tested text with a signed receipt, or holds the document and tells you what blocked release.

## Try the offline demo

From the repository root, with [uv](https://docs.astral.sh/uv/), Node.js 22, and pnpm 10.17 on your PATH:

```sh
uvx --from . admissible serve
```

Open <http://127.0.0.1:8787>. Choose **Watch the gate clear a document** or **Watch the gate hold a document**. These are recorded synthetic runs. The first build can download dependencies. The demo itself needs no network, API key, Ollama, or model weights.

[See a clearance](evaluation/screenshots/verdict-live-desktop.png) or [see a hold](evaluation/screenshots/verdict-refusal-mobile.png).

## What stays local

```mermaid
flowchart LR
    subgraph device["On your device"]
        Input["Document, subject, and task"] --> Vault["Confirm identifiers and task facts"]
        Vault --> Copy["Replace identifiers"]
        Copy --> Local["L0–L3: test the working copy"]
        Local --> Gate["Release controller"]
        Gate --> Output["Tested copy and signed receipt, or hold"]
    end
    subgraph external["Outside your device"]
        L4["L4: GPT-5.6 discovery and separate holdout"]
    end
    Gate -->|"Explicit opt-in: working copy before clearance"| L4
    L4 -->|"Guesses and quoted clues"| Gate
```

| Tier | What it checks |
|---|---|
| L0 | Direct identifier rules |
| L1 | Names and organizations with a local spaCy model, if available |
| L2 | Contextual clues with an optional local model |
| L3 | Linkage against a local roster. Holds if the subject ranks in the top five or the estimated anonymity set is below five. A supplied roster requires a working L3. |
| L4 | Remote re-identification, only with explicit consent |

The raw document, task, roster, identifier mappings, and restoration stay local. If you enable L4, **the working copy can still identify someone when it leaves your device**. The remote model can flag clues but cannot edit the document. Local Ollama can propose edits. The controller applies only grounded edits that preserve task facts and pass retesting. If an identifying fact is necessary for the task, Admissible holds the document.

## What the evaluations show

| Evidence | Result | Limit |
|---|---|---|
| [L2 clue detection, models-v0.2](lab/EVAL.md#findings) | Relaxed F1 **92.8** on unseen templates and **92.9** on unseen domains, vs **32.1** and **41.0** for rules. CPU median **28 ms** per document. | On held-out documents, L2 flagged 31.5% of sentences GPT-5.6 did not quote. It over-flags contract language. |
| [L3 roster linkage, models-v0.2](lab/EVAL.md#findings) | Top-1 **79.2%** vs **74.0%** for attribute overlap. Paired gain **+5.2 percentage points [1.0, 9.5]**. CPU median **1.43 s** per roster. | No top-five gain. The gain is on synthetic rosters. The five held-out 64-person rosters exposed the subject even without the document, so they cannot rank the methods. |
| [Historical end-to-end smoke tests](evaluation/benchmark-smoke-report.md) | Re-identification fell from **15/15** on raw documents to **9/15** after direct redaction and **5/15** after the earlier gate. | Small authored set and an earlier controller. In [a separate five-case evaluation](evaluation/scenario-acceptance-report.md), no case passed the whole workflow with auxiliary linkage. |
| [Offline CI replay](.github/workflows/ci.yml) | Replays 15 benchmark cases and five scenarios with zero new remote calls. Exercises the local tier integration with fake L2 and L3 adapters. | Checks archive integrity and integration, not model effectiveness. |

The [lab evaluation](lab/EVAL.md) owns the full results, including the candidate-order control and how it differs from a label ablation. A clearance is not an anonymity guarantee. It applies to the exact tested bytes and the checks that ran. An unavailable or skipped tier is not a pass.

## CLI, MCP, and receipts

Pass a UTF-8 file, the subject's name, and the task to check a document locally:

```sh
uvx --from . admissible check document.txt --subject "Mara Voss" --task "Summarize the report"
```

The subject must match a local suggestion. Admissible accepts English input up to 12,000 normalized Unicode code points. Exit `0` returns JSON with `cleared_text` and `receipt`. Exit `2` returns a hold reason without cleared text. Exit `1` reports an error. Use `--roster people.csv` or a JSON array with an `identity` and optional `profile` per person. Only `--allow-remote` enables L4.

To verify a clearance, save the JSON receipt and the exact cleared UTF-8 bytes without adding a newline. You can also download both from the UI. Check that the file still matches the receipt:

```sh
uvx --from . admissible verify receipt.json --candidate cleared.txt
```

Without `--candidate`, verification authenticates the receipt but does not check a file. The Ed25519 signature binds the candidate hash, policy version, tier versions and outcomes, and run limits. Keep the local signing key private and retain it to verify older receipts. Release signing is supported on macOS and Linux. Admissible holds when it cannot sign.

To connect a trusted MCP client, register this local stdio command:

```sh
uvx --from . admissible mcp
```

The server exposes `check`, `restore`, and `verify`. Restoration needs a cleared session in the same server process. Admissible cannot control what the client sends to its own model.

Run `uvx --from . admissible doctor` for JSON diagnostics on local tiers, Ollama, OpenAI key presence, the loopback port, and signing. Exit `0` means ready, `2` means degraded, and `1` means blocked. See [Install and verify local models](lab/MODELS.md#install-and-verify-local-models) to enable L2 and L3.

## Project records

- [Engineering decisions](docs/decisions.tsv)
- [Repository guidance ablation](evaluation/ablation/report.md)
- [MIT license](LICENSE)
