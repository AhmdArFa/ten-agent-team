"""Bundled local MCP server, original implementation.

Read only public web tools over stdio JSON-RPC, so MCP is available out
of the box with no installs, keys, cookies, or accounts:
  search_web   public web search (Bing RSS and Wikipedia)
  fetch_page   fetch one public page as text, SSRF guarded
Run with: python -m team.mcp_server
"""
from __future__ import annotations

import json
import sys

from .websearch import (WebSearchUnavailable, fetch_public_page,
                        public_search)

TOOLS = [
    {
        "name": "search_web",
        "description": "Search public web sources and return cited "
                       "results with titles and links. Read only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 8},
            },
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "fetch_page",
        "description": "Fetch one public http or https page as text. "
                       "Private addresses and LinkedIn are refused. "
                       "Read only.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
        "annotations": {"readOnlyHint": True},
    },
]


def _result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def handle(message: dict):
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}
    if method == "initialize":
        return _result(request_id, {
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ten-agent-team-builtin",
                           "version": "1.0"},
        })
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            if name == "search_web":
                sources = public_search(
                    str(arguments.get("query") or ""),
                    limit=int(arguments.get("limit") or 6))
                payload = {"results": sources}
            elif name == "fetch_page":
                payload = {"results": [fetch_public_page(
                    str(arguments.get("url") or ""))]}
            else:
                return _error(request_id, -32602, f"Unknown tool {name}")
        except WebSearchUnavailable as e:
            return _result(request_id, {
                "content": [{"type": "text", "text": str(e)}],
                "isError": True})
        except Exception as e:  # noqa: BLE001
            return _result(request_id, {
                "content": [{"type": "text",
                             "text": f"Tool failed: {type(e).__name__}"}],
                "isError": True})
        return _result(request_id, {
            "content": [{"type": "text",
                         "text": json.dumps(payload, ensure_ascii=False)}],
            "structuredContent": payload,
            "isError": False,
        })
    if request_id is None:
        return None  # notification, no reply
    return _error(request_id, -32601, f"Unknown method {method}")


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        reply = handle(message)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
