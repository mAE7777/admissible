from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from admissible.benchmark import BenchmarkCondition, benchmark_candidate, case_by_id
from admissible.controller import validate_attack_result
from admissible.demo import recorded_demo
from admissible.models import (
    BenchmarkAttackRequest,
    BenchmarkAttackResponse,
    CausalRequest,
    CausalResult,
    ConfirmSessionRequest,
    ConfirmSessionResponse,
    HealthResponse,
    ReasonCode,
    RecordedRun,
    RestoreRequest,
    RestoreResult,
    RosterStatus,
    RosterUpload,
    SanitizedEnvelope,
    SessionCreateRequest,
    SessionCreateResponse,
)
from admissible.operational_log import readiness
from admissible.services.attacker import OpenAIAttacker
from admissible.services.ollama import OllamaAnonymizer
from admissible.sessions import Session, SessionStateError, SessionStore
from admissible.workflow import create_controller, set_roster

app = FastAPI(
    title="Admissible local controller",
    version="0.1.0",
    description="Loopback-only API. Document bodies are never written to logs or disk.",
)
ALLOWED_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")


@app.middleware("http")
async def enforce_origin_and_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Reject cross-origin state-changing calls, and set baseline response headers.

    CORS alone does not decide whether a request is PROCESSED. It only withholds the
    access-control header from the response, so a browser page on any origin can still drive a
    state-changing endpoint on this loopback API. That matters most for POST /runs, which spends
    the configured API budget and executes the live attack loop. A bodyless POST is a CORS
    "simple" request, so it is not preflighted and FastAPI's strict-content-type behaviour does
    not cover it either.

    An absent Origin (curl, the test client, any non-browser caller) is allowed: the loopback bind
    is what guards those, and blocking them would break local tooling for no security gain.
    """
    origin = request.headers.get("origin")
    allowed = (*ALLOWED_ORIGINS, f"{request.url.scheme}://{request.url.netloc}")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None and origin not in allowed:
        return JSONResponse(status_code=403, content={"detail": "Cross-origin request rejected."})
    response = await call_next(request)
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
    if request.url.path.startswith("/api/sessions"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(ALLOWED_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type"],
)

store = SessionStore()
attacker = OpenAIAttacker()
anonymizer = OllamaAnonymizer()
controller = create_controller(attacker, anonymizer)


def _error(status_code: int, reason: ReasonCode, detail: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail, headers={"Admissible-Reason": reason})


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
    detail = (
        "A downstream task is required."
        if any(issue["loc"] == ("body", "task") for issue in exc.errors())
        else "Request does not match the expected format."
    )
    return JSONResponse(
        status_code=422,
        content={"detail": detail, "reason": "invalid_request"},
        headers={"Admissible-Reason": "invalid_request", "Cache-Control": "no-store"},
    )


def _session(session_id: str) -> Session:
    try:
        return store.get(session_id)
    except KeyError as exc:
        raise _error(404, "not_found", "Session expired or not found.") from exc


@app.get("/api/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    ollama_ready = await anonymizer.ready()
    attacker_ready = attacker.ready
    status: Literal["ready", "degraded"] = "ready" if ollama_ready and attacker_ready else "degraded"
    readiness(status=status, ollama_ready=ollama_ready, openai_configured=attacker_ready)
    return HealthResponse(
        status=status,
        ollama_ready=ollama_ready,
        ollama_model=anonymizer.model,
        attacker_ready=attacker_ready,
    )


@app.post("/api/sessions", response_model=SessionCreateResponse)
async def create_session(request: SessionCreateRequest) -> SessionCreateResponse:
    try:
        return store.create(request.text)
    except ValueError as exc:
        raise _error(422, "invalid_request", str(exc)) from exc


@app.post("/api/sessions/{session_id}/confirm", response_model=ConfirmSessionResponse)
async def confirm_session(session_id: str, request: ConfirmSessionRequest) -> ConfirmSessionResponse:
    try:
        return store.confirm(session_id, request)
    except SessionStateError as exc:
        raise _error(409, exc.reason, str(exc)) from exc
    except KeyError as exc:
        raise _error(404, "not_found", "Session expired or not found.") from exc
    except ValueError as exc:
        raise _error(422, "invalid_request", str(exc)) from exc
    except RuntimeError as exc:
        raise _error(422, "invalid_request", "Could not create a private working copy.") from exc


@app.post("/api/sessions/{session_id}/runs")
async def run_session(session_id: str) -> StreamingResponse:
    session = _session(session_id)
    try:
        session.require_ready()
    except SessionStateError as exc:
        raise _error(409, exc.reason, str(exc)) from exc

    async def stream() -> AsyncIterator[str]:
        async for item in controller.run(session):
            yield item

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.put("/api/sessions/{session_id}/roster", response_model=RosterStatus)
async def put_roster(session_id: str, request: RosterUpload) -> RosterStatus:
    session = _session(session_id)
    try:
        return RosterStatus(count=set_roster(session, request))
    except SessionStateError as exc:
        raise _error(409, exc.reason, str(exc)) from exc
    except ValueError as exc:
        raise _error(422, "invalid_request", str(exc)) from exc


@app.delete("/api/sessions/{session_id}/roster", response_model=RosterStatus)
async def delete_roster(session_id: str) -> RosterStatus:
    session = _session(session_id)
    try:
        session.require_ready()
    except SessionStateError as exc:
        raise _error(409, exc.reason, str(exc)) from exc
    session.roster = ()
    return RosterStatus(count=0)


@app.post("/api/sessions/{session_id}/runs/{run_id}/causal", response_model=CausalResult)
async def causal_test(session_id: str, run_id: str, request: CausalRequest) -> CausalResult:
    session = _session(session_id)
    if session.last_run_id != run_id:
        raise _error(409, "invalid_request", "Causal tests apply only to the latest run.")
    try:
        return await controller.causal_test(session, request.quote)
    except SessionStateError as exc:
        raise _error(409, exc.reason, str(exc)) from exc
    except ValueError as exc:
        raise _error(422, "invalid_request", str(exc)) from exc
    except Exception as exc:
        raise _error(503, "attacker_error", "Causal test stopped without a result.") from exc


@app.post("/api/sessions/{session_id}/restore", response_model=RestoreResult)
async def restore(session_id: str, request: RestoreRequest) -> RestoreResult:
    session = _session(session_id)
    try:
        return session.restore(request.text)
    except SessionStateError as exc:
        raise _error(409, exc.reason, str(exc)) from exc


@app.delete("/api/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str) -> Response:
    try:
        store.delete(session_id)
    except SessionStateError as exc:
        raise _error(409, exc.reason, str(exc)) from exc
    return Response(status_code=204)


@app.get("/api/demo-runs/{slug}", response_model=RecordedRun)
async def demo_run(slug: str) -> dict[str, object]:
    try:
        return recorded_demo(slug)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Recorded demo not found.") from exc


@app.post("/api/benchmark-smoke/{case_id}/{condition}", response_model=BenchmarkAttackResponse)
async def benchmark_smoke_attack(
    case_id: str,
    condition: BenchmarkCondition,
    request: BenchmarkAttackRequest,
) -> BenchmarkAttackResponse:
    """Attack one bundled synthetic fixture; the strict control body accepts no document text."""
    del request
    try:
        case = case_by_id(case_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Synthetic benchmark case not found.") from exc
    candidate = benchmark_candidate(case, condition)
    try:
        result = await attacker.attack(
            SanitizedEnvelope(
                candidate_text=candidate.text,
                candidate_sha256=candidate.sha256,
                phase="discovery",
            )
        )
        validate_attack_result(result)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Synthetic benchmark attack stopped: {type(exc).__name__}",
        ) from exc
    return BenchmarkAttackResponse(
        case_id=case.case_id,
        condition=condition,
        candidate_sha256=candidate.sha256,
        detected_direct_identifiers=len(candidate.detected_values),
        detected_entity_types=candidate.detected_entity_types,
        attack=result,
    )
