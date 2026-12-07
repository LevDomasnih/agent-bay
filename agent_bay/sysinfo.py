"""Machine metrics per platform: macOS and Linux. Windows is not supported."""
import os
import re
import shutil
import sys
from pathlib import Path

from agent_bay.util import sh

IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


def supported():
    return IS_MAC or IS_LINUX


def platform_name():
    return "macos" if IS_MAC else "linux" if IS_LINUX else sys.platform


def _sysctl(name):
    return sh(["sysctl", "-n", name])[1].strip()


def cpu_count():
    n = 0
    if IS_MAC:
        try:
            n = int(_sysctl("hw.ncpu") or 0)
        except ValueError:
            n = 0
    return n or os.cpu_count() or 1


def parse_loadavg(text):
    parts = text.split()
    return float(parts[0]), float(parts[1]), float(parts[2])


def loadavg():
    if IS_LINUX:
        try:
            return parse_loadavg(Path("/proc/loadavg").read_text())
        except (OSError, ValueError, IndexError):
            pass
    try:
        return os.getloadavg()
    except OSError:
        return 0.0, 0.0, 0.0


def parse_meminfo(text):
    """{"free_pct", "total_gb", "swap_used_mb"} from /proc/meminfo text (values in kB)."""
    info = {}
    for ln in text.splitlines():
        k, _, v = ln.partition(":")
        try:
            info[k.strip()] = int(v.split()[0])
        except (ValueError, IndexError):
            continue
    total = info.get("MemTotal", 0)
    avail = info.get("MemAvailable", info.get("MemFree", 0))
    return {"free_pct": 100 * avail // total if total else 0,
            "total_gb": round(total / 1048576, 1),
            "swap_used_mb": max(0, info.get("SwapTotal", 0) - info.get("SwapFree", 0)) // 1024}


def parse_psi(text):
    """{"some_avg10", "full_avg10"} from /proc/pressure/memory text."""
    res = {}
    for ln in text.splitlines():
        m = re.match(r"(some|full)\s.*?avg10=([\d.]+)", ln)
        if m:
            res[m.group(1) + "_avg10"] = float(m.group(2))
    return res


def memory():
    """Free memory %, total GB, swap used MB and (Linux) memory pressure."""
    if IS_MAC:
        rc, mp = sh(["memory_pressure", "-Q"], timeout=30)
        m = re.search(r"free percentage:\s*(\d+)", mp)
        try:
            total = int(_sysctl("hw.memsize") or 0)
        except ValueError:
            total = 0
        sw = re.search(r"used = ([\d.]+)M", _sysctl("vm.swapusage"))
        return {"free_pct": int(m.group(1)) if m else 0, "total_gb": round(total / 1073741824, 1),
                "swap_used_mb": int(float(sw.group(1))) if sw else 0, "psi_some_avg10": None,
                "psi_full_avg10": None}
    try:
        res = parse_meminfo(Path("/proc/meminfo").read_text())
    except OSError:
        res = {"free_pct": 0, "total_gb": 0, "swap_used_mb": 0}
    try:
        psi = parse_psi(Path("/proc/pressure/memory").read_text())
    except OSError:
        psi = {}
    res["psi_some_avg10"] = psi.get("some_avg10")
    res["psi_full_avg10"] = psi.get("full_avg10")
    return res


def disk_free_gb(path):
    try:
        return round(shutil.disk_usage(path).free / 1073741824, 1)
    except OSError:
        return 0.0


def process_table():
    """{pid: {"pid", "ppid", "cpu", "rss_kb", "args"}}."""
    cmd = ["ps", "-Axo", "pid=,ppid=,pcpu=,rss=,args="] if IS_MAC else ["ps", "-eo", "pid=,ppid=,pcpu=,rss=,args="]
    rc, out = sh(cmd)
    procs = {}
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 4:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
            pcpu, rss = float(parts[2]), int(parts[3])
        except ValueError:
            continue
        procs[pid] = {"pid": pid, "ppid": ppid, "cpu": pcpu, "rss_kb": rss,
                      "args": parts[4] if len(parts) > 4 else ""}
    return procs


def process_cwds():
    """{pid: cwd} for the processes we may inspect."""
    cwds = {}
    if IS_LINUX:
        try:
            pids = [int(x) for x in os.listdir("/proc") if x.isdigit()]
        except OSError:
            pids = []
        for pid in pids:
            try:
                cwds[pid] = os.readlink(f"/proc/{pid}/cwd")
            except OSError:
                pass
        return cwds
    rc, out = sh(["lsof", "-nP", "-w", "-d", "cwd", "-Fpn"], timeout=60)
    pid = None
    for line in out.splitlines():
        if line.startswith("p"):
            try:
                pid = int(line[1:])
            except ValueError:
                pid = None
        elif line.startswith("n") and pid is not None:
            cwds[pid] = line[1:]
    return cwds


def count_named(name):
    rc, out = sh(["pgrep", "-x", name])
    return len(out.split())
