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
from admissible.main import app, controller
from admissible.models import ReleaseReceipt
from admissible.receipts import receipt_json, verify_receipt
from admissible.tiers import ClueTier, LocalAssessment


def _terminal(*, remote_consent: bool = False) -> dict[str, object]:
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "text": "Mara Voss wrote a report about the delay last month.",
        }).json()["session_id"]
        base = f"/api/sessions/{session}"
        assert client.post(f"{base}/confirm", json={
            "subject": {"canonical_identity": "Mara Voss"}, "task": "Summarize the report",
            "allow_remote": remote_consent,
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


@pytest.mark.parametrize("unsupported", [False, True])
@pytest.mark.parametrize("local_hold", [False, True])
def test_signing_preflight_holds_before_remote_attack(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, unsupported: bool, local_hold: bool,
) -> None:
    called = False

    async def attack(*_args: object) -> None:
        nonlocal called
        called = True
        raise AssertionError("Signing must be checked before attacking")

    async def rewrite_readiness() -> bool:
        pytest.fail("Signing must be checked before attempting a rewrite")

    if unsupported:
        def unsupported_platform() -> None:
            with monkeypatch.context() as platform:
                platform.setattr(os, "name", "nt")
                receipts.prepare_signing_key()

        monkeypatch.setattr("admissible.controller.prepare_signing_key", unsupported_platform)
    else:
        monkeypatch.setenv("ADMISSIBLE_SIGNING_KEY", str(tmp_path))
    if local_hold:
        monkeypatch.setattr(ClueTier, "assess", lambda *_: LocalAssessment(("about the delay",)))
    monkeypatch.setattr(controller, "_attack", attack)
    monkeypatch.setattr(controller.anonymizer, "ready", rewrite_readiness)
    event = _terminal(remote_consent=True)
    expected = "local_risk" if local_hold else "receipt_unavailable"
    assert (event["phase"], event["reason"], event["receipt"]) == ("run_blocked", expected, None)
    assert not called


@pytest.mark.skipif(os.name != "posix", reason="Simulates Windows mode bits on POSIX")
def test_non_posix_verifies_receipt_with_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = _terminal()
    receipt = ReleaseReceipt.model_validate(event["receipt"])
    candidate = event["candidate"]
    assert isinstance(candidate, dict)
    key = tmp_path / "receipt.ed25519"
    key.chmod(0o644)
    monkeypatch.setattr(receipts, "_key_path", lambda: key)
    monkeypatch.setattr(os, "name", "nt")
    assert verify_receipt(receipt_json(receipt), candidate["text"].encode("utf-8")) == receipt


@pytest.mark.skipif(os.name != "posix", reason="POSIX file permission bits")
@pytest.mark.parametrize("mode", [0o640, 0o604])
def test_signing_holds_if_private_key_permissions_are_insecure(tmp_path: Path, mode: int) -> None:
    assert _terminal()["phase"] == "run_passed"
    key = tmp_path / "receipt.ed25519"
    key.chmod(mode)
    event = _terminal()
    assert (event["phase"], event["reason"], event["receipt"]) == ("run_blocked", "receipt_unavailable", None)


@pytest.mark.skipif(os.name != "posix", reason="Simulates Windows mode bits on POSIX")
def test_non_posix_refuses_signing_key_and_holds_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = _terminal()
    receipt = ReleaseReceipt.model_validate(event["receipt"])
    key = tmp_path / "receipt.ed25519"
    absent = tmp_path / "must-not-create" / "receipt.ed25519"
    with monkeypatch.context() as platform:
        platform.setattr(os, "name", "nt")
        with pytest.raises(receipts.ReceiptPlatformUnsupported, match="macOS and Linux only"):
            receipts._key(key, create=False)
        with pytest.raises(receipts.ReceiptPlatformUnsupported, match="macOS and Linux only"):
            receipts._key(absent, create=True)
        diagnostic = doctor._signing_key_status()
    assert not absent.parent.exists()
    assert diagnostic["status"] == "unsupported"

    def unsupported_sign(claims: receipts.ReleaseClaims) -> ReleaseReceipt:
        with monkeypatch.context() as platform:
            platform.setattr(receipts, "_key_path", lambda: key)
            platform.setattr(os, "name", "nt")
            return receipts.sign_receipt(claims)

    assert verify_receipt(receipt_json(receipt)) == receipt
    monkeypatch.setattr("admissible.controller.sign_receipt", unsupported_sign)
    held = _terminal()
    assert (held["phase"], held["reason"], held["receipt"]) == ("run_blocked", "receipt_unavailable", None)
    assert "macOS and Linux only" in str(held["detail"])
