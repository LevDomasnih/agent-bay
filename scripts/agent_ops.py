#!/usr/bin/env python3
"""agent-ops: machine capacity for parallel coding agents and git worktree hygiene.

Subcommands:
  capacity                          how many more agents fit + who loads the machine
  worktrees inventory [--json]      table of all worktrees with MR state, sizes, classes
  worktrees register <path> --task ABC-123 --by <who>
  worktrees cleanup [--apply]       dry run by default; --apply removes only safe worktrees
  base sync <name> | link <worktree> | unlink <worktree> | status
                                    shared per-repo base for node_modules/.nuxt/...

Standard library only. Settings: ~/.config/agent-ops/config.toml (or $AGENT_OPS_CONFIG) and
AGENT_OPS_<SECTION>_<KEY> environment variables. The GitLab token (GITLAB_TOKEN or macOS
Keychain) is kept in memory only and never printed.
"""
import argparse
import concurrent.futures as cf
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path.home()

# --------------------------------------------------------------------------------------------
# config: defaults < config file < AGENT_OPS_<SECTION>_<KEY> environment variables
# --------------------------------------------------------------------------------------------
DEFAULTS = {
    "worktrees": {
        "roots": ["~/projects"],          # scanned for git clones (depth 4)
        "extra_probe_paths": ["/tmp", "/private/tmp", "/private/var/folders"],
        "marker": "-wt-",                 # dirs named like <repo>-wt-<task> are worktree dirs
        "stale_hours": 24.0,              # recent git metadata or tracked-file mtime = still in use
        "forgotten_hours": 72.0,
        "ignored_dirty": ["node_modules", ".nuxt"],
        # Ignored files with other names (.env, .vault-pass, *.tfstate, ...) block removal:
        # `git worktree remove` deletes ignored files silently, even without --force.
        "safe_ignored": ["node_modules", ".nuxt", ".output", "dist", ".turbo", "__pycache__", ".venv"],
        "task_pattern": "",               # regex; register warns when --task does not match
        "protect": [],                    # paths/globs cleanup never removes (and anything under them)
        "link_scan_depth": 3,             # how deep to look for symlinks inside each worktree
        "git_workers": 6,
    },
    "gitlab": {
        "api_url": "",                    # e.g. https://gitlab.example.com/api/v4
        "host": "",                       # e.g. gitlab.example.com; empty = MR checks off
        "keychain_service": "",           # macOS Keychain generic password with the token
        "token_env": "GITLAB_TOKEN",
        "mr_cache_ttl": 900,
        "http_workers": 8,
    },
    "capacity": {
        "cpu_per_agent": 1.5,             # cores
        "cpu_usable_fraction": 0.9,
        "mem_pct_per_agent": 8,           # % of RAM
        "mem_reserve_pct": 15,
        "disk_gb_per_agent": 2,
        "disk_reserve_gb": 25,            # below that nothing new starts
        "swap_limit_mb": 6144,            # swap above this ...
        "swap_min_free_pct": 25,          # ... with free memory below this = already lagging
        "max_agents": 10,
    },
    "general": {
        "decider": "владельца",           # «на решение <decider>» in cleanup output
        "state_dir": "~/.claude/agent-ops",
    },
}
# [bases.<name>]: one always-fresh worktree per repo that working copies borrow node_modules etc. from
BASE_DEFAULTS = {
    "repo": "",                           # main clone of the repo (required)
    "dir": "",                            # default ~/.cache/agent-ops/bases/<name>
    "ref": "origin/main",
    "submodules": True,
    "links": ["node_modules"],            # what `base link` symlinks into a working copy
    "hash_files": [],                     # commands rerun only when these files or the settings change
    "commands": [],                       # run in the base under nice, in order
    "env": [],                            # extra environment for commands, "KEY=value"
}
CONFIG_PATH = Path(os.environ.get("AGENT_OPS_CONFIG") or (HOME / ".config" / "agent-ops" / "config.toml")).expanduser()


def _parse_toml_min(text):
    """Tiny TOML subset (sections, strings, numbers, bools, one-line arrays) for Python < 3.11."""
    out, cur = {}, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"\[([A-Za-z0-9_.-]+)\]", line)
        if m:
            cur = out
            for part in m.group(1).split("."):
                cur = cur.setdefault(part, {})
            continue
        m = re.fullmatch(r"([A-Za-z0-9_-]+)\s*=\s*(.+)", line)
        if not m:
            continue
        k, v = m.group(1), m.group(2)
        if v[:1] in "\"'":
            mm = re.match(r"([\"'])(.*?)(?<!\\)\1", v)
            v = mm.group(0) if mm else v
        elif v[:1] == "[":
            v = v[: v.find("]") + 1]
        else:
            v = v.split("#", 1)[0].strip()
        try:
            val = json.loads(v.replace("'", '"')) if v[:1] in "[\"'" else \
                (v == "true") if v in ("true", "false") else (float(v) if "." in v else int(v))
        except ValueError:
            continue
        (cur if cur is not None else out)[k] = val
    return out


def _coerce(raw, default):
    if isinstance(default, bool):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(default, int):
        return int(raw)
    if isinstance(default, float):
        return float(raw)
    if isinstance(default, list):
        return [x for x in re.split(r"[,:]", raw) if x.strip()] if raw.strip() else []
    return raw


def load_config():
    cfg = {s: dict(v) for s, v in DEFAULTS.items()}
    cfg["bases"] = {}
    try:
        text = CONFIG_PATH.read_text()
    except OSError:
        text = None
    if text is not None:
        try:
            import tomllib
            data = tomllib.loads(text)
        except ImportError:
            data = _parse_toml_min(text)
        except ValueError as e:
            print(f"agent-ops: ошибка в {CONFIG_PATH}: {e}", file=sys.stderr)
            sys.exit(2)
        for name, b in (data.get("bases") or {}).items():
            if isinstance(b, dict):
                cfg["bases"][name] = dict(BASE_DEFAULTS, **{k: v for k, v in b.items() if k in BASE_DEFAULTS})
        for s, vals in data.items():
            if s in DEFAULTS and isinstance(vals, dict):
                for k, v in vals.items():
                    if k in cfg[s]:
                        cfg[s][k] = v
    for s, vals in cfg.items():
        if s == "bases":
            continue
        for k in list(vals):
            env = os.environ.get(f"AGENT_OPS_{s.upper()}_{k.upper()}")
            if env is not None:
                try:
                    vals[k] = _coerce(env, DEFAULTS[s][k])
                except ValueError:
                    print(f"agent-ops: не разобрал AGENT_OPS_{s.upper()}_{k.upper()}", file=sys.stderr)
    return cfg


CFG = load_config()
W, G, C = CFG["worktrees"], CFG["gitlab"], CFG["capacity"]


def _abs(p):
    return Path(os.path.expanduser(str(p))).absolute()


ROOTS = [_abs(p) for p in W["roots"]]
BASES = {}
for _n, _b in CFG["bases"].items():
    _b["dir"] = str(_abs(_b["dir"] or f"~/.cache/agent-ops/bases/{_n}"))
    _b["repo"] = str(_abs(_b["repo"])) if _b["repo"] else ""
    BASES[_n] = _b
BASE_DIRS = {os.path.realpath(b["dir"]): n for n, b in BASES.items()}
STATE = _abs(CFG["general"]["state_dir"])
REGISTRY = STATE / "worktrees.jsonl"
MR_CACHE = STATE / "mr-cache.json"
INVENTORY_JSON = STATE / "inventory.json"
GITLAB_HOST = G["host"] or (urllib.parse.urlparse(G["api_url"]).hostname or "")
GITLAB_API = (G["api_url"] or (f"https://{GITLAB_HOST}/api/v4" if GITLAB_HOST else "")).rstrip("/")
MR_ENABLED = bool(GITLAB_HOST)
KEYCHAIN_SERVICE = G["keychain_service"]
STALE_HOURS = float(W["stale_hours"])
FORGOTTEN_HOURS = float(W["forgotten_hours"])
MR_CACHE_TTL = int(G["mr_cache_ttl"])
GIT_WORKERS = int(W["git_workers"])
HTTP_WORKERS = int(G["http_workers"])
IGNORED_DIRTY = tuple(W["ignored_dirty"])
SAFE_IGNORED = tuple(W["safe_ignored"])
MARKER = W["marker"]
PROTECT = [str(_abs(x)).rstrip("/") for x in W["protect"]]
LINK_SCAN_DEPTH = int(W["link_scan_depth"])
DECIDER = CFG["general"]["decider"]
DEFAULT_REF_LABEL = "origin/<default>"
# Only these locations are probed (git status, du, stat). Worktrees elsewhere, e.g. in ~/Documents,
# sit behind macOS privacy prompts (TCC): git there blocks waiting for a permission dialog.
PROBE_PREFIXES = tuple(str(r) + "/" for r in ROOTS) + \
    tuple(str(_abs(p)).rstrip("/") + "/" for p in W["extra_probe_paths"]) + \
    tuple(d + "/" for d in BASE_DIRS)


def base_of_path(p):
    """Base name if p is a shared base dir (or inside one), else None."""
    for c in {str(p).rstrip("/"), os.path.realpath(str(p))}:
        for d, n in BASE_DIRS.items():
            if c == d or c.startswith(d + "/"):
                return n
    return None


def probe_ok(p):
    s = str(p)
    return s.startswith(PROBE_PREFIXES) or s.rstrip("/") in BASE_DIRS


def root_of(p):
    """The configured root containing path p, or None."""
    p = str(p)
    for r in ROOTS:
        if p.startswith(str(r) + "/"):
            return r
    return None


def tilde(p):
    p = str(p)
    h = str(HOME)
    return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p


def wt_dirs():
    return [d for r in ROOTS for d in r.glob(f"*{MARKER}*")] if MARKER else []


def real(p):
    return os.path.realpath(p) if probe_ok(p) else str(p)

GIT_ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C", GIT_OPTIONAL_LOCKS="0")


def sh(cmd, cwd=None, timeout=300):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           env=GIT_ENV, errors="replace")
        return p.returncode, p.stdout
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return 1, ""


def git(path, *args, timeout=120):
    return sh(["git", "-C", str(path), "--no-optional-locks", *args], timeout=timeout)


def rel(p):
    """Path relative to its root when there is a single root, else ~-shortened."""
    p = str(p)
    r = root_of(p)
    if r is not None and len(ROOTS) == 1:
        return p[len(str(r)) + 1:]
    return tilde(p)


def gb(kb):
    return round((kb or 0) / 1048576, 1)


def q(p):
    """Shell-quote a path for the printed commands."""
    p = str(p)
    return p if re.fullmatch(r"[A-Za-z0-9_./~@+-]+", p) else "'" + p.replace("'", "'\\''") + "'"


# --------------------------------------------------------------------------------------------
# capacity
# --------------------------------------------------------------------------------------------
def sysctl(name):
    return sh(["sysctl", "-n", name])[1].strip()


def mem_stats():
    """(free %, total GB, swap used MB). macOS: memory_pressure + sysctl; Linux: /proc/meminfo."""
    if sys.platform == "darwin":
        rc, mp = sh(["memory_pressure", "-Q"], timeout=30)
        m = re.search(r"free percentage:\s*(\d+)", mp)
        mem_free = int(m.group(1)) if m else 0
        total_gb = int(sysctl("hw.memsize") or 0) // 1073741824
        m = re.search(r"used = ([\d.]+)M", sysctl("vm.swapusage"))
        return mem_free, total_gb, (int(float(m.group(1))) if m else 0)
    info = {}
    try:
        for ln in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = ln.partition(":")
            info[k] = int(v.split()[0])
    except (OSError, ValueError, IndexError):
        return 0, 0, 0
    total = info.get("MemTotal", 0)
    free = 100 * info.get("MemAvailable", 0) // total if total else 0
    swap_mb = (info.get("SwapTotal", 0) - info.get("SwapFree", 0)) // 1024
    return free, total // 1048576, swap_mb


_root_cache = {}


def repo_root_of(path):
    """Worktree/repo root (dir with .git) under a configured root for a path, else None."""
    path = str(path)
    root = root_of(path)
    if root is None:
        return None
    p = Path(path)
    chain = []
    cur = p
    while True:
        s = str(cur)
        if s in _root_cache:
            res = _root_cache[s]
            break
        if cur == root or str(cur) == "/":
            res = None
            break
        chain.append(s)
        try:
            if (cur / ".git").exists():
                res = s
                break
        except OSError:
            pass
        cur = cur.parent
    for s in chain:
        _root_cache[s] = res
    if res is None:
        parts = Path(path).relative_to(root).parts
        return str(root / parts[0]) if parts else None
    return res


PATH_IN_ARGS = re.compile("(?:" + "|".join(re.escape(str(r)) for r in ROOTS) + r")/[^\s'\"=:,]+") \
    if ROOTS else re.compile(r"(?!)")
APP_IN_ARGS = re.compile(r"/([^/]+)\.app/")


def owner_of(pid, procs, cwds, depth=0):
    info = procs.get(pid)
    if not info:
        return None
    m = PATH_IN_ARGS.search(info["args"])
    if m:
        r = repo_root_of(m.group(0))
        if r:
            return rel(r)
    cwd = cwds.get(pid)
    if cwd and root_of(cwd):
        r = repo_root_of(cwd)
        if r:
            return rel(r)
    if depth < 8 and info["ppid"] not in (0, 1, pid):
        o = owner_of(info["ppid"], procs, cwds, depth + 1)
        if o and not o.startswith("["):
            return o
    if depth:
        return None
    # Claude Code session (its tools and node children) without a project cwd: name it by session pid
    cur, hops = pid, 0
    while cur in procs and hops < 10:
        a = procs[cur]["args"]
        if "/claude-code/" in a or os.path.basename(a.split()[0] if a else "") == "claude":
            return f"[claude-code pid {cur} @ {tilde(cwds.get(cur, ''))}]"
        cur, hops = procs[cur]["ppid"], hops + 1
    if cwd in {str(r) for r in ROOTS}:
        return "[" + tilde(cwd) + "]"
    m = APP_IN_ARGS.search(info["args"])
    if m:
        return "[" + m.group(1) + ".app]"
    exe = info["args"].split()[0] if info["args"] else "?"
    return "[" + os.path.basename(exe) + "]"


def process_table():
    rc, out = sh(["ps", "-Axo", "pid=,ppid=,pcpu=,rss=,args="])
    procs = {}
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 4:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
            pcpu, rss = float(parts[2]), int(parts[3])
        except ValueError:
            continue
        procs[pid] = {"pid": pid, "ppid": ppid, "cpu": pcpu, "rss_kb": rss,
                      "args": parts[4] if len(parts) > 4 else ""}
    cwds = {}
    rc, out = sh(["lsof", "-nP", "-w", "-d", "cwd", "-Fpn"], timeout=60)
    pid = None
    for line in out.splitlines():
        if line.startswith("p"):
            try:
                pid = int(line[1:])
            except ValueError:
                pid = None
        elif line.startswith("n") and pid is not None:
            cwds[pid] = line[1:]
    return procs, cwds


def short_cmd(args, width=60):
    a = args.replace(str(HOME), "~")
    return a if len(a) <= width else a[: width - 1] + "…"


def cmd_capacity(args):
    ncpu = (int(sysctl("hw.ncpu") or 0) if sys.platform == "darwin" else 0) or os.cpu_count() or 1
    l1, l5, _ = os.getloadavg()
    mem_free, mem_total_gb, swap_used_mb = mem_stats()
    try:
        disk_free_gb = shutil.disk_usage("/").free // 1073741824
    except OSError:
        disk_free_gb = 0
    worktrees = len(wt_dirs())
    node_procs = len(sh(["pgrep", "-x", "node"])[1].split())

    load = max(l1, l5)  # a short pause must not fool us
    cpu_slots = max(0, int((ncpu * float(C["cpu_usable_fraction"]) - load) / float(C["cpu_per_agent"])))
    mem_slots = max(0, int((mem_free - C["mem_reserve_pct"]) // C["mem_pct_per_agent"]))
    disk_slots = max(0, int((disk_free_gb - C["disk_reserve_gb"]) // C["disk_gb_per_agent"]))
    slots, limiter = cpu_slots, "CPU"
    if mem_slots < slots:
        slots, limiter = mem_slots, "память"
    if disk_slots < slots:
        slots, limiter = disk_slots, "диск"
    # Active swap above the limit with little free memory: the system already lags.
    if swap_used_mb > C["swap_limit_mb"] and mem_free < C["swap_min_free_pct"]:
        slots, limiter = 0, "своп"
    slots = min(slots, int(C["max_agents"]))

    print(f"можно +{slots} агентов (упор: {limiter})")
    print(f"cpu: load {l1:.2f}/{l5:.2f} (1м/5м) на {ncpu} ядер → {cpu_slots} | "
          f"память: свободно {mem_free}% из {mem_total_gb} ГБ → {mem_slots} | своп: {swap_used_mb} МБ | "
          f"диск: {disk_free_gb} ГБ свободно → {disk_slots}")
    print(f"worktree: {worktrees} | процессов node: {node_procs}")

    if not args.no_procs:
        procs, cwds = process_table()
        me = os.getpid()
        for p in procs.values():
            p["owner"] = owner_of(p["pid"], procs, cwds) or "?"
        live = [p for p in procs.values() if p["pid"] != me]
        n = args.top
        print(f"\nтоп-{n} по CPU:")
        for p in sorted(live, key=lambda x: -x["cpu"])[:n]:
            print(f"  {p['cpu']:6.1f}%  {p['rss_kb'] / 1024:7.0f} МБ  {p['owner'][:44]:<44}  {short_cmd(p['args'])}")
        print(f"\nтоп-{n} по памяти (RSS):")
        for p in sorted(live, key=lambda x: -x["rss_kb"])[:n]:
            print(f"  {p['rss_kb'] / 1024:7.0f} МБ  {p['cpu']:6.1f}%  {p['owner'][:44]:<44}  {short_cmd(p['args'])}")
        groups = {}
        for p in live:
            g = groups.setdefault(p["owner"], {"cpu": 0.0, "rss": 0, "n": 0})
            g["cpu"] += p["cpu"]
            g["rss"] += p["rss_kb"]
            g["n"] += 1
        print(f"\nчьё грузит (сумма по владельцу, топ-{n} по CPU, затем по памяти):")
        top_cpu = sorted(groups.items(), key=lambda kv: -kv[1]["cpu"])[:n]
        top_rss = [kv for kv in sorted(groups.items(), key=lambda kv: -kv[1]["rss"])
                   if kv not in top_cpu][: max(0, n - 4)]
        for name, g in top_cpu + top_rss:
            print(f"  {g['cpu']:6.1f}%  {g['rss'] / 1048576:5.1f} ГБ  {g['n']:4d} проц.  {name}")
    return 0 if slots > 0 else 1


# --------------------------------------------------------------------------------------------
# worktrees: discovery
# --------------------------------------------------------------------------------------------
SKIP_DIRS = {"node_modules", ".nuxt", ".output", "dist", "vendor", ".cache", "__pycache__", ".venv"}


def read_gitfile(p):
    try:
        txt = (Path(p) / ".git").read_text(errors="replace").strip()
    except OSError:
        return None
    if txt.startswith("gitdir:"):
        g = txt[len("gitdir:"):].strip()
        gp = Path(g) if os.path.isabs(g) else (Path(p) / g)
        return gp.resolve()
    return None


def main_of_gitdir(gitdir):
    """Main working tree for a linked worktree gitdir, or None (submodule / broken)."""
    if not gitdir or "/modules/" in str(gitdir) or not gitdir.exists():
        return None
    cd = gitdir / "commondir"
    try:
        common = Path(cd.read_text().strip())
        common = common if common.is_absolute() else (gitdir / common)
        common = common.resolve()
    except OSError:
        return None
    if common.name == ".git":
        return common.parent
    return None


def discover():
    """Return (mains, strays). strays: *<marker>* dirs that are not resolvable worktrees."""
    mains = set()
    strays = []

    def walk(d, depth):
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        for e in entries:
            if not e.is_dir(follow_symlinks=False) or e.name in SKIP_DIRS or e.name.startswith("."):
                continue
            p = Path(e.path)
            g = p / ".git"
            if g.is_dir():
                mains.add(p.resolve())
                continue
            if g.is_file():
                gd = read_gitfile(p)
                m = main_of_gitdir(gd)
                if m:
                    mains.add(m)
                elif (MARKER and MARKER in p.name) or depth == 1:
                    if not (gd and "/modules/" in str(gd)):
                        strays.append({"path": str(p), "kind": "broken",
                                       "gitdir": str(gd) if gd else None})
                continue
            if depth == 1 and MARKER and MARKER in p.name:
                strays.append({"path": str(p), "kind": "nongit"})
                continue
            if depth < 4:
                walk(p, depth + 1)

    for root in ROOTS:
        walk(root, 1)
    return sorted(mains), strays


def worktree_list(main):
    rc, out = git(main, "worktree", "list", "--porcelain")
    res, cur = [], None
    for line in out.splitlines():
        if line.startswith("worktree "):
            cur = {"path": line[9:], "flags": {}}
            res.append(cur)
        elif cur is None:
            continue
        elif line.startswith("HEAD "):
            cur["head"] = line[5:]
        elif line.startswith("branch "):
            cur["branch"] = line[7:].replace("refs/heads/", "", 1)
        elif line == "detached":
            cur["detached"] = True
        elif line == "bare":
            cur["bare"] = True
        elif line.startswith("locked"):
            cur["locked"] = line[6:].strip() or True
        elif line.startswith("prunable"):
            cur["prunable"] = line[8:].strip() or True
    return res


def project_path_from_url(url):
    url = url.strip()
    m = re.match(r"^(?:ssh://)?git@([^:/]+)[:/](.+?)(?:\.git)?/?$", url) or \
        re.match(r"^https?://(?:[^@/]+@)?([^/]+)/(.+?)(?:\.git)?/?$", url)
    if not m:
        return None, None
    return m.group(1), m.group(2)


def default_branch(main):
    rc, out = git(main, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if rc == 0 and out.strip():
        return out.strip()
    for b in ("origin/main", "origin/master"):
        if git(main, "rev-parse", "--verify", "-q", b)[0] == 0:
            return b
    return None


# --------------------------------------------------------------------------------------------
# worktrees: per-row facts
# --------------------------------------------------------------------------------------------
def safe_ignored(fp):
    parts = [x for x in fp.strip('"').rstrip("/").split("/") if x]
    return any(fnmatch.fnmatchcase(part, pat) for part in parts for pat in SAFE_IGNORED)


def scan_status(path):
    """(dirty lines, ignored entries outside safe_ignored) or (None, None) when git fails.
    Only names are collected, never contents."""
    rc, out = git(path, "status", "--porcelain", "--untracked-files=normal", "--ignored", timeout=180)
    if rc != 0:
        return None, None
    dirty, ignored = [], []
    for ln in out.splitlines():
        fp = ln[3:]
        if ln.startswith("!! "):
            if not safe_ignored(fp):
                ignored.append(fp.strip('"'))
            continue
        if any(part in IGNORED_DIRTY for part in re.split(r"[/ ]", fp.strip('"'))):
            continue
        dirty.append(ln)
    return dirty, ignored


def dirty_lines(path):
    return scan_status(path)[0]


def tracked_mtime(path):
    """Newest mtime among tracked files (someone editing without committing)."""
    rc, out = git(path, "ls-files", "-z", timeout=180)
    best = 0
    for fp in out.split("\0"):
        if not fp:
            continue
        try:
            best = max(best, int(os.lstat(os.path.join(path, fp)).st_mtime))
        except OSError:
            pass
    return best or None


def du_kb(path):
    rc, out = sh(["du", "-sk", str(path)], timeout=900)
    try:
        return int(out.split()[0])
    except (IndexError, ValueError):
        return None


def last_change(path, gitdir, dirty):
    ts = []
    rc, out = git(path, "log", "-1", "--format=%ct")
    if out.strip().isdigit():
        ts.append(int(out.strip()))
    cands = [Path(path), Path(path) / ".git"]
    if gitdir:
        cands += [gitdir, gitdir / "index", gitdir / "HEAD", gitdir / "logs" / "HEAD"]
    for ln in (dirty or [])[:200]:
        fp = ln[3:].strip('"').split(" -> ")[-1]
        cands.append(Path(path) / fp)
    for c in cands:
        try:
            ts.append(int(c.lstat().st_mtime))
        except OSError:
            pass
    return max(ts) if ts else None


def gitdir_of(path, is_main):
    if is_main:
        return Path(path) / ".git"
    return read_gitfile(path)


def facts(row, default_ref):
    p = row["path"]
    if not os.path.isdir(p):
        row["exists"] = False
        return row
    row["exists"] = True
    gd = gitdir_of(p, row["kind"] == "main")
    d, ign = scan_status(p)
    row["dirty"] = None if d is None else len(d)
    row["ignored_unsafe"] = ign
    row["dirty_sample"] = (d or [])[:5]
    if row.get("head"):
        rc, out = git(p, "rev-list", "--count", row["head"], "--not", "--remotes")
        row["unpushed"] = int(out.strip()) if out.strip().isdigit() else None
        if default_ref:
            row["in_default"] = git(p, "merge-base", "--is-ancestor", row["head"], default_ref)[0] == 0
    row["size_kb"] = du_kb(p)
    row["mtime"] = last_change(p, gd, d)
    row["links"] = scan_links(p)
    nm = Path(p) / "node_modules"
    if nm.is_dir() and not nm.is_symlink():
        row["nm_real"] = True
    return row


def link_target(link):
    """Where a symlink points, without touching targets outside the probed locations."""
    try:
        t = os.readlink(link)
    except OSError:
        return None
    t = os.path.normpath(os.path.join(os.path.dirname(link), t))
    return os.path.realpath(t) if probe_ok(t) else t


def scan_links(path, depth=None):
    """Symlinks inside a worktree (node_modules, .nuxt, .output, ...) down to directory depth `depth`.
    Does not descend into real dependency/build dirs or into nested repos/worktrees."""
    depth = LINK_SCAN_DEPTH if depth is None else depth
    out = []

    def walk(d, lvl):
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        for e in entries:
            if e.name == ".git":
                continue
            try:
                if e.is_symlink():
                    t = link_target(e.path)
                    if t:
                        out.append({"link": e.path, "target": t})
                elif lvl < depth and e.is_dir(follow_symlinks=False) and e.name not in SKIP_DIRS \
                        and not os.path.lexists(os.path.join(e.path, ".git")):
                    walk(e.path, lvl + 1)
            except OSError:
                pass

    walk(str(path), 1)
    return out


def link_donors(rows, fresh=False):
    """{worktree path: [paths whose symlinks point at it or inside it]}.
    fresh=True rescans the symlinks on disk instead of using the inventory snapshot."""
    cands = []
    for r in rows:
        if r["kind"] in ("main", "linked"):
            cands += [(real(r["path"]), r["path"]), (str(r["path"]).rstrip("/"), r["path"])]
    cands.sort(key=lambda x: -len(x[0]))  # most specific (nested worktree) first
    donors = {}
    for r in rows:
        if r["kind"] not in ("main", "linked"):
            continue
        if fresh:
            links = scan_links(r["path"]) if os.path.isdir(r["path"]) else []
        else:
            links = r.get("links") or []
        for ln in links:
            t = ln["target"]
            for prefix, owner in cands:
                if t == prefix or t.startswith(prefix + "/"):
                    if owner != r["path"]:
                        donors.setdefault(owner, set()).add(r["path"])
                    break
    return {d: sorted(v) for d, v in donors.items()}


def is_protected(path):
    if base_of_path(path):
        return True
    if not PROTECT:
        return False
    for c in {str(path).rstrip("/"), real(path).rstrip("/")}:
        for pat in PROTECT:
            if c == pat or c.startswith(pat + "/") or fnmatch.fnmatchcase(c, pat):
                return True
    return False


# --------------------------------------------------------------------------------------------
# GitLab
# --------------------------------------------------------------------------------------------
_token = None


_token_lock = threading.Lock()


def token():
    global _token
    with _token_lock:  # MR lookups run in threads: one Keychain query, not one per thread
        if _token is None:
            tok = os.environ.get(G["token_env"] or "GITLAB_TOKEN", "").strip()
            for attempt in range(3):
                if tok or not (KEYCHAIN_SERVICE and sys.platform == "darwin"):
                    break
                rc, out = sh(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"], timeout=30)
                tok = out.strip() if rc == 0 else ""
                if not tok:
                    time.sleep(1 + attempt)
            _token = tok
    return _token


def load_cache():
    try:
        return json.loads(MR_CACHE.read_text())
    except (OSError, ValueError):
        return {}


def save_cache(c):
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = MR_CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(c))
    tmp.replace(MR_CACHE)


def fetch_mr(project, branch):
    tok = token()
    if not tok:
        return {"state": "error", "error": "no GitLab token (env or Keychain)"}
    url = (f"{GITLAB_API}/projects/{urllib.parse.quote(project, safe='')}/merge_requests?"
           + urllib.parse.urlencode({"source_branch": branch, "state": "all", "per_page": 20,
                                     "order_by": "updated_at"}))
    req = urllib.request.Request(url, headers={"PRIVATE-TOKEN": tok})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                mrs = json.load(r)
            break
        except Exception as e:  # noqa: BLE001 - report, never leak headers
            err = type(e).__name__ + (f" {getattr(e, 'code', '')}" if hasattr(e, "code") else "")
            if attempt == 2:
                return {"state": "error", "error": err}
            time.sleep(1 + attempt)
    if not mrs:
        return {"state": "none"}

    def pick(states):
        for m in mrs:
            if m.get("state") in states:
                return m
        return None

    m = pick(("opened", "locked")) or pick(("merged",)) or pick(("closed",)) or mrs[0]
    st = "opened" if m.get("state") == "locked" else m.get("state")
    return {"state": st, "iid": m.get("iid"), "url": m.get("web_url"), "sha": m.get("sha"),
            "target": m.get("target_branch"), "count": len(mrs)}


def resolve_mrs(rows, use_cache=True):
    cache = load_cache() if use_cache else {}
    now = time.time()
    todo = {}
    for r in rows:
        if r.get("project") and r.get("branch") and not r.get("is_default_branch"):
            key = f"{r['project']}|{r['branch']}"
            c = cache.get(key)
            if c and now - c.get("ts", 0) < MR_CACHE_TTL and c["mr"].get("state") != "error":
                r["mr"] = c["mr"]
            else:
                todo.setdefault(key, []).append(r)
    if todo:
        with cf.ThreadPoolExecutor(HTTP_WORKERS) as ex:
            futs = {ex.submit(fetch_mr, *k.split("|", 1)): k for k in todo}
            for f in cf.as_completed(futs):
                k = futs[f]
                mr = f.result()
                cache[k] = {"ts": now, "mr": mr}
                for r in todo[k]:
                    r["mr"] = mr
        save_cache(cache)
    for r in rows:
        if "mr" not in r:
            if r.get("is_default_branch"):
                r["mr"] = {"state": "default-branch"}
            elif r.get("branch") and not r.get("project"):
                r["mr"] = {"state": "n/a"}
            else:
                r["mr"] = {"state": "none"} if r.get("branch") else {"state": "detached"}


# --------------------------------------------------------------------------------------------
# registry
# --------------------------------------------------------------------------------------------
def read_registry():
    recs = {}
    try:
        with REGISTRY.open() as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if r.get("path"):
                    p = r["path"]
                    recs[real(p) if probe_ok(p) and os.path.exists(p) else p] = r
    except OSError:
        pass
    return recs


def cmd_register(args):
    p = Path(args.path).expanduser()
    if not p.is_dir():
        print(f"нет каталога: {p}", file=sys.stderr)
        return 2
    p = p.resolve()
    rc, _ = git(p, "rev-parse", "--git-dir")
    if rc != 0:
        print(f"не git: {p}", file=sys.stderr)
        return 2
    rc, br = git(p, "symbolic-ref", "-q", "--short", "HEAD")
    rc2, url = git(p, "remote", "get-url", "origin")
    host, proj = project_path_from_url(url) if rc2 == 0 else (None, None)
    rc3, common = git(p, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = str(Path(common.strip()).parent) if rc3 == 0 and common.strip() else None
    pat = W["task_pattern"]
    if args.task and pat and not re.fullmatch(pat, args.task):
        print(f"предупреждение: задача «{args.task}» не подходит под шаблон {pat}", file=sys.stderr)
    rec = {"path": str(p), "repo": proj or (rel(main) if main else None), "main": main,
           "branch": br.strip() or None, "task": args.task, "by": args.by,
           "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "note": args.note}
    STATE.mkdir(parents=True, exist_ok=True)
    with REGISTRY.open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"записано: {rel(p)}  {rec['repo']}  {rec['branch'] or 'detached'}  {args.task or '-'}  {args.by}")
    return 0


# --------------------------------------------------------------------------------------------
# classification
# --------------------------------------------------------------------------------------------
DECISION_CLASSES = ("dirty", "ignored_files", "open_mr", "unpushed", "detached", "no_mr", "link_donor", "locked",
               "broken", "nongit", "external", "mr_unknown")
CLASS_RU = {
    "removable": "можно убрать",
    "recent": f"моложе {STALE_HOURS:g} ч — подождать",
    "busy": "открыт процессом — подождать",
    "dirty": "грязные",
    "ignored_files": "игнорируемые файлы (.env и т. п.)",
    "open_mr": "открытый MR",
    "unpushed": "неотправленные коммиты",
    "detached": "detached без MR",
    "no_mr": "ветка без MR, не в основной ветке",
    "link_donor": "донор симлинков для других",
    "protected": "защищён (worktrees.protect)",
    "base": "общая база (agent-ops base)",
    "locked": "locked",
    "broken": ".git ведёт в никуда",
    "nongit": f"не git (каталог *{MARKER}*)",
    "prunable": "каталога нет (prune)",
    "mr_unknown": "MR не узнали (ошибка API)",
    "external": "вне корней поиска и /tmp (не проверялся)",
    "main": "основной клон",
}


def classify(r, now, busy_paths, donors):
    if r["kind"] != "main" and base_of_path(r["path"]):
        return "base"
    if r["kind"] in ("nongit", "broken", "external"):
        return r["kind"]
    if r["kind"] == "main":
        return "main"
    if not r.get("exists"):
        return "prunable"
    if base_of_path(r["path"]):
        return "base"
    if is_protected(r["path"]):
        return "protected"
    # Anything other worktrees symlink into (node_modules, .nuxt, .output, ...) must stay first.
    if r["path"] in donors:
        return "link_donor"
    if r.get("locked"):
        return "locked"
    if r.get("dirty") is None or r.get("dirty"):
        return "dirty"
    if r.get("ignored_unsafe") is None or r.get("ignored_unsafe"):
        return "ignored_files"
    mrst = r["mr"].get("state")
    if r.get("detached"):
        return "detached"
    unp = r.get("unpushed")
    if unp:
        sha = r["mr"].get("sha")
        if sha and (sha == r.get("head") or
                    git(r["path"], "merge-base", "--is-ancestor", r["head"], sha)[0] == 0):
            r["unpushed_note"] = "HEAD совпадает с MR (ветку на сервере удалили после слияния)"
            unp = 0
    if unp is None or unp:
        return "unpushed"
    if mrst == "opened":
        return "open_mr"
    if mrst in ("merged", "closed") or r.get("in_default"):
        if r["path"] in busy_paths:
            return "busy"
        if r.get("mtime") and (now - r["mtime"]) < STALE_HOURS * 3600:
            return "recent"
        tm = tracked_mtime(r["path"])  # only for would-be candidates: stats every tracked file
        if tm:
            r["mtime"] = max(r.get("mtime") or 0, tm)
            if now - tm < STALE_HOURS * 3600:
                return "recent"
        return "removable"
    if mrst == "error":
        return "mr_unknown"
    return "no_mr"


def manual_command(r):
    p, m = q(r["path"]), q(r.get("main") or "")
    c = r["class"]
    mr = r.get("mr") or {}
    if c == "dirty":
        return (f"git -C {p} status --short   # посмотреть; выбросить правки: "
                f"git -C {m} worktree remove --force {p}")
    if c == "ignored_files":
        names = r.get("ignored_unsafe")
        if names is None:
            return f"git -C {p} status --ignored --short   # git status не прочитался"
        shown = ", ".join(names[:8]) + (f" и ещё {len(names) - 8}" if len(names) > 8 else "")
        return (f"# игнорируемые: {shown} — worktree remove удалит их молча; перенести нужное, "
                f"затем: git -C {m} worktree remove {p}")
    if c == "open_mr":
        return f"# MR !{mr.get('iid')} открыт {mr.get('url')}; после слияния: git -C {m} worktree remove {p}"
    if c == "unpushed":
        return (f"git -C {p} log --oneline -5 HEAD --not --remotes   # отправить: git -C {p} push -u origin HEAD; "
                f"или убрать (коммиты останутся в локальной ветке): git -C {m} worktree remove {p}")
    if c == "detached":
        note = "коммит уже в основной ветке" if r.get("in_default") else "коммита нет в основной ветке"
        return f"git -C {p} log --oneline -3   # {note}; убрать: git -C {m} worktree remove {p}"
    if c == "no_mr":
        return (f"# ветка {r.get('branch')} без MR; убрать (ветка останется локально): "
                f"git -C {m} worktree remove {p}")
    if c == "link_donor":
        deps = r.get("link_dependents", [])
        return (f"# на него ссылаются симлинками {len(deps)} worktree ({', '.join(rel(x) for x in deps[:3])}"
                f"{', …' if len(deps) > 3 else ''}); "
                f"после переноса: git -C {m} worktree remove {p}")
    if c == "locked":
        return f"git -C {m} worktree unlock {p} && git -C {m} worktree remove {p}"
    if c in ("broken", "nongit"):
        return f"ls -la {p}   # проверить; в корзину: trash {p}"
    if c == "mr_unknown":
        return "# повторить inventory --no-cache"
    if c == "external":
        return (f"# защищённая папка macOS, агент не заглядывал; проверить руками: git -C {p} status --short; "
                f"убрать: git -C {m} worktree remove {p}")
    return ""


def inventory(use_cache=True, quiet=False):
    t0 = time.time()
    missing = [str(r) for r in ROOTS if not r.is_dir()]
    if missing and not quiet:
        print(f"нет корней поиска: {', '.join(missing)} (worktrees.roots в {CONFIG_PATH})", file=sys.stderr)
    mains, strays = discover()
    rows = []
    main_meta = {}
    for mp in mains:
        rc, url = git(mp, "remote", "get-url", "origin")
        host, proj = project_path_from_url(url) if rc == 0 else (None, None)
        dref = default_branch(mp)
        main_meta[str(mp)] = {"project": proj if MR_ENABLED and host == GITLAB_HOST else None, "host": host,
                              "default_ref": dref, "repo": proj or rel(mp)}
        wl = worktree_list(mp)
        for i, w in enumerate(wl):
            if w.get("bare"):
                continue
            is_main = real(w["path"]) == os.path.realpath(mp)
            br = w.get("branch")
            kind = "main" if is_main else ("linked" if probe_ok(w["path"]) else "external")
            rows.append({
                "path": w["path"], "kind": kind, "main": str(mp),
                "repo": main_meta[str(mp)]["repo"], "project": main_meta[str(mp)]["project"],
                "branch": br, "detached": bool(w.get("detached")), "head": w.get("head"),
                "locked": w.get("locked"), "prunable": w.get("prunable"),
                "is_default_branch": bool(br and dref and br == dref.split("/", 1)[1]),
            })
    known = {real(r["path"]) for r in rows}
    for s in strays:
        if os.path.realpath(s["path"]) not in known:
            rows.append({"path": s["path"], "kind": s["kind"], "main": None, "repo": None,
                         "gitdir": s.get("gitdir")})
    for r in rows:
        r["holds"] = sum(1 for x in rows if x["kind"] == "linked" and x.get("main") == r["path"]) \
            if r["kind"] == "main" else 0

    if not quiet:
        print(f"найдено: основных клонов {len(mains)}, строк {len(rows)}; собираю git status/du…",
              file=sys.stderr)
    with cf.ThreadPoolExecutor(GIT_WORKERS) as ex:
        futs = []
        for r in rows:
            if r["kind"] == "external":
                continue
            if r["kind"] in ("main", "linked"):
                futs.append(ex.submit(facts, r, main_meta[r["main"]]["default_ref"]))
            else:
                r["exists"] = os.path.isdir(r["path"])
                futs.append(ex.submit(lambda rr: rr.update(size_kb=du_kb(rr["path"]),
                                                           mtime=last_change(rr["path"], None, [])) or rr, r))
        for f in cf.as_completed(futs):
            f.result()
    if not quiet:
        print(f"git/du готово за {time.time() - t0:.0f} с" + ("; спрашиваю GitLab…" if MR_ENABLED else ""), file=sys.stderr)
    resolve_mrs([r for r in rows if r["kind"] in ("linked", "external")], use_cache=use_cache)

    # Symlink donors: a worktree others link into (node_modules, .nuxt, ...) must not disappear first
    donors = link_donors(rows)
    for r in rows:
        if r["path"] in donors:
            r["link_dependents"] = donors[r["path"]]

    busy = busy_paths([r["path"] for r in rows if r["kind"] != "external"])
    now = time.time()
    for r in rows:
        r.setdefault("mr", {"state": "-"})
        r["busy"] = r["path"] in busy
        r["class"] = classify(r, now, busy, donors)
        r["age_h"] = round((now - r["mtime"]) / 3600, 1) if r.get("mtime") else None
        r["mtime_iso"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["mtime"])) if r.get("mtime") else None
        r["command"] = manual_command(r) if r["class"] in DECISION_CLASSES else ""

    reg = registry_report(rows, now)
    summary = summarize(rows, reg)
    data = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "roots": [str(r) for r in ROOTS], "mr_checks": MR_ENABLED,
            "elapsed_s": round(time.time() - t0), "summary": summary, "registry": reg, "rows": rows}
    STATE.mkdir(parents=True, exist_ok=True)
    INVENTORY_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    return data


def busy_paths(paths):
    rc, out = sh(["lsof", "-nP", "-w", "-d", "cwd", "-Fpn"], timeout=60)
    me = str(os.getpid())
    cwds, pid = [], None
    for ln in out.splitlines():
        if ln.startswith("p"):
            pid = ln[1:]
        elif ln.startswith("n") and pid != me:
            cwds.append(ln[1:])
    res = set()
    for p in paths:
        rp = os.path.realpath(p)
        for c in cwds:
            if c == rp or c.startswith(rp + "/") or c == p or c.startswith(p + "/"):
                res.add(p)
                break
    return res


def registry_report(rows, now):
    recs = read_registry()
    linked = {real(r["path"]): r for r in rows if r["kind"] == "linked" and r.get("exists")}
    deleted = [k for k in recs if probe_ok(k) and not os.path.exists(k)]
    unregistered = [r["path"] for k, r in linked.items() if k not in recs]
    forgotten = []
    for k, rec in recs.items():
        r = linked.get(k)
        if not r:
            continue
        r["registered"] = {kk: rec.get(kk) for kk in ("task", "by", "created")}
        if r["class"] in ("removable", "link_donor", "busy") or \
                ((r.get("age_h") or 0) > FORGOTTEN_HOURS and r["mr"].get("state") != "opened"):
            forgotten.append(r["path"])
    return {"records": len(recs), "deleted": deleted, "unregistered_count": len(unregistered),
            "unregistered": unregistered, "forgotten": forgotten}


def summarize(rows, reg):
    linked = [r for r in rows if r["kind"] == "linked"]
    by = {}
    for r in rows:
        c = by.setdefault(r["class"], {"count": 0, "kb": 0})
        c["count"] += 1
        c["kb"] += r.get("size_kb") or 0
    return {
        "linked": len(linked),
        "linked_gb": gb(sum(r.get("size_kb") or 0 for r in linked)),
        "mains": sum(1 for r in rows if r["kind"] == "main"),
        "mains_gb": gb(sum(r.get("size_kb") or 0 for r in rows if r["kind"] == "main")),
        "strays": sum(1 for r in rows if r["kind"] in ("nongit", "broken")),
        "wt_dirs": len(wt_dirs()),
        "classes": {k: {"count": v["count"], "gb": gb(v["kb"])} for k, v in by.items()},
    }


def print_summary(data, top=10):
    s = data["summary"]
    cl = s["classes"]
    print(f"worktree (linked): {s['linked']}, {s['linked_gb']} ГБ | каталогов *{MARKER}*: {s['wt_dirs']} | "
          f"основных клонов: {s['mains']} ({s['mains_gb']} ГБ) | не git/битых: {s['strays']}")
    order = ["removable", "recent", "busy", "dirty", "ignored_files", "open_mr", "unpushed", "no_mr", "detached",
             "link_donor", "protected", "base", "locked", "mr_unknown", "broken", "nongit", "external", "prunable", "main"]
    for k in order:
        if k in cl:
            print(f"  {CLASS_RU[k]:<34} {cl[k]['count']:4d}  {cl[k]['gb']:7.1f} ГБ")
    rg = data["registry"]
    print(f"реестр: записей {rg['records']}, без записи {rg['unregistered_count']}, "
          f"удалены с диска {len(rg['deleted'])}, забытые {len(rg['forgotten'])}")
    rows = [r for r in data["rows"] if r["kind"] != "main"]
    print(f"\nтоп-{top} по размеру (без основных клонов):")
    for r in sorted(rows, key=lambda x: -(x.get("size_kb") or 0))[:top]:
        print(f"  {gb(r.get('size_kb')):6.1f} ГБ  {r['class']:<10} {rel(r['path'])}  "
              f"[{r.get('branch') or ('detached' if r.get('detached') else '-')}, MR {r['mr'].get('state')}]")
    if not data.get("mr_checks"):
        print("\nMR-проверка выключена (gitlab.host не задан): «можно убрать» только если HEAD в основной ветке")
    print(f"\nJSON: {INVENTORY_JSON}  (за {data['elapsed_s']} с)")


def cmd_inventory(args):
    data = inventory(use_cache=not args.no_cache)
    if args.json:
        json.dump(data, sys.stdout, ensure_ascii=False, indent=1)
        print()
    else:
        print_summary(data, top=args.top)
        if args.table:
            print()
            for r in sorted(data["rows"], key=lambda x: (x["class"], x["path"])):
                print(f"{r['class']:<10} {gb(r.get('size_kb')):5.1f}G  {r.get('mtime_iso') or '-':<16} "
                      f"{'dirty' if r.get('dirty') else 'clean':<5} MR:{r['mr'].get('state'):<8} "
                      f"{r.get('branch') or ('detached' if r.get('detached') else '-'):<40.40} {rel(r['path'])}")
    return 0


# --------------------------------------------------------------------------------------------
# cleanup
# --------------------------------------------------------------------------------------------
def recheck(r, donors):
    """Re-verify right before removal; returns reason string if unsafe, else None.
    donors: link_donors(rows, fresh=True) taken right before the removal loop."""
    if not os.path.isdir(r["path"]):
        return "каталога уже нет"
    if is_protected(r["path"]):
        return "в worktrees.protect"
    if r["path"] in donors:
        return f"на него ссылаются симлинками: {', '.join(rel(x) for x in donors[r['path']][:3])}"
    d, ign = scan_status(r["path"])
    if d is None or d:
        return "стал грязным"
    if ign is None or ign:
        return "игнорируемые файлы: " + ", ".join((ign or ["?"])[:5])
    rc, head = git(r["path"], "rev-parse", "HEAD")
    head = head.strip()
    rc, out = git(r["path"], "rev-list", "--count", head, "--not", "--remotes")
    unp = int(out.strip()) if out.strip().isdigit() else None
    mr = fetch_mr(r["project"], r["branch"]) if r.get("project") and r.get("branch") \
        and not r.get("is_default_branch") else r["mr"]
    if unp:
        sha = mr.get("sha")
        if not (sha and (sha == head or git(r["path"], "merge-base", "--is-ancestor", head, sha)[0] == 0)):
            return f"неотправленных коммитов: {unp}"
    if unp is None:
        return "не удалось проверить неотправленные коммиты"
    in_def = False
    dref = default_branch(r["main"])
    if dref:
        in_def = git(r["path"], "merge-base", "--is-ancestor", head, dref)[0] == 0
    if mr.get("state") not in ("merged", "closed") and not in_def:
        return f"MR {mr.get('state')}"
    mt = max(last_change(r["path"], read_gitfile(r["path"]), []) or 0, tracked_mtime(r["path"]) or 0)
    if mt and time.time() - mt < STALE_HOURS * 3600:
        return f"менялся меньше {STALE_HOURS:g} ч назад"
    if busy_paths([r["path"]]):
        return "открыт процессом"
    return None


def cmd_cleanup(args):
    data = inventory(use_cache=not args.no_cache)
    rows = data["rows"]
    cand = [r for r in rows if r["class"] == "removable"]
    kb = sum(r.get("size_kb") or 0 for r in cand)
    prunable = [r for r in rows if r["class"] == "prunable"]
    print(f"{'УДАЛЕНИЕ' if args.apply else 'СУХОЙ ПРОГОН'}: убрать {len(cand)} worktree, освободится ~{gb(kb)} ГБ"
          f"; записей без каталога (prune): {len(prunable)}")
    for r in sorted(cand, key=lambda x: -(x.get("size_kb") or 0)):
        why = r["mr"].get("state") if r["mr"].get("state") in ("merged", "closed") else "в осн. ветке"
        print(f"  {gb(r.get('size_kb')):5.1f} ГБ  {why:<12} {r.get('age_h') or 0:6.0f} ч  {rel(r['path'])}")
    wait = [r for r in rows if r["class"] in ("recent", "busy")]
    if wait:
        print(f"\nподождать ({len(wait)}): моложе {STALE_HOURS:g} ч или открыт процессом")
        for r in wait:
            print(f"  {r['class']:<6} {rel(r['path'])}")
    prot = [r for r in rows if r["class"] == "protected"]
    if prot:
        print(f"\nзащищены worktrees.protect ({len(prot)}): " + ", ".join(rel(r["path"]) for r in prot[:10])
              + (" …" if len(prot) > 10 else ""))
    manual = [r for r in rows if r["class"] in DECISION_CLASSES]
    print(f"\nна решение {DECIDER} ({len(manual)}), команды не выполнялись:")
    for c in DECISION_CLASSES:
        grp = [r for r in manual if r["class"] == c]
        if not grp:
            continue
        print(f"\n## {CLASS_RU[c]} — {len(grp)}, {gb(sum(r.get('size_kb') or 0 for r in grp))} ГБ")
        for r in sorted(grp, key=lambda x: -(x.get("size_kb") or 0))[: args.limit]:
            print(f"  {rel(r['path'])}  ({gb(r.get('size_kb'))} ГБ, {r.get('mtime_iso') or '-'})")
            print(f"    {r['command']}")
        if len(grp) > args.limit:
            print(f"  … ещё {len(grp) - args.limit} (полный список: {INVENTORY_JSON}, поле command)")

    if not args.apply:
        print("\nсухой прогон: ничего не удалено. Удалить безопасные: agent-ops worktrees cleanup --apply")
        return 0

    removed, skipped, touched = [], [], set()
    fresh_donors = link_donors(rows, fresh=True)
    for r in cand:
        why = recheck(r, fresh_donors)
        if why:
            skipped.append((r["path"], why))
            print(f"пропуск {rel(r['path'])}: {why}")
            continue
        rc, out = sh(["git", "-C", r["main"], "worktree", "remove", r["path"]], timeout=900)
        if rc == 0:
            removed.append(r)
            touched.add(r["main"])
            print(f"удалён  {rel(r['path'])}")
        else:
            skipped.append((r["path"], "git worktree remove отказал"))
            print(f"отказ  {rel(r['path'])}: git worktree remove вернул {rc}")
    for m in touched | {r["main"] for r in prunable if r.get("main")}:
        git(m, "worktree", "prune")
    print(f"\nудалено {len(removed)}, освобождено ~{gb(sum(r.get('size_kb') or 0 for r in removed))} ГБ, "
          f"пропущено {len(skipped)}; prune в {len(touched)} репо. Локальные ветки не тронуты.")
    return 0


# --------------------------------------------------------------------------------------------
# shared bases: one always-fresh detached worktree per repo; working copies symlink its
# node_modules/.nuxt/... instead of borrowing them from random worktrees
# --------------------------------------------------------------------------------------------
def base_conf(name):
    b = BASES.get(name)
    if not b:
        known = ", ".join(sorted(BASES)) or "нет ни одной"
        print(f"нет базы «{name}» в [bases.*] {CONFIG_PATH} (есть: {known})", file=sys.stderr)
        return None
    if not b["repo"] or not os.path.isdir(os.path.join(b["repo"], ".git")):
        print(f"bases.{name}.repo — не основной клон git: {b['repo'] or '(пусто)'}", file=sys.stderr)
        return None
    return b


def base_state_path(name, ext):
    return STATE / "bases" / f"{name}.{ext}"


def base_hash(b, d):
    import hashlib
    h = hashlib.sha256()
    h.update(json.dumps({k: b[k] for k in ("commands", "links", "hash_files", "env", "submodules")},
                        sort_keys=True).encode())
    for f in b["hash_files"]:
        h.update(f"\0{f}\0".encode())
        try:
            h.update((Path(d) / f).read_bytes())
        except OSError:
            h.update(b"<missing>")
    if b["submodules"] and (Path(d) / ".gitmodules").exists():
        h.update(git(d, "submodule", "status", "--recursive")[1].encode())
    return h.hexdigest()


def run_logged(cmd, cwd, env, log):
    """Run a shell command under nice, echo and log its output; return exit code."""
    log.write(f"\n$ {cmd}\n")
    log.flush()
    p = subprocess.Popen(["nice", "-n", "10", "/bin/sh", "-c", cmd], cwd=cwd, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    for line in p.stdout:
        sys.stdout.write(line)
        log.write(line)
    return p.wait()


def cmd_base_sync(args):
    import fcntl
    try:
        sys.stdout.reconfigure(line_buffering=True)  # live progress when piped to a log
    except AttributeError:
        pass
    b = base_conf(args.name)
    if not b:
        return 2
    d, repo, ref = b["dir"], b["repo"], b["ref"]
    (STATE / "bases").mkdir(parents=True, exist_ok=True)
    lock = open(base_state_path(args.name, "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(f"sync базы «{args.name}» уже идёт (блокировка {base_state_path(args.name, 'lock')})", file=sys.stderr)
        return 3
    t0 = time.time()
    remote, _, branch = ref.partition("/")
    if branch and not args.no_fetch:
        rc, _ = sh(["git", "-C", repo, "fetch", "--quiet", remote, branch], timeout=900)
        if rc != 0:
            print(f"git fetch {remote} {branch} в {tilde(repo)} не удался", file=sys.stderr)
            return 1
    rc, sha = git(repo, "rev-parse", "--verify", "-q", ref + "^{commit}")
    sha = sha.strip()
    if rc != 0 or not sha:
        print(f"нет {ref} в {tilde(repo)}", file=sys.stderr)
        return 1
    if not os.path.exists(d):
        Path(d).parent.mkdir(parents=True, exist_ok=True)
        rc, _ = sh(["git", "-C", repo, "worktree", "add", "--detach", d, sha], timeout=900)
        if rc != 0:
            print(f"git worktree add {tilde(d)} не удался", file=sys.stderr)
            return 1
        print(f"создана база {tilde(d)}")
    else:
        m = main_of_gitdir(read_gitfile(d))
        if not m or os.path.realpath(m) != os.path.realpath(repo):
            print(f"{tilde(d)} существует, но это не worktree {tilde(repo)}; не трогаю", file=sys.stderr)
            return 2
        # The base is machine-managed: tracked edits there are discarded, ignored files
        # (node_modules, .nuxt, ...) stay.
        rc, _ = git(d, "checkout", "-q", "--force", "--detach", sha, timeout=900)
        if rc != 0:
            print(f"checkout {sha[:10]} в {tilde(d)} не удался", file=sys.stderr)
            return 1
    if b["submodules"] and (Path(d) / ".gitmodules").exists():
        rc, _ = sh(["git", "-C", d, "submodule", "update", "--init", "--recursive", "--force"], timeout=1800)
        if rc != 0:
            print("git submodule update не удался", file=sys.stderr)
            return 1
    hsh = base_hash(b, d)
    try:
        prev = json.loads(base_state_path(args.name, "json").read_text())
    except (OSError, ValueError):
        prev = {}
    links_ok = all(os.path.lexists(os.path.join(d, x)) for x in b["links"])
    need = args.force or prev.get("hash") != hsh or not prev.get("ok") or not links_ok
    state = {"name": args.name, "dir": d, "repo": repo, "ref": ref, "sha": sha, "hash": hsh,
             "synced": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    ran = False
    if need and b["commands"]:
        why = ("--force" if args.force else "нет прошлого успешного запуска" if not prev.get("ok")
               else "нет " + ", ".join(x for x in b["links"] if not os.path.lexists(os.path.join(d, x)))
               if not links_ok else "поменялись lockfile/конфиг")
        print(f"подготовка базы ({why}): {len(b['commands'])} команд под nice")
        env = dict(os.environ)
        for kv in b["env"]:
            k, _, v = kv.partition("=")
            v = os.path.expandvars(v)  # "${TOKEN}" references keep secrets out of the config
            if "$" in v:
                print(f"внимание: в bases.{args.name}.env не раскрылась переменная для {k}", file=sys.stderr)
            env[k] = v
        with open(base_state_path(args.name, "log"), "w") as log:
            for c in b["commands"]:
                print(f"$ {c}")
                rc = run_logged(c, d, env, log)
                if rc != 0:
                    state.update(ok=False, failed=c, rc=rc)
                    base_state_path(args.name, "json").write_text(json.dumps(dict(prev, ok=False, last_error=state), indent=1))
                    print(f"команда упала (код {rc}): {c}; лог {base_state_path(args.name, 'log')}", file=sys.stderr)
                    return 1
        ran = True
    state.update(ok=True, prepared=ran or prev.get("prepared", False),
                 prepared_at=state["synced"] if ran else prev.get("prepared_at"))
    base_state_path(args.name, "json").write_text(json.dumps(state, indent=1))
    missing = [x for x in b["links"] if not os.path.lexists(os.path.join(d, x))]
    print(f"база {args.name}: {tilde(d)} на {ref} {sha[:10]}; "
          f"{'подготовка выполнена' if ran else 'подготовка не нужна (хэш тот же)'}; за {time.time() - t0:.0f} с")
    if missing:
        print(f"внимание: в базе нет {', '.join(missing)} — base link их не поставит", file=sys.stderr)
        return 1
    return 0


def base_for_worktree(wt, name=None):
    if name:
        return name, base_conf(name)
    rc, common = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = os.path.realpath(str(Path(common.strip()).parent)) if rc == 0 and common.strip() else None
    for n, b in BASES.items():
        if b["repo"] and main and os.path.realpath(b["repo"]) == main:
            return n, b
    print(f"для {tilde(wt)} нет базы: добавь [bases.<имя>] с repo = основной клон или укажи --base",
          file=sys.stderr)
    return None, None


def cmd_base_link(args):
    wt = os.path.realpath(os.path.expanduser(args.worktree))
    if not os.path.isdir(wt):
        print(f"нет каталога: {wt}", file=sys.stderr)
        return 2
    name, b = base_for_worktree(wt, args.base)
    if not b:
        return 2
    d = os.path.realpath(b["dir"])
    if wt == d or wt == os.path.realpath(b["repo"]):
        print("базу и основной клон не линкую", file=sys.stderr)
        return 2
    rc = 0
    for x in b["links"]:
        src, dst = os.path.join(d, x), os.path.join(wt, x)
        if not os.path.lexists(src):
            print(f"  нет {x} в базе — сначала: agent-ops base sync {name}", file=sys.stderr)
            rc = 1
            continue
        if os.path.islink(dst):
            old = link_target(dst)
            if old == os.path.realpath(src):
                print(f"  {x}: уже из базы")
                continue
            os.unlink(dst)
            print(f"  {x}: был симлинк на {tilde(old)}, заменён")
        elif os.path.lexists(dst):
            print(f"  {x}: в рабочей копии настоящий каталог/файл — не трогаю; убери сам и повтори "
                  f"(например: mv {q(dst)} {q(dst)}.old)", file=sys.stderr)
            rc = 1
            continue
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(src, dst)
        print(f"  {x} -> {tilde(src)}")
        if git(wt, "check-ignore", "-q", x)[0] != 0:
            print(f"  внимание: {x} не в .gitignore — worktree будет выглядеть грязным", file=sys.stderr)
    return rc


def cmd_base_unlink(args):
    wt = os.path.realpath(os.path.expanduser(args.worktree))
    names = {x for b in BASES.values() for x in b["links"]}
    n = 0
    for x in sorted(names):
        dst = os.path.join(wt, x)
        if os.path.islink(dst) and base_of_path(link_target(dst) or ""):
            os.unlink(dst)
            n += 1
            print(f"  снят {x}")
    print(f"снято симлинков на базы: {n}" + ("" if n else " (других не трогаю)"))
    return 0


def cmd_base_status(args):
    if not BASES:
        print(f"баз нет: добавь [bases.<имя>] в {CONFIG_PATH}")
        return 0
    for n, b in sorted(BASES.items()):
        try:
            st = json.loads(base_state_path(n, "json").read_text())
        except (OSError, ValueError):
            st = {}
        cur = git(b["dir"], "rev-parse", "HEAD")[1].strip()[:10] if os.path.isdir(b["dir"]) else "-"
        tip = git(b["repo"], "rev-parse", "--verify", "-q", b["ref"])[1].strip()[:10] if b["repo"] else "-"
        print(f"{n}: {tilde(b['dir'])}  HEAD {cur or '-'}  {b['ref']} {tip or '-'}  "
              f"sync {st.get('synced', '-')}  подготовка {st.get('prepared_at', '-')}  "
              f"{'ok' if st.get('ok') else 'НЕ готова'}  ссылки: {', '.join(b['links'])}")
    return 0


# --------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(prog="agent-ops", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capacity", help="сколько ещё агентов можно и кто грузит")
    c.add_argument("--top", type=int, default=8)
    c.add_argument("--no-procs", action="store_true", help="только вердикт, без процессов")
    c.set_defaults(fn=cmd_capacity)

    w = sub.add_parser("worktrees", help="инвентаризация, реестр и уборка worktree")
    ws = w.add_subparsers(dest="wcmd", required=True)
    i = ws.add_parser("inventory")
    i.add_argument("--json", action="store_true", help="полный JSON в stdout")
    i.add_argument("--table", action="store_true", help="плюс строка на каждый worktree")
    i.add_argument("--top", type=int, default=10)
    i.add_argument("--no-cache", action="store_true", help="не брать MR из кэша (15 мин)")
    i.set_defaults(fn=cmd_inventory)
    r = ws.add_parser("register")
    r.add_argument("path")
    r.add_argument("--task", help="задача, например ABC-123")
    r.add_argument("--by", default=os.environ.get("AGENT_NAME", "unknown"), help="сессия или агент")
    r.add_argument("--note")
    r.set_defaults(fn=cmd_register)
    cl = ws.add_parser("cleanup")
    cl.add_argument("--apply", action="store_true", help="удалить безопасные (без --force)")
    cl.add_argument("--limit", type=int, default=40, help="строк на класс в списке «на решение»")
    cl.add_argument("--no-cache", action="store_true")
    cl.set_defaults(fn=cmd_cleanup)

    bp = sub.add_parser("base", help="общая база на репо: node_modules/.nuxt для всех рабочих копий")
    bs = bp.add_subparsers(dest="bcmd", required=True)
    x = bs.add_parser("sync", help="fetch + checkout ref; install/prepare только если сменился хэш")
    x.add_argument("name")
    x.add_argument("--force", action="store_true", help="выполнить команды подготовки в любом случае")
    x.add_argument("--no-fetch", action="store_true")
    x.set_defaults(fn=cmd_base_sync)
    x = bs.add_parser("link", help="симлинки links из базы в рабочую копию")
    x.add_argument("worktree")
    x.add_argument("--base", help="имя базы, если не определяется по репо")
    x.set_defaults(fn=cmd_base_link)
    x = bs.add_parser("unlink", help="снять симлинки на базы")
    x.add_argument("worktree")
    x.set_defaults(fn=cmd_base_unlink)
    x = bs.add_parser("status")
    x.set_defaults(fn=cmd_base_status)

    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
