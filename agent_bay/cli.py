"""Command line: agent-bay capacity | worktrees ... | base ... | hook | install-hooks | mcp | config."""
import argparse
import json
import os
import sys

from agent_bay import __version__, config, sysinfo
from agent_bay.i18n import t
from agent_bay.util import gb, rel, shown


def _limiter(lim):
    return t("limiter." + lim)


# --------------------------------------------------------------------------------------------
def cmd_capacity(a):
    from agent_bay import capacity
    res = capacity.measure(with_procs=not a.no_procs, top=a.top)
    if a.json:
        json.dump(res, sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0 if res["slots"] > 0 else 1
    m, pr = res["metrics"], res["per_resource"]
    print(t("cap.verdict", n=res["slots"], lim=_limiter(res["limiter"])))
    psi = t("cap.psi", v=m["psi_some_avg10"]) if m.get("psi_some_avg10") is not None else ""
    print(t("cap.metrics", l1=f"{m['load1']:.2f}", l5=f"{m['load5']:.2f}", cpus=m["cpus"], cpu=pr["cpu"],
            free=m["mem_free_pct"], total=m["mem_total_gb"], mem=pr["memory"], swap=m["swap_used_mb"],
            disk=m["disk_free_gb"], dslots=pr["disk"]) + psi)
    print(t("cap.counts", wt=res["worktree_dirs"], node=res["node_processes"]))
    if not a.no_procs:
        n, GB, MB = a.top, t("unit.gb"), t("unit.mb")
        print("\n" + t("cap.top_cpu", n=n))
        for p in res["top_cpu"]:
            print(f"  {p['cpu_pct']:6.1f}%  {p['rss_mb']:7.0f} {MB}  {p['owner'][:44]:<44}  {p['command']}")
        print("\n" + t("cap.top_mem", n=n))
        for p in res["top_memory"]:
            print(f"  {p['rss_mb']:7.0f} {MB}  {p['cpu_pct']:6.1f}%  {p['owner'][:44]:<44}  {p['command']}")
        print("\n" + t("cap.owners", n=n))
        for g in res["owners"]:
            procs = t("cap.procs")
            print(f"  {g['cpu_pct']:6.1f}%  {g['rss_gb']:5.1f} {GB}  {g['processes']:4d} {procs}  {g['owner']}")
    return 0 if res["slots"] > 0 else 1


# --------------------------------------------------------------------------------------------
def print_summary(data, top=10):
    from agent_bay.worktrees import CLASS_ORDER, class_label
    S = config.get()
    s = data["summary"]
    cl = s["classes"]
    print(t("inv.summary", linked=s["linked"], gb=s["linked_gb"], marker=S.marker, dirs=s["wt_dirs"],
            mains=s["mains"], mgb=s["mains_gb"], strays=s["strays"]))
    for k in CLASS_ORDER:
        if k in cl:
            print(f"  {class_label(k):<36} {cl[k]['count']:4d}  {cl[k]['gb']:7.1f} {t('unit.gb')}")
    rg = data["registry"]
    print(t("inv.registry", records=rg["records"], unreg=rg["unregistered_count"], deleted=len(rg["deleted"]),
            forgotten=len(rg["forgotten"])))
    rows = [r for r in data["rows"] if r["kind"] != "main"]
    GB = t("unit.gb")
    print("\n" + t("inv.top", n=top))
    for r in sorted(rows, key=lambda x: -(x.get("size_kb") or 0))[:top]:
        print(f"  {gb(r.get('size_kb')):6.1f} {GB}  {r['class']:<10} {rel(r['path'])}  "
              f"[{r.get('branch') or ('detached' if r.get('detached') else '-')}, MR {r['mr'].get('state')}]")
    if not data.get("mr_checks"):
        print("\n" + t("inv.no_provider"))
    print("\n" + t("inv.json", path=shown(S.inventory_json), s=data["elapsed_s"]))


def cmd_inventory(a):
    from agent_bay import worktrees
    data = worktrees.inventory(use_cache=not a.no_cache)
    if a.json:
        json.dump(data, sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0
    print_summary(data, top=a.top)
    if a.table:
        print()
        for r in sorted(data["rows"], key=lambda x: (x["class"], x["path"])):
            print(f"{r['class']:<10} {gb(r.get('size_kb')):5.1f}G  {r.get('mtime_iso') or '-':<16} "
                  f"{'dirty' if r.get('dirty') else 'clean':<5} MR:{r['mr'].get('state'):<8} "
                  f"{r.get('branch') or ('detached' if r.get('detached') else '-'):<40.40} {rel(r['path'])}")
    return 0


def cmd_register(a):
    from agent_bay import worktrees
    try:
        rec, warnings = worktrees.register(a.path, task=a.task, by=a.by, note=a.note)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    for w in warnings:
        print(w, file=sys.stderr)
    print(t("register.ok", path=rel(rec["path"]), repo=rec["repo"], branch=rec["branch"] or "detached",
            task=a.task or "-", by=a.by))
    return 0


def cmd_cleanup(a):
    from agent_bay import worktrees
    S = config.get()
    data = worktrees.inventory(use_cache=not a.no_cache)
    p = worktrees.plan(data)
    GB, H = t("unit.gb"), t("unit.h")
    head = t("clean.apply") if a.apply else t("clean.dry")
    print(t("clean.head", mode=head, n=len(p["remove"]), gb=p["remove_gb"], prunable=len(p["prunable"])))
    for r in p["remove"]:
        st = r["mr"].get("state")
        why = st if st in ("merged", "closed") else t("clean.in_default")
        print(f"  {gb(r.get('size_kb')):5.1f} {GB}  {why:<12} {r.get('age_h') or 0:6.0f} {H}  {rel(r['path'])}")
    if p["wait"]:
        print("\n" + t("clean.wait", n=len(p["wait"]), hours=f"{S.stale_hours:g}"))
        for r in p["wait"]:
            print(f"  {r['class']:<6} {rel(r['path'])}")
    prot = [r for r in p["protected"] if r["class"] == "protected"]
    if prot:
        print("\n" + t("clean.protected", n=len(prot)) + ", ".join(rel(r["path"]) for r in prot[:10])
              + (" …" if len(prot) > 10 else ""))
    total = sum(len(v) for v in p["decide"].values())
    print("\n" + t("clean.decide", who=S.decider or t("decider.default"), n=total))
    for c, grp in p["decide"].items():
        print(f"\n## {worktrees.class_label(c)} — {len(grp)}, {gb(sum(r.get('size_kb') or 0 for r in grp))} {GB}")
        for r in grp[: a.limit]:
            print(f"  {rel(r['path'])}  ({gb(r.get('size_kb'))} {GB}, {r.get('mtime_iso') or '-'})")
            print(f"    {r['command']}")
        if len(grp) > a.limit:
            print("  " + t("clean.more", n=len(grp) - a.limit, path=shown(S.inventory_json)))
    if not a.apply:
        print("\n" + t("clean.dry_tail"))
        return 0
    res = worktrees.apply(data, log=print)
    print("\n" + t("clean.done", removed=len(res["removed"]), gb=res["freed_gb"], skipped=len(res["skipped"]),
                   repos=res["pruned_repos"]))
    return 0


# --------------------------------------------------------------------------------------------
def cmd_base_sync(a):
    from agent_bay import bases
    try:
        sys.stdout.reconfigure(line_buffering=True)  # live progress when piped to a log
    except AttributeError:
        pass
    return bases.sync(a.name, force=a.force, fetch=not a.no_fetch)


def cmd_base_link(a):
    from agent_bay import bases
    return bases.link(a.worktree, a.base, allow_online=a.allow_online)


def cmd_base_unlink(a):
    from agent_bay import bases
    return bases.unlink(a.worktree)


def cmd_base_status(a):
    from agent_bay import bases
    st = bases.status()
    if a.json:
        json.dump(st, sys.stdout, ensure_ascii=False, indent=1)
        print()
        return 0
    if not st:
        print(t("base.none", path=config.get().path))
        return 0
    from agent_bay.util import tilde
    for b in st:
        print(t("base.status_line", name=b["name"], dir=tilde(b["dir"]), head=(b["head"] or "-")[:10],
                ref=b["ref"], tip=(b["ref_sha"] or "-")[:10], synced=b["synced"] or "-",
                prepared=b["prepared_at"] or "-", ok="ok" if b["ok"] else t("base.not_ready"),
                links=", ".join(b["links"])) + "  " + (t("base.locked_yes") if b["locked"] else t("base.locked_no"))
              + "  " + t("base.mode", mode=b["mode"]))
        if b["mode"] == "install":
            print("  store: " + tilde(b["store_dir"]) + ("" if b["store_ready"] else "  " + t("base.not_ready")))
        i = b["integrity"]
        if i["changed_count"]:
            print("  ! " + t("base.tampered", name=b["name"], n=i["changed_count"], paths=", ".join(i["changed"][:5])))
    return 0


# --------------------------------------------------------------------------------------------
def cmd_hook(a):
    from agent_bay import hooks
    return hooks.main(a.event)


def cmd_install_hooks(a):
    from agent_bay import hooks
    if a.apply or a.remove:
        path = hooks.settings_path(a.scope, a.project_dir)
        try:
            res = hooks.apply_settings(path, remove=a.remove, prefix=a.command)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        if not res["changed"]:
            print(t("hooks.unchanged", path=res["path"]))
        else:
            print(t("hooks.removed" if a.remove else "hooks.applied", path=res["path"])
                  + (t("hooks.backup", path=res["backup"]) if res["backup"] else ""))
        return 0
    print(json.dumps(hooks.fragment(a.command), indent=2))
    print("\n" + t("hooks.print_tail", user=hooks.settings_path("user")), file=sys.stderr)
    return 0


def cmd_mcp(a):
    from agent_bay import mcp_server
    return mcp_server.main()


def cmd_config_show(a):
    S = config.get()
    out = {"path": str(S.path), "exists": S.path.exists(), "version": S.version, "lang": S.lang,
           "state_dir": str(S.state), "settings": dict(S.cfg, bases=S.bases)}
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


def cmd_config_migrate(a):
    try:
        res = config.migrate_file(a.path, apply=a.apply)
    except config.ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    if not res["exists"]:
        print(t("cfg.no_file", path=res["path"]))
        return 0
    if not res["changes"]:
        print(t("cfg.current", path=res["path"]))
        return 0
    for c in res["changes"]:
        print("  " + c)
    if res["applied"]:
        print(t("cfg.migrated", path=res["path"], backup=res["backup"]))
    else:
        print("\n" + res["new_text"])
        print(t("cfg.dry", path=res["path"]))
    return 0


# --------------------------------------------------------------------------------------------
def parser(prog="agent-bay"):
    ap = argparse.ArgumentParser(prog=prog, description="Machine capacity for parallel coding agents, "
                                 "git worktree hygiene and shared dependency bases.")
    ap.add_argument("--version", action="version", version=f"agent-bay {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("capacity", help="how many more agents fit, and who loads the machine")
    c.add_argument("--top", type=int, default=8)
    c.add_argument("--no-procs", action="store_true", help="verdict only, no process list")
    c.add_argument("--json", action="store_true", help="structured output")
    c.set_defaults(fn=cmd_capacity)

    w = sub.add_parser("worktrees", help="inventory, registry and cleanup of git worktrees")
    ws = w.add_subparsers(dest="wcmd", required=True)
    i = ws.add_parser("inventory", help="all worktrees with class, size, MR/PR state, age")
    i.add_argument("--json", action="store_true", help="full JSON to stdout")
    i.add_argument("--table", action="store_true", help="plus one line per worktree")
    i.add_argument("--top", type=int, default=10)
    i.add_argument("--no-cache", action="store_true", help="do not reuse cached MR/PR states")
    i.set_defaults(fn=cmd_inventory)
    r = ws.add_parser("register", help="record who created a worktree and why")
    r.add_argument("path")
    r.add_argument("--task", help="task id, e.g. ABC-123")
    r.add_argument("--by", default=os.environ.get("AGENT_NAME", "unknown"), help="session or agent name")
    r.add_argument("--note")
    r.set_defaults(fn=cmd_register)
    cl = ws.add_parser("cleanup", help="dry run by default; --apply removes only safe worktrees")
    cl.add_argument("--apply", action="store_true", help="remove the safe ones (never --force)")
    cl.add_argument("--limit", type=int, default=40, help="lines per class in the decision list")
    cl.add_argument("--no-cache", action="store_true")
    cl.set_defaults(fn=cmd_cleanup)

    bp = sub.add_parser("base", help="shared per-repo base for node_modules/.venv/...")
    bs = bp.add_subparsers(dest="bcmd", required=True)
    x = bs.add_parser("sync", help="fetch + checkout ref; prepare only when hash files changed")
    x.add_argument("name")
    x.add_argument("--force", action="store_true", help="run prepare in any case")
    x.add_argument("--no-fetch", action="store_true")
    x.set_defaults(fn=cmd_base_sync)
    x = bs.add_parser("link", help="give a working copy the base's dependencies: offline install from the base's"
                                   " store (mode install) or symlinks (mode link)")
    x.add_argument("worktree")
    x.add_argument("--base", help="base name when it cannot be derived from the repo")
    x.add_argument("--allow-online", action="store_true",
                   help="install mode: fetch packages missing in the store from the registry")
    x.set_defaults(fn=cmd_base_link)
    x = bs.add_parser("unlink", help="remove symlinks into bases from a working copy (install mode: nothing to do)")
    x.add_argument("worktree")
    x.set_defaults(fn=cmd_base_unlink)
    x = bs.add_parser("status")
    x.add_argument("--json", action="store_true")
    x.set_defaults(fn=cmd_base_status)

    h = sub.add_parser("hook", help="Claude Code hook handler: reads hook JSON on stdin")
    h.add_argument("event", help="PreToolUse | PostToolUse | PostToolBatch | UserPromptSubmit | SessionStart")
    h.set_defaults(fn=cmd_hook)
    ih = sub.add_parser("install-hooks", help="print or merge the hooks block for Claude Code settings.json")
    g = ih.add_mutually_exclusive_group()
    g.add_argument("--print", action="store_true", help="print the settings.json fragment (default)")
    g.add_argument("--apply", action="store_true", help="merge into settings.json (backup first)")
    g.add_argument("--remove", action="store_true", help="remove agent-bay hooks from settings.json")
    ih.add_argument("--scope", choices=("user", "project", "local"), default="user")
    ih.add_argument("--project-dir", help="project root for --scope project/local (default: cwd)")
    ih.add_argument("--command", help="command prefix to call agent-bay (default: detected)")
    ih.set_defaults(fn=cmd_install_hooks)

    m = sub.add_parser("mcp", help="run the MCP server on stdio (pip install 'agent-bay[mcp]')")
    m.set_defaults(fn=cmd_mcp)

    cf = sub.add_parser("config", help="show or migrate the configuration")
    cs = cf.add_subparsers(dest="ccmd", required=True)
    x = cs.add_parser("show", help="effective settings as JSON")
    x.set_defaults(fn=cmd_config_show)
    x = cs.add_parser("migrate", help="rewrite an old config to the current format (dry run by default)")
    x.add_argument("--apply", action="store_true", help="write it, keeping a .bak-<time> copy")
    x.add_argument("--path", help="config file (default: $AGENT_BAY_CONFIG or ~/.config/agent-bay/config.toml;"
                                  " the old ~/.config/agent-ops/config.toml while the new one does not exist)")
    x.set_defaults(fn=cmd_config_migrate)
    return ap


def main(argv=None, prog="agent-bay"):
    a = parser(prog).parse_args(argv)
    if a.cmd == "hook":
        sys.exit(cmd_hook(a))      # fail open, even on a broken config or an unsupported OS
    if not sysinfo.supported() and a.cmd not in ("config", "install-hooks"):
        print(f"agent-bay: {sys.platform} is not supported (macOS and Linux only)", file=sys.stderr)
        sys.exit(2)
    try:
        config.get()
    except config.ConfigError as e:
        print(f"agent-bay: {e}", file=sys.stderr)
        sys.exit(2)
    sys.exit(a.fn(a))


def main_legacy(argv=None):
    """`agent-ops`: the command name before 0.3, kept as a deprecated alias of `agent-bay`.
    The notice goes to stderr of a terminal only: hook and MCP callers and agents parsing output see nothing new."""
    args = sys.argv[1:] if argv is None else argv
    if sys.stderr.isatty() and not (args and args[0] in ("hook", "mcp")):
        print(t("cli.deprecated_alias"), file=sys.stderr)
    main(argv, prog="agent-ops")
