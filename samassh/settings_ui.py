from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .config import ActionSpec, AppConfig, Target, config_path, example_config


BG, DEEP, FG = "#2b2d2f", "#1d1f20", "#ffffff"
MUTED, FAINT = "#c8c9ca", "#9ea0a2"
FONT = "Microsoft YaHei UI"
BODY = (FONT, 10)
SMALL = (FONT, 9)
SMALL_BOLD = (FONT, 9, "bold")
BOLD = (FONT, 10, "bold")


def open_config_location() -> tuple[bool, str]:
    """Open Explorer with the config file selected; return (success, message)."""
    path = config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            # A real, editable file is more useful than opening an empty directory.
            example = {"target": {"name": "Example server", "host": "203.0.113.10", "port": 22, "username": "deploy",
                                  "key_path": "~/.ssh/id_ed25519", "services": ["ssh.service", "nginx.service"]},
                       "actions": example_config()["actions"], "autonomy": "confirm", "language": "zh", "dock_height": 190}
            path.write_text(json.dumps(example, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        return False, str(exc)
    try:
        if os.name == "nt":
            # explorer.exe handles the select syntax; fall back to opening the folder itself.
            try:
                subprocess.Popen(["explorer.exe", f"/select,{path}"], close_fds=True)
                return True, str(path)
            except OSError:
                os.startfile(str(path.parent))  # type: ignore[attr-defined]
                return True, str(path)
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
        return True, str(path)
    except OSError as exc:
        return False, str(exc)


class ActionEditor(tk.Toplevel):
    def __init__(self, parent, language: str, action: ActionSpec | None = None, existing_ids: set[str] | None = None):
        super().__init__(parent)
        self.lang = language
        self.result: ActionSpec | None = None
        self.existing = existing_ids or set()
        self.title(self._t("编辑动作", "Edit action") if action else self._t("添加动作", "Add action"))
        self.configure(bg=BG); self.resizable(False, False); self.transient(parent)
        body = tk.Frame(self, bg=BG, padx=24, pady=20); body.pack(fill="both", expand=True)
        body.grid_columnconfigure(1, weight=1)
        values = {"id": action.id if action else "", "title": action.title if action else "",
                  "description": action.description if action else "", "command": action.command if action else "",
                  "risk": action.risk if action else "confirm"}
        self.vars: dict[str, tk.StringVar] = {}
        rows = [("id", self._t("ID", "ID")), ("title", self._t("名称", "Title")), ("description", self._t("说明", "Description")),
                ("command", self._t("命令", "Command")), ("risk", self._t("风险", "Risk"))]
        for row, (key, label) in enumerate(rows):
            tk.Label(body, text=label, bg=BG, fg=MUTED, font=SMALL_BOLD, anchor="w").grid(row=row, column=0, sticky="w", padx=(0, 12), pady=6)
            var = tk.StringVar(value=values[key]); self.vars[key] = var
            widget = tk.Entry(body, textvariable=var, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1,
                              highlightbackground=DEEP, highlightcolor=FG, font=("Consolas" if key == "command" else FONT, 10), width=48)
            widget.grid(row=row, column=1, sticky="ew", ipady=6, pady=6)
        self.vars["risk"].set(values["risk"])
        risk = ttk.Combobox(body, textvariable=self.vars["risk"], values=("confirm", "read_only"), state="readonly", width=18)
        risk.grid(row=4, column=1, sticky="w", pady=6)
        hint = self._t("风险 = confirm：需要批准；read_only：只读诊断动作，可自动执行。", "Risk = confirm: needs approval; read_only: diagnostic action that may run automatically.")
        tk.Label(body, text=hint, bg=BG, fg=MUTED, font=SMALL, anchor="w", justify="left", wraplength=460).grid(row=5, column=1, sticky="w", pady=(0, 10))
        buttons = tk.Frame(body, bg=BG); buttons.grid(row=6, column=0, columnspan=2, sticky="e", pady=(8, 0))
        cancel = tk.Button(buttons, text=self._t("取消", "Cancel"), command=self.destroy, bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=16, pady=8)
        cancel.pack(side="right", padx=(8, 0))
        save = tk.Button(buttons, text=self._t("确定", "OK"), command=self._save, bg=FG, fg=DEEP, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=18, pady=8)
        save.pack(side="right"); self.bind("<Return>", lambda _e: self._save()); self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        self.geometry(f"+{parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_reqwidth()) // 2)}+{parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_reqheight()) // 2)}")
        self.grab_set(); self.focus_set()

    def _t(self, zh: str, en: str) -> str:
        return en if self.lang == "en" else zh

    def _save(self):
        values = {key: var.get().strip() for key, var in self.vars.items()}
        if not values["id"] or not values["title"] or not values["command"]:
            messagebox.showwarning(self._t("缺少字段", "Missing fields"), self._t("ID、名称和命令不能为空。", "ID, title and command are required."), parent=self); return
        if values["id"] in self.existing:
            messagebox.showwarning(self._t("重复 ID", "Duplicate ID"), self._t("该动作 ID 已存在。", "This action ID already exists."), parent=self); return
        if values["risk"] not in ("confirm", "read_only"):
            messagebox.showwarning(self._t("风险值无效", "Invalid risk"), "confirm / read_only", parent=self); return
        self.result = ActionSpec(id=values["id"], title=values["title"], description=values["description"], command=values["command"], risk=values["risk"])
        self.destroy()


class SettingsDialog(tk.Toplevel):
    def __init__(self, parent, config: AppConfig, language: str, on_save=None):
        super().__init__(parent)
        self.lang = language
        self.on_save = on_save
        self.result: AppConfig | None = None
        self.config_copy = copy.deepcopy(config).normalized()
        self.title(self._t("目标与策略设置", "Target & policy settings"))
        self.configure(bg=BG); self.transient(parent); self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        body = tk.Frame(self, bg=BG, padx=24, pady=20); body.pack(fill="both", expand=True)
        tk.Label(body, text=self._t("目标与策略设置", "Target & policy settings"), bg=BG, fg=FG, font=(FONT, 16, "bold"), anchor="w").pack(fill="x")
        tk.Label(body, text=self._t("在这里编辑并保存；动作权限与动作列表保存后立即在当前会话生效；连接目标、界面语言和停靠栏高度重启后生效。",
                                     "Edit and save here. AI action policy and configured actions take effect immediately in this session; target connection, interface language and dock height apply after restart."),
                 bg=BG, fg=MUTED, font=SMALL, anchor="w").pack(fill="x", pady=(3, 12))

        self.vars: dict[str, tk.StringVar] = {}
        target = self.config_copy.target or Target()
        form = tk.Frame(body, bg=BG); form.pack(fill="x")
        tk.Label(form, text=self._t("目标服务器", "Target server"), bg=BG, fg=FG, font=(FONT, 11, "bold"), anchor="w").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        self._entry(form, "name", self._t("名称", "Name"), target.name, 1, 0)
        self._entry(form, "host", self._t("主机 / IP", "Host / IP"), target.host, 1, 2)
        self._entry(form, "port", self._t("端口", "Port"), str(target.port), 2, 0, small=True)
        self._entry(form, "username", self._t("用户名", "Username"), target.username, 2, 2)
        self._entry(form, "key_path", self._t("密钥路径", "Key path"), target.key_path, 3, 0, span=3)
        tk.Button(form, text=self._t("浏览…", "Browse…"), command=self._browse_key, bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=SMALL_BOLD, padx=10, pady=5).grid(row=3, column=4, padx=(8, 0))
        self._entry(form, "services", self._t("监控服务（逗号分隔）", "Services (comma separated)"), ", ".join(target.services), 4, 0, span=5)
        form.grid_columnconfigure(1, weight=1); form.grid_columnconfigure(3, weight=1)

        action_head = tk.Frame(body, bg=BG); action_head.pack(fill="x", pady=(14, 5))
        tk.Label(action_head, text=self._t("已配置动作", "Configured actions"), bg=BG, fg=FG, font=(FONT, 11, "bold")).pack(side="left")
        self.action_tree = ttk.Treeview(body, columns=("title", "id", "risk"), show="headings", height=4)
        for key, title, width in (("title", self._t("名称", "Title"), 250), ("id", "ID", 150), ("risk", self._t("风险", "Risk"), 120)):
            self.action_tree.heading(key, text=title, anchor="w"); self.action_tree.column(key, width=width, anchor="w")
        self.action_tree.pack(fill="x")
        action_buttons = tk.Frame(body, bg=BG); action_buttons.pack(fill="x", pady=(6, 0))
        for text, command in ((self._t("添加", "Add"), self._add_action), (self._t("编辑", "Edit"), self._edit_action), (self._t("删除", "Delete"), self._delete_action)):
            tk.Button(action_buttons, text=text, command=command, bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=SMALL_BOLD, padx=12, pady=6).pack(side="left", padx=(0, 7))
        self._refresh_actions()

        policy = tk.Frame(body, bg=BG); policy.pack(fill="x", pady=(14, 0)); policy.grid_columnconfigure(1, weight=1); policy.grid_columnconfigure(3, weight=1)
        tk.Label(policy, text=self._t("AI 动作权限", "AI action policy"), bg=BG, fg=FG, font=(FONT, 11, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        self.policy_var = tk.StringVar(value=self.config_copy.autonomy)
        ttk.Combobox(policy, textvariable=self.policy_var, values=("read_only", "confirm", "allow"), state="readonly", width=18).grid(row=1, column=0, sticky="w", pady=(5, 0), padx=(0, 20))
        self.policy_hint = tk.Label(policy, text=self._policy_text(self.config_copy.autonomy), bg=BG, fg=MUTED, font=SMALL, anchor="w", justify="left", wraplength=680)
        self.policy_hint.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.policy_var.trace_add("write", lambda *_: self.policy_hint.configure(text=self._policy_text(self.policy_var.get())))
        tk.Label(policy, text=self._t("界面语言", "Interface language"), bg=BG, fg=FG, font=BOLD).grid(row=3, column=0, sticky="w", pady=(10, 0))
        self.language_var = tk.StringVar(value="中文" if self.config_copy.language == "zh" else "English")
        ttk.Combobox(policy, textvariable=self.language_var, values=("中文", "English"), state="readonly", width=18).grid(row=4, column=0, sticky="w", pady=(4, 0))
        tk.Label(policy, text=self._t("不是同屏混排；保存并重启后整个界面切换。", "Not mixed on screen; restart after saving to switch the whole UI."), bg=BG, fg=MUTED, font=SMALL).grid(row=4, column=1, sticky="w", padx=(12, 0))

        footer = tk.Frame(body, bg=BG); footer.pack(fill="x", pady=(16, 0))
        folder = tk.Button(footer, text=self._t("打开配置文件夹", "Open config folder"), command=self._open_folder, bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=SMALL_BOLD, padx=12, pady=7)
        folder.pack(side="left")
        copy_btn = tk.Button(footer, text=self._t("复制路径", "Copy path"), command=self._copy_path, bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=SMALL_BOLD, padx=12, pady=7)
        copy_btn.pack(side="left", padx=(7, 0))
        cancel = tk.Button(footer, text=self._t("取消", "Cancel"), command=self.destroy, bg=DEEP, fg=FG, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=16, pady=8)
        cancel.pack(side="right", padx=(8, 0))
        save = tk.Button(footer, text=self._t("保存", "Save"), command=self._save, bg=FG, fg=DEEP, bd=0, relief="flat", highlightthickness=0, font=BOLD, padx=20, pady=8)
        save.pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        width, height = max(760, self.winfo_reqwidth()), max(650, self.winfo_reqheight())
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{width}x{height}+{max(0, parent.winfo_rootx() + (parent.winfo_width() - width) // 2)}+{max(0, min(sh - height - 40, parent.winfo_rooty() + (parent.winfo_height() - height) // 2))}")
        self.grab_set(); self.focus_set()

    def _t(self, zh: str, en: str) -> str:
        return en if self.lang == "en" else zh

    def _policy_text(self, value: str) -> str:
        texts = {
            "read_only": ("非只读动作会被拒绝；只读诊断动作可执行。", "Non-read-only actions are refused; read-only diagnostic actions may run."),
            "confirm": ("外部 AI 请求动作时，在 GUI 中显示待批准命令；人可允许一次或拒绝并填写原因。", "External AI action requests show the exact command for human approval; allow once or deny with a reason."),
            "allow": ("保存后当前会话立即生效：外部 AI 可直接执行已配置动作和后续设置更改，无需逐次确认。仅用于你完全信任的会话。", "Takes effect immediately: external AI may run configured actions and later settings changes without per-request confirmation. Use only for a trusted session."),
        }
        zh, en = texts.get(value, texts["confirm"]); return self._t(zh, en)

    def _entry(self, form, key: str, label: str, value: str, row: int, col: int, span: int = 1, small: bool = False):
        tk.Label(form, text=label, bg=BG, fg=MUTED, font=SMALL_BOLD, anchor="w").grid(row=row, column=col, sticky="w", padx=(0 if col == 0 else 14, 6), pady=4)
        var = tk.StringVar(value=value); self.vars[key] = var
        entry = tk.Entry(form, textvariable=var, bg=DEEP, fg=FG, insertbackground=FG, relief="flat", highlightthickness=1,
                         highlightbackground=DEEP, highlightcolor=FG, font=("Consolas", 10) if key in ("host", "key_path", "services") else BODY,
                         width=8 if small else (42 if span == 1 else 62))
        entry.grid(row=row, column=col + 1, columnspan=span, sticky="ew", ipady=5, pady=4)
        return entry

    def _browse_key(self):
        initial = Path(self.vars["key_path"].get()).expanduser()
        filename = filedialog.askopenfilename(parent=self, initialdir=str(initial.parent) if initial.parent.exists() else str(Path.home()), title=self._t("选择 SSH 私钥", "Select SSH private key"))
        if filename: self.vars["key_path"].set(filename)

    def _refresh_actions(self):
        for iid in self.action_tree.get_children(): self.action_tree.delete(iid)
        for index, action in enumerate(self.config_copy.actions):
            self.action_tree.insert("", "end", iid=str(index), values=(action.title, action.id, action.risk))

    def _selected_action_index(self) -> int | None:
        selected = self.action_tree.selection()
        return int(selected[0]) if selected else None

    def _add_action(self):
        used = {a.id for a in self.config_copy.actions}; editor = ActionEditor(self, self.lang, None, used); self.wait_window(editor)
        if editor.result is not None:
            self.config_copy.actions.append(editor.result); self._refresh_actions()

    def _edit_action(self):
        index = self._selected_action_index()
        if index is None: messagebox.showinfo(self._t("选择动作", "Select an action"), self._t("请先选中一个动作。", "Select an action first."), parent=self); return
        old = self.config_copy.actions[index]
        used = {a.id for i, a in enumerate(self.config_copy.actions) if i != index}
        editor = ActionEditor(self, self.lang, old, used); self.wait_window(editor)
        if editor.result is not None:
            self.config_copy.actions[index] = editor.result; self._refresh_actions()

    def _delete_action(self):
        index = self._selected_action_index()
        if index is None: return
        action = self.config_copy.actions[index]
        if messagebox.askyesno(self._t("删除动作", "Delete action"), self._t(f"删除动作「{action.title}」？", f"Delete action “{action.title}”?"), parent=self):
            del self.config_copy.actions[index]; self._refresh_actions()

    def _open_folder(self):
        ok, message = open_config_location()
        if not ok:
            self.clipboard_clear(); self.clipboard_append(str(config_path().parent))
            messagebox.showwarning(self._t("无法自动打开", "Could not open automatically"), self._t(f"已复制路径到剪贴板：\n{message}", f"Path copied to clipboard:\n{message}"), parent=self)

    def _copy_path(self):
        self.clipboard_clear(); self.clipboard_append(str(config_path())); self.update_idletasks()

    def _save(self):
        values = {key: var.get().strip() for key, var in self.vars.items()}
        try: port = int(values["port"])
        except ValueError:
            messagebox.showwarning(self._t("端口无效", "Invalid port"), self._t("端口必须是 1–65535 的整数。", "Port must be an integer from 1 to 65535."), parent=self); return
        if not 1 <= port <= 65535:
            messagebox.showwarning(self._t("端口无效", "Invalid port"), self._t("端口必须是 1–65535 的整数。", "Port must be an integer from 1 to 65535."), parent=self); return
        if values["host"] or values["name"]:
            if not (values["name"] and values["host"] and values["username"]):
                messagebox.showwarning(self._t("缺少字段", "Missing fields"), self._t("目标需要名称、主机和用户名。", "A target needs a name, host and username."), parent=self); return
            services = [s.strip() for s in values["services"].split(",") if s.strip()]
            self.config_copy.target = Target(name=values["name"], host=values["host"], port=port, username=values["username"], key_path=values["key_path"] or "~/.ssh/id_ed25519", services=services or ["ssh.service"])
        else:
            self.config_copy.target = None
        self.config_copy.autonomy = self.policy_var.get()
        self.config_copy.language = "zh" if self.language_var.get() == "中文" else "en"
        self.config_copy.normalized()
        self.result = self.config_copy
        if self.on_save:
            try:
                accepted = self.on_save(self.config_copy)
            except Exception as exc:
                messagebox.showerror(self._t("保存失败", "Save failed"), str(exc), parent=self); return
            if accepted is False: return
        messagebox.showinfo(self._t("已保存", "Saved"), self._t("配置已保存。AI 动作权限与动作列表已在当前会话立即生效；连接目标、界面语言和停靠栏高度需重启 SamaSSH 后生效。", "Settings saved. AI action policy and configured actions are active in this session now; target connection, interface language and dock height take effect after restarting SamaSSH."), parent=self)
        self.destroy()
