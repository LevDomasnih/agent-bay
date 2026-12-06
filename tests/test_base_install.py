"""Shared base in install mode: `base link` runs an offline install from the base's store in the working copy.

A fake `pnpm` on PATH stands in for the real one: it fills the store when it runs in the base and, with
--offline, refuses to install a lockfile whose packages are not in the store.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import IsolatedConfig
from test_worktree_safety import GIT_ENV, SCRIPT, run

FAKE_PNPM = r"""#!/bin/sh
echo "$PWD $*" >> "$FAKE_CALLS"
store="$npm_config_store_dir"
offline=0
while [ $# -gt 0 ]; do
  case "$1" in
    --store-dir) store="$2"; shift ;;
    --offline) offline=1 ;;
  esac
  shift
done
lock=$(cat lock.txt)
if [ "$offline" = 1 ] && [ ! -f "$store/pkg-$lock" ]; then
  echo " ERR_PNPM_NO_OFFLINE_TARBALL  A package is missing from the store"
  exit 1
fi
mkdir -p "$store" node_modules/pkg
touch "$store/pkg-$lock" node_modules/pkg/index.js
printf '%s' "$MY_TOKEN" > node_modules/.token-seen
echo "installed $lock"
"""

SECRET = "s3cr3t-value-never-printed"


class InstallModeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="agent-ops-inst-")))
        self.root = self.tmp / "root"
        self.root.mkdir()
        self.genv = dict(os.environ, **GIT_ENV)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "pnpm").write_text(FAKE_PNPM)
        (bin_dir / "pnpm").chmod(0o755)
        self.calls = self.tmp / "calls"
        self.genv.update(PATH=f"{bin_dir}:{os.environ['PATH']}", FAKE_CALLS=str(self.calls), TEST_SECRET=SECRET)
        origin = self.tmp / "origin.git"
        run("git", "init", "-q", "--bare", "-b", "main", str(origin), env=self.genv)
        self.main = self.root / "app"
        run("git", "clone", "-q", str(origin), str(self.main), env=self.genv)
        (self.main / ".gitignore").write_text("node_modules\n.nuxt\n")
        (self.main / "lock.txt").write_text("v1\n")
        run("git", "add", ".", cwd=self.main, env=self.genv)
        run("git", "commit", "-qm", "init", cwd=self.main, env=self.genv)
        run("git", "push", "-q", "origin", "HEAD:main", cwd=self.main, env=self.genv)
        self.base_dir = self.tmp / "bases" / "app"
        self.store = self.tmp / "stores" / "app"
        self.config = self.tmp / "config.toml"
        self.write_config()
        self.wt = self.root / "app-wt-task"
        run("git", "-C", str(self.main), "worktree", "add", "-q", "-b", "task/x", str(self.wt), env=self.genv)

    def write_config(self, extra=""):
        self.config.write_text(f"""
[bases.app]
preset = "pnpm"
repo = "{self.main}"
dir = "{self.base_dir}"
store_dir = "{self.store}"
links = ["node_modules", ".nuxt"]
hash_files = ["lock.txt"]
prepare = ["pnpm install --frozen-lockfile", "mkdir -p .nuxt && touch .nuxt/tsconfig.json"]
env = ["MY_TOKEN=${{TEST_SECRET}}"]
{extra}
""")

    def tearDown(self):
        subprocess.run(["chmod", "-R", "u+w", str(self.tmp)])
        subprocess.run(["rm", "-rf", str(self.tmp)])

    def agent_ops(self, *args):
        env = dict(self.genv, AGENT_OPS_CONFIG=str(self.config), AGENT_OPS_WORKTREES_ROOTS=str(self.root),
                   AGENT_OPS_GENERAL_STATE_DIR=str(self.tmp / "state"), AGENT_OPS_LANG="en")
        p = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.tmp, env=env, capture_output=True,
                           text=True)
        self.assertNotIn(SECRET, p.stdout + p.stderr)
        return p

    def wt_calls(self):
        return [ln for ln in self.calls.read_text().splitlines() if ln.startswith(str(self.wt))]

    def test_preset_pnpm_defaults_to_install_mode(self):
        with IsolatedConfig('[bases.a]\npreset = "pnpm"\nrepo = "/x"\n[bases.b]\npreset = "npm"\nrepo = "/x"\n'
                            '[bases.c]\nrepo = "/x"\nprepare = ["corepack pnpm install"]\n'
                            '[bases.d]\npreset = "pnpm"\nmode = "link"\nrepo = "/x"\n') as c:
            modes = {n: b["mode"] for n, b in c.settings.bases.items()}
            self.assertEqual(modes, {"a": "install", "b": "link", "c": "install", "d": "link"})
            self.assertTrue(c.settings.bases["a"]["store_dir"].endswith("/stores/a"))

    def test_link_installs_real_dirs_from_the_store(self):
        p = self.agent_ops("base", "link", str(self.wt))          # store not filled yet
        self.assertEqual(p.returncode, 1)
        self.assertIn("base sync app", p.stderr)
        self.assertFalse(os.path.lexists(self.wt / "node_modules"))

        self.assertEqual(self.agent_ops("base", "sync", "app").returncode, 0)
        self.assertTrue((self.store / "pkg-v1").exists())        # the base filled its own store
        st = json.loads(self.agent_ops("base", "status", "--json").stdout)[0]
        self.assertEqual((st["mode"], st["store_ready"]), ("install", True))

        p = self.agent_ops("base", "link", str(self.wt))
        self.assertEqual(p.returncode, 0, p.stderr)
        for x in ("node_modules", ".nuxt"):
            self.assertTrue((self.wt / x).is_dir() and not (self.wt / x).is_symlink(), x)
        self.assertTrue((self.wt / ".nuxt" / "tsconfig.json").exists())   # prepare ran in the worktree
        self.assertEqual((self.wt / "node_modules" / ".token-seen").read_text(), SECRET)  # env reached it
        call = self.wt_calls()[-1]
        self.assertIn("install --frozen-lockfile --offline --store-dir", call)
        self.assertIn(str(self.store), call)

        p = self.agent_ops("base", "unlink", str(self.wt))       # nothing to remove in install mode
        self.assertEqual(p.returncode, 0)
        self.assertIn("install mode", p.stdout)
        self.assertTrue((self.wt / "node_modules").is_dir())
        self.assertEqual(run("git", "-C", str(self.wt), "status", "--porcelain"), "")

    def test_missing_package_fails_offline_with_a_hint(self):
        self.agent_ops("base", "sync", "app")
        (self.wt / "lock.txt").write_text("v2\n")                 # a new dependency in the branch
        p = self.agent_ops("base", "link", str(self.wt))
        self.assertEqual(p.returncode, 1)
        self.assertIn("lacks packages", p.stderr)
        self.assertIn("base sync app", p.stderr)
        self.assertIn("--allow-online", p.stderr)
        self.assertNotIn("--prefer-offline", self.calls.read_text())   # no silent online retry

        p = self.agent_ops("base", "link", str(self.wt), "--allow-online")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--prefer-offline", self.wt_calls()[-1])
        self.assertTrue((self.store / "pkg-v2").exists())

    def test_old_symlinks_are_replaced_and_base_is_untouched(self):
        self.agent_ops("base", "sync", "app")
        os.symlink(self.base_dir / "node_modules", self.wt / "node_modules")   # left from link mode
        before = sorted(os.listdir(self.base_dir / "node_modules"))
        p = self.agent_ops("base", "link", str(self.wt))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((self.wt / "node_modules").is_symlink())
        self.assertEqual(sorted(os.listdir(self.base_dir / "node_modules")), before)
        self.assertIn("old symlink", p.stdout)

    def test_yarn_is_not_supported_without_install_command(self):
        self.write_config('package_manager = "yarn"\nmode = "install"')
        p = self.agent_ops("base", "link", str(self.wt))
        self.assertEqual(p.returncode, 2)
        self.assertIn("not supported", p.stderr)
        self.assertIn("install_command", p.stderr)


if __name__ == "__main__":
    unittest.main()
