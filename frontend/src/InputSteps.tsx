import { useRef, type Dispatch, type SetStateAction } from "react";
import { replacedValueMentions } from "./mentions";
import { documentCodePointLength, MAX_DOCUMENT_CODEPOINTS } from "./text";
import type { Health, SanitizedCandidate, SessionDraft } from "./types";

const SAMPLE = `CONFIDENTIAL: biographical review (internal working copy, do not distribute)

Subject: Alan Turing.

The subject read mathematics at King's College and, in 1936, published the paper introducing the abstract computing machine that now carries his name. From 1939 he worked at the Government Code and Cypher School at Bletchley Park, where he designed methods that broke the German Enigma traffic. In 1950 he proposed the imitation game, the test of whether a machine can pass for human.

In 1952 the subject was convicted under the gross indecency laws then in force and accepted hormone treatment in place of imprisonment; his security clearance was withdrawn. He died in 1954 in Wilmslow, of cyanide poisoning, at the age of forty-one. A formal pardon was granted long after his death.

Reviewer note: confirm the 1936 publication date before the timeline is finalized. Contact the archivist at records@kings.example.ac.uk.`;

type Setter<T> = Dispatch<SetStateAction<T>>;

export function LandingStep({ draftText, setDraftText, busy, prepareDocument, loadRecorded }: {
  draftText: string;
  setDraftText: Setter<string>;
  busy: boolean;
  prepareDocument: () => void;
  loadRecorded: (slug: "harbor" | "task-conflict") => void;
}) {
  const draftCodePoints = documentCodePointLength(draftText);
  const overLimit = draftCodePoints > MAX_DOCUMENT_CODEPOINTS;
  return (
  <div className="paste-stage">
    <p className="landing-thesis">
      Paste a document and name the person it must protect. Admissible replaces identifying details on
      this device, then checks the working copy locally. You can also opt in to GPT-5.6 testing.
      Only a cleared copy can be copied out.
    </p>
    <textarea
      className="document-input"
      value={draftText}
      onChange={(event) => setDraftText(event.target.value)}
      placeholder="Paste a document. Nothing is uploaded when you paste."
      aria-label="Sensitive document"
      aria-invalid={overLimit || undefined}
      aria-describedby={overLimit ? "document-character-count document-limit-error" : "document-character-count"}
    />
    <div className="input-footer">
      <span id="document-character-count">
        English only · {draftCodePoints.toLocaleString()} / {MAX_DOCUMENT_CODEPOINTS.toLocaleString()} characters
      </span>
      <button className="text-button" onClick={() => setDraftText(SAMPLE)}>
        Paste a sample document
      </button>
    </div>
    {overLimit && (
      <p id="document-limit-error" className="error-banner" role="alert">
        Shorten the document to {MAX_DOCUMENT_CODEPOINTS.toLocaleString()} characters or fewer to continue.
      </p>
    )}
    <div className="primary-row">
      <button className="primary-button" disabled={!draftText.trim() || overLimit || busy} onClick={prepareDocument}>
        {busy ? "Finding identifiers…" : "Find identifiers"}
      </button>
      <button className="secondary-button" disabled={busy} onClick={() => loadRecorded("harbor")}>
        Watch the gate clear a document
      </button>
      <button className="refusal-button" disabled={busy} onClick={() => loadRecorded("task-conflict")}>
        Watch the gate hold a document
      </button>
    </div>
  </div>
  );
}

export function ReviewStep({
  session, subject, setSubject, aliases, setAliases, selectedIds, setSelectedIds,
  task, setTask, pins, setPins, allowRemote, setAllowRemote, busy, confirmDocument,
}: {
  session: SessionDraft;
  subject: string;
  setSubject: Setter<string>;
  aliases: string;
  setAliases: Setter<string>;
  selectedIds: Set<string>;
  setSelectedIds: Setter<Set<string>>;
  task: string;
  setTask: Setter<string>;
  pins: string;
  setPins: Setter<string>;
  allowRemote: boolean;
  setAllowRemote: Setter<boolean>;
  busy: boolean;
  confirmDocument: () => void;
}) {
  return (
  <div className="review-stage">
    <div className="field-pair">
      <label>
        <span>Protected subject</span>
        <input value={subject} onChange={(event) => setSubject(event.target.value)} />
      </label>
      <label>
        <span>Exact aliases <small>comma separated</small></span>
        <input value={aliases} onChange={(event) => setAliases(event.target.value)} placeholder="M. Voss, Voss" />
      </label>
    </div>
    <fieldset className="identifier-list">
      <legend>Identifiers found on this device</legend>
      {session.identifier_candidates.length ? (
        session.identifier_candidates.map((item) => (
          <label className="identifier-row" key={item.candidate_id}>
            <input
              type="checkbox"
              checked={selectedIds.has(item.candidate_id)}
              onChange={() =>
                setSelectedIds((current) => {
                  const next = new Set(current);
                  next.has(item.candidate_id) ? next.delete(item.candidate_id) : next.add(item.candidate_id);
                  return next;
                })
              }
            />
            <span className="identifier-label">{item.label}</span>
            <code>{item.value}</code>
            <span>×{item.occurrence_count}</span>
          </label>
        ))
      ) : (
        <p className="quiet">No obvious identifiers found. Admissible will still replace the protected subject locally.</p>
      )}
    </fieldset>
    <label className="pin-field">
      <span>What do you want the AI to do? <small>required · stays local</small></span>
      <textarea
        value={task}
        onChange={(event) => setTask(event.target.value)}
        placeholder="What should the downstream AI do with this document? Admissible uses this to lock the facts the answer needs."
      />
    </label>
    <label className="pin-field">
      <span>Facts that must not change <small>one exact phrase per line</small></span>
      <textarea value={pins} onChange={(event) => setPins(event.target.value)} placeholder="One task-critical fact per line" />
    </label>
    <ReplacementNotice
      task={task}
      pins={pins}
      values={[
        subject,
        ...aliases.split(",").map((alias) => alias.trim()),
        ...session.identifier_candidates
          .filter((item) => selectedIds.has(item.candidate_id))
          .map((item) => item.value),
      ]}
    />
    <label>
      <input
        type="checkbox"
        checked={allowRemote}
        onChange={(event) => setAllowRemote(event.target.checked)}
      />
      Allow GPT-5.6 to test the working copy. It may still contain identifying clues.
    </label>
    <button className="primary-button" disabled={!subject.trim() || !task.trim() || busy} onClick={confirmDocument}>
      {busy ? "Creating working copy…" : "Create private working copy"}
    </button>
  </div>
  );
}

export function ReadyStep({ candidate, allowRemote, health, roster, setRoster, busy, startAttack }: {
  candidate: SanitizedCandidate;
  allowRemote: boolean;
  health: Health | null;
  roster: File | null;
  setRoster: Setter<File | null>;
  busy: boolean;
  startAttack: () => void;
}) {
  const rosterInput = useRef<HTMLInputElement>(null);
  return (
    <div className="candidate-stage">
      <div className="run-gate">
        <label>
          Optional local roster (CSV or JSON with identity and optional profile)
          <input
            ref={rosterInput}
            type="file"
            accept=".csv,.json"
            onChange={(event) => setRoster(event.target.files?.[0] ?? null)}
          />
        </label>
        {roster && <>
          <p>Roster selected: {roster.name}</p>
          <button className="secondary-button" type="button" onClick={() => {
            if (rosterInput.current) rosterInput.current.value = "";
            setRoster(null);
            rosterInput.current?.focus();
          }}>Remove roster</button>
        </>}
        <p>
          {allowRemote
            ? "Local checks run first. Only this working copy can go to GPT-5.6."
            : "Only local checks will run. Nothing is sent to an external model."}
        </p>
        <button
          className="primary-button"
          disabled={busy}
          onClick={startAttack}
        >
          {allowRemote ? "Test locally and with GPT-5.6" : "Test on this device"}
        </button>
        {allowRemote && !health?.attacker_ready && (
          <p className="blocked-note">If GPT-5.6 is unavailable, the run cannot clear with remote testing requested.</p>
        )}
      </div>
      <article className="paper-copy">{candidate.text}</article>
    </div>
  );
}

function ReplacementNotice({ task, pins, values }: { task: string; pins: string; values: string[] }) {
  const mentioned = replacedValueMentions(task, pins, values);
  if (!mentioned.length) {
    return null;
  }
  return (
    <p className="quiet">
      Your task or must-keep facts mention{" "}
      {mentioned.map((value, index) => (
        <span key={value}>
          {index > 0 ? ", " : ""}
          <code>{value}</code>
        </span>
      ))}
      . These values get replaced before anything leaves this device, so the AI you paste into will not
      see the real ones. If your question depends on a real value, uncheck it above, or expect a general
      answer.
    </p>
  );
}
