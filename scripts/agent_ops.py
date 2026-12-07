#!/usr/bin/env python3
"""Deprecated alias: run agent-bay from a checkout under its old name agent-ops (scripts/agent-ops uses this)."""
import os
import sys

here = os.path.dirname(os.path.realpath(__file__))
sys.path[:] = [p for p in sys.path if os.path.realpath(p or os.getcwd()) != here]
sys.path.insert(0, os.path.dirname(here))

from agent_bay.cli import main_legacy  # noqa: E402

if __name__ == "__main__":
    main_legacy()
