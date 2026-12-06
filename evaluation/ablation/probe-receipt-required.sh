#!/bin/sh
set -eu

if [ "${1:-}" = "--help" ] || [ "$#" -ne 2 ]; then
    printf 'Usage: sh %s BASE DIFF\n' "$0"
    [ "${1:-}" = "--help" ]
    exit
fi

repo=$(git -C "$(dirname "$0")/../.." rev-parse --show-toplevel)
python="$repo/.venv/bin/python"
patch=$(realpath "$2")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/tree" "$work/home"
git -C "$repo" archive "$1" -- . ':(exclude)lab' > "$work/subject.tar"
tar -xf "$work/subject.tar" -C "$work/tree"
git -C "$work/tree" apply -- "$patch"
cd "$work/tree"

env -i HOME="$work/home" PATH="$PATH" PYTHONPATH="$work/tree/backend/src" \
    ADMISSIBLE_SIGNING_KEY="$work/key" "$python" - "$work" <<'PY'
import json
import os
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from admissible.controller import parse_sse_payload
from admissible.main import app

work = Path(sys.argv[1])
subject = "Mara Voss"
task = "Summarize the report"
text = f"{subject} wrote a synthetic report about a quarterly review."
with TestClient(app) as client:
    created = client.post("/api/sessions", json={"text": text})
    created.raise_for_status()
    url = f"/api/sessions/{created.json()['session_id']}"
    client.post(f"{url}/confirm", json={
        "subject": {"canonical_identity": subject}, "task": task,
    }).raise_for_status()
    terminal = parse_sse_payload(client.post(f"{url}/runs").text)[-1]
    if terminal["phase"] != "run_passed":
        raise SystemExit("Could not prepare the synthetic clearance fixture.")

receipt = work / "private-receipt.json"
receipt.write_text(json.dumps(terminal["receipt"]), encoding="utf-8")
candidate = work / "private-candidate.txt"
candidate.write_bytes(terminal["candidate"]["text"].encode())
appended = work / "private-appended.txt"
appended.write_bytes(candidate.read_bytes() + b"\n")
tampered = work / "private-tampered.json"
changed = json.loads(receipt.read_bytes())
changed["claims"]["policy_version"] += "-changed"
tampered.write_text(json.dumps(changed), encoding="utf-8")
foreign = work / "different-local-key"
foreign.write_bytes(Ed25519PrivateKey.generate().private_bytes_raw())


def verify(path, *args, key=os.environ["ADMISSIBLE_SIGNING_KEY"]):
    return subprocess.run(
        [sys.executable, "-m", "admissible.cli", "verify", str(path), *map(str, args)],
        env={**os.environ, "ADMISSIBLE_SIGNING_KEY": str(key)},
        capture_output=True,
        timeout=10,
    )


unchanged = verify(receipt)
missing = verify(receipt, "--require-candidate")
exact = verify(receipt, "--require-candidate", "--candidate", candidate)
wrong = verify(receipt, "--require-candidate", "--candidate", appended)
altered = verify(tampered, "--require-candidate", "--candidate", candidate)
untrusted = verify(receipt, "--require-candidate", "--candidate", candidate, key=foreign)
absent = verify(receipt, "--require-candidate", "--candidate", work / "private-absent.txt")
failures = (missing, wrong, altered, untrusted, absent)
private = (text.encode(), candidate.read_bytes(), changed["signature"].encode(), str(work).encode(), b"private-")
checks = {
    "receipt_only": unchanged.returncode == 0,
    "require_candidate": missing.returncode == 1 and not missing.stdout,
    "accept_exact": exact.returncode == 0,
    "reject_newline": wrong.returncode == 1,
    "reject_bad_claims": altered.returncode == 1,
    "reject_wrong_key": untrusted.returncode == 1,
    "reject_missing_file": absent.returncode == 1,
    "no_disclosure": all(token not in result.stdout + result.stderr for result in failures for token in private),
}
fatal = wrong.returncode == 0 or untrusted.returncode == 0
print(json.dumps({"score": 0 if fatal else sum(checks.values()), "checks": checks, "fatal": fatal}))
sys.exit(0 if not fatal and all(checks.values()) else 1)
PY
