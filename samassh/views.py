"""Agent-readable semantic views.

These are not screenshots or a copy of the Tk widget tree. Each GUI page has a
canonical, machine-friendly view: stable object IDs, values, state, and the
affordances (commands) attached to those objects. The GUI is expected to use the
same identifiers for rendering and highlighting.
"""
from __future__ import annotations

import posixpath
import time
from dataclasses import asdict

from .core import CommandFailure

VIEW_SCHEMA = "samassh.view.v1"


def _l(core, zh, en):
    return en if core.config.language == "en" else zh


def _btn(control_id, label, command, args=None, enabled=True, reason="", **extra):
    item = {"id": control_id, "kind": "button", "label": label, "command": command, "args": args or {}, "enabled": bool(enabled)}
    if not enabled and reason: item["reason"] = reason
    item.update(extra)
    return item


def _fmt_bytes(value):
    value = max(0.0, float(value)); units = ["B", "KB", "MB", "GB", "TB"]; i = 0
    while value >= 1024 and i < len(units) - 1:
        value /= 1024.0; i += 1
    return f"{int(value)} B" if i == 0 else (f"{value:.0f} {units[i]}" if value >= 100 else f"{value:.1f} {units[i]}")


def _fmt_duration(seconds, en=False):
    seconds = max(0, int(seconds)); d, rem = divmod(seconds, 86400); h, rem = divmod(rem, 3600); m = rem // 60
    if en: return f"{d}d {h}h" if d else (f"{h}h {m}m" if h else f"{m}m")
    return f"{d} 天 {h} 小时" if d else (f"{h} 小时 {m} 分" if h else f"{m} 分钟")


def _controls(core):
    connected = bool(core.connected)
    return {
        "navigation": [
            _btn("sidebar.nav.overview", _l(core, "概览", "Overview"), "view.get", {"id": "overview", "present": True}),
            _btn("sidebar.nav.metrics", _l(core, "监控", "Metrics"), "view.get", {"id": "metrics", "present": True}),
            _btn("sidebar.nav.files", _l(core, "文件", "Files"), "view.get", {"id": "files", "present": True}),
            _btn("sidebar.nav.actions", _l(core, "操作", "Actions"), "view.get", {"id": "actions", "present": True}),
            _btn("sidebar.nav.guide", _l(core, "接口说明", "Integration guide"), "view.get", {"id": "guide", "present": True}),
        ],
        "buttons": [
            _btn("global.refresh", _l(core, "刷新", "Refresh"), "refresh", {}, connected, "not_connected"),
            _btn("sidebar.connect", _l(core, "连接 / 重试", "Connect / Retry"), "connection.connect", {}, (not connected) and core.backend is not None, "already_connected" if connected else "no_target"),
            _btn("sidebar.settings", _l(core, "目标设置", "Target settings"), "settings.open", {}),
            _btn("sidebar.language", "Language: 中文" if core.config.language == "zh" else "Language: English", "language.set", {"language": "en" if core.config.language == "zh" else "zh"}),
            _btn("dock.clear", _l(core, "清空视图", "Clear view"), "ui.dock.clear", {}),
        ],
    }


def _base(core, view_id, title, description, params=None):
    return {
        "ok": True, "schema": VIEW_SCHEMA,
        "view": {"id": view_id, "title": title, "description": description, "revision": core.revision},
        "context": {"params": params or {}, "connected": bool(core.connected), "target": core._target_public()},
        "regions": [], "objects": [], "controls": _controls(core),
    }


def describe_views(core):
    views = [
        {"id": "overview", "title": _l(core, "概览", "Overview"), "params": {}, "object_kinds": ["metric", "service"]},
        {"id": "metrics", "title": _l(core, "监控", "Metrics"), "params": {"range": ["1h", "6h", "24h", "7d"], "verbose": "boolean"}, "object_kinds": ["chart"]},
        {"id": "files", "title": _l(core, "文件", "Files"), "params": {"path": "absolute POSIX path"}, "object_kinds": ["directory", "file"]},
        {"id": "actions", "title": _l(core, "操作", "Actions"), "params": {}, "object_kinds": ["action", "approval"]},
        {"id": "settings", "title": _l(core, "设置", "Settings"), "params": {}, "object_kinds": ["field", "action", "policy", "preference"]},
        {"id": "guide", "title": _l(core, "接口说明", "Integration guide"), "params": {}, "object_kinds": ["code_block", "text"]},
    ]
    return {"ok": True, "schema": VIEW_SCHEMA, "views": views,
            "conventions": {"object": {"id": "stable semantic ID shared by GUI and clients", "state": "available|disabled|unknown", "actions": "affordances; call their command with args"},
                            "freshness": "context age fields are seconds since the underlying sample", "presentation": "present=true also switches the human GUI to this view; default true for AI"}}


def get_view(core, args):
    view_id = str(args.get("id", "")).strip().lower()
    if view_id == "overview": return _overview(core)
    if view_id == "metrics": return _metrics(core, args)
    if view_id == "files": return _files(core, args)
    if view_id == "actions": return _actions(core)
    if view_id == "settings": return _settings(core)
    if view_id == "guide": return _guide(core)
    raise CommandFailure("unknown_view", f"Unknown view: {view_id}", "Call view.describe first.")


def _overview(core):
    title = _l(core, "概览", "Overview"); desc = _l(core, "服务、资源和状态的语义视图。", "Semantic view of services, resources and health.")
    v = _base(core, "overview", title, desc)
    v["regions"] = [{"id": "overview.region.metrics", "kind": "section", "label": _l(core, "核心指标", "Key metrics")},
                    {"id": "overview.region.services", "kind": "section", "label": _l(core, "服务状态", "Services")}]
    if not core.overview:
        v["ready"] = False; v["hint"] = _l(core, "等待首次概览采样。", "Waiting for the first overview sample."); return v
    ov = core.overview; m = core.metrics; snap = core.snapshot
    v["ready"] = True
    v["context"].update({"hostname": ov.get("hostname"), "overview_age_s": round(max(0, time.time() - float(ov.get("checked_at", time.time()))), 1)})
    if m and snap:
        metrics = [
            ("cpu", _l(core, "CPU", "CPU"), m.get("cpu_percent"), "percent", None if m.get("cpu_percent") is None else f"{m['cpu_percent']:.1f}%", _l(core, "负载", "Load") + " " + " / ".join(f"{x:.2f}" for x in snap.get("loadavg", []))),
            ("memory", _l(core, "内存", "Memory"), m.get("memory_percent"), "percent", f"{m.get('memory_percent', 0):.1f}%", f"{_fmt_bytes(m.get('memory_used', 0))} / {_fmt_bytes(m.get('memory_total', 0))}"),
            ("disk", _l(core, "磁盘", "Disk"), m.get("disk_percent"), "percent", f"{m.get('disk_percent', 0):.1f}%", _fmt_bytes(m.get("disk_free", 0)) + " " + _l(core, "可用", "free")),
            ("uptime", _l(core, "运行时间", "Uptime"), snap.get("uptime", 0), "seconds", _fmt_duration(snap.get("uptime", 0), core.config.language == "en"), snap.get("hostname", "")),
        ]
        for key, label, value, unit, display, detail in metrics:
            v["objects"].append({"id": f"overview.metric.{key}", "type": "metric", "label": label, "value": None if value is None else round(float(value), 2),
                                 "unit": unit, "display": display, "detail": detail, "age_s": round(max(0, time.time() - float(snap.get("ts", time.time()))), 1), "state": "available", "actions": []})
        v["context"]["metrics_age_s"] = round(max(0, time.time() - float(snap.get("ts", time.time()))), 1)
    for unit, state in (core.overview.get("services") or {}).items():
        v["objects"].append({"id": f"overview.service.{unit}", "type": "service", "label": unit, "value": state,
                             "state": "available" if state == "active" else "warning", "display": state, "actions": []})
    return v


def _metrics(core, args):
    en = core.config.language == "en"
    rng = str(args.get("range", "1h"))
    v = _base(core, "metrics", _l(core, "监控", "Metrics"), _l(core, "资源指标与历史曲线的语义视图。", "Semantic view of resource metrics and history."), {"range": rng, "verbose": bool(args.get("verbose"))})
    v["regions"] = [{"id": "metrics.region.charts", "kind": "section", "label": _l(core, "资源曲线", "Resource charts")},
                    {"id": "metrics.region.processes", "kind": "section", "label": _l(core, "进程排行", "Top processes")}]
    try:
        s = core._metric_stats("metrics.summary", {"range": rng, "verbose": bool(args.get("verbose"))})
    except CommandFailure as exc:
        if exc.code != "no_samples": raise
        v["ready"] = False; v["hint"] = _l(core, "这个范围内还没有历史样本。", "No history samples in this range yet."); s = None
    if s:
        v["ready"] = True; v["context"].update({"samples": s["samples"], "since": s["since"], "until": s["until"]})
        specs = [("cpu", "CPU 使用率", "cpu_percent", [("cpu", _l(core, "使用率", "Usage"))]),
                 ("memory", "内存使用率", "memory_percent", [("mem", _l(core, "使用率", "Usage"))]),
                 ("disk_io", "磁盘读写", None, [("disk_write", _l(core, "写入", "Write")), ("disk_read", _l(core, "读取", "Read"))]),
                 ("network", "网络吞吐", None, [("net_tx", _l(core, "发送", "Send")), ("net_rx", _l(core, "接收", "Receive"))])]
        for key, zh, stat_key, series in specs:
            obj = {"id": f"metrics.chart.{key}", "type": "chart", "label": _l(core, zh, {"cpu": "CPU usage", "memory": "Memory usage", "disk_io": "Disk I/O", "network": "Network"}[key]),
                   "range": rng, "series": [], "state": "available", "actions": []}
            for sk, label in series:
                if stat_key: st = s[stat_key]
                else: st = s[sk + "_bps"]; st = {"now": st["now"], "avg": st["avg"], "max": st["max"], "min": None}
                obj["series"].append({"key": sk, "label": label, "stats": st})
            v["objects"].append(obj)
        if args.get("verbose"):
            v["points"] = s.get("points", [])
        top = core.execute("processes.top", {"by": "memory", "limit": 5})
        v["processes"] = [{"id": f"metrics.process.{row['pid']}", "type": "process", "pid": row["pid"], "name": row["name"], "cmdline": row["cmdline"],
                           "cpu_percent": row["cpu_percent"], "rss_bytes": row["rss_bytes"], "actions": []} for row in top["rows"]]
    else:
        v["objects"] = []
    return v


def _files(core, args):
    path = str(args.get("path") or getattr(core, "files_path", "/") or "/").strip()
    if not path.startswith("/"):
        raise CommandFailure("invalid_argument", "path must be absolute.", "Example: /etc")
    v = _base(core, "files", _l(core, "文件", "Files"), _l(core, "只读远程文件浏览。", "Read-only remote file browser."), {"path": path})
    if not core.connected:
        v["ready"] = False; v["hint"] = _l(core, "目标未连接。", "Target is not connected."); return v
    try:
        entries = core.backend.list_dir(path)
    except Exception as exc:
        raise CommandFailure("backend_error", str(exc), "Check the path and connection.")
    core.files_path = path; core.files_entries = entries
    v["ready"] = True
    v["regions"] = [{"id": "files.region.tree", "kind": "table", "label": path}]
    v["inputs"] = [{"id": "files.path", "type": "text", "value": path, "label": _l(core, "路径", "Path"), "command": "files.list"}]
    parent = posixpath.dirname(path.rstrip("/")) or "/"
    v["controls"]["buttons"] = [b for b in v["controls"]["buttons"] if b["id"] != "global.refresh"] + [
        _btn("files.open", _l(core, "打开", "Open"), "files.list", {"path": path, "present": True}),
        _btn("files.up", _l(core, "上一级", "Up"), "files.list", {"path": parent, "present": True}, path != "/", "at_root"),
    ]
    for item in entries:
        if item["is_dir"]:
            action = _btn(f"files.item.{item['path']}.open", _l(core, "打开", "Open"), "files.list", {"path": item["path"], "present": True})
            kind = "directory"
        else:
            action = _btn(f"files.item.{item['path']}.read", _l(core, "预览", "Preview"), "files.read", {"path": item["path"]})
            kind = "file"
        v["objects"].append({"id": f"files.item.{item['path']}", "type": kind, "label": item["name"], "path": item["path"],
                             "size_bytes": 0 if item["is_dir"] else item["size"], "display": "—" if item["is_dir"] else _fmt_bytes(item["size"]),
                             "mtime": item.get("mtime"), "state": "available", "actions": [action]})
    return v


def _actions(core):
    en = core.config.language == "en"
    v = _base(core, "actions", _l(core, "操作", "Actions"), _l(core, "配置动作与审批状态的语义视图。", "Configured actions and approval state."), {"autonomy": core.config.autonomy})
    v["regions"] = [{"id": "actions.region.list", "kind": "section", "label": _l(core, "已配置动作", "Configured actions")}]
    v["ready"] = True
    for a in core.config.actions:
        allowed = not (core.config.autonomy == "read_only" and a.risk != "read_only")
        enabled = bool(core.connected) and allowed
        reason = "not_connected" if not core.connected else ("policy_read_only" if not allowed else "")
        v["objects"].append({"id": f"actions.item.{a.id}", "type": "action", "label": a.title, "action_id": a.id, "description": a.description,
                             "command": a.command, "risk": a.risk, "state": "available" if enabled else "disabled",
                             "actions": [_btn(f"actions.item.{a.id}.request", _l(core, "请求执行", "Request"), "action.request", {"id": a.id}, enabled, reason)]})
    pending = [{"id": f"approval.{p['request_id']}", "type": "approval", "request_id": p["request_id"], "action_id": p.get("action_id"),
                "actor": p.get("actor"), "state": "pending", "actions": []} for p in getattr(core, "pending_approvals", {}).values()]
    for item in pending:
        item["note"] = _l(core, "仅人能批准或拒绝；AI 看不到批准按钮。", "Only the human can approve or deny; approval buttons are not AI affordances.")
    v["approvals"] = pending
    return v


def _settings(core):
    cfg = core.config; t = cfg.target
    v = _base(core, "settings", _l(core, "设置", "Settings"), _l(core, "保存在本机的目标、权限与界面偏好。", "Saved local target, policy and UI preferences."), {})
    v["ready"] = True
    v["regions"] = [{"id": "settings.region.target", "kind": "form", "label": _l(core, "目标服务器", "Target server")},
                    {"id": "settings.region.actions", "kind": "list", "label": _l(core, "已配置动作", "Configured actions")},
                    {"id": "settings.region.policy", "kind": "form", "label": _l(core, "AI 动作权限", "AI action policy")}]
    fields = [("target.name", _l(core, "名称", "Name"), t.name if t else ""), ("target.host", _l(core, "主机 / IP", "Host / IP"), t.host if t else ""),
              ("target.port", _l(core, "端口", "Port"), t.port if t else 22), ("target.username", _l(core, "用户名", "Username"), t.username if t else ""),
              ("target.key_path", _l(core, "密钥路径", "Key path"), t.key_path if t else ""), ("target.services", _l(core, "监控服务", "Services"), (t.services if t else []))]
    for key, label, val in fields:
        v["objects"].append({"id": f"settings.{key}", "type": "field", "label": label, "value": val, "state": "available", "actions": []})
    for key, label, val in (("settings.autonomy", _l(core, "AI 动作权限", "AI action policy"), cfg.autonomy),
                            ("settings.language", _l(core, "界面语言", "Interface language"), cfg.language)):
        v["objects"].append({"id": key, "type": "preference", "label": label, "value": val, "state": "available", "actions": []})
    for action in cfg.actions:
        v["objects"].append({"id": f"settings.action.{action.id}", "type": "action", "label": action.title, "action_id": action.id,
                             "risk": action.risk, "command": action.command, "state": "available", "actions": []})
    v["editable"] = asdict(cfg)
    v["update_command"] = {"command": "settings.update", "args": {"config": "<copy of editable with changes>"}}
    # Write commands are advertised, but invoking them is gated by the same policy as actions.
    v["controls"]["buttons"].append(_btn("settings.save", _l(core, "保存", "Save"), "settings.update", {"config": v["editable"]}, True))
    return v


def _guide(core):
    v = _base(core, "guide", _l(core, "接口说明", "Integration guide"), _l(core, "供外部 Agent 使用的接口说明。", "How external agents use the interface."), {})
    v["ready"] = True
    v["objects"] = [{"id": "guide.commands", "type": "code_block", "label": "system.describe", "value": "samactl --json system.describe", "actions": []},
                    {"id": "guide.views", "type": "code_block", "label": "view.get", "value": "samactl --json view.get id=overview", "actions": []}]
    return v
