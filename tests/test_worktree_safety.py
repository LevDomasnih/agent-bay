"""End-to-end checks of the cleanup safety rules on a throwaway git setup.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "agent_ops.py"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z"}


def run(*cmd, cwd=None, env=None):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if p.returncode != 0:
        raise AssertionError(f"{cmd} failed: {p.stderr}")
    return p.stdout


class WorktreeSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="agent-ops-test-")))
        self.root = self.tmp / "root"
        self.root.mkdir()
        self.state = self.tmp / "state"
        self.genv = dict(os.environ, **GIT_ENV)
        origin = self.tmp / "origin.git"
        run("git", "init", "-q", "--bare", "-b", "main", str(origin), env=self.genv)
        self.main = self.root / "app"
        run("git", "clone", "-q", str(origin), str(self.main), env=self.genv)
        (self.main / ".gitignore").write_text("node_modules\n.nuxt\n.output\n")
        run("git", "add", ".", cwd=self.main, env=self.genv)
        run("git", "commit", "-qm", "init", cwd=self.main, env=self.genv)
        run("git", "push", "-q", "origin", "HEAD:main", cwd=self.main, env=self.genv)
        run("git", "remote", "set-head", "origin", "main", cwd=self.main, env=self.genv)
        self.wt = {}
        for name in ("donor", "user", "plain", "kept"):
            p = self.root / f"app-wt-{name}"
            run("git", "-C", str(self.main), "worktree", "add", "-q", "-b", f"task/{name}", str(p),
                env=self.genv)
            self.wt[name] = p
        # The "user" worktree borrows build output from the "donor" worktree via a symlink
        # (not node_modules: the bug was that only node_modules links were recognised).
        (self.wt["donor"] / ".nuxt").mkdir()
        os.symlink(self.wt["donor"] / ".nuxt", self.wt["user"] / ".nuxt")

    def tearDown(self):
        subprocess.run(["rm", "-rf", str(self.tmp)])

    def agent_ops(self, *args, protect="", stale_hours="0"):
        env = dict(self.genv,
                   AGENT_OPS_CONFIG=str(self.tmp / "no-config.toml"),
                   AGENT_OPS_WORKTREES_ROOTS=str(self.root),
                   AGENT_OPS_WORKTREES_STALE_HOURS=stale_hours,
                   AGENT_OPS_WORKTREES_PROTECT=protect,
                   AGENT_OPS_GITLAB_HOST="", AGENT_OPS_GITLAB_API_URL="",
                   AGENT_OPS_GENERAL_STATE_DIR=str(self.state))
        return run(sys.executable, str(SCRIPT), *args, cwd=self.tmp, env=env)

    def classes(self, protect="", stale_hours="0"):
        data = json.loads(self.agent_ops("worktrees", "inventory", "--json", protect=protect,
                                         stale_hours=stale_hours))
        return {Path(r["path"]).name: r for r in data["rows"]}

    def test_any_symlink_makes_a_donor(self):
        rows = self.classes()
        self.assertEqual(rows["app-wt-donor"]["class"], "link_donor")
        self.assertEqual(rows["app-wt-donor"]["link_dependents"], [str(self.wt["user"])])
        self.assertEqual(rows["app-wt-plain"]["class"], "removable")
        self.assertEqual(rows["app-wt-user"]["class"], "removable")

    def test_symlink_into_a_subdirectory_counts(self):
        (self.wt["plain"] / "node_modules").mkdir()
        os.symlink(self.wt["plain"] / "node_modules" / "pkg", self.wt["kept"] / "dep")
        self.assertEqual(self.classes()["app-wt-plain"]["class"], "link_donor")

    def test_protect_list(self):
        rows = self.classes(protect=f"{self.wt['kept']}:{self.root}/app-wt-pla*")
        self.assertEqual(rows["app-wt-kept"]["class"], "protected")
        self.assertEqual(rows["app-wt-plain"]["class"], "protected")

    def test_apply_keeps_donor_and_protected(self):
        out = self.agent_ops("worktrees", "cleanup", "--apply", protect=str(self.wt["kept"]))
        self.assertTrue(self.wt["donor"].exists(), out)
        self.assertTrue(self.wt["kept"].exists(), out)
        self.assertFalse(self.wt["plain"].exists(), out)
        # The user of the donor is itself safe to remove; the donor stays until links are gone.
        self.assertFalse(self.wt["user"].exists(), out)
        self.assertTrue((self.wt["donor"] / ".nuxt").is_dir())


    def test_ignored_secrets_block_removal(self):
        # an ignore rule local to the worktree, so nothing new needs committing
        for name in ("plain", "kept"):
            excl = run("git", "-C", str(self.wt[name]), "rev-parse", "--git-path", "info/exclude").strip()
            excl = Path(excl) if os.path.isabs(excl) else self.wt[name] / excl
            excl.parent.mkdir(parents=True, exist_ok=True)
            excl.write_text(".env\n*.tfstate\ninventories/local\n")
        (self.wt["plain"] / ".env").write_text("SECRET_VALUE_DO_NOT_PRINT\n")
        (self.wt["plain"] / "inventories").mkdir()
        (self.wt["plain"] / "inventories" / "local").write_text("x\n")
        (self.wt["kept"] / "node_modules").mkdir()          # safe ignored names do not block
        out = self.agent_ops("worktrees", "inventory", "--json")
        self.assertNotIn("SECRET_VALUE_DO_NOT_PRINT", out)
        rows = {Path(r["path"]).name: r for r in json.loads(out)["rows"]}
        self.assertEqual(rows["app-wt-plain"]["class"], "ignored_files")
        self.assertIn(".env", rows["app-wt-plain"]["ignored_unsafe"])
        self.assertIn(".env", rows["app-wt-plain"]["command"])
        self.assertEqual(rows["app-wt-kept"]["class"], "removable")
        out = self.agent_ops("worktrees", "cleanup", "--apply")
        self.assertNotIn("SECRET_VALUE_DO_NOT_PRINT", out)
        self.assertTrue((self.wt["plain"] / ".env").exists(), out)
        self.assertFalse(self.wt["kept"].exists(), out)

    def test_recent_work_blocks_removal(self):
        old = time.time() - 3 * 86400
        for name in ("plain", "kept"):
            p = self.wt[name]
            gitdir = Path(run("git", "-C", str(p), "rev-parse", "--absolute-git-dir").strip())
            for base in (p, gitdir):
                for dirpath, dirs, files in os.walk(base):
                    for f in files + dirs:
                        os.utime(os.path.join(dirpath, f), (old, old), follow_symlinks=False)
                os.utime(base, (old, old))
            os.utime(p / ".git", (old, old))
        os.utime(self.wt["plain"] / ".gitignore", None)      # someone touched a tracked file just now
        rows = self.classes(stale_hours="24")
        self.assertEqual(rows["app-wt-plain"]["class"], "recent")
        self.assertEqual(rows["app-wt-kept"]["class"], "removable")


if __name__ == "__main__":
    unittest.main()
