from __future__ import annotations

import tempfile
import threading
import time
import unittest
from dataclasses import asdict
from pathlib import Path

from samassh.config import AppConfig, Target
from samassh.core import SamaSSHCore
from samassh.demo_backend import DemoBackend
from samassh.history_store import HistoryStore
from samassh.metrics import derive_metrics


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = AppConfig(target=Target(name="Demo", host="demo", username="demo"))
        self.backend = DemoBackend(); self.backend.connect()
        self.history = HistoryStore(Path(self.temp.name) / "h.sqlite3")
        self.core = SamaSSHCore(self.config, self.backend, self.history); self.core.set_connected(True)
        self.core.ingest_overview(self.backend.fetch_overview())
        a = self.backend.fetch_snapshot(); time.sleep(0.15); b = self.backend.fetch_snapshot()
        self.core.ingest_snapshot(b, derive_metrics(a, b))

    def tearDown(self):
        self.history.close(); self.temp.cleanup()

    def test_discoverable_views_have_stable_object_ids(self):
        desc = self.core.execute("view.describe")
        self.assertEqual({v["id"] for v in desc["views"]}, {"overview", "metrics", "files", "actions", "settings", "guide"})
        overview = self.core.execute("view.get", {"id": "overview"})
        self.assertEqual(overview["schema"], "samassh.view.v1")
        ids = {o["id"] for o in overview["objects"]}
        self.assertIn("overview.metric.cpu", ids); self.assertIn("overview.service.nginx.service", ids)
        self.assertEqual({b["id"] for b in overview["controls"]["buttons"]} >= {"global.refresh", "sidebar.settings"}, True)

    def test_files_and_settings_views(self):
        files = self.core.execute("view.get", {"id": "files", "path": "/srv/site"})
        self.assertIn("files.item./srv/site/index.html", {o["id"] for o in files["objects"]})
        settings = self.core.execute("view.get", {"id": "settings"})
        self.assertEqual(settings["editable"]["autonomy"], "confirm")
        restored = AppConfig.from_dict(settings["editable"]); self.assertEqual(asdict(restored), settings["editable"])
        self.assertEqual(next(b for b in settings["controls"]["buttons"] if b["id"] == "settings.save")["command"], "settings.update")

    def test_event_long_poll_wakes_on_new_event(self):
        cursor = self.core.log.cursor(); got = {}
        def waiter(): got["rows"] = self.core.log.wait(cursor, 2000)
        t = threading.Thread(target=waiter); t.start(); time.sleep(0.08)
        self.core.log.add("你", "refresh.requested", "info", "wake")
        t.join(1)
        self.assertEqual(got["rows"][-1]["action"], "refresh.requested")


if __name__ == "__main__":
    unittest.main()
