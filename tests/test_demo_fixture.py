"""AGENT_BAY_DEMO_FIXTURE: fixed machine readings for the README recordings (docs/demo).

Run: python3 -m unittest discover -s tests
"""
import json
import os
import unittest
from unittest import mock

from helpers import IsolatedConfig

from agent_bay import capacity, config, sysinfo, util, worktrees


class DemoFixture(unittest.TestCase):
    def tearDown(self):
        sysinfo.reset_fixture()

    def test_readings_come_from_the_fixture(self):
        with IsolatedConfig("") as c:
            wt = c.tmp / "projects" / "web-wt-ABC-1"
            (wt / ".git").mkdir(parents=True)
            fixture = c.tmp / "fixture.json"
            fixture.write_text(json.dumps({
                "cpus": 10, "load": [4.1, 3.8, 3.2], "disk_free_gb": 180.4,
                "memory": {"free_pct": 31, "total_gb": 32.0, "swap_used_mb": 512},
                "processes": [
                    {"pid": 10, "ppid": 1, "cpu": 90.0, "rss_kb": 1048576, "args": "node vitest run", "cwd": str(wt)},
                    {"pid": 11, "ppid": 10, "cpu": 10.0, "rss_kb": 1048576, "args": "node worker", "cwd": str(wt)}],
                "sizes_kb": {"web-wt-ABC-1": 851968}}))
            os.environ["AGENT_BAY_DEMO_FIXTURE"] = str(fixture)
            os.environ["AGENT_BAY_WORKTREES_ROOTS"] = str(c.tmp / "projects")
            config.reload()
            sysinfo.reset_fixture()
            res = capacity.measure(top=3)
            self.assertEqual((res["slots"], res["limiter"]), (2, "memory"))
            self.assertEqual(res["metrics"]["load1"], 4.1)
            self.assertEqual(res["node_processes"], 2)
            self.assertEqual(res["owners"][0], {"owner": "web-wt-ABC-1", "cpu_pct": 100.0, "rss_gb": 2.0,
                                                "processes": 2})
            self.assertEqual(worktrees.du_kb(wt), 851968)
            with mock.patch.object(util, "HOME", c.tmp):
                self.assertEqual(util.q(wt), "~/projects/web-wt-ABC-1")
                sysinfo.reset_fixture()
                os.environ.pop("AGENT_BAY_DEMO_FIXTURE")
                self.assertEqual(util.q(wt), str(wt))        # normal output keeps absolute paths

    def test_without_fixture_nothing_changes(self):
        with IsolatedConfig(""):
            sysinfo.reset_fixture()
            self.assertIsNone(sysinfo.fixture())


if __name__ == "__main__":
    unittest.main()
