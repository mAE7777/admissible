import os
import random
from pathlib import Path

import numpy as np
import pytest

import admissible_local as al
from admissible_local.l2 import ClueSpan, bio_labels, decode, windows
from admissible_local.l3 import LinkageAttacker, candidate_id, overlap_scores
from train.corpus import HELDOUT_DOMAINS, HELDOUT_FAMILY, KINDS, build, date_form, make_example, shown
from train.metrics import match, span_prf, wilson

LABELS = bio_labels(KINDS)


def onehot(tags: list[str]) -> np.ndarray:
    p = np.full((len(tags), len(LABELS)), 1e-4)
    for i, t in enumerate(tags):
        p[i, LABELS.index(t)] = 1.0
    return p / p.sum(1, keepdims=True)


def test_windows_cover_every_token_with_overlap():
    for n in (1, 254, 255, 1000):
        ws = windows(n)
        covered = set().union(*(range(s, e) for s, e in ws))
        assert covered == set(range(n)) and all(e - s <= 254 for s, e in ws)


def test_decode_merges_bio_into_code_point_spans():
    text = "Née à Zürich, won the Hale Prize."
    offsets = [(0, 3), (4, 5), (6, 12), (12, 13), (14, 17), (18, 21), (22, 26), (27, 32), (32, 33)]
    tags = ["O", "O", "B-PLACE", "O", "O", "B-AWARD", "I-AWARD", "I-AWARD", "O"]
    spans = decode(text, offsets, onehot(tags), LABELS)
    assert [(text[s.start : s.end], s.kind) for s in spans] == [("Zürich", "PLACE"), ("the Hale Prize", "AWARD")]
    assert all(isinstance(s, ClueSpan) and 0.9 < s.score <= 1 for s in spans)


def test_decode_respects_threshold_and_kind_change():
    text = "first woman Boston"
    offsets = [(0, 5), (6, 11), (12, 18)]
    probs = onehot(["B-RANK", "I-RANK", "I-PLACE"])
    assert [s.kind for s in decode(text, offsets, probs, LABELS)] == ["RANK", "PLACE"]
    assert decode(text, offsets, probs, LABELS, threshold=1.01) == []


def test_corpus_spans_ground_truth_and_identity():
    rng = random.Random(1)
    for i, dom in enumerate(("medical", "housing", "asylum")):
        ex = make_example(rng, dom, HELDOUT_FAMILY, i)
        for a, b, kind in ex["spans"]:
            assert kind in KINDS and 0 <= a < b <= len(ex["text"]) and ex["text"][a:b].strip() == ex["text"][a:b]
        ids = [candidate_id(r, k) for k, r in enumerate(ex["roster"])]
        assert ex["subject_id"] in ids and ex["subject_id"] in ex["anonymity_set"]
        assert set(ex["anonymity_set"]) <= set(ids) and len(set(ids)) == len(ids)


def test_profile_rosters_label_exact_day_mentions_at_month_precision():
    subject, same_month = {"event_date": "2021-03-14"}, {"event_date": "2021-03-02"}
    other_month = {"event_date": "2021-04-14"}
    text, test = next(f for f in (date_form(random.Random(k), "2021-03-14") for k in range(50)) if "14" in f[0])
    assert text in ("14 March 2021", "March 14, 2021")
    assert test(shown(subject, False)) and not test(shown(same_month, False))
    assert test(shown(subject, True)) and test(shown(same_month, True)) and not test(shown(other_month, True))


def test_splits_hold_out_family_and_domain():
    data = build(seed=3, scale=0.02)
    assert {r["domain"] for r in data["test_domain"]} <= set(HELDOUT_DOMAINS)
    for split in ("train", "val"):
        assert not {r["domain"] for r in data[split]} & set(HELDOUT_DOMAINS)
        assert HELDOUT_FAMILY not in {r["family"] for r in data[split]}
    assert {r["family"] for r in data["test_family"]} == {HELDOUT_FAMILY}


def test_roster_does_not_leak_subject_without_the_document():
    from train.l3_run import docfree_scores

    rng = random.Random(5)
    rows = [make_example(rng, "credit", "third", i) for i in range(200)]
    hits = sum(r["roster"][int(np.argmax(docfree_scores(r["roster"])))]["id"] == r["subject_id"] for r in rows)
    assert hits / len(rows) < 0.35


def test_overlap_baseline_prefers_matching_record():
    roster = [
        {"id": "a", "city": "Tromsø", "occupation": "harbour pilot"},
        {"id": "b", "city": "Bergen", "occupation": "nurse"},
    ]
    s = overlap_scores("A harbour pilot from Tromsø applied.", roster)
    assert s[0] > s[1]


class FakeAttacker(LinkageAttacker):
    def option_logprobs(self, text, options):
        s = np.array([10.0 if o.get("city") in text else 0.0 for o in options])
        return s - np.log(np.exp(s).sum())


def test_rank_roster_is_a_distribution_over_all_candidates():
    roster = [{"id": f"p{i}", "city": c} for i, c in enumerate(["Oslo", "Lima", "Kyiv", "Pune", "Oslo "])]
    att = FakeAttacker(model=None, tokenizer=None, embedder=None, top_k=3, epsilon=0.05)
    res = att("Moved to Lima in 2019.", roster)
    assert sorted(c for c, _ in res.ranked) == sorted(r["id"] for r in roster)
    assert res.ranked[0][0] == "p1" and res.scored_by_model == 3
    assert abs(sum(p for _, p in res.ranked) - 1) < 1e-9
    assert 1 <= res.anonymity_set_size <= len(roster)
    assert att("x", []).ranked == []


def test_metrics():
    g = [(0, 5, "DATE"), (10, 20, "PLACE")]
    p = [(1, 4, "DATE"), (10, 20, "ROLE")]
    assert span_prf([g], [p], "relaxed")["micro"]["f1"] == 0.5
    assert span_prf([g], [p], "any")["micro"]["f1"] == 1.0
    assert [h for _, h in match(g, [(0, 5, "DATE")], "exact")[0]] == [True, False]
    lo, hi = wilson(5, 10)
    assert lo < 0.5 < hi


def test_model_dir_is_required(monkeypatch):
    monkeypatch.delenv("ADMISSIBLE_MODEL_DIR", raising=False)
    with pytest.raises(RuntimeError, match="ADMISSIBLE_MODEL_DIR"):
        al.detect_clues("text")


MODEL_DIR = os.environ.get("ADMISSIBLE_MODEL_DIR")
needs_models = pytest.mark.skipif(not (MODEL_DIR and (Path(MODEL_DIR) / "l2").exists()), reason="no weights")


@needs_models
def test_detect_clues_end_to_end():
    text = "Ana Ruiz, the first deaf firefighter in Tromsø, received the Hale Medal for rescue work on 3 May 2019."
    spans = al.detect_clues(text)
    assert spans and all(0 <= s.start < s.end <= len(text) and s.kind in KINDS for s in spans)
    assert {"RANK", "DATE"} & {s.kind for s in spans}


@needs_models
def test_rank_roster_end_to_end():
    roster = [
        {"id": "x1", "city": "Tromsø", "occupation": "firefighter", "distinction": "first deaf firefighter"},
        {"id": "x2", "city": "Lima", "occupation": "teacher"},
        {"id": "x3", "city": "Tromsø", "occupation": "baker"},
    ]
    res = al.rank_roster("The first deaf firefighter in Tromsø was promoted.", roster)
    assert res.ranked[0][0] == "x1" and abs(sum(p for _, p in res.ranked) - 1) < 1e-6
