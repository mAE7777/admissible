import json
import logging
from datetime import UTC, datetime

from admissible.models import TraceEvent

logger = logging.getLogger("admissible.operations")


def configure() -> None:
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler())
    logger.propagate = False
    logger.setLevel(logging.INFO)


def _emit(event: str, **fields: object) -> None:
    logger.info(json.dumps({"timestamp": datetime.now(UTC).isoformat(), "event": event, **fields}))


def readiness(*, status: str, ollama_ready: bool, openai_configured: bool) -> None:
    _emit("readiness", status=status, ollama_ready=ollama_ready, openai_configured=openai_configured)


def run_started(run_id: str, *, remote_consent: bool) -> None:
    _emit("run_started", run_id=run_id, remote_consent=remote_consent)


def run_finished(run_id: str, event: TraceEvent) -> None:
    _emit(
        "run_finished", run_id=run_id, outcome=event.phase, reason=event.reason, calls_used=event.calls_used,
        tiers={tier.tier: tier.status for tier in event.tiers},
    )


def run_cancelled(run_id: str) -> None:
    _emit("run_cancelled", run_id=run_id)
