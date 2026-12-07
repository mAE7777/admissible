import csv
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[2]
LINK = re.compile(r"\]\(([^\s)]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def prose_lines(path: Path) -> Iterator[str]:
    fence = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if match := FENCE.match(line):
            marker = match[1]
            if not fence:
                fence = marker
            elif marker.startswith(fence) and not line[match.end() :].strip():
                fence = ""
        elif not fence:
            yield line


def heading_anchors(path: Path) -> set[str]:
    counts: Counter[str] = Counter()
    anchors: set[str] = set()
    for line in prose_lines(path):
        if match := HEADING.match(line):
            slug = re.sub(r"[^\w -]", "", match[1].lower()).replace(" ", "-")
            index = counts[slug]
            anchors.add(f"{slug}-{index}" if index else slug)
            counts[slug] += 1
    return anchors


def broken_links(source: Path) -> list[str]:
    failures = []
    for line in prose_lines(source):
        for link in LINK.findall(line):
            url = urlsplit(link)
            if url.scheme or url.netloc:
                continue
            target = source.parent / unquote(url.path) if url.path else source
            if not target.exists() or (
                url.fragment and target.suffix == ".md" and unquote(url.fragment) not in heading_anchors(target)
            ):
                failures.append(link)
    return failures


@pytest.mark.parametrize(
    "source",
    sorted([
        ROOT / "README.md",
        *(ROOT / "docs").rglob("*.md"),
        *(ROOT / "evaluation").rglob("*.md"),
        *(ROOT / "lab").glob("*.md"),
    ]),
    ids=lambda source: str(source.relative_to(ROOT)),
)
def test_local_documentation_links_resolve(source: Path) -> None:
    assert not (failures := broken_links(source)), f"Broken links: {', '.join(failures)}"


def test_decision_evidence_paths_resolve() -> None:
    with (ROOT / "docs/decisions.tsv").open(encoding="utf-8", newline="") as ledger:
        paths = {
            ref for row in csv.DictReader(ledger, delimiter="\t") for ref in row["evidence"].split("; ")
            if not ref.startswith("commit ") and not urlsplit(ref).scheme
        }
    assert not (missing := sorted(ref for ref in paths if not (ROOT / ref).exists())), missing


def test_link_check_identifies_missing_files_and_headings(tmp_path: Path) -> None:
    source = tmp_path / "README.md"
    (tmp_path / "target.md").write_text("# A heading!\n", encoding="utf-8")
    source.write_text(
        "[ok](target.md#a-heading) [missing](target.md#gone) [absent](absent.md)\n"
        "```sh\n[example](not-a-link.md)\n```\n",
        encoding="utf-8",
    )
    assert broken_links(source) == ["target.md#gone", "absent.md"]
