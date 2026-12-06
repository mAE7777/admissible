from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Never

from admissible.operational_log import configure
from admissible.receipts import verify_receipt

DEFAULT_PORT = 8787


class CLIParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.print_usage(sys.stderr)
        self.exit(1, "Invalid command arguments. Run admissible --help.\n")


def verify_file(receipt_path: Path, candidate_path: Path | None) -> int:
    try:
        receipt = verify_receipt(
            receipt_path.read_bytes(), candidate_path.read_bytes() if candidate_path is not None else None,
        )
    except (OSError, ValueError):
        print("Receipt verification failed.", file=sys.stderr)
        return 1
    print(f"Verified {receipt.claims.candidate_sha256}")
    return 0


def _read_utf8(path: Path, byte_limit: int) -> str:
    with path.open("rb") as handle:
        data = handle.read(byte_limit + 1)
    if len(data) > byte_limit:
        raise ValueError("File is too large.")
    return data.decode("utf-8")


def check_file(path: Path, subject: str, task: str, roster_path: Path | None, allow_remote: bool) -> int:
    from admissible.models import RosterUpload
    from admissible.sessions import SessionStore
    from admissible.workflow import CheckInput, CheckResult, check, create_controller

    try:
        roster = None
        if roster_path is not None:
            suffix = roster_path.suffix.lower()
            if suffix not in {".csv", ".json"}:
                raise ValueError("The roster must be CSV or JSON.")
            roster = RosterUpload(format="csv" if suffix == ".csv" else "json", text=_read_utf8(roster_path, 512_000))
        request = CheckInput(
            text=_read_utf8(path, 48_000), subject=subject, task=task, roster=roster, allow_remote=allow_remote,
        )
        result = asyncio.run(check(SessionStore(), create_controller(), request))
    except (OSError, ValueError):
        result = CheckResult(outcome="error", reason="invalid_request")
    print(result.model_dump_json(exclude=result.omitted_fields()))
    return {"cleared": 0, "hold": 2, "error": 1}[result.outcome]


def main() -> int:
    parser = CLIParser(prog="admissible")
    commands = parser.add_subparsers(dest="command")
    verify = commands.add_parser("verify", help="verify a receipt with the trusted local signing key")
    verify.add_argument("receipt", type=Path)
    verify.add_argument("--candidate", type=Path, help="also verify the exact candidate file bytes")
    check = commands.add_parser("check", help="check and, if cleared, sign a local document")
    check.add_argument("file", type=Path)
    check.add_argument("--subject", required=True)
    check.add_argument("--task", required=True)
    check.add_argument("--roster", type=Path)
    check.add_argument("--allow-remote", action="store_true")
    serve = commands.add_parser("serve", help="serve the built UI and API on loopback")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    doctor = commands.add_parser("doctor", help="report local readiness as JSON")
    doctor.add_argument("--port", type=int, default=DEFAULT_PORT)
    commands.add_parser("mcp", help="run the Admissible MCP server over stdio")
    args = parser.parse_args()
    configure()
    if args.command == "verify":
        return verify_file(args.receipt, args.candidate)
    if args.command == "check":
        return check_file(args.file, args.subject, args.task, args.roster, args.allow_remote)
    if args.command == "doctor":
        from admissible.doctor import diagnose

        report, status = asyncio.run(diagnose(args.port))
        print(json.dumps(report))
        return status
    if args.command == "serve":
        from admissible.serve import serve as run_server

        if not 1 <= args.port <= 65535:
            print("Port must be between 1 and 65535.", file=sys.stderr)
            return 1
        try:
            run_server(args.port)
        except FileNotFoundError:
            print("Built UI not found. Build the frontend or install the release wheel.", file=sys.stderr)
            return 1
        return 0
    if args.command == "mcp":
        from admissible.mcp_server import run_stdio

        asyncio.run(run_stdio())
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
