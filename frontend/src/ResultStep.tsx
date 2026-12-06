import type { Ref } from "react";
import { TOKEN_INSTRUCTION } from "./api";
import { tierNames, type RunVerdict } from "./verdict";
import type { RestoreResult, SanitizedCandidate, TraceEvent } from "./types";

type Props = {
  verdict: RunVerdict;
  finalEvent: TraceEvent;
  heading: Ref<HTMLHeadingElement>;
  mode: "live" | "recorded";
  candidate: SanitizedCandidate | null;
  copied: boolean;
  copyCandidate: () => void;
  restoreInput: string;
  setRestoreInput: (value: string) => void;
  restoreResult: RestoreResult | null;
  restoreTokens: () => void;
  revise?: () => void;
};

function downloadText(filename: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ResultStep({
  verdict, finalEvent, heading, mode, candidate, copied, copyCandidate,
  restoreInput, setRestoreInput, restoreResult, restoreTokens, revise,
}: Props) {
  const passed = verdict.kind === "passed";
  const hasConflict = verdict.conflictingFacts.length > 0;
  const receipt = finalEvent.receipt;
  return (
    <div className="candidate-stage">
      <section className={`verdict-panel verdict-${verdict.kind}`} aria-labelledby="verdict-heading" data-verdict={verdict.kind}>
        <div className="verdict-mark" aria-hidden="true">{passed ? "✓" : "×"}</div>
        <div className="verdict-copy">
          <span className="verdict-label">{mode === "recorded" ? "Recorded example" : "Release decision"} · {verdict.label}</span>
          <h1 id="verdict-heading" ref={heading} tabIndex={-1}>{verdict.headline}</h1>
          <p className="verdict-explanation">{verdict.explanation}</p>
          {hasConflict && (
            <div className="verdict-conflicts">
              <h2>The facts Admissible refused to remove</h2>
              <ul>{verdict.conflictingFacts.map((fact) => <li key={fact}>{fact}</li>)}</ul>
            </div>
          )}
          {!passed && (
            <div className="verdict-next">
              <h2>What you can do next</h2>
              <p>{hasConflict
                ? "Change the downstream task so it does not need the identifying fact, or remove it from your must-keep facts if it is optional. Admissible kept the fact because removing it would change what the task depends on. Run the checks again before sharing."
                : "Do not share this copy. Review the checks below and address what prevented clearance before trying again."}</p>
              {revise && <button className="secondary-button" onClick={revise}>Revise task and requirements</button>}
            </div>
          )}
        </div>
      </section>
      {passed && candidate && (
        <section className="release-copy" aria-labelledby="tested-copy">
          <div className="handoff">
            <div><h2 id="tested-copy">Tested copy</h2><p>{TOKEN_INSTRUCTION}</p></div>
            <button className="primary-button" onClick={copyCandidate}>
              {copied ? "Copied with instructions" : "Copy tested text"}
            </button>
            <span role="status" className="sr-only">{copied ? "Copied with instructions" : ""}</span>
          </div>
          <article className="paper-copy">{candidate.text}</article>
        </section>
      )}
      <section className="result-scope" aria-labelledby="scope-heading">
        <h2 id="scope-heading">Check scope</h2>
        <dl className="verdict-scope">
          <div><dt>{passed ? "What was tested" : "Why it stopped"}</dt><dd>{verdict.testedScope}</dd></div>
          <div><dt>{passed ? "What this does not prove" : "What remains exposed"}</dt><dd>{verdict.excludedScope}</dd></div>
        </dl>
        {!!finalEvent.tiers.length && (
          <ul className="tier-list">
            {finalEvent.tiers.map((tier) => (
              <li key={tier.tier}><span>{tierNames[tier.tier]}</span><strong>{tier.status}</strong></li>
            ))}
          </ul>
        )}
        <p className="verdict-integrity">{verdict.integrity}</p>
      </section>
      <section className="receipt-panel" aria-labelledby="receipt-heading">
        <h2 id="receipt-heading">Release receipt</h2>
        {receipt && passed ? (
          <>
            <p>Signed on this device. This receipt binds the exact tested copy, not any instructions added by the copy button.</p>
            <p>Candidate SHA-256<br /><code>{receipt.claims.candidate_sha256}</code></p>
            <details>
              <summary>View and verify receipt</summary>
              <p>On the signing device, run <code>admissible verify receipt.json --candidate candidate.txt</code>.</p>
              <button className="secondary-button" onClick={() =>
                downloadText("receipt.json", JSON.stringify(receipt), "application/json")}>
                Download receipt
              </button>
              {candidate && <button className="secondary-button" onClick={() =>
                downloadText("candidate.txt", candidate.text, "text/plain")}>
                Download exact tested text
              </button>}
              <pre>{JSON.stringify(receipt, null, 2)}</pre>
            </details>
          </>
        ) : <p>{mode === "recorded" ? "Recorded examples do not have a signed receipt." : "No receipt was issued."}</p>}
      </section>
      {passed && mode === "live" && (
        <details className="restore-panel">
          <summary>Restore real values in an AI response</summary>
          <label>
            <span>AI response</span>
            <textarea value={restoreInput} onChange={(event) => setRestoreInput(event.target.value)}
              placeholder="The response stays on this device." />
          </label>
          <button className="secondary-button" disabled={!restoreInput} onClick={restoreTokens}>Restore real values</button>
          <div role="status">{restoreResult && <RestoreReport result={restoreResult} />}</div>
        </details>
      )}
    </div>
  );
}

function RestoreReport({ result }: { result: RestoreResult }) {
  const issueCount = result.missing_tokens.length + result.duplicated_tokens.length + result.mutated_tokens.length + result.unknown_tokens.length;
  return (
    <div className="restore-report">
      <div className="restore-status">
        <strong>{issueCount ? "Restored with diagnostics" : "Exact known surrogates restored"}</strong>
        <span>{result.restored_count} replacements</span>
      </div>
      <pre>{result.restored_text}</pre>
      {issueCount > 0 && (
        <ul>
          {result.missing_tokens.length > 0 && <li>{result.missing_tokens.length} missing surrogate values</li>}
          {result.duplicated_tokens.length > 0 && <li>{result.duplicated_tokens.length} duplicated surrogate values</li>}
          {result.mutated_tokens.length > 0 && <li>{result.mutated_tokens.length} altered surrogate-like values</li>}
          {result.unknown_tokens.length > 0 && <li>{result.unknown_tokens.length} unknown legacy token types</li>}
        </ul>
      )}
    </div>
  );
}
