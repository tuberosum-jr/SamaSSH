"""Small dependency-free UI translations. Language is a setting, never mixed in one view."""
import tkinter as tk

ZH = "zh"
EN = "en"

EN_TEXT = {
    "SSH 密钥口令": "SSH key passphrase", "输入 SSH 密钥口令": "Enter SSH key passphrase",
    "口令只用于本次连接，不写入磁盘。": "Used only for this connection; never written to disk.",
    "取消": "Cancel", "连接": "Connect", "批准操作": "Approve action", "请求者：": "Requester:",
    "动作 ID：": "Action ID:", "将在目标上执行：": "Will run on target:",
    "拒绝原因（可点选，也可自己输入）：": "Denial reason (pick one or type your own):",
    "允许一次": "Allow once", "拒绝": "Deny", "未配置目标": "No target configured", "就绪": "Ready",
    "○ 未连接": "○ Disconnected", "概览": "Overview", "监控": "Metrics", "文件": "Files", "操作": "Actions",
    "接口说明": "Integration guide", "连接 / 重试": "Connect / Retry", "目标设置": "Target settings",
    "AI 与 GUI 共享操作和活动记录": "Shared operations & activity for humans and AI", "刷新": "Refresh",
    "内存": "Memory", "磁盘": "Disk", "运行时间": "Uptime", "等待采样": "Waiting for sample",
    "服务状态": "Services", "最近 1 小时 · 每约 2 秒采样": "Last hour · sampling about every 2 seconds",
    "本机 0 条": "Local samples: 0", "CPU 使用率": "CPU usage", "内存使用率": "Memory usage",
    "磁盘读写": "Disk I/O", "网络吞吐": "Network", "使用率": "Usage", "写入": "Write", "读取": "Read",
    "发送": "Send", "接收": "Receive", "打开": "Open", "上一级": "Up", "名称": "Name", "大小": "Size",
    "只读预览。双击目录进入，双击文本文件查看（最多 258 KB）。": "Read-only preview. Double-click folders to enter and text files to view (up to 258 KB).",
    "配置中声明的操作会同时出现在 GUI 和机器接口中。": "Actions declared in the config are shared by the GUI and machine clients.",
    "活动与命令": "Activity & commands", "  · 拖动分隔条调高度 · AI 与你的操作共用这条时间线": "  · Drag sash to resize · one timeline for you and AI",
    "清空视图": "Clear view", "发送": "Send",
    "同一份状态与事件，供人和外部 AI 共同使用。": "One shared state and event history for humans and external AIs.",
    "历史与实时资源曲线；也保存为本机 SQLite，供 AI 读取摘要。": "Live and historical resource curves, also summarised from local SQLite for AIs.",
    "只读的远程 SFTP 文件浏览；所有路径都在目标服务器上。": "Read-only SFTP browser. All paths are on the target.",
    "同一套动作定义；GUI 按钮和外部 AI 的 action.request 都走人工确认。": "One action definition; GUI and AI action.request follow the same policy.",
    "给外部 LLM 的稳定、节省 token 的本地接口。": "A stable, token-efficient local interface for external LLMs.",
    "范围太大": "Scope too broad", "方法不对": "Wrong approach", "路径不对": "Wrong path", "风险太高": "Too risky", "现在不方便": "Not now",
    "请求执行": "Request", "配置里还没有 actions。请在 config.json 的 actions 中声明。": "No actions configured yet. Add them to config.json.",
    "目标设置": "Target settings", "打开配置文件夹": "Open config folder", "关闭": "Close",
    "SamaSSH alpha 使用配置文件": "SamaSSH alpha uses a configuration file",
    "取消": "Cancel", "连接": "Connect",
}


def tr(text: str, language: str) -> str:
    return EN_TEXT.get(text, text) if language == EN else text


def localize_tree(widget, language: str) -> None:
    """Translate static widget text after construction; dynamic labels use tr()."""
    if language != EN:
        return
    try:
        value = str(widget.cget("text"))
        stripped = value.strip()
        if stripped in EN_TEXT:
            prefix = value[:len(value) - len(value.lstrip())]
            widget.configure(text=prefix + EN_TEXT[stripped])
    except (tk.TclError, AttributeError, TypeError):
        pass
    for child in widget.winfo_children():
        localize_tree(child, language)
