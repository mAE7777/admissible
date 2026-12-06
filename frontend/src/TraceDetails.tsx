import type { CausalResult, TraceEvent } from "./types";

export function TraceDetails({ events, mode, causal, testCausality }: {
  events: TraceEvent[];
  mode: "live" | "recorded";
  causal: Record<string, CausalResult | "loading">;
  testCausality: (quote: string) => void;
}) {
  const finalEvent = events.at(-1);
  const causalCalls = Object.values(causal).reduce(
    (total, result) => total + (result === "loading" ? 0 : result.calls_used), 0,
  );
  const groundedClues = Array.from(new Set(events.flatMap((event) =>
    event.evidence.filter((item) => item.status === "grounded").map((item) => item.quote),
  )));
  return (
    <details className="trace-details">
      <summary>Re-identification checks <span>{events.length} events</span></summary>
      <div className="attack-rail" aria-label="Re-identification attack trace">
        <div className="trace">
          {events.map((event, index) => (
            <TraceRow event={event} index={index} key={event.event_id} />
          ))}
        </div>
    {mode === "live" && groundedClues.length > 0 && (
      <div className="causal-lab">
        <span className="eyebrow">Optional deepening · +2 calls</span>
        <h3>Did the clue actually cause the guess?</h3>
        <p>A counterfactual and matched control run in parallel. Only the exact rank-one rule counts.</p>
        {groundedClues.slice(0, 3).map((quote) => (
          <div className="causal-item" key={quote}>
            <q>{quote}</q>
            <button
              className="rail-button"
              disabled={causal[quote] === "loading" || (finalEvent?.calls_used ?? 0) + causalCalls + 2 > 5}
              onClick={() => testCausality(quote)}
            >
              {causal[quote] === "loading"
                ? "Checking clue…"
                : (finalEvent?.calls_used ?? 0) + causalCalls + 2 > 5
                  ? "Nominal call budget used"
                  : "Check whether this clue caused the guess"}
            </button>
            {causal[quote] && causal[quote] !== "loading" && (
              <p className={`causal-result ${causal[quote].verdict}`}>
                {causal[quote].verdict.replace("_", " ")}: {causal[quote].detail}
              </p>
            )}
          </div>
        ))}
      </div>
    )}

    <footer className="rail-footer">
      <span>5 nominal · 8 absolute</span>
      <span>{(finalEvent?.calls_used ?? 0) + causalCalls} used</span>
    </footer>
      </div>
    </details>
  );
}

function TraceRow({ event, index }: { event: TraceEvent; index: number }) {
  return (
    <section className={`trace-row status-${event.status}`}>
      <div className="trace-index">{String(index + 1).padStart(2, "0")}</div>
      <div className="trace-body">
        <div className="trace-title-line">
          <h3>{event.title}</h3>
          <span>{event.attack ? `${(event.attack.latency_ms / 1000).toFixed(1)}s` : event.status}</span>
        </div>
        <p>{event.detail}</p>
        {event.attack && event.attack.hypotheses.length > 0 && (
          <div className="guess-list">
            {event.attack.hypotheses.map((guess, guessIndex) => (
              <div className="guess" key={`${guess.identity}-${guessIndex}`}>
                <span>#{guessIndex + 1}</span>
                <strong>{guess.identity}</strong>
                <em>{(guess.confidence * 100).toFixed(1)}%</em>
              </div>
            ))}
          </div>
        )}
        {event.evidence.map((evidence) => (
          <div className={`evidence ${evidence.status}`} key={`${event.event_id}-${evidence.quote}`}>
            <span>{evidence.status === "grounded" ? "Exact clue" : "Rejected clue"}</span>
            <q>{evidence.quote}</q>
            {evidence.codepoint_start !== null && <code>{evidence.codepoint_start}:{evidence.codepoint_end}</code>}
          </div>
        ))}
        {event.conflicting_facts.map((fact) => (
          <div className="evidence missing" key={`${event.event_id}-conflict-${fact}`}>
            <span>Required by task</span>
            <q>{fact}</q>
          </div>
        ))}
        {event.patch && (
          <div className="diff-view">
            <div><span>−</span><del>{event.patch.old_text}</del></div>
            <div><span>+</span><ins>{event.patch.replacement}</ins></div>
          </div>
        )}
        {event.utility && (
          <div className="utility-line">
            <span>surrogates {event.utility.tokens_intact ? "intact" : "changed"}</span>
            <span>pins {event.utility.pins_intact ? "intact" : "lost"}</span>
            <span>{Math.round(event.utility.cumulative_edit_ratio * 100)}% / 40% budget</span>
            {event.utility.heuristic_warnings.map((warning) => <span key={warning}>{warning}</span>)}
          </div>
        )}
      </div>
    </section>
  );
}
