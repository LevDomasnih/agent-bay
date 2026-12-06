"""Message catalogs, remote URL parsing, provider state mapping, MCP server (when the SDK is installed).

Run: python3 -m unittest discover -s tests
"""
import asyncio
import re
import unittest
from unittest import mock

from helpers import ROOT, IsolatedConfig

from agent_ops import i18n, providers
from agent_ops.providers.github import GitHub
from agent_ops.providers.gitlab import GitLab


class Catalogs(unittest.TestCase):
    def test_languages_have_the_same_keys(self):
        self.assertEqual(set(i18n.EN) - set(i18n.RU), set())
        self.assertEqual(set(i18n.RU) - set(i18n.EN), set())

    def test_every_key_used_in_code_exists(self):
        used = set()
        for f in (ROOT / "agent_ops").rglob("*.py"):
            used |= set(re.findall(r'\bt\("([a-z_]+\.[a-z_.]+)"', f.read_text()))
        dynamic = {k for k in i18n.EN if k.startswith(("class.", "limiter."))}
        self.assertEqual(used - set(i18n.EN), set())
        self.assertTrue(dynamic)


class Remotes(unittest.TestCase):
    def test_urls(self):
        cases = {
            "git@github.com:octo/app.git": ("github.com", "octo/app"),
            "https://github.com/octo/app": ("github.com", "octo/app"),
            "https://user@git.example.com/group/sub/app.git": ("git.example.com", "group/sub/app"),
            "ssh://git@git.example.com:2222/group/app.git": ("git.example.com", "group/app"),
            "/tmp/origin.git": (None, None),
        }
        for url, want in cases.items():
            self.assertEqual(providers.project_path_from_url(url), want, url)

    def test_provider_selection(self):
        text = '[general]\nconfig_version = 2\n[providers.github]\naliases = ["github-work"]\n'
        with IsolatedConfig(text):
            self.assertEqual(providers.for_host("github-work").name, "github")
            self.assertIsNone(providers.for_host("gitlab.com"))


class States(unittest.TestCase):
    def test_github_pr_states(self):
        gh = GitHub({"host": "github.com"})
        prs = [{"state": "closed", "merged_at": None, "number": 1},
               {"state": "closed", "merged_at": "2026-01-01", "number": 2, "head": {"sha": "abc"}}]
        with mock.patch.object(gh, "_fetch", return_value=(prs, None)):
            r = gh.lookup("octo/app", "feature")
        self.assertEqual((r["state"], r["iid"], r["sha"], r["ref"]), ("merged", 2, "abc", "PR #2"))
        with mock.patch.object(gh, "_fetch", return_value=([], None)):
            self.assertEqual(gh.lookup("octo/app", "x")["state"], "none")
        with mock.patch.object(gh, "_fetch", return_value=(None, "boom")):
            self.assertEqual(gh.lookup("octo/app", "x")["state"], "error")

    def test_gitlab_without_token(self):
        gl = GitLab({"host": "git.example.com", "token_env": "AGENT_OPS_TEST_NO_SUCH_TOKEN"})
        self.assertEqual(gl.lookup("g/p", "b")["state"], "error")


class Mcp(unittest.TestCase):
    def test_tools_resource_and_prompts(self):
        try:
            from agent_ops import mcp_server
            server = mcp_server.build_server()
        except ImportError:
            self.skipTest("mcp SDK not installed (pip install 'agent-ops[mcp]')")
        with IsolatedConfig(""):
            names = {tool.name for tool in asyncio.run(server.list_tools())}
            self.assertEqual(names, {"capacity", "worktree_inventory", "worktree_register", "worktree_cleanup",
                                     "base_status", "base_sync", "base_link", "base_unlink"})
            resources = {str(r.uri) for r in asyncio.run(server.list_resources())}
            self.assertIn("agent-ops://capacity", resources)
            prompts = {p.name for p in asyncio.run(server.list_prompts())}
            self.assertIn("before_launching_agents", prompts)
            res = asyncio.run(server.call_tool("worktree_cleanup", {"apply": True}))
            text = str(res)
            self.assertIn("confirm", text)


if __name__ == "__main__":
    unittest.main()
