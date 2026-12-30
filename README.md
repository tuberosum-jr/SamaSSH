# SamaSSH

**A local-first, AI-native operations console — alpha 0.2.1 (semantic-view preview, security hardening).**

`Sama` means “same, together, equal” in several Austronesian languages. SamaSSH is named for **equal access to the same capabilities**: an AI should not be a subordinate user of a human tool, and a human should not exist merely to operate things for an AI. Both are first-class users of the same state, actions and activity record.

SamaSSH is not an “AI-enhanced” SSH client, because that framing starts with a human tool and attaches AI to it. It is **AI-native and AI-friendly**: semantic operations are defined for machines, the graphical interface is built on the same operations, and either side can start them. AI in this README means any external model or assistant; SamaSSH does not provide or depend on a built-in model.

## Design principles

1. **Equal access, different interfaces.** Humans and AI agents are both first-class users. A GUI can serve human interaction; structured APIs and protocols serve agents. Neither gets privileged access to the capability core.
2. **AI-friendly by design, not AI-dependent.** No built-in LLM, provider key or external AI service is required. SamaSSH stays useful as a standalone SSH controller while exposing compact, discoverable operations to external agents.
3. **One capability core, multiple interfaces.** GUI, dock commands, the local JSON CLI and MCP operate on the same state, actions, policy and audit trail. Implement a capability once; do not duplicate operational logic per interface.
4. **Open, predictable, composable capabilities.** Agents should be able to discover what exists, required inputs, applicable permissions and expected response shapes — including structured, retryable failures.
5. **Transparent execution under human-governed permission.** Operations have clear scope, observable results and predictable failure behaviour. This is not a claim that humans are worth more as users. The owner is accountable for resources and grants authority; an AI cannot silently expand its own permission or approve itself.

**Model-agnostic**, **client-agnostic**, **semantics first** and **structured interaction** are consequences of those principles: a model needs `overview.get` rather than memorised Linux syntax, and receives typed data rather than terminal scrollback.

## Why local-first?

“Local-first” describes where the **control plane and trust boundary** live, not where the model runs. SamaSSH runs on the owner's computer; SSH keys, passphrases, policy decisions, approvals, live session state and the audit trail remain there. The target server still runs ordinary `sshd`; a cloud LLM can call the local JSON/MCP interface without receiving the private key.

- **The credential and consent boundary stay with the owner.** A cloud service cannot inspect keys or silently approve an action. Closing the local app or resetting its session revokes the bridge immediately.
- **No mandatory cloud relay, account, subscription or inbound control port.** Local-first keeps the tool usable on a laptop, a home LAN or an air-gapped lab, and makes it independent of any AI vendor's availability.
- **The target stays small.** There is no control-plane daemon to install on a cheap 1 GB VPS. The PC does the UI, history summarisation and agent gateway; the server only runs existing SSH and short-lived read-only probes.
- **AI is optional and interchangeable.** A local GUI remains complete without any model. An external agent may be local or cloud-hosted; switching providers does not require reinstalling the controller.
- **Local data is inspectable and portable.** Configuration and SQLite history belong to the user, can be backed up or deleted, and can be read without a vendor export.
- **This is not a security guarantee by itself.** A hostile process on the local PC could still read local files; use OS account permissions, disk encryption and a trusted device. Local-first also does not stop an agent from sending chosen output to its model provider, so previews and redaction still matter.

Local-first suits small projects and small servers because the hard parts of a control plane — identity, policy, UI, audit and session state — are already local to a single owner. That removes multi-tenant hosting, distributed identity, HA infrastructure and per-seat SaaS costs. It is not the right trade-off for a large team needing central RBAC, shared live sessions and 24/7 server-side automation; that would require a separate team/control-plane design, not a cloud login bolted onto this alpha.

> Status: architecture prototype. Alpha 0.2 adds canonical agent-readable **semantic views**, stable object IDs, a shared dispatcher for GUI controls and AI tools, exact object highlighting, and a long-poll event stream. Alpha 0.2.1 is a security/protocol hardening patch; see [CHANGELOG.md](CHANGELOG.md). Not every widget is generated from a view yet; see “Honest limits”.

## What works in this alpha

### Agent views (new in 0.2)

- `view.describe` lists the semantic views: `overview`, `metrics`, `files`, `actions`, `settings`, `guide`.
- `view.get id=overview` returns stable IDs such as `overview.metric.cpu` and `overview.service.nginx.service`, with values, units, state and freshness. It is the same data the GUI cards/services show; it is not a screenshot or DOM dump.
- Objects carry their own affordances. For example `actions.item.reload-web.actions[0]` is `{command:"action.request", args:{id:"reload-web"}, enabled:true}`. Controls such as `global.refresh`, `sidebar.settings`, `sidebar.language` and `dock.clear` have stable IDs too.
- `view.get id=actions` includes pending approval objects but deliberately does **not** expose Allow/Deny as AI-callable actions. Human governance is not a capability gap for AI.
- `view.get id=settings` exposes the editable local config and field objects. `settings.update` and `language.set` are ordinary commands subject to the same policy.
- `view.get id=metrics` includes the four chart objects plus the top-process objects shown in the Metrics page's compact process strip. `verbose=true` adds decimated points.
- `view.get id=files path=/srv/site` returns directory/file objects with stable path IDs and preview/open affordances, and updates the Files page to the same path.

### Shared execution and visibility (new in 0.2)

- GUI navigation, refresh, connect, settings, language, file open/preview, action request and the dock clear button go through `SamaSSHApp.invoke(name,args,actor)` — the same dispatcher used by `samactl` and MCP. GUI settings save is also `settings.update`.
- `refresh`, `connection.connect`, `settings.open`, `settings.update`, `language.set`, `action.request` and `ui.dock.clear` are in the command catalog with `effect` and `safety` metadata.
- AI-initiated settings/policy/language changes respect `autonomy`: `read_only` refuses, `confirm` opens a GUI approval, `allow` applies immediately. A settings approval is recorded and the GUI highlights the exact settings button. The approval dialog shows a structured diff: every changed target field, full added/modified/deleted action commands and risk, and each field's actual timing. New actions, changed commands, new `read_only` actions, and autonomy becoming `allow` require an explicit high-risk confirmation checkbox.
- AI operations highlight the exact registered object, not the whole page: e.g. an AI action request highlights `actions.item.reload-web`, then shows the same approval dialog as the human action button. `view.get` highlights its view region. Legacy commands highlight the matching region or the dock.
- `events.wait cursor=<n> timeout_ms=<ms> limit=<n>` long-polls the shared event stream without blocking the GUI thread. A human or AI action wakes a waiting client. When `limit` truncates a backlog, `cursor` points at the last delivered event and `has_more` is true; `changes.since` pages forward the same way. Events include `target_id`, `view` and `revision` when applicable.
- `system.describe` includes command `effect` and legacy markers. The MCP adapter builds an exact whitelist of `effect=read` commands from `read_only_commands`; `tools/call` rejects anything outside that whitelist before it reaches the bridge.

- A desktop GUI with a **resizable bottom activity/command dock spanning the full window below both the sidebar and the workspace** (drag the sash). The dock height is remembered.
- **English / 中文 are separate UI modes (not side-by-side bilingual labels).** Set `"language": "en"` or `"zh"` in the config, use `--lang en|zh` for a single launch, or click the sidebar language button. The button saves the setting and asks for a restart to apply it. Some runtime/status strings in English mode are still Chinese; see limits.
- When an external AI runs a read or action, the relevant GUI area (overview / metrics / files / actions, or the dock for activity queries) switches into view and is outlined with a yellow frame for the human. The human can see where the AI is looking or acting without reading a separate log first.
- Human typed high-level commands in the dock: `help`, `overview.get`, `metrics.summary range=1h`, `processes.top by=memory limit=5`, `activity.list`.
- A local authenticated JSON bridge (`127.0.0.1` + per-session random token) used by a separate CLI process. External tools do not need keyboard/mouse/screenshot control.
- `samactl.py --json ...`: compact machine-readable commands for agents that can run a shell.
- `samactl_mcp.py`: experimental MCP stdio adapter exposing only read-only commands (including `view.*` and `events.wait`) with typed input schemas. Both `tools/list` and `tools/call` enforce the same allowlist.
- Configured actions from the local target profile, shared by GUI buttons and `action.request`. In `confirm` mode a request becomes a GUI approval; denial supports clickable reasons plus free text, which is logged and visible to agents via `activity.list` / `changes.since`.
- Live system overview, per-process sampling, local 1-hour charts, and read-only remote SFTP file preview.
- Human GUI actions appear in the activity timeline; machine calls also appear there. This is the beginning of the shared event model.

## Quick start (demo)

Run `SamaSSH.exe --demo`, or from source:

```powershell
python main.py --demo
```

The demo never connects anywhere. In the bottom dock try:

```text
help
metrics.summary range=1h
processes.top by=memory limit=5
actions.list
action.request id=reload-web
```

With the demo window open, from another terminal:

```powershell
python samactl.py --json system.describe
python samactl.py --json overview.get
python samactl.py --json metrics.summary range=1h
python samactl.py --json processes.top by=memory limit=5
python samactl.py --json actions.list
python samactl.py --json action.request id=reload-web
python samactl.py --json changes.since cursor=0
```

`action.request` returns `pending_approval` immediately. A GUI confirmation appears; approve/deny and query `changes.since` for the result. Deny reasons can be chosen with the quick buttons and edited or replaced in the free-text field.

## Configure a real target

Open **Target settings** in the sidebar. The graphical dialog edits the target name, host, port, username, SSH key path, monitored systemd services, configured actions (add/edit/delete), AI action policy and UI language, then writes the JSON config for you. **AI action policy and the configured action list take effect immediately in the current session** after saving/approval; target connection settings, interface language and dock height take effect after restarting SamaSSH. **Open config folder** opens Explorer with the config file selected (and **Copy path** is the fallback); a starter config is created if none exists yet.

You can still edit the file directly, or run `python samactl.py init` / use `examples/config.example.json`:

`%APPDATA%\SamaSSH\config.json` (`~/AppData/Roaming/...` on Windows; `SAMASSH_HOME` overrides)

```json
{
  "target": {"name": "Example", "host": "203.0.113.10", "port": 22,
             "username": "deploy", "key_path": "~/.ssh/id_ed25519",
             "services": ["ssh.service", "nginx.service"]},
  "actions": [{"id": "reload-web", "title": "Reload web", "description": "Reload configured web service",
               "command": "systemctl reload nginx.service", "risk": "confirm"}],
  "autonomy": "confirm",
  "dock_height": 190
}
```

`autonomy`: `read_only` refuses non-read-only actions, `confirm` asks in GUI, `allow` executes configured actions without a prompt (deliberate unsafe mode for a session; treat the config as root authority). Changing `autonomy` or `actions` takes effect immediately in the running session; language, target connection settings and dock height require restart. In `allow`, later AI `settings.update` requests apply without a prompt, so approve that mode only for a fully trusted agent/session. The SSH host key must already be in `~/.ssh/known_hosts`; passphrases are requested in memory and never stored or logged. The alpha has no password authentication.

## Architecture

```text
                  headless samassh.core.SamaSSHCore
          compact state / command results / ActivityLog
               /                                   \
    Tk GUI (human first-class)             LocalBridge (127.0.0.1 + token)
    tabs, charts, files, actions            ├─ samactl.py --json (stdin/stdout)
    bottom activity + command dock           └─ samactl_mcp.py (MCP stdio adapter)
                           \                         /
                        SSHBackend → generic Linux over OpenSSH (Paramiko)
```

The command definitions live in `samassh/core.py`; the semantic projections live in `samassh/views.py`. The GUI and machine clients share state, IDs and the `invoke` dispatcher. Reads are compact by default; `verbose=true` adds selected timeseries points. The core has no `tkinter` import and can be tested or reused headlessly.

### Semantic views in practice

```powershell
samactl --json view.describe
samactl --json view.get id=overview
samactl --json view.get id=metrics range=1h
samactl --json view.get id=files path=/srv/site
samactl --json view.get id=actions
samactl --json action.request id=reload-web
samactl --json events.wait cursor=42 timeout_ms=5000
```

A view result has a `view` envelope (`id`, localized title, global `revision`), a `context` (params, connection, age fields), `regions`, `objects` and `controls`. Each object has a stable `id`, a `type`, semantic fields and `actions`; each affordance has `command`, `args`, `enabled` and a `reason` when disabled. The GUI registers the same IDs to highlight the exact object.

```json
{"id":"actions.item.reload-web","type":"action","label":"Reload web server","state":"available",
 "actions":[{"id":"actions.item.reload-web.request","command":"action.request","args":{"id":"reload-web"},"enabled":true}]}
```

`view.get` is not "the human's current tab": AI can request any view independently. If `present` is true (default), the GUI follows to that view and highlights its region. With `present=false`, the call is data-only: it does not switch pages, replace the visible Files table, or add a highlight. `files.list` with `present=false` follows the same rule. Human current scroll position, hover state and modal pixel layout are intentionally not part of the semantic model. Human-only approval buttons remain human-only.

## Honest limits of this alpha

- Not a finished product. It is a clean, generic starting point: no deployment recipes, rollback history, terminal tab, persistent server-side collector, or Windows-desktop automation yet.
- `confirm` and `allow` apply to configured **actions, settings updates and language changes**. Refreshing, connecting and opening the settings dialog are classified as safe; reading views/files is read-only. Arbitrary root terminal is still not exposed to machine clients.
- Denial reasons currently: quick chips edit the text box (they do not send immediately); the exact text is recorded in the audit event. A structured machine-readable reason code list is a next step.
- The local bridge reuses the already-unlocked GUI session. If the GUI is closed, `samactl` returns `bridge_unavailable`. This avoids storing the SSH passphrase. `bridge.json` holds a bearer token for the lifetime of the process (ACL/user-private app data, localhost only).
- MCP adapter is experimental and only covers `effect=read` commands; `tools/call` now enforces that whitelist instead of trusting a hidden `tools/list`. Its stdout is UTF-8. Tool list/schema and stdio handshake were tested locally, not against every MCP client.
- GUI is still Tk. This alpha intentionally isolates the core so a TypeScript/WebView front-end can replace or sit beside it later without changing machine clients.
- **Semantic views are a first slice, not total GUI/world parity.** The GUI still hand-builds its widgets and formats some values itself; it is not generated from the view payload yet. View-backed pages and IDs are covered for overview/metrics/files/actions/settings/guide, but settings-editor subdialogs and dialog-level buttons like Add/Edit/Delete action are not separate machine affordances yet (the whole settings object is editable with `settings.update`). A handful of older widget states and modal contents (passphrase input, approval note) remain human-only.
- English mode still has some Chinese runtime/status text left; language is a setting and the two modes are not intentionally mixed side by side, but full string coverage is unfinished. Event long-poll covers activity/operation events; it does not push every 2-second metric sample individually.
- Before a stable release: add a proper license/notice audit, CI matrices, signed builds, config validation, upgrade migration, redaction rules and an independent security review. Do not commit `%APPDATA%` data, private keys or real host information.
- On Windows, `bridge.json` is protected with `chmod`-style calls that do not set an ACL. The default per-user `%APPDATA%` location is the intended protection; if `SAMASSH_HOME` points to a directory inheriting access for other local users, those users may be able to read the bridge token. Harden the ACL or choose a private directory.

## Development / packaged layout

Source at this folder:

```text
samassh/        core, bridge, SSH adapter, demo backend, UI
main.py          desktop application (--demo)
samactl.py          console CLI (JSON)
samactl_mcp.py      minimal MCP stdio adapter
tests/           tests
```

The windowed EXE is built with PyInstaller in **onedir** mode (no runtime extraction to temp). The console `samactl.exe` is a separate small console executable next to it. The portable archive contains both.

## License

MIT for this prototype. Before redistribution audit third-party dependency licenses (Paramiko, cryptography, nacl, PyInstaller).

---

# SamaSSH（中文说明）

**本地优先、为 AI 而生的操作台 — Alpha 0.2.1（语义视图预览版，安全加固）。**

“Sama”在多种南岛语言中有“相同、一起、平等”之意。SamaSSH 的名字强调**平等访问同一组能力**：AI 不应只是人类工具的附属用户，人也不应只是替 AI 操作的人员。两者是同一份状态、同一组动作、同一条活动记录的平等使用者。

这不是“给人类 SSH 工具附加 AI”的 AI-enhanced 产品，而是 AI-native、AI-friendly：核心能力按机器可理解的方式定义，图形界面也建立在这些语义操作之上，人和 AI 都能发起。

## 设计原则

1. **平等访问，不同接口。** 人和 AI 都是第一等使用者。GUI 服务人的交互，结构化 API 与协议服务 Agent；两者都不应比对方更容易获得核心能力。
2. **AI-friendly by design，不是 AI-dependent。** 不内置 LLM、API Key 或外部 AI 服务。即使没有模型，SamaSSH 仍然可以独立做 SSH 控制台；同时对能调用工具的外部 Agent 暴露可发现、低 token 的语义操作。
3. **一个能力核心，多种界面。** GUI、底部命令台、本机 JSON CLI、MCP 共享状态、动作、权限与审计记录。能力只实现一次，不为每个界面复制一套操作逻辑。
4. **开放、可预测、可组合。** Agent 能先发现有哪些操作、需要什么输入、适用什么权限、返回什么结构；失败也要有稳定错误码和是否可重试。
5. **透明执行，权限由人治理。** 操作有明确范围、可观察结果与可预测失败。这不意味着“人类作为用户更高等”：资源所有者和责任承担者负责授权，AI 不能悄悄扩大自己的权限或替自己批准。

**模型无关、客户端无关、语义优先、结构化交互** 都是上述原则的直接结果：模型调用 `overview.get` 这类稳定语义操作，拿到有单位的结构化数据，而不是靠背大量 Linux 命令或读取终端滚屏。

## 为什么强调本地优先？

“本地优先”说的是**控制面和信任边界在哪里**，不是说模型必须在本地运行。SamaSSH 运行在所有者自己的电脑上：SSH 密钥、口令、策略决定、审批、实时会话状态与审计记录都留在这里。目标服务器仍只需要普通 `sshd`；云端 LLM 可以调用本机 JSON/MCP 接口，却不需要拿到私钥。

- **凭证和同意边界属于所有者。** 云服务无法偷看密钥或悄悄批准动作；关闭本机应用或重置会话，桥接入口就立刻消失。
- **不强制云中转、账号、订阅或入站控制端口。** 笔记本电脑、家庭局域网、断网的实验室都能用；工具不依赖任何 AI 厂商是否在线。
- **目标服务器保持轻量。** 不需要给 $5 的 1 GB VPS 安装控制面守护进程；界面、历史摘要、Agent 网关都在 PC 上，服务器只保留原本的 SSH 和短时只读探针。
- **AI 是可选且可替换的。** 没有模型时本地 GUI 仍是完整工具；外部 Agent 可以在本机也可以在云端，换模型/换供应商不需要换控制台。
- **数据可检查、可迁移。** 配置和 SQLite 历史属于用户，可以备份或删除，不需要向厂商申请导出。
- **本地优先本身不保证安全。** 本机上的恶意程序仍可能读取文件，需要操作系统账户权限、磁盘加密和可信设备；即使密钥不离开本机，Agent 仍可能把选中的结果发给模型供应商，所以预览和敏感信息脱敏仍然重要。

它适合小项目、小服务器的原因很直接：**身份、策略、界面、审计、会话状态本来就集中在一个所有者手里**。因此不需要多租户云平台、分布式身份、高可用集群和按席位收费的 SaaS；一个所有者、少量 VPS、少量并发操作正是最轻的边界。反过来，如果是一个大团队需要中心 RBAC、共享实时会话、7×24 的服务器端自动化，本地单用户模型并不够，那需要另行设计团队控制面，而不是给这个 alpha 加一个云登录。

## 本 Alpha 的功能

### 语义视图（0.2 新增）

- `view.describe` 列出视图：`overview`、`metrics`、`files`、`actions`、`settings`、`guide`。
- `view.get id=overview` 返回 `overview.metric.cpu`、`overview.service.nginx.service` 这类稳定对象 ID，以及值、单位、状态、数据年龄；它对应 GUI 卡片/服务的数据，不是截图或控件树。
- 每个对象带自己的可执行 affordance；例如 `actions.item.reload-web` 的动作是 `action.request(id=reload-web)`。`global.refresh`、`sidebar.settings`、`sidebar.language`、`dock.clear` 等按钮也有稳定 ID。
- `view.get id=settings` 暴露可编辑配置和字段对象；`settings.update`、`language.set` 与动作走同一权限策略。`confirm` 时 AI 的设置变更也会在 GUI 弹出批准窗口；`read_only` 拒绝；`allow` 直接应用。批准/拒绝按钮不会暴露给 AI。批准窗显示结构化 diff：目标每个变更字段、新增/修改/删除动作的完整命令与 risk、各字段生效时机；新增动作、改命令、新增 `read_only` 动作、自主权限变为 `allow` 时须额外勾选高风险确认。
- `view.get id=actions` 的 `approvals` 列出待批准请求，但不给 AI “允许/拒绝”的动作——治理权仍属于人。
- `view.get id=files path=/srv/site` 返回文件/目录对象与预览/打开 affordance，并把 Files 页面更新到同一路径。
- `view.get id=metrics` 包含四个图表对象，以及 Metrics 页面底部显示的进程 Top 对象；`verbose=true` 才附带抽样的 points。
- GUI 的导航、刷新、连接、设置、语言、文件打开/预览、动作请求、清空 dock 现在都走 `SamaSSHApp.invoke(name,args,actor)`，与 `samactl`/MCP 是同一 dispatcher。GUI 设置保存也走 `settings.update`。
- AI 操作会按语义对象 ID 给具体控件加黄框：动作请求高亮对应 `actions.item.<id>`，设置更新高亮设置按钮，view.get 高亮对应 view 区域。旧命令尽量映射到对应区域/活动台。
- `events.wait cursor=<n> timeout_ms=<ms> limit=<n>` 在 HTTP 线程长轮询共享事件流，不阻塞 GUI；人的操作也会唤醒等待的 AI。`limit` 截断积压时，`cursor` 是本次实际交付的最后一条事件，并返回 `has_more`；`changes.since` 同样向前分页，不漏事件。事件带 `target_id`、`view`、`revision`（适用时）。MCP 从 `read_only_commands` 构建精确白名单，`tools/list` 与 `tools/call` 都强制校验 `effect=read`。

- 深灰三色 GUI；**底部可拖动调节高度的「活动与命令」面板横跨整个窗口**，位于侧栏和主工作区下方；高度会保存。
- **中文和英文是两种独立界面语言（不是并排显示）。** 可在配置里设置 `"language": "en"` 或 `"zh"`，启动时加 `--lang en|zh`，或点侧栏的语言按钮。按钮会保存设置并提示重启后生效。英文模式仍有少量运行时/状态文本是中文，见限制。
- 当外部 AI 执行读取或动作时，GUI 自动切到对应页面，并给对应区域加**黄色边框**提示；查询活动记录时高亮底部活动台。人和 AI 的操作同时出现在时间线。
- 本地 `127.0.0.1` + 随机令牌的 JSON 桥接，复用已解锁的 GUI SSH 会话；`samactl.exe --json ...` 给能运行命令的 Agent 使用。
- `samactl_mcp.py` 是实验性的 MCP stdio 适配器，只暴露只读命令；`tools/call` 会用精确白名单拒绝写/UI 工具，不会交给本机桥执行。
- 配置驱动的通用 Linux/OpenSSH 目标与动作，不含任何个人主机、路径或产品名。动作有 `read_only / confirm / allow` 权限策略；`confirm` 模式由 GUI 显示待批准命令，拒绝可点原因并自由输入，结果可供 AI 查询。
- 概览、每 2 秒采样、本地历史与 1 小时折线图、只读 SFTP 文件预览。
- 数据目录：优先 `%APPDATA%\SamaSSH`；若不可写，自动退回到程序旁边的 `data`、用户目录或系统临时目录，不会在启动时崩溃。

## 演示与配置

运行 `SamaSSH.exe --demo`，或源码 `python main.py --demo`。演示不连接真实服务器。底部可输入 `help`、`metrics.summary range=1h`、`actions.list`、`action.request id=reload-web`。

外部终端示例：

```powershell
samactl.exe --json system.describe
samactl.exe --json overview.get
samactl.exe --json metrics.summary range=1h
samactl.exe --json action.request id=reload-web
samactl.exe --json changes.since cursor=0
```

真实目标可以在侧栏 **目标设置** 的图形窗口里编辑：名称、主机、端口、用户名、SSH 密钥路径、监控的 systemd 服务、动作（添加/编辑/删除）、AI 动作权限和界面语言，保存时会自动写入 `%APPDATA%\SamaSSH\config.json`（或回退的数据目录）。**AI 动作权限与已配置动作在保存或批准后立即在当前会话生效**；连接目标、界面语言和停靠栏高度需重启 SamaSSH。`allow` 下后续 AI `settings.update` 直接生效，只应对完全信任的 Agent/会话启用。**打开配置文件夹** 会在资源管理器中选中配置文件，失败时可点 **复制路径**；若还没有配置会先生成可编辑的示例。仍可直接编辑 JSON 或运行 `python samactl.py init`。SSH 主机密钥必须已存在于 `~/.ssh/known_hosts`，口令仅在内存中询问，不保存。

## Alpha 限制

这是架构原型，不是完成品：尚无部署/回滚、终端页、远端常驻历史采集器或 Windows 桌面自动化；任意 root 终端默认不开放给机器接口；拒绝原因目前写在审计事件文本里，尚未拆成稳定的原因代码。`confirm/allow` 现已覆盖配置动作、设置写入和语言修改；刷新、连接、打开设置对话框属于安全操作。MCP 的 stdio 握手、工具类型和 `tools/call` 只读白名单已本地测试，但尚未逐一验证所有 MCP 客户端。完整变更见 [CHANGELOG.md](CHANGELOG.md)。

**语义视图仍是第一版，不是完整 GUI/世界镜像。** GUI 仍手写控件并自行格式化一部分数值，还不是从 view 自动生成；设置子弹窗的“添加/编辑/删除动作”等按钮没有逐个成为独立机器 affordance（但整个设置对象可通过 `settings.update` 修改）；密码短语输入和审批备注等属于人机治理交互，不提供给 AI；英文模式仍有少量运行时中文文本；`events.wait` 长轮询覆盖操作事件，不会为每个 2 秒采样点单独推事件。正式稳定版前还需要 CI、签名、依赖许可证审计和独立安全审查。Windows 上 `bridge.json` 的 chmod 不会设置 ACL；默认用户私有 `%APPDATA%` 是预期保护，若 `SAMASSH_HOME` 指向其他本地用户可继承读取的目录，桥接令牌可能暴露。许可证为 MIT（第三方依赖需另行核对声明）。
