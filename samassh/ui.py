from __future__ import annotations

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
            btn = tk.Button(side, text="    " + label, anchor="w", command=lambda k=key: self._show(k), bg=DEEP, fg=FG, activebackground=BG, activeforeground=FG,
                            bd=0, relief="flat", highlightthickness=0, font=(FONT, 12, "bold"), padx=14, pady=10, cursor="hand2")
            btn.pack(fill="x", padx=10, pady=2); self.nav[key] = btn
        bottom = tk.Frame(side, bg=DEEP); bottom.pack(side="bottom", fill="x", padx=18, pady=16)
        tk.Label(bottom, textvariable=self.conn_var, bg=DEEP, fg=FG, font=BOLD, anchor="w").pack(fill="x")
        tk.Label(bottom, textvariable=self.host_var, bg=DEEP, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(4, 10))
        self.connect_btn = self.button(bottom, "连接 / 重试", self._start_connect, compact=True); self.connect_btn.pack(fill="x", pady=(0, 7))
        self.button(bottom, "目标设置", self._settings, compact=True).pack(fill="x")
        self.lang_button = self.button(bottom, "Language: 中文" if self.lang == "zh" else "Language: English", self._toggle_language, compact=True)
        self.lang_button.pack(fill="x", pady=(7, 0))
        tk.Label(bottom, text="AI 与 GUI 共享操作和活动记录", bg=DEEP, fg=MUTED, font=(FONT, 8), anchor="w", justify="left", wraplength=176).pack(fill="x", pady=(12, 0))

        main = tk.Frame(workspace, bg=BG); main.grid(row=0, column=1, sticky="nsew"); main.grid_rowconfigure(1, weight=1); main.grid_columnconfigure(0, weight=1); self.main = main
        head = tk.Frame(main, bg=BG); head.grid(row=0, column=0, sticky="ew", padx=28, pady=(20, 12)); head.grid_columnconfigure(0, weight=1)
        tk.Label(head, textvariable=self.header_title, bg=BG, fg=FG, font=TITLE, anchor="w").grid(row=0, column=0, sticky="w")
        tk.Label(head, textvariable=self.header_sub, bg=BG, fg=MUTED, font=SMALL, anchor="w").grid(row=1, column=0, sticky="w", pady=(3, 0))
        self.header_button = self.button(head, "刷新", self.refresh, compact=True); self.header_button.grid(row=0, column=1, rowspan=2, sticky="e")

        self.content = tk.Frame(main, bg=BG)
        self.content.grid(row=1, column=0, sticky="nsew", padx=28, pady=(0, 6))
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)
        self.pages = {}
        for key in ("overview", "metrics", "files", "actions", "guide"):
            frame = tk.Frame(self.content, bg=BG); frame.grid(row=0, column=0, sticky="nsew"); self.pages[key] = frame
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
                tk.Label(card, text=label, bg=DEEP, fg=MUTED, font=SMALL_BOLD, anchor="w").pack(fill="x")
                value = tk.Label(card, text="—", bg=DEEP, fg=FG, font=(FONT, 21, "bold"), anchor="w"); value.pack(fill="x", pady=(1, 0)); detail = tk.Label(card, text="等待采样", bg=DEEP, fg=MUTED, font=SMALL, anchor="w"); detail.pack(fill="x")
                self.cards[name] = (value, detail)
            tk.Label(frame, text="服务状态", bg=BG, fg=FG, font=(FONT, 11, "bold"), anchor="w").pack(fill="x", pady=(16, 7))
            self.services_frame = tk.Frame(frame, bg=DEEP, padx=14, pady=7); self.services_frame.pack(fill="x"); self.service_labels = []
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
        elif key == "files":
            bar = tk.Frame(frame, bg=BG); bar.pack(fill="x", pady=(0, 7)); self.file_path = tk.StringVar(value="/")
            self.file_entry = tk.Entry(bar, textvariable=self.file_path, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1, highlightbackground=DEEP, highlightcolor=FG, font=("Consolas", 10))
            self.file_entry.pack(side="left", fill="x", expand=True, ipady=6); self.file_entry.bind("<Return>", lambda _e: self._load_files())
            self.button(bar, "打开", self._load_files, compact=True).pack(side="left", padx=(6, 0)); self.button(bar, "上一级", self._file_up, compact=True).pack(side="left", padx=(6, 0))
            box = tk.Frame(frame, bg=DEEP); box.pack(fill="both", expand=True); box.grid_rowconfigure(0, weight=1); box.grid_columnconfigure(0, weight=1)
            self.file_tree = ttk.Treeview(box, columns=("name", "size"), show="headings", height=8); self.file_tree.heading("name", text="名称", anchor="w"); self.file_tree.heading("size", text="大小", anchor="e"); self.file_tree.column("name", width=280, anchor="w"); self.file_tree.column("size", width=100, anchor="e"); self.file_tree.grid(row=0, column=0, sticky="nsew", padx=1, pady=1)
            scroll = ttk.Scrollbar(box, orient="vertical", command=self.file_tree.yview); scroll.grid(row=0, column=1, sticky="ns"); self.file_tree.configure(yscrollcommand=scroll.set); self.file_tree.bind("<Double-1>", self._file_open)
            self.file_info = tk.StringVar(value="只读预览。双击目录进入，双击文本文件查看（最多 258 KB）。")
            tk.Label(frame, textvariable=self.file_info, bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(6, 0))
        elif key == "actions":
            tk.Label(frame, text="配置中声明的操作会同时出现在 GUI 和机器接口中。", bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(0, 8))
            self.actions_holder = tk.Frame(frame, bg=BG); self.actions_holder.pack(fill="x")
        else:
            self.guide_text = tk.Text(frame, bg=DEEP, fg=FG, relief="flat", bd=0, highlightthickness=0, font=("Consolas", 10), wrap="word", padx=14, pady=12)
            self.guide_text.pack(fill="both", expand=True); self._set_readonly(self.guide_text, "在底部活动台或命令行运行 system.describe 查看命令目录。\n\n外部 AI 可用：\n  samactl.py --json system.describe\n  samactl.py --json overview.get\n  samactl.py --json metrics.summary range=1h\n  samactl.py --json processes.top by=memory limit=5\n  samactl.py --json changes.since cursor=0\n\n或把 samactl_mcp.py 注册为 MCP stdio server。\n所有外部调用使用本机随机令牌，只监听 127.0.0.1，并由当前已解锁的 GUI 会话执行。\n")

    def _build_dock(self, parent):
        dock = tk.Frame(parent, bg=DEEP)
        head = tk.Frame(dock, bg=DEEP); head.pack(fill="x", padx=12, pady=(7, 3))
        tk.Label(head, text="活动与命令", bg=DEEP, fg=FG, font=BOLD).pack(side="left")
        tk.Label(head, text="  · 拖动分隔条调高度 · AI 与你的操作共用这条时间线", bg=DEEP, fg=MUTED, font=SMALL).pack(side="left")
        self.button(head, "清空视图", self._clear_dock, compact=True).pack(side="right")
        self.dock_text = tk.Text(dock, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", bd=0, highlightthickness=0, font=("Consolas", 9), wrap="word", height=6, padx=12, pady=4)
        self.dock_text.pack(fill="both", expand=True); self.dock_text.configure(state="disabled")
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
        self._dock_write(f"[{stamp}] [{event.actor}] {event.action} · {event.status} · {event.summary}{detail}\n")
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
            self.conn_var.set("○ 连接失败"); self.status_var.set(str(exc)); self.core.log.add("system", "connection.failed", "error", str(exc))
            return
        self.connected = True; self.conn_var.set("● 已连接" + (" · 演示" if self.demo else "")); self.host_var.set(self.target_text)
        self.status_var.set("连接成功"); self.core.log.add("system", "connection.opened", "ok", f"connected to {self.host_var.get()}")
        self.refresh()
    def refresh(self):
        if not self.connected: return
        self.core.log.add("system", "refresh.requested", "info", "GUI refreshed overview")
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
        points = self.history.query(1.0)
        for chart in self.charts: chart.set_data(points, 1.0)
        self.chart_count.set(f"本机 {self.history.count()} 条")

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

    # ---------- yellow AI activity cue ----------
    def _clear_ai_highlight(self):
        self._highlight_job = None
        widget = self._highlighted_widget
        if widget is not None:
            try: widget.configure(highlightthickness=0)
            except tk.TclError: pass
        self._highlighted_widget = None

    def _highlight_ai(self, name: str, seconds: float = 3.2):
        """Make an external AI's operation visible in the same place a human would use."""
        targets = {"overview.get": self.pages["overview"], "metrics.current": self.pages["metrics"],
                   "metrics.summary": self.pages["metrics"], "processes.top": self.pages["metrics"],
                   "files.list": self.pages["files"], "files.read": self.pages["files"],
                   "actions.list": self.pages["actions"], "action.request": self.pages["actions"]}
        page = {"overview.get": "overview", "metrics.current": "metrics", "metrics.summary": "metrics", "processes.top": "metrics",
                "files.list": "files", "files.read": "files", "actions.list": "actions", "action.request": "actions"}.get(name)
        widget = targets.get(name, self.dock if name in ("activity.list", "changes.since") else None)
        if widget is None: return
        if page and self.active != page: self._show(page)
        if self._highlight_job is not None:
            try: self.root.after_cancel(self._highlight_job)
            except Exception: pass
        self._clear_ai_highlight()
        try:
            widget.configure(highlightthickness=4, highlightbackground=YELLOW, highlightcolor=YELLOW)
            self._highlighted_widget = widget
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
            args[key] = True if lower == "true" else False if lower == "false" else int(value) if value.lstrip("-").isdigit() else value
        try:
            if name == "action.request":
                result = self._request_action(str(args.get("id", "")), "你", request_id=None)
            else:
                result = self.core.execute(name, args, actor="你")
                self.core.record_user_read(name, result, "你")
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
            top = tk.Frame(card, bg=DEEP); top.pack(fill="x")
            tk.Label(top, text=action.title, bg=DEEP, fg=FG, font=BOLD, anchor="w").pack(side="left")
            tk.Label(top, text=f"{action.id}  ·  {action.risk}", bg=DEEP, fg=MUTED, font=SMALL).pack(side="right")
            tk.Label(card, text=action.description, bg=DEEP, fg=MUTED, font=SMALL, anchor="w", justify="left", wraplength=850).pack(fill="x", pady=(3, 3))
            line = tk.Frame(card, bg=DEEP); line.pack(fill="x")
            tk.Label(line, text="$ " + action.command, bg=DEEP, fg=FG, font=("Consolas", 10), anchor="w").pack(side="left")
            self.button(line, "请求执行", lambda a=action: self._request_action(a.id, "你（GUI）", None), compact=True).pack(side="right")

    def _request_action(self, action_id: str, actor: str, request_id=None) -> dict:
        action = next((a for a in self.config.actions if a.id == action_id), None)
        if action is None: raise CommandFailure("unknown_action", f"Unknown action: {action_id}", "Call actions.list.")
        if self.config.autonomy == "read_only" and action.risk != "read_only":
            raise CommandFailure("policy_read_only", "This target is read-only.", "Change autonomy only in local config.")
        if not self.connected: raise CommandFailure("not_connected", "Target is not connected.", "Connect in the GUI first.")
        self.pending_serial += 1; request_id = request_id or f"req-{self.pending_serial:04d}"
        if actor == "AI":
            self._highlight_ai("action.request", 30.0)
        if action.risk == "read_only" or self.config.autonomy == "allow":
            self.core.log.add(actor, "action.request", "accepted", f"{action.title} [{request_id}] · {self.config.autonomy}")
            self._execute_action(action, actor, request_id); return {"ok": True, "status": "accepted", "request_id": request_id, "action_id": action.id}
        self.core.log.add(actor, "action.request", "pending", f"{action.title} [{request_id}] · waiting for GUI approval")
        self.root.after(80, lambda: self._ask_approval(action, actor, request_id)); return {"ok": True, "status": "pending_approval", "request_id": request_id, "action_id": action.id, "hint": "Approve in SamaSSH GUI, then query changes.since for the result."}

    def _ask_approval(self, action, actor, request_id):
        dialog = ApprovalDialog(self.root, action, actor, self.lang); self.root.wait_window(dialog)
        allowed, note = dialog.result if dialog.result is not None else (False, "关闭窗口，未填写原因")
        if allowed:
            self.core.log.add("你", "approval.granted", "ok", f"{action.title} [{request_id}]"); self._execute_action(action, actor, request_id)
        else:
            self.core.log.add("你", "approval.denied", "denied", f"{action.title} [{request_id}] · {note or '未说明原因'}")

    def _execute_action(self, action, actor, request_id):
        self.core.log.add("system", "action.started", "started", f"{action.title} [{request_id}] by {actor}")
        def done(result, exc):
            if exc is not None:
                self.core.log.add("system", "action.finished", "error", f"{action.title} [{request_id}] · {exc}"); return
            code = result.get("exit_code", -1); status = "ok" if code == 0 else "error"
            detail = (result.get("stdout", "") + result.get("stderr", ""))[-1200:].replace("\n", " ")
            self.core.log.add("system", "action.finished", status, f"{action.title} [{request_id}] · exit={code} · {result.get('duration_s', 0)}s", detail)
        self._submit(lambda: self.backend.run_action(action), done)

    def _bridge_handler(self, name: str, args: dict):
        if not self.connected and name not in ("system.describe", "activity.list", "changes.since"):
            raise CommandFailure("not_connected", "Target is not connected.", "Connect in the GUI first.", True)
        if name == "action.request":
            return self._request_action(str(args.get("id", "")), "AI", request_id=None)
        try:
            result = self.core.execute(name, args, actor="AI")
        except CommandFailure as exc:
            self.core.log.add("AI", name, "error", f"{exc.code}: {exc.message}"); raise
        self.core.record_user_read(name, result, "AI")
        self._highlight_ai(name)
        return result

    # ---------- files ----------
    def _load_files(self):
        if not self.connected or self.backend is None: self.status_var.set("尚未连接目标"); return
        path = self.file_path.get().strip() or "/"
        if not path.startswith("/"): self.status_var.set("路径必须以 / 开头 / Path must begin with /"); return
        self._submit(lambda: self.backend.list_dir(path), self._files_loaded)

    def _files_loaded(self, entries, exc):
        if exc is not None: self.status_var.set(f"读取目录失败：{exc}"); return
        for iid in self.file_tree.get_children(): self.file_tree.delete(iid)
        self.file_rows = {item["path"]: item for item in entries}
        for item in entries: self.file_tree.insert("", "end", iid=item["path"], values=(("▸ " if item["is_dir"] else "  ") + item["name"], "—" if item["is_dir"] else fmt_bytes(item["size"])))
        self.file_info.set(f"{len(entries)} 项 · {self.file_path.get()} · 只读")

    def _file_up(self):
        current = self.file_path.get().strip().rstrip("/") or "/"; self.file_path.set(posixpath.dirname(current) or "/"); self._load_files()

    def _file_open(self, _event=None):
        selection = self.file_tree.selection()
        if not selection: return
        item = getattr(self, "file_rows", {}).get(selection[0])
        if not item: return
        if item["is_dir"]:
            self.file_path.set(item["path"]); self._load_files()
        elif self.connected:
            self._submit(lambda: self.backend.read_file(item["path"]), lambda data, exc: self._file_preview(item["path"], data, exc))

    def _file_preview(self, path, data, exc):
        if exc is not None: self.file_info.set(f"读取失败：{exc}"); return
        text = data.decode("utf-8", "replace")
        self._dock_write(f"\n--- {path} · {len(data)} bytes ---\n{text[:4000]}{'\\n…[truncated]' if len(text) > 4000 else ''}\n")
        self.file_info.set(f"{path} · {len(data)} bytes")

    # ---------- target config help / shutdown ----------
    def _toggle_language(self):
        self.config.language = "en" if self.config.language == "zh" else "zh"
        try: self.config.save()
        except OSError as exc: self.status_var.set(str(exc))
        self.lang_button.configure(text="Language: 中文" if self.config.language == "zh" else "Language: English")
        if self.config.language == "en":
            messagebox.showinfo("SamaSSH", "Language saved as English. Restart SamaSSH to apply.")
        else:
            messagebox.showinfo("SamaSSH", "语言已设置为中文，请重新启动 SamaSSH 后生效。")

    def _settings(self):
        dialog = tk.Toplevel(self.root); dialog.title("目标设置"); dialog.configure(bg=BG); dialog.transient(self.root); dialog.resizable(False, False)
        body = tk.Frame(dialog, bg=BG, padx=24, pady=20); body.pack(fill="both", expand=True)
        tk.Label(body, text="SamaSSH alpha 使用配置文件", bg=BG, fg=FG, font=(FONT, 15, "bold"), anchor="w").pack(fill="x")
        tk.Label(body, text=f"编辑以下文件里的 target、services、actions、autonomy，然后重新启动：\n{config_path()}", bg=BG, fg=MUTED, font=BODY, justify="left", wraplength=600).pack(fill="x", pady=(10, 12))
        note = tk.Text(body, bg=DEEP, fg=FG, relief="flat", bd=0, highlightthickness=0, font=("Consolas", 9), height=9, width=68, padx=10, pady=8)
        note.pack(fill="x")
        try: text = config_path().read_text(encoding="utf-8") if config_path().exists() else json.dumps({"target": {"name": "Example", "host": "203.0.113.10", "port": 22, "username": "deploy", "key_path": "~/.ssh/id_ed25519", "services": ["ssh.service", "nginx.service"]}, "actions": [], "autonomy": "confirm"}, ensure_ascii=False, indent=2)
        except OSError: text = ""
        self._set_readonly(note, text)
        row = tk.Frame(body, bg=BG); row.pack(fill="x", pady=(12, 0))
        self.button(row, "打开配置文件夹", lambda: (config_path().parent.mkdir(parents=True, exist_ok=True), os.startfile(str(config_path().parent))), compact=True).pack(side="left")
        self.button(row, "关闭", dialog.destroy, compact=True).pack(side="right")
        localize_tree(dialog, self.lang)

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
