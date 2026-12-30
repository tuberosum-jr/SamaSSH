"""Structured, human-readable diffs for settings.update approvals."""
from __future__ import annotations

from dataclasses import asdict

from .config import AppConfig

TARGET_FIELDS = ("name", "host", "port", "username", "key_path", "services")
ACTION_FIELDS = ("title", "description", "command", "risk")


def build_settings_diff(old: AppConfig, new: AppConfig) -> dict:
    """Describe every effective difference between two normalized configs.

    This is intentionally independent of Tk so both the approval dialog and the
    audit trail use exactly the same facts.
    """
    before, after = asdict(old), asdict(new)
    diff = {
        "target": [],
        "autonomy": None,
        "language": None,
        "dock_height": None,
        "actions": {"added": [], "modified": [], "deleted": []},
        "immediate_fields": [],
        "restart_fields": [],
        "high_risk_reasons": [],
    }

    old_target, new_target = before.get("target"), after.get("target")
    if old_target != new_target:
        if old_target is None:
            diff["target"] = [{"field": f, "old": None, "new": new_target[f]} for f in TARGET_FIELDS]
        elif new_target is None:
            diff["target"] = [{"field": f, "old": old_target[f], "new": None} for f in TARGET_FIELDS]
        else:
            diff["target"] = [
                {"field": f, "old": old_target[f], "new": new_target[f]}
                for f in TARGET_FIELDS if old_target.get(f) != new_target.get(f)
            ]
        diff["restart_fields"].append("target")

    if old.autonomy != new.autonomy:
        diff["autonomy"] = {"old": old.autonomy, "new": new.autonomy, "effect": "immediate"}
        diff["immediate_fields"].append("autonomy")
    if old.language != new.language:
        diff["language"] = {"old": old.language, "new": new.language, "effect": "restart"}
        diff["restart_fields"].append("language")
    if old.dock_height != new.dock_height:
        diff["dock_height"] = {"old": old.dock_height, "new": new.dock_height, "effect": "restart"}
        diff["restart_fields"].append("dock_height")

    old_actions = {a["id"]: a for a in before["actions"]}
    new_actions = {a["id"]: a for a in after["actions"]}
    for action_id, action in new_actions.items():
        if action_id not in old_actions:
            diff["actions"]["added"].append(action)
    for action_id, action in old_actions.items():
        if action_id not in new_actions:
            diff["actions"]["deleted"].append(action)
    for action_id in old_actions.keys() & new_actions.keys():
        old_action, new_action = old_actions[action_id], new_actions[action_id]
        fields = [
            {"field": field, "old": old_action.get(field), "new": new_action.get(field)}
            for field in ACTION_FIELDS if old_action.get(field) != new_action.get(field)
        ]
        if fields:
            diff["actions"]["modified"].append({"id": action_id, "fields": fields})
    actions_changed = any(diff["actions"].values())
    if actions_changed:
        diff["immediate_fields"].append("actions")

    reasons = diff["high_risk_reasons"]
    if diff["actions"]["added"]:
        reasons.append("action_added")
    if any(
        change["field"] == "command"
        for action in diff["actions"]["modified"] for change in action["fields"]
    ):
        reasons.append("action_command_changed")
    now_read_only = any(a.get("risk") == "read_only" for a in diff["actions"]["added"]) or any(
        change["field"] == "risk" and change["new"] == "read_only"
        for action in diff["actions"]["modified"] for change in action["fields"]
    )
    if now_read_only:
        reasons.append("action_now_read_only")
    if diff["autonomy"] and diff["autonomy"]["new"] == "allow":
        reasons.append("autonomy_allow")

    diff["has_changes"] = bool(
        diff["target"] or diff["autonomy"] or diff["language"] or diff["dock_height"] or actions_changed
    )
    diff["restart_required"] = bool(diff["restart_fields"])
    return diff


def settings_diff_summary(diff: dict) -> str:
    """Compact English audit summary (not a replacement for the full dialog)."""
    parts = []
    if diff["autonomy"]:
        parts.append(f"autonomy {diff['autonomy']['old']}→{diff['autonomy']['new']} (immediate)")
    if diff["target"]:
        parts.append("target: " + ", ".join(c["field"] for c in diff["target"]))
    if diff["language"]:
        parts.append(f"language {diff['language']['old']}→{diff['language']['new']} (restart)")
    if diff["dock_height"]:
        parts.append(f"dock_height {diff['dock_height']['old']}→{diff['dock_height']['new']} (restart)")
    actions = diff["actions"]
    if any(actions.values()):
        parts.append(
            f"actions +{len(actions['added'])} ~{len(actions['modified'])} −{len(actions['deleted'])} (immediate)"
        )
    return "; ".join(parts) if parts else "no effective changes"


def _value(value) -> str:
    if value is None:
        return "(none)"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) if value else "(empty)"
    return str(value)


def format_settings_diff(diff: dict, language: str = "zh") -> str:
    """Render all security-relevant facts for the approval dialog (full commands)."""
    en = language == "en"
    lines = []

    def add(text: str = ""):
        lines.append(text)

    if not diff["has_changes"]:
        return "No effective settings changes." if en else "没有实际设置变更。"

    if diff["high_risk_reasons"]:
        add("HIGH-RISK CHANGES — review the full commands below and confirm explicitly." if en else "高风险变更：请核对下方完整命令，并明确勾选确认。")
        if "action_added" in diff["high_risk_reasons"]:
            add("  • A new action will be available to AI immediately." if en else "  • 将新增可由 AI 发起的动作，保存后当前会话立即可用。")
        if "action_command_changed" in diff["high_risk_reasons"]:
            add("  • An action command will change immediately." if en else "  • 现有动作的命令将被修改，保存后当前会话立即可用。")
        if "action_now_read_only" in diff["high_risk_reasons"]:
            add("  • A read_only action can run without per-request approval." if en else "  • read_only 动作可在 confirm 模式下自动执行，无需逐次批准。")
        if "autonomy_allow" in diff["high_risk_reasons"]:
            add("  • AI autonomy becomes allow: future action requests run without approval." if en else "  • AI 自主权限变为 allow：之后 AI 的 action.request 将无需弹窗即可执行。")
        add()

    add("Changes that take effect immediately in this session:" if en else "保存后当前会话立即生效：")
    if diff["autonomy"]:
        old, new = diff["autonomy"]["old"], diff["autonomy"]["new"]
        consequences = {
            "allow": "AI may run configured actions and settings changes without a GUI approval." if en else "AI 可直接执行已配置动作，且 settings.update 不再弹窗批准。",
            "confirm": "AI action requests and settings changes will wait for GUI approval." if en else "AI 的动作请求与设置更改将逐次等待 GUI 批准。",
            "read_only": "Non-read-only actions and config writes from AI will be refused." if en else "AI 发起的非只读动作与配置写入将被拒绝。",
        }
        add(f"  autonomy: {old} → {new}" if en else f"  自主权限：{old} → {new}")
        add(f"    {consequences.get(new, new)}")
    if diff["actions"]["added"] or diff["actions"]["modified"] or diff["actions"]["deleted"]:
        add("  configured actions are rewritten immediately:" if en else "  已配置动作会立即整体更新：")
        for action in diff["actions"]["added"]:
            add(f"  新增动作 [{action['id']}] {action.get('title', '')} · risk={action.get('risk', '')}" if not en else f"  ADDED action [{action['id']}] {action.get('title', '')} · risk={action.get('risk', '')}")
            add(f"      命令（将被执行）：{action.get('command', '')}" if not en else f"      command (will be executed): {action.get('command', '')}")
            if action.get("description"):
                add(f"      说明：{action['description']}" if not en else f"      description: {action['description']}")
        for action in diff["actions"]["modified"]:
            add(f"  修改动作 [{action['id']}]：" if not en else f"  MODIFIED action [{action['id']}]:")
            for change in action["fields"]:
                field, old, new = change["field"], change["old"], change["new"]
                label = {"title": "名称", "description": "说明", "command": "命令", "risk": "风险"}.get(field, field) if not en else field
                add(f"      {label}（旧 → 新）：" if not en else f"      {label} (old → new):")
                add(f"        旧：{_value(old)}" if not en else f"        old: {_value(old)}")
                add(f"        新：{_value(new)}" if not en else f"        new: {_value(new)}")
        for action in diff["actions"]["deleted"]:
            add(f"  删除动作 [{action['id']}] {action.get('title', '')} · risk={action.get('risk', '')}" if not en else f"  DELETED action [{action['id']}] {action.get('title', '')} · risk={action.get('risk', '')}")
            add(f"      原命令：{action.get('command', '')}" if not en else f"      old command: {action.get('command', '')}")
    if not any(k in diff["immediate_fields"] for k in ("autonomy", "actions")):
        add("  (none)" if en else "  （无）")

    add()
    add("Changes that apply after restarting SamaSSH:" if en else "保存后需重启 SamaSSH 才生效：")
    if diff["language"]:
        add(f"  界面语言：{diff['language']['old']} → {diff['language']['new']}" if not en else f"  interface language: {diff['language']['old']} → {diff['language']['new']}")
    if diff["dock_height"]:
        add(f"  底部停靠栏高度：{diff['dock_height']['old']} → {diff['dock_height']['new']}" if not en else f"  dock height: {diff['dock_height']['old']} → {diff['dock_height']['new']}")
    if diff["target"]:
        add("  目标服务器：" if not en else "  target server:")
        for change in diff["target"]:
            add(f"    {change['field']}：{_value(change['old'])} → {_value(change['new'])}")
    if not diff["restart_fields"]:
        add("  (none)" if en else "  （无）")
    return "\n".join(lines)
