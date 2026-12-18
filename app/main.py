"""HTTP layer: the response envelope, error mapping and the three endpoints."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from . import access, store
from .errors import ToolError
from .store import Record
from .tools import TOOLS

HTTP_STATUS = {"invalid_request": 400, "forbidden": 403, "not_found": 404, "needs_clarification": 422}
ENVELOPE = 'Send a JSON object: {"caller_id": "...", "role": "teen|parent|coach", "args": {...}}.'

app = FastAPI(title="Alcovia assistant tools")
store.load()  # original data + replay of the action log


def envelope_error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"ok": False, "error": {"code": code, "message": message}}, status_code=status)


@app.exception_handler(ToolError)
async def tool_error(_: Request, error: ToolError) -> JSONResponse:
    return envelope_error(error.code, error.message, HTTP_STATUS[error.code])


@app.exception_handler(HTTPException)
async def http_error(_: Request, error: HTTPException) -> JSONResponse:
    """Framework errors (unknown path, wrong method) are returned in the envelope too."""
    code = "not_found" if error.status_code == 404 else "invalid_request"
    message = f"{error.detail}. Endpoints: GET /tools, POST /tools/<tool_name>, POST /reset."
    return envelope_error(code, message, error.status_code)


@app.exception_handler(Exception)
async def unexpected_error(_: Request, __: Exception) -> JSONResponse:
    """A bug: keep the envelope (only four codes exist), reveal nothing about internals."""
    message = "Internal error in the tool service, not caused by this request. Try again later."
    return envelope_error("invalid_request", message, 500)


# Handlers are async and tool execution never awaits, so the event loop runs calls and resets one at a time:
# no lock is needed.


@app.get("/tools")
async def list_tools() -> Record:
    return {"tools": [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
                      for t in TOOLS.values()]}


@app.post("/reset")
async def reset() -> Record:
    store.reset()
    return {"ok": True, "data": {"reset": True}}


@app.post("/tools/{name}")
async def call_tool(name: str, request: Request) -> Record:
    if name not in TOOLS:
        raise ToolError("not_found", "There is no such tool. GET /tools lists the available tools.")
    try:
        body = await request.json()
    except (ValueError, RecursionError):  # not JSON, or nested too deeply to parse
        raise ToolError("invalid_request", f"The request body is not valid JSON. {ENVELOPE}") from None
    if not isinstance(body, dict):
        raise ToolError("invalid_request", f"The request body must be a JSON object. {ENVELOPE}")
    caller_id, role, args = body.get("caller_id"), body.get("role"), body.get("args")
    if not all(isinstance(value, str) and value.strip() for value in (caller_id, role)):
        raise ToolError("invalid_request", f"caller_id and role must be non-blank strings. {ENVELOPE}")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ToolError("invalid_request", f"args must be a JSON object. {ENVELOPE}")
    caller = access.identify(caller_id, role)
    return {"ok": True, "data": TOOLS[name].call(caller, args)}
