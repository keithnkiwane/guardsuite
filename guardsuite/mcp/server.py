"""MCP JSON-RPC 2.0 server over stdio.

Accepts newline-delimited JSON, and Content-Length framed messages.
Standard library only.
"""
from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from .tools import ToolError, call_tool, list_tools

PROTOCOL = "2024-11-05"
SERVER_INFO = {"name": "guardsuite", "version": "1.0.0"}


def handle(message: dict) -> dict | None:
    mid = message.get("id")
    method = message.get("method")
    params = message.get("params") or {}
    if mid is None:
        return None
    try:
        if method == "initialize":
            result = {
                "protocolVersion": params.get("protocolVersion") or PROTOCOL,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": list_tools()}
        elif method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            try:
                output = call_tool(name, arguments)
                is_error = False
            except ToolError as exc:
                output = {"error": str(exc)}
                is_error = True
            result = {
                "content": [{"type": "text", "text": json.dumps(output, default=str)}],
                "isError": is_error,
            }
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    except Exception as exc:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(exc)}}


def _read_message(stdin: TextIO) -> dict | None | str:
    line = stdin.readline()
    if line == "":
        return None
    stripped = line.strip()
    if not stripped:
        return ""
    if stripped.lower().startswith("content-length:"):
        headers = {"content-length": stripped.split(":", 1)[1].strip()}
        while True:
            header = stdin.readline()
            if header in {"", "\n", "\r\n"}:
                break
            if ":" in header:
                key, value = header.split(":", 1)
                headers[key.strip().lower()] = value.strip()
        length = int(headers.get("content-length") or "0")
        body = stdin.read(length)
        return json.loads(body)
    return json.loads(stripped)


def serve(stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
    inp = stdin or sys.stdin
    out = stdout or sys.stdout
    while True:
        try:
            message = _read_message(inp)
        except json.JSONDecodeError:
            response: dict[str, Any] | None = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        else:
            if message is None:
                break
            if message == "":
                continue
            response = handle(message)
        if response is not None:
            out.write(json.dumps(response, default=str) + "\n")
            out.flush()


def main() -> None:
    serve()
