from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import benchmark_smoke as benchmark
import scenario_acceptance as scenario

BENCHMARK_ARCHIVE = "cloak-core-2026-07-16.v7"
SCENARIO_ARCHIVE = "cloak-core-2026-07-16.v11"


class OfflineGuard:
    def __init__(self) -> None:
        self.attempts = 0
        sys.addaudithook(self._audit)

    def _audit(self, event: str, _args: tuple[object, ...]) -> None:
        if event.startswith("socket."):
            self.attempts += 1
            raise RuntimeError("Network activity is not allowed during offline evaluation.")

    def verify(self) -> None:
        if self.attempts:
            raise RuntimeError("An offline evaluation attempted network activity.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay committed historical caches without network access.")
    parser.add_argument("--benchmark-results", type=Path, default=benchmark.DEFAULT_RESULTS)
    parser.add_argument("--scenario-results", type=Path, default=scenario.DEFAULT_RESULTS)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()
    guard = OfflineGuard()

    cases = benchmark.load_benchmark_corpus().cases
    benchmark_results = benchmark.load_results(args.benchmark_results)
    for case in cases:
        row = benchmark_results["cases"].get(case.case_id, {})
        if row.get("case_fingerprint") != benchmark.corpus_fingerprint(case) or not all(
            benchmark.condition_cache_is_current(
                condition, row.get("conditions", {}).get(condition), controller_version=BENCHMARK_ARCHIVE,
            )
            for condition in benchmark.CONDITIONS
        ):
            raise ValueError(f"Benchmark archive did not match {case.case_id}.")

    corpus = scenario.load_corpus()
    scenario_results = scenario.load_results(args.scenario_results)
    for case in corpus.scenarios:
        if not scenario.cache_is_current(
            scenario_results["scenarios"].get(case.scenario_id), case, controller_version=SCENARIO_ARCHIVE,
        ):
            raise ValueError(f"Scenario archive did not match {case.scenario_id}.")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    benchmark.write_report(
        args.out_dir / "benchmark-replay.md", cases, benchmark_results, controller_version=BENCHMARK_ARCHIVE,
    )
    scenario.write_report(
        args.out_dir / "scenario-replay.md", corpus, scenario_results, controller_version=SCENARIO_ARCHIVE,
    )
    guard.verify()
    print(json.dumps({
        "benchmark_cases": len(cases), "scenarios": len(corpus.scenarios), "new_remote_calls": guard.attempts,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
