#!/bin/bash
# Install the agent-ops Claude Code skill as a symlink to this repo:
#   ~/.claude/skills/agent-ops -> <repo>/skill   (skill/scripts -> ../scripts)
# An existing non-symlink skill directory is moved to ~/.claude/skills/agent-ops.bak-<date>.
# A config is created from config.example.toml only if none exists yet.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
skills="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
dest="$skills/agent-ops"
target="$repo/skill"
config="${AGENT_OPS_CONFIG:-$HOME/.config/agent-ops/config.toml}"

command -v python3 >/dev/null || { echo "python3 not found" >&2; exit 1; }
chmod +x "$repo/scripts/agent-ops" "$repo/scripts/agent_ops.py"
mkdir -p "$skills"

if [ -L "$dest" ]; then
  if [ "$(cd "$dest" && pwd -P)" = "$target" ]; then
    echo "already installed: $dest -> $target"
  else
    bak="$dest.bak-$(date +%Y%m%d-%H%M%S)"
    mv "$dest" "$bak"
    echo "moved old symlink to $bak"
  fi
elif [ -e "$dest" ]; then
  bak="$dest.bak-$(date +%Y%m%d-%H%M%S)"
  mv "$dest" "$bak"
  echo "moved existing skill to $bak"
fi
if [ ! -e "$dest" ]; then
  ln -s "$target" "$dest"
  echo "installed: $dest -> $target"
fi

if [ ! -e "$config" ]; then
  mkdir -p "$(dirname "$config")"
  cp "$repo/config.example.toml" "$config"
  echo "created $config from config.example.toml - set worktrees.roots (and [providers.*] if you use them)"
else
  echo "config: $config (kept)"
fi

echo "try: $dest/scripts/agent-ops capacity"
echo "hooks: $repo/scripts/agent-ops install-hooks --print   (MCP: pip install '$repo[mcp]', then agent-ops mcp)"
