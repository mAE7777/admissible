from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from cache_replay import OfflineGuard
from scenario_acceptance import load_corpus

from admissible.benchmark import load_benchmark_corpus
from admissible.models import RosterEntry, SanitizedCandidate, TierId
from admissible.privacy import candidate_from_text, normalize_input
from admissible.sessions import Session, suggest_identifiers
from admissible.tiers import LocalAssessment, TierRegistry


class FakeClues:
    tier: TierId = "L2"
    version = "fixture-clues.fake"

    def assess(self, session: Session, candidate: SanitizedCandidate) -> LocalAssessment:
        del session
        return LocalAssessment(tuple(quote for quote in ("wrote", "received") if quote in candidate.text))


class FakeLinkage:
    tier: TierId = "L3"
    version = "roster-order.fake"

    def assess(self, session: Session, candidate: SanitizedCandidate) -> LocalAssessment:
        del candidate
        rank = next(
            (index for index, row in enumerate(session.roster, 1)
             if session.subject is not None and row.identity == session.subject.canonical_identity),
            None,
        )
        return LocalAssessment(subject_rank=rank, roster_size=len(session.roster))


def evaluate(*, fakes: bool) -> dict[str, object]:
    registry = TierRegistry()
    if fakes:
        registry = TierRegistry((*registry.local[:2], FakeClues(), FakeLinkage()))
    scenarios = load_corpus().scenarios
    benchmarks = load_benchmark_corpus().cases
    rows = []
    totals: dict[str, Counter[str]] = {}
    for corpus, case_id, case, roster in [
        *(("benchmark", case.case_id, case, ()) for case in benchmarks),
        *(("scenario", case.scenario_id, case,
           tuple(RosterEntry(identity=row.identity, profile=row.profile) for row in case.auxiliary_roster))
          for case in scenarios),
    ]:
        text = normalize_input(case.document)
        session = Session(case_id, text, subject=case.protected_subject, roster=roster)
        labels = {item.value: item.label for item in suggest_identifiers(text)}
        sanitized = session.vault.sanitize(
            text, [case.protected_subject.canonical_identity, *case.protected_subject.aliases],
            case.direct_identifiers, identifier_labels=labels,
        )
        candidate = candidate_from_text(
            sanitized, original_text=sanitized, pass_number=0, parent_sha256=None,
            restore_handles=session.vault.known_handles,
        )
        outcomes, _ = registry.assess(session, candidate)
        for outcome in outcomes:
            totals.setdefault(outcome.tier, Counter())[outcome.status] += 1
        rows.append({"corpus": corpus, "id": case_id, "tiers": [item.model_dump() for item in outcomes]})
    return {
        "mode": "L2/L3 wiring fakes; not model quality evidence" if fakes else "installed local tiers",
        "cases": rows, "tier_counts": totals,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Assess both committed corpora with no remote calls.")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--fake-l2-l3", action="store_true")
    args = parser.parse_args()
    guard = OfflineGuard()
    result = evaluate(fakes=args.fake_l2_l3)
    guard.verify()
    result["new_remote_calls"] = guard.attempts
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "cases"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
