"""Build the real held-out sets from committed evaluation/ files. Run with the backend environment:

    uv run --project backend python lab/train/build_real.py

The 64-person linkage populations come from backend/scripts/scenario_acceptance.py so they match what GPT-5.6 saw.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "scripts"))
import scenario_acceptance as sa  # noqa: E402


def main() -> None:
    cases = json.loads((ROOT / "evaluation/scenario-acceptance-cases.json").read_text())
    results = json.loads((ROOT / "evaluation/scenario-acceptance-results.json").read_text())
    corpus = sa.AcceptanceCorpus.model_validate_json((ROOT / "evaluation/scenario-acceptance-cases.json").read_bytes())
    r1, r3 = [], []
    for case, raw in zip(corpus.scenarios, cases["scenarios"], strict=True):
        res = results["scenarios"][case.scenario_id]
        text = res["closed_world_final_candidate"]["text"]
        quotes = sorted({q for tier in ("closed_world", "realistic") for q in res["privacy"][tier]["evidence_quotes"]})
        r1.append({"id": case.scenario_id, "text": text, "quotes": [q for q in quotes if q in text]})
        pop = [e.model_dump(mode="json") for e in sa.synthetic_auxiliary_population(case)]
        r3.append(
            {
                "id": case.scenario_id,
                "text": text,
                "population_text": res["final_sanitized_candidate"]["text"],
                "subject_id": raw["protected_subject"]["canonical_identity"],
                "closed_world": raw["auxiliary_roster"],
                "population": pop,
                "gpt56_rank": {
                    "closed_world": res["privacy"]["closed_world"]["rank"],
                    "web_linkage_64": res["privacy"]["realistic"]["rank"],
                },
            }
        )
    bench = json.loads((ROOT / "evaluation/benchmark-smoke-cases.json").read_text())
    r2 = [
        {"id": c["case_id"], "text": c["document"], "clues": c["identifying_clues"]}
        for c in bench["cases"]
        if c["difficulty"] != "direct_pii"
    ]
    out = ROOT / "lab/data/real.json"
    out.write_text(
        json.dumps(
            {"source": "evaluation/ (committed GPT-5.6 runs)", "R1": r1, "R2": r2, "R3": r3},
            ensure_ascii=False,
            indent=1,
        )
    )
    print(
        {k: len(v) for k, v in (("R1", r1), ("R2", r2), ("R3", r3))},
        [len(x["quotes"]) for x in r1],
        [len(x["population"]) for x in r3],
    )


if __name__ == "__main__":
    main()
