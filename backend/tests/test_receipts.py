from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from admissible import doctor, receipts
from admissible.cli import main
from admissible.controller import parse_sse_payload
from admissible.main import app
from admissible.models import ReleaseReceipt
from admissible.receipts import receipt_json, verify_receipt


def _terminal() -> dict[str, object]:
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "text": "Mara Voss wrote a report about the delay last month.",
        }).json()["session_id"]
        base = f"/api/sessions/{session}"
        assert client.post(f"{base}/confirm", json={
            "subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report",
        }).status_code == 200
        return parse_sse_payload(client.post(f"{base}/runs").text)[-1]


def test_release_receipt_binds_the_cleared_candidate_policy_tiers_and_limits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    event = _terminal()
    assert event["phase"] == "run_passed"
    candidate = event["candidate"]
    assert isinstance(candidate, dict)
    candidate_bytes = candidate["text"].encode("utf-8")
    receipt = ReleaseReceipt.model_validate(event["receipt"])
    assert receipt.claims.candidate_sha256 == hashlib.sha256(candidate_bytes).hexdigest()
    assert receipt.claims.policy_version.startswith("admissible-core.")
    assert [tier.model_dump() for tier in receipt.claims.tiers] == event["tiers"]
    assert receipt.claims.limits.remote_attempts_max == 8
    assert receipt.claims.limits.remote_attempts_used == 0
    assert b"Mara Voss" not in receipt_json(receipt)
    assert b"Summarize the report" not in receipt_json(receipt)
    candidate_path = tmp_path / "candidate.txt"
    candidate_path.write_bytes(candidate_bytes)
    receipt_path = tmp_path / "receipt.json"
    receipt_path.write_bytes(receipt_json(receipt))
    monkeypatch.setattr(sys, "argv", [
        "admissible", "verify", str(receipt_path), "--candidate", str(candidate_path),
    ])
    assert main() == 0
    assert verify_receipt(json.dumps(event["receipt"], indent=2).encode()) == receipt
    candidate_path.write_bytes(candidate_bytes + b"\n")
    assert main() == 1
    candidate_path.write_bytes(candidate_bytes)
    for key, value in (("policy_version", "altered"), ("tiers", []), ("candidate_sha256", "0" * 64)):
        claims = {**receipt.claims.model_dump(mode="json"), key: value}
        receipt_path.write_text(json.dumps({"claims": claims, "signature": receipt.signature}))
        assert main() == 1
    receipt_path.write_bytes(receipt_json(receipt))
    monkeypatch.setenv("ADMISSIBLE_SIGNING_KEY", str(tmp_path / "different-key"))
    assert main() == 1
    assert _terminal()["phase"] == "run_passed"
    assert main() == 1


def test_signing_failure_holds_without_issuing_a_receipt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("ADMISSIBLE_SIGNING_KEY", str(tmp_path))
    event = _terminal()
    assert (event["phase"], event["reason"], event["receipt"]) == ("run_blocked", "receipt_unavailable", None)


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permission bits")
@pytest.mark.parametrize("mode", [0o640, 0o604])
def test_signing_holds_if_private_key_permissions_are_insecure(tmp_path: Path, mode: int) -> None:
    assert _terminal()["phase"] == "run_passed"
    key = tmp_path / "receipt.ed25519"
    key.chmod(mode)
    event = _terminal()
    assert (event["phase"], event["reason"], event["receipt"]) == ("run_blocked", "receipt_unavailable", None)


@pytest.mark.skipif(os.name != "posix", reason="Simulates Windows mode bits on POSIX")
def test_non_posix_mode_bits_do_not_block_signing_or_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = _terminal()
    receipt = ReleaseReceipt.model_validate(event["receipt"])
    key = tmp_path / "receipt.ed25519"
    key.chmod(0o666)
    with monkeypatch.context() as platform:
        platform.setattr(receipts, "_key_path", lambda: key)
        platform.setattr(doctor, "_key_path", lambda: key)
        platform.setattr(os, "name", "nt")
        signed = receipts.sign_receipt(receipt.claims)
        verified = verify_receipt(receipt_json(signed))
        diagnostic = doctor._signing_key_status()

    assert verified == receipt
    assert diagnostic["status"] == "ready"
