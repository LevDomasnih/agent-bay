# agent-ops

[![CI](https://github.com/LevDomasnih/agent-ops/actions/workflows/ci.yml/badge.svg)](https://github.com/LevDomasnih/agent-ops/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)
![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Linux-lightgrey.svg)
![Dependencies](https://img.shields.io/badge/core%20dependencies-none-brightgreen.svg)

**Run many coding agents on one machine without melting it or drowning in worktrees.**

[Русская версия](README.ru.md)

agent-ops tells your agents how many more of them fit on the machine right now, tells them on its own
when resources free up or run out, and keeps the pile of git worktrees they leave behind under control:

- **capacity**: free slots from CPU load, free RAM, swap / memory pressure and disk, plus *who* is
  using the machine, attributed to repos, worktrees and agent sessions.
- **worktrees**: an inventory of every worktree under your project roots, a registry of who created
  which one, and a cleanup that removes only worktrees it can prove are safe to remove.
- **shared base**: one always-fresh base per repo with a warm package store; a new working copy gets a
  real `node_modules` from it in seconds, offline (copy-on-write clones / hard links), instead of
  downloading its own or borrowing a neighbour's. A symlink mode is there for the rest.

It works as a CLI, as an **MCP server** (tools for the agent) and as **Claude Code hooks** (signals the
agent receives without asking). The core is Python 3.9+ standard library only.

## How it fits together

```mermaid
flowchart LR
    subgraph agents["Agents"]
        A1["Claude Code session"]
        A2["subagents"]
        A3["other MCP clients"]
    end
    subgraph entry["agent-ops entry points"]
        H["hooks<br/>PreToolUse / UserPromptSubmit / PostToolUse"]
        M["MCP server<br/>agent-ops mcp"]
        C["CLI<br/>agent-ops ..."]
    end
    subgraph core["core (stdlib only)"]
        CAP["capacity<br/>load, RAM, swap, PSI, disk,<br/>top consumers"]
        WT["worktrees<br/>inventory, registry, safe cleanup"]
        BASE["shared bases<br/>sync, offline install or link,<br/>read-only, integrity"]
        PRV["MR/PR providers<br/>gitlab, github"]
    end
    A1 -- "hook events" --> H
    A1 & A2 & A3 -- "tool calls" --> M
    A1 -- "skill / shell" --> C
    H --> CAP
    H --> BASE
    M --> CAP & WT & BASE
    C --> CAP & WT & BASE
    WT --> PRV
```

## Quickstart

```bash
pipx install "git+https://github.com/LevDomasnih/agent-ops.git"   # or: uv tool install ...
agent-ops capacity                       # how many more agents fit, and who is using the machine
agent-ops install-hooks --print          # the hooks block for ~/.claude/settings.json
```

Then set `worktrees.roots` in `~/.config/agent-ops/config.toml` (see
[`config.example.toml`](config.example.toml)) and try `agent-ops worktrees cleanup` (a dry run).

Without installing: `git clone` the repo and run `scripts/agent-ops ...`; `./install.sh` also links the
Claude Code skill into `~/.claude/skills/agent-ops`.

### Example: `agent-ops capacity`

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

### Example: `agent-ops worktrees inventory --table`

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

```mermaid
sequenceDiagram
    participant Agent as Claude Code agent
    participant CC as Claude Code
    participant AO as agent-ops hook PreToolUse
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
agent-ops install-hooks --print                    # print the block, merge it yourself
agent-ops install-hooks --apply --scope user       # merge into ~/.claude/settings.json (backup first)
agent-ops install-hooks --apply --scope project    # .claude/settings.json of the current repo
agent-ops install-hooks --remove --scope user      # take them out again
```

`--apply` keeps every other setting and hook, replaces only earlier agent-ops entries, validates the
result (`jq` when available) and writes `settings.json.bak-<time>` first. The printed block:

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Agent|Task",
        "hooks": [{ "type": "command", "command": "agent-ops hook PreToolUse", "timeout": 20 }] }
    ],
    "PostToolUse": [
      { "matcher": "Bash|Agent|Task",
        "hooks": [{ "type": "command", "command": "agent-ops hook PostToolUse", "timeout": 10 }] }
    ],
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "agent-ops hook UserPromptSubmit", "timeout": 10 }] }
    ]
  }
}
```

(`install-hooks` writes the absolute path of the `agent-ops` it finds.)

## MCP server

```bash
pipx install "agent-ops[mcp] @ git+https://github.com/LevDomasnih/agent-ops.git"   # Python 3.10+
claude mcp add agent-ops -- agent-ops mcp                                         # Claude Code
```

Or in `.mcp.json` / any MCP client config:

```json
{ "mcpServers": { "agent-ops": { "command": "agent-ops", "args": ["mcp"] } } }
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

Resource `agent-ops://capacity` (JSON) and prompts `before_launching_agents` and
`clean_up_worktrees`. The server's instructions tell the agent when to call what. The optional
dependency is the official [`mcp`](https://pypi.org/project/mcp/) SDK (1.x and 2.x both work).

## Worktrees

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
get their dependencies from it with `agent-ops base link <worktree>`, in one of two modes.

### Install mode (default for pnpm)

The base keeps a warm package store (`store_dir`, default `~/.cache/agent-ops/stores/<name>`); `base
link` runs an offline install from that store **inside the working copy** and then `link_prepare` there
(for Nuxt: `nuxi prepare`). `node_modules` and `.nuxt` are real directories in the project, so Vite's
`server.fs.allow`, vitest, eslint and lint-staged resolve paths as usual, and nothing in the working copy
can write into the base.

```mermaid
flowchart LR
    subgraph sync["base sync (quiet moment, under nice)"]
        R["origin/main"] --> B["base worktree"]
        B -- "prepare: pnpm install<br/>store-dir = base store" --> S[("base store<br/>~/.cache/agent-ops/stores/name")]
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
# mode = "install"; store_dir = "~/.cache/agent-ops/stores/web"; allow_online = false   (defaults)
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
| `agent-ops capacity [--json] [--top N] [--no-procs]` | free slots and consumers; exit 1 when 0 |
| `agent-ops worktrees inventory [--table] [--json] [--no-cache]` | all worktrees, classes, sizes |
| `agent-ops worktrees register <path> --task T --by WHO` | registry entry |
| `agent-ops worktrees cleanup [--apply]` | dry run / remove the safe ones |
| `agent-ops base status [--json]` / `sync <name> [--force]` / `link <wt> [--allow-online]` / `unlink <wt>` | shared bases |
| `agent-ops hook <Event>` | Claude Code hook handler (stdin JSON) |
| `agent-ops install-hooks --print \| --apply \| --remove [--scope user\|project\|local]` | settings.json |
| `agent-ops mcp` | MCP server on stdio |
| `agent-ops config show` / `config migrate [--apply]` | effective settings / upgrade an old config |

## Configuration

Precedence: defaults < `~/.config/agent-ops/config.toml` (or `$AGENT_OPS_CONFIG`) < environment
variables `AGENT_OPS_<SECTION>_<KEY>` (lists split on `:` or `,`), plus `AGENT_OPS_LANG`. Every key is
documented in [`config.example.toml`](config.example.toml). Output is English by default;
`[general] lang = "ru"` switches to Russian.

A config from agent-ops 0.1 keeps working unchanged. `agent-ops config migrate` shows the rewrite to the
current format (`[gitlab]` -> `[providers.gitlab]`, `commands` -> `prepare`), and `--apply` writes it after
checking that the effective settings are identical, keeping `config.toml.bak-<time>`.

## FAQ

**Does it work without Claude Code?** Yes. The CLI and the MCP server work with any agent or by hand;
only the hooks are Claude Code specific.

**Will it ever delete my work?** It removes only worktrees that are clean, pushed, merged (or in the
default branch), untouched for 24 h and not referenced by symlinks, and it checks all of that again
right before removing, without `--force`. Everything else gets a printed command for a human.

**Why "ask" and not "deny" when the machine is full?** Capacity is an estimate; the human may know
better. Set `[hooks] on_full = "deny"` (and/or `on_overload`) to make it strict.

**The hook says 0 slots but the machine looks idle.** Agents started in the last
`launch_grace_minutes` still count, because their load is not visible yet. `agent-ops capacity`
shows the raw numbers.

**A tool needs to write into `node_modules`.** In install mode it is the working copy's own directory.
In link mode add its cache path to `writable` in the base, point it elsewhere with its `*_CACHE_DIR`
variable, or set `readonly = false` for that base.

**Why is the inventory slow?** It runs `git status` and `du` over every worktree, under `nice`. MCP
reuses a scan younger than 15 minutes unless asked for a fresh one.

**Does it run `git fetch`?** Not during inventory. A stale `origin/<default>` only makes the verdict
stricter. `base sync` fetches its own ref.

**Windows?** Not supported. WSL counts as Linux.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md). License: [MIT](LICENSE).
