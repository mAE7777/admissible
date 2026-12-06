// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ResultStep } from "./ResultStep";
import type { ReleaseReceipt, TraceEvent } from "./types";
import { verdictFrom } from "./verdict";

afterEach(cleanup);

const candidate = {
  text: "The protected working copy.", sha256: "a".repeat(64), parent_sha256: null,
  pass_number: 0, cumulative_edit_ratio: 0, per_pass_edit_ratio: 0, token_ids: [],
};
const tiers: TraceEvent["tiers"] = [
  { tier: "L0", version: "rules", status: "pass", findings: 0, subject_rank: null, roster_size: null },
  { tier: "L2", version: "clues", status: "unavailable", findings: 0, subject_rank: null, roster_size: null },
];
const receipt: ReleaseReceipt = {
  signature: "b".repeat(128),
  claims: {
    version: "admissible-receipt.v1", candidate_sha256: candidate.sha256, policy_version: "fixture", tiers,
    limits: { remote_attempts_max: 8, remote_attempts_used: 0, edits_max: 7, patches_per_attack_max: 2,
      per_pass_edit_percent_max: 20, cumulative_edit_percent_max: 40 },
  },
};
const clearance: TraceEvent = {
  event_id: "test:1", mode: "live", phase: "run_passed", title: "Done", status: "passed", detail: "Checks passed.",
  prompt_version: "fixture", schema_version: "fixture", model_version: "fixture", candidate,
  attack: null, evidence: [], patch: null, utility: null, conflicting_facts: [], reason: null, tiers, receipt,
  calls_used: 0, timestamp: "2026-07-17T00:00:00Z",
};

function show(event: TraceEvent, revise = vi.fn()) {
  const verdict = verdictFrom(event);
  if (!verdict) throw new Error("Expected a terminal verdict");
  render(<ResultStep verdict={verdict} finalEvent={event} mode={event.mode} candidate={candidate}
    heading={null} copied={false} copyCandidate={vi.fn()} restoreInput="" setRestoreInput={vi.fn()}
    restoreResult={null} restoreTokens={vi.fn()} revise={revise} />);
}

it("shows a clearance, unavailable tiers, and a receipt bound to the tested copy", () => {
  show(clearance);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toMatch(/^Cleared/);
  expect(screen.getByRole("button", { name: "Copy tested text" })).toBeTruthy();
  expect(screen.getByText("unavailable", { exact: true }).parentElement?.textContent).toContain("L2");
  expect(screen.getByText(candidate.sha256, { exact: true })).toBeTruthy();
  fireEvent.click(screen.getByText("View and verify receipt"));
  expect(screen.getByRole("button", { name: "Download exact tested text" })).toBeTruthy();
});

it("keeps a held document out of the output and offers a task revision", () => {
  const revise = vi.fn();
  const fact = "sole overnight dispatcher";
  show({ ...clearance, phase: "run_blocked", status: "blocked", reason: "task_conflict",
    conflicting_facts: [fact], receipt: null, tiers: [{ ...tiers[0], status: "hold" }] }, revise);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toMatch(/^Held/);
  expect(screen.getByText(fact)).toBeTruthy();
  expect(screen.queryByText(candidate.text)).toBeNull();
  expect(screen.queryByRole("button", { name: "Copy tested text" })).toBeNull();
  expect(screen.getByText("No receipt was issued.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Revise task and requirements" }));
  expect(revise).toHaveBeenCalledOnce();
});
