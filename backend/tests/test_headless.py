from __future__ import annotations

import json
import os
import subprocess  # noqa: S404
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from admissible.main import app

DOCUMENT = "Mara Voss wrote a report about the delay last month."
TASK = "Summarize the report"


def test_cli_clear_hold_and_error_exit_codes(tmp_path: Path) -> None:
    document = tmp_path / "document.txt"
    command = [sys.executable, "-m", "admissible.cli", "check", str(document),
               "--subject", "Mara Voss", "--task", TASK]
    document.write_text(DOCUMENT)
    cleared = subprocess.run(command, capture_output=True, text=True, check=False, timeout=20)  # noqa: S603
    assert cleared.returncode == 0, cleared.stderr
    release = json.loads(cleared.stdout)
    assert release["outcome"] == "cleared"
    assert "Mara Voss" not in release["cleared_text"]
    assert release["receipt"]["claims"]["limits"]["remote_attempts_used"] == 0
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps(release["receipt"]))
    cleared_file = tmp_path / "cleared.txt"
    cleared_file.write_bytes(release["cleared_text"].encode("utf-8"))
    verify = [sys.executable, "-m", "admissible.cli", "verify", str(receipt), "--candidate", str(cleared_file)]
    verified = subprocess.run(verify, capture_output=True, text=True, check=False, timeout=20)  # noqa: S603
    assert verified.returncode == 0, verified.stderr
    roster = tmp_path / "roster.csv"
    roster.write_text("identity,profile\nLee Park,private detail")
    blocked = subprocess.run(  # noqa: S603
        [*command, "--roster", str(roster)], capture_output=True, text=True, check=False, timeout=20,
    )
    assert blocked.returncode == 2, blocked.stderr
    hold = json.loads(blocked.stdout)
    assert hold["reason"] == "tier_unavailable"
    assert "cleared_text" not in hold and "receipt" not in hold
    document.unlink()
    failed = subprocess.run(command, capture_output=True, text=True, check=False, timeout=20)  # noqa: S603
    assert failed.returncode == 1
    assert json.loads(failed.stdout)["reason"] == "invalid_request"


async def test_mcp_stdio_checks_restores_and_verifies() -> None:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "admissible.cli", "mcp"],
        env={"ADMISSIBLE_SIGNING_KEY": os.environ["ADMISSIBLE_SIGNING_KEY"]},
    )
    async with stdio_client(parameters) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        assert {tool.name for tool in (await client.list_tools()).tools} == {"check", "restore", "verify"}
        response = await client.call_tool("check", {"text": DOCUMENT, "subject": "Mara Voss", "task": TASK})
        assert not response.isError
        release = response.structuredContent
        assert release is not None and release["outcome"] == "cleared"
        assert "Mara Voss" not in release["cleared_text"]
        args = {"receipt": release["receipt"], "candidate": release["cleared_text"]}
        verified = await client.call_tool("verify", args)
        assert not verified.isError and verified.structuredContent
        assert verified.structuredContent["valid"] is True
        tampered = await client.call_tool("verify", {**args, "candidate": args["candidate"] + "!"})
        assert tampered.isError and tampered.structuredContent == {"valid": False, "reason": "invalid_receipt"}
        restored = await client.call_tool("restore", {
            "session_id": release["session_id"], "text": release["cleared_text"],
        })
        assert not restored.isError and restored.structuredContent
        assert restored.structuredContent["restored_text"] == DOCUMENT
        bad = await client.call_tool("check", {"text": ["private document"], "subject": "Mara Voss", "task": TASK})
        assert bad.isError and bad.structuredContent == {"reason": "invalid_request"}
        assert "private document" not in bad.content[0].model_dump_json()


async def test_mcp_verifies_its_own_release_when_surrogates_expand_text() -> None:
    prefix = "Mara Voss wrote a report. Contact x@y.co with questions. "
    text = prefix + ("information " * 1100)[:12_000 - len(prefix)]
    parameters = StdioServerParameters(
        command=sys.executable, args=["-m", "admissible.cli", "mcp"],
        env={"ADMISSIBLE_SIGNING_KEY": os.environ["ADMISSIBLE_SIGNING_KEY"]},
    )
    async with stdio_client(parameters) as (read, write), ClientSession(read, write) as client:
        await client.initialize()
        response = await client.call_tool("check", {"text": text, "subject": "Mara Voss", "task": TASK})
        release = response.structuredContent
        assert release is not None and release["outcome"] == "cleared"
        candidate = release["cleared_text"]
        assert len(text) == 12_000 < len(candidate)
        verified = await client.call_tool("verify", {"receipt": release["receipt"], "candidate": candidate})
        assert not verified.isError and verified.structuredContent["valid"] is True


def test_cli_document_limit_is_applied_after_normalization(tmp_path: Path) -> None:
    prefix = "Mara Voss wrote a report at the café.\n"
    pad = ("The report describes a delay in the project and how the team resolved it. " * 200)[:12_000 - len(prefix)]
    text = prefix.replace("é", "e\u0301").replace("\n", "\r\n") + pad
    path = tmp_path / "document.txt"
    path.write_bytes(text.encode())
    command = [sys.executable, "-m", "admissible.cli", "check", str(path), "--subject", "Mara Voss", "--task", TASK]
    accepted = subprocess.run(command, capture_output=True, text=True, check=False, timeout=20)  # noqa: S603
    assert accepted.returncode == 0, accepted.stdout
    path.write_bytes((text + "x").encode())
    rejected = subprocess.run(command, capture_output=True, text=True, check=False, timeout=20)  # noqa: S603
    assert rejected.returncode == 1
    assert json.loads(rejected.stdout)["reason"] == "invalid_request"


def test_same_origin_requests_work_at_the_serve_address() -> None:
    origin = "http://127.0.0.1:8787"
    with TestClient(app, base_url=origin) as client:
        body = {"text": DOCUMENT}
        assert client.post("/api/sessions", json=body, headers={"Origin": origin}).status_code == 200
        other_origin = client.post("/api/sessions", json=body, headers={"Origin": "https://elsewhere.invalid"})
        assert other_origin.status_code == 403
