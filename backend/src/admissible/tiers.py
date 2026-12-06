from __future__ import annotations

import csv
import importlib
import io
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from types import ModuleType
from typing import Any, Protocol

from pydantic import TypeAdapter

from admissible.models import RosterEntry, RosterUpload, SanitizedCandidate, TierId, TierOutcome
from admissible.privacy import ground_quote, normalized_identity
from admissible.services.attacker import ATTACKER_MODEL, ATTACKER_PROMPT_VERSION
from admissible.sessions import Session, suggest_identifiers

L0_VERSION = "rules-en.v1"
L1_VERSION = "spacy-en_core_web_sm-3.8.0"
L2_VERSION = "admissible-local-clues.v1"
L3_VERSION = "admissible-local-linkage.v1"
L4_VERSION = f"{ATTACKER_MODEL}/{ATTACKER_PROMPT_VERSION}"
MAX_ROSTER_ROWS = 1024
LINKAGE_TOP_K = 5


class TierUnavailable(Exception):
    pass


@dataclass(frozen=True)
class LocalAssessment:
    clues: tuple[str, ...] = ()
    subject_rank: int | None = None
    roster_size: int | None = None


class LocalTier(Protocol):
    tier: TierId
    version: str

    def assess(self, session: Session, candidate: SanitizedCandidate) -> LocalAssessment: ...


def parse_roster(upload: RosterUpload) -> tuple[RosterEntry, ...]:
    try:
        adapter = TypeAdapter(list[RosterEntry])
        if upload.format == "json":
            rows = adapter.validate_json(upload.text)
        else:
            reader = csv.DictReader(io.StringIO(upload.text, newline=""), strict=True)
            if reader.fieldnames not in (["identity"], ["identity", "profile"], ["profile", "identity"]):
                raise ValueError
            rows = adapter.validate_python(list(reader))
        if not 1 <= len(rows) <= MAX_ROSTER_ROWS:
            raise ValueError
        names = [normalized_identity(row.identity) for row in rows]
        if not all(names) or len(set(names)) != len(rows):
            raise ValueError
    except (ValueError, csv.Error) as exc:
        raise ValueError("Use a CSV or JSON roster with unique identities and optional profiles.") from exc
    return tuple(rows)


class RulesTier:
    tier: TierId = "L0"
    version = L0_VERSION

    def assess(self, session: Session, candidate: SanitizedCandidate) -> LocalAssessment:
        text = candidate.text
        known = {value.casefold() for value in session.vault.known_handles}
        aliases = (
            [session.subject.canonical_identity, *session.subject.aliases] if session.subject else []
        )
        findings = [
            item.value for item in suggest_identifiers(text, limit=None)
            if item.value.casefold() not in known and item.label != "Person"
        ]
        findings.extend(
            match.group() for alias in aliases
            for match in re.finditer(rf"(?<!\w){re.escape(alias)}(?!\w)", text, re.IGNORECASE)
        )
        return LocalAssessment(tuple(dict.fromkeys(findings)))


@cache
def _english_ner() -> Callable[[str], Any]:
    from spacy import load

    nlp = load("en_core_web_sm")
    if nlp.meta.get("version") != "3.8.0":
        raise TierUnavailable
    return nlp


class NERTier:
    tier: TierId = "L1"
    version = L1_VERSION

    def assess(self, session: Session, candidate: SanitizedCandidate) -> LocalAssessment:
        known = {normalized_identity(value) for value in session.vault.known_handles}
        doc = _english_ner()(candidate.text)
        return LocalAssessment(tuple(
            entity.text for entity in doc.ents
            if entity.label_ in {"PERSON", "ORG"} and normalized_identity(entity.text) not in known
        ))


def _lab_module() -> ModuleType:
    for name in ("admissible_local", "lab.admissible_local"):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    raise TierUnavailable


def _field(value: Any, key: str) -> Any:
    return value.get(key) if isinstance(value, Mapping) else getattr(value, key, None)


class ClueTier:
    tier: TierId = "L2"
    version = L2_VERSION

    def assess(self, session: Session, candidate: SanitizedCandidate) -> LocalAssessment:
        del session
        clues = []
        for item in _lab_module().detect_clues(candidate.text):
            start, end = _field(item, "start"), _field(item, "end")
            if isinstance(item, str):
                clue = item
            elif isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(candidate.text):
                clue = candidate.text[start:end]
            elif isinstance(item, (tuple, list)) and len(item) == 4:
                offset, end_offset = item[:2]
                if not isinstance(offset, int) or not isinstance(end_offset, int):
                    raise TierUnavailable
                if not 0 <= offset < end_offset <= len(candidate.text):
                    raise TierUnavailable
                clue = candidate.text[offset:end_offset]
            else:
                raise TierUnavailable
            if ground_quote(candidate.text, clue).status == "missing":
                raise TierUnavailable
            clues.append(clue)
        return LocalAssessment(tuple(dict.fromkeys(clues)))


class LinkageTier:
    tier: TierId = "L3"
    version = L3_VERSION

    def assess(self, session: Session, candidate: SanitizedCandidate) -> LocalAssessment:
        if not session.subject:
            raise TierUnavailable
        target = {normalized_identity(name) for name in [session.subject.canonical_identity, *session.subject.aliases]}
        if not any(normalized_identity(row.identity) in target for row in session.roster):
            raise TierUnavailable
        rows = [
            {"id": row.identity, "identity": row.identity, "profile": row.profile}
            for row in session.roster
        ]
        result = _lab_module().rank_roster(candidate.text, rows)
        rankings = _field(result, "ranked_ids")
        if rankings is None:
            rankings = _field(result, "rankings")
        if rankings is None:
            rankings = result
        if not isinstance(rankings, Sequence) or isinstance(rankings, (str, bytes)) or not rankings:
            raise TierUnavailable
        identities = [
            item if isinstance(item, str) else (_field(item, "id") or _field(item, "identity"))
            for item in rankings
        ]
        if any(not isinstance(name, str) for name in identities):
            raise TierUnavailable
        roster = {normalized_identity(row.identity) for row in session.roster}
        ranked = [normalized_identity(name) for name in identities]
        if len(set(ranked)) != len(ranked) or not set(ranked) <= roster:
            raise TierUnavailable
        rank = next((index for index, name in enumerate(ranked, 1) if name in target), None)
        if rank is None and len(ranked) < min(LINKAGE_TOP_K, len(roster)):
            raise TierUnavailable
        return LocalAssessment(subject_rank=rank, roster_size=len(roster))


@dataclass(frozen=True)
class TierRegistry:
    local: tuple[LocalTier, ...] = (RulesTier(), NERTier(), ClueTier(), LinkageTier())

    def assess(self, session: Session, candidate: SanitizedCandidate) -> tuple[list[TierOutcome], list[str]]:
        outcomes = []
        clues: list[str] = []
        for tier in self.local:
            if tier.tier == "L3" and not session.roster:
                outcomes.append(TierOutcome(tier=tier.tier, version=tier.version, status="skipped"))
                continue
            try:
                result = tier.assess(session, candidate)
            except Exception:
                outcomes.append(TierOutcome(tier=tier.tier, version=tier.version, status="unavailable"))
                continue
            hold = bool(result.clues) or (
                result.subject_rank is not None and result.subject_rank <= LINKAGE_TOP_K
            )
            outcomes.append(TierOutcome(
                tier=tier.tier,
                version=tier.version,
                status="hold" if hold else "pass",
                findings=len(result.clues),
                subject_rank=result.subject_rank,
                roster_size=result.roster_size,
            ))
            clues.extend(result.clues)
        return outcomes, list(dict.fromkeys(clues))
