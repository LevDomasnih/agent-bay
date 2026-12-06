#!/usr/bin/env python3
"""Run agent-ops from a checkout without installing it (the skill and scripts/agent-ops use this)."""
import os
import sys

here = os.path.dirname(os.path.realpath(__file__))
# this file's directory is sys.path[0]; drop it so `agent_ops` resolves to the package, not to this shim
sys.path[:] = [p for p in sys.path if os.path.realpath(p or os.getcwd()) != here]
sys.path.insert(0, os.path.dirname(here))

from agent_ops.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
