"""Config loading, version-1 compatibility, migration and presets.

Run: python3 -m unittest discover -s tests
"""
import json
import unittest
from pathlib import Path

from helpers import ROOT, IsolatedConfig, config

V1 = """# old style
[worktrees]
roots = ["~/src"]
task_pattern = "ABC-\\\\d+"

[gitlab]
api_url = "https://git.example.com/api/v4"
host = "git.example.com"
keychain_service = "example.gitlab.token"
token_env = "GITLAB_TOKEN"
mr_cache_ttl = 600
http_workers = 4

[general]
decider = "the lead"   # who decides
state_dir = "~/.state/agent-bay"

[bases.web]
repo = "~/src/web"
links = ["node_modules", ".nuxt"]
hash_files = ["pnpm-lock.yaml"]
commands = ["pnpm install --frozen-lockfile", "pnpm exec nuxi prepare"]
env = ["CI=1", "TOKEN=${SOME_TOKEN}"]
"""


class ConfigCompat(unittest.TestCase):
    def test_version_1_is_read_as_before(self):
        with IsolatedConfig(V1) as c:
            S = c.settings
            self.assertEqual(S.version, 1)
            self.assertEqual(S.lang, "ru")                 # version 1 printed Russian only
            self.assertEqual(S.providers["gitlab"]["host"], "git.example.com")
            self.assertEqual(S.providers["cache_ttl"], 600)
            self.assertEqual(S.providers["http_workers"], 4)
            self.assertEqual(S.bases["web"]["prepare"], ["pnpm install --frozen-lockfile", "pnpm exec nuxi prepare"])
            self.assertEqual(S.w["task_pattern"], "ABC-\\d+")

    def test_migration_keeps_effective_settings_and_comments(self):
        new, changes = config.migrate_text(V1)
        self.assertEqual(len(changes), 3, changes)
        self.assertIn("[providers.gitlab]", new)
        self.assertIn("cache_ttl = 600", new)
        self.assertIn('prepare = ["pnpm install', new)
        self.assertIn('lang = "ru"', new)
        self.assertIn("# who decides", new)
        self.assertNotIn("[gitlab]", new)
        self.assertTrue(config.effective_equal(V1, new))
        again, changes = config.migrate_text(new)
        self.assertEqual(changes, [])
        self.assertEqual(again, new)

    def test_migrate_file_writes_backup(self):
        with IsolatedConfig(V1) as c:
            res = config.migrate_file(c.settings.path, apply=True)
            self.assertTrue(res["applied"])
            self.assertEqual(Path(res["backup"]).read_text(), V1)
            self.assertEqual(config.reload().version, config.CONFIG_VERSION)

    def test_no_file_means_current_defaults(self):
        with IsolatedConfig("") as c:
            self.assertEqual(c.settings.version, config.CONFIG_VERSION)
            self.assertEqual(c.settings.lang, "en")
            self.assertEqual(c.settings.providers.get("gitlab"), None)

    def test_env_overrides(self):
        with IsolatedConfig(V1, AGENT_BAY_GITLAB_HOST="", AGENT_BAY_GITLAB_API_URL="",
                            AGENT_BAY_WORKTREES_ROOTS="/a:/b", AGENT_BAY_LANG="en") as c:
            self.assertNotIn("gitlab", c.settings.providers)
            self.assertEqual([str(r) for r in c.settings.roots], ["/a", "/b"])
            self.assertEqual(c.settings.lang, "en")

    def test_presets(self):
        text = """
[general]
config_version = 2
[bases.api]
preset = "python-venv"
repo = "/x"
[bases.ui]
preset = "pnpm"
repo = "/y"
links = ["node_modules", ".nuxt"]
prepare = ["pnpm install --frozen-lockfile", "pnpm exec nuxi prepare"]
"""
        with IsolatedConfig(text) as c:
            api, ui = c.settings.bases["api"], c.settings.bases["ui"]
            self.assertEqual(api["links"], [".venv"])
            self.assertIn("requirements.txt", api["hash_files"])
            self.assertEqual(ui["links"], ["node_modules", ".nuxt"])
            self.assertIn("pnpm-lock.yaml", ui["hash_files"])          # from the preset
            self.assertEqual(len(ui["prepare"]), 2)                     # explicit value wins

    def test_mini_parser_matches_tomllib(self):
        try:
            import tomllib
        except ImportError:
            self.skipTest("tomllib needs Python 3.11+")
        for text in (V1, (ROOT / "config.example.toml").read_text()):
            self.assertEqual(json.dumps(config._parse_toml_min(text), sort_keys=True),
                             json.dumps(tomllib.loads(text), sort_keys=True))


if __name__ == "__main__":
    unittest.main()
