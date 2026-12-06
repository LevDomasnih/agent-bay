"""How many more agents fit on this machine, and who is using it."""
import json
import os
import re
import time
from pathlib import Path

from agent_ops import config, sysinfo
from agent_ops.util import rel, root_of, tilde, wt_dirs

LIMITERS = ("cpu", "memory", "disk", "swap", "memory_pressure")


def compute_slots(m, c):
    """Pure verdict from metrics m and the [capacity] settings c.

    Returns {"slots", "limiter", "state", "per_resource"}; state is "available", "full" or
    "overloaded" (the machine already lags: active swap with little free RAM, or memory PSI)."""
    load = max(m["load1"], m["load5"])  # a short pause must not fool us
    cpu = max(0, int((m["cpus"] * float(c["cpu_usable_fraction"]) - load) / float(c["cpu_per_agent"])))
    mem = max(0, int((m["mem_free_pct"] - c["mem_reserve_pct"]) // c["mem_pct_per_agent"]))
    disk = max(0, int((m["disk_free_gb"] - c["disk_reserve_gb"]) // c["disk_gb_per_agent"]))
    slots, limiter = cpu, "cpu"
    if mem < slots:
        slots, limiter = mem, "memory"
    if disk < slots:
        slots, limiter = disk, "disk"
    state = "available"
    if m["swap_used_mb"] > c["swap_limit_mb"] and m["mem_free_pct"] < c["swap_min_free_pct"]:
        slots, limiter, state = 0, "swap", "overloaded"
    elif m.get("psi_some_avg10") is not None and m["psi_some_avg10"] > float(c["psi_some_limit"]):
        slots, limiter, state = 0, "memory_pressure", "overloaded"
    slots = max(0, min(slots, int(c["max_agents"])))
    if slots == 0 and state == "available":
        state = "full"
    return {"slots": slots, "limiter": limiter, "state": state,
            "per_resource": {"cpu": cpu, "memory": mem, "disk": disk}}


def metrics():
    S = config.get()
    l1, l5, l15 = sysinfo.loadavg()
    mem = sysinfo.memory()
    return {"cpus": sysinfo.cpu_count(), "load1": round(l1, 2), "load5": round(l5, 2), "load15": round(l15, 2),
            "mem_free_pct": mem["free_pct"], "mem_total_gb": mem["total_gb"],
            "swap_used_mb": mem["swap_used_mb"], "psi_some_avg10": mem.get("psi_some_avg10"),
            "psi_full_avg10": mem.get("psi_full_avg10"),
            "disk_path": S.disk_path(), "disk_free_gb": sysinfo.disk_free_gb(S.disk_path())}


# --------------------------------------------------------------------------------------------
# who loads the machine
# --------------------------------------------------------------------------------------------
_root_cache = {}


def repo_root_of(path):
    """Worktree/repo root (dir with .git) under a configured root for a path, else None."""
    path = str(path)
    root = root_of(path)
    if root is None:
        return None
    chain, cur = [], Path(path)
    while True:
        s = str(cur)
        if s in _root_cache:
            res = _root_cache[s]
            break
        if cur == root or s == "/":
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


APP_IN_ARGS = re.compile(r"/([^/]+)\.app/")


def _path_in_args():
    roots = config.get().roots
    if not roots:
        return re.compile(r"(?!)")
    return re.compile("(?:" + "|".join(re.escape(str(r)) for r in roots) + r")/[^\s'\"=:,]+")


def owner_of(pid, procs, cwds, path_re, depth=0):
    info = procs.get(pid)
    if not info:
        return None
    m = path_re.search(info["args"])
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
        o = owner_of(info["ppid"], procs, cwds, path_re, depth + 1)
        if o and not o.startswith("["):
            return o
    if depth:
        return None
    # A Claude Code session (its tools and node children) without a project cwd: name it by session pid
    cur, hops = pid, 0
    while cur in procs and hops < 10:
        a = procs[cur]["args"]
        if "/claude-code/" in a or os.path.basename(a.split()[0] if a else "") == "claude":
            return f"[claude-code pid {cur} @ {tilde(cwds.get(cur, ''))}]"
        cur, hops = procs[cur]["ppid"], hops + 1
    if cwd in {str(r) for r in config.get().roots}:
        return "[" + tilde(cwd) + "]"
    m = APP_IN_ARGS.search(info["args"])
    if m:
        return "[" + m.group(1) + ".app]"
    exe = info["args"].split()[0] if info["args"] else "?"
    return "[" + os.path.basename(exe) + "]"


def short_cmd(args, width=60):
    a = tilde(args) if args.startswith("/") else args.replace(str(Path.home()), "~")
    return a if len(a) <= width else a[: width - 1] + "…"


def consumers(top=8):
    """Top processes by CPU and RSS, and per-owner totals (repo/worktree, session or app)."""
    procs, cwds = sysinfo.process_table(), sysinfo.process_cwds()
    path_re = _path_in_args()
    me = os.getpid()
    for p in procs.values():
        p["owner"] = owner_of(p["pid"], procs, cwds, path_re) or "?"
    live = [p for p in procs.values() if p["pid"] != me]

    def row(p):
        return {"pid": p["pid"], "cpu_pct": round(p["cpu"], 1), "rss_mb": round(p["rss_kb"] / 1024),
                "owner": p["owner"], "command": short_cmd(p["args"])}

    groups = {}
    for p in live:
        g = groups.setdefault(p["owner"], {"owner": p["owner"], "cpu_pct": 0.0, "rss_kb": 0, "processes": 0})
        g["cpu_pct"] += p["cpu"]
        g["rss_kb"] += p["rss_kb"]
        g["processes"] += 1
    by_cpu = sorted(groups.values(), key=lambda g: -g["cpu_pct"])[:top]
    by_rss = [g for g in sorted(groups.values(), key=lambda g: -g["rss_kb"]) if g not in by_cpu][: max(0, top - 4)]
    owners = [{"owner": g["owner"], "cpu_pct": round(g["cpu_pct"], 1), "rss_gb": round(g["rss_kb"] / 1048576, 1),
               "processes": g["processes"]} for g in by_cpu + by_rss]
    return {"top_cpu": [row(p) for p in sorted(live, key=lambda x: -x["cpu"])[:top]],
            "top_memory": [row(p) for p in sorted(live, key=lambda x: -x["rss_kb"])[:top]],
            "owners": owners}


def measure(with_procs=True, top=8):
    S = config.get()
    m = metrics()
    v = compute_slots(m, S.c)
    res = dict(v, platform=sysinfo.platform_name(), metrics=m, worktree_dirs=len(wt_dirs()),
               node_processes=sysinfo.count_named("node"), ts=time.time(),
               measured_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    if with_procs:
        res.update(consumers(top))
    return res


def cached_measure(ttl):
    """A snapshot without the process list, shared between sessions for ttl seconds."""
    S = config.get()
    path = S.state / "capacity.json"
    try:
        data = json.loads(path.read_text())
        if time.time() - data.get("ts", 0) < ttl:
            return data
    except (OSError, ValueError):
        pass
    data = measure(with_procs=False)
    try:
        S.state.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"capacity.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)
    except OSError:
        pass
    return data
