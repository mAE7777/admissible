from __future__ import annotations

from contextlib import aclosing
from typing import Literal

from pydantic import Field

from admissible.controller import Controller
from admissible.models import (
    ConfirmSessionRequest,
    ProtectedSubject,
    ReasonCode,
    ReleaseReceipt,
    RosterUpload,
    StrictModel,
    TierOutcome,
)
from admissible.services.attacker import OpenAIAttacker
from admissible.services.ollama import OllamaAnonymizer
from admissible.sessions import Session, SessionStateError, SessionStore
from admissible.tiers import TierRegistry, parse_roster


class CheckInput(StrictModel):
    text: str = Field(max_length=12_000)
    subject: str = Field(max_length=200)
    task: str = Field(max_length=2000)
    roster: RosterUpload | None = None
    allow_remote: bool = False


class CheckResult(StrictModel):
    outcome: Literal["cleared", "hold", "error"]
    reason: ReasonCode
    tiers: list[TierOutcome] = Field(default_factory=list)
    cleared_text: str | None = None
    receipt: ReleaseReceipt | None = None
    session_id: str | None = None

    def omitted_fields(self) -> set[str]:
        return {name for name in ("cleared_text", "receipt", "session_id") if getattr(self, name) is None}


def create_controller(
    attacker: OpenAIAttacker | None = None, anonymizer: OllamaAnonymizer | None = None,
) -> Controller:
    return Controller(attacker or OpenAIAttacker(), anonymizer or OllamaAnonymizer(), TierRegistry())


def set_roster(session: Session, upload: RosterUpload) -> int:
    session.require_ready()
    session.roster = parse_roster(upload)
    return len(session.roster)


async def check(
    store: SessionStore, controller: Controller, request: CheckInput, *, retain_session: bool = False,
) -> CheckResult:
    session_id = None
    keep = False
    try:
        draft = store.create(request.text)
        session_id = draft.session_id
        store.confirm(session_id, ConfirmSessionRequest(
            subject=ProtectedSubject(canonical_identity=request.subject),
            task=request.task,
            identifiers=list(dict.fromkeys(
                item.value for item in draft.identifier_candidates if item.label != "Person"
            )),
            allow_remote=request.allow_remote,
        ))
        session = store.get(session_id)
        if request.roster is not None:
            set_roster(session, request.roster)
        async with aclosing(controller.events(session)) as events:
            async for event in events:
                if event.phase == "run_blocked":
                    return CheckResult(outcome="hold", reason=event.reason or "internal_error", tiers=event.tiers)
                if event.phase == "run_passed" and event.candidate is not None and event.receipt is not None:
                    keep = retain_session
                    return CheckResult(
                        outcome="cleared", reason="cleared", tiers=event.tiers,
                        cleared_text=event.candidate.text, receipt=event.receipt,
                        session_id=session_id if keep else None,
                    )
        return CheckResult(outcome="error", reason="internal_error")
    except SessionStateError as exc:
        return CheckResult(outcome="error", reason=exc.reason)
    except ValueError:
        return CheckResult(outcome="error", reason="invalid_request")
    except RuntimeError:
        return CheckResult(outcome="error", reason="internal_error")
    finally:
        if session_id is not None and not keep:
            store.delete(session_id)
