from __future__ import annotations

import copy
import io
import json
import tempfile
import time
import unittest
from pathlib import Path

import samactl_mcp
from samassh.config import ActionSpec, AppConfig, Target
from samassh.core import CommandFailure, SamaSSHCore
from samassh.demo_backend import DemoBackend, REAL_FILES
from samassh.history_store import HistoryStore
from samassh.metrics import derive_metrics
from samassh.settings_diff import build_settings_diff, format_settings_diff


class CoreFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = AppConfig(
            target=Target(name="Demo", host="demo", username="demo", port=22, services=["ssh.service"]),
            actions=[
                ActionSpec("reload-web", "Reload web server", "Reload", "systemctl reload nginx.service"),
                ActionSpec("disk-usage", "Disk usage", "Disk", "df -h /", "read_only"),
            ],
        )
        self.backend = DemoBackend(); self.backend.connect()
        self.history = HistoryStore(Path(self.temp.name) / "h.sqlite3")
        self.core = SamaSSHCore(self.config, self.backend, self.history)
        self.core.set_connected(True)
        self.core.ingest_overview(self.backend.fetch_overview())
        a = self.backend.fetch_snapshot(); time.sleep(0.01); b = self.backend.fetch_snapshot()
        self.core.ingest_snapshot(b, derive_metrics(a, b))

    def tearDown(self):
        self.history.close(); self.temp.cleanup()


class EventsAndFilesRegressionTests(CoreFixture):
    def test_events_wait_limit_never_skips_unreturned_events(self):
        cursor = self.core.log.cursor()
        for n in range(3):
            self.core.log.add("AI", f"test.{n}", "ok", f"event {n}")
        seen = []
        current = cursor
        for _ in range(3):
            result = self.core.execute("events.wait", {"cursor": current, "timeout_ms": 0, "limit": 1})
            self.assertEqual(len(result["events"]), 1)
            seen.append(result["events"][0]["id"])
            self.assertEqual(result["cursor"], result["events"][-1]["id"])
            current = result["cursor"]
        self.assertEqual(seen, [cursor + 1, cursor + 2, cursor + 3])
        done = self.core.execute("events.wait", {"cursor": current, "timeout_ms": 0, "limit": 1})
        self.assertEqual(done["events"], [])
        self.assertEqual(done["cursor"], current)
        self.assertFalse(done["has_more"])

    def test_changes_since_pages_forward_without_loss(self):
        cursor = self.core.log.cursor()
        for n in range(3):
            self.core.log.add("AI", f"test.{n}", "ok", f"event {n}")
        first = self.core.execute("changes.since", {"cursor": cursor, "limit": 1})
        second = self.core.execute("changes.since", {"cursor": first["cursor"], "limit": 1})
        third = self.core.execute("changes.since", {"cursor": second["cursor"], "limit": 1})
        self.assertEqual([e["id"] for e in first["events"] + second["events"] + third["events"]],
                         [cursor + 1, cursor + 2, cursor + 3])
        self.assertEqual(first["cursor"], cursor + 1)
        self.assertTrue(first["has_more"])
        self.assertFalse(third["has_more"])
        fourth = self.core.execute("changes.since", {"cursor": third["cursor"], "limit": 1})
        self.assertEqual(fourth["events"], [])
        self.assertEqual(fourth["cursor"], third["cursor"])

    def test_events_limit_validation(self):
        for name in ("events.wait", "changes.since"):
            with self.subTest(name=name):
                with self.assertRaises(CommandFailure) as caught:
                    self.core.execute(name, {"cursor": 0, "limit": 0, "timeout_ms": 0})
                self.assertEqual(caught.exception.code, "invalid_argument")

    def test_files_errors_are_structured_backend_errors(self):
        with self.assertRaises(CommandFailure) as read_error:
            self.core.execute("files.read", {"path": "/srv/site/nope.txt"})
        self.assertEqual(read_error.exception.code, "backend_error")
        self.assertIn("No such demo file", read_error.exception.message)
        self.assertTrue(read_error.exception.hint)
        with self.assertRaises(CommandFailure) as list_error:
            self.core.execute("files.list", {"path": "/does-not-exist"})
        self.assertEqual(list_error.exception.code, "backend_error")
        self.assertTrue(list_error.exception.hint)

    def test_files_read_truncation_uses_requested_limit(self):
        path = "/srv/site/index.html"
        full = REAL_FILES[path].encode("utf-8")
        partial = self.core.execute("files.read", {"path": path, "max_bytes": 4})
        self.assertEqual(partial["bytes"], 4)
        self.assertTrue(partial["truncated"])
        self.assertEqual(partial["text"].encode("utf-8"), full[:4])
        whole = self.core.execute("files.read", {"path": path, "max_bytes": len(full)})
        self.assertFalse(whole["truncated"])
        self.assertEqual(whole["text"], full.decode("utf-8"))

    def test_files_list_updates_default_semantic_path(self):
        self.core.execute("files.list", {"path": "/srv"})
        view = self.core.execute("view.get", {"id": "files"})
        self.assertEqual(view["context"]["params"]["path"], "/srv")
        self.assertIn("files.item./srv/site", {o["id"] for o in view["objects"]})


class SettingsDiffRegressionTests(unittest.TestCase):
    def setUp(self):
        self.old = AppConfig(
            target=Target(name="Demo server", host="demo", username="demo", services=["ssh.service"]),
            actions=[
                ActionSpec("reload-web", "Reload web server", "Reload", "systemctl reload nginx.service"),
                ActionSpec("disk-usage", "Disk usage", "Disk", "df -h /", "read_only"),
            ],
            autonomy="confirm",
        )

    def test_added_action_is_fully_rendered_and_high_risk(self):
        new = copy.deepcopy(self.old)
        new.language = "en"
        long_command = "echo TEST-ADDED-COMMAND && " + "x" * 450
        new.actions.append(ActionSpec("test-added", "TEST added action", "Probe", long_command, "confirm"))
        diff = build_settings_diff(self.old, new)
        self.assertEqual([a["id"] for a in diff["actions"]["added"]], ["test-added"])
        self.assertIn("action_added", diff["high_risk_reasons"])
        self.assertEqual(diff["immediate_fields"], ["actions"])
        self.assertEqual(diff["restart_fields"], ["language"])
        text = format_settings_diff(diff, "zh")
        self.assertIn("[test-added]", text)
        self.assertIn("TEST added action", text)
        self.assertIn(long_command, text)
        self.assertIn("risk=confirm", text)
        self.assertIn("高风险", text)
        self.assertIn("界面语言：zh → en", text)

    def test_modified_and_deleted_actions_show_full_commands(self):
        new = copy.deepcopy(self.old)
        new.actions[0].command = "systemctl restart nginx.service"
        new.actions[0].risk = "read_only"
        new.actions.pop(1)
        diff = build_settings_diff(self.old, new)
        modified = diff["actions"]["modified"][0]
        self.assertEqual(modified["id"], "reload-web")
        self.assertEqual({f["field"] for f in modified["fields"]}, {"command", "risk"})
        self.assertEqual([a["id"] for a in diff["actions"]["deleted"]], ["disk-usage"])
        self.assertIn("action_command_changed", diff["high_risk_reasons"])
        self.assertIn("action_now_read_only", diff["high_risk_reasons"])
        text = format_settings_diff(diff, "en")
        self.assertIn("systemctl reload nginx.service", text)
        self.assertIn("systemctl restart nginx.service", text)
        self.assertIn("df -h /", text)
        self.assertIn("old → new", text)

    def test_target_fields_and_autonomy_are_structured(self):
        new = copy.deepcopy(self.old)
        new.target.host = "203.0.113.10"; new.target.port = 2222
        new.autonomy = "allow"
        diff = build_settings_diff(self.old, new)
        self.assertEqual({c["field"] for c in diff["target"]}, {"host", "port"})
        self.assertEqual(diff["autonomy"], {"old": "confirm", "new": "allow", "effect": "immediate"})
        self.assertIn("autonomy_allow", diff["high_risk_reasons"])
        self.assertEqual(diff["restart_fields"], ["target"])
        self.assertFalse(diff["has_changes"] is False)
        text = format_settings_diff(diff, "zh")
        self.assertIn("confirm → allow", text)
        self.assertIn("host：demo → 203.0.113.10", text)
        self.assertIn("port：22 → 2222", text)
        self.assertIn("不再弹窗", text)

    def test_no_changes(self):
        diff = build_settings_diff(self.old, copy.deepcopy(self.old))
        self.assertFalse(diff["has_changes"])
        self.assertEqual(diff["high_risk_reasons"], [])
        self.assertEqual(format_settings_diff(diff, "en"), "No effective settings changes.")


class FakeMCPClient:
    def __init__(self, core):
        self.core = core
        self.description = core.execute("system.describe", actor="system")
        self.calls = []

    def call(self, name, args=None):
        self.calls.append((name, args or {}))
        if name == "system.describe":
            return self.description
        command = next((c for c in self.description["commands"] if c["name"] == name), None)
        if command is None or command.get("effect") != "read":
            raise AssertionError(f"non-read command reached bridge: {name}")
        return self.core.execute(name, args or {}, actor="AI")


class MCPBoundaryRegressionTests(CoreFixture):
    def run_messages(self, messages):
        client = FakeMCPClient(self.core)
        input_stream = io.StringIO("".join(json.dumps(m) + "\n" for m in messages))
        output_stream = io.StringIO()
        rc = samactl_mcp.main(client=client, stdin=input_stream, stdout=output_stream)
        self.assertEqual(rc, 0)
        responses = [json.loads(line) for line in output_stream.getvalue().splitlines() if line.strip()]
        return client, responses

    def test_tools_list_and_call_enforce_read_only_effect(self):
        desc = self.core.execute("system.describe")
        reads = [c["name"] for c in desc["commands"] if c.get("effect") == "read"]
        non_reads = [c["name"] for c in desc["commands"] if c.get("effect") != "read"]
        self.assertGreater(len(non_reads), 5)
        self.assertEqual(set(desc["read_only_commands"]), set(reads))
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        for i, name in enumerate(non_reads, start=10):
            messages.append({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": "samassh_" + name.replace(".", "_"), "arguments": {}}})
        messages.append({"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {"name": "samassh_view_get", "arguments": {"id": "overview", "present": False}}})
        client, responses = self.run_messages(messages)
        tools = responses[1]["result"]["tools"]
        self.assertEqual({t["name"] for t in tools}, {"samassh_" + n.replace(".", "_") for n in reads})
        for response in responses[2:-1]:
            self.assertIn("error", response)
            self.assertEqual(response["error"]["code"], -32602)
        self.assertIn("content", responses[-1]["result"])
        self.assertFalse(responses[-1]["result"]["isError"])
        called = [name for name, _ in client.calls]
        self.assertEqual(called, ["system.describe", "view.get"])
        self.assertEqual(client.calls[1][1].get("present"), False)

    def test_write_tool_call_rejected_even_before_tools_list(self):
        client, responses = self.run_messages([
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "samassh_ui_dock_clear", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "samassh_action_request", "arguments": {"id": "reload-web"}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "samassh_refresh", "arguments": {}}},
        ])
        self.assertEqual([name for name, _ in client.calls], ["system.describe"])
        self.assertTrue(all("error" in r and r["error"]["code"] == -32602 for r in responses))


if __name__ == "__main__":
    unittest.main()
