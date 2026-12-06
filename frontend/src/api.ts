import type {
  CausalResult,
  ConfirmSessionRequest,
  ConfirmResponse,
  Health,
  RecordedRun,
  RestoreResult,
  RosterStatus,
  RosterUpload,
  SessionDraft,
  TraceEvent,
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
    throw new Error(payload?.detail ?? `Request failed (${response.status})`);
  }
  return (await response.json()) as T;
}

export const api = {
  health: () => requestJson<Health>("/api/health"),
  createSession: (text: string) =>
    requestJson<SessionDraft>("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  confirm: (
    sessionId: string,
    body: ConfirmSessionRequest,
  ) =>
    requestJson<ConfirmResponse>(`/api/sessions/${sessionId}/confirm`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  demo: (slug: "harbor" | "task-conflict") => requestJson<RecordedRun>(`/api/demo-runs/${slug}`),
  putRoster: (sessionId: string, roster: RosterUpload) =>
    requestJson<RosterStatus>(`/api/sessions/${sessionId}/roster`, {
      method: "PUT",
      body: JSON.stringify(roster),
    }),
  deleteRoster: (sessionId: string) =>
    requestJson<RosterStatus>(`/api/sessions/${sessionId}/roster`, { method: "DELETE" }),
  restore: (sessionId: string, text: string) =>
    requestJson<RestoreResult>(`/api/sessions/${sessionId}/restore`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  causal: (sessionId: string, runId: string, quote: string) =>
    requestJson<CausalResult>(`/api/sessions/${sessionId}/runs/${runId}/causal`, {
      method: "POST",
      body: JSON.stringify({ quote }),
    }),
  destroy: async (sessionId: string) => {
    const response = await fetch(`/api/sessions/${sessionId}`, { method: "DELETE" });
    if (!response.ok) throw new Error(`Could not delete the session (${response.status}).`);
  },
};

export async function streamRun(
  sessionId: string,
  onEvent: (event: TraceEvent) => void,
): Promise<void> {
  const response = await fetch(`/api/sessions/${sessionId}/runs`, { method: "POST" });
  if (!response.ok || !response.body) {
    throw new Error(`Attack stream failed (${response.status})`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finished = false;
  while (true) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      const data = block
        .split("\n")
        .find((line) => line.startsWith("data: "))
        ?.slice(6);
      if (data) {
        const event = JSON.parse(data) as TraceEvent;
        if (finished) throw new Error("The attack stream continued after its verdict.");
        finished = event.phase === "run_passed" || event.phase === "run_blocked";
        onEvent(event);
      }
    }
    if (done) break;
  }
  if (!finished || buffer.trim()) throw new Error("The attack stream ended without a complete verdict.");
}

export const TOKEN_INSTRUCTION =
  "This document uses Admissible replacement names and identifiers. Keep each replacement exactly spelled whenever you use it so Admissible can restore the original locally; do not try to identify the originals.";

export function copyPayload(candidate: string, handles: string[] = []): string {
  const references = Array.from(new Set(handles));
  const referenceLine = references.length ? `\nAdmissible replacements: ${references.join(" · ")}` : "";
  return `${TOKEN_INSTRUCTION}${referenceLine}\n\n${candidate}`;
}
