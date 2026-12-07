#!/bin/bash
# Install the agent-bay Claude Code skill as a symlink to this repo:
#   ~/.claude/skills/agent-bay -> <repo>/skill   (skill/scripts -> ../scripts)
# An existing non-symlink skill directory is moved to ~/.claude/skills/agent-bay.bak-<date>.
# A skill installed before the rename (~/.claude/skills/agent-ops -> this repo) is left as it is and no
# second link is made, so the skill is not listed twice; its old paths keep working.
# A config is created from config.example.toml only if neither the new nor the old config exists.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
skills="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
dest="$skills/agent-bay"
legacy="$skills/agent-ops"
target="$repo/skill"
config="${AGENT_BAY_CONFIG:-${AGENT_OPS_CONFIG:-$HOME/.config/agent-bay/config.toml}}"
legacy_config="$HOME/.config/agent-ops/config.toml"

command -v python3 >/dev/null || { echo "python3 not found" >&2; exit 1; }
chmod +x "$repo/scripts/agent-bay" "$repo/scripts/agent_bay.py" "$repo/scripts/agent-ops" "$repo/scripts/agent_ops.py"
mkdir -p "$skills"

wrapper="$dest/scripts/agent-bay"
if [ ! -e "$dest" ] && [ -L "$legacy" ] && [ "$(cd "$legacy" && pwd -P)" = "$target" ]; then
  echo "found the skill under its old name: $legacy -> $target (kept, no second link made)"
  echo "  to switch to the new name: rm $legacy && $0"
  wrapper="$legacy/scripts/agent-bay"
else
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
fi

if [ -e "$config" ]; then
  echo "config: $config (kept)"
elif [ -z "${AGENT_BAY_CONFIG:-}${AGENT_OPS_CONFIG:-}" ] && [ -e "$legacy_config" ]; then
  echo "config: $legacy_config (old location, still read; move it to $config when convenient)"
else
  mkdir -p "$(dirname "$config")"
  cp "$repo/config.example.toml" "$config"
  echo "created $config from config.example.toml - set worktrees.roots (and [providers.*] if you use them)"
fi

echo "try: $wrapper capacity"
echo "hooks: $repo/scripts/agent-bay install-hooks --print   (MCP: pip install '$repo[mcp]', then agent-bay mcp)"
