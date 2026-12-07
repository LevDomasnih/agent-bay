"""Small helpers shared by the modules: subprocess wrappers and path formatting."""
import os
import re
import subprocess
from pathlib import Path

from agent_bay import config

HOME = Path.home()
GIT_ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C", GIT_OPTIONAL_LOCKS="0")


def sh(cmd, cwd=None, timeout=300, env=None):
    """(exit code, stdout); never raises for a missing binary or a timeout."""
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           env=env or GIT_ENV, errors="replace")
        return p.returncode, p.stdout
    except (subprocess.TimeoutExpired, OSError):
        return 1, ""


def git(path, *args, timeout=120):
    return sh(["git", "-C", str(path), "--no-optional-locks", *args], timeout=timeout)


def tilde(p):
    p = str(p)
    h = str(HOME)
    return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p


def probe_ok(p):
    S = config.get()
    s = str(p)
    return s.startswith(S.probe_prefixes) or s.rstrip("/") in S.base_dirs


def real(p):
    return os.path.realpath(p) if probe_ok(p) else str(p)


def root_of(p):
    """The configured root containing path p, or None."""
    p = str(p)
    for r in config.get().roots:
        if p.startswith(str(r) + "/"):
            return r
    return None


def rel(p):
    """Path relative to its root when there is a single root, else ~-shortened."""
    p = str(p)
    roots = config.get().roots
    r = root_of(p)
    if r is not None and len(roots) == 1:
        return p[len(str(r)) + 1:]
    return tilde(p)


def gb(kb):
    return round((kb or 0) / 1048576, 1)


def shown(p):
    """A path as printed. In demo fixture mode (the docs/demo recordings only) paths under $HOME are
    shortened to ~/..., so the recorded lines fit the frame; normal output is unchanged."""
    from agent_bay import sysinfo
    return tilde(p) if sysinfo.fixture() else str(p)


def q(p):
    """Shell-quote a path for printed commands."""
    p = shown(p)
    return p if re.fullmatch(r"[A-Za-z0-9_./~@+-]+", p) else "'" + p.replace("'", "'\\''") + "'"


def base_of_path(p):
    """Base name if p is a shared base dir (or inside one), else None."""
    dirs = config.get().base_dirs
    for c in {str(p).rstrip("/"), os.path.realpath(str(p))}:
        for d, n in dirs.items():
            if c == d or c.startswith(d + "/"):
                return n
    return None


def wt_dirs():
    S = config.get()
    return [d for r in S.roots for d in r.glob(f"*{S.marker}*")] if S.marker else []
