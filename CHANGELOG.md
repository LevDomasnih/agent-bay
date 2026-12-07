# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [SemVer](https://semver.org/).

## [Unreleased]

To be released as 0.3.0. agent-ops is now **agent-bay** (PyPI `agent-bay`; `agentops` on PyPI is an
unrelated project).

### Changed
- Renamed the package `agent_ops` -> `agent_bay`, the command `agent-ops` -> `agent-bay`, the config
  dir `~/.config/agent-ops` -> `~/.config/agent-bay`, environment variables `AGENT_OPS_*` ->
  `AGENT_BAY_*`, default state/cache dirs `.../agent-ops` -> `.../agent-bay`, the MCP server name and
  resource (`agent-bay://capacity`), the Claude Code skill (`~/.claude/skills/agent-bay`) and the
  checkout wrapper (`scripts/agent-bay`).

### Deprecated
- `agent-ops` (entry point and `scripts/agent-ops`) keeps working as an alias of `agent-bay`; in a
  terminal it prints a one-line reminder on stderr (never for `hook` and `mcp`).
- `~/.config/agent-ops/config.toml` is read while `~/.config/agent-bay/config.toml` does not exist,
  with a one-time notice; `AGENT_OPS_*` variables are read when the `AGENT_BAY_*` one is unset; existing
  `agent-ops` state/cache dirs (registry, caches, bases, stores) stay in use until an `agent-bay` dir
  exists. `install-hooks --apply` replaces hooks written by agent-ops.
- `install.sh` leaves a skill installed under the old name (`~/.claude/skills/agent-ops`) in place
  instead of linking it a second time.

### Added
- Docs for OpenAI Codex CLI (MCP via `codex mcp add` / `~/.codex/config.toml`, an AGENTS.md snippet,
  the skill through `~/.agents/skills`) and for Cursor, Gemini CLI and other MCP clients.
- PyPI metadata (classifiers, project URLs, both entry points) and a release workflow that publishes
  to PyPI with trusted publishing when a `v*` tag is pushed.
- README GIFs recorded from scripts: `docs/demo/setup.sh` (sandbox repos and worktrees),
  `docs/demo/*.tape` (VHS scenes, dark and light), `make demo`, and a "Demo GIFs" workflow that
  re-renders them on release tags and opens a pull request.
- `AGENT_BAY_DEMO_FIXTURE`: fixed machine readings (load, memory, disk, processes, worktree sizes) from
  a JSON file, so the recordings never show the machine that renders them; in that mode printed paths
  under `$HOME` are shortened to `~/...` (normal output is unchanged).
- README: why, features, quick start with `uv tool install` / `pipx install`, configuration reference,
  comparison, rename notes; `README.ru.md` in sync.

### Added: shared base install mode
- Shared base install mode (`mode = "install"`, the default for pnpm): the base fills its own package
  store (`store_dir`) and `base link` runs an offline install from it inside the working copy
  (`pnpm install --frozen-lockfile --offline --store-dir`, `npm ci --offline --cache`), initialises
  missing submodules and runs `link_prepare` (for Nuxt `nuxi prepare`) there. `node_modules` and
  `.nuxt` become real project dirs: Vite `server.fs.allow`, vitest component tests, eslint and
  lint-staged work without workarounds, and the base cannot be written to through a symlink.
- A package missing in the store fails with a hint (`base sync` or `--allow-online`), never a silent
  online install; `base link --allow-online` / `allow_online = true` / MCP `allow_online`.
- `base status` shows the mode and whether the store is ready.

### Changed: shared bases
- Bases with the `pnpm` preset (or pnpm in `prepare`) now default to install mode; set
  `mode = "link"` to keep symlinks. The first sync after the switch fills the store.
- `base unlink` on an install-mode base only reports that there is nothing to unlink.

## [0.2.0] - 2026-12-06

### Added
- Installable package `agent_ops` with the `agent-ops` entry point (`pyproject.toml`); the checkout
  wrapper `scripts/agent-ops` and the Claude Code skill keep working.
- Linux support: load from `/proc/loadavg`, memory and swap from `/proc/meminfo`, memory pressure
  (PSI) from `/proc/pressure/memory` as an "overloaded" signal, process cwd from `/proc`. Windows is
  reported as unsupported.
- `capacity --json` and a structured verdict: `slots`, `limiter`, `state`
  (`available` / `full` / `overloaded`), metrics, top processes and owners.
- MR/PR providers: `gitlab` (API, token from env or macOS Keychain) and `github` (token or the `gh`
  CLI). Without a provider cleanup stays conservative (HEAD in the default branch only).
- Shared base presets: `pnpm`, `npm`, `yarn`, `python-venv`, `custom`.
- Shared base protection: linked dirs are read-only after each sync (`readonly`, `writable`
  exceptions for tool caches), a post-sync fingerprint reported by `base status`, `base link` and the
  hooks when the base changed, and a `base link` warning about symlinks into other worktrees.
- MCP server `agent-ops mcp` (optional extra `agent-ops[mcp]`): tools `capacity`,
  `worktree_inventory`, `worktree_register`, `worktree_cleanup` (dry run unless `apply` and
  `confirm`), `base_status`, `base_sync`, `base_link`, `base_unlink`; resource `agent-ops://capacity`;
  prompts.
- Claude Code hooks `agent-ops hook <Event>`: PreToolUse on the subagent tool answers ask/deny with
  the top consumers when no slot is free (launches reserve a slot for a grace period); throttled
  UserPromptSubmit/PostToolUse notes when capacity frees up, fills up or overloads.
- `agent-ops install-hooks --print | --apply | --remove` with backup and validation.
- `agent-ops config show` and `config migrate [--apply]`.
- English output by default, Russian with `[general] lang = "ru"`.
- README rewrite with diagrams, `README.ru.md`, CONTRIBUTING, CI on macOS and Ubuntu.

### Changed
- Config format version 2: `[gitlab]` -> `[providers.gitlab]` (+ `[providers] cache_ttl`,
  `http_workers`), `[bases.*] commands` -> `prepare`, `[general] lang`, new `[hooks]` section.
  Version-1 files keep working (read with `lang = "ru"`); `config migrate --apply` rewrites them
  with a backup. Existing shared bases stay valid (same preparation hash).
- Default `state_dir` is `$XDG_STATE_HOME/agent-ops` (`~/.local/state/agent-ops`).

## [0.1.0]

- `capacity`, `worktrees inventory | register | cleanup`, `base sync | link | unlink | status`,
  Claude Code skill.
