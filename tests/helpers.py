"""Shared test helpers: import the package from the checkout and point it at a throwaway config."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_bay import config, providers  # noqa: E402

# Tests never read the real user config or write into the real state dir (e.g. the one-time
# legacy-config notice marker); tests that need settings set their own on top of this.
_SANDBOX = Path(os.path.realpath(tempfile.mkdtemp(prefix="agent-bay-tests-")))
atexit.register(shutil.rmtree, _SANDBOX, True)
os.environ["AGENT_BAY_CONFIG"] = str(_SANDBOX / "no-config.toml")
os.environ["AGENT_BAY_GENERAL_STATE_DIR"] = str(_SANDBOX / "state")


class IsolatedConfig:
    """Context manager: AGENT_BAY_*/AGENT_OPS_* env cleared, a temp config and state dir, settings reloaded."""

    def __init__(self, text="", **env):
        self.text, self.env = text, env

    def __enter__(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="agent-bay-cfg-")))
        self.saved = dict(os.environ)
        for k in list(os.environ):
            if k.startswith(("AGENT_BAY_", "AGENT_OPS_")):
                del os.environ[k]
        path = self.tmp / "config.toml"
        path.write_text(self.text)
        os.environ["AGENT_BAY_CONFIG"] = str(path)
        os.environ["AGENT_BAY_GENERAL_STATE_DIR"] = str(self.tmp / "state")
        os.environ.update(self.env)
        self.settings = config.reload()
        providers.reset()
        return self

    def __exit__(self, *exc):
        os.environ.clear()
        os.environ.update(self.saved)
        config.reload()
        providers.reset()
        shutil.rmtree(self.tmp, ignore_errors=True)
