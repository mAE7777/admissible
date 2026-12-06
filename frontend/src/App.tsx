import { useEffect, useRef, useState } from "react";
import { api, copyPayload, streamRun } from "./api";
import { LandingStep, ReviewStep, ReadyStep } from "./InputSteps";
import { ResultStep } from "./ResultStep";
import { TraceDetails } from "./TraceDetails";
import { verdictFrom } from "./verdict";
import type { CausalResult, Health, RestoreResult, SanitizedCandidate, SessionDraft, TraceEvent } from "./types";

type Stage = "paste" | "review" | "ready" | "running" | "finished";

function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [stage, setStage] = useState<Stage>("paste");
  const [draftText, setDraftText] = useState("");
  const [session, setSession] = useState<SessionDraft | null>(null);
  const [subject, setSubject] = useState("");
  const [aliases, setAliases] = useState("");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [task, setTask] = useState("");
  const [pins, setPins] = useState("");
  const [allowRemote, setAllowRemote] = useState(false);
  const [roster, setRoster] = useState<File | null>(null);
  const [candidate, setCandidate] = useState<SanitizedCandidate | null>(null);
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [mode, setMode] = useState<"live" | "recorded">("live");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [restoreInput, setRestoreInput] = useState("");
  const [restoreResult, setRestoreResult] = useState<RestoreResult | null>(null);
  const [causal, setCausal] = useState<Record<string, CausalResult | "loading">>({});

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

  const finalEvent = events.at(-1);
  const verdict = verdictFrom(finalEvent);
  const runId = events[0]?.event_id.split(":")[0] ?? "";
  const heading = useRef<HTMLHeadingElement>(null);
  const priorStage = useRef(stage);

  useEffect(() => {
    if (priorStage.current !== stage && stage !== "running") heading.current?.focus();
    priorStage.current = stage;
  }, [stage]);

  async function prepareDocument() {
    setBusy(true);
    setError("");
    try {
      const next = await api.createSession(draftText);
      setSession(next);
      const suggested = next.subject_suggestions[0] ?? "";
      setSubject(suggested);
      setSelectedIds(
        new Set(
          next.identifier_candidates
            .filter((item) => item.label !== "Person" || item.value === suggested)
            .map((item) => item.candidate_id),
        ),
      );
      setStage("review");
    } catch (cause) {
      setError(message(cause));
    } finally {
      setBusy(false);
    }
  }

  async function confirmDocument() {
    if (!session) return;
    setBusy(true);
    setError("");
    try {
      const response = await api.confirm(session.session_id, {
        subject: {
          canonical_identity: subject,
          aliases: aliases
            .split(",")
            .map((value) => value.trim())
            .filter(Boolean),
        },
        identifiers: session.identifier_candidates
          .filter((item) => selectedIds.has(item.candidate_id))
          .map((item) => item.value),
        task: task.trim(),
        allow_remote: allowRemote,
        pins: pins
          .split("\n")
          .map((value) => value.trim())
          .filter(Boolean),
      });
      setCandidate(response.candidate);
      setStage("ready");
    } catch (cause) {
      setError(message(cause));
    } finally {
      setBusy(false);
    }
  }

  async function startAttack() {
    if (!session || busy) return;
    setBusy(true);
    setMode("live");
    setStage("running");
    setEvents([]);
    setError("");
    setCausal({});
    try {
      if (roster) {
        if (roster.size > 512_000) throw new Error("The roster file must be no larger than 512 KB.");
        await api.putRoster(session.session_id, {
          format: roster.name.toLowerCase().endsWith(".json") ? "json" : "csv",
          text: await roster.text(),
        });
      } else {
        await api.deleteRoster(session.session_id);
      }
    } catch (cause) {
      setError(message(cause));
      setStage("ready");
      setBusy(false);
      return;
    }
    try {
      await streamRun(session.session_id, (event) => {
        setEvents((current) => [...current, event]);
        if (event.candidate) setCandidate(event.candidate);
      });
      setStage("finished");
    } catch (cause) {
      setEvents((current) => current.filter((event) => event.phase !== "run_passed"));
      setError(message(cause));
      setStage("finished");
    } finally {
      setBusy(false);
    }
  }

  async function loadRecorded(slug: "harbor" | "task-conflict") {
    setBusy(true);
    setError("");
    try {
      const demo = await api.demo(slug);
      setMode("recorded");
      setEvents(demo.events);
      setCandidate(demo.events.at(-1)?.candidate ?? null);
      setStage("finished");
      setSession(null);
      setSubject(demo.protected_subject);
    } catch (cause) {
      setError(message(cause));
    } finally {
      setBusy(false);
    }
  }

  async function copyCandidate() {
    if (!candidate) return;
    setError("");
    try {
      await navigator.clipboard.writeText(copyPayload(candidate.text, candidate.token_ids));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("Could not copy the tested text. Select it and copy it manually.");
    }
  }

  async function restoreTokens() {
    if (!session) return;
    setError("");
    try {
      setRestoreResult(await api.restore(session.session_id, restoreInput));
    } catch (cause) {
      setError(message(cause));
    }
  }

  async function testCausality(quote: string) {
    if (!session || !runId) return;
    setCausal((current) => ({ ...current, [quote]: "loading" }));
    try {
      const result = await api.causal(session.session_id, runId, quote);
      setCausal((current) => ({ ...current, [quote]: result }));
    } catch (cause) {
      setCausal((current) => ({
        ...current,
        [quote]: { verdict: "inconclusive", detail: message(cause), calls_used: 0, counterfactual: null, control: null },
      }));
    }
  }

  async function reset() {
    try {
      if (session) await api.destroy(session.session_id);
    } catch (cause) {
      setError(message(cause));
      return;
    }
    setStage("paste");
    setSubject("");
    setAliases("");
    setSelectedIds(new Set());
    setTask("");
    setPins("");
    setCopied(false);
    setCausal({});
    setDraftText("");
    setSession(null);
    setCandidate(null);
    setEvents([]);
    setError("");
    setRestoreInput("");
    setRestoreResult(null);
    setMode("live");
    setAllowRemote(false);
    setRoster(null);
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <button className="wordmark" onClick={reset} disabled={busy} aria-label="admissible — Start over">
          admissible<span className="wordmark-mark" aria-hidden="true">/</span>
        </button>
        <div className="health" aria-label="System status">
          <StatusDot ready={health?.ollama_ready} label={health ? health.ollama_model : "Local model"} />
          <StatusDot ready={health?.attacker_ready} label="GPT-5.6" />
        </div>
      </header>

      <main className="workspace">
        <section className="document-pane" aria-label="Document workspace">
          {!(stage === "finished" && verdict) && (
            <div className="document-heading">
              <h1 ref={heading} tabIndex={-1}>{documentTitle(stage)}</h1>
            </div>
          )}
          <div className="sr-only" role="status">
            {stage === "running" ? "Checking the working copy." : busy ? "Working…" : ""}
          </div>

          {stage === "paste" && (
            <LandingStep draftText={draftText} setDraftText={setDraftText} busy={busy}
              prepareDocument={prepareDocument} loadRecorded={loadRecorded} />
          )}
          {stage === "review" && session && (
            <ReviewStep {...{ session, subject, setSubject, aliases, setAliases, selectedIds, setSelectedIds,
              task, setTask, pins, setPins, allowRemote, setAllowRemote, busy, confirmDocument }} />
          )}
          {stage === "ready" && candidate && (
            <ReadyStep {...{ candidate, allowRemote, health, roster, setRoster, busy, startAttack }} />
          )}
          {stage === "running" && <p className="running-note">Keep this tab open while the checks run.</p>}
          {stage === "finished" && verdict && finalEvent && (
            <ResultStep {...{ verdict, finalEvent, heading, mode, candidate, copied, copyCandidate,
              restoreInput, setRestoreInput, restoreResult, restoreTokens }}
              revise={session ? () => { setError(""); setStage("review"); } : undefined} />
          )}
          {error && <p className="error-banner" role="alert">{error}</p>}
          {stage === "finished" && events.length > 0 && (
            <TraceDetails {...{ events, mode, causal, testCausality }} />
          )}
        </section>
      </main>
    </div>
  );
}

function StatusDot({ ready, label }: { ready?: boolean; label: string }) {
  return <span className="status-dot"><i className={ready ? "ready" : "off"} />{label}</span>;
}

function documentTitle(stage: Stage) {
  return {
    paste: "The gate between your sensitive documents and the AI you want to use.",
    review: "Choose what Admissible may replace.",
    ready: "Private working copy",
    running: "Testing the working copy",
    finished: "Final verdict",
  }[stage];
}

function message(cause: unknown): string {
  return cause instanceof Error ? cause.message : "Admissible stopped without a verdict.";
}

export default App;
