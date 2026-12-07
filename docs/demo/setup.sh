#!/bin/bash
# Deterministic sandbox for the README recordings (docs/demo/*.tape): a throwaway home with two fake repos
# (~/web, ~/api) and worktrees in every interesting state, a config pointing agent-bay at them, and a fixture
# with fixed machine readings and processes (AGENT_BAY_DEMO_FIXTURE), so the GIFs never show the machine
# that renders them. env.sh sets HOME to the sandbox, so paths read ~/... on any machine.
#
#   docs/demo/setup.sh                      # (re)creates $AGENT_BAY_DEMO_DIR, default /tmp/agent-bay-demo
#   source /tmp/agent-bay-demo/.bay/env.sh  # then agent-bay ... works against the sandbox
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
scripts="$(cd "$here/../../scripts" && pwd -P)"
home="${AGENT_BAY_DEMO_DIR:-/tmp/agent-bay-demo}"
case "$home" in /tmp/*|/private/tmp/*|"${TMPDIR:-/nonexistent}"*) ;; *) echo "refusing to recreate $home (not under /tmp)" >&2; exit 1 ;; esac
rm -rf "$home"
mkdir -p "$home"
home="$(cd "$home" && pwd -P)"          # git records real paths (/tmp is /private/tmp on macOS)
demo="$home"                            # the clones live right in the sandbox home: short ~/... paths
bay="$home/.bay"
mkdir -p "$bay/origin" "$bay/state"
export GIT_AUTHOR_NAME=demo GIT_AUTHOR_EMAIL=demo@example.com GIT_COMMITTER_NAME=demo GIT_COMMITTER_EMAIL=demo@example.com
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
g() { git -C "$1" "${@:2}" >/dev/null 2>&1; }
ago() { local t=$(( $(date +%s) - $1 * 86400 )); export GIT_AUTHOR_DATE="@$t +0000" GIT_COMMITTER_DATE="@$t +0000"; }

repo() {   # repo <name>: bare origin + main clone with one commit
  git init -q --bare -b main "$bay/origin/$1.git"
  git clone -q "$bay/origin/$1.git" "$demo/$1" 2>/dev/null
  printf 'node_modules/\n.venv/\n.env\n' > "$demo/$1/.gitignore"
  echo "# $1" > "$demo/$1/README.md"
  ago 9
  g "$demo/$1" add . && g "$demo/$1" commit -m init && g "$demo/$1" push -u origin main
}
wt() {     # wt <repo> <task>: worktree <repo>-wt-<task> on feature/<task>
  g "$demo/$1" worktree add -b "feature/$2" "$demo/$1-wt-$2"
}
commit() { # commit <dir> <file> <days ago>
  ago "$3"
  echo "$2" > "$1/$2" && g "$1" add . && g "$1" commit -m "$2"
}
merge() {  # merge <repo> <task>: push the branch and fast-forward main to it
  g "$demo/$1-wt-$2" push -u origin "feature/$2"
  g "$demo/$1" merge -q --ff-only "feature/$2" && g "$demo/$1" push origin main
}

repo web
repo api

wt web ABC-77;  commit "$demo/web-wt-ABC-77" cart.ts 6;      merge web ABC-77    # merged: safe to remove
wt api ABC-88;  commit "$demo/api-wt-ABC-88" orders.py 4;    merge api ABC-88    # merged: safe to remove
wt web ABC-120; echo wip > "$demo/web-wt-ABC-120/checkout.ts"                   # uncommitted changes
wt web ABC-131; commit "$demo/web-wt-ABC-131" search.ts 3                        # never pushed
wt api ABC-140; commit "$demo/api-wt-ABC-140" auth.py 5;     merge api ABC-140   # merged, but holds .env
echo "TOKEN=demo" > "$demo/api-wt-ABC-140/.env"
wt web ABC-150; commit "$demo/web-wt-ABC-150" profile.ts 0                       # an agent works here now
g "$demo/web-wt-ABC-150" push -u origin feature/ABC-150
g "$demo/web" fetch -q origin && g "$demo/api" fetch -q origin

cat > "$bay/config.toml" <<CFG
[general]
config_version = 2
lang = "en"
state_dir = "$bay/state"

[worktrees]
roots = ["$demo"]
task_pattern = "ABC-\\\\d+"
CFG

# Everything except the worktree an agent is busy in was last touched days ago.
python3 - "$demo" <<'PY'
import os, sys, time
demo = sys.argv[1]
now = time.time()
ages = {"web-wt-ABC-77": 6, "api-wt-ABC-88": 4, "web-wt-ABC-120": 2, "web-wt-ABC-131": 3, "api-wt-ABC-140": 5,
        "web": 1, "api": 1}
def backdate(top, days):
    t = now - days * 86400
    for d, dirs, files in os.walk(top):
        for n in files + dirs:
            os.utime(os.path.join(d, n), (t, t), follow_symlinks=False)
    os.utime(top, (t, t))
for name, days in ages.items():
    backdate(os.path.join(demo, name), days)
for repo in ("web", "api"):                      # the worktrees' git dirs live in the main clone
    for name in os.listdir(os.path.join(demo, repo, ".git", "worktrees")):
        if not name.endswith("ABC-150"):
            backdate(os.path.join(demo, repo, ".git", "worktrees", name), ages.get(name, 3))
PY

cat > "$bay/fixture.json" <<FIX
{
  "cpus": 10,
  "load": [4.1, 3.8, 3.2],
  "memory": {"free_pct": 31, "total_gb": 32.0, "swap_used_mb": 512},
  "disk_free_gb": 180.4,
  "processes": [
    {"pid": 4242, "ppid": 1, "cpu": 38.5, "rss_kb": 901000, "args": "claude", "cwd": "$demo"},
    {"pid": 4250, "ppid": 4242, "cpu": 23.0, "rss_kb": 330000, "args": "node mcp-server.js", "cwd": "$demo"},
    {"pid": 5101, "ppid": 4242, "cpu": 96.0, "rss_kb": 1520000, "args": "node vitest run src/profile --maxWorkers=2", "cwd": "$demo/web-wt-ABC-150"},
    {"pid": 5102, "ppid": 5101, "cpu": 46.0, "rss_kb": 790000, "args": "node vitest worker", "cwd": "$demo/web-wt-ABC-150"},
    {"pid": 5200, "ppid": 1, "cpu": 61.5, "rss_kb": 880000, "args": "codex", "cwd": "$demo/api"},
    {"pid": 5201, "ppid": 5200, "cpu": 40.2, "rss_kb": 1210000, "args": "python -m pytest tests/unit", "cwd": "$demo/api"},
    {"pid": 5300, "ppid": 1, "cpu": 12.4, "rss_kb": 640000, "args": "node nuxt dev", "cwd": "$demo/web"},
    {"pid": 5400, "ppid": 1, "cpu": 4.1, "rss_kb": 210000, "args": "tsc --watch", "cwd": "$demo/web-wt-ABC-120"}
  ],
  "sizes_kb": {"web": 2306867, "api": 524288, "web-wt-ABC-77": 851968, "api-wt-ABC-88": 312000,
               "web-wt-ABC-120": 913408, "web-wt-ABC-131": 868352, "api-wt-ABC-140": 297000,
               "web-wt-ABC-150": 942080}
}
FIX

cat > "$bay/env.sh" <<ENV
export AGENT_BAY_CONFIG="$bay/config.toml"
export AGENT_BAY_DEMO_FIXTURE="$bay/fixture.json"
export PATH="$scripts:$here:\$PATH"
export PS1='\$ '
export HOME="$home"
cd ~
ENV

# Who created which worktree (two are left unregistered on purpose).
. "$bay/env.sh"
for x in "web-wt-ABC-77 claude-1" "api-wt-ABC-88 codex" "web-wt-ABC-120 claude-2" "api-wt-ABC-140 codex" \
         "web-wt-ABC-150 claude-1"; do
  set -- $x
  agent-bay worktrees register "$demo/$1" --task "${1##*-wt-}" --by "$2" >/dev/null
done

echo "sandbox: $demo"
echo "use it:  source $bay/env.sh"
