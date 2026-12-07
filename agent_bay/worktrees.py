"""Worktree inventory, registry and conservative cleanup."""
import concurrent.futures as cf
import fnmatch
import json
import os
import re
import sys
import time
from pathlib import Path

from agent_bay import config, providers, sysinfo
from agent_bay.i18n import t
from agent_bay.util import base_of_path, gb, git, probe_ok, q, real, rel, sh, wt_dirs

SKIP_DIRS = {"node_modules", ".nuxt", ".output", "dist", "vendor", ".cache", "__pycache__", ".venv"}
DECISION_CLASSES = ("dirty", "ignored_files", "open_mr", "unpushed", "detached", "no_mr", "link_donor", "locked",
                    "broken", "nongit", "external", "mr_unknown")
CLASS_ORDER = ["removable", "recent", "busy", "dirty", "ignored_files", "open_mr", "unpushed", "no_mr", "detached",
               "link_donor", "protected", "base", "locked", "mr_unknown", "broken", "nongit", "external", "prunable",
               "main"]
ALL_CLASSES = tuple(CLASS_ORDER)


def class_label(c):
    S = config.get()
    return t("class." + c, hours=f"{S.stale_hours:g}", marker=S.marker)


def _stderr(msg):
    print(msg, file=sys.stderr)


# --------------------------------------------------------------------------------------------
# discovery
# --------------------------------------------------------------------------------------------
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
    try:
        common = Path((gitdir / "commondir").read_text().strip())
        common = (common if common.is_absolute() else (gitdir / common)).resolve()
    except OSError:
        return None
    return common.parent if common.name == ".git" else None


def discover():
    """(mains, strays). strays: *<marker>* dirs that are not resolvable worktrees."""
    S = config.get()
    mains, strays = set(), []
    marker = S.marker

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
                elif (marker and marker in p.name) or depth == 1:
                    if not (gd and "/modules/" in str(gd)):
                        strays.append({"path": str(p), "kind": "broken", "gitdir": str(gd) if gd else None})
                continue
            if depth == 1 and marker and marker in p.name:
                strays.append({"path": str(p), "kind": "nongit"})
                continue
            if depth < 4:
                walk(p, depth + 1)

    for root in S.roots:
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


def default_branch(main):
    rc, out = git(main, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if rc == 0 and out.strip():
        return out.strip()
    for b in ("origin/main", "origin/master"):
        if git(main, "rev-parse", "--verify", "-q", b)[0] == 0:
            return b
    return None


# --------------------------------------------------------------------------------------------
# per-row facts
# --------------------------------------------------------------------------------------------
def is_safe_ignored(fp):
    pats = config.get().safe_ignored
    parts = [x for x in fp.strip('"').rstrip("/").split("/") if x]
    return any(fnmatch.fnmatchcase(part, pat) for part in parts for pat in pats)


def scan_status(path):
    """(dirty lines, ignored entries outside safe_ignored) or (None, None) when git fails.
    Only names are collected, never contents."""
    ignored_dirty = config.get().ignored_dirty
    rc, out = git(path, "status", "--porcelain", "--untracked-files=normal", "--ignored", timeout=180)
    if rc != 0:
        return None, None
    dirty, ignored = [], []
    for ln in out.splitlines():
        fp = ln[3:]
        if ln.startswith("!! "):
            if not is_safe_ignored(fp):
                ignored.append(fp.strip('"'))
            continue
        if any(part in ignored_dirty for part in re.split(r"[/ ]", fp.strip('"'))):
            continue
        dirty.append(ln)
    return dirty, ignored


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
    f = sysinfo.fixture()
    if f and os.path.basename(str(path)) in (f.get("sizes_kb") or {}):
        return int(f["sizes_kb"][os.path.basename(str(path))])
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


def facts(row, default_ref):
    p = row["path"]
    if not os.path.isdir(p):
        row["exists"] = False
        return row
    row["exists"] = True
    gd = Path(p) / ".git" if row["kind"] == "main" else read_gitfile(p)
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
        tgt = os.readlink(link)
    except OSError:
        return None
    tgt = os.path.normpath(os.path.join(os.path.dirname(link), tgt))
    return os.path.realpath(tgt) if probe_ok(tgt) else tgt


def scan_links(path, depth=None):
    """Symlinks inside a worktree (node_modules, .nuxt, .output, ...) down to directory depth `depth`.
    Does not descend into real dependency/build dirs or into nested repos/worktrees."""
    depth = config.get().link_scan_depth if depth is None else depth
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
                    tgt = link_target(e.path)
                    if tgt:
                        out.append({"link": e.path, "target": tgt})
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
            tgt = ln["target"]
            for prefix, owner in cands:
                if tgt == prefix or tgt.startswith(prefix + "/"):
                    if owner != r["path"]:
                        donors.setdefault(owner, set()).add(r["path"])
                    break
    return {d: sorted(v) for d, v in donors.items()}


def is_protected(path):
    if base_of_path(path):
        return True
    protect = config.get().protect
    if not protect:
        return False
    for c in {str(path).rstrip("/"), real(path).rstrip("/")}:
        for pat in protect:
            if c == pat or c.startswith(pat + "/") or fnmatch.fnmatchcase(c, pat):
                return True
    return False


# --------------------------------------------------------------------------------------------
# MR / PR state through providers
# --------------------------------------------------------------------------------------------
def load_cache():
    try:
        return json.loads(config.get().mr_cache.read_text())
    except (OSError, ValueError):
        return {}


def save_cache(c):
    S = config.get()
    S.state.mkdir(parents=True, exist_ok=True)
    tmp = S.mr_cache.with_name(f"mr-cache.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(c))
    os.replace(tmp, S.mr_cache)


def lookup_fresh(row):
    p = providers.get(row.get("provider") or "")
    if not p or not row.get("project") or not row.get("branch") or row.get("is_default_branch"):
        return row.get("mr") or {"state": "none"}
    return p.lookup(row["project"], row["branch"])


def resolve_mrs(rows, use_cache=True):
    S = config.get()
    ttl = int(S.providers.get("cache_ttl", 900))
    cache = load_cache() if use_cache else {}
    now = time.time()
    todo = {}
    for r in rows:
        if r.get("provider") and r.get("project") and r.get("branch") and not r.get("is_default_branch"):
            key = f"{r['provider']}|{r['project']}|{r['branch']}"
            c = cache.get(key)
            if c and now - c.get("ts", 0) < ttl and c["mr"].get("state") != "error":
                r["mr"] = c["mr"]
            else:
                todo.setdefault(key, []).append(r)
    if todo:
        with cf.ThreadPoolExecutor(int(S.providers.get("http_workers", 8))) as ex:
            futs = {}
            for k in todo:
                prov, project, branch = k.split("|", 2)
                futs[ex.submit(providers.get(prov).lookup, project, branch)] = k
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
        with config.get().registry.open() as f:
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


def register(path, task=None, by="unknown", note=None):
    """Append a registry record; returns (record, warnings) or raises ValueError with a message."""
    S = config.get()
    p = Path(path).expanduser()
    if not p.is_dir():
        raise ValueError(t("err.no_dir", path=p))
    p = p.resolve()
    rc, _ = git(p, "rev-parse", "--git-dir")
    if rc != 0:
        raise ValueError(t("err.not_git", path=p))
    rc, br = git(p, "symbolic-ref", "-q", "--short", "HEAD")
    rc2, url = git(p, "remote", "get-url", "origin")
    host, proj = providers.project_path_from_url(url) if rc2 == 0 else (None, None)
    rc3, common = git(p, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = str(Path(common.strip()).parent) if rc3 == 0 and common.strip() else None
    warnings = []
    pat = S.w["task_pattern"]
    if task and pat and not re.fullmatch(pat, task):
        warnings.append(t("register.pattern", task=task, pattern=pat))
    rec = {"path": str(p), "repo": proj or (rel(main) if main else None), "main": main,
           "branch": br.strip() or None, "task": task, "by": by,
           "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "note": note}
    S.state.mkdir(parents=True, exist_ok=True)
    with S.registry.open("a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec, warnings


# --------------------------------------------------------------------------------------------
# classification
# --------------------------------------------------------------------------------------------
def classify(r, now, busy, donors):
    stale = config.get().stale_hours * 3600
    if r["kind"] != "main" and base_of_path(r["path"]):
        return "base"
    if r["kind"] in ("nongit", "broken", "external"):
        return r["kind"]
    if r["kind"] == "main":
        return "main"
    if not r.get("exists"):
        return "prunable"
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
            r["unpushed_note"] = t("note.head_is_mr")
            unp = 0
    if unp is None or unp:
        return "unpushed"
    if mrst == "opened":
        return "open_mr"
    if mrst in ("merged", "closed") or r.get("in_default"):
        if r["path"] in busy:
            return "busy"
        if r.get("mtime") and (now - r["mtime"]) < stale:
            return "recent"
        tm = tracked_mtime(r["path"])  # only for would-be candidates: stats every tracked file
        if tm:
            r["mtime"] = max(r.get("mtime") or 0, tm)
            if now - tm < stale:
                return "recent"
        return "removable"
    if mrst == "error":
        return "mr_unknown"
    return "no_mr"


def manual_command(r):
    """A ready command for a human; agent-bay never runs it."""
    p, m = q(r["path"]), q(r.get("main") or "")
    c = r["class"]
    mr = r.get("mr") or {}
    if c == "dirty":
        return t("cmd.dirty", p=p, m=m)
    if c == "ignored_files":
        names = r.get("ignored_unsafe")
        if names is None:
            return t("cmd.ignored_unknown", p=p)
        shown = ", ".join(names[:8]) + (t("cmd.and_more", n=len(names) - 8) if len(names) > 8 else "")
        return t("cmd.ignored", names=shown, p=p, m=m)
    if c == "open_mr":
        return t("cmd.open_mr", ref=mr.get("ref") or f"MR/PR {mr.get('iid')}", url=mr.get("url"), p=p, m=m)
    if c == "unpushed":
        return t("cmd.unpushed", p=p, m=m)
    if c == "detached":
        note = t("cmd.detached_in") if r.get("in_default") else t("cmd.detached_out")
        return t("cmd.detached", p=p, m=m, note=note)
    if c == "no_mr":
        return t("cmd.no_mr", branch=r.get("branch"), p=p, m=m)
    if c == "link_donor":
        deps = r.get("link_dependents", [])
        shown = ", ".join(rel(x) for x in deps[:3]) + (", …" if len(deps) > 3 else "")
        return t("cmd.link_donor", n=len(deps), deps=shown, p=p, m=m)
    if c == "locked":
        return f"git -C {m} worktree unlock {p} && git -C {m} worktree remove {p}"
    if c in ("broken", "nongit"):
        return t("cmd.broken", p=p)
    if c == "mr_unknown":
        return t("cmd.mr_unknown")
    if c == "external":
        return t("cmd.external", p=p, m=m)
    return ""


# --------------------------------------------------------------------------------------------
# inventory
# --------------------------------------------------------------------------------------------
def busy_paths(paths):
    me = os.getpid()
    cwds = [c for pid, c in sysinfo.process_cwds().items() if pid != me]
    res = set()
    for p in paths:
        rp = os.path.realpath(p)
        for c in cwds:
            if c == rp or c.startswith(rp + "/") or c == p or c.startswith(p + "/"):
                res.add(p)
                break
    return res


def registry_report(rows, now):
    S = config.get()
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
                ((r.get("age_h") or 0) > S.forgotten_hours and r["mr"].get("state") != "opened"):
            forgotten.append(r["path"])
    return {"records": len(recs), "deleted": deleted, "unregistered_count": len(unregistered),
            "unregistered": unregistered, "forgotten": forgotten}


def summarize(rows):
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


def cached_inventory(max_age):
    """The last inventory.json when younger than max_age seconds, else None."""
    S = config.get()
    try:
        if max_age > 0 and time.time() - S.inventory_json.stat().st_mtime < max_age:
            data = json.loads(S.inventory_json.read_text())
            data["from_cache"] = True
            return data
    except (OSError, ValueError):
        pass
    return None


def inventory(use_cache=True, quiet=False, progress=_stderr):
    S = config.get()
    say = (lambda *_: None) if quiet else progress
    t0 = time.time()
    missing = [str(r) for r in S.roots if not r.is_dir()]
    if missing:
        say(t("inv.no_roots", roots=", ".join(missing), path=S.path))
    mains, strays = discover()
    rows, main_meta = [], {}
    for mp in mains:
        rc, url = git(mp, "remote", "get-url", "origin")
        host, proj = providers.project_path_from_url(url) if rc == 0 else (None, None)
        prov = providers.for_host(host)
        dref = default_branch(mp)
        main_meta[str(mp)] = {"project": proj if prov else None, "provider": prov.name if prov else None,
                              "host": host, "default_ref": dref, "repo": proj or rel(mp)}
        for w in worktree_list(mp):
            if w.get("bare"):
                continue
            is_main = real(w["path"]) == os.path.realpath(mp)
            br = w.get("branch")
            kind = "main" if is_main else ("linked" if probe_ok(w["path"]) else "external")
            meta = main_meta[str(mp)]
            rows.append({
                "path": w["path"], "kind": kind, "main": str(mp), "repo": meta["repo"],
                "project": meta["project"], "provider": meta["provider"],
                "branch": br, "detached": bool(w.get("detached")), "head": w.get("head"),
                "locked": w.get("locked"), "prunable": w.get("prunable"),
                "is_default_branch": bool(br and dref and br == dref.split("/", 1)[1]),
            })
    known = {real(r["path"]) for r in rows}
    for s in strays:
        if os.path.realpath(s["path"]) not in known:
            rows.append({"path": s["path"], "kind": s["kind"], "main": None, "repo": None, "gitdir": s.get("gitdir")})
    for r in rows:
        r["holds"] = sum(1 for x in rows if x["kind"] == "linked" and x.get("main") == r["path"]) \
            if r["kind"] == "main" else 0

    say(t("inv.found", mains=len(mains), rows=len(rows)))
    with cf.ThreadPoolExecutor(S.git_workers) as ex:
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
    say(t("inv.git_done", s=f"{time.time() - t0:.0f}") + (t("inv.asking") if providers.enabled() else ""))
    resolve_mrs([r for r in rows if r["kind"] in ("linked", "external")], use_cache=use_cache)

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
    data = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "roots": [str(r) for r in S.roots],
            "mr_checks": providers.enabled(), "providers": sorted(providers.configured()),
            "elapsed_s": round(time.time() - t0), "summary": summarize(rows), "registry": reg, "rows": rows}
    S.state.mkdir(parents=True, exist_ok=True)
    tmp = S.inventory_json.with_name(f"inventory.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, S.inventory_json)
    return data


# --------------------------------------------------------------------------------------------
# cleanup
# --------------------------------------------------------------------------------------------
def plan(data):
    """Split an inventory into what cleanup would remove, wait for, protect and leave for a human."""
    rows = data["rows"]
    cand = sorted([r for r in rows if r["class"] == "removable"], key=lambda x: -(x.get("size_kb") or 0))
    return {
        "remove": cand,
        "remove_gb": gb(sum(r.get("size_kb") or 0 for r in cand)),
        "prunable": [r for r in rows if r["class"] == "prunable"],
        "wait": [r for r in rows if r["class"] in ("recent", "busy")],
        "protected": [r for r in rows if r["class"] in ("protected", "base")],
        "decide": {c: sorted([r for r in rows if r["class"] == c], key=lambda x: -(x.get("size_kb") or 0))
                   for c in DECISION_CLASSES if any(r["class"] == c for r in rows)},
    }


def recheck(r, donors):
    """Re-verify right before removal; a reason string if unsafe, else None.
    donors: link_donors(rows, fresh=True) taken right before the removal loop."""
    S = config.get()
    if not os.path.isdir(r["path"]):
        return t("re.gone")
    if is_protected(r["path"]):
        return t("re.protected")
    if r["path"] in donors:
        return t("re.donor", deps=", ".join(rel(x) for x in donors[r["path"]][:3]))
    d, ign = scan_status(r["path"])
    if d is None or d:
        return t("re.dirty")
    if ign is None or ign:
        return t("re.ignored", names=", ".join((ign or ["?"])[:5]))
    rc, head = git(r["path"], "rev-parse", "HEAD")
    head = head.strip()
    rc, out = git(r["path"], "rev-list", "--count", head, "--not", "--remotes")
    unp = int(out.strip()) if out.strip().isdigit() else None
    mr = lookup_fresh(r)
    if unp:
        sha = mr.get("sha")
        if not (sha and (sha == head or git(r["path"], "merge-base", "--is-ancestor", head, sha)[0] == 0)):
            return t("re.unpushed", n=unp)
    if unp is None:
        return t("re.unpushed_unknown")
    in_def = False
    dref = default_branch(r["main"])
    if dref:
        in_def = git(r["path"], "merge-base", "--is-ancestor", head, dref)[0] == 0
    if mr.get("state") not in ("merged", "closed") and not in_def:
        return t("re.mr", state=mr.get("state"))
    mt = max(last_change(r["path"], read_gitfile(r["path"]), []) or 0, tracked_mtime(r["path"]) or 0)
    if mt and time.time() - mt < S.stale_hours * 3600:
        return t("re.recent", hours=f"{S.stale_hours:g}")
    if busy_paths([r["path"]]):
        return t("re.busy")
    return None


def apply(data, log=_stderr):
    """Remove the safe worktrees of an inventory: recheck each, `git worktree remove` without --force."""
    p = plan(data)
    removed, skipped, touched = [], [], set()
    fresh_donors = link_donors(data["rows"], fresh=True)
    for r in p["remove"]:
        why = recheck(r, fresh_donors)
        if why:
            skipped.append({"path": r["path"], "reason": why})
            log(t("apply.skip", path=rel(r["path"]), why=why))
            continue
        rc, out = sh(["git", "-C", r["main"], "worktree", "remove", r["path"]], timeout=900)
        if rc == 0:
            removed.append(r)
            touched.add(r["main"])
            log(t("apply.removed", path=rel(r["path"])))
        else:
            skipped.append({"path": r["path"], "reason": t("apply.git_refused")})
            log(t("apply.refused", path=rel(r["path"]), rc=rc))
    for m in touched | {r["main"] for r in p["prunable"] if r.get("main")}:
        git(m, "worktree", "prune")
    return {"removed": [r["path"] for r in removed], "freed_gb": gb(sum(r.get("size_kb") or 0 for r in removed)),
            "skipped": skipped, "pruned_repos": len(touched)}
