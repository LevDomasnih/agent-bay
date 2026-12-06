"""Capacity verdict and the Linux /proc parsers (run on every OS).

Run: python3 -m unittest discover -s tests
"""
import unittest

from helpers import IsolatedConfig

from agent_ops import capacity, config, sysinfo

MEMINFO = """MemTotal:       16303428 kB
MemFree:          812344 kB
MemAvailable:    8151714 kB
SwapTotal:       4194300 kB
SwapFree:        2097150 kB
"""
PSI = """some avg10=12.50 avg60=3.10 avg300=0.80 total=123456
full avg10=4.00 avg60=1.00 avg300=0.20 total=6543
"""


def metrics(**kw):
    m = {"cpus": 8, "load1": 1.0, "load5": 1.0, "mem_free_pct": 60, "swap_used_mb": 0, "disk_free_gb": 200,
         "psi_some_avg10": None}
    m.update(kw)
    return m


class Parsers(unittest.TestCase):
    def test_meminfo(self):
        m = sysinfo.parse_meminfo(MEMINFO)
        self.assertEqual(m["free_pct"], 50)
        self.assertEqual(m["swap_used_mb"], 2047)
        self.assertAlmostEqual(m["total_gb"], 15.5, places=1)

    def test_psi_and_loadavg(self):
        self.assertEqual(sysinfo.parse_psi(PSI), {"some_avg10": 12.5, "full_avg10": 4.0})
        self.assertEqual(sysinfo.parse_loadavg("0.52 0.58 0.59 1/467 12345\n"), (0.52, 0.58, 0.59))


class Verdict(unittest.TestCase):
    def setUp(self):
        self.c = dict(config.DEFAULTS["capacity"])

    def test_available_limited_by_cpu(self):
        v = capacity.compute_slots(metrics(load1=3.0, load5=2.0), self.c)
        self.assertEqual((v["slots"], v["limiter"], v["state"]), (2, "cpu", "available"))

    def test_memory_and_disk_limits(self):
        self.assertEqual(capacity.compute_slots(metrics(mem_free_pct=31), self.c)["limiter"], "memory")
        v = capacity.compute_slots(metrics(disk_free_gb=26), self.c)
        self.assertEqual((v["slots"], v["limiter"], v["state"]), (0, "disk", "full"))

    def test_swap_means_overloaded(self):
        v = capacity.compute_slots(metrics(swap_used_mb=8000, mem_free_pct=10), self.c)
        self.assertEqual((v["slots"], v["limiter"], v["state"]), (0, "swap", "overloaded"))
        # swap alone, with plenty of free memory, is old swap and does not block
        self.assertEqual(capacity.compute_slots(metrics(swap_used_mb=8000, mem_free_pct=60), self.c)["state"],
                         "available")

    def test_memory_pressure(self):
        v = capacity.compute_slots(metrics(psi_some_avg10=35.0), self.c)
        self.assertEqual((v["limiter"], v["state"]), ("memory_pressure", "overloaded"))

    def test_max_agents_cap(self):
        self.assertEqual(capacity.compute_slots(metrics(cpus=64, mem_free_pct=99), self.c)["slots"], 10)

    def test_measure_shape(self):
        if not sysinfo.supported():
            self.skipTest("macOS/Linux only")
        with IsolatedConfig(""):
            res = capacity.measure(with_procs=True, top=3)
        for k in ("slots", "limiter", "state", "metrics", "per_resource", "top_cpu", "top_memory", "owners"):
            self.assertIn(k, res)
        self.assertGreater(res["metrics"]["cpus"], 0)
        self.assertLessEqual(len(res["top_cpu"]), 3)


if __name__ == "__main__":
    unittest.main()
