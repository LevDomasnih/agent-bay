## Light mode on a shared machine (paste into an agent brief)

The machine is shared; other agents are working next to you.

- Before starting: `~/.claude/skills/agent-ops/scripts/agent-ops capacity`. Exit code 1: do not start
  anything heavy, tell the coordinator.
- Run tests selectively (only the files you touched, with a small worker count). Full test runs,
  production builds, dependency installs and preflight checks belong to CI, not to this machine.
- Heavy commands (test runners, linters, type checkers, du, git gc) run under `nice -n 10`.
- Do not install node_modules/.venv yourself and do not borrow them from other worktrees: take them
  from the shared base of the repo: `~/.claude/skills/agent-ops/scripts/agent-ops base link <your worktree>`.
  For pnpm repos this is an offline install from the base's store plus prepare (e.g. `nuxi prepare`)
  inside your worktree: real node_modules, no temporary configs or workarounds needed. "Store lacks
  packages": your branch adds dependencies, rerun with `--allow-online`; otherwise tell the coordinator
  (`base status`). In link mode (symlinks) the base is read-only: never copy or write into linked dirs.
- Created a worktree: register it right away:
  `~/.claude/skills/agent-ops/scripts/agent-ops worktrees register <path> --task <task> --by <your name/session>`
- After the MR/PR is merged: `git -C <main clone> worktree remove <path>` (without `--force`; if git
  refuses, leave it and report). Do not delete the local branch.
