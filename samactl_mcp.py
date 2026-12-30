#!/usr/bin/env python3
"""Minimal MCP stdio bridge for SamaSSH's read-only commands (alpha)."""
from __future__ import annotations

import json
import sys

from samassh.bridge import BridgeClient
from samassh.core import CommandFailure
from samassh import __version__


TOOL_PREFIX = "samassh_"


def send(message: dict, stream=None) -> None:
    # MCP stdio transport uses one JSON-RPC message per line.
    output = stream or sys.stdout
    output.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
    output.flush()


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


def load_read_only_tools(client) -> dict[str, dict]:
    """Build the trust boundary from the bridge's declared read-only capability set.

    The returned mapping is the only source of truth for tools/call. Incoming
    MCP tool names are never transformed back into command names.
    """
    description = client.call("system.describe", {})
    commands = description.get("commands", []) if isinstance(description, dict) else []
    allowed_commands = set(description.get("read_only_commands", [])) if isinstance(description, dict) else set()
    allowed = {}
    for command in commands:
        if not isinstance(command, dict) or command.get("effect") != "read":
            continue
        name = command.get("name")
        if not isinstance(name, str) or name not in allowed_commands:
            continue
        allowed[TOOL_PREFIX + name.replace(".", "_")] = {
            "command": name,
            "description": command.get("summary", ""),
            "args": command.get("args", {}) if isinstance(command.get("args", {}), dict) else {},
        }
    return allowed


def main(client=None, stdin=None, stdout=None) -> int:
    client = client or BridgeClient()
    input_stream = stdin or sys.stdin
    output_stream = stdout or sys.stdout
    read_only_tools = None
    for line in input_stream:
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
                read_only_tools = load_read_only_tools(client)
            except CommandFailure as exc:
                send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32000, "message": exc.message}}, output_stream)
                continue
            tools = []
            for tool_name, command in read_only_tools.items():
                properties = {key: {**arg_schema(hint), "description": hint} for key, hint in command["args"].items()}
                tools.append({"name": tool_name, "description": command["description"],
                              "inputSchema": {"type": "object", "properties": properties, "additionalProperties": False}})
            result = {"tools": tools}
        elif method == "tools/call":
            params = message.get("params", {})
            name = params.get("name", "")
            args = params.get("arguments", {})
            if not isinstance(name, str):
                send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "Tool name must be a string."}}, output_stream)
                continue
            if read_only_tools is None:
                try:
                    read_only_tools = load_read_only_tools(client)
                except CommandFailure as exc:
                    send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32000, "message": exc.message}}, output_stream)
                    continue
            command = read_only_tools.get(name)
            if command is None:
                send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "Tool is not available in the read-only SamaSSH adapter."}}, output_stream)
                continue
            try:
                payload = client.call(command["command"], args if isinstance(args, dict) else {})
                text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                result = {"content": [{"type": "text", "text": text}], "isError": not payload.get("ok", False)}
            except CommandFailure as exc:
                result = {"content": [{"type": "text", "text": json.dumps(exc.payload(), ensure_ascii=False)}], "isError": True}
        elif method == "ping":
            result = {}
        else:
            send({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "Method not found."}}, output_stream)
            continue
        send({"jsonrpc": "2.0", "id": ident, "result": result}, output_stream)
    return 0


if __name__ == "__main__":
    # MCP stdio is UTF-8 on every platform, including non-UTF-8 Windows locales.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
