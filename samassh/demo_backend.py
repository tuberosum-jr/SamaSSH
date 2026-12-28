from __future__ import annotations

import math
import time
from datetime import datetime

from .config import ActionSpec


REAL_FILES = {
    "/srv/site/index.html": "<!doctype html>\n<h1>Example service</h1>\n",
    "/srv/site/app.js": "console.log('This is demo data. Connect a real target to inspect real files.');\n",
    "/srv/site/config.json": '{"name":"demo"}\n',
}


class DemoBackend:
    def __init__(self):
        self.started = time.monotonic()
        self.connected = False

    def connect(self, passphrase=None):
        self.connected = True

    def close(self):
        self.connected = False

    def is_connected(self):
        return self.connected

    def _assert(self):
        if not self.connected:
            raise RuntimeError("Not connected.")

    def fetch_overview(self):
        self._assert()
        return {"hostname": "demo-host", "checked_at": time.time(),
                "services": {"ssh.service": "active", "nginx.service": "active", "cron.service": "active"}}

    def fetch_snapshot(self):
        self._assert()
        elapsed = max(0.0, time.monotonic() - self.started)
        seconds = elapsed + 600.0
        phase = seconds / 1800.0
        procs = [
            {"pid": 1, "name": "systemd", "cmdline": "/sbin/init", "ticks": 800, "rss": 11_500_000, "read_bytes": 1_100_000, "write_bytes": 240_000},
            {"pid": 812, "name": "node", "cmdline": "/usr/bin/node /srv/app/server.js", "ticks": int(seconds * 4.2), "rss": 94_000_000, "read_bytes": 30_000_000, "write_bytes": int(seconds * 48_000)},
            {"pid": 744, "name": "nginx", "cmdline": "nginx: worker process", "ticks": int(seconds * 0.6), "rss": 9_800_000, "read_bytes": 8_000_000, "write_bytes": int(seconds * 22_000)},
            {"pid": 521, "name": "sshd", "cmdline": "sshd: deploy@notty", "ticks": int(seconds * 0.3), "rss": 7_200_000, "read_bytes": 500_000, "write_bytes": 20_000},
            {"pid": 430, "name": "systemd-journal", "cmdline": "/usr/lib/systemd/systemd-journald", "ticks": 1200, "rss": 23_000_000, "read_bytes": 5_000_000, "write_bytes": int(seconds * 2_500)},
            {"pid": 339, "name": "sshd", "cmdline": "sshd: /usr/sbin/sshd -D [listener]", "ticks": 200, "rss": 6_000_000, "read_bytes": 100_000, "write_bytes": 5_000},
        ]
        used = 412_000_000 + int(20_000_000 * (0.5 + 0.5 * math.sin(phase * 4)))
        total = 1_024_000_000
        return {
            "ts": time.time(), "hostname": "demo-host",
            "cpu": {"total": int(seconds * 100), "idle": int(seconds * 96.4)},
            "memory": {"total": total, "available": total - used},
            "disk": {"total": 26_000_000_000, "free": 17_300_000_000 + int(200_000_000 * (0.5 + 0.5 * math.sin(phase * 2)))},
            "disk_io": {"read": int(seconds * 22_000), "write": int(seconds * 68_000)},
            "network": {"rx": int(seconds * 39_000), "tx": int(seconds * 48_000)},
            "loadavg": [round(0.20 + 0.08 * math.sin(phase * 5), 2), 0.14, 0.09],
            "uptime": 432_000 + seconds, "processes": procs,
        }

    def run_action(self, action: ActionSpec):
        self._assert()
        time.sleep(0.45)
        return {"exit_code": 0, "stdout": "Demo only — no real command was executed.\n", "stderr": "", "duration_s": 0.45, "command": action.command}

    def list_dir(self, path):
        self._assert()
        if path == "/":
            return [{"name": "srv", "path": "/srv", "is_dir": True, "size": 0, "mtime": time.time() - 86400}]
        if path == "/srv":
            return [{"name": "site", "path": "/srv/site", "is_dir": True, "size": 0, "mtime": time.time() - 300}]
        if path == "/srv/site":
            return [{"name": name.rsplit("/", 1)[1], "path": name, "is_dir": False, "size": len(data.encode()), "mtime": time.time() - 600} for name, data in REAL_FILES.items()]
        if path in REAL_FILES:
            return [{"name": path.rsplit("/", 1)[1], "path": path, "is_dir": False, "size": len(REAL_FILES[path].encode()), "mtime": time.time() - 600}]
        raise RuntimeError(f"No such directory: {path}")

    def read_file(self, path, max_bytes=264000):
        self._assert()
        if path not in REAL_FILES:
            raise RuntimeError("No such demo file.")
        return REAL_FILES[path].encode()[:max_bytes]
