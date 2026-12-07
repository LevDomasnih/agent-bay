"""agent-ops -> agent-bay: the old command, config path, environment variables and dirs keep working.

Run: python3 -m unittest discover -s tests
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, IsolatedConfig, config


class LegacyEnv(unittest.TestCase):
    def test_old_variables_are_read_when_new_ones_are_missing(self):
        env = {"AGENT_OPS_WORKTREES_ROOTS": "/old", "AGENT_OPS_LANG": "ru"}
        cfg = config.build({}, environ=env)
        self.assertEqual(cfg["worktrees"]["roots"], ["/old"])
        self.assertEqual(cfg["general"]["lang"], "ru")

    def test_new_variables_win(self):
        env = {"AGENT_OPS_WORKTREES_ROOTS": "/old", "AGENT_BAY_WORKTREES_ROOTS": "/new"}
        self.assertEqual(config.build({}, environ=env)["worktrees"]["roots"], ["/new"])


class LegacyPaths(unittest.TestCase):
    def setUp(self):
        self.home = Path(os.path.realpath(tempfile.mkdtemp(prefix="agent-bay-home-")))
        self.saved_env = dict(os.environ)
        for k in list(os.environ):
            if k.startswith(("AGENT_BAY_", "AGENT_OPS_")) or k in ("XDG_STATE_HOME", "XDG_CACHE_HOME"):
                del os.environ[k]
        self.patch = mock.patch.object(config, "HOME", self.home)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        os.environ.clear()
        os.environ.update(self.saved_env)
        config.reload()
        shutil.rmtree(self.home, ignore_errors=True)

    def write(self, rel, text):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def test_new_config_path_by_default(self):
        self.assertEqual(config.config_path(), self.home / ".config/agent-bay/config.toml")

    def test_old_config_used_while_new_is_missing_with_one_notice(self):
        old = self.write(".config/agent-ops/config.toml",
                         f'[general]\nstate_dir = "{self.home}/state"\nconfig_version = 2\n')
        self.assertEqual(config.config_path(), old)
        notes = []
        s = config.load(warn=notes.append)
        self.assertEqual(s.path, old)
        self.assertEqual(len(notes), 1)
        self.assertIn("agent-bay/config.toml", notes[0])
        config.load(warn=notes.append)
        self.assertEqual(len(notes), 1)                       # once only
        self.assertFalse((self.home / ".config/agent-bay").exists())

    def test_new_config_wins_over_old(self):
        self.write(".config/agent-ops/config.toml", "")
        new = self.write(".config/agent-bay/config.toml", "")
        self.assertEqual(config.config_path(), new)

    def test_old_config_env_variable(self):
        p = self.write("elsewhere.toml", "")
        os.environ["AGENT_OPS_CONFIG"] = str(p)
        self.assertEqual(config.config_path(), p)

    def test_existing_old_state_dir_stays_in_use(self):
        self.assertEqual(config._xdg("XDG_STATE_HOME", ".local/state"), str(self.home / ".local/state/agent-bay"))
        (self.home / ".local/state/agent-ops").mkdir(parents=True)
        self.assertEqual(config._xdg("XDG_STATE_HOME", ".local/state"), str(self.home / ".local/state/agent-ops"))
        (self.home / ".local/state/agent-bay").mkdir(parents=True)
        self.assertEqual(config._xdg("XDG_STATE_HOME", ".local/state"), str(self.home / ".local/state/agent-bay"))


class LegacyCommand(unittest.TestCase):
    def test_checkout_alias_runs(self):
        for script in ("agent_ops.py", "agent_bay.py"):
            p = subprocess.run([sys.executable, str(ROOT / "scripts" / script), "--version"],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(p.stdout.startswith("agent-bay "))

    def test_alias_notice_only_on_a_terminal_and_never_for_hooks(self):
        from agent_bay import cli
        with IsolatedConfig(""):
            for argv, tty, expect in ((["config", "show"], True, True), (["config", "show"], False, False),
                                      (["hook", "PreToolUse"], True, False)):
                err = io.StringIO()
                err.isatty = lambda tty=tty: tty
                with mock.patch.object(sys, "stderr", err), mock.patch.object(cli, "main") as m:
                    cli.main_legacy(argv)
                m.assert_called_once_with(argv, prog="agent-ops")
                self.assertEqual("agent-ops" in err.getvalue(), expect, argv)


if __name__ == "__main__":
    unittest.main()
