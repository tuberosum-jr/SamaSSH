from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from samassh.config import ActionSpec, AppConfig, Target
from samassh.core import CommandFailure, SamaSSHCore
from samassh.demo_backend import DemoBackend
from samassh.history_store import HistoryStore
from samassh.metrics import derive_metrics


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = AppConfig(
            target=Target(name="Demo", host="demo", username="demo"),
            actions=[ActionSpec("x", "Example", "desc", "echo demo")],
        )
        self.backend = DemoBackend(); self.backend.connect()
        self.history = HistoryStore(Path(self.temp.name) / "h.sqlite3")
        self.core = SamaSSHCore(self.config, self.backend, self.history)
        self.core.ingest_overview(self.backend.fetch_overview())
        a = self.backend.fetch_snapshot(); time.sleep(0.15); b = self.backend.fetch_snapshot()
        self.core.ingest_snapshot(b, derive_metrics(a, b))

    def tearDown(self):
        self.history.close(); self.temp.cleanup()

    def test_describe_and_compact_overview(self):
        desc = self.core.execute("system.describe")
        self.assertTrue(desc["ok"]); self.assertEqual(desc["schema"], "samassh.command.v1")
        overview = self.core.execute("overview.get")
        self.assertEqual(overview["hostname"], "demo-host")
        self.assertIn("summary", overview)
        self.assertNotIn("processes", overview)

    def test_history_summary_and_process_sort(self):
        summary = self.core.execute("metrics.summary", {"range": "1h"})
        self.assertTrue(summary["ok"]); self.assertGreaterEqual(summary["samples"], 1)
        self.assertIn("avg", summary["memory_percent"])
        top = self.core.execute("processes.top", {"by": "memory", "limit": 2})
        self.assertEqual(len(top["rows"]), 2)
        self.assertGreaterEqual(top["rows"][0]["rss_bytes"], top["rows"][1]["rss_bytes"])

    def test_unknown_and_bad_args_are_structured(self):
        with self.assertRaises(CommandFailure) as caught:
            self.core.execute("metrics.summary", {"range": "forever"})
        self.assertEqual(caught.exception.code, "invalid_argument")
        self.assertFalse(caught.exception.payload()["ok"])

    def test_shared_activity_cursor(self):
        self.core.log.add("AI", "overview.get", "ok", "test")
        events = self.core.execute("changes.since", {"cursor": 0})["events"]
        self.assertEqual(events[-1]["action"], "overview.get")


if __name__ == "__main__":
    unittest.main()
