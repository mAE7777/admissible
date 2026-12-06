from __future__ import annotations

import argparse
import sys
from pathlib import Path

from admissible.receipts import verify_receipt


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


def main() -> int:
    parser = argparse.ArgumentParser(prog="admissible")
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify", help="verify a receipt with the trusted local signing key")
    verify.add_argument("receipt", type=Path)
    verify.add_argument("--candidate", type=Path, help="also verify the exact candidate file bytes")
    args = parser.parse_args()
    return verify_file(args.receipt, args.candidate)


if __name__ == "__main__":
    raise SystemExit(main())
