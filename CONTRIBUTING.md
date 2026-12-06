# Contributing

Thanks for helping. agent-ops runs next to busy agents and touches people's work trees, so the bar is
"safe and boring".

## Ground rules

- **Core stays dependency-free.** `agent_ops/` uses the Python 3.9+ standard library only. The MCP
  server is the one exception, behind the optional `mcp` extra and imported lazily.
- **Safety first.** Cleanup never uses `--force`, never guesses, and rechecks right before removing.
  Anything unknown (failed git call, API error) must end up in "to decide", never in "removable".
  A change to classification needs a test in `tests/test_worktree_safety.py`.
- **Hooks fail open.** A hook must never block an agent because of a bug: no output and exit code 0
  on any error, and fast enough for every tool call (throttle, cache).
- **No secrets in output.** Tokens stay in memory; ignored files are reported by name only.
- **Messages in both languages.** User-facing text goes through `agent_ops.i18n.t()` with an entry in
  both `EN` and `RU` (a test checks the catalogs match).
- **No environment-specific code.** Hosts, paths, tools of a particular setup belong in the user's
  config or in documentation examples, not in the code.

## Development

```bash
git clone https://github.com/LevDomasnih/agent-ops.git && cd agent-ops
python3 -m unittest discover -s tests          # all tests, stdlib only
python3 -m pip install -e '.[mcp]'             # optional: MCP server and its test (Python 3.10+)
ruff check .                                   # lint (or: uvx ruff check .)
scripts/agent-ops capacity                     # run from the checkout
```

Tests build throwaway git repos in a temp dir and point agent-ops at them through `AGENT_OPS_*`
environment variables; they never read your real config or state.

## Pull requests

- Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `ci:`, `refactor:`), small and focused.
- Update `CHANGELOG.md` (Unreleased) and both READMEs when behaviour or options change.
- CI runs the tests on macOS and Ubuntu with Python 3.9 and 3.12, plus ruff.
