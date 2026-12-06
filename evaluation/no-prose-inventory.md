# Historical inventory of repository guidance

This ledger records the guidance audit, not the current sizes of the files.

Baseline: `3d8c5e7`. Scope: repository-authored files outside `lab/`, checked
with the tracked/untracked Git listing and a filesystem search for instruction
files outside dependency and Git directories. There were no root
`AGENTS.md` or `CLAUDE.md` files, other agent instructions, or repo-local skills/rules.
The installed skills are not part of this repository.

| Audited file | Before (bytes) | After (bytes) | Disposition |
|---|---:|---:|---|
| `README.md` | 15,297 | 11,647 | Keep as human documentation, not agent instruction |
| `contracts.md` | 8,303 | 0 | Removed after blinded ablation and guardrail verification |
| `evaluation/benchmark-smoke-report.md` | 17,278 | 17,278 | Historical evidence, not instructions |
| `evaluation/scenario-acceptance-report.md` | 22,515 | 22,515 | Historical evidence, not instructions |
| `evaluation/ui-and-controller-check.md` | 3,400 | 3,400 | Historical evidence, not instructions |
| **Total audited** | **66,793** | **54,840** | **11,953 bytes removed** |
| **Current guidance and user documentation only** | **23,600** | **11,647** | **50.6% smaller** |

The inventory and new ablation artifacts are deliverables, not inputs to the byte
comparison. License text, executable configs and types, runtime prompts and UI
copy, datasets, and screenshots are not unstructured agent guidance.

**R** = restates code/types or duplicates evidence; **M** = mechanically
enforceable; **J** = irreducible judgment or context not replaceable with a check.
Baseline line numbers identify removed claims. A classification does not turn
archived observations or operator commands into standing instructions.

## `contracts.md` claim ledger

The entries below record the initial audit. See the final decision and executable
guardrail coverage in the [ablation report](ablation/report.md).

| Baseline lines | Claim and class | Replacement or survivor |
|---|---|---|
| 5–6 | Loopback service (R); local data handling (M); backend is sole holder (R, inaccurate for browser input/output) | `serve.serve`, Vite proxy, API origin tests and browser network probe; retain local handling boundary without sole-holder claim |
| 7–8, 17 | Explicit consent (M); sanitized envelope (R); roster not sent and task/fact profile stays local (M) | `Controller._attack`, `SanitizedEnvelope`, roster-before-egress and no-service API tests |
| 9 | Benchmark selects a bundled fixture and rejects caller text (M) | `BenchmarkAttackRequest`, `case_by_id`, `test_benchmark.py` |
| 10–12 | Separate scenario CLI and no caller documents (R); do not send real private records (J) | `scenario_acceptance.load_corpus`, CLI args and no product import; retain policy |
| 13–16 | English fixture and pinned hash (M); 64-person web tier and four-person closed-world tier (R); product/experimental separation (J) | Scenario corpus tests, `synthetic_auxiliary_population`, scenario runners; retain policy |
| 18 | No request-body logging (M); no analytics or remote assets or fonts (J at arbitrary integration boundaries) | `operational_log` allowlist, `test_operation_logs_only_allowlisted_metadata`, browser origin check for exercised paths; retain broader boundary |
| 24–29 | Create, confirm, roster, run, causal pair, restore routes (R) | FastAPI route decorators, OpenAPI, generated types, API/controller suites |
| 30 | Delete makes an existing session inaccessible (M) | New `test_deleted_session_cannot_restore_or_reconfirm`; not a physical memory-erasure claim |
| 31–33 | Recorded route (R); bundled benchmark attack (M); readiness fields (R); no secrets (M) | `test_api.py`, `test_benchmark.py`, typed health response, OpenAPI |
| 37–43 | Subject and aliases, identifier suggestions, utility pins, candidate and compatibility handles, attacker result without chain-of-thought, quote and offset shape (R) | Pydantic models, `generate_types.py --check`, privacy tests |
| 44–46, 50 | Exact-patch and utility shapes; trace mode/versions/timestamps and receipt; restore diagnostics (R/M) | Pydantic models, controller, exact patch and restore tests, receipt tests. Trace mode is typed; object immutability was not guaranteed |
| 47–49 | Canonical JSON, Ed25519, candidate binding, no payload fields (M) | `receipt_json`, `ReleaseClaims`, `verify_receipt`, `test_receipts.py` |
| 54 | NFC, LF, limit of 12,000 Unicode code points (M) | New `test_document_limit_counts_unicode_code_points_after_normalization`, existing normalization and UI tests |
| 55–58 | Subject/identifier values must come from session suggestions; exact person-like aliases; task facts cannot be relabeled (M) | `SessionStore.confirm`, confirmation rejection and atomicity API tests |
| 59 | NFKC/casefold/space/trim and exact alias matching, no fuzzy matching (M) | `normalized_identity`, `identity_rank`, matching and wrong-identity tests |
| 60 | Missing or duplicate evidence cannot authorize an edit (M) | `ground_quote`, quote uniqueness, fabricated-quote and generated-span tests |
| 61–63 | Preserve surrogates and pins, stage proper entities, edit only authorized span, enforce 20/40% budgets (M) | `apply_exact_patch`, `check_utility`, transactional vault, patch and budget tests |
| 64–68 | Required local English task, structured exact facts take precedence, Lingua and short-task allowlist (M/R) | `ConfirmSessionRequest`, `english_scope_supported`, `deterministic_task_facts`, API/task-fact tests |
| 69–71 | Structured money/date/duration/clinical and requested role/statement/relation/polarity floor (M); prefer blocking when meaning would change (J) | Task-fact tests in `test_privacy.py` and `test_controller.py`; retain policy |
| 72–76 | Type-consistent session-local surrogates, fictional contacts, do not surrogate task facts merely for realism, staging and rollback (M) | `LocalVault`, `tokenizable_specifics`, surrogate and rollback tests |
| 77–79 | Hold names exact conflict; regressions roll back, same rank can continue (M); preserving downstream meaning is the priority (J) | Task-conflict, exact-role, rollback and unchanged-rank controller tests; retain policy |
| 80 | Generated-span clue rejection; retries may revise only originating patch; remove uniqueness markers (M) | Generated-span controller regressions and Ollama replacement tests |
| 81 | Two clues per attack, seven edits, no repeat candidates, re-attack before retention (M) | `Controller._run_remote`, batch/edit-cap and rollback tests |
| 82–84 | Remote discovery and holdout omission; fail closed; reserve holdout and cap budget (M); five is a nominal causal threshold, not a universal hard cap (R) | `Controller._run_remote`, `causal_test`, adapter and controller regressions; don't copy obsolete remote-only protocol wording into local clearances |
| 85–87 | Cache fingerprint/model/protocol; 64-candidate and web evidence; rank, phase, hash and calls coherent (M) | `scenario_acceptance.cache_is_current`, scenario and offline replay tests |

## `README.md` claim ledger

| Baseline section | Claim classes and disposition |
|---|---|
| Opening | User goal and workflow (J, retain); local-first and optional GPT-5.6 (M, keep as consent disclosure); guess/quote/edit path and top-five/holdout (R, remove); scoped results and outside-record limitation (J, retain); L0–L4 names, model requirements, roster syntax and requirement (R/M, retain as operator inputs). |
| Receipt | How to verify with/without a candidate (R, user command); exact hash and policy/tier/limit binding (M, `test_receipts.py`); key trust, retention and no anonymity guarantee (J, operator risk); path override (R, configuration). |
| Run from a checkout or wheel | Launch and install examples (J, operator workflow); UI included and served same-origin (M, build hook and headless tests); CLI exits, subject validation, selection defaults, roster and explicit remote flag (R/M, CLI contract); stdio tools, live session restore and in-memory expiry (R/M); local client cannot protect arguments it sends upstream (J, retain). |
| Local code decides every change | Exact identity/quote/patch authorization, task/pin preservation, rollback, reserved holdout (M, remove by the contract ledger mappings). |
| Why OpenAI | Motivation, pre-clearance disclosure, scope and user control of downstream sharing (J, retain); fixed adapter/model mismatch/failure and payload boundaries (M, remove duplicated internals). |
| Results so far | Cohort and conditions, rate, equivalence and restoration measurements, earlier protocol and project name (R, corroborated historical results, retain public summary); small sample, plausible attacker boundary and interpretation of replay/ladders (J, retain); replay/run examples (R, operator commands). |
| Try without key or Ollama | Node/pnpm/uv and start/URL instructions (R, operator commands); doctor fields/exit codes, startup modes, loopback and synthetic demo availability (R/M, operator guidance); no-content diagnostics and stderr separation (M, operational-log tests). |
| Run the live loop | Model install and configuration/environment steps (R, operator instructions); explicit remote opt-in and clearing vs holding workflow (M, user disclosure); restore, verify, view trace (R, user controls). |
| Test locally | Test/build/browser commands and browser prerequisite (R, operational entry points); CI matrix restatement (R, remove); fresh live eval needs services while replay does not (J, retain cost/egress distinction). |
| Models / Project map | Adapter/model effort/task judge and code layout (R, remove); synthetic-only eval (J, retain once in boundary). |
| Scope | English/one subject (R/M, user applicability); old unqualified expiry, no uploads, and nominal call-limit repeats (R, remove; roster uploads are supported); outside records and future attacker caveat (J, retain); duplicate fixture-only exception (M/J, consolidate in boundary). |
| License | Rights and terms (J, legal notice, retain). |

## Archived report claim ledger

- **Benchmark report:** dates, corpus/condition counts, rates and intervals, model versions,
  calls, before/after comparison, difficulty/case results, quotes and per-case decisions
  (R: committed raw results and report generator); sample size, non-release-bar status,
  closed-world/aggregate limitations and interpretation (J). Keep the snapshot immutable.
- **Scenario report:** completion, case/profile and attack protocols, call provenance,
  per-scenario linkage and restoration decisions, judge scores, practical/strict utility,
  and whole-workflow counts (R: committed run and report generator); limits of synthetic
  rosters, one-shot variance, and generalization (J). Keep the snapshot immutable.
- **UI/controller acceptance:** checked criteria, commands, historical test counts,
  dependency scan, supported viewport results and screenshots (R: historical evidence);
  incomplete run, no live call, and no manual external-assistant round trip (J: evidence
  boundaries). The linked screenshot filenames now show newer renders; the note itself is dated.

## Violation proof and final decision

Both new API tests passed on the actual implementation. In a temporary working
copy edit, checking the limit before normalization changed the exact-limit response
from 200 to 422; suppressing the session-store removal left restore returning 200
instead of 404. Both tests failed, then both source mutations were reverted.

After steps 1–2, three domain guardrails remained in the 591-byte contract.
The blinded ablation found no score or probe benefit from the larger text
sets. Before removing the contract, we confirmed test coverage for payload-free
logs, synthetic-only evaluation egress and scoped clearance or an explicit hold
on a task-critical fact. The new scenario CLI regression failed when a
temporary mutation bypassed the corpus hash gate, then passed after restoration.
See the [scorecard and enforcement map](ablation/report.md). Human documentation
and historical evidence remain; no always-on instructions were created.
