"""Download model weights: python -m admissible_local.fetch [DIR] [--only l2|l3] [--source github|hf]."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tarfile
import urllib.request
from pathlib import Path

GITHUB = "https://github.com/mAE7777/admissible/releases/download/models-v0.1/"
HF_REPO = "mAE7777/admissible-local"
ASSETS = {
    "l2": "admissible-l2-v0.1.tar.gz",
    "l3": "admissible-l3-v0.1.tar.gz",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(name: str, dest: Path, source: str) -> Path:
    target = dest / name
    if source == "hf":
        from huggingface_hub import hf_hub_download

        return Path(hf_hub_download(HF_REPO, name, local_dir=dest))
    print("fetching", GITHUB + name)
    urllib.request.urlretrieve(GITHUB + name, target)
    return target


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", nargs="?", default=os.environ.get("ADMISSIBLE_MODEL_DIR", "models"))
    ap.add_argument("--only", choices=sorted(ASSETS))
    ap.add_argument("--source", choices=["github", "hf"], default="github")
    args = ap.parse_args()
    dest = Path(args.dir).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    sums = json.loads((Path(__file__).with_name("SHA256SUMS.json")).read_text())
    for tier, name in ASSETS.items():
        if args.only and tier != args.only:
            continue
        archive = download(name, dest, args.source)
        if sha256(archive) != sums[name]:
            archive.unlink()
            raise SystemExit(f"checksum mismatch for {name}")
        with tarfile.open(archive) as tar:
            tar.extractall(dest, filter="data")
        archive.unlink()
    print(f"models ready: export ADMISSIBLE_MODEL_DIR={dest}")


if __name__ == "__main__":
    main()
