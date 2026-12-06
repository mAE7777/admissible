from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from admissible.controller import parse_sse_payload
from admissible.main import app, controller
from admissible.models import AttackResult, PatchProposal, SanitizedEnvelope
from admissible.tiers import TierUnavailable

MODEL_VERSION = "models-v0.2/sha256:" + "a" * 64


def _fake_lab(monkeypatch: pytest.MonkeyPatch, **methods: object) -> None:
    monkeypatch.setattr("admissible.tiers._verified_lab", lambda _tier: (SimpleNamespace(**methods), MODEL_VERSION))


def test_health_never_exposes_secrets() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "status",
        "ollama_ready",
        "ollama_model",
        "attacker_ready",
        "attacker_model",
        "privacy_boundary",
    }
    assert "key" not in response.text.lower()


def test_recorded_trace_is_unambiguously_synthetic() -> None:
    with TestClient(app) as client:
        response = client.get("/api/demo-runs/harbor")
    assert response.status_code == 200
    payload = response.json()
    assert payload["label"] == "Recorded · synthetic"
    assert all(event["mode"] == "recorded" for event in payload["events"])


def test_recorded_refusal_names_the_exact_task_conflict_without_editing() -> None:
    with TestClient(app) as client:
        response = client.get("/api/demo-runs/task-conflict")
    assert response.status_code == 200
    payload = response.json()
    assert payload["label"] == "Recorded · synthetic task conflict"
    final = payload["events"][-1]
    assert final["phase"] == "run_blocked"
    assert final["conflicting_facts"]
    assert final["candidate"]["pass_number"] == 0
    assert all(event["patch"] is None for event in payload["events"])


@pytest.mark.parametrize("slug", ["harbor", "task-conflict"])
def test_recorded_demo_candidates_never_contain_the_protected_identity(slug: str) -> None:
    with TestClient(app) as client:
        payload = client.get(f"/api/demo-runs/{slug}").json()
    subject = payload["protected_subject"].casefold()
    assert all(subject not in event["candidate"]["text"].casefold() for event in payload["events"])


def test_unknown_recorded_demo_is_not_found() -> None:
    with TestClient(app) as client:
        response = client.get("/api/demo-runs/not-real")
    assert response.status_code == 404


def test_session_rejects_empty_and_oversized_documents() -> None:
    with TestClient(app) as client:
        assert client.post("/api/sessions", json={"text": "  "}).status_code == 422
        assert client.post("/api/sessions", json={"text": "x" * 12_001}).status_code == 422


def test_document_limit_counts_unicode_code_points_after_normalization() -> None:
    prefix = "Cafe\u0301\r\n"
    text = prefix + "😀" * 11_995
    with TestClient(app) as client:
        accepted = client.post("/api/sessions", json={"text": text})
        assert accepted.status_code == 200
        assert accepted.json()["char_count"] == 12_000
        assert accepted.json()["normalized_text"] == "Café\n" + "😀" * 11_995
        assert client.post("/api/sessions", json={"text": text + "😀"}).status_code == 422


def test_deleted_session_cannot_restore_or_reconfirm() -> None:
    details = {"subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report"}
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": "Mara Voss wrote a report."})
        base = f"/api/sessions/{created.json()['session_id']}"
        confirmed = client.post(f"{base}/confirm", json=details)
        restore = {"text": confirmed.json()["candidate"]["text"]}
        assert client.post(f"{base}/restore", json=restore).json()["restored_text"] == "Mara Voss wrote a report."
        assert client.delete(base).status_code == 204
        assert client.post(f"{base}/restore", json=restore).status_code == 404
        assert client.post(f"{base}/confirm", json=details).status_code == 404


def test_confirmed_street_only_address_does_not_trigger_l0() -> None:
    document = "Mara Voss sent the report from 123 Cedar Avenue for a quarterly review."
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": document}).json()
        base = f"/api/sessions/{created['session_id']}"
        address = next(item["value"] for item in created["identifier_candidates"] if item["label"] == "Address")
        assert address == "123 Cedar Avenue"
        confirmed = client.post(f"{base}/confirm", json={
            "subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report", "identifiers": [address],
        })
        assert confirmed.status_code == 200
        final = parse_sse_payload(client.post(f"{base}/runs").text)[-1]
        assert final["tiers"][0]["status"] == "pass"
        assert final["phase"] == "run_passed"
        assert address not in confirmed.json()["candidate"]["text"]


def test_session_confirmation_is_atomic_and_can_replace_an_existing_email_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(*_args: object) -> None:
        raise TierUnavailable

    monkeypatch.setattr("admissible.tiers._english_ner", missing)
    monkeypatch.setattr("admissible.tiers._verified_lab", missing)

    async def unexpected_call(*_args: object) -> None:
        pytest.fail("An offline run must not call either model service.")

    monkeypatch.setattr(controller.attacker, "attack", unexpected_call)
    monkeypatch.setattr(controller.anonymizer, "propose_patch", unexpected_call)
    document = "Mara Voss wrote a report. Send questions to mara@example.invalid."
    body = {
        "subject": {"canonical_identity": "Mara Voss"},
        "task": "Summarize the report",
        "identifiers": ["mara@example.invalid"],
    }
    with TestClient(app) as client:
        session_id = client.post("/api/sessions", json={"text": document}).json()["session_id"]
        base = f"/api/sessions/{session_id}"
        assert client.post(f"{base}/runs").headers["Admissible-Reason"] == "not_confirmed"
        first = client.post(f"{base}/confirm", json=body)
        assert first.status_code == 200
        text = first.json()["candidate"]["text"]
        denied = client.post(f"{base}/confirm", json={**body, "pins": ["mara@example.invalid"], "allow_remote": True})
        assert denied.status_code == 422
        assert client.post(f"{base}/restore", json={"text": text}).json()["restored_text"] == document
        run = client.post(f"{base}/runs")
        assert run.status_code == 200
        events = parse_sse_payload(run.text)
        assert [(event["phase"], event["reason"], event["calls_used"]) for event in events] == [
            ("run_passed", "cleared", 0),
        ]
        assert [(item["tier"], item["status"]) for item in events[0]["tiers"]] == [
            ("L0", "pass"), ("L1", "unavailable"), ("L2", "unavailable"),
            ("L3", "skipped"), ("L4", "skipped"),
        ]
        assert client.post(f"{base}/runs").headers["Admissible-Reason"] == "already_run"
        reconfirmed = client.post(f"{base}/confirm", json=body)
        assert reconfirmed.status_code == 200
        new_text = reconfirmed.json()["candidate"]["text"]
        assert client.post(f"{base}/restore", json={"text": new_text}).json()["restored_text"] == document


def test_upload_roster_keeps_records_local_and_blocks_linkage_before_egress(monkeypatch: pytest.MonkeyPatch) -> None:
    def rank_roster(text: str, roster: list[dict[str, str]]) -> SimpleNamespace:
        assert "Mara Voss" not in text
        assert roster[0]["profile"] == "private team detail"
        return SimpleNamespace(ranked=[(roster[0]["id"], 1.0)], anonymity_set_size=1.0, scored_by_model=1)

    _fake_lab(monkeypatch, detect_clues=lambda _text: [], rank_roster=rank_roster)
    with TestClient(app) as client:
        document = "Mara Voss wrote a report about the delay last month."
        session_id = client.post("/api/sessions", json={"text": document}).json()["session_id"]
        base = f"/api/sessions/{session_id}"
        assert client.post(f"{base}/confirm", json={
            "subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report", "allow_remote": True,
        }).status_code == 200
        response = client.put(f"{base}/roster", json={
            "format": "csv", "text": "identity,profile\nMara Voss,private team detail",
        })
        assert response.json() == {"count": 1}
        invalid = client.put(f"{base}/roster", json={
            "format": "json", "text": '[{"identity":"private invalid profile","extra":42}]',
        })
        assert invalid.status_code == 422
        assert "private invalid profile" not in invalid.text
        run = client.post(f"{base}/runs")
        assert "private team detail" not in run.text
        assert "Mara Voss" not in run.text
        events = parse_sse_payload(run.text)
        assert events[-1]["phase"] == "run_blocked"
        assert events[-1]["reason"] == "local_risk"
        assert events[-1]["calls_used"] == 0
        assert events[-1]["tiers"][2]["status"] == "pass"
        assert events[-1]["tiers"][3]["subject_rank"] == 1
        assert events[-1]["tiers"][4]["status"] == "skipped"


def test_revised_session_can_remove_roster_and_rerun(monkeypatch: pytest.MonkeyPatch) -> None:
    def rank_roster(_text: str, roster: list[dict[str, str]]) -> SimpleNamespace:
        return SimpleNamespace(ranked=[(roster[0]["id"], 1.0)], anonymity_set_size=1.0, scored_by_model=1)

    _fake_lab(monkeypatch,
        detect_clues=lambda _text: [], rank_roster=rank_roster,
    )
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": "Mara Voss wrote a report about the delay."}).json()
        base = f"/api/sessions/{created['session_id']}"
        confirm = {"subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report"}
        assert client.post(f"{base}/confirm", json=confirm).status_code == 200
        assert client.put(f"{base}/roster", json={"format": "csv", "text": "identity\nMara Voss"}).status_code == 200
        assert parse_sse_payload(client.post(f"{base}/runs").text)[-1]["reason"] == "local_risk"
        assert client.post(f"{base}/confirm", json=confirm).status_code == 200
        removed = client.delete(f"{base}/roster")
        assert removed.status_code == 200
        assert removed.json() == {"count": 0}
        result = parse_sse_payload(client.post(f"{base}/runs").text)[-1]
        assert result["phase"] == "run_passed"
        assert result["tiers"][3]["status"] == "skipped"


@pytest.mark.parametrize("rewrite", [False, True])
def test_clue_adapter_grounds_offsets_and_holds_offline(monkeypatch: pytest.MonkeyPatch, rewrite: bool) -> None:
    clue = "first regional director"

    def detect_clues(text: str) -> list[tuple[int, int, str, float]]:
        start = text.find(clue)
        return [(start, start + len(clue), "unique_role", 0.99)] if start >= 0 else []

    async def ready() -> bool:
        return rewrite

    async def propose_patch(_text: str, quote: str, **_kwargs: object) -> PatchProposal:
        assert quote == clue
        return PatchProposal(old_text=quote, replacement="regional manager", rationale="Remove the uniqueness.")

    _fake_lab(monkeypatch, detect_clues=detect_clues)
    monkeypatch.setattr(controller.anonymizer, "ready", ready)
    monkeypatch.setattr(controller.anonymizer, "propose_patch", propose_patch)
    with TestClient(app) as client:
        document = f"Mara Voss served as the {clue} before writing the report."
        session_id = client.post("/api/sessions", json={"text": document}).json()["session_id"]
        base = f"/api/sessions/{session_id}"
        assert client.post(f"{base}/confirm", json={
            "subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report",
        }).status_code == 200
        run = client.post(f"{base}/runs")
        events = parse_sse_payload(run.text)
        if rewrite:
            assert [item["phase"] for item in events] == ["patch_accepted", "run_passed"]
            assert events[-1]["receipt"]["claims"]["tiers"][2]["version"].endswith(MODEL_VERSION)
            assert events[-1]["candidate"]["text"].endswith("the regional manager before writing the report.")
        else:
            assert events[-1]["phase"] == "run_blocked"
            assert events[-1]["tiers"][2]["findings"] == 1
            assert events[-1]["tiers"][2]["status"] == "hold"


def test_rejected_local_proposal_does_not_skip_later_clues(monkeypatch: pytest.MonkeyPatch) -> None:
    first, second = "first regional director", "sole district manager"
    attempted: list[str] = []

    def detect_clues(text: str) -> list[tuple[int, int, str, float]]:
        return [(text.index(clue), text.index(clue) + len(clue), "role", 0.99)
                for clue in (first, second) if clue in text]

    async def ready() -> bool:
        return True

    async def propose_patch(_text: str, quote: str, **_kwargs: object) -> PatchProposal:
        attempted.append(quote)
        if quote == first:
            raise RuntimeError("Both bounded proposals were rejected")
        return PatchProposal(old_text=quote, replacement="manager", rationale="Generalize the role.")

    _fake_lab(monkeypatch, detect_clues=detect_clues)
    monkeypatch.setattr(controller.anonymizer, "ready", ready)
    monkeypatch.setattr(controller.anonymizer, "propose_patch", propose_patch)
    with TestClient(app) as client:
        text = f"Mara Voss served as the {first} and the {second} before writing and distributing the report."
        session_id = client.post("/api/sessions", json={"text": text}).json()["session_id"]
        base = f"/api/sessions/{session_id}"
        assert client.post(f"{base}/confirm", json={
            "subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report",
        }).status_code == 200
        events = parse_sse_payload(client.post(f"{base}/runs").text)

    assert attempted[:2] == [first, second]
    assert [event["phase"] for event in events] == [
        "patch_rejected", "patch_accepted", "patch_rejected", "run_blocked",
    ]
    accepted, held = events[1], events[-1]
    assert accepted["phase"] == "patch_accepted"
    assert second not in accepted["candidate"]["text"]
    assert held["phase"] == "run_blocked"
    assert held["tiers"][2]["findings"] == 1


def test_requested_l4_missing_key_is_a_hold_not_a_local_clearance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(controller.attacker, "_client", None)
    with TestClient(app) as client:
        document = "Mara Voss wrote a report about the delay last month."
        session_id = client.post("/api/sessions", json={"text": document}).json()["session_id"]
        base = f"/api/sessions/{session_id}"
        assert client.post(f"{base}/confirm", json={
            "subject": {"canonical_identity": "Mara Voss"},
            "task": "Summarize the report",
            "allow_remote": True,
        }).status_code == 200
        events = parse_sse_payload(client.post(f"{base}/runs").text)
        assert events[-1]["phase"] == "run_blocked"
        assert events[-1]["reason"] == "attacker_unavailable"
        assert events[-1]["calls_used"] == 0
        assert events[-1]["tiers"][-1]["status"] == "unavailable"


@pytest.mark.parametrize("anonymity", [4.99, 5.0])
def test_remote_receives_only_sanitized_text_after_a_passing_local_roster(
    monkeypatch: pytest.MonkeyPatch, anonymity: float,
) -> None:
    phases = []

    async def attack(envelope: SanitizedEnvelope) -> AttackResult:
        phases.append(envelope.phase)
        assert "Mara Voss" not in envelope.model_dump_json()
        assert "private roster profile" not in envelope.model_dump_json()
        return AttackResult(returned_model="gpt-5.6-sol", hypotheses=[], latency_ms=0)

    names = ["Owen Reed", "Willa Reed", "Dina Park", "Leah Park", "Lara Ross", "Mara Voss"]
    def rank_roster(_text: str, _roster: object) -> SimpleNamespace:
        return SimpleNamespace(
            ranked=[(name, 1 / len(names)) for name in names], anonymity_set_size=anonymity, scored_by_model=6,
        )

    _fake_lab(monkeypatch, detect_clues=lambda _text: [], rank_roster=rank_roster)
    monkeypatch.setattr(type(controller.attacker), "ready", property(lambda _self: True))
    monkeypatch.setattr(controller.attacker, "attack", attack)
    with TestClient(app) as client:
        document = "Mara Voss wrote a report about the delay last month."
        session_id = client.post("/api/sessions", json={"text": document}).json()["session_id"]
        base = f"/api/sessions/{session_id}"
        assert client.post(f"{base}/confirm", json={
            "subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report", "allow_remote": True,
        }).status_code == 200
        assert client.put(f"{base}/roster", json={
            "format": "csv",
            "text": "identity,profile\n" + "\n".join(f"{name},private roster profile" for name in names),
        }).status_code == 200
        terminal = parse_sse_payload(client.post(f"{base}/runs").text)[-1]
        if anonymity < 5:
            assert terminal["phase"] == "run_blocked"
            assert terminal["reason"] == "local_risk"
            assert terminal["tiers"][-2]["status"] == "hold"
            assert terminal["tiers"][-2]["subject_rank"] == 6
            assert not phases
            return
        assert terminal["phase"] == "run_passed"
        assert terminal["tiers"][-2]["subject_rank"] == 6
        assert terminal["tiers"][-2]["status"] == "pass"
        assert terminal["receipt"]["claims"]["tiers"][-2]["version"].endswith(f"/top5-k5/{MODEL_VERSION}")
        assert terminal["tiers"][-1]["status"] == "pass"
        assert phases == ["discovery", "holdout"]


def test_validation_error_never_echoes_input() -> None:
    with TestClient(app) as client:
        response = client.post("/api/sessions", json={"text": ["private patient note"]})
    assert response.status_code == 422
    assert response.json()["reason"] == "invalid_request"
    assert "private patient note" not in response.text


def test_contextual_employer_is_an_organization_surrogate_and_restores_exactly() -> None:
    document = (
        "Case note. Jordan Okafor, route-analytics lead at Harborline Freight in Chicago, returned from parental "
        "leave on 3 February 2026."
    )
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": document}).json()
        harborline = [item for item in created["identifier_candidates"] if item["value"] == "Harborline Freight"]
        assert [item["label"] for item in harborline] == ["Organization"]
        assert "Harborline Freight" not in [
            item["value"] for item in created["identifier_candidates"] if item["label"] == "Person"
        ]

        confirmed = client.post(
            f"/api/sessions/{created['session_id']}/confirm",
            json={
                "subject": {"canonical_identity": "Jordan Okafor", "aliases": []},
                "identifiers": ["Harborline Freight"],
                "pins": [],
                "task": "Review the leave chronology and preserve the employer relationship.",
            },
        )
        assert confirmed.status_code == 200
        sanitized = confirmed.json()["candidate"]["text"]
        surrogate_match = re.search(r"lead at ([A-Z][a-z]+ Freight) in Chicago", sanitized)
        assert surrogate_match is not None
        assert surrogate_match.group(1) != "Harborline Freight"

        restored = client.post(
            f"/api/sessions/{created['session_id']}/restore",
            json={"text": sanitized},
        ).json()
        assert restored["restored_text"] == document
        assert restored["restored_count"] == 2
        diagnostic_keys = ("missing_tokens", "duplicated_tokens", "mutated_tokens", "unknown_tokens")
        assert not any(restored[key] for key in diagnostic_keys)


def test_address_recognizer_stops_at_real_address_boundaries() -> None:
    document = (
        "Case note. Jordan Okafor, route-analytics lead at Harborline Freight in Chicago, now lives at "
        "742 Cedar Avenue, Portland, OR 97205. He returned on 20 February and reported it to HR on 2 March. "
        "His email is jordan.okafor@example.com."
    )
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": document}).json()
    addresses = [item["value"] for item in created["identifier_candidates"] if item["label"] == "Address"]
    assert addresses == ["742 Cedar Avenue, Portland, OR 97205"]
    assert "Cedar Avenue" not in [
        item["value"] for item in created["identifier_candidates"] if item["label"] == "Person"
    ]


def test_confirmation_requires_a_real_downstream_task() -> None:
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": "Mara Voss wrote a report."}).json()
        response = client.post(
            f"/api/sessions/{created['session_id']}/confirm",
            json={
                "subject": {"canonical_identity": "Mara Voss", "aliases": []},
                "identifiers": [],
                "pins": [],
            },
        )
    assert response.status_code == 422


@pytest.mark.parametrize("fake_identifier", ["$612.00", "14 June 2026", "40 mg"])
def test_confirmation_rejects_task_facts_submitted_as_arbitrary_identifiers(fake_identifier: str) -> None:
    document = (
        "Mara Voss prepared the English review on 14 June 2026. The invoice was $612.00, and the "
        "clinical note records 40 mg every other week. Keep each amount, date, and dose exact."
    )
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": document}).json()
        response = client.post(
            f"/api/sessions/{created['session_id']}/confirm",
            json={
                "subject": {"canonical_identity": "Mara Voss", "aliases": []},
                "identifiers": [fake_identifier],
                "pins": [],
                "task": "Review the amount, date, and dose without changing any of them.",
            },
        )
    assert response.status_code == 422
    assert "local identifier suggestions" in response.json()["detail"]


@pytest.mark.parametrize("fake_alias", ["$612.00", "14 June 2026", "40 mg"])
def test_confirmation_rejects_task_facts_submitted_as_subject_aliases(fake_alias: str) -> None:
    document = (
        "Mara Voss prepared the English review on 14 June 2026. The invoice was $612.00, and the "
        "clinical note records 40 mg every other week. Keep each amount, date, and dose exact."
    )
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": document}).json()
        response = client.post(
            f"/api/sessions/{created['session_id']}/confirm",
            json={
                "subject": {"canonical_identity": "Mara Voss", "aliases": [fake_alias]},
                "identifiers": [],
                "pins": [],
                "task": "Review the amount, date, and dose without changing any of them.",
            },
        )
    assert response.status_code == 422
    assert "alias must be name-like" in response.json()["detail"]


def test_confirmation_rejects_an_arbitrary_role_as_the_protected_subject() -> None:
    document = "Mara Voss serves as Director. Preserve the exact role while reviewing this English agreement."
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": document}).json()
        response = client.post(
            f"/api/sessions/{created['session_id']}/confirm",
            json={
                "subject": {"canonical_identity": "Director", "aliases": []},
                "identifiers": [],
                "pins": [],
                "task": "Review the agreement and preserve the exact role.",
            },
        )
    assert response.status_code == 422
    assert "local person suggestions" in response.json()["detail"]


def test_confirmation_rejects_non_english_document_and_task() -> None:
    with TestClient(app) as client:
        created = client.post(
            "/api/sessions",
            json={"text": "María López redactó el informe y mantuvo la cronología exacta para la revisión."},
        ).json()
        response = client.post(
            f"/api/sessions/{created['session_id']}/confirm",
            json={
                "subject": {"canonical_identity": "María López", "aliases": []},
                "identifiers": [],
                "pins": [],
                "task": "Resume quién hizo qué y cuándo.",
            },
        )
    assert response.status_code == 422
    assert response.json()["detail"] == "Admissible currently supports English documents and tasks only."


def test_cross_origin_state_change_is_rejected_before_the_controller_runs() -> None:
    """A loopback API is still reachable by any page in the user's browser.

    CORS only withholds the access-control header from the response; it does not stop the request
    being processed. `/runs` takes no body, so it is a CORS "simple" request (no preflight) and is
    not covered by strict-content-type validation either. It also spends the API budget and runs
    the live attack, so it is the one that must not be drivable cross-origin.
    """
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": "Case note. Jordan Okafor reported it to HR."}).json()
        session_id = created["session_id"]

        hostile = client.post(
            f"/api/sessions/{session_id}/runs",
            headers={"Origin": "https://evil.example"},
        )
        assert hostile.status_code == 403
        assert hostile.json()["detail"] == "Cross-origin request rejected."

        # The legitimate frontend origin is unaffected, and so is a non-browser caller with no
        # Origin at all (curl, the test client, local tooling). The loopback bind guards those
        # callers, and rejecting them would break local use for no security gain.
        for headers in ({"Origin": "http://127.0.0.1:5173"}, {}):
            allowed = client.post(f"/api/sessions/{session_id}/confirm", json={}, headers=headers)
            assert allowed.status_code != 403


def test_baseline_security_headers_are_present() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_restore_rejects_payloads_larger_than_a_pasted_document() -> None:
    with TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": "Case note. Jordan Okafor reported it."}).json()
        oversized = client.post(
            f"/api/sessions/{created['session_id']}/restore",
            json={"text": "x" * 12_001},
        )
        assert oversized.status_code == 422
