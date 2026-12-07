"""Code-review providers: where a branch's merge/pull request state comes from.

A provider answers one question for cleanup: is there an MR/PR for this branch, and is it open,
merged or closed (plus its head sha). Without a provider for a remote, a worktree counts as removable
only when its HEAD is already in origin/<default branch>.

Result shape: {"state": "opened" | "merged" | "closed" | "none" | "error", "iid", "url", "sha", "error"}.
"""
import re
import threading

from agent_bay import config

_instances = None
_lock = threading.Lock()


def project_path_from_url(url):
    """(host, "group/project") from an ssh or https remote URL."""
    url = url.strip()
    m = re.match(r"^(?:ssh://)?(?:[^@/]+@)?([^:/]+)(?::\d+)?[:/](.+?)(?:\.git)?/?$", url) \
        if not url.startswith(("http://", "https://")) else None
    m = m or re.match(r"^https?://(?:[^@/]+@)?([^/]+)/(.+?)(?:\.git)?/?$", url)
    if not m:
        return None, None
    return m.group(1), m.group(2)


def configured():
    """{name: provider} for the providers enabled in the config."""
    global _instances
    with _lock:
        if _instances is None:
            from agent_bay.providers.github import GitHub
            from agent_bay.providers.gitlab import GitLab
            classes = {"gitlab": GitLab, "github": GitHub}
            S = config.get()
            _instances = {n: classes[n](S.providers[n]) for n in classes if n in S.providers}
    return _instances


def reset():
    global _instances
    with _lock:
        _instances = None


def for_host(host):
    if not host:
        return None
    for p in configured().values():
        if p.matches(host):
            return p
    return None


def get(name):
    return configured().get(name)


def enabled():
    return bool(configured())


def pick(items, state_of):
    """Prefer an open request, then merged, then closed, then the first one."""
    for wanted in (("opened",), ("merged",), ("closed",)):
        for it in items:
            if state_of(it) in wanted:
                return it
    return items[0] if items else None
