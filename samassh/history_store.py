from __future__ import annotations

import sqlite3
import time
from pathlib import Path


class HistoryStore:
    """Local SQLite cache. Rows are tiny summary samples; no process arguments or data are stored."""

    FIELDS = ("cpu", "mem", "disk", "disk_read", "disk_write", "net_rx", "net_tx")

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(self.path))
        self.connection.execute("PRAGMA synchronous=NORMAL")
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS samples ("
            "ts REAL PRIMARY KEY, cpu REAL NOT NULL, mem REAL NOT NULL, disk REAL NOT NULL, "
            "disk_read REAL NOT NULL, disk_write REAL NOT NULL, net_rx REAL NOT NULL, net_tx REAL NOT NULL)"
        )
        self.connection.commit()
        self.last_prune = 0.0

    def add(self, snapshot: dict, metrics: dict) -> bool:
        if metrics.get("cpu_percent") is None:
            return False
        try:
            row = (
                float(snapshot["ts"]),
                float(metrics["cpu_percent"]),
                float(metrics["memory_percent"]),
                float(metrics["disk_percent"]),
                float(metrics["disk_read_rate"]),
                float(metrics["disk_write_rate"]),
                float(metrics["net_rx_rate"]),
                float(metrics["net_tx_rate"]),
            )
            self.connection.execute(
                "INSERT OR REPLACE INTO samples (ts,cpu,mem,disk,disk_read,disk_write,net_rx,net_tx) "
                "VALUES (?,?,?,?,?,?,?,?)", row
            )
            self.connection.commit()
            self._maybe_prune()
            return True
        except (sqlite3.Error, KeyError, TypeError, ValueError):
            return False

    def _maybe_prune(self) -> None:
        now = time.time()
        if now - self.last_prune < 3600:
            return
        self.last_prune = now
        try:
            self.connection.execute("DELETE FROM samples WHERE ts < ?", (now - 14 * 86400,))
            self.connection.commit()
        except sqlite3.Error:
            pass

    def query(self, hours: float) -> list[dict]:
        cutoff = time.time() - hours * 3600
        try:
            cursor = self.connection.execute(
                "SELECT ts,cpu,mem,disk,disk_read,disk_write,net_rx,net_tx FROM samples "
                "WHERE ts >= ? ORDER BY ts", (cutoff,)
            )
            return [{
                "t": row[0], "cpu": row[1], "mem": row[2], "disk": row[3],
                "disk_read": row[4], "disk_write": row[5], "net_rx": row[6], "net_tx": row[7],
            } for row in cursor.fetchall()]
        except sqlite3.Error:
            return []

    def count(self) -> int:
        try:
            return int(self.connection.execute("SELECT COUNT(*) FROM samples").fetchone()[0])
        except sqlite3.Error:
            return 0

    def close(self) -> None:
        try:
            self.connection.close()
        except sqlite3.Error:
            pass
