# Changelog

All notable changes to SamaSSH are recorded here. This project uses alpha version numbers; machine-readable package versions use PEP 440 form (for example `0.2.1a1` for the `v0.2.1-alpha` tag).

## [0.2.1-alpha] — 2026-12-30

Security and protocol hardening release, based on the independent alpha 0.2.0 tryout report. The fixes below were verified against an isolated `--demo` session; no real SSH target was used.

### Security

- **MCP read-only boundary is now enforced at `tools/call`, not only hidden from `tools/list`.** The adapter builds an exact tool-name → command map from the bridge's `read_only_commands` plus `effect == "read"`; hidden write/UI commands and unknown names are rejected before any bridge call. Removed the untrusted `_`→`.` command-name reconstruction path.
- **`settings.update` approvals now show the complete structured diff instead of a three-field summary.** The read-only, scrollable dialog includes every changed target field (old → new), autonomy/language/dock-height changes with their real effect, and all added/modified/deleted action IDs, full commands, descriptions and risk levels. High-risk changes (new actions, changed commands, new `read_only` actions, or autonomy becoming `allow`) are highlighted and require an explicit secondary confirmation checkbox before “Allow once” is enabled.
- The full diff shown in the approval dialog is also retained in the settings audit event detail; pending, granted, denied and applied events identify the actual source command (`settings.update` or `language.set`).

### Fixed

- **Corrected effect timing and wording for settings.** In this alpha, changes to `autonomy` and the configured action list take effect immediately in the running session after save/approval; interface language, target connection settings and dock height require a restart. Approval dialogs, Settings hints, result metadata, audit summaries and status messages now say exactly that, instead of claiming every change needs a restart.
- **AI/CLI `files.read` after a directory listing no longer fails with `internal_error`.** Replaced the invalid `Treeview.tag_add` call with a valid `tag_configure` + item tag highlight; highlight state is cleared correctly. The read is audited as `ok` only after the visible Files view/dock update succeeds.
- **`events.wait` no longer drops events when `limit` is smaller than the backlog.** The returned cursor is now the last actually delivered event ID, with `has_more`; an empty wait keeps the caller's cursor. `changes.since` now pages forward from the supplied cursor instead of returning the newest tail with a global cursor. `limit` outside 1–200 is rejected as `invalid_argument`.
- **`files.read` missing files now return structured `backend_error` with a hint**, matching `view.get id=files`, rather than leaking a generic `internal_error`.
- `view.get` and `files.list` with `present=false` return data without switching the human's page, replacing the visible Files table, or adding an AI highlight.
- `files.list` now updates the default path used by later `view.get id=files` requests, including paths entered by a human.
- File preview truncation now follows the requested `max_bytes` (default and cap 264000 bytes, ~258 KiB), reports `truncated` accurately, and handles a UTF-8 character split at the cutoff. SSH preview reads at most the requested limit instead of rejecting files outright.
- Windows CLI and MCP stdio now emit UTF-8 regardless of the legacy code-page locale (`samactl --json` redirected output included).
- Clearing the dock from the GUI no longer immediately prints its own clear event back into the cleared view (the event remains in the audit timeline).

### Tests

- Added regression coverage for the MCP `tools/call` whitelist across every non-read command, settings-diff rendering and high-risk flags, `events.wait`/`changes.since` pagination, structured file errors, truncation, and semantic files-path updates.
- Verified the fixes in an isolated Tk demo app: full approval dialog with explicit risk confirmation, deny leaves config unchanged, allow persists only after confirmation, Treeview highlight, `present=false`, dock clear and UTF-8 subprocess output.

### Known limitations not changed in this release

- English mode still contains some Chinese runtime/status strings (existing known limitation in README).
- Windows ACL hardening for `bridge.json` when `SAMASSH_HOME` points at an inherited shared directory is documented as a caveat, not fixed here; default `%APPDATA%` exposure was not established.
- Real SSH targets, third-party MCP clients, and stable-release packaging items (CI matrices, signed builds, license/dependency audit, independent security review) remain outside alpha verification.

## [0.2.0-alpha] — 2026-12-29

- First alpha preview: local-first Tk operations console with SSH and demo backends, shared GUI/CLI/MCP dispatcher, read-only MCP tool list, semantic views (`overview`, `metrics`, `files`, `actions`, `settings`, `guide`), stable object IDs, exact GUI highlights, event long-poll, and graphical target/policy/action settings.

