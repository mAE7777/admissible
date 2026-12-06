from __future__ import annotations

import json
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool
from pydantic import Field, ValidationError

from admissible.models import RestoreRequest, StrictModel
from admissible.receipts import verify_receipt
from admissible.sessions import SessionStateError, SessionStore
from admissible.workflow import CheckInput, check, create_controller


class RestoreInput(RestoreRequest):
    session_id: str = Field(pattern=r"^[0-9a-f]{32}$")


class VerifyInput(StrictModel):
    receipt: dict[str, Any]
    candidate: str | None = Field(default=None, max_length=12_000)


def _result(payload: dict[str, Any], *, error: bool = False) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=True))],
        structuredContent=payload,
        isError=error,
    )


async def run_stdio() -> None:
    server: Server[object, object] = Server("admissible")
    store = SessionStore()
    controller = create_controller()
    tools = [
        Tool(name="check", description="Check a document locally. Remote GPT-5.6 is off unless explicitly authorized.",
             inputSchema=CheckInput.model_json_schema()),
        Tool(name="restore", description="Restore surrogates locally using a cleared session from this server.",
             inputSchema=RestoreInput.model_json_schema()),
        Tool(name="verify", description="Verify a receipt and optionally the exact candidate.",
             inputSchema=VerifyInput.model_json_schema()),
    ]

    async def list_tools() -> list[Tool]:
        return tools

    async def call_tool(name: str, arguments: dict[str, Any]) -> CallToolResult:
        try:
            if name == "check":
                result = await check(store, controller, CheckInput.model_validate(arguments, strict=True),
                                     retain_session=True)
                return _result(
                    result.model_dump(mode="json", exclude=result.omitted_fields()), error=result.outcome == "error",
                )
            if name == "restore":
                restore = RestoreInput.model_validate(arguments, strict=True)
                return _result(store.get(restore.session_id).restore(restore.text).model_dump(mode="json"))
            if name == "verify":
                verify = VerifyInput.model_validate(arguments, strict=True)
                candidate = verify.candidate.encode("utf-8") if verify.candidate is not None else None
                receipt = verify_receipt(json.dumps(verify.receipt).encode("utf-8"), candidate)
                return _result({"valid": True, "candidate_sha256": receipt.claims.candidate_sha256})
        except ValidationError:
            return _result({"reason": "invalid_request"}, error=True)
        except KeyError:
            return _result({"reason": "not_found"}, error=True)
        except SessionStateError as exc:
            return _result({"reason": exc.reason}, error=True)
        except (OSError, ValueError):
            if name == "verify":
                return _result({"valid": False, "reason": "invalid_receipt"}, error=True)
            return _result({"reason": "invalid_request"}, error=True)
        return _result({"reason": "invalid_request"}, error=True)

    server.list_tools()(list_tools)  # type: ignore[no-untyped-call]
    server.call_tool(validate_input=False)(call_tool)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())
