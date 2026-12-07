# Contributing

Thanks for helping. agent-bay runs next to busy agents and touches people's work trees, so the bar is
"safe and boring".

## Ground rules

- **Core stays dependency-free.** `agent_bay/` uses the Python 3.9+ standard library only. The MCP
  server is the one exception, behind the optional `mcp` extra and imported lazily.
- **Safety first.** Cleanup never uses `--force`, never guesses, and rechecks right before removing.
  Anything unknown (failed git call, API error) must end up in "to decide", never in "removable".
  A change to classification needs a test in `tests/test_worktree_safety.py`.
- **Hooks fail open.** A hook must never block an agent because of a bug: no output and exit code 0
  on any error, and fast enough for every tool call (throttle, cache).
- **No secrets in output.** Tokens stay in memory; ignored files are reported by name only.
- **Messages in both languages.** User-facing text goes through `agent_bay.i18n.t()` with an entry in
  both `EN` and `RU` (a test checks the catalogs match).
- **No environment-specific code.** Hosts, paths, tools of a particular setup belong in the user's
  config or in documentation examples, not in the code.

## Development

```bash
git clone https://github.com/LevDomasnih/agent-bay.git && cd agent-bay
python3 -m unittest discover -s tests          # all tests, stdlib only (or: make test)
python3 -m pip install -e '.[mcp]'             # optional: MCP server and its test (Python 3.10+)
ruff check .                                   # lint (or: make lint)
scripts/agent-bay capacity                     # run from the checkout
```

### README GIFs

The GIFs are recorded with [VHS](https://github.com/charmbracelet/vhs) from scripts, not by hand:
`docs/demo/setup.sh` builds a sandbox (a fake home in `/tmp/agent-bay-demo` with repos and worktrees,
fixed machine readings through `AGENT_BAY_DEMO_FIXTURE`), and each `docs/demo/<scene>.tape` records one
scene with a height that fits its output. `brew install vhs && make demo` renders all of them in a dark
and a light variant into `docs/demo/gifs/`; the "Demo GIFs" workflow does the same on release tags and
opens a pull request. When output changes, re-render instead of editing GIFs. VHS is a docs-only tool,
never a runtime dependency.

Tests build throwaway git repos in a temp dir and point agent-bay at them through `AGENT_BAY_*`
environment variables; they never read your real config or state.

## Pull requests

- Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `ci:`, `refactor:`), small and focused.
- Update `CHANGELOG.md` (Unreleased) and both READMEs (`README.md`, `README.ru.md`) when behaviour or
  options change; re-render the GIFs (`make demo`) when the output they show changes.
- CI runs the tests on macOS and Ubuntu with Python 3.9 and 3.12, plus ruff.
