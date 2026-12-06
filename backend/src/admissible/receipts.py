from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import BaseModel

from admissible.models import ReleaseClaims, ReleaseReceipt


class ReceiptPlatformUnsupported(OSError):
    def __init__(self) -> None:
        super().__init__("Receipt signing is supported on macOS and Linux only.")


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")


def _canonical_model(value: BaseModel) -> bytes:
    return _canonical(value.model_dump(mode="json"))


def _key_path() -> Path:
    if path := os.environ.get("ADMISSIBLE_SIGNING_KEY"):
        return Path(path).expanduser()
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return state / "admissible" / "receipt.ed25519"


def _read_key(path: Path) -> Ed25519PrivateKey:
    with path.open("rb") as handle:
        mode = os.fstat(handle.fileno()).st_mode
        if not stat.S_ISREG(mode) or (os.name == "posix" and mode & 0o077):
            raise PermissionError("The signing key must be a private regular file.")
        return Ed25519PrivateKey.from_private_bytes(handle.read(33))


def _key(path: Path, *, create: bool) -> Ed25519PrivateKey:
    if os.name != "posix":
        raise ReceiptPlatformUnsupported
    try:
        return _read_key(path)
    except FileNotFoundError:
        if not create:
            raise
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    with NamedTemporaryFile(dir=path.parent) as pending:
        pending.write(key.private_bytes_raw())
        pending.flush()
        os.fsync(pending.fileno())
        try:
            os.link(pending.name, path)
        except FileExistsError:
            pass
    return _read_key(path)


def prepare_signing_key() -> None:
    if os.name != "posix":
        raise ReceiptPlatformUnsupported
    _key(_key_path(), create=True)


def sign_receipt(claims: ReleaseClaims) -> ReleaseReceipt:
    signature = _key(_key_path(), create=True).sign(_canonical_model(claims))
    return ReleaseReceipt(claims=claims, signature=signature.hex())


def receipt_json(receipt: ReleaseReceipt) -> bytes:
    return _canonical_model(receipt)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Receipt contains duplicate fields.")
        result[key] = value
    return result


def verify_receipt(data: bytes, candidate: bytes | None = None) -> ReleaseReceipt:
    if len(data) > 32_768:
        raise ValueError("Receipt is too large.")
    try:
        raw = json.loads(data, object_pairs_hook=_unique_object)
    except RecursionError:
        raise ValueError("Receipt is not valid JSON.") from None
    receipt = ReleaseReceipt.model_validate(raw, strict=True)
    if _canonical(raw) != receipt_json(receipt):
        raise ValueError("Receipt does not match the canonical schema.")
    try:
        _read_key(_key_path()).public_key().verify(
            bytes.fromhex(receipt.signature), _canonical_model(receipt.claims),
        )
    except InvalidSignature:
        raise ValueError("Receipt signature is invalid.") from None
    if candidate is not None and hashlib.sha256(candidate).hexdigest() != receipt.claims.candidate_sha256:
        raise ValueError("Candidate does not match the receipt.")
    return receipt
