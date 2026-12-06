from __future__ import annotations

import errno
import hashlib
import os
import socket
import stat
from dataclasses import asdict

from admissible.models import ProtectedSubject, RosterEntry
from admissible.privacy import candidate_from_text
from admissible.receipts import _key, _key_path
from admissible.services.ollama import OllamaAnonymizer
from admissible.sessions import Session
from admissible.tiers import TierRegistry


def _port_status(port: int) -> str:
    if not 1 <= port <= 65535:
        return "invalid_port"
    try:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", port))
    except OSError as exc:
        return "in_use" if exc.errno == errno.EADDRINUSE else "unavailable"
    return "available"


def _signing_key_status() -> dict[str, str]:
    if os.name != "posix":
        return {"status": "unsupported"}
    path = _key_path()
    try:
        metadata = path.stat()
        mode = oct(stat.S_IMODE(metadata.st_mode))
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size != 32:
            return {"status": "invalid"}
        if metadata.st_mode & 0o077:
            return {"status": "insecure_permissions", "permissions": mode}
        public_key = _key(path, create=False).public_key().public_bytes_raw()
    except FileNotFoundError:
        return {"status": "missing"}
    except (OSError, ValueError):
        return {"status": "unreadable"}
    return {
        "status": "ready",
        "permissions": mode,
        "public_key_sha256": hashlib.sha256(public_key).hexdigest(),
    }


async def diagnose(port: int) -> tuple[dict[str, object], int]:
    anonymizer = OllamaAnonymizer()
    ollama = await anonymizer.readiness()
    text = "The project lead reviewed a quarterly report."
    session = Session(
        "doctor", text, subject=ProtectedSubject(canonical_identity="Taylor Example"),
        roster=(
            RosterEntry(identity="Taylor Example", profile="The project lead reviewed a quarterly report."),
            RosterEntry(identity="Morgan Example", profile="The analyst attended the monthly meeting."),
        ),
    )
    candidate = candidate_from_text(text, original_text=text, pass_number=0, parent_sha256=None)
    outcomes, _ = TierRegistry().assess(session, candidate)
    tiers = {
        row.tier: {"version": row.version, "available": row.status in {"pass", "hold"}}
        for row in outcomes if row.tier != "L0"
    }
    port_status = _port_status(port)
    signing = _signing_key_status()
    key_present = bool(os.getenv("OPENAI_API_KEY"))
    if port_status != "available" or signing["status"] not in {"missing", "ready"}:
        status, code = "blocked", 1
    elif not all(item["available"] for item in tiers.values()) or not key_present or (
        ollama.status != "ready" or ollama.digest is None or signing["status"] == "missing"
    ):
        status, code = "degraded", 2
    else:
        status, code = "ready", 0
    return {
        "schema_version": "admissible-doctor.v1",
        "status": status,
        "openai_key_present": key_present,
        "ollama": {"model": anonymizer.model, **asdict(ollama)},
        "tiers": tiers,
        "port": {"number": port, "status": port_status},
        "signing_key": signing,
    }, code
