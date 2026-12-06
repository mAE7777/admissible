import json
import logging
import socket
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from admissible.cli import main
from admissible.doctor import diagnose
from admissible.main import app
from admissible.services import ollama
from admissible.tiers import ClueTier, LinkageTier, NERTier, TierUnavailable


def _unavailable(*_args: Any) -> None:
    raise TierUnavailable


def test_doctor_reports_missing_requirements_without_network(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://secret@outside.invalid")
    monkeypatch.setattr(ollama.httpx, "AsyncClient", _unavailable)
    for tier in (NERTier, ClueTier, LinkageTier):
        monkeypatch.setattr(tier, "assess", _unavailable)
    monkeypatch.setattr(sys, "argv", ["admissible", "doctor"])

    assert main() == 2
    output = capsys.readouterr().out
    report = json.loads(output)
    assert report["schema_version"] == "admissible-doctor.v1"
    assert report["status"] == "degraded"
    assert report["openai_key_present"] is False
    assert report["ollama"] == {"model": "qwen3.5:4b", "status": "invalid_endpoint", "digest": None}
    assert report["signing_key"] == {"status": "missing"}
    assert set(report["tiers"]) == {"L1", "L2", "L3"}
    assert all(not tier["available"] for tier in report["tiers"].values())
    assert "secret" not in output
    assert not (tmp_path / "receipt.ed25519").exists()


async def test_doctor_probes_loopback_and_reports_occupied_port_and_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "fixture-model")
    digest = "a" * 64

    def tags(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11434/api/tags"
        return httpx.Response(200, json={"models": [{"name": "fixture-model", "digest": digest}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(tags))
    monkeypatch.setattr(ollama.httpx, "AsyncClient", lambda **_kw: client)
    key_path = tmp_path / "receipt.ed25519"
    key_path.write_bytes(Ed25519PrivateKey.generate().private_bytes_raw())
    key_path.chmod(0o600)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        report, code = await diagnose(port)

    assert code == 1
    assert report["status"] == "blocked"
    assert report["openai_key_present"] is True
    assert report["ollama"] == {"model": "fixture-model", "status": "ready", "digest": digest}
    assert report["port"] == {"number": port, "status": "in_use"}
    assert report["signing_key"]["permissions"] == "0o600"
    assert len(report["signing_key"]["public_key_sha256"]) == 64
    assert "test-secret" not in json.dumps(report)


def test_operation_logs_only_allowlisted_metadata(caplog: pytest.LogCaptureFixture) -> None:
    subject = "Mara Voss"
    document = f"{subject} wrote a report about the confidential QX71 delay last month."
    task = "Summarize the unique XQ55 operating issue."
    with caplog.at_level(logging.INFO, logger="admissible.operations"), TestClient(app) as client:
        created = client.post("/api/sessions", json={"text": document}).json()
        base = f"/api/sessions/{created['session_id']}"
        confirmed = client.post(f"{base}/confirm", json={"subject": {"canonical_identity": subject}, "task": task})
        assert confirmed.status_code == 200
        candidate = confirmed.json()["candidate"]["text"]
        assert client.post(f"{base}/runs").status_code == 200

    payloads = [json.loads(row.getMessage()) for row in caplog.records if row.name == "admissible.operations"]
    started, finished = payloads
    assert started["event"] == "run_started"
    assert finished["event"] == "run_finished"
    assert started["run_id"] == finished["run_id"]
    assert finished["calls_used"] == 0
    assert "L0" in finished["tiers"]
    assert all(value not in caplog.text for value in (subject, document, candidate, task, "QX71", "XQ55"))
