"""Remote (HTTP) MCP endpoint for GuardSuite, so claude.ai and the phone app can connect.

Put this file at guardsuite/mcp_http.py, then in the FastAPI app:

    from guardsuite.mcp_http import router as mcp_router
    app.include_router(mcp_router)

Set the MCP_KEY environment variable to a long random string.
"""
import os
import secrets

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from guardsuite.mcp.server import handle

router = APIRouter()


def _error(code: int, message: str) -> JSONResponse:
    body = {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}
    return JSONResponse(body, status_code=400)


@router.post("/mcp/{key}")
async def mcp_endpoint(key: str, request: Request):
    expected = os.environ.get("MCP_KEY", "")
    if not expected or not secrets.compare_digest(key.encode(), expected.encode()):
        return Response(status_code=404)
    try:
        message = await request.json()
    except ValueError:
        return _error(-32700, "Parse error")
    if not isinstance(message, dict):
        return _error(-32600, "Invalid request")
    reply = await run_in_threadpool(handle, message)
    if reply is None:  # notifications get no body
        return Response(status_code=202)
    return JSONResponse(reply)
