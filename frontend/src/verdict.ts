import type { TraceEvent } from "./types";

export const tierNames = {
  L0: "L0 identifier rules",
  L1: "L1 local named-entity recognition",
  L2: "L2 local clue detection",
  L3: "L3 supplied-roster linkage",
  L4: "L4 GPT-5.6 text-only testing",
} as const;

export type RunVerdict =
  | {
      kind: "passed";
      label: string;
      headline: string;
      explanation: string;
      testedScope: string;
      excludedScope: string;
      conflictingFacts: [];
      integrity: string;
    }
  | {
      kind: "refused";
      label: string;
      headline: string;
      explanation: string;
      testedScope: string;
      excludedScope: string;
      conflictingFacts: string[];
      integrity: string;
    };

export function verdictFrom(event: TraceEvent | undefined): RunVerdict | null {
  const tiers = event?.tiers ?? [];
  if (event?.phase === "run_passed") {
    const distinctTiers = tiers.filter((tier) => tier.status === "pass");
    if (distinctTiers.length > 0) {
      const excluded = tiers
        .filter((tier) => tier.status !== "pass")
        .map((tier) => `${tierNames[tier.tier]} (${tier.status})`);
      return {
        kind: "passed",
        label: "Cleared",
        headline: "Cleared against the listed checks, not a guarantee of anonymity.",
        explanation: event.detail,
        testedScope: distinctTiers.map((tier) => tierNames[tier.tier]).join(", "),
        excludedScope: [...excluded, "unlisted data and attackers"].join(", "),
        conflictingFacts: [],
        integrity: "The ruling applies only to the listed checks and this exact working copy.",
      };
    }
    return {
      kind: "passed",
      label: "Cleared",
      headline: "Cleared. This attacker could not identify the subject from this text.",
      explanation:
        "GPT-5.6 omitted the protected subject during discovery and again in the separate holdout check. The tested replacements and every task-critical fact stayed intact.",
      testedScope: "GPT-5.6 reading the sanitized candidate in this run",
      excludedScope: "People or systems holding external records, private databases, or other auxiliary data",
      conflictingFacts: [],
      integrity: "A clearance is a ruling against the tier named above. It is not a grant of anonymity.",
    };
  }

  if (event?.phase !== "run_blocked") return null;

  const conflictingFacts = Array.from(new Set(event.conflicting_facts));
  const taskConflict = conflictingFacts.length > 0;
  const heldTiers = tiers.filter((tier) => tier.status === "hold");
  const localHold = heldTiers.some((tier) => tier.tier !== "L4");
  return {
    kind: "refused",
    label: "Held",
    headline: taskConflict && !localHold
      ? "Held. The fact that identifies them is the fact your task needs."
      : "Held. No clearance was established.",
    explanation: taskConflict && !localHold
      ? "The same facts that identify the subject are facts the downstream task needs. They were left unchanged."
      : event.detail,
    testedScope: heldTiers.length
      ? heldTiers.map((tier) => tierNames[tier.tier]).join(", ")
      : taskConflict
      ? "The configured attacker still linked these facts to the protected subject"
      : "The configured attack protocol stopped before a scoped pass",
    excludedScope: taskConflict
      ? "Someone holding matching external records or web data could still re-identify the subject"
      : "No privacy conclusion can be drawn from an incomplete or blocked run",
    conflictingFacts,
    integrity: taskConflict
      ? "The gate does not trade away the facts your task depends on to buy a clearance."
      : "The gate kept the last tested candidate rather than issue a clearance it cannot justify.",
  };
}
