"""Shared bases: one always-fresh detached worktree per repo that working copies take their dependencies
from instead of installing their own from the network or borrowing a neighbour's.

Two modes (bases.<name>.mode):
  link     working copies symlink the base's dependency dirs (node_modules, .venv, build caches, ...);
  install  the base keeps a warm package store; `base link` runs an offline install from that store in
           the working copy (copy-on-write clones or hard links, no network) and then `link_prepare`
           there, so node_modules/.nuxt are real directories inside the project and the base cannot be
           written to through them."""
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from agent_bay import config
from agent_bay.i18n import t
from agent_bay.util import base_of_path, git, probe_ok, q, sh, tilde
from agent_bay.worktrees import link_target, main_of_gitdir, read_gitfile, scan_links


def _err(msg):
    print(msg, file=sys.stderr)


def _out(msg):
    print(msg)


def base_conf(name, err=_err):
    S = config.get()
    b = S.bases.get(name)
    if not b:
        err(t("base.unknown", name=name, path=S.path, known=", ".join(sorted(S.bases)) or t("base.none_known")))
        return None
    if not b["repo"] or not os.path.isdir(os.path.join(b["repo"], ".git")):
        err(t("base.bad_repo", name=name, repo=b["repo"] or "(empty)"))
        return None
    return b


def state_path(name, ext):
    return config.get().state / "bases" / f"{name}.{ext}"


def base_hash(b, d):
    """Changes when the prepare settings or a hash file change. The prepare list is hashed under the
    key "commands" (its name in config version 1) so that existing bases stay valid after migration."""
    h = hashlib.sha256()
    key = {"commands": b["prepare"], "links": b["links"], "hash_files": b["hash_files"],
           "env": b["env"], "submodules": b["submodules"]}
    if b.get("mode") == "install":   # a new store must be filled: link-mode bases keep their old hash
        key["store"] = b["store_dir"]
    h.update(json.dumps(key, sort_keys=True).encode())
    for f in b["hash_files"]:
        h.update(f"\0{f}\0".encode())
        try:
            h.update((Path(d) / f).read_bytes())
        except OSError:
            h.update(b"<missing>")
    if b["submodules"] and (Path(d) / ".gitmodules").exists():
        h.update(git(d, "submodule", "status", "--recursive")[1].encode())
    return h.hexdigest()


def build_env(name, b, err, extra=None):
    """os.environ + bases.<name>.env with ${VAR} expanded (values are never printed) + `extra`."""
    env = dict(os.environ)
    for kv in b["env"]:
        k, _, v = kv.partition("=")
        v = os.path.expandvars(v)  # "${TOKEN}" references keep secrets out of the config
        if "$" in v:
            err(t("base.env_unexpanded", name=name, key=k))
        env[k] = v
    env.update(extra or {})
    return env


def store_env(b):
    """Environment that points the package manager of an install-mode base at the base's store."""
    if b.get("mode") != "install":
        return {}
    s = b["store_dir"]
    if b["package_manager"] == "pnpm":
        # confirm-modules-purge=false: a node_modules made with another store is reinstalled without a
        # TTY prompt (it belongs to this checkout, the store stays).
        return {"npm_config_store_dir": s, "pnpm_config_store_dir": s,
                "npm_config_confirm_modules_purge": "false", "pnpm_config_confirm_modules_purge": "false"}
    if b["package_manager"] == "npm":
        return {"npm_config_cache": s}
    return {}


def run_logged(cmd, cwd, env, log, echo):
    """Run a shell command under nice, echo and log its output; return the exit code."""
    log.write(f"\n$ {cmd}\n")
    log.flush()
    p = subprocess.Popen(["nice", "-n", "10", "/bin/sh", "-c", cmd], cwd=cwd, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    for line in p.stdout:
        echo(line.rstrip("\n"))
        log.write(line)
    return p.wait()


# --------------------------------------------------------------------------------------------
# write protection and integrity
# --------------------------------------------------------------------------------------------
def _link_roots(b, d):
    """Linked entries that really exist in the base (not symlinks themselves)."""
    return [os.path.join(d, x) for x in b["links"]
            if os.path.lexists(os.path.join(d, x)) and not os.path.islink(os.path.join(d, x))]


def _writable_paths(b, d):
    links = set(b["links"])
    return [os.path.join(d, w.strip("/")) for w in b.get("writable", []) if w.strip("/").split("/", 1)[0] in links]


def ensure_writable_dirs(b, d):
    """Create the writable cache dirs up front, so tools creating them later do not touch the link roots."""
    for w in _writable_paths(b, d):
        if os.path.isdir(os.path.dirname(w)) and not os.path.lexists(w):
            try:
                os.makedirs(w)
            except OSError:
                pass


def set_write_access(b, d, writable):
    """chmod -R u+w (writable=True) or a-w on the linked entries; `writable` exceptions stay writable.
    Symlinks inside are not followed. Returns True when every chmod succeeded."""
    ok = True
    for r in _link_roots(b, d):
        rc, _ = sh(["nice", "-n", "10", "chmod", "-R", "u+w" if writable else "a-w", r], timeout=1800)
        ok = ok and rc == 0
    if not writable:
        for w in _writable_paths(b, d):
            if os.path.isdir(w):
                rc, _ = sh(["chmod", "-R", "u+w", w], timeout=600)
                ok = ok and rc == 0
    return ok


def is_locked(b, d):
    roots = _link_roots(b, d)
    try:
        return bool(roots) and all(not (os.lstat(r).st_mode & 0o222) for r in roots)
    except OSError:
        return False


def fingerprint(b, d):
    """{relative path: [kind, ...]} for each link down to integrity_depth (writable paths skipped).
    Directory mtimes catch added/removed entries; file size+mtime catch overwritten files."""
    depth = int(b.get("integrity_depth", 2))
    skip = _writable_paths(b, d)
    fp = {}

    def walk(path, lvl):
        try:
            st = os.lstat(path)
        except OSError:
            return
        rp = os.path.relpath(path, d)
        if stat.S_ISLNK(st.st_mode):
            try:
                fp[rp] = ["l", os.readlink(path)]
            except OSError:
                fp[rp] = ["l", "?"]
            return
        if not stat.S_ISDIR(st.st_mode):
            fp[rp] = ["f", st.st_size, st.st_mtime_ns]
            return
        fp[rp] = ["d", st.st_mtime_ns]
        if lvl >= depth:
            return
        try:
            names = sorted(os.listdir(path))
        except OSError:
            return
        for n in names:
            p = os.path.join(path, n)
            if not any(p == w or p.startswith(w + "/") for w in skip):
                walk(p, lvl + 1)

    for x in b["links"]:
        walk(os.path.join(d, x), 0)
    return fp


def integrity(name, b):
    """{"recorded": bool, "changed": [paths], "changed_count": n}: the links compared to the fingerprint
    taken right after the last successful sync."""
    try:
        rec = json.loads(state_path(name, "fingerprint.json").read_text())
    except (OSError, ValueError):
        return {"recorded": False, "changed": [], "changed_count": 0}
    cur = fingerprint(b, b["dir"])
    changed = sorted(k for k in set(rec) | set(cur) if rec.get(k) != cur.get(k))
    return {"recorded": True, "changed": changed[:20], "changed_count": len(changed)}


def tampered(ttl=0):
    """[{"name", "changed", "changed_count"}] for bases changed after their sync; cached for ttl seconds."""
    S = config.get()
    cache = S.state / "bases" / "integrity-cache.json"
    if ttl > 0:
        try:
            data = json.loads(cache.read_text())
            if time.time() - data.get("ts", 0) < ttl:
                return data["tampered"]
        except (OSError, ValueError, KeyError):
            pass
    res = []
    for n, b in sorted(S.bases.items()):
        if os.path.isdir(b["dir"]):
            i = integrity(n, b)
            if i["changed_count"]:
                res.append({"name": n, "changed": i["changed"][:5], "changed_count": i["changed_count"]})
    if ttl > 0:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache.with_name(f"integrity-cache.{os.getpid()}.tmp")
            tmp.write_text(json.dumps({"ts": time.time(), "tampered": res}))
            os.replace(tmp, cache)
        except OSError:
            pass
    return res


# --------------------------------------------------------------------------------------------
# sync
# --------------------------------------------------------------------------------------------
def sync(name, force=False, fetch=True, out=_out, err=_err):
    import fcntl
    b = base_conf(name, err)
    if not b:
        return 2
    state_path(name, "x").parent.mkdir(parents=True, exist_ok=True)
    lock = open(state_path(name, "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        err(t("base.locked", name=name, lock=state_path(name, "lock")))
        return 3
    d = b["dir"]
    unlocked = False
    try:
        if os.path.exists(d):
            m = main_of_gitdir(read_gitfile(d))
            if not m or os.path.realpath(m) != os.path.realpath(b["repo"]):
                err(t("base.foreign", dir=tilde(d), repo=tilde(b["repo"])))
                return 2
            if _link_roots(b, d):
                set_write_access(b, d, True)   # undo the previous lock before checkout/prepare
                unlocked = True
        rc = _sync(name, b, force, fetch, out, err)
        if rc == 0 or unlocked:
            ensure_writable_dirs(b, d)
            if b["readonly"]:
                if set_write_access(b, d, False):
                    out(t("base.readonly", names=", ".join(b["links"])))
                else:
                    err(t("base.readonly_failed"))
        if rc == 0:
            state_path(name, "fingerprint.json").write_text(json.dumps(fingerprint(b, d)))
        else:
            try:
                state_path(name, "fingerprint.json").unlink()
            except OSError:
                pass
        return rc
    finally:
        lock.close()


def _sync(name, b, force, fetch, out, err):
    d, repo, ref = b["dir"], b["repo"], b["ref"]
    t0 = time.time()
    remote, _, branch = ref.partition("/")
    if branch and fetch:
        rc, _ = sh(["git", "-C", repo, "fetch", "--quiet", remote, branch], timeout=900)
        if rc != 0:
            err(t("base.fetch_failed", remote=remote, branch=branch, repo=tilde(repo)))
            return 1
    rc, sha = git(repo, "rev-parse", "--verify", "-q", ref + "^{commit}")
    sha = sha.strip()
    if rc != 0 or not sha:
        err(t("base.no_ref", ref=ref, repo=tilde(repo)))
        return 1
    if not os.path.exists(d):
        Path(d).parent.mkdir(parents=True, exist_ok=True)
        rc, _ = sh(["git", "-C", repo, "worktree", "add", "--detach", d, sha], timeout=900)
        if rc != 0:
            err(t("base.add_failed", dir=tilde(d)))
            return 1
        out(t("base.created", dir=tilde(d)))
    else:
        # The base is machine-managed: tracked edits there are discarded, ignored files
        # (node_modules, .venv, ...) stay.
        rc, _ = git(d, "checkout", "-q", "--force", "--detach", sha, timeout=900)
        if rc != 0:
            err(t("base.checkout_failed", sha=sha[:10], dir=tilde(d)))
            return 1
    if b["submodules"] and (Path(d) / ".gitmodules").exists():
        rc, _ = sh(["git", "-C", d, "submodule", "update", "--init", "--recursive", "--force"], timeout=1800)
        if rc != 0:
            err(t("base.submodules_failed"))
            return 1
    hsh = base_hash(b, d)
    try:
        prev = json.loads(state_path(name, "json").read_text())
    except (OSError, ValueError):
        prev = {}
    missing_links = [x for x in b["links"] if not os.path.lexists(os.path.join(d, x))]
    need = force or prev.get("hash") != hsh or not prev.get("ok") or missing_links
    state = {"name": name, "dir": d, "repo": repo, "ref": ref, "sha": sha, "hash": hsh,
             "synced": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    ran = False
    if need and b["prepare"]:
        why = ("--force" if force else t("base.why_first") if not prev.get("ok")
               else t("base.why_missing", names=", ".join(missing_links)) if missing_links
               else t("base.why_changed"))
        out(t("base.preparing", why=why, n=len(b["prepare"])))
        env = build_env(name, b, err, store_env(b))
        if b["mode"] == "install":
            Path(b["store_dir"]).mkdir(parents=True, exist_ok=True)
        with open(state_path(name, "log"), "w") as log:
            for c in b["prepare"]:
                out(f"$ {c}")
                rc = run_logged(c, d, env, log, out)
                if rc != 0:
                    state.update(ok=False, failed=c, rc=rc)
                    state_path(name, "json").write_text(json.dumps(dict(prev, ok=False, last_error=state), indent=1))
                    err(t("base.cmd_failed", rc=rc, cmd=c, log=state_path(name, "log")))
                    return 1
        ran = True
    state.update(ok=True, prepared=ran or prev.get("prepared", False),
                 prepared_at=state["synced"] if ran else prev.get("prepared_at"))
    if b["mode"] == "install":   # the store this base filled; `base link` installs only from it
        state["store"] = b["store_dir"] if ran else prev.get("store")
    state_path(name, "json").write_text(json.dumps(state, indent=1))
    missing = [x for x in b["links"] if not os.path.lexists(os.path.join(d, x))]
    out(t("base.synced", name=name, dir=tilde(d), ref=ref, sha=sha[:10],
          what=t("base.prepared") if ran else t("base.not_needed"), s=f"{time.time() - t0:.0f}"))
    if missing:
        err(t("base.missing_links", names=", ".join(missing)))
        return 1
    return 0


def for_worktree(wt, name=None, err=_err):
    if name:
        return name, base_conf(name, err)
    rc, common = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = os.path.realpath(str(Path(common.strip()).parent)) if rc == 0 and common.strip() else None
    for n, b in config.get().bases.items():
        if b["repo"] and main and os.path.realpath(b["repo"]) == main:
            return n, b
    err(t("base.no_base_for", wt=tilde(wt)))
    return None, None


def _repo_root(path):
    cur = path
    for _ in range(40):
        if os.path.lexists(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent
    return None


def foreign_links(wt):
    """[(link, target, worktree)] for symlinks in a working copy that lead into another worktree/clone
    (not into a shared base): the neighbour may disappear or get written to through the link."""
    res = []
    for ln in scan_links(wt):
        tgt = ln["target"]
        if tgt == wt or tgt.startswith(wt + "/") or base_of_path(tgt) or not probe_ok(tgt):
            continue
        root = _repo_root(tgt)
        if root and os.path.realpath(root) != wt:
            res.append((ln["link"], tgt, root))
    return res


def link(worktree, name=None, allow_online=False, out=_out, err=_err):
    wt = os.path.realpath(os.path.expanduser(worktree))
    if not os.path.isdir(wt):
        err(t("err.no_dir", path=wt))
        return 2
    name, b = for_worktree(wt, name, err)
    if not b:
        return 2
    d = os.path.realpath(b["dir"])
    if wt == d or wt == os.path.realpath(b["repo"]):
        err(t("base.not_self"))
        return 2
    for ln, tgt, root in foreign_links(wt):
        err(t("base.foreign_link", link=os.path.relpath(ln, wt), target=tilde(tgt), root=tilde(root)))
    if b["mode"] == "install":
        return install(name, b, wt, allow_online or b["allow_online"], out, err)
    return _symlink(name, b, d, wt, out, err)


def _symlink(name, b, d, wt, out, err):
    bad = integrity(name, b)
    if bad["changed_count"]:
        err(t("base.tampered", name=name, n=bad["changed_count"], paths=", ".join(bad["changed"][:5])))
    rc = 0
    for x in b["links"]:
        src, dst = os.path.join(d, x), os.path.join(wt, x)
        if not os.path.lexists(src):
            err(t("base.link_missing", x=x, name=name))
            rc = 1
            continue
        if os.path.islink(dst):
            old = link_target(dst)
            if old == os.path.realpath(src):
                out(t("base.link_ok", x=x))
                continue
            os.unlink(dst)
            out(t("base.link_replaced", x=x, old=tilde(old)))
        elif os.path.lexists(dst):
            err(t("base.link_real", x=x, dst=q(dst)))
            rc = 1
            continue
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(src, dst)
        out(f"  {x} -> {tilde(src)}")
        if git(wt, "check-ignore", "-q", x)[0] != 0:
            err(t("base.link_not_ignored", x=x))
    return rc


# --------------------------------------------------------------------------------------------
# install mode
# --------------------------------------------------------------------------------------------
# Output of a strict offline install that misses a package in the store.
OFFLINE_MISS = {"pnpm": ("ERR_PNPM_NO_OFFLINE_TARBALL", "ERR_PNPM_NO_OFFLINE_META", "ERR_PNPM_NO_OFFLINE"),
                "npm": ("ENOTCACHED",)}
_INSTALL_CMD = re.compile(r"(^|[\s;&|(])(corepack\s+)?(pnpm|npm|yarn)\s+(install|i|ci|add)(\s|$)")


def install_command(b, online):
    """Shell command that installs a working copy from the base's store, or None if unsupported."""
    store = q(b["store_dir"])
    if b["install_command"]:
        return b["install_command"].replace("{store}", store)
    pm = b["package_manager"]
    if pm == "pnpm":
        runner = "corepack pnpm" if any(re.search(r"\bcorepack\s+pnpm\b", c) for c in b["prepare"]) else "pnpm"
        return f"{runner} install --frozen-lockfile {'--prefer-offline' if online else '--offline'} --store-dir {store}"
    if pm == "npm":
        return f"npm ci {'--prefer-offline' if online else '--offline'} --cache {store} --no-audit --no-fund"
    return None   # yarn: offline needs a mirror configured in the repo's own .yarnrc


def link_prepare(b):
    """Commands run in the working copy after the install: `link_prepare`, else `prepare` without installs."""
    if b["link_prepare"] is not None:
        return list(b["link_prepare"])
    return [c for c in b["prepare"] if not _INSTALL_CMD.search(c)]


def _log_path(name, wt):
    h = hashlib.sha1(wt.encode()).hexdigest()[:10]
    return state_path(name, f"install-{h}.log")


def install(name, b, wt, online, out=_out, err=_err):
    """Install mode of `base link`: real dependency dirs in the working copy from the base's store."""
    cmd = install_command(b, online)
    if not cmd:
        err(t("base.install_unsupported", pm=b["package_manager"] or "?", name=name))
        return 2
    try:
        st = json.loads(state_path(name, "json").read_text())
    except (OSError, ValueError):
        st = {}
    if not b["install_command"] and not online and (st.get("store") != b["store_dir"]
                                                   or not os.path.isdir(b["store_dir"])):
        err(t("base.store_not_ready", name=name, store=tilde(b["store_dir"])))
        return 1
    for x in b["links"]:   # symlinks left from link mode: the install would write through them
        dst = os.path.join(wt, x)
        if os.path.islink(dst) and base_of_path(link_target(dst) or ""):
            os.unlink(dst)
            out(t("base.install_unlinked", x=x))
    log_file = _log_path(name, wt)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    env = build_env(name, b, err, store_env(b))
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    out(t("base.installing", name=name, store=tilde(b["store_dir"]), log=tilde(log_file)))
    with open(log_file, "w") as log:
        steps = []
        if b["submodules"] and (Path(wt) / ".gitmodules").exists():
            rc, sub = git(wt, "submodule", "status", "--recursive")
            if any(ln.startswith("-") for ln in sub.splitlines()):
                steps.append("git submodule update --init --recursive")
        steps += [cmd] + link_prepare(b)
        for c in steps:
            out(f"$ {c}")
            tail = deque(maxlen=40)
            t1 = time.time()
            rc = run_logged(c, wt, env, log, tail.append)
            if rc != 0:
                text = "\n".join(tail)
                if c == cmd and not online and any(code in text for code in OFFLINE_MISS.get(b["package_manager"], ())):
                    err(t("base.offline_miss", name=name))
                else:
                    err(t("base.cmd_failed", rc=rc, cmd=c, log=tilde(log_file)))
                for ln in list(tail)[-15:]:
                    err("    " + ln)
                return 1
            out(t("base.step_done", s=f"{time.time() - t1:.0f}"))
    missing = [x for x in b["links"] if not os.path.lexists(os.path.join(wt, x))]
    if missing:
        err(t("base.install_missing", names=", ".join(missing)))
    for x in b["links"]:
        if os.path.lexists(os.path.join(wt, x)) and git(wt, "check-ignore", "-q", x)[0] != 0:
            err(t("base.link_not_ignored", x=x))
    out(t("base.installed", wt=tilde(wt), s=f"{time.time() - t0:.0f}"))
    return 0


def unlink(worktree, out=_out, err=_err):
    wt = os.path.realpath(os.path.expanduser(worktree))
    name, b = for_worktree(wt, None, lambda m: None) if os.path.isdir(wt) else (None, None)
    if b and b["mode"] == "install":
        out(t("base.unlink_install", name=name))
    names = {x for b in config.get().bases.values() for x in b["links"]}
    n = 0
    for x in sorted(names):
        dst = os.path.join(wt, x)
        if os.path.islink(dst) and base_of_path(link_target(dst) or ""):
            os.unlink(dst)
            n += 1
            out(t("base.unlinked", x=x))
    out(t("base.unlinked_total", n=n) + ("" if n else t("base.unlinked_none")))
    return 0


def status():
    """[{name, dir, preset, mode, store_dir, store_ready, head, ref, ref_sha, up_to_date, synced, prepared_at,
    ok, links, readonly, locked, integrity}]"""
    res = []
    for n, b in sorted(config.get().bases.items()):
        try:
            st = json.loads(state_path(n, "json").read_text())
        except (OSError, ValueError):
            st = {}
        cur = git(b["dir"], "rev-parse", "HEAD")[1].strip() if os.path.isdir(b["dir"]) else ""
        tip = git(b["repo"], "rev-parse", "--verify", "-q", b["ref"])[1].strip() if b["repo"] else ""
        exists = os.path.isdir(b["dir"])
        res.append({"name": n, "dir": b["dir"], "repo": b["repo"], "preset": b["preset"], "mode": b["mode"],
                    "store_dir": b["store_dir"] if b["mode"] == "install" else None,
                    "store_ready": b["mode"] == "install" and st.get("store") == b["store_dir"]
                    and os.path.isdir(b["store_dir"]), "head": cur or None,
                    "ref": b["ref"], "ref_sha": tip or None, "up_to_date": bool(cur and cur == tip),
                    "synced": st.get("synced"), "prepared_at": st.get("prepared_at"), "ok": bool(st.get("ok")),
                    "links": b["links"], "readonly": b["readonly"], "locked": exists and is_locked(b, b["dir"]),
                    "integrity": integrity(n, b) if exists else {"recorded": False, "changed": [],
                                                                  "changed_count": 0}})
    return res
