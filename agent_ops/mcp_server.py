"""MCP server (stdio): agent-ops as tools an agent can call. Needs `pip install 'agent-ops[mcp]'` (Python 3.10+).

stdout belongs to the protocol: everything here returns data, progress goes to stderr.
"""
import json
import sys
import threading
from typing import Any, List, Optional

from agent_ops import bases, capacity, config, providers, worktrees
from agent_ops.i18n import t
from agent_ops.util import gb

INSTRUCTIONS = """agent-ops reports machine capacity for parallel coding agents and keeps git worktrees tidy.

When to call what:
- Before starting one or more subagents or a heavy command (build, full test run, install): `capacity`.
  slots = how many more agents fit now; state "overloaded" means the machine already lags (swap or
  memory pressure): start nothing, finish or stop work listed in `owners` first.
- "The laptop is slow" / "who is using the machine": `capacity` and look at `owners` and `top_cpu`.
- After creating a worktree: `worktree_register` (path, task, by).
- Need node_modules/.venv in a fresh worktree: `base_status`, then `base_link` (never copy them from a
  neighbouring worktree). In install mode it is an offline install from the base's store plus prepare
  (e.g. nuxi prepare) inside the worktree; when it reports missing packages, `base_sync` (lockfile as in
  main) or `allow_online=true` (new dependencies in the branch). `base_sync` is heavy: only when
  capacity slots > 0.
- "Clean up worktrees": `worktree_cleanup` without apply (dry run), show the human the plan and the
  "decide" list; `apply=true, confirm=true` only after the human said yes.
Cleanup never uses --force, rechecks every candidate right before removal, keeps symlink donors,
protected paths, worktrees with ignored files (.env, ...) and anything touched in the last 24 h."""

_lock = threading.Lock()


def _err(msg):
    print(msg, file=sys.stderr)


def _refresh():
    config.reload(warn=_err)
    providers.reset()


def _row(r):
    mr = r.get("mr") or {}
    out = {"path": r["path"], "class": r["class"], "label": worktrees.class_label(r["class"]), "kind": r["kind"],
           "repo": r.get("repo"), "branch": r.get("branch"), "size_gb": gb(r.get("size_kb")),
           "age_h": r.get("age_h"), "dirty": r.get("dirty"), "unpushed": r.get("unpushed"), "busy": r.get("busy"),
           "mr": {k: mr.get(k) for k in ("state", "iid", "url") if mr.get(k) is not None}}
    for k in ("command", "registered", "link_dependents", "ignored_unsafe", "unpushed_note"):
        if r.get(k):
            out[k] = r[k]
    return out


def _inventory(max_age_seconds, fresh):
    data = None if fresh else worktrees.cached_inventory(max_age_seconds)
    return data or worktrees.inventory(use_cache=not fresh, progress=_err)


def build_server():
    try:
        from mcp.server import MCPServer as Server  # SDK 2.x
    except ImportError:
        from mcp.server.fastmcp import FastMCP as Server  # SDK 1.x
    mcp = Server("agent-ops", instructions=INSTRUCTIONS)

    @mcp.tool(name="capacity")
    def capacity_tool(top: int = 8, include_processes: bool = True) -> dict[str, Any]:
        """How many more agents fit on this machine right now.

        Returns slots (0 = start nothing), limiter (cpu | memory | disk | swap | memory_pressure),
        state (available | full | overloaded), metrics, and with include_processes the top processes
        and owners (repo/worktree or session) that use CPU and memory."""
        with _lock:
            _refresh()
            res = capacity.measure(with_procs=include_processes, top=top)
            res["summary"] = t("cap.verdict", n=res["slots"], lim=t("limiter." + res["limiter"]))
            return res

    @mcp.tool()
    def worktree_inventory(classes: Optional[List[str]] = None, max_age_seconds: int = 900, fresh: bool = False,
                           limit: int = 200) -> dict[str, Any]:
        """All git worktrees under the configured roots with class, size, MR/PR state and age.

        classes: keep only these classes, e.g. ["removable", "dirty", "open_mr"] (all classes:
        removable recent busy dirty ignored_files open_mr unpushed no_mr detached link_donor protected
        base locked mr_unknown broken nongit external prunable main).
        A scan takes minutes on big setups: an inventory younger than max_age_seconds is reused
        unless fresh=true."""
        with _lock:
            _refresh()
            data = _inventory(max_age_seconds, fresh)
            rows = [r for r in data["rows"] if not classes or r["class"] in classes]
            return {"generated": data["generated"], "from_cache": bool(data.get("from_cache")),
                    "providers": data.get("providers", []), "summary": data["summary"],
                    "registry": {k: v for k, v in data["registry"].items() if k != "unregistered"},
                    "rows": [_row(r) for r in rows[:limit]], "rows_total": len(rows)}

    @mcp.tool()
    def worktree_register(path: str, task: Optional[str] = None, by: str = "mcp",
                          note: Optional[str] = None) -> dict[str, Any]:
        """Record who created a worktree and for which task (call right after `git worktree add`)."""
        with _lock:
            _refresh()
            try:
                rec, warnings = worktrees.register(path, task=task, by=by, note=note)
            except ValueError as e:
                return {"ok": False, "error": str(e)}
            return {"ok": True, "record": rec, "warnings": warnings}

    @mcp.tool()
    def worktree_cleanup(apply: bool = False, confirm: bool = False, max_age_seconds: int = 0) -> dict[str, Any]:
        """Remove worktrees that are provably safe to remove. Dry run unless apply=true AND confirm=true.

        Show the dry-run plan to the human first; pass confirm=true only after they agreed.
        Applying always rescans, rechecks every candidate right before removal and runs
        `git worktree remove` without --force; local branches are kept."""
        with _lock:
            _refresh()
            if apply and not confirm:
                return {"applied": False, "error": t("mcp.need_confirm")}
            data = worktrees.inventory(progress=_err) if apply else _inventory(max_age_seconds, False)
            p = worktrees.plan(data)
            res = {"applied": False, "decider": config.get().decider or t("decider.default"),
                   "remove": [_row(r) for r in p["remove"]], "remove_gb": p["remove_gb"],
                   "prunable": len(p["prunable"]), "wait": [_row(r) for r in p["wait"]],
                   "protected": [r["path"] for r in p["protected"]],
                   "decide": {c: [_row(r) for r in rows] for c, rows in p["decide"].items()}}
            if apply:
                log = []
                res.update(worktrees.apply(data, log=log.append), applied=True, log=log)
            return res

    @mcp.tool()
    def base_status() -> dict[str, Any]:
        """Shared bases (one per repo): where they are, which commit, whether prepare succeeded."""
        with _lock:
            _refresh()
            return {"bases": bases.status(), "config": str(config.get().path)}

    def _captured(fn, *args, **kw):
        lines = []
        rc = fn(*args, out=lines.append, err=lambda m: lines.append("! " + m), **kw)
        return {"ok": rc == 0, "exit_code": rc, "output": lines[-200:]}

    @mcp.tool()
    def base_sync(name: str, force: bool = False, fetch: bool = True) -> dict[str, Any]:
        """Fetch and check out the base's ref; rerun prepare (install) only when hash files changed.
        Heavy when prepare runs: call when capacity slots > 0."""
        with _lock:
            _refresh()
            return _captured(bases.sync, name, force=force, fetch=fetch)

    @mcp.tool()
    def base_link(worktree: str, base: Optional[str] = None, allow_online: bool = False) -> dict[str, Any]:
        """Give a working copy the base's dependencies. Install mode: offline install from the base's
        package store plus the base's link_prepare (e.g. nuxi prepare) inside the working copy; with
        allow_online packages missing in the store come from the registry. Link mode: symlink the base's
        links (node_modules, .venv, ...); real directories are never replaced."""
        with _lock:
            _refresh()
            return _captured(bases.link, worktree, base, allow_online=allow_online)

    @mcp.tool()
    def base_unlink(worktree: str) -> dict[str, Any]:
        """Remove symlinks that point into a shared base from a working copy (other links stay). Install
        mode has nothing to remove: the dependency dirs go away with the worktree."""
        with _lock:
            _refresh()
            return _captured(bases.unlink, worktree)

    @mcp.resource("agent-ops://capacity", mime_type="application/json")
    def capacity_resource() -> str:
        """Current capacity verdict with the top consumers."""
        with _lock:
            _refresh()
            return json.dumps(capacity.measure(with_procs=True, top=5), ensure_ascii=False)

    @mcp.prompt()
    def before_launching_agents(count: str = "1") -> str:
        """Check whether the machine can take more agents before starting them."""
        return (f"Before starting {count} agent(s): call the agent-ops `capacity` tool. If slots is lower "
                "than the number you want, start only that many. If slots is 0 or state is overloaded, start "
                "nothing: tell the user which owners use the most CPU/memory and suggest what to stop.")

    @mcp.prompt()
    def clean_up_worktrees() -> str:
        """Safe worktree cleanup with a human in the loop."""
        return ("Call `worktree_cleanup` without apply. Show the user: how many worktrees would be removed and "
                "how many GB that frees, the 'wait' list, and the 'decide' groups with their ready commands "
                "(do not run those commands). Only if the user says yes, call it again with apply=true, "
                "confirm=true and report removed/skipped.")

    return mcp


def main():
    try:
        server = build_server()
    except ImportError:
        print(t("mcp.missing"), file=sys.stderr)
        return 2
    server.run()
    return 0
