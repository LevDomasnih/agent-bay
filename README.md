# agent-bay

[![CI](https://github.com/LevDomasnih/agent-bay/actions/workflows/ci.yml/badge.svg)](https://github.com/LevDomasnih/agent-bay/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/agent-bay.svg)](https://pypi.org/project/agent-bay/)
[![Python versions](https://img.shields.io/pypi/pyversions/agent-bay.svg)](https://pypi.org/project/agent-bay/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Linux-lightgrey.svg)
![Dependencies](https://img.shields.io/badge/core%20dependencies-none-brightgreen.svg)

**"Room for +2 agents": know how many more coding agents your machine can take, and clean up the
worktrees they leave behind without losing work.**

[Русская версия](README.ru.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/capacity-dark.gif">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/capacity-light.gif">
  <img alt="agent-bay capacity: room for +2 agents (limit: memory), top processes and the worktrees and agent sessions they belong to" src="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/capacity-light.gif" width="100%">
</picture>

## Why

Running several coding agents in parallel (Claude Code, Codex CLI, Cursor, Gemini CLI, ...) usually means
one git worktree per task. Two things go wrong quickly:

- **The machine melts.** N agents each run test suites, builds and installs. Nobody knows the machine
  is already swapping until everything crawls, and nobody can tell *which* agent or worktree is eating it.
- **The disk fills up.** M worktrees pile up, each with its own `node_modules` or `.venv`. Deleting
  them by hand is scary: which ones are merged, which have uncommitted work, unpushed commits, or an
  `.env` that `git worktree remove` would silently delete?

agent-bay answers "can I start another agent?" with a number, attributes the load to repos, worktrees
and agent sessions, and removes only the worktrees it can prove are safe to remove.

## Features

- **Capacity: "room for +N agents"** from CPU load, free RAM, swap / memory pressure and disk, plus
  *who* is using the machine, grouped by repo, worktree and agent session. Exit code 1 when full, so
  scripts and agents can gate on it.
- **Worktree inventory and safe cleanup**: every worktree under your project roots with its class
  (merged, dirty, unpushed, open MR/PR, ...), size and age; a registry of who created which one and
  why; a cleanup that is a dry run by default, never uses `--force` and rechecks everything right
  before removing.
- **Shared dependency bases**: one always-fresh base per repo with a warm package store; a new
  worktree gets a real `node_modules` from it in seconds, offline (copy-on-write clones / hard
  links), instead of downloading its own or borrowing a neighbour's. A symlink mode covers `.venv`
  and custom setups.
- **Works with your agent**: a CLI, an **MCP server** for any MCP client (Claude Code, Codex CLI,
  Cursor, Gemini CLI, ...), a **Claude Code skill** and **Claude Code hooks** that tell the agent on
  their own when capacity frees up or runs out.
- **MR/PR aware**: GitLab and GitHub providers (token or the `gh` CLI) to know what is merged.
- **Small and boring**: the core is Python 3.9+ standard library only; macOS and Linux.

## Quick start

```bash
uv tool install agent-bay          # or: pipx install agent-bay
agent-bay capacity                 # how many more agents fit, and who is using the machine
agent-bay worktrees cleanup        # dry run: what could go, how many GB, what needs a human
```

Set `worktrees.roots` (where your clones live) in `~/.config/agent-bay/config.toml`; every key is
documented in [`config.example.toml`](config.example.toml). With the MCP server (Python 3.10+):
`uv tool install 'agent-bay[mcp]'` or `pipx install 'agent-bay[mcp]'`.

Before the first PyPI release, install from GitHub:
`uv tool install 'agent-bay[mcp] @ git+https://github.com/LevDomasnih/agent-bay'`.

From a checkout without installing: `git clone https://github.com/LevDomasnih/agent-bay && cd agent-bay`,
then `scripts/agent-bay ...` (runs under `nice`).

## Use it with your agent

The MCP server is the agent-independent way in: it speaks plain MCP over stdio, so any client that can
start a local stdio server can use it. Claude Code additionally gets a skill and hooks.

| | CLI | MCP server | Skill | Hooks (automatic signals) |
| --- | --- | --- | --- | --- |
| Claude Code | yes | yes | yes | yes |
| OpenAI Codex CLI | yes | yes | yes (`~/.agents/skills`) | no: AGENTS.md instructions instead |
| Cursor, Gemini CLI, other MCP clients | yes | yes | - | no |

### Claude Code

```bash
claude mcp add agent-bay -- agent-bay mcp          # MCP tools: capacity, worktree_*, base_*
agent-bay install-hooks --apply --scope user       # hooks in ~/.claude/settings.json (backup first)
./install.sh                                       # from a checkout: skill -> ~/.claude/skills/agent-bay
```

The skill teaches the agent when to check capacity, how to register worktrees and how to brief
subagents (`skill/agent-rules.md`). The hooks are described [below](#signals-to-the-agent-claude-code-hooks).

### OpenAI Codex CLI

Add the MCP server, either with the CLI:

```bash
codex mcp add agent-bay -- agent-bay mcp
```

or in `~/.codex/config.toml`:

```toml
[mcp_servers.agent-bay]
command = "agent-bay"
args = ["mcp"]
tool_timeout_sec = 600     # inventory and base sync can take minutes on many worktrees (default 300)
```

Codex has no equivalent of the Claude Code hooks, so tell it when to call the tools. Put this into
`~/.codex/AGENTS.md` (all projects) or a repo's `AGENTS.md`:

```markdown
## Shared machine: agent-bay

Several coding agents share this machine.
- Before starting a subagent or a heavy command (full test run, build, dependency install), call the
  `capacity` tool of the agent-bay MCP server (or run `agent-bay capacity`). If slots is 0 or state is
  "overloaded", start nothing heavy and tell the user which owners use the most CPU/memory.
- After creating a git worktree: `worktree_register` with the path, the task and `by = "codex"`.
- Need node_modules/.venv in a new worktree: `base_link`; never copy them from another worktree.
- Cleaning up worktrees: `worktree_cleanup` without `apply` (dry run), show the plan, and call it with
  `apply=true, confirm=true` only after the user says yes.
```

Codex also loads skills from `~/.agents/skills`; to use the same skill as Claude Code:
`ln -s "$PWD/skill" ~/.agents/skills/agent-bay` (from a checkout).

### Cursor, Gemini CLI and other MCP clients

Cursor: `~/.cursor/mcp.json` (all projects) or `.cursor/mcp.json` (one project):

```json
{ "mcpServers": { "agent-bay": { "type": "stdio", "command": "agent-bay", "args": ["mcp"] } } }
```

Gemini CLI: `gemini mcp add --scope user agent-bay agent-bay mcp`, or in `~/.gemini/settings.json`:

```json
{ "mcpServers": { "agent-bay": { "command": "agent-bay", "args": ["mcp"] } } }
```

Other clients usually take the same `mcpServers` entry: command `agent-bay`, argument `mcp`, stdio.
The server ships its own instructions on when to call what; the AGENTS.md text above works as a rule
file for clients that read one. If the client cannot find `agent-bay` on its PATH, use the absolute
path from `which agent-bay`.

## How it fits together

```mermaid
flowchart LR
    subgraph agents["Agents"]
        A1["Claude Code session"]
        A2["subagents"]
        A3["Codex CLI, Cursor, Gemini CLI,<br/>other MCP clients"]
    end
    subgraph entry["agent-bay entry points"]
        H["hooks (Claude Code)<br/>PreToolUse / UserPromptSubmit / PostToolUse"]
        M["MCP server<br/>agent-bay mcp"]
        C["CLI<br/>agent-bay ..."]
    end
    subgraph core["core (stdlib only)"]
        CAP["capacity<br/>load, RAM, swap, PSI, disk,<br/>top consumers"]
        WT["worktrees<br/>inventory, registry, safe cleanup"]
        BASE["shared bases<br/>sync, offline install or link,<br/>read-only, integrity"]
        PRV["MR/PR providers<br/>gitlab, github"]
    end
    A1 -- "hook events" --> H
    A1 & A2 & A3 -- "tool calls" --> M
    A1 & A3 -- "skill / shell" --> C
    H --> CAP
    H --> BASE
    M --> CAP & WT & BASE
    C --> CAP & WT & BASE
    WT --> PRV
```

## Examples

### `agent-bay capacity`

```text
room for +2 agents (limit: memory)
cpu: load 3.10/2.95 (1m/5m) on 10 cores -> 4 | memory: 31% free of 32.0 GB -> 2 | swap: 512 MB | disk: 180.4 GB free -> 77
worktree dirs: 14 | node processes: 22

top 3 by CPU:
   142.0%     2310 MB  web-wt-ABC-101                                pnpm vitest run src/cart --maxWorkers=2
    61.5%      880 MB  [claude-code pid 4242 @ ~/projects]           claude
    40.2%     1210 MB  api                                           python -m pytest tests/unit

who is using it (totals per owner, top 3 by CPU, then by memory):
   188.3%    4.1 GB    37 procs  web-wt-ABC-101
    61.5%    1.2 GB     9 procs  [claude-code pid 4242 @ ~/projects]
    40.2%    1.3 GB     4 procs  api
```

Exit code 0 when at least one slot is free, 1 otherwise; `--json` gives the same as structured data.

### `agent-bay worktrees inventory --table`

```text
worktrees (linked): 9, 6.3 GB | *-wt-* dirs: 9 | main clones: 3 (4.8 GB) | not git/broken: 0
  safe to remove                          3      1.9 GB
  touched < 24 h ago, wait                2      1.1 GB
  uncommitted changes                     1      0.4 GB
  open MR/PR                              2      1.6 GB
  symlink donor for others                1      1.3 GB
  main clone                              3      4.8 GB
registry: 8 records, 1 unregistered, 0 deleted from disk, 3 forgotten

link_donor  1.3G  2026-05-02 10:14 clean MR:merged   feature/ABC-90                           web-wt-ABC-90
open_mr     0.9G  2026-05-06 18:40 clean MR:opened   feature/ABC-120                          web-wt-ABC-120
removable   0.8G  2026-05-01 09:02 clean MR:merged   feature/ABC-77                           web-wt-ABC-77
...
```

Try it on a throwaway sandbox: `docs/demo/setup.sh` builds two repos with worktrees in different states
in a fake home under `/tmp/agent-bay-demo`; `source /tmp/agent-bay-demo/.bay/env.sh` points `agent-bay`
at them. The GIFs in this README are recorded from that sandbox with
[VHS](https://github.com/charmbracelet/vhs): `make demo` re-renders them (dark and light), and the
"Demo GIFs" workflow does the same on every release.

## Capacity

```text
slots = min(cpu, memory, disk, max_agents)
cpu    = (cores * cpu_usable_fraction - max(load1, load5)) / cpu_per_agent
memory = (free RAM % - mem_reserve_pct) / mem_pct_per_agent
disk   = (free GB - disk_reserve_gb) / disk_gb_per_agent
```

The machine is **overloaded** (slots forced to 0) when swap use is above `swap_limit_mb` while free RAM
is below `swap_min_free_pct`, or, on Linux, when memory pressure (`/proc/pressure/memory`, *some avg10*)
is above `psi_some_limit`.

| | macOS | Linux |
| --- | --- | --- |
| load | `os.getloadavg` | `/proc/loadavg` |
| free RAM | `memory_pressure -Q` | `MemAvailable` in `/proc/meminfo` |
| swap | `sysctl vm.swapusage` | `SwapTotal - SwapFree` |
| memory pressure | - | PSI `/proc/pressure/memory` |
| process cwd | `lsof` | `/proc/<pid>/cwd` |

Windows is not supported (the CLI says so and exits 2; hooks stay silent).

## Signals to the agent: Claude Code hooks

Hooks are Claude Code's own mechanism for feeding context to the agent, so nothing has to poll.
Other agents get the same information by calling the MCP `capacity` tool.

```mermaid
sequenceDiagram
    participant Agent as Claude Code agent
    participant CC as Claude Code
    participant AO as agent-bay hook PreToolUse
    participant Cap as capacity
    Agent->>CC: start a subagent (Agent / Task tool)
    CC->>AO: hook JSON on stdin (tool_name, session_id)
    AO->>Cap: measure load, RAM, swap, disk
    AO->>AO: subtract agents started in the last 3 min
    alt free slots left
        AO-->>CC: additionalContext "after this launch about N more fit"
        CC->>Agent: subagent starts, note next to the tool result
    else no free slot / overloaded
        AO->>Cap: who uses the machine (top owners)
        AO-->>CC: permissionDecision "ask" (or "deny") + reason with the top consumers
        CC->>Agent: the user decides, the agent sees why
    end
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/agent-dark.gif">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/agent-light.gif">
  <img alt="A scripted agent session starts three subagents; the agent-bay hook lets two through and asks before the third because the machine is full" src="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/agent-light.gif" width="100%">
</picture>

- **PreToolUse** on the subagent tool (`Agent|Task`): when no slot is free it answers `ask` (default)
  or `deny` with the reason and the biggest consumers; otherwise it only adds "after this launch
  about N more fit". Each allowed launch reserves a slot for `launch_grace_minutes`, so a burst of
  launches cannot all pass on the same stale load reading.
- **UserPromptSubmit / PostToolUse** (Bash and subagent tools): a short note *only when the state
  changes* (freed up, at capacity, overloaded with the top consumers), at most once per
  `interval_minutes` per session; PostToolUse looks at the machine at most every `check_seconds`.
  If a shared base was modified after its sync, that is reported too.
- Hooks fail open: any error means no output and exit code 0.

Install:

```bash
agent-bay install-hooks --print                    # print the block, merge it yourself
agent-bay install-hooks --apply --scope user       # merge into ~/.claude/settings.json (backup first)
agent-bay install-hooks --apply --scope project    # .claude/settings.json of the current repo
agent-bay install-hooks --remove --scope user      # take them out again
```

`--apply` keeps every other setting and hook, replaces only earlier agent-bay (or agent-ops) entries,
validates the result (`jq` when available) and writes `settings.json.bak-<time>` first. The printed block:

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Agent|Task",
        "hooks": [{ "type": "command", "command": "agent-bay hook PreToolUse", "timeout": 20 }] }
    ],
    "PostToolUse": [
      { "matcher": "Bash|Agent|Task",
        "hooks": [{ "type": "command", "command": "agent-bay hook PostToolUse", "timeout": 10 }] }
    ],
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "agent-bay hook UserPromptSubmit", "timeout": 10 }] }
    ]
  }
}
```

(`install-hooks` writes the absolute path of the `agent-bay` it finds.)

## MCP server

`agent-bay mcp` runs the server on stdio (install the `mcp` extra, Python 3.10+); how to register it with
each agent is in [Use it with your agent](#use-it-with-your-agent). In a project `.mcp.json`:

```json
{ "mcpServers": { "agent-bay": { "command": "agent-bay", "args": ["mcp"] } } }
```

| Tool | What it does |
| --- | --- |
| `capacity` | slots, limiter, state (`available` / `full` / `overloaded`), metrics, top processes and owners |
| `worktree_inventory` | all worktrees with class, size, MR/PR state; filter by `classes`; reuses a recent scan |
| `worktree_register` | record path, task and author of a new worktree |
| `worktree_cleanup` | dry run by default; removes only with `apply=true` **and** `confirm=true` |
| `base_status` | shared bases: commit, prepared, read-only, files changed after sync |
| `base_sync` | refresh a base; prepare only when hash files changed |
| `base_link` / `base_unlink` | give a working copy the base's dependencies (offline install or symlinks) / remove the symlinks |

Resource `agent-bay://capacity` (JSON) and prompts `before_launching_agents` and
`clean_up_worktrees`. The server's instructions tell the agent when to call what. The optional
dependency is the official [`mcp`](https://pypi.org/project/mcp/) SDK (1.x and 2.x both work).

## Worktrees

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/inventory-dark.gif">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/inventory-light.gif">
  <img alt="agent-bay worktrees inventory: every worktree classified as safe to remove, dirty, unpushed, ignored files or no MR, with sizes and dates" src="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/inventory-light.gif" width="100%">
</picture>

```mermaid
stateDiagram-v2
    [*] --> created: git worktree add
    created --> registered: worktrees register
    registered --> linked: base link
    linked --> working
    working --> mr_open: push + MR/PR
    mr_open --> merged: merged / closed
    merged --> cooling: < 24 h since last touch
    cooling --> safe: rechecked right before removal
    safe --> [*]: git worktree remove (no --force)

    working --> decide: dirty / unpushed / no MR
    merged --> decide: symlink donor, ignored files (.env), protected
    decide --> [*]: a human runs the printed command
```

`worktrees cleanup` is a dry run unless `--apply` is given:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/cleanup-dark.gif">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/cleanup-light.gif">
  <img alt="agent-bay worktrees cleanup dry run: two worktrees and 1.1 GB would go; the rest is listed for a human with ready commands" src="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/cleanup-light.gif" width="100%">
</picture>

The cleanup decision for each worktree, in order:

```mermaid
flowchart TD
    S["linked worktree"] --> B{"shared base or<br/>in worktrees.protect?"}
    B -- yes --> P["protected / base: never removed"]
    B -- no --> D{"other worktrees<br/>symlink into it?"}
    D -- yes --> LD["link_donor: to decide"]
    D -- no --> L{"locked?"}
    L -- yes --> LK["locked: to decide"]
    L -- no --> DI{"uncommitted changes?"}
    DI -- yes --> DR["dirty: to decide"]
    DI -- no --> IG{"ignored files outside<br/>safe_ignored (.env ...)?"}
    IG -- yes --> IF["ignored_files: to decide"]
    IG -- no --> DT{"detached HEAD?"}
    DT -- yes --> DE["detached: to decide"]
    DT -- no --> UP{"commits missing<br/>on the remote?"}
    UP -- yes --> UN["unpushed: to decide"]
    UP -- no --> MR{"MR/PR state"}
    MR -- open --> OM["open_mr: to decide"]
    MR -- "merged / closed,<br/>or HEAD in default branch" --> BU{"open in a process or<br/>touched < 24 h ago?"}
    MR -- "none" --> NM["no_mr: to decide"]
    MR -- "API error" --> MU["mr_unknown: to decide"]
    BU -- yes --> W["busy / recent: wait"]
    BU -- no --> R["removable"]
```

Other classes: `main` (the main clone), `prunable` (directory already gone), `broken` / `nongit`
(`*-wt-*` dirs that are not worktrees), `external` (outside the inspected paths, never opened).

### MR/PR providers

| Provider | How | Config |
| --- | --- | --- |
| `gitlab` | REST API; token from `token_env` (default `GITLAB_TOKEN`), then macOS Keychain | `[providers.gitlab] host = "gitlab.example.com"` |
| `github` | token from `GITHUB_TOKEN` / `GH_TOKEN` / Keychain, else the `gh` CLI and its login | `[providers.github]` (host defaults to `github.com`) |
| none | conservative: removable only when HEAD is already in `origin/<default>` | - |

Remotes are matched by host (`aliases` covers ssh host aliases). Tokens stay in memory and are never
printed or written.

## Shared base

One detached worktree per repo, kept at `ref` (default `origin/main`) and prepared once. Working copies
get their dependencies from it with `agent-bay base link <worktree>`, in one of two modes.

### Install mode (default for pnpm)

The base keeps a warm package store (`store_dir`, default `~/.cache/agent-bay/stores/<name>`); `base
link` runs an offline install from that store **inside the working copy** and then `link_prepare` there
(for Nuxt: `nuxi prepare`). `node_modules` and `.nuxt` are real directories in the project, so Vite's
`server.fs.allow`, vitest, eslint and lint-staged resolve paths as usual, and nothing in the working copy
can write into the base.

```mermaid
flowchart LR
    subgraph sync["base sync (quiet moment, under nice)"]
        R["origin/main"] --> B["base worktree"]
        B -- "prepare: pnpm install<br/>store-dir = base store" --> S[("base store<br/>~/.cache/agent-bay/stores/name")]
    end
    subgraph link["base link worktree"]
        W["worktree"] -- "git submodule update --init<br/>(only if not initialised)" --> W
        S -- "pnpm install --frozen-lockfile --offline<br/>clones / hard links, no network" --> NM["worktree/node_modules<br/>(real dir)"]
        NM -- "link_prepare: nuxi prepare" --> NX["worktree/.nuxt<br/>(real dir)"]
    end
    S -. "package missing" .-> E["error: run base sync<br/>or --allow-online"]
```

- pnpm: `pnpm install --frozen-lockfile --offline --store-dir <store>`. pnpm clones files from the store
  where the filesystem can (APFS, btrfs, XFS: copy-on-write) and hard-links them elsewhere (ext4): either
  way the install takes almost no disk space and no network. The store must be on the same filesystem
  as the worktrees. (With hard links a file edited inside `node_modules` is the store's file;
  set `package-import-method=clone-or-copy` in your npmrc if tools patch `node_modules` in place.)
- npm: `npm ci --offline --cache <store>`; the base fills the cache through `npm_config_cache`.
- yarn: not supported in install mode (an offline mirror has to be configured in the repo's own
  `.yarnrc`); set `install_command` or use `mode = "link"`.
- A package that is not in the store fails with a clear message, never a silent online install: the
  lockfile is as in the base's ref, so run `base sync <name>`; the branch adds dependencies, so run
  `base link <wt> --allow-online` (or set `allow_online = true`), which falls back to the registry.
- `env` of the base (registry tokens as `${VAR}`) applies to the install and to `link_prepare`; values
  are never printed. Output goes to a log under the state dir, the terminal gets the steps and, on
  failure, the tail.
- Symlinks left from link mode are removed first; `base unlink` has nothing to do in this mode (the
  directories go away together with the worktree).
- `link_prepare` defaults to `prepare` without the install commands.
- After an install, `pnpm install` in the working copy without `--store-dir` reports an unexpected store:
  dependencies come from `base link`, not from a manual install.

### Link mode

`links` from the base are symlinked into the working copy (the only option for `python-venv` and
`custom`; `mode = "link"` for the others).

- After each sync the linked dirs are made **read-only** (`chmod -R a-w`; the `writable` paths such
  as `node_modules/.cache` stay writable), so a working copy cannot write into the base through its
  symlink. The next sync restores write access first.
- A fingerprint (directory and file mtimes/sizes down to `integrity_depth`) is taken after each
  sync; `base status`, `base link` and the hooks report "changed after sync: <paths>".
- `base link` never replaces a real directory, and warns about symlinks into other worktrees.
- Tools that insist on their dependencies living inside the project root (Vite `server.fs.allow`,
  eslint flat configs generated into `.nuxt`) break on symlinks: use install mode for them.

### Sync and presets

`base sync <name>`: fetch, check out, and run `prepare` only when the `hash_files` or the settings
changed (under `nice`, with a lock). Switching a base to install mode (or changing `store_dir`) counts as
a settings change: the next sync fills the store.

Presets fill `links`, `hash_files` and `prepare`; any key you set wins:

| preset | mode | links | hash_files | prepare |
| --- | --- | --- | --- | --- |
| `pnpm` | install | `node_modules` | `pnpm-lock.yaml`, `package.json`, `pnpm-workspace.yaml`, `.npmrc` | `pnpm install --frozen-lockfile` |
| `npm` | link | `node_modules` | `package-lock.json`, `package.json`, `.npmrc` | `npm ci` |
| `yarn` | link | `node_modules` | `yarn.lock`, `package.json`, `.yarnrc.yml`, `.yarnrc` | `yarn install --frozen-lockfile` |
| `python-venv` | link | `.venv` | `requirements*.txt`, `pyproject.toml`, `uv.lock`, `poetry.lock` | `python3 -m venv .venv` + `pip install -r requirements.txt` |
| `custom` | install if `prepare` uses pnpm, else link | `node_modules` | - | - |

Example for a Nuxt app (pnpm, plus the generated `.nuxt` types):

```toml
[bases.web]
preset = "pnpm"
repo = "~/projects/web"
links = ["node_modules", ".nuxt"]          # install mode: checked to exist after base link
hash_files = ["pnpm-lock.yaml", "package.json", "pnpm-workspace.yaml", ".npmrc", "nuxt.config.ts"]
prepare = ["corepack pnpm install --frozen-lockfile", "corepack pnpm exec nuxi prepare"]
link_prepare = ["corepack pnpm exec nuxi prepare"]   # the default: prepare without the install
env = ["CI=1", "COREPACK_ENABLE_DOWNLOAD_PROMPT=0", "NODE_AUTH_TOKEN=${MY_REGISTRY_TOKEN}"]
# mode = "install"; store_dir = "~/.cache/agent-bay/stores/web"; allow_online = false   (defaults)
```

Secrets stay out of the config: `${VAR}` in `env` is expanded at run time.

## Safety guarantees

- **Never `--force`.** Removal is `git worktree remove` + `git worktree prune`; anything git refuses
  stays. Local branches are never deleted.
- **Rechecked right before removal**: clean, no ignored files, no unpushed commits, MR/PR state
  fetched again without cache, not touched recently, not open in a process, not a donor.
- **Symlink donors stay**: a worktree that any other worktree or clone links into (node_modules,
  .nuxt, build output, anything) is never removed first.
- **Ignored files block removal**: `git worktree remove` deletes ignored files silently, so `.env`,
  `*.tfstate` and similar keep a worktree in "to decide"; only their names are printed, never contents.
- **`worktrees.protect`** paths/globs and shared bases are never removed.
- **24 hours**: a worktree whose git metadata or any tracked file changed within `stale_hours` waits.
- **Dry run by default**, in the CLI and in MCP (`apply` needs `confirm=true`).
- **Unknown means no**: failed git/API calls classify a worktree as "to decide", never as removable.
- Paths outside the roots and probe paths (e.g. macOS-protected folders) are never opened.

## Commands

| Command | |
| --- | --- |
| `agent-bay capacity [--json] [--top N] [--no-procs]` | free slots and consumers; exit 1 when 0 |
| `agent-bay worktrees inventory [--table] [--json] [--no-cache]` | all worktrees, classes, sizes |
| `agent-bay worktrees register <path> --task T --by WHO` | registry entry |
| `agent-bay worktrees cleanup [--apply]` | dry run / remove the safe ones |
| `agent-bay base status [--json]` / `sync <name> [--force]` / `link <wt> [--allow-online]` / `unlink <wt>` | shared bases |
| `agent-bay hook <Event>` | Claude Code hook handler (stdin JSON) |
| `agent-bay install-hooks --print \| --apply \| --remove [--scope user\|project\|local]` | settings.json |
| `agent-bay mcp` | MCP server on stdio |
| `agent-bay config show` / `config migrate [--apply]` | effective settings / upgrade an old config |

## Configuration

Precedence: built-in defaults < `~/.config/agent-bay/config.toml` (or the file in `$AGENT_BAY_CONFIG`) <
environment variables `AGENT_BAY_<SECTION>_<KEY>` (lists split on `:` or `,`), plus `AGENT_BAY_LANG`.
`agent-bay config show` prints the effective settings. Every key with its default is in
[`config.example.toml`](config.example.toml); the ones you are most likely to touch:

| Key | Default | |
| --- | --- | --- |
| `general.lang` | `"en"` | output language, `"en"` or `"ru"` |
| `general.state_dir` | `~/.local/state/agent-bay` | registry, inventory, caches, hook state (`$XDG_STATE_HOME` respected) |
| `general.decider` | `""` | who decides on worktrees that are not safe to remove (shown in the plan) |
| `worktrees.roots` | `["~/projects"]` | where your clones live (scanned 4 levels deep) |
| `worktrees.marker` | `"-wt-"` | worktree dirs are named `<repo>-wt-<task>` |
| `worktrees.stale_hours` | `24` | a worktree touched more recently waits |
| `worktrees.safe_ignored` | `node_modules`, `.nuxt`, `.venv`, ... | ignored files that do not block removal |
| `worktrees.protect` | `[]` | paths/globs never removed |
| `worktrees.task_pattern` | `""` | regex; `register --task` warns when it does not match |
| `capacity.cpu_per_agent` | `1.5` | cores one agent needs |
| `capacity.mem_pct_per_agent` | `8` | % of RAM one agent needs |
| `capacity.disk_gb_per_agent` / `disk_reserve_gb` | `2` / `25` | disk per agent / never go below |
| `capacity.swap_limit_mb` | `6144` | with low free RAM above this = overloaded |
| `capacity.max_agents` | `10` | hard ceiling |
| `hooks.on_full` / `on_overload` | `"ask"` | PreToolUse answer when full / overloaded: `ask`, `deny`, `allow` |
| `hooks.agent_tools` | `["Agent", "Task"]` | tool names that start subagents |
| `providers.gitlab.host` / `providers.github.host` | off / `github.com` | MR/PR state for cleanup |
| `bases.<name>.*` | - | shared bases, see [Shared base](#shared-base) |

A config from agent-ops 0.1 keeps working unchanged. `agent-bay config migrate` shows the rewrite to the
current format (`[gitlab]` -> `[providers.gitlab]`, `commands` -> `prepare`), and `--apply` writes it after
checking that the effective settings are identical, keeping `config.toml.bak-<time>`.

## Renamed from agent-ops

agent-bay was called **agent-ops** up to 0.2 (the new name avoids a clash with an unrelated PyPI
package). Upgrading changes nothing for an existing setup:

- `agent-ops` stays as a deprecated alias command (and `scripts/agent-ops` in a checkout, so paths
  like `~/.claude/skills/agent-ops/scripts/agent-ops` keep working). In a terminal it prints a one-line
  reminder on stderr; hook, MCP and scripted calls see no difference.
- `~/.config/agent-ops/config.toml` is read while `~/.config/agent-bay/config.toml` does not exist; a
  one-time notice says how to move it.
- `AGENT_OPS_*` environment variables are read when the `AGENT_BAY_*` one is not set.
- Existing `~/.local/state/agent-ops` and `~/.cache/agent-ops` (registry, caches, bases, stores) stay
  in use until an `agent-bay` directory exists next to them.
- `install-hooks --apply` replaces hooks written by agent-ops instead of adding a second set.
- The Python import name changed from `agent_ops` to `agent_bay`.

## How it compares

| Task | By hand | agent-bay |
| --- | --- | --- |
| "Can I start another agent?" | eyeball Activity Monitor / `htop`, guess | a number with the limiting resource; exit code for scripts; the agent asks itself (MCP, hooks) |
| "Who is slowing the machine down?" | a list of `node` and `python` processes | load summed per repo, worktree and agent session |
| Remove old worktrees | `git worktree list`, check each one; `git worktree prune` only drops entries whose dir is already gone | classified by merged / dirty / unpushed / open MR / ignored files / symlink donor; removes only provably safe ones, never `--force` |
| Dependencies for a new worktree | a fresh `pnpm install` per worktree, or a risky symlink to a neighbour | offline install from one warm store per repo, or read-only links |

agent-bay does not create worktrees or start agents; it sits next to whatever does (your agent, a
worktree manager, scripts) and answers "is there room" and "is it safe to delete".

## FAQ

**Does it work without Claude Code?** Yes. The CLI and the MCP server work with any agent or by hand;
only the hooks are Claude Code specific. See [Use it with your agent](#use-it-with-your-agent).

**Will it ever delete my work?** It removes only worktrees that are clean, pushed, merged (or in the
default branch), untouched for 24 h and not referenced by symlinks, and it checks all of that again
right before removing, without `--force`. Everything else gets a printed command for a human.

**Why "ask" and not "deny" when the machine is full?** Capacity is an estimate; the human may know
better. Set `[hooks] on_full = "deny"` (and/or `on_overload`) to make it strict.

**The hook says 0 slots but the machine looks idle.** Agents started in the last
`launch_grace_minutes` still count, because their load is not visible yet. `agent-bay capacity`
shows the raw numbers.

**How are the per-agent numbers chosen?** They are defaults for a typical agent running tests and
builds (1.5 cores, 8 % RAM, 2 GB disk). Tune `[capacity]` to your workload; `capacity --json` shows
each resource's own slot count.

**A tool needs to write into `node_modules`.** In install mode it is the working copy's own directory.
In link mode add its cache path to `writable` in the base, point it elsewhere with its `*_CACHE_DIR`
variable, or set `readonly = false` for that base.

**Why is the inventory slow?** It runs `git status` and `du` over every worktree, under `nice`. MCP
reuses a scan younger than 15 minutes unless asked for a fresh one.

**Does it run `git fetch`?** Not during inventory. A stale `origin/<default>` only makes the verdict
stricter. `base sync` fetches its own ref.

**Does it send anything anywhere?** No telemetry. Network calls are the MR/PR provider API (only when
configured) and `git fetch` / package installs during `base sync`.

**Windows?** Not supported. WSL counts as Linux.

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md) (ground rules, running the
tests, conventions) and [CHANGELOG.md](CHANGELOG.md). License: [MIT](LICENSE).
