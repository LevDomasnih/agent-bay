"""Claude Code hooks: capacity signals delivered to the agent without it asking.

`agent-bay hook <Event>` reads the hook JSON from stdin and prints the hook JSON answer (or nothing).

- PreToolUse on the subagent tool (Agent/Task): when no slot is free, answers ask/deny with the
  reason and who loads the machine; otherwise adds "after this launch about N more fit".
- UserPromptSubmit / PostToolUse / PostToolBatch / SessionStart: a short note only when the
  machine state changes (freed up / full / overloaded), at most once per interval per session, and
  once per change when a shared base was modified after its sync.

Hooks fail open: any error means no output and exit code 0, so a bug here never blocks an agent.
"""
import json
import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path

from agent_bay import capacity, config, sysinfo
from agent_bay.i18n import t

EVENTS = {"pretooluse": "PreToolUse", "posttooluse": "PostToolUse", "posttoolbatch": "PostToolBatch",
          "userpromptsubmit": "UserPromptSubmit", "sessionstart": "SessionStart"}
SIGNAL_EVENTS = ("PostToolUse", "PostToolBatch", "UserPromptSubmit", "SessionStart")


def normalize_event(name):
    return EVENTS.get(re.sub(r"[^a-z]", "", (name or "").lower()))


# --------------------------------------------------------------------------------------------
# small state files under <state_dir>/hooks, guarded by a lock
# --------------------------------------------------------------------------------------------
class Locked:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        import fcntl
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(self.path.with_suffix(".lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        try:
            self.data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            self.data = {}
        return self

    def save(self):
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self.data))
        os.replace(tmp, self.path)

    def __exit__(self, *exc):
        self.f.close()


def _hooks_dir():
    return config.get().state / "hooks"


def recent_launches(now, record=False, session=None):
    """Number of subagent launches inside the grace window (they may not load the machine yet)."""
    grace = float(config.get().h["launch_grace_minutes"]) * 60
    with Locked(_hooks_dir() / "launches.json") as st:
        items = [x for x in st.data.get("launches", []) if now - x.get("ts", 0) < grace]
        n = len(items)
        if record:
            items.append({"ts": now, "session": session})
        st.data["launches"] = items
        st.save()
    return n


# --------------------------------------------------------------------------------------------
# texts
# --------------------------------------------------------------------------------------------
def _gb(mb):
    return f"{mb / 1024:.1f}"


def metrics_line(m):
    mm = m["metrics"]
    parts = [t("hook.m.load", l1=mm["load1"], cpus=mm["cpus"]), t("hook.m.mem", free=mm["mem_free_pct"]),
             t("hook.m.swap", gb=_gb(mm["swap_used_mb"])), t("hook.m.disk", gb=mm["disk_free_gb"])]
    if mm.get("psi_some_avg10") is not None:
        parts.append(t("hook.m.psi", v=mm["psi_some_avg10"]))
    return ", ".join(parts)


def consumers_line(top):
    try:
        owners = capacity.consumers(top=max(top, 4))["owners"][:top]
    except Exception:  # noqa: BLE001 - a hint is optional
        return ""
    return "; ".join(t("hook.owner", owner=o["owner"], cpu=o["cpu_pct"], gb=o["rss_gb"]) for o in owners)


def limiter_label(lim):
    return t("limiter." + lim)


# --------------------------------------------------------------------------------------------
# handlers
# --------------------------------------------------------------------------------------------
def decide_pre_tool_use(m, reserved, h):
    """(decision or None, effective slots). decision: "ask" | "deny" | None (no decision)."""
    eff = max(0, m["slots"] - reserved)
    if eff > 0:
        return None, eff
    policy = h["on_overload"] if m["state"] == "overloaded" else h["on_full"]
    return (policy if policy in ("ask", "deny") else None), eff


def pre_tool_use(inp, now):
    S = config.get()
    if inp.get("tool_name") not in S.h["agent_tools"]:
        return None
    m = capacity.measure(with_procs=False)
    reserved = recent_launches(now)
    decision, eff = decide_pre_tool_use(m, reserved, S.h)
    out = {"hookEventName": "PreToolUse"}
    if eff > 0:
        recent_launches(now, record=True, session=inp.get("session_id"))
        out["additionalContext"] = t("hook.pre.ok", left=eff - 1, lim=limiter_label(m["limiter"]))
        return {"hookSpecificOutput": out}
    head = t("hook.pre.overloaded") if m["state"] == "overloaded" else t("hook.pre.full")
    text = head + " " + t("hook.pre.detail", lim=limiter_label(m["limiter"]), metrics=metrics_line(m))
    if reserved:
        text += " " + t("hook.pre.reserved", n=reserved, min=f"{float(S.h['launch_grace_minutes']):g}")
    who = consumers_line(int(S.h["top"]))
    if who:
        text += " " + t("hook.pre.top", who=who)
    text += " " + t("hook.pre.advice")
    if decision:
        out["permissionDecision"] = decision
        out["permissionDecisionReason"] = text
        if decision == "ask":
            recent_launches(now, record=True, session=inp.get("session_id"))
    out["additionalContext"] = text
    return {"hookSpecificOutput": out}


def signal(event, inp, now):
    """A note when the machine state changed since this session last heard about it."""
    S = config.get()
    h = S.h
    session = str(inp.get("session_id") or "default")
    with Locked(_hooks_dir() / "sessions.json") as st:
        sessions = {k: v for k, v in st.data.items() if now - v.get("seen", 0) < 2 * 86400}
        me = sessions.setdefault(session, {})
        last_check = me.get("checked")
        if event == "PostToolUse" and last_check is not None and now - last_check < float(h["check_seconds"]):
            st.data = sessions
            me["seen"] = now
            st.save()
            return None
        me["checked"] = me["seen"] = now
        st.data = sessions
        st.save()
    notes = []
    note = base_note(session, now)
    if note:
        notes.append(note)
    cap = capacity_note(event, session, h, now)
    if cap:
        notes.append(cap)
    if not notes:
        return None
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": " ".join(notes)}}


def base_note(session, now):
    """Warn once per change when a shared base was modified after its sync."""
    from agent_bay import bases
    try:
        bad = bases.tampered(ttl=float(config.get().h["measure_ttl_seconds"]))
    except Exception:  # noqa: BLE001 - optional
        return None
    key = sorted(f"{x['name']}:{x['changed_count']}" for x in bad)
    with Locked(_hooks_dir() / "sessions.json") as st:
        me = st.data.setdefault(session, {"seen": now})
        if me.get("bases_warned", []) == key:
            return None
        me["bases_warned"] = key
        st.save()
    if not bad:
        return None
    items = "; ".join(f"{x['name']} ({x['changed_count']}: {', '.join(x['changed'][:3])})" for x in bad)
    return t("hook.sig.tampered", items=items)


def capacity_note(event, session, h, now):
    m = capacity.cached_measure(float(h["measure_ttl_seconds"]))
    reserved = recent_launches(now)
    eff = max(0, m["slots"] - reserved)
    state = m["state"] if m["state"] == "overloaded" else ("available" if eff > 0 else "full")
    with Locked(_hooks_dir() / "sessions.json") as st:
        me = st.data.setdefault(session, {"seen": now})
        prev = me.get("state")
        if state == prev or (prev is None and state == "available" and event != "SessionStart"):
            if prev is None:
                me["state"] = state
                st.save()
            return None
        last = me.get("emitted")
        if last is not None and now - last < float(h["interval_minutes"]) * 60:
            return None
        me.update(state=state, emitted=now, slots=eff)
        st.save()
    lim = limiter_label(m["limiter"])
    if state == "available":
        text = t("hook.sig.start", n=eff, lim=lim) if prev is None else t("hook.sig.freed", n=eff, lim=lim)
    elif state == "full":
        text = t("hook.sig.full", lim=lim, metrics=metrics_line(m))
    else:
        who = consumers_line(int(h["top"]))
        text = t("hook.sig.overloaded", lim=lim, metrics=metrics_line(m)) + \
            (" " + t("hook.pre.top", who=who) if who else "") + " " + t("hook.sig.overloaded_advice")
    return text


def handle(event, inp, now=None):
    now = time.time() if now is None else now
    if not sysinfo.supported():
        return None
    event = normalize_event(event) or normalize_event(inp.get("hook_event_name"))
    if event == "PreToolUse":
        return pre_tool_use(inp, now)
    if event in SIGNAL_EVENTS:
        return signal(event, inp, now)
    return None


def main(event):
    try:
        raw = sys.stdin.read()
        inp = json.loads(raw) if raw.strip() else {}
        out = handle(event, inp)
    except Exception as e:  # noqa: BLE001 - fail open
        if config.getenv("AGENT_BAY_DEBUG"):
            print(f"agent-bay hook: {type(e).__name__}: {e}", file=sys.stderr)
        return 0
    if out:
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


# --------------------------------------------------------------------------------------------
# install-hooks
# --------------------------------------------------------------------------------------------
OURS = re.compile(r"agent[-_](?:bay|ops)\S*\s+hook\s")   # agent-ops: the name before 0.3


def command_prefix():
    """How settings.json should call us: the installed entry point, else the repo wrapper."""
    exe = shutil.which("agent-bay")
    if exe:
        return shlex.quote(exe)
    wrapper = Path(__file__).resolve().parent.parent / "scripts" / "agent-bay"
    if wrapper.exists():
        return shlex.quote(str(wrapper))
    return f"{shlex.quote(sys.executable)} -m agent_bay"


def fragment(prefix=None):
    S = config.get()
    prefix = prefix or command_prefix()
    matcher = "|".join(S.h["agent_tools"])

    def cmd(ev, timeout):
        return {"type": "command", "command": f"{prefix} hook {ev}", "timeout": timeout}

    return {"hooks": {
        "PreToolUse": [{"matcher": matcher, "hooks": [cmd("PreToolUse", 20)]}],
        "PostToolUse": [{"matcher": "Bash|" + matcher, "hooks": [cmd("PostToolUse", 10)]}],
        "UserPromptSubmit": [{"hooks": [cmd("UserPromptSubmit", 10)]}],
    }}


def settings_path(scope, project_dir=None):
    if scope == "user":
        return Path.home() / ".claude" / "settings.json"
    base = Path(project_dir or os.getcwd())
    return base / ".claude" / ("settings.local.json" if scope == "local" else "settings.json")


def _is_ours(group):
    return any(OURS.search(h.get("command", "") + " ") for h in group.get("hooks", []) if isinstance(h, dict))


def merge(settings, frag, remove=False):
    """settings with our hook groups replaced (or removed); other hooks are kept as they are."""
    res = json.loads(json.dumps(settings))
    hooks = res.setdefault("hooks", {})
    for ev in set(hooks) | set(frag["hooks"]):
        groups = [g for g in hooks.get(ev, []) if not (isinstance(g, dict) and _is_ours(g))]
        if not remove:
            groups += frag["hooks"].get(ev, [])
        if groups:
            hooks[ev] = groups
        else:
            hooks.pop(ev, None)
    if not hooks:
        res.pop("hooks", None)
    return res


def apply_settings(path, remove=False, prefix=None):
    """Merge into settings.json: backup, validate, atomic replace. Returns a result dict."""
    path = Path(path)
    try:
        text = path.read_text()
        current = json.loads(text) if text.strip() else {}
    except FileNotFoundError:
        text, current = None, {}
    except ValueError as e:
        raise ValueError(t("hooks.bad_json", path=path, err=e)) from e
    if not isinstance(current, dict):
        raise ValueError(t("hooks.bad_json", path=path, err="the root is not an object"))
    new = merge(current, fragment(prefix), remove=remove)
    if new == current:
        return {"path": str(path), "changed": False, "backup": None}
    new_text = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
    json.loads(new_text)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".agent-bay.tmp")
    tmp.write_text(new_text)
    if shutil.which("jq"):
        from agent_bay.util import sh
        rc, _ = sh(["jq", "empty", str(tmp)])
        if rc != 0:
            tmp.unlink()
            raise ValueError(t("hooks.jq_failed", path=tmp))
    backup = None
    if text is not None:
        backup = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        backup.write_text(text)
    os.replace(tmp, path)
    return {"path": str(path), "changed": True, "backup": str(backup) if backup else None}
