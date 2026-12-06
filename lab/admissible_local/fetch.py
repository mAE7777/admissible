"""Download model weights from the GitHub release: python -m admissible_local.fetch [DIR] [--only l2|l3]."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tarfile
import urllib.request
from pathlib import Path

RELEASE = "models-v0.2"
GITHUB = f"https://github.com/mAE7777/admissible/releases/download/{RELEASE}/"
ASSETS = {
    "l2": "admissible-l2-v0.2.tar.gz",
    "l3": "admissible-l3-v0.2.tar.gz",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(name: str, dest: Path) -> Path:
    target = dest / name
    print("fetching", GITHUB + name)
    urllib.request.urlretrieve(GITHUB + name, target)
    return target


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", nargs="?", default=os.environ.get("ADMISSIBLE_MODEL_DIR", "models"))
    ap.add_argument("--only", choices=sorted(ASSETS))
    args = ap.parse_args()
    dest = Path(args.dir).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    sums = json.loads((Path(__file__).with_name("SHA256SUMS.json")).read_text())
    for tier, name in ASSETS.items():
        if args.only and tier != args.only:
            continue
        archive = download(name, dest)
        if sha256(archive) != sums[name]:
            archive.unlink()
            raise SystemExit(f"checksum mismatch for {name}")
        with tarfile.open(archive) as tar:
            tar.extractall(dest, filter="data")
        archive.unlink()
    print(f"models ready: export ADMISSIBLE_MODEL_DIR={dest}")


if __name__ == "__main__":
    main()
