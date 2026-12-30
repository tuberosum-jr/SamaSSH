from __future__ import annotations

import codecs
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass

from . import __version__
from .config import ActionSpec, AppConfig
from .history_store import HistoryStore


class CommandFailure(Exception):
    def __init__(self, code: str, message: str, hint: str = "", retryable: bool = False):
        super().__init__(message)
        self.code, self.message, self.hint, self.retryable = code, message, hint, retryable

    def payload(self) -> dict:
        return {"ok": False, "error": {"code": self.code, "message": self.message, "hint": self.hint, "retryable": self.retryable}}


@dataclass
class Activity:
    id: int
    ts: float
    actor: str
    action: str
    status: str
    summary: str
    detail: str = ""
    target_id: str = ""
    view: str = ""
    revision: int = 0

    def public(self, verbose: bool = False) -> dict:
        data = asdict(self)
        if not verbose:
            data.pop("detail", None)
        return data


class ActivityLog:
    def __init__(self, maxlen: int = 500):
        self.events: deque[Activity] = deque(maxlen=maxlen)
        self._next = 1
        self._lock = threading.Condition()
        self.listeners = []

    def add(self, actor: str, action: str, status: str, summary: str, detail: str = "", target_id: str = "", view: str = "", revision: int = 0) -> Activity:
        with self._lock:
            event = Activity(self._next, time.time(), actor, action, status, summary, detail, target_id, view, revision)
            self._next += 1
            self.events.append(event)
            self._lock.notify_all()
        for callback in list(self.listeners):
            try:
                callback(event)
            except Exception:
                pass
        return event

    def list(self, limit: int = 20, since: int = 0, verbose: bool = False) -> list[dict]:
        with self._lock:
            rows = [event for event in self.events if event.id > since][-max(1, min(200, limit)):]
        return [event.public(verbose) for event in rows]

    def cursor(self) -> int:
        return self._next - 1

    def wait(self, since: int, timeout_ms: int = 1000) -> list[dict]:
        """Long-poll: return only events newer than since, waiting up to timeout."""
        deadline = time.monotonic() + max(0, min(30000, int(timeout_ms))) / 1000.0
        with self._lock:
            while self._next - 1 <= since:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                self._lock.wait(remaining)
            rows = [event for event in self.events if event.id > since]
        return [event.public() for event in rows]

    def page(self, since: int = 0, limit: int = 50, verbose: bool = False) -> tuple[list[dict], bool]:
        """Return the earliest events after ``since``, without skipping a tail."""
        with self._lock:
            rows = [event for event in self.events if event.id > since]
            has_more = len(rows) > limit
            rows = rows[:limit]
        return [event.public(verbose) for event in rows], has_more


COMMANDS = [
    {"name": "system.describe", "summary": "Describe views, commands, permissions and target.", "args": {}, "effect": "read"},
    {"name": "view.describe", "summary": "Discover semantic views and their parameters.", "args": {}, "effect": "read"},
    {"name": "view.get", "summary": "Read a semantic view: stable objects, values, states and affordances.", "args": {"id": "overview|metrics|files|actions|settings|guide", "range": "1h|6h|24h|7d", "verbose": "bool", "present": "bool"}, "effect": "read"},
    {"name": "events.wait", "summary": "Long-poll the shared event stream after a cursor.", "args": {"cursor": "int", "timeout_ms": "0..30000", "limit": "1..200"}, "effect": "read"},
    {"name": "overview.get", "summary": "Legacy compact overview (prefer view.get id=overview).", "args": {}, "effect": "read", "legacy": True},
    {"name": "metrics.current", "summary": "Legacy latest metrics (prefer view.get id=metrics).", "args": {}, "effect": "read", "legacy": True},
    {"name": "metrics.summary", "summary": "Legacy compact min/avg/max over local history.", "args": {"range": "1h|6h|24h|7d", "verbose": "bool"}, "effect": "read", "legacy": True},
    {"name": "processes.top", "summary": "Legacy top-process list; also included in the metrics view.", "args": {"by": "memory|cpu|io", "limit": "1..20"}, "effect": "read", "legacy": True},
    {"name": "actions.list", "summary": "Legacy action metadata (prefer view.get id=actions).", "args": {}, "effect": "read", "legacy": True},
    {"name": "activity.list", "summary": "Recent events from humans and AIs using this console.", "args": {"limit": "1..200", "verbose": "bool"}, "effect": "read"},
    {"name": "changes.since", "summary": "Events newer than an activity cursor.", "args": {"cursor": "int", "limit": "1..200", "verbose": "bool"}, "effect": "read"},
    {"name": "files.list", "summary": "List one absolute remote directory and render it in the Files view.", "args": {"path": "string", "present": "bool"}, "effect": "read"},
    {"name": "files.read", "summary": "Read a UTF-8 remote text file and preview it instead of dumping unbounded text.", "args": {"path": "string", "max_bytes": "int"}, "effect": "read"},
    {"name": "refresh", "summary": "Ask all clients to refresh target overview and metrics now.", "args": {}, "effect": "write", "safety": "safe"},
    {"name": "connection.connect", "summary": "Start the same SSH connection flow as the sidebar button.", "args": {}, "effect": "write", "safety": "safe"},
    {"name": "settings.open", "summary": "Open the same graphical target/policy settings dialog a human uses.", "args": {}, "effect": "ui", "safety": "safe"},
    {"name": "settings.update", "summary": "Apply a full settings object (from view.get id=settings editable) through the GUI save path and policy.", "args": {"config": "object"}, "effect": "write", "safety": "config"},
    {"name": "language.set", "summary": "Change the saved UI language (zh|en); applies after restart.", "args": {"language": "zh|en"}, "effect": "write", "safety": "config"},
    {"name": "ui.dock.clear", "summary": "Clear the local activity dock view (no audit event is removed).", "args": {}, "effect": "ui", "safety": "safe"},
    {"name": "action.request", "summary": "Request a configured action; confirm mode creates a GUI approval.", "args": {"id": "action id"}, "effect": "write", "safety": "action"},
]


class SamaSSHCore:
    """Tk-independent state, compact command results and a shared activity timeline."""

    SCHEMA = "samassh.command.v1"

    def __init__(self, config: AppConfig, backend, history: HistoryStore):
        self.config, self.backend, self.history = config, backend, history
        self.log = ActivityLog()
        self.overview: dict | None = None
        self.snapshot: dict | None = None
        self.metrics: dict | None = None
        self._previous_snapshot: dict | None = None
        self.connected = False
        self.revision = 0
        self._lock = threading.RLock()

    # ---- ingestion ----
    def ingest_overview(self, data: dict) -> None:
        with self._lock:
            self.overview = data
            self.revision += 1

    def ingest_snapshot(self, snapshot: dict, metrics: dict) -> None:
        with self._lock:
            self._previous_snapshot = self.snapshot
            self.snapshot = snapshot
            self.metrics = metrics
            self.history.add(snapshot, metrics)
            self.revision += 1

    def set_connected(self, connected: bool) -> None:
        with self._lock:
            if self.connected != bool(connected):
                self.connected = bool(connected)
                self.revision += 1

    def touch(self) -> None:
        with self._lock:
            self.revision += 1

    # ---- helpers ----
    def _target_public(self) -> dict:
        target = self.config.target
        return {"name": target.name if target else "demo", "host": target.host if target else "demo", "username": target.username if target else "demo"}

    def _need(self, value, name: str):
        if value is None:
            raise CommandFailure("state_not_ready", f"No {name} sample yet.", "Wait for the console to finish its first refresh, then retry.", True)
        return value

    def _metric_stats(self, method: str, args: dict) -> dict:
        ranges = {"1h": 1.0, "6h": 6.0, "24h": 24.0, "7d": 168.0}
        rng = str(args.get("range", "1h"))
        if rng not in ranges:
            raise CommandFailure("invalid_argument", "range must be one of 1h,6h,24h,7d.", "Example: range=1h")
        points = self.history.query(ranges[rng])
        cutoff = time.time() - ranges[rng] * 3600
        points = [p for p in points if p["t"] >= cutoff]
        if not points:
            raise CommandFailure("no_samples", "No local history in this range yet.", "Keep the console connected and try a shorter range.")
        result = {"ok": True, "schema": self.SCHEMA, "range": rng, "samples": len(points), "source": "local-history",
                  "since": round(points[0]["t"], 3), "until": round(points[-1]["t"], 3)}
        for key, label in (("cpu", "cpu_percent"), ("mem", "memory_percent"), ("disk", "disk_percent")):
            vals = [float(p[key]) for p in points]
            result[label] = {"now": round(vals[-1], 2), "min": round(min(vals), 2), "avg": round(sum(vals) / len(vals), 2), "max": round(max(vals), 2)}
        for key in ("disk_read", "disk_write", "net_rx", "net_tx"):
            vals = [float(p[key]) for p in points]
            result[key + "_bps"] = {"now": round(vals[-1]), "avg": round(sum(vals) / len(vals)), "max": round(max(vals))}
        if args.get("verbose"):
            step = max(1, len(points) // 24)
            result["points"] = [{k: round(float(p[k]), 2) if k != "t" else round(p[k], 3) for k in ("t", "cpu", "mem", "disk", "disk_read", "disk_write", "net_rx", "net_tx")} for p in points[::step]]
        return result

    def execute(self, name: str, args: dict | None = None, actor: str = "ai") -> dict:
        args = args or {}
        if name not in {item["name"] for item in COMMANDS}:
            raise CommandFailure("unknown_command", f"Unknown command: {name}", "Call system.describe for available commands.")
        if name == "system.describe":
            from .views import describe_views, VIEW_SCHEMA
            return {"ok": True, "schema": self.SCHEMA, "version": __version__, "target": self._target_public(),
                    "autonomy": self.config.autonomy, "view_schema": VIEW_SCHEMA,
                    "read_only_commands": [c["name"] for c in COMMANDS if c.get("effect") == "read"],
                    "commands": COMMANDS, "views": describe_views(self)["views"],
                    "actions": [{"id": a.id, "title": a.title, "description": a.description, "risk": a.risk} for a in self.config.actions]}
        if name == "view.describe":
            from .views import describe_views
            return describe_views(self)
        if name == "view.get":
            from .views import get_view
            return get_view(self, args)
        if name == "events.wait":
            try:
                cursor = int(args.get("cursor", self.log.cursor()))
                timeout_ms = int(args.get("timeout_ms", 1000))
                limit = int(args.get("limit", 50))
            except (TypeError, ValueError):
                raise CommandFailure("invalid_argument", "cursor, timeout_ms and limit must be integers.")
            if not 1 <= limit <= 200:
                raise CommandFailure("invalid_argument", "limit must be an integer from 1 to 200.")
            timeout_ms = max(0, min(30000, timeout_ms))
            rows = self.log.wait(cursor, timeout_ms)
            delivered = rows[:limit]
            next_cursor = delivered[-1]["id"] if delivered else cursor
            return {"ok": True, "events": delivered, "cursor": next_cursor, "timed_out": not rows, "has_more": len(rows) > len(delivered)}
        if name in ("action.request", "refresh", "connection.connect", "settings.open", "settings.update", "language.set", "ui.dock.clear"):
            if name == "action.request":
                action = next((a for a in self.config.actions if a.id == str(args.get("id", ""))), None)
                if not action:
                    raise CommandFailure("unknown_action", "No such configured action.", "Call view.get id=actions.")
                if self.config.autonomy == "read_only":
                    raise CommandFailure("policy_read_only", "This target is read-only.", "Change autonomy only in local config.")
            raise CommandFailure("gui_required", f"{name} must be handled by the desktop application.", "Keep the SamaSSH GUI running.")
        if name == "activity.list":
            rows = self.log.list(limit=int(args.get("limit", 20)), verbose=bool(args.get("verbose")))
            return {"ok": True, "events": rows, "cursor": self.log.cursor()}
        if name == "changes.since":
            try:
                cursor = int(args.get("cursor", 0))
                limit = int(args.get("limit", 50))
            except (TypeError, ValueError):
                raise CommandFailure("invalid_argument", "cursor and limit must be integers.")
            if not 1 <= limit <= 200:
                raise CommandFailure("invalid_argument", "limit must be an integer from 1 to 200.")
            rows, has_more = self.log.page(cursor, limit, bool(args.get("verbose")))
            next_cursor = rows[-1]["id"] if rows else cursor
            return {"ok": True, "events": rows, "cursor": next_cursor, "has_more": has_more}
        if name == "overview.get":
            ov = self._need(self.overview, "overview")
            result = {"ok": True, "schema": self.SCHEMA, "target": self._target_public(), "hostname": ov.get("hostname"),
                      "age_s": round(max(0, time.time() - float(ov.get("checked_at", time.time()))), 1),
                      "services": [{"name": unit, "state": state} for unit, state in ov.get("services", {}).items()]}
            if self.metrics:
                result["summary"] = self._current_compact()
            return result
        if name == "metrics.current":
            return {"ok": True, "schema": self.SCHEMA, **(self._current_compact())}
        if name == "metrics.summary":
            return self._metric_stats(name, args)
        if name == "processes.top":
            metrics = self._need(self.metrics, "metrics")
            by = str(args.get("by", "memory")).lower()
            if by not in ("memory", "cpu", "io"):
                raise CommandFailure("invalid_argument", "by must be memory, cpu or io.")
            limit = max(1, min(20, int(args.get("limit", 5))))
            key = {"memory": lambda p: p.get("rss", 0), "cpu": lambda p: p.get("cpu_percent", 0), "io": lambda p: p.get("read_rate", 0) + p.get("write_rate", 0)}[by]
            rows = sorted(metrics.get("processes", []), key=key, reverse=True)[:limit]
            return {"ok": True, "by": by, "rows": [{
                "pid": p["pid"], "name": p["name"], "cmdline": (p.get("cmdline") or "")[:100],
                "cpu_percent": round(p.get("cpu_percent", 0), 1), "rss_bytes": p.get("rss", 0),
                "read_bps": round(p.get("read_rate", 0)), "write_bps": round(p.get("write_rate", 0)),
            } for p in rows]}
        if name == "actions.list":
            return {"ok": True, "autonomy": self.config.autonomy,
                    **{"actions": [{"id": a.id, "title": a.title, "description": a.description, "risk": a.risk} for a in self.config.actions]}}
        if name == "files.list":
            path = str(args.get("path", "")).strip()
            if not path.startswith("/"):
                raise CommandFailure("invalid_argument", "path must be absolute.", "Example: /etc")
            try:
                entries = self.backend.list_dir(path)
            except CommandFailure:
                raise
            except Exception as exc:
                raise CommandFailure("backend_error", str(exc), "Check the path and connection.") from exc
            self.files_path = path; self.files_entries = entries
            return {"ok": True, "path": path, "entries": entries}
        if name == "files.read":
            path = str(args.get("path", "")).strip()
            if not path.startswith("/"):
                raise CommandFailure("invalid_argument", "path must be absolute.")
            try:
                limit = max(1, min(264000, int(args.get("max_bytes", 264000))))
            except (TypeError, ValueError):
                raise CommandFailure("invalid_argument", "max_bytes must be an integer.")
            try:
                raw = self.backend.read_file(path, max_bytes=limit + 1)
            except CommandFailure:
                raise
            except Exception as exc:
                raise CommandFailure("backend_error", str(exc), "Check the path and connection.") from exc
            truncated = len(raw) > limit
            data = raw[:limit]
            try:
                decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
                text = decoder.decode(data, final=not truncated)
            except UnicodeDecodeError as exc:
                raise CommandFailure("not_text", "File is not valid UTF-8 text.", "Only text files can be read in this alpha.")
            return {"ok": True, "path": path, "bytes": len(data), "truncated": truncated, "text": text}
        raise CommandFailure("not_implemented", "Command handler is not implemented.")

    def _current_compact(self) -> dict:
        metrics = self._need(self.metrics, "metrics")
        snapshot = self._need(self.snapshot, "snapshot")
        return {
            "ts": round(snapshot["ts"], 3), "age_s": round(max(0, time.time() - snapshot["ts"]), 1),
            "cpu_percent": None if metrics["cpu_percent"] is None else round(metrics["cpu_percent"], 2),
            "memory": {"percent": round(metrics["memory_percent"], 1), "used_bytes": metrics["memory_used"], "total_bytes": metrics["memory_total"]},
            "disk": {"percent": round(metrics["disk_percent"], 1), "free_bytes": metrics["disk_free"], "total_bytes": metrics["disk_total"]},
            "io": {"read_bps": round(metrics["disk_read_rate"]), "write_bps": round(metrics["disk_write_rate"])},
            "network": {"rx_bps": round(metrics["net_rx_rate"]), "tx_bps": round(metrics["net_tx_rate"])},
            "loadavg": snapshot.get("loadavg", []), "uptime_s": round(snapshot.get("uptime", 0), 1),
        }

    def record_user_read(self, name: str, result: dict, actor: str = "ai") -> Activity:
        """Audit externally-visible commands without dumping their payload into the timeline."""
        if name in ("activity.list", "changes.since", "system.describe", "view.describe", "events.wait"):
            return None
        summary = ""
        if name == "view.get":
            summary = f"view={result.get('view', {}).get('id')} objects={len(result.get('objects', []))}"
        elif name == "overview.get":
            summary = f"host={result.get('hostname')} services={len(result.get('services', []))}"
        elif name == "metrics.current":
            summary = f"cpu={result.get('cpu_percent')}% mem={result.get('memory', {}).get('percent')}%"
        elif name == "metrics.summary":
            summary = f"range={result.get('range')} samples={result.get('samples')} cpu_avg={result.get('cpu_percent', {}).get('avg')}%"
        elif name == "processes.top":
            summary = f"by={result.get('by')} top={[row.get('name') for row in result.get('rows', [])[:3]]}"
        elif name == "actions.list":
            summary = f"{len(result.get('actions', []))} configured actions"
        elif name.startswith("files."):
            summary = f"path={result.get('path')}"
        else:
            summary = "ok"
        return self.log.add(actor, name, "ok", summary)
