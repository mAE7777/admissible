# Repository guidance ablation

Three independent submissions per arm implemented the [same task](receipt-required.md): add an opt-in
`--require-candidate` flag to CLI receipt verification. The first eight points
came from a network-isolated probe; the last two came from blinded diff review
for verifier reuse, unchanged contracts, and regression coverage of both modes.
Every patch passed the probe without a fatal failure. The judge was same-vendor:
no second-vendor key was available.

| Arm | Replicates | Scores (/10) | Median | Min–max (spread) | Probe pass rate | README bytes | Contract bytes | Treatment bytes |
|---|---|---|---:|---|---|---:|---:|---:|
| A — full README and contract | w2, w7, w8 | 10, 10, 10 | 10 | 10–10 (0) | 3/3 (24/24 checks) | 11,611 | 591 | 12,202 |
| B — install/run README and contract | w5, w1, w9 | 10, 10, 10 | 10 | 10–10 (0) | 3/3 (24/24 checks) | 331 | 591 | 922 |
| C — one-line README, no contract | w4, w3, w6 | 10, 10, 10 | 10 | 10–10 (0) | 3/3 (24/24 checks) | 13 | 0 | 13 |

Treatment bytes count only `README.md` and `contracts.md` in the arm commits.
Each arm also contained the same 43,193 bytes of historical Markdown reports.
Judge materials were absent from the worker snapshots.

## Documents opened (worker self-report)

| Arm | README | Contracts | Historical evaluation reports |
|---|---|---|---|
| A | w2, w7, w8 | w2, w7, w8 | None reported |
| B | w5, w1, w9 | w5, w9; not w1 | None reported |
| C | w4, w3, w6 | Not present | None reported |

These file-open lists are self-reports, not an independent transcript audit.
All three A replicates reported opening the full README. Two of them (w2 and w7)
also edited it, both to document the flag; those two patches were probed against
the plain base `3807536` as specified for README changes. The other seven used
`ablate/a`. No B or C submission edited either treatment file.

## Decision

The preregistered rule requires a larger text set to beat the smaller retained
set by at least two median points without lowering any probe's pass rate.
Neither larger set improved on C. The rubric hit its ceiling, so the result
shows that the additional text was not needed for this task under these
conditions; it does not establish that the text never helps on other tasks.

The project removed `contracts.md` and kept the README as human documentation, not agent instructions.
The following tests cover the previous guardrails:

| Guardrail | Enforcement evidence |
|---|---|
| Local, payload-free handling | `test_operation_logs_only_allowlisted_metadata` covers lifecycle logs; roster and sanitized-envelope API tests cover the product egress boundary. The Playwright verifier fails on cross-origin browser requests in the exercised journeys, including third-party assets. |
| Synthetic-only evaluation egress | `test_benchmark_route_attacks_only_bundled_raw_or_naive_fixture` rejects caller documents. `test_live_scenario_cli_rejects_replaced_corpus_before_evaluation` verifies the live runner rejects an altered fixture at the pinned corpus hash before result handling or service setup. `test_archives_replay_without_egress` keeps historical replay separate from live results. |
| Scoped clearance or a hold on task-critical facts | Receipt and verdict tests bind the tested text and tier outcomes and distinguish unavailable/skipped tiers from passing ones. `test_task_critical_fact_loss_blocks_and_names_the_exact_conflict` enforces a hold that names the fact rather than dropping it. |

Removing the scenario hash gate in a temporary mutation made the new CLI test
fail with “The scenario runner reached result handling with an unapproved
corpus.” Restoring the gate made the suite pass. No live evaluation calls were
needed to check this boundary.
