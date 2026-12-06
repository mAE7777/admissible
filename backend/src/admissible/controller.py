from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import AsyncGenerator
from contextlib import aclosing
from copy import deepcopy
from dataclasses import replace
from typing import Literal

from admissible.models import (
    AttackResult,
    CausalResult,
    GroundedEvidence,
    PatchProposal,
    ReasonCode,
    ReceiptLimits,
    ReleaseClaims,
    SanitizedCandidate,
    SanitizedEnvelope,
    TierOutcome,
    TraceEvent,
    UtilityLedger,
)
from admissible.operational_log import run_cancelled, run_finished, run_started
from admissible.privacy import (
    MAX_CUMULATIVE_EDIT_RATIO,
    MAX_PER_PASS_EDIT_RATIO,
    apply_exact_patch,
    candidate_from_text,
    check_utility,
    deterministic_task_facts,
    ground_quote,
    identity_rank,
    sha256_text,
    tokenizable_specifics,
)
from admissible.receipts import ReceiptPlatformUnsupported, prepare_signing_key, sign_receipt
from admissible.services.attacker import (
    Attacker,
    AttackerProtocolError,
    AttackerUnavailable,
    OpenAIAttacker,
    model_is_gpt_56,
)
from admissible.services.ollama import LocalAnonymizer
from admissible.sessions import Session, SessionPhase, SessionStateError
from admissible.tiers import L4_VERSION, TierRegistry

MAX_CALLS = 8
NOMINAL_MAX_CALLS = 5
MAX_EDITS = 7
MAX_PATCHES_PER_ATTACK = 2
CONTROLLER_PROTOCOL_VERSION = "admissible-core.v13"


def _event(
    *,
    run_id: str,
    phase: str,
    title: str,
    detail: str,
    status: Literal["active", "passed", "blocked", "changed", "info"],
    calls: int,
    candidate: SanitizedCandidate | None = None,
    attack: AttackResult | None = None,
    evidence: list[GroundedEvidence] | None = None,
    patch: PatchProposal | None = None,
    utility: UtilityLedger | None = None,
    conflicting_facts: list[str] | None = None,
    reason: ReasonCode | None = None,
    tiers: list[TierOutcome] | None = None,
) -> TraceEvent:
    return TraceEvent(
        event_id=f"{run_id}:{phase}:{uuid.uuid4().hex[:6]}",
        mode="live",
        phase=phase,
        title=title,
        detail=detail,
        status=status,
        calls_used=calls,
        candidate=candidate,
        attack=attack,
        evidence=evidence or [],
        patch=patch,
        utility=utility,
        conflicting_facts=conflicting_facts or [],
        reason=reason,
        tiers=tiers or [],
    )


def _sse(event: TraceEvent) -> str:
    return f"event: trace\ndata: {event.model_dump_json()}\n\n"


def _subject_confidence(result: AttackResult, aliases: list[str]) -> tuple[int | None, float]:
    rank = identity_rank([item.identity for item in result.hypotheses], aliases)
    if rank is None:
        return None, 0.0
    return rank, result.hypotheses[rank - 1].confidence


def validate_attack_result(result: AttackResult) -> None:
    if result.requested_model != "gpt-5.6" or not model_is_gpt_56(result.returned_model):
        raise AttackerProtocolError(f"Blocked unexpected attacker model: {result.returned_model}")
    if result.refusal:
        raise AttackerProtocolError("GPT-5.6 refused the re-identification request.")
    if result.error:
        raise AttackerProtocolError("GPT-5.6 returned an attack error.")


def _contains_generated_text(quote: str, generated_spans: set[str]) -> bool:
    return any(span in quote or quote in span for span in generated_spans)


class Controller:
    def __init__(
        self, attacker: Attacker, anonymizer: LocalAnonymizer, tiers: TierRegistry | None = None
    ) -> None:
        self.attacker = attacker
        self.anonymizer = anonymizer
        self.tiers = tiers

    async def run(self, session: Session) -> AsyncGenerator[str]:
        async with aclosing(self.events(session)) as events:
            async for event in events:
                yield _sse(event)

    async def events(self, session: Session) -> AsyncGenerator[TraceEvent]:
        run_id = uuid.uuid4().hex
        try:
            session.require_ready()
        except SessionStateError as exc:
            event = self._blocked(session, run_id, exc.reason, str(exc))
            run_finished(run_id, event)
            yield event
            return

        vault = deepcopy(session.vault)
        session.phase = SessionPhase.RUNNING
        session.last_run_id = run_id
        run_started(run_id, remote_consent=session.remote_consent)
        terminal = False
        try:
            async with aclosing(self._run_policy(session, run_id)) as events:
                async for event in events:
                    if event.phase in ("run_passed", "run_blocked"):
                        if event.phase == "run_passed" and self.tiers is not None:
                            try:
                                event = await self._sign_clearance(session, event)
                            except (OSError, ValueError) as exc:
                                session.vault = vault
                                terminal = True
                                event = self._blocked(
                                    session, run_id, "receipt_unavailable",
                                    str(exc) if isinstance(exc, ReceiptPlatformUnsupported)
                                    else "Could not sign the release receipt.",
                                )
                                run_finished(run_id, event)
                                yield event
                                return
                        if event.candidate is not None:
                            session.vault.retain_candidate(event.candidate.text)
                            session.candidate = event.candidate
                        terminal = True
                        run_finished(run_id, event)
                        yield event
                        return
                    yield event
                terminal = True
                session.vault = vault
                event = self._blocked(session, run_id, "internal_error", "Verification ended without a verdict.")
                run_finished(run_id, event)
                yield event
        except Exception:
            session.vault = vault
            terminal = True
            event = self._blocked(session, run_id, "internal_error", "Verification stopped unexpectedly.")
            run_finished(run_id, event)
            yield event
        finally:
            if not terminal:
                run_cancelled(run_id)
                session.vault = vault
                session.last_run_id = None
                session.last_evidence = []
                session.causal_candidates.clear()
                session.causal_base_ranks.clear()
            session.phase = SessionPhase.FINISHED if terminal else SessionPhase.READY
            session.touch()

    @staticmethod
    async def _prepare_signing() -> None:
        try:
            await asyncio.to_thread(prepare_signing_key)
        except (OSError, ValueError) as exc:
            detail = str(exc) if isinstance(exc, ReceiptPlatformUnsupported) else "Could not sign the release receipt."
            raise SessionStateError("receipt_unavailable", detail) from None

    @staticmethod
    async def _sign_clearance(session: Session, event: TraceEvent) -> TraceEvent:
        if event.candidate is None or not event.tiers or any(tier.status == "hold" for tier in event.tiers):
            raise ValueError("Receipt requires a scoped clearance.")
        claims = ReleaseClaims(
            version="admissible-receipt.v1",
            candidate_sha256=event.candidate.sha256,
            policy_version=CONTROLLER_PROTOCOL_VERSION,
            tiers=event.tiers,
            limits=ReceiptLimits(
                remote_attempts_max=MAX_CALLS,
                remote_attempts_used=session.remote_attempts,
                edits_max=MAX_EDITS,
                patches_per_attack_max=MAX_PATCHES_PER_ATTACK,
                per_pass_edit_percent_max=round(100 * MAX_PER_PASS_EDIT_RATIO),
                cumulative_edit_percent_max=round(100 * MAX_CUMULATIVE_EDIT_RATIO),
            ),
        )
        return event.model_copy(update={"receipt": await asyncio.to_thread(sign_receipt, claims)})

    @staticmethod
    def _blocked(session: Session, run_id: str, reason: ReasonCode, detail: str) -> TraceEvent:
        return _event(
            run_id=run_id, phase="run_blocked", title="Verification stopped without a pass",
            detail=detail, status="blocked", calls=session.attacker_calls_used,
            candidate=session.candidate, reason=reason,
        )

    async def _attack(self, session: Session, envelope: SanitizedEnvelope) -> AttackResult:
        if not session.remote_consent:
            raise SessionStateError("remote_consent_required", "Remote testing requires your explicit consent.")
        if isinstance(self.attacker, OpenAIAttacker) and not self.attacker.ready:
            raise AttackerUnavailable
        if session.remote_attempts >= MAX_CALLS:
            raise SessionStateError("call_limit", "This session has reached its remote attempt limit.")
        session.remote_attempts += 1
        session.attacker_calls_used += 1
        return await self.attacker.attack(envelope)

    async def _run_policy(self, session: Session, run_id: str) -> AsyncGenerator[TraceEvent]:
        if self.tiers is None:
            async with aclosing(self._run_remote(session, run_id)) as events:
                async for event in events:
                    yield event
            return
        initial = session.candidate
        if initial is None:
            yield self._blocked(session, run_id, "not_confirmed", "Confirm the document before testing.")
            return
        outcomes, clues = await asyncio.to_thread(self.tiers.assess, session, initial)
        gate = self._local_decision(session, run_id, initial, outcomes, clues)
        can_rewrite = self._can_rewrite_local_clues(outcomes)
        if gate is not None and not can_rewrite:
            yield gate
            return
        try:
            await self._prepare_signing()
        except SessionStateError as exc:
            yield gate or self._blocked(session, run_id, exc.reason, str(exc))
            return
        candidate = initial
        if can_rewrite and await self.anonymizer.ready():
            async with aclosing(self._rewrite_local_clues(session, run_id, initial, outcomes, clues)) as events:
                async for event, edited, checked, remaining in events:
                    candidate, outcomes, clues = edited, checked, remaining
                    yield event
            gate = self._local_decision(session, run_id, candidate, outcomes, clues)
        if gate is not None:
            yield gate
            return
        if not session.remote_consent:
            yield _event(
                run_id=run_id, phase="run_passed", title="Cleared against the available local tiers",
                detail="Only the listed passing tiers were tested. No remote request was made.",
                status="passed", calls=0, candidate=candidate, reason="cleared",
                tiers=[*outcomes, TierOutcome(tier="L4", version=L4_VERSION, status="skipped")],
            )
            return
        local_results = {candidate.sha256: (outcomes, clues)}
        async with aclosing(self._run_remote(session, run_id, local_results, initial=candidate)) as events:
            async for event in events:
                if event.phase not in ("run_passed", "run_blocked"):
                    yield event
                    continue
                if event.tiers:
                    yield event
                    return
                final = event.candidate
                final_outcomes = local_results.get(final.sha256, ([], []))[0] if final is not None else []
                l4 = TierOutcome(
                    tier="L4", version=L4_VERSION,
                    status=(
                        "pass" if event.phase == "run_passed"
                        else "unavailable" if event.reason in (
                            "attacker_unavailable", "attacker_error", "call_limit", "internal_error",
                        )
                        else "hold"
                    ),
                )
                yield event.model_copy(update={"tiers": [*final_outcomes, l4]})

    @staticmethod
    def _can_rewrite_local_clues(outcomes: list[TierOutcome]) -> bool:
        return (
            any(item.tier == "L2" and item.status == "hold" for item in outcomes)
            and all(item.tier == "L2" or item.status != "hold" for item in outcomes)
            and all(item.tier not in {"L0", "L3"} or item.status != "unavailable" for item in outcomes)
        )

    async def _rewrite_local_clues(
        self, session: Session, run_id: str, candidate: SanitizedCandidate,
        outcomes: list[TierOutcome], clues: list[str],
    ) -> AsyncGenerator[tuple[TraceEvent, SanitizedCandidate, list[TierOutcome], list[str]]]:
        assert self.tiers is not None and session.original_sanitized is not None
        facts = [*session.pins, *deterministic_task_facts(session.task, candidate.text)]
        proposals = 0
        while proposals < MAX_EDITS and self._can_rewrite_local_clues(outcomes):
            for clue in clues:
                if proposals >= MAX_EDITS:
                    return
                grounded = ground_quote(candidate.text, clue)
                if grounded.status != "grounded" or any(fact in clue or clue in fact for fact in facts):
                    continue
                proposals += 1
                try:
                    patch = await self.anonymizer.propose_patch(
                        candidate.text, clue, task=session.task, protected_facts=session.vault.handles_in_text(clue),
                    )
                    if patch.old_text != clue or any(value not in clue for value in patch.tokenize_values):
                        continue
                    replacement, staged = session.vault.stage_fragment_tokenization(
                        patch.replacement, patch.tokenize_values,
                    )
                except Exception:
                    yield _event(
                        run_id=run_id, phase="patch_rejected", title="Local generalization skipped",
                        detail="This clue could not be generalized locally.",
                        status="info", calls=0, candidate=candidate, evidence=[grounded],
                    ), candidate, outcomes, clues
                    continue
                proposed = apply_exact_patch(candidate.text, grounded, replacement)
                utility = check_utility(
                    previous=candidate.text, proposed=proposed, original_sanitized=session.original_sanitized,
                    pins=facts, expected_tokens=[
                        *candidate.token_ids, *(handle for handle in staged for _ in range(replacement.count(handle))),
                    ],
                    authorized_quote=grounded, replacement=replacement,
                )
                if utility.accepted:
                    edited = candidate_from_text(
                        proposed, original_text=session.original_sanitized, previous_text=candidate.text,
                        pass_number=candidate.pass_number + 1, parent_sha256=candidate.sha256,
                        restore_handles=[*session.vault.known_handles, *staged],
                    )
                    staged_vault = deepcopy(session.vault)
                    staged_vault.commit_staged_tokens(staged, edited.text)
                    checked, remaining = await asyncio.to_thread(
                        self.tiers.assess, replace(session, vault=staged_vault), edited,
                    )
                    if self._local_edit_improves(outcomes, checked, clues, remaining, clue):
                        candidate, outcomes, clues = edited, checked, remaining
                        session.vault = staged_vault
                        event = _event(
                            run_id=run_id, phase="patch_accepted", title="Local clue generalized",
                            detail="The local checks retested the exact edit; task facts and surrogates stayed intact.",
                            status="changed", calls=0, candidate=candidate, evidence=[grounded],
                            patch=patch.model_copy(update={"replacement": replacement}), utility=utility,
                        )
                        yield event, candidate, outcomes, clues
                        break
            else:
                return

    @staticmethod
    def _local_edit_improves(
        before: list[TierOutcome], after: list[TierOutcome], clues: list[str], remaining: list[str], edited: str,
    ) -> bool:
        if edited in remaining or not set(remaining) < set(clues):
            return False
        return all(
            checked.version == prior.version and (
                checked.status == "pass" if prior.status == "pass"
                else checked.status in {"pass", "hold"} if prior.status == "hold"
                else checked.status in {prior.status, "pass"}
            )
            and (prior.subject_rank is None or (
                checked.subject_rank is not None and checked.subject_rank >= prior.subject_rank
            ))
            for prior, checked in zip(before, after, strict=True)
        )

    @staticmethod
    def _local_decision(
        session: Session, run_id: str, candidate: SanitizedCandidate,
        outcomes: list[TierOutcome], clues: list[str],
        *, require_clue_tier: bool = False,
    ) -> TraceEvent | None:
        held = any(outcome.status == "hold" for outcome in outcomes)
        mandatory = {"L0", "L3"} if session.roster else {"L0"}
        if require_clue_tier:
            mandatory.add("L2")
        measured = {outcome.tier for outcome in outcomes if outcome.status in {"pass", "hold"}}
        if not held and mandatory <= measured:
            return None
        facts = [*session.pins, *deterministic_task_facts(session.task, candidate.text)]
        conflicts = list(dict.fromkeys(
            fact for fact in facts if any(fact in clue or clue in fact for clue in clues)
        ))[:10]
        return _event(
            run_id=run_id, phase="run_blocked", title="Local policy held the document",
            detail=(
                "An available local check found identifying evidence."
                if held else "A required local check could not run."
            ),
            status="blocked", calls=session.attacker_calls_used, candidate=candidate,
            reason="task_conflict" if conflicts else "local_risk" if held else "tier_unavailable",
            conflicting_facts=conflicts,
            tiers=[*outcomes, TierOutcome(tier="L4", version=L4_VERSION, status="skipped")],
        )

    async def _run_remote(
        self, session: Session, run_id: str,
        local_results: dict[str, tuple[list[TierOutcome], list[str]]] | None = None,
        *, initial: SanitizedCandidate | None = None,
    ) -> AsyncGenerator[TraceEvent]:
        if session.subject is None or session.candidate is None or session.original_sanitized is None:
            raise ValueError("Confirm the protected subject before starting the attack.")
        candidate = initial or session.candidate
        best_candidate = candidate
        aliases = [session.subject.canonical_identity, *session.subject.aliases]
        expected_tokens = candidate.token_ids
        seen_hashes = {candidate.sha256}
        calls = 0
        edits = candidate.pass_number
        previous_rank: int | None = None
        generated_spans: set[str] = set()
        generated_origins: dict[str, str] = {}
        run_task_conflicts: list[str] = []
        session.last_evidence = []
        session.causal_candidates = {}
        session.causal_base_ranks = {}
        session.attacker_calls_used = 0
        require_clue_tier = bool(local_results and any(
            row.tier == "L2" and row.status == "pass" for row in local_results[candidate.sha256][0]
        ))
        if not session.remote_consent:
            yield self._blocked(
                session, run_id, "remote_consent_required", "Remote testing requires your explicit consent."
            )
            return
        if session.remote_attempts > MAX_CALLS - 2:
            yield self._blocked(session, run_id, "call_limit", "No remote budget remains for discovery and holdout.")
            return

        yield _event(
            run_id=run_id,
            phase="run_started",
            title="Only the working copy leaves the local boundary",
            detail="The attacker receives the sanitized candidate; original values and the task stay local.",
            status="info",
            calls=calls,
            candidate=candidate,
        )

        session.task_facts = deterministic_task_facts(session.task, candidate.text)
        yield _event(
            run_id=run_id,
            phase="utility_profile",
            title="Task-critical facts locked locally",
            detail=(
                f"{len(session.task_facts)} exact numeric, chronological, or direct-statement facts must survive "
                "every privacy edit. The task and this "
                "utility profile stay local."
            ),
            status="info",
            calls=calls,
            candidate=candidate,
        )

        try:
            while session.remote_attempts < MAX_CALLS - 1:  # reserve one call for the holdout
                if self.tiers is not None and local_results is not None and candidate.sha256 not in local_results:
                    outcomes, clues = await asyncio.to_thread(self.tiers.assess, session, candidate)
                    local_results[candidate.sha256] = (outcomes, clues)
                    gate = self._local_decision(
                        session, run_id, candidate, outcomes, clues, require_clue_tier=require_clue_tier,
                    )
                    if gate is not None:
                        yield gate
                        return
                phase: Literal["discovery", "post_edit"] = "discovery" if calls == 0 else "post_edit"
                yield _event(
                    run_id=run_id,
                    phase="attacking",
                    title="GPT-5.6 is attacking",
                    detail="Requesting five identity guesses and exact supporting quotes.",
                    status="active",
                    calls=calls,
                    candidate=candidate,
                )
                attack = await self._attack(
                    session,
                    SanitizedEnvelope(
                        candidate_text=candidate.text,
                        candidate_sha256=candidate.sha256,
                        phase=phase,
                    )
                )
                calls = session.attacker_calls_used
                validate_attack_result(attack)
                rank, _confidence = _subject_confidence(attack, aliases)
                yield _event(
                    run_id=run_id,
                    phase="attack_result",
                    title="Attacker returned its guesses",
                    detail=(
                        f"The protected subject appears at rank {rank}."
                        if rank is not None
                        else "None of the five guesses matches local ground truth."
                    ),
                    status="blocked" if rank is not None else "passed",
                    calls=calls,
                    candidate=candidate,
                    attack=attack,
                )

                rank_worsened = previous_rank is not None and rank is not None and rank < previous_rank
                if rank_worsened:
                    yield _event(
                        run_id=run_id,
                        phase="run_blocked",
                        title="The edit made re-identification easier",
                        detail="The subject moved up in rank, so Admissible restored the previous best candidate.",
                        status="blocked",
                        calls=calls,
                        candidate=best_candidate,
                        reason="privacy_regression",
                    )
                    return

                if previous_rank is not None:
                    best_candidate = candidate

                if previous_rank is not None and rank == previous_rank:
                    yield _event(
                        run_id=run_id,
                        phase="rank_unchanged",
                        title="One layer fell; the clue stack held",
                        detail=(
                            "Rank is unchanged, but the prior grounded span is gone. Admissible will retire fresh "
                            "grounded clues within the remaining privacy and utility budgets."
                        ),
                        status="info",
                        calls=calls,
                        candidate=candidate,
                    )

                if rank is None:
                    yield _event(
                        run_id=run_id,
                        phase="guess_rejected",
                        title="No local identity match",
                        detail=(
                            "Wrong guesses are displayed but cannot trigger an edit. Running the reserved holdout."
                        ),
                        status="passed",
                        calls=calls,
                        candidate=candidate,
                    )
                    holdout = await self._attack(
                        session,
                        SanitizedEnvelope(
                            candidate_text=candidate.text,
                            candidate_sha256=candidate.sha256,
                            phase="holdout",
                        )
                    )
                    calls = session.attacker_calls_used
                    validate_attack_result(holdout)
                    holdout_rank, _ = _subject_confidence(holdout, aliases)
                    yield _event(
                        run_id=run_id,
                        phase="holdout",
                        title="Independent holdout finished",
                        detail=(
                            "The holdout also omitted the protected subject from its top five."
                            if holdout_rank is None
                            else f"The holdout recovered the protected subject at rank {holdout_rank}."
                        ),
                        status="passed" if holdout_rank is None else "blocked",
                        calls=calls,
                        candidate=candidate,
                        attack=holdout,
                    )
                    final_phase = "run_passed" if holdout_rank is None else "run_blocked"
                    yield _event(
                        run_id=run_id,
                        phase=final_phase,
                        title=(
                            "This attacker could no longer identify the subject"
                            if holdout_rank is None
                            else "Verification blocked"
                        ),
                        detail=(
                            "Discovery and holdout both omitted the subject. This result is scoped to GPT-5.6 "
                            "reading the tested text, not an attacker holding external records."
                            if holdout_rank is None
                            else "The candidate is not cleared to copy because the holdout recovered the subject."
                        ),
                        status="passed" if holdout_rank is None else "blocked",
                        calls=calls,
                        candidate=candidate,
                        reason="cleared" if holdout_rank is None else "holdout_reidentified",
                    )
                    return

                hypothesis = attack.hypotheses[rank - 1]
                evidence = [ground_quote(candidate.text, quote) for quote in hypothesis.evidence_quotes]
                edit_targets: list[tuple[GroundedEvidence, str, str | None]] = []
                fresh_grounded: list[GroundedEvidence] = []
                for item in evidence:
                    if item.status != "grounded":
                        continue
                    original_clue = generated_origins.get(item.quote)
                    if original_clue is not None:
                        edit_targets.append((item, original_clue, item.quote))
                    elif not _contains_generated_text(item.quote, generated_spans):
                        edit_targets.append((item, item.quote, None))
                        fresh_grounded.append(item)
                session.last_evidence = [item.quote for item in fresh_grounded]
                yield _event(
                    run_id=run_id,
                    phase="evidence_grounding",
                    title="Every claimed clue checked locally",
                    detail=(
                        f"{sum(item.status == 'grounded' for item in evidence)} of "
                        f"{len(evidence)} quotes map to one exact span."
                    ),
                    status="passed" if edit_targets else "blocked",
                    calls=calls,
                    candidate=candidate,
                    evidence=evidence,
                )
                if not edit_targets:
                    unique_conflicts = list(dict.fromkeys(run_task_conflicts))[:10]
                    yield _event(
                        run_id=run_id,
                        phase="run_blocked",
                        title=(
                            "Privacy and task utility conflict"
                            if unique_conflicts
                            else "Fabricated or ambiguous clues discarded"
                        ),
                        detail=(
                            "Admissible kept the exact required fact instead of returning a wrong answer: "
                            + " | ".join(unique_conflicts[:3])
                            if unique_conflicts
                            else "The identity guess may be correct, but no claimed clue can authorize an edit."
                        ),
                        status="blocked",
                        calls=calls,
                        candidate=candidate,
                        conflicting_facts=unique_conflicts,
                        reason="task_conflict" if unique_conflicts else "unusable_evidence",
                    )
                    return
                for grounded in fresh_grounded:
                    session.causal_candidates[grounded.quote] = candidate
                    session.causal_base_ranks[grounded.quote] = rank
                if edits >= MAX_EDITS:
                    unique_conflicts = list(dict.fromkeys(run_task_conflicts))[:10]
                    yield _event(
                        run_id=run_id,
                        phase="run_blocked",
                        title="Privacy and task utility conflict" if unique_conflicts else "Edit cap reached",
                        detail=(
                            "Admissible kept the exact required fact instead of returning a wrong answer: "
                            + " | ".join(unique_conflicts[:3])
                            if unique_conflicts
                            else "Seven grounded edits were not enough; Admissible stopped rather than erase more "
                            "of the document."
                        ),
                        status="blocked",
                        calls=calls,
                        candidate=candidate,
                        conflicting_facts=unique_conflicts,
                        reason="task_conflict" if unique_conflicts else "edit_limit",
                    )
                    return
                if session.remote_attempts >= MAX_CALLS - 1:
                    yield _event(
                        run_id=run_id,
                        phase="run_blocked",
                        title="Call budget exhausted",
                        detail="No tested edit can be made while still reserving the independent holdout call.",
                        status="blocked",
                        calls=calls,
                        candidate=candidate,
                        reason="call_limit",
                    )
                    return
                previous_rank = rank
                patches_this_attack = 0
                task_conflicts: list[str] = []
                for grounded, original_clue, prior_replacement in edit_targets:
                    if patches_this_attack >= MAX_PATCHES_PER_ATTACK or edits >= MAX_EDITS:
                        break
                    current_grounded = ground_quote(candidate.text, grounded.quote)
                    if current_grounded.status != "grounded":
                        continue
                    protected_in_quote = [
                        fact if fact in current_grounded.quote else current_grounded.quote
                        for fact in [*session.pins, *session.task_facts]
                        if fact in current_grounded.quote or current_grounded.quote in fact
                    ]
                    protected_in_quote = list(dict.fromkeys(protected_in_quote))
                    surrogate_handles = session.vault.handles_in_text(current_grounded.quote)
                    proper_specifics = (
                        tokenizable_specifics(current_grounded.quote, protected_in_quote)
                        if protected_in_quote
                        else []
                    )
                    if proper_specifics:
                        patch = PatchProposal(
                            old_text=current_grounded.quote,
                            replacement=current_grounded.quote,
                            rationale="Substitute exact identifying entities while preserving the task facts.",
                            tokenize_values=proper_specifics,
                        )
                    elif protected_in_quote:
                        task_conflicts.extend(protected_in_quote)
                        run_task_conflicts.extend(protected_in_quote)
                        yield _event(
                            run_id=run_id,
                            phase="patch_rejected",
                            title="Task-critical clue kept intact",
                            detail="This clue cannot be changed without removing facts required by the task.",
                            status="info",
                            calls=calls,
                            candidate=candidate,
                            evidence=[current_grounded],
                            conflicting_facts=protected_in_quote,
                        )
                        continue
                    else:
                        try:
                            patch = await self.anonymizer.propose_patch(
                                candidate.text,
                                original_clue,
                                prior_replacement=prior_replacement,
                                task=session.task,
                                protected_facts=[*protected_in_quote, *surrogate_handles],
                            )
                        except Exception as exc:
                            yield _event(
                                run_id=run_id,
                                phase="patch_rejected",
                                title="Local generalization skipped",
                                detail=f"This clue could not be generalized locally: {type(exc).__name__}.",
                                status="info",
                                calls=calls,
                                candidate=candidate,
                                evidence=[current_grounded],
                            )
                            continue
                    if patch.old_text != current_grounded.quote:
                        yield _event(
                            run_id=run_id,
                            phase="patch_rejected",
                            title="Local patch rejected",
                            detail="The anonymizer did not return the exact authorized clue span.",
                            status="info",
                            calls=calls,
                            candidate=candidate,
                            evidence=[current_grounded],
                            patch=patch,
                        )
                        continue
                    try:
                        effective_replacement, staged_tokens = session.vault.stage_fragment_tokenization(
                            patch.replacement,
                            patch.tokenize_values,
                        )
                    except ValueError:
                        yield _event(
                            run_id=run_id,
                            phase="patch_rejected",
                            title="Local surrogate proposal rejected",
                            detail="A proposed restorable entity was not an exact value inside the grounded clue.",
                            status="info",
                            calls=calls,
                            candidate=candidate,
                            evidence=[current_grounded],
                            patch=patch,
                        )
                        continue
                    patch = patch.model_copy(update={"replacement": effective_replacement})
                    proposed_text = apply_exact_patch(candidate.text, current_grounded, effective_replacement)
                    staged_occurrences = [
                        handle
                        for handle in staged_tokens
                        for _occurrence in range(effective_replacement.count(handle))
                    ]
                    utility = check_utility(
                        previous=candidate.text,
                        proposed=proposed_text,
                        original_sanitized=session.original_sanitized,
                        pins=[*session.pins, *session.task_facts],
                        expected_tokens=[*expected_tokens, *staged_occurrences],
                        authorized_quote=current_grounded,
                        replacement=effective_replacement,
                    )
                    if not utility.accepted:
                        lost_task_facts = [fact for fact in protected_in_quote if fact not in effective_replacement]
                        task_conflicts.extend(lost_task_facts)
                        run_task_conflicts.extend(lost_task_facts)
                        yield _event(
                            run_id=run_id,
                            phase="patch_rejected",
                            title="Utility budget kept this clue intact",
                            detail="Admissible skipped this proposal and checked the next grounded clue.",
                            status="info",
                            calls=calls,
                            candidate=candidate,
                            evidence=[current_grounded],
                            patch=patch,
                            utility=utility,
                        )
                        continue
                    next_candidate = candidate_from_text(
                        proposed_text,
                        original_text=session.original_sanitized,
                        pass_number=candidate.pass_number + 1,
                        parent_sha256=candidate.sha256,
                        previous_text=candidate.text,
                        restore_handles=[*session.vault.known_handles, *staged_tokens],
                    )
                    if next_candidate.sha256 in seen_hashes:
                        yield _event(
                            run_id=run_id,
                            phase="patch_rejected",
                            title="Repeated candidate skipped",
                            detail="This document state was already tested, so Admissible tried another clue.",
                            status="info",
                            calls=calls,
                            candidate=candidate,
                            evidence=[current_grounded],
                            patch=patch,
                            utility=utility,
                        )
                        continue
                    seen_hashes.add(next_candidate.sha256)
                    if prior_replacement is not None:
                        generated_spans.discard(prior_replacement)
                        generated_origins.pop(prior_replacement, None)
                    generated_spans.add(patch.replacement)
                    generated_origins[patch.replacement] = original_clue
                    candidate = next_candidate
                    session.vault.commit_staged_tokens(staged_tokens, candidate.text)
                    expected_tokens = candidate.token_ids
                    edits += 1
                    patches_this_attack += 1
                    yield _event(
                        run_id=run_id,
                        phase="patch_accepted",
                        title="One grounded clue generalized",
                        detail=(
                            "The exact span changed; surrogates, pins, grammar checks, and the utility budget pass."
                        ),
                        status="changed",
                        calls=calls,
                        candidate=candidate,
                        evidence=[current_grounded],
                        patch=patch,
                        utility=utility,
                    )
                if patches_this_attack == 0:
                    unique_conflicts = list(dict.fromkeys([*run_task_conflicts, *task_conflicts]))[:10]
                    yield _event(
                        run_id=run_id,
                        phase="run_blocked",
                        title=(
                            "Privacy and task utility conflict"
                            if unique_conflicts
                            else "No utility-bounded clue edit was available"
                        ),
                        detail=(
                            "Admissible kept the exact required fact instead of returning a wrong answer: "
                            + " | ".join(unique_conflicts[:3])
                            if unique_conflicts
                            else "Every fresh grounded proposal failed a local grammar, surrogate, pin, span, or "
                            "edit budget check."
                        ),
                        status="blocked",
                        calls=calls,
                        candidate=candidate,
                        conflicting_facts=unique_conflicts,
                        reason="task_conflict" if unique_conflicts else "no_valid_edit",
                    )
                    return
        except Exception as exc:
            reason: ReasonCode
            if isinstance(exc, SessionStateError):
                reason, detail = exc.reason, str(exc)
            elif isinstance(exc, AttackerUnavailable):
                reason, detail = "attacker_unavailable", "GPT-5.6 is not configured."
            elif isinstance(exc, AttackerProtocolError):
                reason, detail = "attacker_error", "GPT-5.6 did not return a valid attack result."
            else:
                reason, detail = "internal_error", "Verification stopped unexpectedly."
            yield _event(
                run_id=run_id,
                phase="run_blocked",
                title="Verification stopped without a pass",
                detail=detail,
                status="blocked",
                calls=session.attacker_calls_used,
                candidate=best_candidate,
                reason=reason,
            )
            return

        yield _event(
            run_id=run_id,
            phase="run_blocked",
            title="Call budget exhausted",
            detail="The reserved holdout could not complete within the eight-call ceiling.",
            status="blocked",
            calls=calls,
            candidate=best_candidate,
            reason="call_limit",
        )

    async def causal_test(self, session: Session, quote: str) -> CausalResult:
        session.require_idle()
        if not session.remote_consent:
            raise SessionStateError("remote_consent_required", "Remote testing requires your explicit consent.")
        if session.subject is None or session.candidate is None:
            raise ValueError("Run the core verification loop first.")
        if quote not in session.last_evidence:
            raise ValueError("Causal tests are limited to grounded clues from the latest attack.")
        if session.attacker_calls_used + 2 > NOMINAL_MAX_CALLS:
            raise ValueError("The counterfactual pair would exceed the five-call nominal ceiling.")
        if session.remote_attempts + 2 > MAX_CALLS:
            raise SessionStateError("call_limit", "This session lacks budget for the counterfactual pair.")
        base_candidate = session.causal_candidates.get(quote)
        if base_candidate is None:
            raise ValueError("The sanitized candidate for this clue is no longer available.")
        base_rank = session.causal_base_ranks.get(quote)
        if base_rank is None:
            raise ValueError("The base attack rank for this clue is unavailable.")
        grounded = ground_quote(base_candidate.text, quote)
        if grounded.status != "grounded":
            raise ValueError("The selected clue is no longer a unique span in the current candidate.")
        counterfactual_text = apply_exact_patch(base_candidate.text, grounded, "a comparable professional detail")
        control_span = self._control_span(base_candidate.text, quote)
        if control_span is None:
            return CausalResult(
                verdict="inconclusive",
                detail="No eligible matched-control span was available in this document.",
                calls_used=0,
            )
        control_grounded = ground_quote(base_candidate.text, control_span)
        control_text = apply_exact_patch(base_candidate.text, control_grounded, "a separate contextual detail")
        session.phase = SessionPhase.PROBING
        try:
            if self.tiers is not None:
                await self._prepare_signing()
            results = await asyncio.gather(
                self._attack(session, SanitizedEnvelope(
                    candidate_text=counterfactual_text,
                    candidate_sha256=sha256_text(counterfactual_text),
                    phase="counterfactual",
                )),
                self._attack(session, SanitizedEnvelope(
                    candidate_text=control_text,
                    candidate_sha256=sha256_text(control_text),
                    phase="control",
                )),
                return_exceptions=True,
            )
        finally:
            session.phase = SessionPhase.FINISHED
            session.touch()
        counterfactual, control = results
        if isinstance(counterfactual, BaseException):
            raise counterfactual
        if isinstance(control, BaseException):
            raise control
        validate_attack_result(counterfactual)
        validate_attack_result(control)
        aliases = [session.subject.canonical_identity, *session.subject.aliases]
        counterfactual_rank, _ = _subject_confidence(counterfactual, aliases)
        control_rank, _ = _subject_confidence(control, aliases)
        if base_rank == 1 and counterfactual_rank is None and control_rank == 1:
            verdict: Literal["causal", "not_causal", "inconclusive"] = "causal"
            detail = "Base and control rank the subject first; removing the clue drops it from the top five."
        elif base_rank == 1 and counterfactual_rank is not None and control_rank == 1:
            verdict = "not_causal"
            detail = "Removing this clue did not remove the subject from the top five."
        else:
            verdict = "inconclusive"
            detail = "The base and control did not both retain the subject at rank one."
        return CausalResult(
            verdict=verdict,
            detail=detail,
            calls_used=2,
            counterfactual=counterfactual,
            control=control,
        )

    @staticmethod
    def _control_span(candidate: str, excluded: str) -> str | None:
        target_words = min(12, max(3, len(re.findall(r"[\w'-]+", excluded))))
        for sentence in re.split(r"(?<=[.!?])\s+", candidate):
            clean = sentence.strip()
            if excluded in clean or "[[CX_" in clean:
                continue
            words = list(re.finditer(r"[\w'-]+", clean))
            if len(words) < target_words:
                continue
            for start_index in range(len(words) - target_words + 1):
                window = words[start_index : start_index + target_words]
                span = clean[window[0].start() : window[-1].end()]
                if candidate.count(span) == 1:
                    return span
        return None


def parse_sse_payload(stream: str) -> list[dict[str, object]]:
    """Small helper used by tests and the recorded-demo builder."""
    return [json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: ")]
