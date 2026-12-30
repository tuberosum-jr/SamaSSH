from __future__ import annotations

import copy
import json
import os
import posixpath
import queue
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, ttk

from . import APP_NAME, __version__
from .bridge import LocalBridge, MainThreadBridge
from .charts import LineChart
from .config import ActionSpec, AppConfig, Target, config_path
from .core import COMMANDS, CommandFailure, SamaSSHCore
from .history_store import HistoryStore
from .i18n import EN, localize_tree, tr
from .metrics import derive_metrics
from .settings_diff import build_settings_diff, format_settings_diff, settings_diff_summary
from .settings_ui import SettingsDialog
from .ssh_backend import BackendError, PassphraseRequired, SSHBackend


BG, DEEP, FG = "#2b2d2f", "#1d1f20", "#ffffff"
YELLOW = "#ffd54a"
MUTED, FAINT = "#c8c9ca", "#9ea0a2"
FONT = "Microsoft YaHei UI"
BODY = (FONT, 10)
SMALL = (FONT, 9)
SMALL_BOLD = (FONT, 9, "bold")
BOLD = (FONT, 10, "bold")
TITLE = (FONT, 23, "bold")
BRAND = (FONT, 21, "bold")


def fmt_bytes(value):
    value = max(0.0, float(value)); units = ["B", "KB", "MB", "GB", "TB"]; i = 0
    while value >= 1024 and i < len(units) - 1:
        value /= 1024.0; i += 1
    return f"{int(value)} B" if i == 0 else (f"{value:.0f} {units[i]}" if value >= 100 else f"{value:.1f} {units[i]}")


def fmt_duration(seconds):
    seconds = max(0, int(seconds)); d, rem = divmod(seconds, 86400); h, rem = divmod(rem, 3600); m = rem // 60
    return f"{d} 天 {h} 小时" if d else (f"{h} 小时 {m} 分" if h else f"{m} 分钟")


class PassphraseDialog(tk.Toplevel):
    def __init__(self, parent, target, language="zh"):
        super().__init__(parent)
        self.result = None; self.title("SSH 密钥口令"); self.configure(bg=BG); self.resizable(False, False); self.transient(parent)
        frame = tk.Frame(self, bg=BG, padx=24, pady=20); frame.pack(fill="both", expand=True)
        tk.Label(frame, text="输入 SSH 密钥口令", bg=BG, fg=FG, font=(FONT, 15, "bold"), anchor="w").pack(fill="x")
        tk.Label(frame, text=f"{target.username}@{target.host}\n口令只用于本次连接，不写入磁盘。", bg=BG, fg=MUTED, font=BODY, justify="left", anchor="w").pack(fill="x", pady=(8, 14))
        self.entry = tk.Entry(frame, show="*", bg=DEEP, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1,
                              highlightbackground=DEEP, highlightcolor=FG, font=(FONT, 12), width=34)
        self.entry.pack(fill="x", ipady=8)
        row = tk.Frame(frame, bg=BG); row.pack(fill="x", pady=(15, 0))
        tk.Button(row, text="取消", command=self.destroy, bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=16, pady=8).pack(side="right", padx=(8, 0))
        tk.Button(row, text="连接", command=self.submit, bg=FG, fg=DEEP, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=18, pady=8).pack(side="right")
        self.bind("<Return>", lambda _e: self.submit()); self.bind("<Escape>", lambda _e: self.destroy())
        localize_tree(self, language)
        self.update_idletasks(); self.geometry(f"+{parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2}+{parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 2}")
        self.grab_set(); self.entry.focus_set()

    def submit(self):
        self.result = self.entry.get(); self.destroy()


class ApprovalDialog(tk.Toplevel):
    REASONS = ["范围太大", "方法不对", "路径不对", "风险太高", "现在不方便"]

    def __init__(self, parent, action: ActionSpec, actor: str, language="zh"):
        super().__init__(parent)
        self.result = None; self.title("批准操作"); self.configure(bg=BG); self.resizable(False, False); self.transient(parent)
        frame = tk.Frame(self, bg=BG, padx=24, pady=20); frame.pack(fill="both", expand=True)
        tk.Label(frame, text=action.title, bg=BG, fg=FG, font=(FONT, 16, "bold"), anchor="w").pack(fill="x")
        tk.Label(frame, text=f"请求者：{actor}   ·   动作 ID：{action.id}", bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(4, 10))
        tk.Label(frame, text=action.description, bg=BG, fg=MUTED, font=BODY, anchor="w", justify="left", wraplength=520).pack(fill="x", pady=(0, 10))
        tk.Label(frame, text="将在目标上执行：", bg=BG, fg=MUTED, font=SMALL_BOLD, anchor="w").pack(fill="x")
        tk.Label(frame, text=action.command, bg=DEEP, fg=FG, font=("Consolas", 11), anchor="w", justify="left", wraplength=520, padx=12, pady=10).pack(fill="x", pady=(4, 12))
        tk.Label(frame, text="拒绝原因（可点选，也可自行输入）：", bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x")
        self.note = tk.Entry(frame, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1, highlightbackground=DEEP, highlightcolor=FG, font=BODY)
        self.note.pack(fill="x", ipady=7, pady=(4, 6))
        chips = tk.Frame(frame, bg=BG); chips.pack(fill="x")
        for reason in self.REASONS:
            shown = tr(reason, language)
            tk.Button(chips, text=shown, command=lambda value=shown: self.note.insert("end", value + ("; " if language == EN and self.note.get() else "；" if self.note.get() else "")),
                      bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=SMALL_BOLD, padx=8, pady=5).pack(side="left", padx=(0, 5))
        buttons = tk.Frame(frame, bg=BG); buttons.pack(fill="x", pady=(16, 0))
        tk.Button(buttons, text="允许一次", command=self.allow, bg=FG, fg=DEEP, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=18, pady=8).pack(side="right")
        tk.Button(buttons, text="拒绝", command=self.deny, bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=18, pady=8).pack(side="right", padx=(0, 8))
        self.update_idletasks(); self.geometry(f"+{parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_reqwidth()) // 2)}+{parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_reqheight()) // 2)}")
        localize_tree(self, language)
        self.grab_set(); self.focus_set()

    def allow(self):
        self.result = (True, ""); self.destroy()

    def deny(self):
        self.result = (False, self.note.get().strip()); self.destroy()


class SettingsApprovalDialog(tk.Toplevel):
    """Approval for settings.update: full structured diff, never a hidden summary."""

    def __init__(self, parent, actor: str, request_id: str, diff: dict, language="zh"):
        super().__init__(parent)
        self.result = None
        self.diff = diff
        self.lang = language
        self.title("批准设置更改" if language != EN else "Approve settings changes")
        self.configure(bg=BG); self.resizable(False, False); self.transient(parent)
        frame = tk.Frame(self, bg=BG, padx=24, pady=20); frame.pack(fill="both", expand=True)

        tk.Label(frame, text="批准设置更改" if language != EN else "Approve settings changes",
                 bg=BG, fg=FG, font=(FONT, 16, "bold"), anchor="w").pack(fill="x")
        tk.Label(frame, text=f"请求者：{actor}   ·   设置请求：{request_id}" if language != EN else f"Requester: {actor}   ·   Settings request: {request_id}",
                 bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(4, 10))

        risky = bool(diff["high_risk_reasons"])
        if risky:
            tk.Label(frame, text="⚠ 高风险：下方有新增/修改的命令或权限放宽，请完整阅读。" if language != EN else "⚠ High risk: added or changed commands, or a policy widening, are shown in full below.",
                     bg=DEEP, fg=YELLOW, font=SMALL_BOLD, anchor="w", justify="left", padx=12, pady=9, wraplength=820).pack(fill="x", pady=(0, 10))

        self.diff_text = format_settings_diff(diff, language)
        text_box = tk.Frame(frame, bg=DEEP); text_box.pack(fill="both", expand=True)
        self.details = tk.Text(text_box, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", bd=0,
                               highlightthickness=0, wrap="word", font=("Consolas", 10), height=20, width=99,
                               padx=12, pady=10)
        scroll = ttk.Scrollbar(text_box, orient="vertical", command=self.details.yview)
        self.details.configure(yscrollcommand=scroll.set)
        self.details.grid(row=0, column=0, sticky="nsew"); scroll.grid(row=0, column=1, sticky="ns")
        text_box.grid_rowconfigure(0, weight=1); text_box.grid_columnconfigure(0, weight=1)
        self.details.insert("1.0", self.diff_text); self.details.configure(state="disabled")
        if risky:
            high_lines = self.diff_text.split("\n")
            end = next((i for i, line in enumerate(high_lines) if not line.strip()), len(high_lines))
            self.details.tag_configure("risk", foreground=YELLOW)
            self.details.tag_add("risk", "1.0", f"{max(1, end)}.0")

        tk.Label(frame, text="拒绝原因（可点选，也可自行输入）：" if language != EN else "Denial reason (pick one or type your own):",
                 bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(12, 0))
        self.note = tk.Entry(frame, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1,
                             highlightbackground=DEEP, highlightcolor=FG, font=BODY)
        self.note.pack(fill="x", ipady=7, pady=(4, 6))
        chips = tk.Frame(frame, bg=BG); chips.pack(fill="x")
        for reason in ApprovalDialog.REASONS:
            shown = tr(reason, language)
            tk.Button(chips, text=shown,
                      command=lambda value=shown: self.note.insert("end", value + ("; " if language == EN and self.note.get() else "；" if self.note.get() else "")),
                      bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=SMALL_BOLD, padx=8, pady=5).pack(side="left", padx=(0, 5))

        self.risk_confirm = tk.BooleanVar(value=False)
        if risky:
            self.risk_check = tk.Checkbutton(
                frame,
                text="我已核对完整命令和影响，确认立即允许这些高风险更改。" if language != EN else "I have reviewed the full commands and impact and approve these high-risk changes now.",
                variable=self.risk_confirm, command=self._sync_allow,
                bg=BG, fg=YELLOW, activebackground=BG, activeforeground=FG, selectcolor=DEEP,
                highlightthickness=0, font=SMALL_BOLD, anchor="w", justify="left", wraplength=810,
            )
            self.risk_check.pack(fill="x", pady=(12, 0))

        buttons = tk.Frame(frame, bg=BG); buttons.pack(fill="x", pady=(14, 0))
        self.allow_button = tk.Button(buttons, text="允许一次" if language != EN else "Allow once", command=self.allow,
                                      bg=FG, fg=DEEP, disabledforeground=FAINT, bd=0, relief="flat", highlightthickness=0,
                                      font=BOLD, padx=18, pady=8)
        self.allow_button.pack(side="right")
        tk.Button(buttons, text="拒绝" if language != EN else "Deny", command=self.deny,
                  bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=18, pady=8).pack(side="right", padx=(0, 8))
        self._sync_allow()

        self.update_idletasks()
        width, height = max(900, self.winfo_reqwidth()), min(parent.winfo_screenheight() - 100, self.winfo_reqheight())
        self.geometry(f"{width}x{height}+{parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)}+{parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)}")
        self.grab_set(); self.focus_set()

    def _sync_allow(self):
        if hasattr(self, "allow_button"):
            self.allow_button.configure(state="normal" if (not self.diff["high_risk_reasons"] or self.risk_confirm.get()) else "disabled")

    def allow(self):
        if self.diff["high_risk_reasons"] and not self.risk_confirm.get():
            return
        self.result = (True, ""); self.destroy()

    def deny(self):
        self.result = (False, self.note.get().strip()); self.destroy()


class SamaSSHApp:
    def __init__(self, root: tk.Tk, config: AppConfig, demo: bool = False):
        self.root, self.config, self.demo = root, config, demo
        self.lang = config.language
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="samassh")
        self.closing = False; self.connected = False; self.connecting = False
        self.active = "overview"; self.prev_snapshot = None; self.overview = None; self.inflight = {"snapshot": False, "overview": False}
        self.last_poll = {"snapshot": 0.0, "overview": 0.0}; self.last_metrics = None; self.history = HistoryStore(config_path().parent / "history.sqlite3")
        self.backend = None
        self.target = config.target
        self.target_text = (f"{self.target.username}@{self.target.host}" if self.target else ("demo@local-demo" if self.demo else "未配置目标"))
        self.status_var = tk.StringVar(value=tr("就绪", self.lang)); self.conn_var = tk.StringVar(value=tr("○ 未连接", self.lang)); self.host_var = tk.StringVar(value=self.target_text)
        self.header_title = tk.StringVar(value="概览"); self.header_sub = tk.StringVar(value="同一份状态与事件，供人和外部 AI 共同使用。")
        self.dock_events: queue.Queue = queue.Queue()
        self.bridge_queue = MainThreadBridge(); self.bridge = LocalBridge(self.bridge_queue.dispatch)
        self.pending_serial = 0; self.approval_windows = {}
        self._highlight_job = None; self._highlighted_widget = None
        self.widgets = {}
        self.view_range = {"metrics": "1h"}
        self.settings_dialog = None
        self.core = None
        self._configure(); self._build(); self._show("overview")
        localize_tree(self.root, self.lang)
        if self.lang == EN:
            self.file_tree.heading("name", text="Name"); self.file_tree.heading("size", text="Size")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.bridge.start(); self._pump_id = self.root.after(50, self._pump); self._tick_id = None
        if self.demo:
            from .demo_backend import DemoBackend
            self.backend = DemoBackend()
        elif self.target and self.target.valid():
            self.backend = SSHBackend(self.target)
        self._new_runtime()
        if self.backend is not None:
            self.root.after(180, lambda: self._connect(None))
        self._tick_id = self.root.after(300, self._tick)

    def _configure(self):
        self.root.title(f"{APP_NAME} {__version__}"); self.root.configure(bg=BG)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{min(1420, max(1100, sw-120))}x{min(920, max(740, sh-160))}+{max(0,(sw-min(1420,max(1100,sw-120)))//2)}+{max(0,(sh-min(920,max(740,sh-160)))//2-20)}")
        self.root.minsize(1020, 690)
        style = ttk.Style(self.root)
        try: style.theme_use("clam")
        except tk.TclError: pass
        style.configure("Treeview", background=DEEP, fieldbackground=DEEP, foreground=FG, rowheight=29, font=BODY, borderwidth=0, relief="flat", bordercolor=DEEP, lightcolor=DEEP, darkcolor=DEEP)
        style.map("Treeview", background=[("selected", FG)], foreground=[("selected", DEEP)])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure("Treeview.Heading", background=DEEP, foreground=MUTED, font=SMALL_BOLD, relief="flat", padding=(8, 7))
        try:
            style.configure("Vertical.TScrollbar", background=BG, troughcolor=DEEP, bordercolor=DEEP, arrowcolor=MUTED, lightcolor=BG, darkcolor=BG, gripcount=0)
            style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        except tk.TclError:
            pass

    def button(self, parent, text, command, primary=False, compact=False, width=None):
        normal, fg = (FG, DEEP) if primary else (DEEP, FG); hover, hfg = (DEEP, FG) if primary else (FG, DEEP)
        kwargs = dict(text=text, command=command, bg=normal, fg=fg, activebackground=hover, activeforeground=hfg, disabledforeground=FAINT,
                      bd=0, relief="flat", highlightthickness=0, font=SMALL_BOLD if compact else BOLD, padx=10 if compact else 14, pady=6 if compact else 9, cursor="hand2")
        if width is not None: kwargs["width"] = width
        button = tk.Button(parent, **kwargs)
        def enter(_e):
            if str(button.cget("state")) != "disabled": button.configure(bg=hover, fg=hfg)
        def leave(_e):
            if str(button.cget("state")) != "disabled": button.configure(bg=normal, fg=fg)
        button.bind("<Enter>", enter); button.bind("<Leave>", leave); return button

    def _register(self, widget_id: str, widget) -> None:
        """Register a stable semantic ID for exact GUI highlighting."""
        self.widgets[widget_id] = widget

    def _invoke_ui(self, name: str, args: dict | None = None):
        """Human GUI controls go through the same dispatcher as AI attempts."""
        try:
            return self.invoke(name, args or {}, actor="你（GUI）")
        except CommandFailure as exc:
            self.core.log.add("你", name, "error", f"{exc.code}: {exc.message}")
            self.status_var.set(f"{exc.code}: {exc.message}")
            return exc.payload()

    def invoke(self, name: str, args: dict | None = None, actor: str = "AI") -> dict:
        """Single capability dispatcher for GUI buttons, dock commands and AI tools."""
        args = dict(args or {})
        is_ai = str(actor).upper().startswith("AI")
        if name in ("files.list", "files.read") and not self.connected:
            raise CommandFailure("not_connected", "Target is not connected.", "Connect first or call connection.connect.", True)
        if name == "view.get":
            view_id = str(args.get("id", "overview")).strip().lower()
            if view_id == "metrics" and args.get("range"): self.view_range["metrics"] = str(args["range"])
            result = self.core.execute(name, args, actor=actor)
            present = bool(args.get("present", True))
            if present:
                if view_id in self.pages:
                    self._present_view(view_id)
                if view_id == "files" and result.get("ready"):
                    self._apply_files_view(result)
                if is_ai:
                    target = f"view.{view_id}" if f"view.{view_id}" in self.widgets else "sidebar.settings"
                    self._highlight_widget(target, 3.2)
            self.core.record_user_read(name, result, actor)
            return result
        if name in ("files.list", "files.read"):
            result = self.core.execute(name, args, actor=actor)
            path = result.get("path", args.get("path", "/"))
            try:
                if name == "files.list":
                    if args.get("present", True):
                        self.file_path.set(path); self._present_view("files"); self._files_loaded(result.get("entries", []), None)
                        if is_ai: self._highlight_widget("files.region.tree", 3.2)
                else:
                    text = result.get("text", "")
                    self._dock_write(f"\n--- {path} · {result.get('bytes', 0)} bytes{' · truncated' if result.get('truncated') else ''} ---\n{text[:4000]}{'\\n…[truncated]' if len(text) > 4000 else ''}\n")
                    self._present_view("files")
                    if path in getattr(self, "file_rows", {}): self._highlight_widget(f"files.item.{path}", 3.2)
                    else: self._highlight_widget("files.region.tree", 3.2)
            except Exception as exc:
                raise CommandFailure("ui_update_failed", f"Read succeeded but the GUI update failed: {exc}", "Inspect the desktop UI and retry the read.") from exc
            # Only record an ok read after the visible effect was applied successfully.
            self.core.record_user_read(name, result, actor)
            return result
        if name in ("overview.get", "metrics.current", "metrics.summary", "processes.top", "actions.list", "activity.list", "changes.since"):
            result = self.core.execute(name, args, actor=actor)
            self.core.record_user_read(name, result, actor)
            if is_ai:
                mapping = {"overview.get": "view.overview", "metrics.current": "metrics.chart.cpu", "metrics.summary": "view.metrics", "processes.top": "metrics.region.processes",
                           "actions.list": "view.actions", "activity.list": "activity.view", "changes.since": "activity.view"}
                self._highlight_widget(mapping.get(name, "activity.view"), 3.2)
            return result
        if name == "system.describe":
            return self.core.execute(name, args, actor=actor)
        if name == "view.describe":
            return self.core.execute(name, args, actor=actor)
        if name == "events.wait":
            return self.core.execute(name, args, actor=actor)
        if name == "refresh":
            if not self.connected: raise CommandFailure("not_connected", "Target is not connected.", "Connect first or call connection.connect.", True)
            if is_ai: self._highlight_widget("global.refresh", 3.2)
            self.refresh(actor)
            return {"ok": True, "status": "refresh_requested", "revision": self.core.revision}
        if name == "connection.connect":
            if self.connected: return {"ok": True, "status": "already_connected"}
            if self.connecting: return {"ok": True, "status": "connecting"}
            if self.backend is None: raise CommandFailure("no_target", "No target configured.", "Call settings.open or use Target settings in the GUI.")
            self._connect(None)
            if is_ai: self._highlight_widget("sidebar.connect", 3.2)
            return {"ok": True, "status": "connecting"}
        if name == "settings.open":
            self._open_settings(); self._highlight_widget("sidebar.settings", 3.2); return {"ok": True, "status": "opened"}
        if name == "settings.update":
            raw = args.get("config")
            if not isinstance(raw, dict): raise CommandFailure("invalid_argument", "config must be an object read from view.get id=settings.", "Send the whole editable config object.")
            try: new_config = AppConfig.from_dict(raw).normalized()
            except ValueError as exc: raise CommandFailure("invalid_config", str(exc), "Read view.get id=settings again and fix the reported field.")
            return self._request_settings(new_config, actor, is_ai, source_action="settings.update")
        if name == "language.set":
            wanted = str(args.get("language", ""))
            if wanted not in ("zh", "en"): raise CommandFailure("invalid_argument", "language must be zh or en.")
            candidate = copy.deepcopy(self.config).normalized(); candidate.language = wanted
            return self._request_settings(candidate, actor, is_ai, only_language=True, source_action="language.set")
        if name == "ui.dock.clear":
            self._clear_dock(); self.core.log.add(actor, name, "ok", "activity dock view cleared", target_id="activity.view", view="activity"); return {"ok": True}
        if name == "action.request":
            return self._request_action(str(args.get("id", "")), actor, None)
        raise CommandFailure("unknown_command", f"Unknown command: {name}", "Call system.describe.")

    def _request_settings(self, candidate: AppConfig, actor: str, is_ai: bool, only_language: bool = False, source_action: str = "settings.update"):
        old = copy.deepcopy(self.config)
        diff = build_settings_diff(old, candidate)
        applied = {
            "ok": True, "status": "applied", "restart_required": diff["restart_required"],
            "immediate_fields": diff["immediate_fields"], "restart_required_fields": diff["restart_fields"],
        }
        if not is_ai:
            self._apply_config_update(candidate, actor, source_action=source_action, diff=diff)
            if only_language:
                messagebox.showinfo("SamaSSH", "Language saved as English. Restart SamaSSH to apply." if candidate.language == "en" else "语言已设置为中文，请重新启动 SamaSSH 后生效。")
            return applied
        if self.config.autonomy == "read_only":
            raise CommandFailure("policy_read_only", "This target is read-only; configuration writes need confirm or allow.", "Ask the human to change policy in Target settings.")
        if self.config.autonomy == "confirm":
            self.pending_serial += 1; request_id = f"cfg-{self.pending_serial:04d}"
            self.core.pending_approvals[request_id] = {"request_id": request_id, "action_id": source_action, "actor": actor}
            self._highlight_widget("sidebar.settings", 30.0)
            summary = settings_diff_summary(diff)
            detail = format_settings_diff(diff, self.lang)
            self.core.log.add(actor, source_action, "pending", f"settings change [{request_id}] awaits GUI approval · {summary}", detail=detail, target_id="sidebar.settings", view="settings")
            self.root.after(80, lambda: self._ask_settings_approval(candidate, actor, request_id, diff, source_action))
            return {"ok": True, "status": "pending_approval", "request_id": request_id, "hint": "Approve in SamaSSH GUI, then query events.wait or view.get id=settings.", "restart_required": diff["restart_required"]}
        self._apply_config_update(candidate, actor, source_action=source_action, diff=diff)
        self._highlight_widget("sidebar.settings", 3.2)
        return {**applied, "revision": self.core.revision}

    def _ask_settings_approval(self, candidate, actor, request_id, diff, source_action="settings.update"):
        dialog = SettingsApprovalDialog(self.root, actor, request_id, diff, self.lang); self.root.wait_window(dialog)
        allowed, note = dialog.result if dialog.result is not None else (False, "关闭窗口，未填写原因")
        self.core.pending_approvals.pop(request_id, None)
        if allowed:
            self.core.log.add("你", "approval.granted", "ok", f"{source_action} [{request_id}]", target_id="sidebar.settings", view="settings")
            self._apply_config_update(candidate, actor, request_id, source_action, diff)
        else:
            self.core.log.add("你", "approval.denied", "denied", f"{source_action} [{request_id}] · {note or '未说明原因'}", target_id="sidebar.settings", view="settings")

    def _apply_config_update(self, candidate: AppConfig, actor: str, request_id: str = "", source_action: str = "settings.update", diff: dict | None = None):
        old = self.config
        if diff is None:
            diff = build_settings_diff(old, candidate)
        candidate.save(); self.config = candidate; self.core.config = candidate; self.core.touch()
        self.lang_button.configure(text="Language: 中文" if candidate.language == "zh" else "Language: English")
        self.target = candidate.target; self._render_actions()
        self.core.log.add(actor, source_action, "ok", "changed: " + settings_diff_summary(diff), detail=format_settings_diff(diff, self.lang), target_id="sidebar.settings", view="settings")
        if diff["immediate_fields"] and diff["restart_fields"]:
            status = "设置已保存：自主权限与动作立即生效；语言、目标等在重启后生效 / Saved: policy/actions active now; restart for the rest"
        elif diff["immediate_fields"]:
            status = "设置已保存，当前会话立即生效 / Saved; active in this session now"
        elif diff["restart_fields"]:
            status = "设置已保存，重启 SamaSSH 后生效 / Saved; restart SamaSSH to apply"
        else:
            status = "没有实际设置变更 / No effective settings changes"
        self.status_var.set(status)

    def _build(self):
        root = self.root; root.grid_rowconfigure(0, weight=1); root.grid_columnconfigure(0, weight=1)
        self.paned = tk.PanedWindow(root, orient="vertical", bg=BG, sashwidth=8, sashrelief="flat", bd=0)
        self.paned.grid(row=0, column=0, sticky="nsew")
        workspace = tk.Frame(self.paned, bg=BG); workspace.grid_columnconfigure(1, weight=1); workspace.grid_rowconfigure(0, weight=1); self.workspace = workspace
        side = tk.Frame(workspace, bg=DEEP, width=212); side.grid(row=0, column=0, sticky="ns"); side.grid_propagate(False); self.sidebar = side
        brand = tk.Frame(side, bg=DEEP); brand.pack(fill="x", padx=22, pady=(26, 22))
        tk.Label(brand, text="SamaSSH", bg=DEEP, fg=FG, font=BRAND, anchor="w").pack(fill="x")
        tk.Label(brand, text="AI-NATIVE  ·  EQUAL ACCESS", bg=DEEP, fg=MUTED, font=(FONT, 7, "bold"), anchor="w").pack(fill="x", pady=(4, 0))
        self.nav = {}
        for key, label in [("overview", "概览"), ("metrics", "监控"), ("files", "文件"), ("actions", "操作"), ("guide", "接口说明")]:
            btn = tk.Button(side, text="    " + label, anchor="w", command=lambda k=key: self._invoke_ui("view.get", {"id": k, "present": True}), bg=DEEP, fg=FG, activebackground=BG, activeforeground=FG,
                            bd=0, relief="flat", highlightthickness=0, font=(FONT, 12, "bold"), padx=14, pady=10, cursor="hand2")
            btn.pack(fill="x", padx=10, pady=2); self.nav[key] = btn; self._register(f"sidebar.nav.{key}", btn)
        bottom = tk.Frame(side, bg=DEEP); bottom.pack(side="bottom", fill="x", padx=18, pady=16)
        tk.Label(bottom, textvariable=self.conn_var, bg=DEEP, fg=FG, font=BOLD, anchor="w").pack(fill="x")
        tk.Label(bottom, textvariable=self.host_var, bg=DEEP, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(4, 10))
        self.connect_btn = self.button(bottom, "连接 / 重试", lambda: self._invoke_ui("connection.connect", {}), compact=True); self.connect_btn.pack(fill="x", pady=(0, 7)); self._register("sidebar.connect", self.connect_btn)
        self.settings_button = self.button(bottom, "目标设置", lambda: self._invoke_ui("settings.open", {}), compact=True); self.settings_button.pack(fill="x"); self._register("sidebar.settings", self.settings_button)
        self.lang_button = self.button(bottom, "Language: 中文" if self.lang == "zh" else "Language: English", lambda: self._invoke_ui("language.set", {"language": "en" if self.config.language == "zh" else "zh"}), compact=True)
        self.lang_button.pack(fill="x", pady=(7, 0))
        tk.Label(bottom, text="AI 与 GUI 共享操作和活动记录", bg=DEEP, fg=MUTED, font=(FONT, 8), anchor="w", justify="left", wraplength=176).pack(fill="x", pady=(12, 0))

        main = tk.Frame(workspace, bg=BG); main.grid(row=0, column=1, sticky="nsew"); main.grid_rowconfigure(1, weight=1); main.grid_columnconfigure(0, weight=1); self.main = main
        head = tk.Frame(main, bg=BG); head.grid(row=0, column=0, sticky="ew", padx=28, pady=(20, 12)); head.grid_columnconfigure(0, weight=1)
        tk.Label(head, textvariable=self.header_title, bg=BG, fg=FG, font=TITLE, anchor="w").grid(row=0, column=0, sticky="w")
        tk.Label(head, textvariable=self.header_sub, bg=BG, fg=MUTED, font=SMALL, anchor="w").grid(row=1, column=0, sticky="w", pady=(3, 0))
        self.header_button = self.button(head, "刷新", lambda: self._invoke_ui("refresh", {}), compact=True); self.header_button.grid(row=0, column=1, rowspan=2, sticky="e"); self._register("global.refresh", self.header_button)

        self.content = tk.Frame(main, bg=BG)
        self.content.grid(row=1, column=0, sticky="nsew", padx=28, pady=(0, 6))
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)
        self.pages = {}
        for key in ("overview", "metrics", "files", "actions", "guide"):
            frame = tk.Frame(self.content, bg=BG); frame.grid(row=0, column=0, sticky="nsew"); self.pages[key] = frame; self._register("view." + key, frame); self._register("sidebar.nav." + key, self.nav[key])
            self._build_page(key, frame)
        self.dock = self._build_dock(self.paned)
        self.paned.add(self.workspace, stretch="always")
        self.paned.add(self.dock, minsize=105, height=max(110, self.config.dock_height), stretch="never")
        footer = tk.Frame(main, bg=BG); footer.grid(row=2, column=0, sticky="ew", padx=28, pady=(0, 10))
        tk.Label(footer, textvariable=self.status_var, bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(side="left")
        tk.Label(footer, text=f"SamaSSH {__version__}  ·  alpha", bg=BG, fg=FAINT, font=SMALL).pack(side="right")

    def _build_page(self, key, frame):
        if key == "overview":
            row = tk.Frame(frame, bg=BG); row.pack(fill="x"); self.cards = {}
            for i, (name, label) in enumerate([("cpu", "CPU"), ("memory", "内存"), ("disk", "磁盘"), ("uptime", "运行时间")]):
                card = tk.Frame(row, bg=DEEP, padx=16, pady=12); card.pack(side="left", fill="both", expand=True, padx=(0 if i == 0 else 8, 0))
                self._register(f"overview.metric.{name}", card)
                tk.Label(card, text=label, bg=DEEP, fg=MUTED, font=SMALL_BOLD, anchor="w").pack(fill="x")
                value = tk.Label(card, text="—", bg=DEEP, fg=FG, font=(FONT, 21, "bold"), anchor="w"); value.pack(fill="x", pady=(1, 0)); detail = tk.Label(card, text="等待采样", bg=DEEP, fg=MUTED, font=SMALL, anchor="w"); detail.pack(fill="x")
                self.cards[name] = (value, detail)
            tk.Label(frame, text="服务状态", bg=BG, fg=FG, font=(FONT, 11, "bold"), anchor="w").pack(fill="x", pady=(16, 7))
            self.services_frame = tk.Frame(frame, bg=DEEP, padx=14, pady=7); self.services_frame.pack(fill="x"); self.service_labels = []; self._register("overview.region.services", self.services_frame)
            self._register("overview.region.metrics", self.cards["cpu"][0].master.master)
            tk.Label(frame, text="Try the machine interface: type `system.describe` in the dock or run `samactl --json system.describe`.", bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(14, 0))
        elif key == "metrics":
            top = tk.Frame(frame, bg=BG); top.pack(fill="x", pady=(0, 7))
            tk.Label(top, text="最近 1 小时 · 每约 2 秒采样", bg=BG, fg=MUTED, font=SMALL_BOLD, anchor="w").pack(side="left")
            self.chart_count = tk.StringVar(value="本机 0 条"); tk.Label(top, textvariable=self.chart_count, bg=BG, fg=MUTED, font=SMALL).pack(side="right")
            grid = tk.Frame(frame, bg=BG); grid.pack(fill="both", expand=True); grid.grid_columnconfigure(0, weight=1, uniform="c"); grid.grid_columnconfigure(1, weight=1, uniform="c"); grid.grid_rowconfigure(0, weight=1, uniform="r"); grid.grid_rowconfigure(1, weight=1, uniform="r")
            self.charts = [LineChart(grid, "CPU 使用率", "percent", [("cpu", "使用率", FG, None)], self.lang), LineChart(grid, "内存使用率", "percent", [("mem", "使用率", FG, None)], self.lang),
                           LineChart(grid, "磁盘读写", "rate", [("disk_write", "写入", FG, None), ("disk_read", "读取", MUTED, (5, 4))], self.lang), LineChart(grid, "网络吞吐", "rate", [("net_tx", "发送", FG, None), ("net_rx", "接收", MUTED, (5, 4))], self.lang)]
            for i, chart in enumerate(self.charts):
                chart.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0, 5) if i % 2 == 0 else (5, 0), pady=(0, 5) if i < 2 else (5, 0))
            for cid, chart in zip(("metrics.chart.cpu", "metrics.chart.memory", "metrics.chart.disk_io", "metrics.chart.network"), self.charts): self._register(cid, chart)
            self.process_label = tk.Label(frame, text="进程 Top —", bg=BG, fg=MUTED, font=SMALL, anchor="w")
            self.process_label.pack(fill="x", pady=(4, 0)); self._register("metrics.region.processes", self.process_label)
        elif key == "files":
            bar = tk.Frame(frame, bg=BG); bar.pack(fill="x", pady=(0, 7)); self.file_path = tk.StringVar(value="/")
            self.file_entry = tk.Entry(bar, textvariable=self.file_path, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1, highlightbackground=DEEP, highlightcolor=FG, font=("Consolas", 10))
            self.file_entry.pack(side="left", fill="x", expand=True, ipady=6); self.file_entry.bind("<Return>", lambda _e: self._load_files())
            open_btn = self.button(bar, "打开", self._load_files, compact=True); open_btn.pack(side="left", padx=(6, 0)); self._register("files.open", open_btn)
            up_btn = self.button(bar, "上一级", self._file_up, compact=True); up_btn.pack(side="left", padx=(6, 0)); self._register("files.up", up_btn)
            box = tk.Frame(frame, bg=DEEP); box.pack(fill="both", expand=True); box.grid_rowconfigure(0, weight=1); box.grid_columnconfigure(0, weight=1)
            self.file_tree = ttk.Treeview(box, columns=("name", "size"), show="headings", height=8); self.file_tree.heading("name", text="名称", anchor="w"); self.file_tree.heading("size", text="大小", anchor="e"); self.file_tree.column("name", width=280, anchor="w"); self.file_tree.column("size", width=100, anchor="e"); self.file_tree.grid(row=0, column=0, sticky="nsew", padx=1, pady=1)
            self._register("files.region.tree", box); self._register("files.path", self.file_entry)
            scroll = ttk.Scrollbar(box, orient="vertical", command=self.file_tree.yview); scroll.grid(row=0, column=1, sticky="ns"); self.file_tree.configure(yscrollcommand=scroll.set); self.file_tree.bind("<Double-1>", self._file_open)
            self.file_info = tk.StringVar(value="只读预览。双击目录进入，双击文本文件查看（最多 258 KB）。")
            tk.Label(frame, textvariable=self.file_info, bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(6, 0))
        elif key == "actions":
            tk.Label(frame, text="配置中声明的操作会同时出现在 GUI 和机器接口中。", bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(0, 8))
            self.actions_holder = tk.Frame(frame, bg=BG); self.actions_holder.pack(fill="x")
        else:
            self.guide_text = tk.Text(frame, bg=DEEP, fg=FG, relief="flat", bd=0, highlightthickness=0, font=("Consolas", 10), wrap="word", padx=14, pady=12)
            self.guide_text.pack(fill="both", expand=True); self._set_readonly(self.guide_text, "在底部活动台或命令行运行 system.describe 查看命令目录。\n\n外部 AI 可用：\n  samactl.py --json system.describe\n  samactl.py --json overview.get\n  samactl.py --json metrics.summary range=1h\n  samactl.py --json processes.top by=memory limit=5\n  samactl.py --json changes.since cursor=0\n\n或把 samactl_mcp.py 注册为 MCP stdio server。\n所有外部调用使用本机随机令牌，只监听 127.0.0.1，并由当前已解锁的 GUI 会话执行。\n")
            self._register("guide.commands", self.guide_text); self._register("guide.views", self.guide_text)

    def _build_dock(self, parent):
        dock = tk.Frame(parent, bg=DEEP)
        head = tk.Frame(dock, bg=DEEP); head.pack(fill="x", padx=12, pady=(7, 3))
        tk.Label(head, text="活动与命令", bg=DEEP, fg=FG, font=BOLD).pack(side="left")
        tk.Label(head, text="  · 拖动分隔条调高度 · AI 与你的操作共用这条时间线", bg=DEEP, fg=MUTED, font=SMALL).pack(side="left")
        clear_btn = self.button(head, "清空视图", lambda: self._invoke_ui("ui.dock.clear", {}), compact=True); clear_btn.pack(side="right"); self._register("dock.clear", clear_btn); self._register("activity.view", dock)
        self.dock_text = tk.Text(dock, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", bd=0, highlightthickness=0, font=("Consolas", 9), wrap="word", height=6, padx=12, pady=4)
        self.dock_text.pack(fill="both", expand=True); self.dock_text.configure(state="disabled")
        self._register("activity.text", self.dock_text)
        row = tk.Frame(dock, bg=DEEP); row.pack(fill="x", padx=10, pady=(0, 8))
        tk.Label(row, text="›", bg=DEEP, fg=FG, font=("Consolas", 12, "bold"), padx=5).pack(side="left")
        self.command_entry = tk.Entry(row, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1, highlightbackground=DEEP, highlightcolor=FG, font=("Consolas", 11))
        self.command_entry.pack(side="left", fill="x", expand=True, ipady=6); self.command_entry.bind("<Return>", self._run_command); self.command_entry.bind("<Up>", self._history_up); self.command_entry.bind("<Down>", self._history_down)
        self.command_history, self.command_index = [], 0
        self.button(row, "发送", self._run_command, primary=True, compact=True).pack(side="right", padx=(7, 0))
        return dock

    def _set_readonly(self, widget, text):
        widget.configure(state="normal"); widget.delete("1.0", "end"); widget.insert("1.0", text); widget.configure(state="disabled")

    def _dock_write(self, text):
        if self.closing: return
        try:
            self.dock_text.configure(state="normal"); self.dock_text.insert("end", text)
            count = int(self.dock_text.index("end-1c").split(".")[0])
            if count > 800: self.dock_text.delete("1.0", f"{count - 600}.0")
            self.dock_text.see("end"); self.dock_text.configure(state="disabled")
        except tk.TclError: pass

    def _clear_dock(self):
        try:
            self.dock_text.configure(state="normal"); self.dock_text.delete("1.0", "end"); self.dock_text.configure(state="disabled")
        except tk.TclError: pass

    def _on_activity(self, event):
        self.dock_events.put(event)

    def _append_activity(self, event):
        stamp = datetime.fromtimestamp(event.ts).strftime("%H:%M:%S")
        detail = (" — " + event.detail[:180].replace("\n", " ")) if event.detail else ""
        if event.action == "ui.dock.clear" and event.actor == "你（GUI）":
            # The user asked for a blank dock; keep the clear event in the audit
            # timeline, but do not immediately print that event back into it.
            self.status_var.set(f"{event.actor} · {event.action} · {event.status}")
            return
        self._dock_write(f"[{stamp}] [{event.actor}] {event.action} · {event.status} · {event.summary}{detail}\n")
        if not (event.action in ("settings.update", "language.set", "approval.granted") and event.status == "ok"):
            self.status_var.set(f"{event.actor} · {event.action} · {event.status}")

    def _pump(self):
        if self.closing: return
        try:
            self.bridge_queue.pump(self._bridge_handler)
            while True:
                try: self._append_activity(self.dock_events.get_nowait())
                except queue.Empty: break
        except tk.TclError:
            return
        self._pump_id = self.root.after(60, self._pump)

    # ---------- lifecycle / data ----------
    def _new_runtime(self):
        self.core = SamaSSHCore(self.config, self.backend, self.history); self.core.log.listeners.append(self._on_activity)
        self.core.pending_approvals = {}
        self.bridge_queue.fast_handler = self._fast_bridge

    def _fast_bridge(self, name: str, args: dict) -> dict:
        try:
            return self.core.execute(name, args, actor="AI")
        except CommandFailure as exc:
            return exc.payload()

    def _set_connected(self):
        self.connected = True; self.connecting = False; self.conn_var.set("● 已连接" + (" · 演示" if self.demo else "")); self.host_var.set(self.target_text)
        self.status_var.set("连接成功"); self.core.log.add("system", "connection.opened", "ok", f"connected to {self.host_var.get()}")
        self.refresh()

    def _start_connect(self):
        if self.connected or self.connecting or self.backend is None:
            if self.backend is None: self.status_var.set("请先在左下角「目标设置」配置服务器")
            return
        self._connect(None)

    def _connect(self, passphrase):
        if self.backend is None or self.connected or self.connecting: return
        self.connecting = True; self.conn_var.set("◌ 正在连接…")
        self.status_var.set("正在通过 SSH 连接目标…")
        self._submit(lambda: self.backend.connect(passphrase), self._connected)

    def _connected(self, _result, exc):
        self.connecting = False
        if exc is not None:
            text = str(exc).lower()
            if isinstance(exc, PassphraseRequired) or "passphrase" in text or "authentication" in text or "could not read the ssh key" in text:
                dialog = PassphraseDialog(self.root, self.target, self.lang); self.root.wait_window(dialog)
                if dialog.result:
                    self.connecting = False; self._connect(dialog.result); return
            self.conn_var.set("○ 连接失败"); self.status_var.set(str(exc)); self.connect_btn.configure(state="normal")
            self.core.set_connected(False); self.core.log.add("system", "connection.failed", "error", str(exc), target_id="sidebar.connect", view="overview")
            return
        self.connected = True; self.conn_var.set("● 已连接" + (" · 演示" if self.demo else "")); self.host_var.set(self.target_text)
        self.status_var.set("连接成功"); self.core.set_connected(True)
        self.connect_btn.configure(state="disabled"); self.core.log.add("system", "connection.opened", "ok", f"connected to {self.host_var.get()}", target_id="sidebar.connect", view="overview")
        self.refresh()
    def refresh(self, actor="system"):
        if not self.connected: return
        self.core.log.add(actor, "refresh.requested", "info", "requested fresh overview and metrics", target_id="global.refresh", view="overview")
        self._poll_snapshot(); self._poll_overview()

    def _poll_overview(self):
        if not self.connected or self.inflight["overview"]: return
        self.inflight["overview"] = True; self.last_poll["overview"] = time.monotonic(); self._submit(self.backend.fetch_overview, self._overview_done)

    def _overview_done(self, data, exc):
        self.inflight["overview"] = False
        if exc is not None: self.status_var.set(f"概览刷新失败：{exc}"); return
        self.overview = data; self.core.ingest_overview(data); self._render_overview()

    def _poll_snapshot(self):
        if not self.connected or self.inflight["snapshot"]: return
        self.inflight["snapshot"] = True; self.last_poll["snapshot"] = time.monotonic(); self._submit(self.backend.fetch_snapshot, self._snapshot_done)

    def _snapshot_done(self, snapshot, exc):
        self.inflight["snapshot"] = False
        if exc is not None: self.status_var.set(f"采样失败：{exc}"); return
        self.last_metrics = derive_metrics(self.prev_snapshot, snapshot); self.prev_snapshot = snapshot; self.core.ingest_snapshot(snapshot, self.last_metrics); self._render_cards(snapshot); self._update_charts()

    def _submit(self, fn, callback):
        future = self.executor.submit(fn)
        def check():
            if self.closing: return
            if not future.done(): self.root.after(40, check); return
            try: value = future.result(); exc = None
            except Exception as error: value = None; exc = error
            callback(value, exc)
        self.root.after(40, check)

    def _render_overview(self):
        for child in self.services_frame.winfo_children(): child.destroy()
        for unit, state in self.overview.get("services", {}).items():
            row = tk.Frame(self.services_frame, bg=DEEP); row.pack(fill="x", pady=4)
            self._register(f"overview.service.{unit}", row)
            tk.Label(row, text="●" if state == "active" else "○", bg=DEEP, fg=FG if state == "active" else FAINT, font=(FONT, 10), width=2, anchor="w").pack(side="left")
            tk.Label(row, text=unit, bg=DEEP, fg=FG, font=BOLD, anchor="w").pack(side="left"); tk.Label(row, text=state, bg=DEEP, fg=MUTED if state != "active" else FG, font=SMALL, anchor="e").pack(side="right")

    def _render_cards(self, snap):
        m = self.last_metrics
        if not m: return
        cpu = "—" if m["cpu_percent"] is None else f"{m['cpu_percent']:.1f}%"
        self.cards["cpu"][0].configure(text=cpu); self.cards["cpu"][1].configure(text="负载 " + " / ".join(f"{x:.2f}" for x in snap.get("loadavg", [])))
        self.cards["memory"][0].configure(text=f"{m['memory_percent']:.1f}%"); self.cards["memory"][1].configure(text=f"{fmt_bytes(m['memory_used'])} / {fmt_bytes(m['memory_total'])}")
        self.cards["disk"][0].configure(text=f"{m['disk_percent']:.1f}%"); self.cards["disk"][1].configure(text=f"可用 {fmt_bytes(m['disk_free'])}")
        self.cards["uptime"][0].configure(text=fmt_duration(snap.get("uptime", 0))); self.cards["uptime"][1].configure(text=snap.get("hostname", ""))

    def _update_charts(self):
        if not hasattr(self, "charts"): return
        rng = self.view_range.get("metrics", "1h"); hours = {"1h": 1.0, "6h": 6.0, "24h": 24.0, "7d": 168.0}.get(rng, 1.0)
        points = self.history.query(hours)
        for chart in self.charts: chart.set_data(points, hours)
        self.chart_count.set(f"本机 {self.history.count()} 条")
        self._update_process_summary()

    def _update_process_summary(self):
        if not hasattr(self, "process_label") or not self.connected or self.core is None: return
        try:
            rows = self.core.execute("processes.top", {"by": "memory", "limit": 5}).get("rows", [])
        except CommandFailure:
            return
        text = "  ·  ".join(f"{r['name']} {fmt_bytes(r['rss_bytes'])}" for r in rows)
        self.process_label.configure(text=("进程 Top " if self.lang == "zh" else "Top processes ") + (text or "—"))

    def _tick(self):
        if self.closing: return
        try:
            if self.connected:
                now = time.monotonic()
                if not self.inflight["snapshot"] and now - self.last_poll["snapshot"] >= 2.0: self._poll_snapshot()
                if not self.inflight["overview"] and now - self.last_poll["overview"] >= 5.0: self._poll_overview()
            self._tick_id = self.root.after(300, self._tick)
        except tk.TclError: pass

    def _show(self, key):
        self.active = key; self.pages[key].tkraise()
        titles = {"overview": ("概览", "同一份状态与事件，供人和外部 AI 共同使用。"), "metrics": ("监控", "历史与实时资源曲线；也保存为本机 SQLite，供 AI 读取摘要。"), "files": ("文件", "只读的远程 SFTP 文件浏览；所有路径都在目标服务器上。"), "actions": ("操作", "同一套动作定义；GUI 按钮和外部 AI 的 action.request 都走人工确认。"), "guide": ("接口说明", "给外部 LLM 的稳定、节省 token 的本地接口。")}
        self.header_title.set(tr(titles[key][0], self.lang)); self.header_sub.set(tr(titles[key][1], self.lang))
        for name, btn in self.nav.items(): btn.configure(bg=FG if name == key else DEEP, fg=DEEP if name == key else FG)
        if key == "metrics": self._update_charts()
        if key == "actions": self._render_actions()
        if key == "files" and self.connected and not self.file_tree.get_children(): self._load_files()

    # ---------- semantic view presentation / exact yellow AI cue ----------
    def _present_view(self, view_id: str):
        if view_id in self.pages and self.active != view_id:
            self._show(view_id)

    def _clear_ai_highlight(self):
        self._highlight_job = None
        widget = self._highlighted_widget
        if widget is not None:
            try: widget.configure(highlightthickness=0)
            except tk.TclError: pass
        if getattr(self, "_tree_highlight", None):
            try:
                self.file_tree.item(self._tree_highlight, tags=())
                self.file_tree.selection_remove(self._tree_highlight)
            except tk.TclError: pass
            self._tree_highlight = None
        self._highlighted_widget = None

    def _highlight_widget(self, target_id: str, seconds: float = 3.2):
        """Highlight the exact GUI object named by a semantic view, not just a page."""
        if self._highlight_job is not None:
            try: self.root.after_cancel(self._highlight_job)
            except Exception: pass
        self._clear_ai_highlight()
        if target_id.startswith("view."):
            page = target_id[5:]
            if page in self.pages: self._present_view(page)
        else:
            for prefix in ("overview", "metrics", "files", "actions", "guide"):
                if target_id.startswith(prefix + ".") and prefix in self.pages:
                    self._present_view(prefix); break
        if target_id.startswith("files.item.") and hasattr(self, "file_tree"):
            path = target_id[len("files.item."):]
            if self.file_tree.exists(path):
                self._present_view("files"); self.file_tree.see(path); self.file_tree.focus(path)
                self.file_tree.tag_configure("ai_focus", background=YELLOW, foreground=DEEP)
                self.file_tree.item(path, tags=("ai_focus",))
                self._tree_highlight = path
            target_widget = self.widgets.get("files.region.tree")
        else:
            target_widget = self.widgets.get(target_id)
        if target_widget is None: return
        try:
            target_widget.configure(highlightthickness=4, highlightbackground=YELLOW, highlightcolor=YELLOW)
            self._highlighted_widget = target_widget
            self._highlight_job = self.root.after(max(300, int(seconds * 1000)), self._clear_ai_highlight)
        except tk.TclError:
            pass

    # ---------- shared activity console ----------
    def _run_command(self, _event=None):
        text = self.command_entry.get().strip(); self.command_entry.delete(0, "end")
        if not text: return "break"
        self.command_history.append(text); self.command_index = len(self.command_history)
        self._dock_write(f"\n› {text}\n")
        tokens = text.split(); name = tokens[0]
        if name == "help":
            self._dock_write("命令：" + ", ".join(c["name"] for c in COMMANDS) + "\n")
            return "break"
        args = {}
        for token in tokens[1:]:
            if "=" not in token:
                self._dock_write(("Arguments must be key=value\n" if self.lang == EN else "参数应写成 key=value\n")); return "break"
            key, value = token.split("=", 1); lower = value.lower()
            if value.startswith(("{", "[")):
                try: args[key] = json.loads(value)
                except ValueError: args[key] = value
            else:
                args[key] = True if lower == "true" else False if lower == "false" else int(value) if value.lstrip("-").isdigit() else value
        try:
            result = self.invoke(name, args, actor="你")
        except CommandFailure as exc:
            result = exc.payload(); self.core.log.add("你", name, "error", f"{exc.code}: {exc.message}")
        except Exception as exc:
            result = {"ok": False, "error": {"code": "internal_error", "message": str(exc)}}; self.core.log.add("你", name, "error", str(exc))
        self._dock_write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        return "break"

    def _history_up(self, _event=None):
        if not self.command_history: return "break"
        self.command_index = max(0, self.command_index - 1); self.command_entry.delete(0, "end"); self.command_entry.insert(0, self.command_history[self.command_index]); return "break"

    def _history_down(self, _event=None):
        if not self.command_history: return "break"
        self.command_index = min(len(self.command_history), self.command_index + 1); self.command_entry.delete(0, "end")
        if self.command_index < len(self.command_history): self.command_entry.insert(0, self.command_history[self.command_index])
        return "break"

    # ---------- actions and approvals ----------
    def _render_actions(self):
        for child in self.actions_holder.winfo_children(): child.destroy()
        if not self.config.actions:
            tk.Label(self.actions_holder, text="配置里还没有 actions。请在 config.json 的 actions 中声明。", bg=BG, fg=MUTED, font=BODY, anchor="w").pack(fill="x"); return
        for action in self.config.actions:
            card = tk.Frame(self.actions_holder, bg=DEEP, padx=16, pady=12); card.pack(fill="x", pady=(0, 8))
            self._register(f"actions.item.{action.id}", card)
            top = tk.Frame(card, bg=DEEP); top.pack(fill="x")
            tk.Label(top, text=action.title, bg=DEEP, fg=FG, font=BOLD, anchor="w").pack(side="left")
            tk.Label(top, text=f"{action.id}  ·  {action.risk}", bg=DEEP, fg=MUTED, font=SMALL).pack(side="right")
            tk.Label(card, text=action.description, bg=DEEP, fg=MUTED, font=SMALL, anchor="w", justify="left", wraplength=850).pack(fill="x", pady=(3, 3))
            line = tk.Frame(card, bg=DEEP); line.pack(fill="x")
            tk.Label(line, text="$ " + action.command, bg=DEEP, fg=FG, font=("Consolas", 10), anchor="w").pack(side="left")
            request_btn = self.button(line, "请求执行", lambda a=action: self._invoke_ui("action.request", {"id": a.id}), compact=True)
            request_btn.pack(side="right"); self._register(f"actions.item.{action.id}.request", request_btn)

    def _request_action(self, action_id: str, actor: str, request_id=None) -> dict:
        action = next((a for a in self.config.actions if a.id == action_id), None)
        if action is None: raise CommandFailure("unknown_action", f"Unknown action: {action_id}", "Call actions.list.")
        if self.config.autonomy == "read_only" and action.risk != "read_only":
            raise CommandFailure("policy_read_only", "This target is read-only.", "Change autonomy only in local config.")
        if not self.connected: raise CommandFailure("not_connected", "Target is not connected.", "Connect in the GUI first.")
        is_ai = str(actor).upper().startswith("AI")
        self.pending_serial += 1; request_id = request_id or f"req-{self.pending_serial:04d}"
        if is_ai:
            self._present_view("actions"); self._highlight_widget(f"actions.item.{action.id}", 30.0)
        if action.risk == "read_only" or self.config.autonomy == "allow":
            self.core.log.add(actor, "action.request", "accepted", f"{action.title} [{request_id}] · {self.config.autonomy}", target_id=f"actions.item.{action.id}", view="actions")
            self._execute_action(action, actor, request_id); return {"ok": True, "status": "accepted", "request_id": request_id, "action_id": action.id}
        self.core.pending_approvals[request_id] = {"request_id": request_id, "action_id": action.id, "actor": actor}
        self.core.log.add(actor, "action.request", "pending", f"{action.title} [{request_id}] · waiting for GUI approval", target_id=f"actions.item.{action.id}", view="actions")
        self.root.after(80, lambda: self._ask_approval(action, actor, request_id)); return {"ok": True, "status": "pending_approval", "request_id": request_id, "action_id": action.id, "hint": "Approve in SamaSSH GUI, then query changes.since for the result."}

    def _ask_approval(self, action, actor, request_id):
        if str(actor).upper().startswith("AI"): self._highlight_widget(f"actions.item.{action.id}", 30.0)
        dialog = ApprovalDialog(self.root, action, actor, self.lang); self.root.wait_window(dialog)
        allowed, note = dialog.result if dialog.result is not None else (False, "关闭窗口，未填写原因")
        self.core.pending_approvals.pop(request_id, None)
        if allowed:
            self.core.log.add("你", "approval.granted", "ok", f"{action.title} [{request_id}]", target_id=f"actions.item.{action.id}", view="actions"); self._execute_action(action, actor, request_id)
        else:
            self.core.log.add("你", "approval.denied", "denied", f"{action.title} [{request_id}] · {note or '未说明原因'}", target_id=f"actions.item.{action.id}", view="actions")

    def _execute_action(self, action, actor, request_id):
        target = f"actions.item.{action.id}"; self.core.log.add("system", "action.started", "started", f"{action.title} [{request_id}] by {actor}", target_id=target, view="actions")
        def done(result, exc):
            if exc is not None:
                self.core.log.add("system", "action.finished", "error", f"{action.title} [{request_id}] · {exc}", target_id=target, view="actions"); return
            code = result.get("exit_code", -1); status = "ok" if code == 0 else "error"
            detail = (result.get("stdout", "") + result.get("stderr", ""))[-1200:].replace("\n", " ")
            self.core.log.add("system", "action.finished", status, f"{action.title} [{request_id}] · exit={code} · {result.get('duration_s', 0)}s", detail, target_id=target, view="actions")
            if str(actor).upper().startswith("AI"): self._highlight_widget(target, 3.2)
        self._submit(lambda: self.backend.run_action(action), done)

    def _bridge_handler(self, name: str, args: dict):
        try:
            return self.invoke(name, args, actor="AI")
        except CommandFailure as exc:
            self.core.log.add("AI", name, "error", f"{exc.code}: {exc.message}"); raise

    # ---------- files ----------
    def _load_files(self):
        path = self.file_path.get().strip() or "/"
        if not path.startswith("/"): self.status_var.set("路径必须以 / 开头 / Path must begin with /"); return
        return self._invoke_ui("files.list", {"path": path, "present": True})

    def _apply_files_view(self, view):
        path = view.get("context", {}).get("params", {}).get("path", "/")
        self.file_path.set(path)
        entries = []
        for obj in view.get("objects", []):
            entries.append({"name": obj["label"], "path": obj["path"], "is_dir": obj["type"] == "directory", "size": obj.get("size_bytes", 0), "mtime": obj.get("mtime", 0)})
        self._files_loaded(entries, None)

    def _files_loaded(self, entries, exc):
        if exc is not None: self.status_var.set(f"读取目录失败：{exc}"); return
        for iid in self.file_tree.get_children(): self.file_tree.delete(iid)
        self.file_rows = {item["path"]: item for item in entries}
        for item in entries: self.file_tree.insert("", "end", iid=item["path"], values=(("▸ " if item["is_dir"] else "  ") + item["name"], "—" if item["is_dir"] else fmt_bytes(item["size"])))
        self.file_info.set(f"{len(entries)} 项 · {self.file_path.get()} · 只读")

    def _file_up(self):
        current = self.file_path.get().strip().rstrip("/") or "/"; parent = posixpath.dirname(current) or "/"
        return self._invoke_ui("files.list", {"path": parent, "present": True})

    def _file_open(self, _event=None):
        selection = self.file_tree.selection()
        if not selection: return
        item = getattr(self, "file_rows", {}).get(selection[0])
        if not item: return
        if item["is_dir"]:
            self._invoke_ui("files.list", {"path": item["path"], "present": True})
        elif self.connected:
            self._invoke_ui("files.read", {"path": item["path"]})

    def _file_preview(self, path, data, exc):
        if exc is not None: self.file_info.set(f"读取失败：{exc}"); return
        text = data.decode("utf-8", "replace")
        self._dock_write(f"\n--- {path} · {len(data)} bytes ---\n{text[:4000]}{'\\n…[truncated]' if len(text) > 4000 else ''}\n")
        self.file_info.set(f"{path} · {len(data)} bytes")

    # ---------- target config help / shutdown ----------
    def _toggle_language(self):
        return self._invoke_ui("language.set", {"language": "en" if self.config.language == "zh" else "zh"})

    def _settings(self):
        return self._invoke_ui("settings.open", {})

    def _open_settings(self):
        if self.settings_dialog is not None:
            try:
                if self.settings_dialog.winfo_exists():
                    self.settings_dialog.lift(); self.settings_dialog.focus_force(); return
            except tk.TclError:
                pass
        self.settings_dialog = SettingsDialog(self.root, self.config, self.lang, self._settings_saved)

    def _settings_saved(self, new_config):
        from dataclasses import asdict
        try:
            self.invoke("settings.update", {"config": asdict(new_config)}, actor="你（GUI）")
            self._render_actions(); return True
        except CommandFailure as exc:
            messagebox.showerror("SamaSSH", exc.message); return False

    def close(self):
        if self.closing: return
        self.closing = True
        for after_id in (getattr(self, "_pump_id", None), getattr(self, "_tick_id", None)):
            if after_id is not None:
                try: self.root.after_cancel(after_id)
                except Exception: pass
        try: self.config.dock_height = max(110, min(420, int(self.dock.winfo_height()))); self.config.save()
        except Exception: pass
        try: self.bridge.stop()
        except Exception: pass
        try: self.backend.close() if self.backend else None
        except Exception: pass
        try: self.executor.shutdown(wait=False, cancel_futures=True)
        except Exception: pass
        try: self.history.close()
        except Exception: pass
        try: self.root.destroy()
        except tk.TclError: pass
