#!/usr/bin/env python3
"""SamaSSH local CLI — a thin JSON client for an unlocked SamaSSH GUI session."""
from __future__ import annotations

import json
import sys

from samassh.bridge import BridgeClient
from samassh.config import app_home, config_path, example_config
from samassh.core import CommandFailure


def parse_value(text: str):
    if text[:1] in ("{", "["):
        try:
            return json.loads(text)
        except ValueError:
            pass
    lower = text.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
        return int(text)
    return text


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    compact = "--json" in raw
    raw = [item for item in raw if item != "--json"]
    if not raw or raw[0] in ("help", "-h", "--help"):
        print("samactl — SamaSSH local JSON command line\n")
        print("  samactl init                         write a safe example config")
        print("  samactl overview.get                 any command from system.describe")
        print("  samactl metrics.summary range=1h     key=value becomes an argument")
        print("  samactl processes.top by=memory limit=5")
        print("  samactl actions.list")
        print("  samactl action.request id=<action>   may create a GUI approval")
        print("  samactl activity.list limit=20")
        print("  samactl system.describe             command catalog (compact with --json)")
        print("\nThe desktop application must be running: CLI reuses its authenticated SSH session.")
        return 0
    if raw[0] == "init":
        if config_path().exists():
            print(f"Config already exists: {config_path()}")
            return 1
        config_path().parent.mkdir(parents=True, exist_ok=True)
        config_path().write_text(json.dumps(example_config(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Wrote example config: {config_path()}\nEdit host/key_path/actions, then start SamaSSH.")
        return 0
    name = raw[0]
    args: dict = {}
    for token in raw[1:]:
        if "=" not in token:
            print(f"Expected key=value, got: {token}", file=sys.stderr)
            return 2
        key, value = token.split("=", 1)
        args[key] = parse_value(value)
    try:
        result = BridgeClient().call(name, args)
    except CommandFailure as exc:
        result = exc.payload()
    if compact:
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
