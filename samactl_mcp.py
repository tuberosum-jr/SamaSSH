#!/usr/bin/env python3
"""Minimal MCP stdio bridge for SamaSSH's read-only commands (alpha)."""
from __future__ import annotations

import json
import sys

from samassh.bridge import BridgeClient
from samassh.core import CommandFailure
from samassh import __version__


TOOL_PREFIX = "samassh_"


def send(message: dict) -> None:
    # MCP stdio transport uses one JSON-RPC message per line.
    sys.stdout.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def arg_schema(hint: str) -> dict:
    hint = str(hint)
    if hint in ("bool", "boolean"):
        return {"type": "boolean"}
    if hint in ("int", "integer") or ".." in hint:
        return {"type": "integer"}
    if hint.startswith("object"):
        return {"type": "object"}
    if "|" in hint and " " not in hint:
        return {"type": "string", "enum": hint.split("|")}
    return {"type": "string"}


def main() -> int:
    client = BridgeClient()
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        method = message.get("method")
        ident = message.get("id")
        if ident is None:
            continue
        if method == "initialize":
            params = message.get("params", {})
            protocol = params.get("protocolVersion", "2024-11-05")
            result = {"protocolVersion": protocol, "capabilities": {"tools": {}}, "serverInfo": {"name": "samassh", "version": __version__}}
        elif method == "tools/list":
            try:
                description = client.call("system.describe", {})
            except CommandFailure as exc:
                send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32000, "message": exc.message}})
                continue
            tools = []
            for command in description.get("commands", []):
                # This adapter is read-only. Write/ui commands need the human-governed
                # dialog or approval path and are intentionally not MCP tools here.
                if command.get("effect") != "read":
                    continue
                properties = {key: {**arg_schema(hint), "description": hint} for key, hint in command.get("args", {}).items()}
                tools.append({"name": TOOL_PREFIX + command["name"].replace(".", "_"), "description": command["summary"],
                              "inputSchema": {"type": "object", "properties": properties, "additionalProperties": False}})
            result = {"tools": tools}
        elif method == "tools/call":
            params = message.get("params", {})
            name = params.get("name", "")
            args = params.get("arguments", {})
            if not name.startswith(TOOL_PREFIX):
                send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "Unknown SamaSSH tool."}})
                continue
            command = name[len(TOOL_PREFIX):].replace("_", ".")
            # A few command names contain an underscore themselves; dots are converted last.
            command = name[len(TOOL_PREFIX):].replace("_", ".")
            try:
                payload = client.call(command, args if isinstance(args, dict) else {})
                text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                result = {"content": [{"type": "text", "text": text}], "isError": not payload.get("ok", False)}
            except CommandFailure as exc:
                result = {"content": [{"type": "text", "text": json.dumps(exc.payload(), ensure_ascii=False)}], "isError": True}
        elif method == "ping":
            result = {}
        else:
            send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "Method not found."}})
            continue
        send({"jsonrpc": "2.0", "id": ident, "result": result})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
