---
name: agent-bay
description: Machine capacity for parallel coding agents and git worktree hygiene (capacity, worktree inventory/cleanup, shared dependency bases). Use before starting agents ("how many agents can I run", "can I start another agent", «сколько агентов можно», «можно ещё агента?»), when the machine is slow ("laptop is slow", "who is loading the machine", «ноут тормозит», «кто грузит мак»), when asked to clean up worktrees ("clean up worktrees", "how much space do worktrees take", "whose worktree is this", «почисти worktree», «сколько места занимают worktree», «какой worktree чей»), and when briefing an agent (worktree registration and light mode from agent-rules.md).
---

# agent-bay

All commands go through the wrapper `scripts/agent-bay` in this skill's base directory (it runs under
`nice -n 10`); with a uv/pipx install the `agent-bay` command does the same. Settings live in
`~/.config/agent-bay/config.toml` (roots, MR/PR providers, capacity thresholds, bases); without a file
the defaults apply. If the MCP server or the hooks are installed, prefer them: the tools have the same
names (`capacity`, `worktree_inventory`, `worktree_cleanup`, `base_link`, ...).

Installed before the rename (skill dir `agent-ops`)? Everything works the same: the old wrapper
`scripts/agent-ops` and the old config `~/.config/agent-ops/config.toml` are still read.

```bash
A=~/.claude/skills/agent-bay/scripts/agent-bay   # = <this skill's base directory>/scripts/agent-bay
$A capacity                      # "room for +N agents (limit: ...)" + top processes and who owns them
$A capacity --json               # the same as structured data
$A worktrees inventory           # summary, classes, top 10 by size; JSON in <state_dir>/inventory.json
$A worktrees inventory --table   # plus one line per worktree; --json prints the whole JSON
$A worktrees register <path> --task <task> --by <session|agent>
$A worktrees cleanup             # DRY RUN: what would go, how many GB, the "to decide" list
$A worktrees cleanup --apply     # only after an explicit "yes" from the owner/coordinator
$A base status                   # shared bases: commit, prepared, read-only, changed after sync?
$A base sync <name>              # refresh a base; prepare (install) only if lockfile/config changed
$A base link <worktree>          # install mode: offline install from the base's store + prepare in the
                                 # worktree (--allow-online for new deps); link mode: symlinks
```

## When to use what

- **Before starting agents**: `capacity`. Exit code 1 = start nothing. Limit "swap" or
  "memory pressure" = the system already lags; unload first. The owners block names the
  repo/worktree (by process cwd and command line) or `[claude-code pid N]` for sessions without a
  project cwd.
- **"The machine is slow"**: `capacity`, then look at which worktree/agent is on top; stop heavy
  builds and full test runs (see agent-rules.md).
- **"Clean up worktrees"**: `cleanup` (dry), show the human the summary and the "to decide" list.
  Run `--apply` only after their yes.
- **Briefing an agent**: paste `agent-rules.md` with `agent-bay` replaced by the full wrapper path
  (`$A`) unless `agent-bay` is on PATH; the agent registers its worktree and takes dependencies
  through `base link`.
- **Bases**: `[bases.<name>]` in the config; run `base sync` in a quiet moment (`capacity` > 0); it
  runs under nice and with a lock. A base is always protected from `cleanup` (class `base`), its
  linked dirs are read-only after sync, and `base status` reports files changed after the sync.

## What cleanup --apply removes

All conditions at once: a linked worktree (not the main clone); clean (`git status --porcelain`
ignoring node_modules/.nuxt); no ignored files outside `safe_ignored` (.env, *.tfstate, ... —
`git worktree remove` would delete them silently; only names are printed); not detached; no commits
missing on the remote (`HEAD --not --remotes`, or HEAD equals the MR/PR head); MR/PR merged/closed or
HEAD already in the default branch; nobody touched it for 24 h (mtime of .git, HEAD, index and tracked
files); no process has it as cwd; not locked; no other worktree or clone symlinks into it; not in
`worktrees.protect`. Without a provider only "HEAD in the default branch" counts. Everything is
rechecked right before each removal (MR/PR without cache). Removal is `git worktree remove` without
`--force`, then `git worktree prune`. Local branches are kept.

Everything else goes to "to decide" with a ready command that the agent does not run: dirty, ignored
files, open MR/PR, unpushed commits, detached, branch without MR/PR, symlink donor, locked, broken and
non-git `*-wt-*` dirs. Only a human runs `--force`.

## Registry

`<state_dir>/worktrees.jsonl`, one line per worktree: path, repo, branch, task, who, created.
Inventory compares it with the disk: unregistered, deleted from disk, forgotten (already removable,
or untouched for more than 3 days without an open MR/PR).

## Notes

- MR/PR state comes from `[providers.gitlab]` (API, token from env or macOS Keychain) or
  `[providers.github]` (token or the `gh` CLI). Tokens stay in memory and are never printed.
- Inventory is heavy: minutes of git status + du over hundreds of worktrees (3–4 cores under nice).
  With capacity +0, do not run it without need; a rerun within 15 minutes reuses cached MR/PR states.
- Worktrees outside the roots and /tmp (e.g. in ~/Documents) are not opened: macOS can block git
  there on a permission dialog. They are reported as `external`.
- No `git fetch` during inventory: origin/<default> may be old, which makes the verdict stricter.
- No schedule on purpose. If needed: a periodic `worktrees inventory` (report only); never schedule
  `cleanup --apply`.
