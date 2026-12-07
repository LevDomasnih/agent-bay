#!/bin/bash
# Render the README GIFs: every docs/demo/<scene>.tape in a dark and a light variant, into
# docs/demo/gifs/<scene>-{dark,light}.gif. Needs VHS (https://github.com/charmbracelet/vhs):
#   brew install vhs && make demo          # one scene: make demo SCENES="capacity"
# The sandbox is rebuilt before every recording, so repeated runs give the same frames.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
root="$(cd "$here/../.." && pwd -P)"
cd "$root"
command -v vhs >/dev/null || { echo "vhs not found: brew install vhs (https://github.com/charmbracelet/vhs)" >&2; exit 1; }
export PATH="$root/scripts:$here:$PATH"
mkdir -p "$here/gifs"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

scenes="${SCENES:-capacity inventory cleanup agent}"
for scene in $scenes; do
  tape="$here/$scene.tape"
  [ -f "$tape" ] || { echo "no such scene: $tape" >&2; exit 1; }
  sed -e "s|/$scene-dark\.gif|/$scene-light.gif|" -e 's|Set Theme "Catppuccin Mocha"|Set Theme "Catppuccin Latte"|' \
    "$tape" > "$tmp/$scene-light.tape"
  for variant in "$tape" "$tmp/$scene-light.tape"; do
    "$here/setup.sh" >/dev/null
    vhs "$variant"
  done
done

too_big=0
for f in "$here"/gifs/*.gif; do
  size=$(wc -c < "$f")
  printf '%6d KB  %s\n' $((size / 1024)) "${f#"$root"/}"
  [ "$size" -le $((3 * 1024 * 1024)) ] || too_big=1
done
[ "$too_big" = 0 ] || echo "warning: a GIF is over 3 MB; lower Framerate or Height in its tape" >&2
