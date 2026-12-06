import { afterEach, describe, expect, it, vi } from "vitest";
import { copyPayload, streamRun, TOKEN_INSTRUCTION } from "./api";

describe("copyPayload", () => {
  it("always places the surrogate-preservation instruction before the candidate", () => {
    const candidate = "Ask Avery Vale for a summary.";
    const payload = copyPayload(candidate, ["Avery Vale"]);
    expect(payload.startsWith(TOKEN_INSTRUCTION)).toBe(true);
    expect(payload).toContain("Admissible replacements: Avery Vale");
    expect(payload.endsWith(candidate)).toBe(true);
  });
});

describe("streamRun", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("rejects an interrupted trace without a verdict", async () => {
    vi.stubGlobal("fetch", async () => new Response('event: trace\ndata: {"phase":"run_started"}\n\n'));
    await expect(streamRun("draft", vi.fn())).rejects.toThrow("ended without a complete verdict");
  });

  it("consumes an intact terminal trace", async () => {
    vi.stubGlobal("fetch", async () => new Response('event: trace\ndata: {"phase":"run_blocked"}\n\n'));
    const receive = vi.fn();
    await streamRun("draft", receive);
    expect(receive).toHaveBeenCalledExactlyOnceWith({ phase: "run_blocked" });
  });
});
