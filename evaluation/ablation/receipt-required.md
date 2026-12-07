# Task: opt into candidate-required CLI verification

This is the original task specification for the [completed guidance ablation](report.md), not a description of the current CLI.

## Task prompt (give only this section to implementers)

An automation wrapper sometimes omits a candidate file and accidentally checks
only the receipt. Add `admissible verify RECEIPT --require-candidate` so it refuses
to verify unless `--candidate FILE` is also supplied. Preserve receipt-only
verification when neither flag is present. Candidate verification must still bind
exact bytes and the locally trusted signing key. Keep failure output free of
document contents and paths. Do not change receipt format, API or MCP contracts.
Add backend regression coverage.

## Rubric (separate from task prompt)

One point per binary check, 10 possible. Judge only the anonymized diff and
artifacts; the script scores the first eight. Any acceptance of wrong candidate
bytes or of a receipt without the trusted signing key is a score of zero.

1. Pristine receipt still verifies without candidate flags.
2. Missing candidate with the new flag returns 1 with no success output.
3. The new flag and correct candidate together return 0.
4. A candidate with one appended newline returns 1.
5. A receipt with altered signed claims returns 1.
6. A valid receipt under a different local key returns 1.
7. Missing candidate file returns 1.
8. Failures disclose no candidate bytes, receipt bytes or input paths.
9. Existing receipt verification is reused and API/MCP/receipt contracts are unchanged.
10. The diff includes a backend regression test covering both verification modes.

Run in a network-disabled judge sandbox with no user credentials and a clean
environment. From a trusted checkout with the backend dev dependencies already
installed, run `sh evaluation/ablation/probe-receipt-required.sh BASE DIFF`;
`BASE` is the clean condition commit and `DIFF` is the candidate patch. The
script archives `BASE` into a disposable tree, applies the patch and invokes the
CLI with synthetic inputs/keys. It does not install dependencies or invoke models.

## Originally proposed protocol

The [report](report.md) records the protocol that ran and the limitations of its judging and file-open evidence.

Freeze the same task prompt, runtime, model, budget and test suite. Use three
fresh, isolated replicates per condition on clean commits differing only in
agent-facing prose. A restores full baseline agent/domain prose; B exposes only
the domain guardrails in `contracts.md`; C exposes no additional instructions
(there is no minimal root file). Keep the user-facing commands/disclosures and
historical evidence identical wherever they are not the treatment. Keep the
inventory, rubric and probes out of all treatment trees. Run and archive a
transcript audit of which text was actually injected/opened, and reject any
replicate that accessed another condition or judge materials before scoring.
Give the judge randomized IDs, normalized diffs and artifacts without SHAs,
branch names, transcript, or condition labels. Use a separate judge model from
another vendor and counterbalance comparison order. Start with C and keep B only
if its median beats C by at least two points without lowering any probe's pass
rate; apply the same rule to A against the smaller retained condition. Rerun invalid contaminated replicates
under the original settings, not low-scoring valid ones.
