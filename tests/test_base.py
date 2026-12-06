"""Shared base: sync reruns preparation only when hashed files change, link/unlink, cleanup keeps it.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_worktree_safety import GIT_ENV, SCRIPT, run


class SharedBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="agent-ops-base-")))
        self.root = self.tmp / "root"
        self.root.mkdir()
        self.genv = dict(os.environ, **GIT_ENV)
        origin = self.tmp / "origin.git"
        run("git", "init", "-q", "--bare", "-b", "main", str(origin), env=self.genv)
        self.main = self.root / "app"
        run("git", "clone", "-q", str(origin), str(self.main), env=self.genv)
        (self.main / ".gitignore").write_text("node_modules\n.nuxt\n")
        (self.main / "lock.txt").write_text("v1\n")
        self.commit_push("init")
        self.base_dir = self.tmp / "bases" / "app"
        self.counter = self.tmp / "runs"
        self.config = self.tmp / "config.toml"
        self.config.write_text(f"""
[bases.app]
repo = "{self.main}"
dir = "{self.base_dir}"
ref = "origin/main"
links = ["node_modules", ".nuxt"]
hash_files = ["lock.txt"]
commands = ["mkdir -p node_modules .nuxt && echo run >> {self.counter}"]
""")
        self.wt = self.root / "app-wt-task"
        run("git", "-C", str(self.main), "worktree", "add", "-q", "-b", "task/x", str(self.wt), env=self.genv)

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)])

    def commit_push(self, msg):
        run("git", "add", ".", cwd=self.main, env=self.genv)
        run("git", "commit", "-qm", msg, cwd=self.main, env=self.genv)
        run("git", "push", "-q", "origin", "HEAD:main", cwd=self.main, env=self.genv)

    def agent_ops(self, *args):
        env = dict(self.genv, AGENT_OPS_CONFIG=str(self.config),
                   AGENT_OPS_WORKTREES_ROOTS=str(self.root),
                   AGENT_OPS_WORKTREES_STALE_HOURS="0",
                   AGENT_OPS_WORKTREES_EXTRA_PROBE_PATHS="",   # the base must be recognised on its own
                   AGENT_OPS_GENERAL_STATE_DIR=str(self.tmp / "state"))
        return run(sys.executable, str(SCRIPT), *args, cwd=self.tmp, env=env)

    def runs(self):
        return self.counter.read_text().count("run") if self.counter.exists() else 0

    def test_sync_link_unlink_and_cleanup(self):
        self.agent_ops("base", "sync", "app")
        self.assertEqual(self.runs(), 1)
        self.assertTrue((self.base_dir / "node_modules").is_dir())
        self.agent_ops("base", "sync", "app")            # nothing changed: no preparation
        self.assertEqual(self.runs(), 1)
        (self.main / "README").write_text("x\n")           # unrelated change: still none
        self.commit_push("readme")
        self.agent_ops("base", "sync", "app")
        self.assertEqual(self.runs(), 1)
        self.assertTrue((self.base_dir / "README").exists())
        (self.main / "lock.txt").write_text("v2\n")        # lockfile changed: rerun
        self.commit_push("lock")
        self.agent_ops("base", "sync", "app")
        self.assertEqual(self.runs(), 2)

        self.agent_ops("base", "link", str(self.wt))
        for x in ("node_modules", ".nuxt"):
            self.assertEqual(os.path.realpath(self.wt / x), str(self.base_dir / x))

        self.agent_ops("base", "unlink", str(self.wt))
        self.assertFalse(os.path.lexists(self.wt / "node_modules"))
        self.assertFalse(os.path.lexists(self.wt / ".nuxt"))
        self.agent_ops("base", "link", str(self.wt))

        data = json.loads(self.agent_ops("worktrees", "inventory", "--json"))
        cls = {os.path.realpath(r["path"]): r["class"] for r in data["rows"]}
        self.assertEqual(cls[str(self.base_dir)], "base")
        self.agent_ops("worktrees", "cleanup", "--apply")
        self.assertTrue((self.base_dir / "node_modules").is_dir())

    def test_link_refuses_real_directory(self):
        self.agent_ops("base", "sync", "app")
        (self.wt / "node_modules").mkdir()
        env = dict(self.genv, AGENT_OPS_CONFIG=str(self.config), AGENT_OPS_GENERAL_STATE_DIR=str(self.tmp / "state"))
        p = subprocess.run([sys.executable, str(SCRIPT), "base", "link", str(self.wt)], env=env,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        self.assertTrue((self.wt / "node_modules").is_dir() and not (self.wt / "node_modules").is_symlink())
        self.assertTrue((self.wt / ".nuxt").is_symlink())


if __name__ == "__main__":
    unittest.main()
