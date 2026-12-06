from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from admissible_local import integrity


def test_verifies_extracted_files_and_detects_replaced_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setenv("ADMISSIBLE_MODEL_DIR", str(tmp_path))
    model = tmp_path / "l2" / "model.onnx"
    model.parent.mkdir()
    content = b"verified"
    model.write_bytes(content)
    archive = "a" * 64
    monkeypatch.setattr(integrity, "_manifest", lambda: (
        {"l2": {"l2/model.onnx": hashlib.sha256(content).hexdigest()}},
        {integrity.ASSETS["l2"]: archive},
    ))
    assert integrity.verified_model_version("l2") == f"models-v0.2/sha256:{archive}"
    model.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        integrity.verified_model_version("l2")
    model.unlink()
    with pytest.raises(ValueError, match="incomplete"):
        integrity.verified_model_version("l2")
