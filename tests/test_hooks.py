"""Claude Code hooks: decisions, throttled signals, settings.json merge, fail-open CLI.

Run: python3 -m unittest discover -s tests
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, IsolatedConfig

from agent_bay import capacity, config, hooks

SHIM = ROOT / "scripts" / "agent_bay.py"


def snap(slots, state="available", limiter="cpu"):
    return {"slots": slots, "state": state, "limiter": limiter, "ts": 0,
            "metrics": {"load1": 1.0, "cpus": 8, "mem_free_pct": 50, "swap_used_mb": 0, "disk_free_gb": 100,
                        "psi_some_avg10": None}}


class PreToolUse(unittest.TestCase):
    def test_decision_table(self):
        h = dict(config.DEFAULTS["hooks"])
        self.assertEqual(hooks.decide_pre_tool_use(snap(3), 1, h), (None, 2))
        self.assertEqual(hooks.decide_pre_tool_use(snap(2), 2, h), ("ask", 0))
        self.assertEqual(hooks.decide_pre_tool_use(snap(0, "overloaded", "swap"), 0, dict(h, on_overload="deny")),
                         ("deny", 0))
        self.assertEqual(hooks.decide_pre_tool_use(snap(0, "full"), 0, dict(h, on_full="allow")), (None, 0))

    def test_launches_are_reserved(self):
        with IsolatedConfig(""), mock.patch.object(capacity, "measure", return_value=snap(1)), \
                mock.patch.object(hooks, "consumers_line", return_value="repo-a (90% CPU, 2 GB)"):
            first = hooks.handle("PreToolUse", {"tool_name": "Agent", "session_id": "s"}, now=1000)
            self.assertNotIn("permissionDecision", first["hookSpecificOutput"])
            self.assertIn("additionalContext", first["hookSpecificOutput"])
            second = hooks.handle("PreToolUse", {"tool_name": "Agent", "session_id": "s"}, now=1010)
            out = second["hookSpecificOutput"]
            self.assertEqual(out["permissionDecision"], "ask")
            self.assertIn("repo-a", out["permissionDecisionReason"])
            later = hooks.handle("PreToolUse", {"tool_name": "Agent", "session_id": "s"}, now=1010 + 3600)
            self.assertNotIn("permissionDecision", later["hookSpecificOutput"])

    def test_other_tools_are_ignored(self):
        with IsolatedConfig(""):
            self.assertIsNone(hooks.handle("PreToolUse", {"tool_name": "Bash"}, now=1))


class Signals(unittest.TestCase):
    def run_sig(self, value, now, event="UserPromptSubmit"):
        with mock.patch.object(capacity, "cached_measure", return_value=value), \
                mock.patch.object(hooks, "consumers_line", return_value=""):
            return hooks.handle(event, {"session_id": "s1"}, now=now)

    def test_only_changes_and_throttled(self):
        with IsolatedConfig(""):
            self.assertIsNone(self.run_sig(snap(3), 0))                     # first look, all fine: silent
            self.assertIsNone(self.run_sig(snap(3), 100))                   # no change
            full = self.run_sig(snap(0, "full"), 200)
            self.assertIn("0", full["hookSpecificOutput"]["additionalContext"])
            self.assertIsNone(self.run_sig(snap(4), 300))                   # changed, but within 10 min
            freed = self.run_sig(snap(4), 200 + 601)
            self.assertIn("4", freed["hookSpecificOutput"]["additionalContext"])
            self.assertEqual(freed["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
            over = self.run_sig(snap(0, "overloaded", "swap"), 200 + 1300)
            self.assertIn("overloaded", over["hookSpecificOutput"]["additionalContext"])

    def test_tampered_base_is_reported_once_per_change(self):
        from agent_bay import bases
        bad = [{"name": "web", "changed": ["node_modules/node_modules"], "changed_count": 1}]
        with IsolatedConfig(""), mock.patch.object(bases, "tampered", return_value=bad):
            first = self.run_sig(snap(3), 0)
            self.assertIn("node_modules/node_modules", first["hookSpecificOutput"]["additionalContext"])
            self.assertIsNone(self.run_sig(snap(3), 100))
        with IsolatedConfig(""), mock.patch.object(bases, "tampered", return_value=[]):
            self.assertIsNone(self.run_sig(snap(3), 0))

    def test_post_tool_use_checks_rarely(self):
        with IsolatedConfig(""):
            with mock.patch.object(capacity, "cached_measure", return_value=snap(0, "full")) as m:
                hooks.handle("PostToolUse", {"session_id": "x"}, now=0)
                hooks.handle("PostToolUse", {"session_id": "x"}, now=10)
                self.assertEqual(m.call_count, 1)


class InstallHooks(unittest.TestCase):
    def test_merge_is_idempotent_and_keeps_foreign_hooks(self):
        with IsolatedConfig(""):
            frag = hooks.fragment("agent-bay")
            current = {"model": "x", "hooks": {"PreToolUse": [
                {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-guard.sh"}]}]}}
            once = hooks.merge(current, frag)
            twice = hooks.merge(once, frag)
            self.assertEqual(once, twice)
            self.assertEqual(len(once["hooks"]["PreToolUse"]), 2)
            self.assertEqual(once["model"], "x")
            removed = hooks.merge(once, frag, remove=True)
            self.assertEqual(removed, current)

    def test_merge_replaces_hooks_installed_under_the_old_name(self):
        with IsolatedConfig(""):
            old = hooks.merge({}, hooks.fragment("/opt/agent-ops/scripts/agent-ops"))
            new = hooks.merge(old, hooks.fragment("agent-bay"))
            self.assertEqual(new, hooks.merge({}, hooks.fragment("agent-bay")))

    def test_apply_writes_backup(self):
        with IsolatedConfig("") as c:
            path = c.tmp / "settings.json"
            path.write_text('{"theme": "dark"}\n')
            res = hooks.apply_settings(path, prefix="agent-bay")
            self.assertTrue(res["changed"])
            self.assertEqual(json.loads(Path(res["backup"]).read_text()), {"theme": "dark"})
            data = json.loads(path.read_text())
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(data["hooks"]["PreToolUse"][0]["matcher"], "Agent|Task")
            self.assertFalse(hooks.apply_settings(path, prefix="agent-bay")["changed"])
            path.write_text("{broken")
            with self.assertRaises(ValueError):
                hooks.apply_settings(path, prefix="agent-bay")


class FailOpen(unittest.TestCase):
    def test_garbage_input(self):
        p = subprocess.run([sys.executable, str(SHIM), "hook", "PreToolUse"], input="not json",
                           capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
