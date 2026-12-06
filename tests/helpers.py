"""Shared test helpers: import the package from the checkout and point it at a throwaway config."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_ops import config, providers  # noqa: E402


class IsolatedConfig:
    """Context manager: AGENT_OPS_* env cleared, a temp config text and state dir, settings reloaded."""

    def __init__(self, text="", **env):
        self.text, self.env = text, env

    def __enter__(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="agent-ops-cfg-")))
        self.saved = dict(os.environ)
        for k in list(os.environ):
            if k.startswith("AGENT_OPS_"):
                del os.environ[k]
        path = self.tmp / "config.toml"
        path.write_text(self.text)
        os.environ["AGENT_OPS_CONFIG"] = str(path)
        os.environ["AGENT_OPS_GENERAL_STATE_DIR"] = str(self.tmp / "state")
        os.environ.update(self.env)
        self.settings = config.reload()
        providers.reset()
        return self

    def __exit__(self, *exc):
        os.environ.clear()
        os.environ.update(self.saved)
        config.reload()
        providers.reset()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)
