"""Configuration: built-in defaults < config file < AGENT_BAY_<SECTION>_<KEY> environment variables.

agent-bay was called agent-ops before 0.3. The old names keep working: AGENT_OPS_* variables are read when
the AGENT_BAY_* one is not set, ~/.config/agent-ops/config.toml is read while ~/.config/agent-bay/config.toml
does not exist (with a one-time notice), and existing agent-ops state/cache dirs stay in use.

Config format versions:
  1 (agent-ops 0.1)  [gitlab] ..., [bases.x] commands = [...], output in Russian only
  2 (current)        [providers.gitlab] / [providers.github], [bases.x] preset + prepare = [...],
                     [general] lang, [hooks]
A version-1 file keeps working unchanged (it is read with lang = "ru");
`agent-bay config migrate --apply` rewrites it to version 2 and keeps a backup.
"""
import copy
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

CONFIG_VERSION = 2
HOME = Path.home()


NAME = "agent-bay"
LEGACY_NAME = "agent-ops"                 # the name before 0.3
ENV_PREFIX = "AGENT_BAY_"
LEGACY_ENV_PREFIX = "AGENT_OPS_"


def getenv(name, environ=None):
    """Environment variable AGENT_BAY_<X>, falling back to the pre-rename AGENT_OPS_<X>."""
    environ = os.environ if environ is None else environ
    v = environ.get(name)
    if v is None and name.startswith(ENV_PREFIX):
        v = environ.get(LEGACY_ENV_PREFIX + name[len(ENV_PREFIX):])
    return v


def _xdg(var, home_rel):
    """$<var>/agent-bay (else ~/<home_rel>/agent-bay); an existing agent-ops dir there is kept in use
    while the agent-bay one does not exist, so an upgrade does not lose the registry, caches or bases."""
    v = os.environ.get(var)
    parent = Path(v) if v else HOME / home_rel
    new, old = parent / NAME, parent / LEGACY_NAME
    if not new.exists() and old.is_dir():
        return str(old)
    return str(new)


DEFAULTS = {
    "general": {
        "lang": "en",                     # output language: en | ru
        "decider": "",                    # who decides on non-safe worktrees; empty = "the owner"
        "state_dir": _xdg("XDG_STATE_HOME", ".local/state"),
        "config_version": CONFIG_VERSION,
    },
    "worktrees": {
        "roots": ["~/projects"],          # scanned for git clones (depth 4)
        "extra_probe_paths": ["/tmp", "/private/tmp", "/private/var/folders"],
        "marker": "-wt-",                 # dirs named like <repo>-wt-<task> are worktree dirs
        "stale_hours": 24.0,              # recent git metadata or tracked-file mtime = still in use
        "forgotten_hours": 72.0,
        "ignored_dirty": ["node_modules", ".nuxt"],
        # Ignored files with other names (.env, *.tfstate, ...) block removal:
        # `git worktree remove` deletes ignored files silently, even without --force.
        "safe_ignored": ["node_modules", ".nuxt", ".output", "dist", ".turbo", "__pycache__", ".venv"],
        "task_pattern": "",               # regex; register warns when --task does not match
        "protect": [],                    # paths/globs cleanup never removes (and anything under them)
        "link_scan_depth": 3,             # how deep to look for symlinks inside each worktree
        "git_workers": 6,
    },
    "capacity": {
        "cpu_per_agent": 1.5,             # cores
        "cpu_usable_fraction": 0.9,
        "mem_pct_per_agent": 8,           # % of RAM
        "mem_reserve_pct": 15,
        "disk_gb_per_agent": 2,
        "disk_reserve_gb": 25,            # below that nothing new starts
        "disk_path": "",                  # filesystem to check; empty = first worktree root, else home
        "swap_limit_mb": 6144,            # swap above this ...
        "swap_min_free_pct": 25,          # ... with free memory below this = already lagging
        "psi_some_limit": 20.0,           # Linux: memory PSI "some avg10" above this % = lagging
        "max_agents": 10,
    },
    "hooks": {
        "agent_tools": ["Agent", "Task"],  # tool names that start subagents
        "on_full": "ask",                 # PreToolUse when no slot is free: ask | deny | allow
        "on_overload": "ask",             # ... when the machine already lags (swap / memory pressure)
        "launch_grace_minutes": 3.0,      # a just-started agent counts against slots for this long
        "interval_minutes": 10.0,         # at most one "freed up / overloaded" note per session per N min
        "check_seconds": 60.0,            # PostToolUse looks at the machine at most this often
        "measure_ttl_seconds": 30.0,      # capacity snapshot shared by all sessions for this long
        "top": 3,                         # consumers named in a hint
    },
}
PROVIDER_COMMON = {"cache_ttl": 900, "http_workers": 8}
PROVIDER_DEFAULTS = {
    "gitlab": {"host": "", "api_url": "", "aliases": [], "token_env": "GITLAB_TOKEN", "keychain_service": ""},
    "github": {"host": "github.com", "api_url": "", "aliases": [], "token_env": "GITHUB_TOKEN",
               "keychain_service": "", "use_gh": True},
}
BASE_DEFAULTS = {
    "preset": "custom",
    "repo": "",                           # main clone of the repo (required)
    "dir": "",                            # default <cache>/bases/<name>
    "ref": "origin/main",
    "submodules": True,
    "links": ["node_modules"],            # what `base link` symlinks into a working copy
    "hash_files": [],                     # prepare reruns only when these files or the settings change
    "prepare": [],                        # shell commands run in the base under nice, in order
    "env": [],                            # extra environment for prepare, "KEY=value" (${VAR} expanded)
    # After a sync the linked dirs are made read-only (chmod -R a-w), so a working copy cannot write
    # into the base through its symlink; the next sync restores write access first.
    "readonly": True,
    # Paths (relative to the base) that stay writable inside read-only links: tool caches.
    "writable": ["node_modules/.cache", "node_modules/.vite", "node_modules/.vitest"],
    "integrity_depth": 2,                 # directory depth of each link in the post-sync fingerprint
    # How `base link` provides the dependencies:
    #   link    - symlink `links` from the base into the working copy;
    #   install - the base keeps a warm package store; the working copy gets a real offline install from
    #             it (copy-on-write clones / hard links, no network) and runs `link_prepare` itself.
    # Empty = install for pnpm, link otherwise.
    "mode": "",
    "package_manager": "",                # pnpm | npm | yarn; empty = from the preset or the prepare commands
    "store_dir": "",                      # install mode: store/cache the base fills; default <cache>/stores/<name>
    "install_command": "",                # install mode: own install command; {store} = the store dir
    "link_prepare": None,                 # install mode: commands run in the working copy after the install;
                                          # None = `prepare` without the install commands
    "allow_online": False,                # install mode: fall back to the registry for packages not in the store
}
MODES = ("link", "install")
PACKAGE_MANAGERS = ("pnpm", "npm", "yarn")
# Presets fill links/hash_files/prepare; any key set in [bases.<name>] wins over the preset.
PRESETS = {
    "custom": {},
    "pnpm": {"links": ["node_modules"],
             "hash_files": ["pnpm-lock.yaml", "package.json", "pnpm-workspace.yaml", ".npmrc"],
             "prepare": ["pnpm install --frozen-lockfile"]},
    "npm": {"links": ["node_modules"],
            "hash_files": ["package-lock.json", "package.json", ".npmrc"],
            "prepare": ["npm ci"]},
    "yarn": {"links": ["node_modules"],
             "hash_files": ["yarn.lock", "package.json", ".yarnrc.yml", ".yarnrc"],
             "prepare": ["yarn install --frozen-lockfile"]},
    "python-venv": {"links": [".venv"],
                    "hash_files": ["requirements.txt", "requirements-dev.txt", "pyproject.toml", "uv.lock",
                                   "poetry.lock"],
                    "prepare": ["python3 -m venv .venv",
                                "if [ -f requirements.txt ]; then .venv/bin/pip install -q -r requirements.txt; fi"]},
}
CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache")


class ConfigError(Exception):
    pass


def default_config_path():
    return HOME / ".config" / NAME / "config.toml"


def legacy_config_path():
    return HOME / ".config" / LEGACY_NAME / "config.toml"


def config_path():
    """$AGENT_BAY_CONFIG (or $AGENT_OPS_CONFIG), else ~/.config/agent-bay/config.toml; while only the
    pre-rename ~/.config/agent-ops/config.toml exists, that one."""
    env = getenv("AGENT_BAY_CONFIG")
    if env:
        return Path(env).expanduser()
    new, old = default_config_path(), legacy_config_path()
    if not new.exists() and old.exists():
        return old
    return new


# --------------------------------------------------------------------------------------------
# TOML: tomllib on 3.11+, a small subset parser before that
# --------------------------------------------------------------------------------------------
def _strip_comment(line):
    out, quote, i = [], None, 0
    while i < len(line):
        ch = line[i]
        if quote:
            out.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < len(line):
                out.append(line[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
        i += 1
    return "".join(out).strip()


_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'|true|false|[-+]?\d+(?:\.\d+)?')


def _scalar(v):
    if v.startswith('"'):
        return json.loads(v)
    if v.startswith("'"):
        return v[1:-1]
    if v in ("true", "false"):
        return v == "true"
    return float(v) if "." in v else int(v)


def _parse_toml_min(text):
    """Sections, strings, numbers, bools and (multi-line) arrays of those."""
    out, cur = {}, None
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = _strip_comment(lines[i])
        i += 1
        if not line:
            continue
        m = re.fullmatch(r"\[([A-Za-z0-9_.-]+)\]", line)
        if m:
            cur = out
            for part in m.group(1).split("."):
                cur = cur.setdefault(part, {})
            continue
        m = re.fullmatch(r"([A-Za-z0-9_-]+)\s*=\s*(.+)", line)
        if not m:
            continue
        k, v = m.group(1), m.group(2).strip()
        try:
            if v.startswith("["):
                while v.count("[") > v.count("]") and i < len(lines):
                    v += " " + _strip_comment(lines[i])
                    i += 1
                val = [_scalar(t) for t in _TOKEN.findall(v)]
            else:
                val = _scalar(v)
        except ValueError:
            continue
        (cur if cur is not None else out)[k] = val
    return out


def parse_toml(text):
    try:
        import tomllib
    except ImportError:
        return _parse_toml_min(text)
    try:
        return tomllib.loads(text)
    except ValueError as e:
        raise ConfigError(str(e)) from e


# --------------------------------------------------------------------------------------------
# effective settings
# --------------------------------------------------------------------------------------------
def _coerce(raw, default):
    if isinstance(default, bool):
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(default, int):
        return int(raw)
    if isinstance(default, float):
        return float(raw)
    if isinstance(default, list):
        return [x for x in re.split(r"[,:]", raw) if x.strip()] if raw.strip() else []
    return raw


def file_version(data):
    if not data:
        return CONFIG_VERSION
    try:
        return int((data.get("general") or {}).get("config_version") or 1)
    except (TypeError, ValueError):
        return 1


def base_settings(name, b, warn=None):
    preset = b.get("preset") or "custom"
    if preset not in PRESETS:
        if warn:
            warn(f"bases.{name}.preset: unknown preset {preset!r}, using 'custom' (known: {', '.join(PRESETS)})")
        preset = "custom"
    out = copy.deepcopy(BASE_DEFAULTS)
    out.update(copy.deepcopy(PRESETS[preset]))
    if "commands" in b and "prepare" not in b:   # version 1 name
        b = dict(b, prepare=b["commands"])
    for k, v in b.items():
        if k in BASE_DEFAULTS:
            out[k] = v
    out["preset"] = preset
    pm = out["package_manager"] or (preset if preset in PACKAGE_MANAGERS else "")
    if not pm:
        for c in out["prepare"]:
            m = re.search(r"\b(pnpm|npm|yarn)\b", c)
            if m:
                pm = m.group(1)
                break
    out["package_manager"] = pm
    if out["mode"] not in MODES:
        if out["mode"] and warn:
            warn(f"bases.{name}.mode: unknown mode {out['mode']!r} (known: {', '.join(MODES)})")
        out["mode"] = "install" if pm == "pnpm" else "link"
    return out


def build(data, environ=None, warn=None):
    """Effective config dict from parsed file data (may be None) and the environment."""
    environ = os.environ if environ is None else environ
    data = data or {}
    cfg = copy.deepcopy(DEFAULTS)
    version = file_version(data)
    if version < 2 and "lang" not in (data.get("general") or {}):
        cfg["general"]["lang"] = "ru"     # version 1 printed Russian only
    for s in ("general", "worktrees", "capacity", "hooks"):
        for k, v in (data.get(s) or {}).items():
            if k in cfg[s]:
                cfg[s][k] = v
    cfg["general"]["config_version"] = version

    prov = dict(data.get("providers") or {})
    legacy = data.get("gitlab")
    if isinstance(legacy, dict) and "gitlab" not in prov:
        prov["gitlab"] = {k: v for k, v in legacy.items() if k in PROVIDER_DEFAULTS["gitlab"]}
        if "mr_cache_ttl" in legacy:
            prov.setdefault("cache_ttl", legacy["mr_cache_ttl"])
        if "http_workers" in legacy:
            prov.setdefault("http_workers", legacy["http_workers"])
    providers = {k: prov.get(k, v) for k, v in PROVIDER_COMMON.items()}
    for name, defaults in PROVIDER_DEFAULTS.items():
        if isinstance(prov.get(name), dict):
            providers[name] = dict(copy.deepcopy(defaults), **{k: v for k, v in prov[name].items() if k in defaults})

    def env(key):
        return getenv(key, environ)

    for s in ("general", "worktrees", "capacity", "hooks"):
        for k in list(cfg[s]):
            raw = env(f"AGENT_BAY_{s.upper()}_{k.upper()}")
            if raw is not None:
                try:
                    cfg[s][k] = _coerce(raw, DEFAULTS[s][k])
                except ValueError:
                    if warn:
                        warn(f"cannot parse AGENT_BAY_{s.upper()}_{k.upper()}")
    if env("AGENT_BAY_LANG"):
        cfg["general"]["lang"] = env("AGENT_BAY_LANG")
    for k, d in PROVIDER_COMMON.items():
        raw = env(f"AGENT_BAY_PROVIDERS_{k.upper()}")
        if raw:
            providers[k] = _coerce(raw, d)
    for name, defaults in PROVIDER_DEFAULTS.items():
        for k, d in defaults.items():
            raw = env(f"AGENT_BAY_{name.upper()}_{k.upper()}")
            if raw is not None:
                providers.setdefault(name, copy.deepcopy(defaults))[k] = _coerce(raw, d)
    for name in list(PROVIDER_DEFAULTS):
        p = providers.get(name)
        if p is not None and not (p.get("host") or p.get("api_url")):
            del providers[name]           # no host = provider off
    cfg["providers"] = providers

    cfg["bases"] = {}
    for name, b in (data.get("bases") or {}).items():
        if isinstance(b, dict):
            cfg["bases"][name] = base_settings(name, b, warn)
    return cfg


def _abs(p):
    return Path(os.path.expanduser(str(p))).absolute()


class Settings:
    """Effective configuration plus the paths derived from it."""

    def __init__(self, cfg, path):
        self.cfg, self.path = cfg, path
        g, w, c, h = cfg["general"], cfg["worktrees"], cfg["capacity"], cfg["hooks"]
        self.version = g["config_version"]
        self.lang = g["lang"] if g["lang"] in ("en", "ru") else "en"
        self.decider = g["decider"]
        self.state = _abs(g["state_dir"])
        self.registry = self.state / "worktrees.jsonl"
        self.mr_cache = self.state / "mr-cache.json"
        self.inventory_json = self.state / "inventory.json"
        self.w, self.c, self.h = w, c, h
        self.roots = [_abs(p) for p in w["roots"]]
        self.stale_hours = float(w["stale_hours"])
        self.forgotten_hours = float(w["forgotten_hours"])
        self.git_workers = int(w["git_workers"])
        self.ignored_dirty = tuple(w["ignored_dirty"])
        self.safe_ignored = tuple(w["safe_ignored"])
        self.marker = w["marker"]
        self.protect = [str(_abs(x)).rstrip("/") for x in w["protect"]]
        self.link_scan_depth = int(w["link_scan_depth"])
        self.providers = cfg["providers"]
        self.bases = {}
        for n, b in cfg["bases"].items():
            b = dict(b)
            b["dir"] = str(_abs(b["dir"] or f"{CACHE_DIR}/bases/{n}"))
            b["repo"] = str(_abs(b["repo"])) if b["repo"] else ""
            b["store_dir"] = str(_abs(b["store_dir"] or f"{CACHE_DIR}/stores/{n}"))
            self.bases[n] = b
        self.base_dirs = {os.path.realpath(b["dir"]): n for n, b in self.bases.items()}
        # Only these locations are probed (git status, du, stat). Worktrees elsewhere, e.g. in
        # ~/Documents, can sit behind macOS privacy prompts: git there blocks on a permission dialog.
        self.probe_prefixes = tuple(str(r) + "/" for r in self.roots) + \
            tuple(str(_abs(p)).rstrip("/") + "/" for p in w["extra_probe_paths"]) + \
            tuple(d + "/" for d in self.base_dirs)

    def disk_path(self):
        if self.c.get("disk_path"):
            return str(_abs(self.c["disk_path"]))
        for r in self.roots:
            if r.is_dir():
                return str(r)
        return str(HOME)


_settings = None


def _stderr(msg):
    print(f"agent-bay: {msg}", file=sys.stderr)


LEGACY_NOTICE = {
    "en": "reading the old config {old} (agent-ops is now agent-bay); move it: mkdir -p {new_dir} && mv {old} {new}"
          " (this notice is shown once)",
    "ru": "читаю старый конфиг {old} (agent-ops теперь называется agent-bay); перенеси его: mkdir -p {new_dir}"
          " && mv {old} {new} (сообщение разовое)",
}


def _legacy_notice(settings, warn):
    """Tell once (a marker in the state dir) that the pre-rename config file is in use."""
    marker = settings.state / "legacy-config-notice"
    try:
        if marker.exists():
            return
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"{settings.path}\n")
    except OSError:
        return
    if warn:
        new = default_config_path()
        warn(LEGACY_NOTICE[settings.lang].format(old=settings.path, new=new, new_dir=new.parent))


def load(path=None, warn=_stderr):
    resolved = path is None
    path = Path(path) if path else config_path()
    try:
        text = path.read_text()
    except OSError:
        text = None
    data = None
    if text is not None:
        try:
            data = parse_toml(text)
        except ConfigError as e:
            raise ConfigError(f"{path}: {e}") from e
    settings = Settings(build(data, warn=warn), path)
    if resolved and text is not None and path == legacy_config_path() and not getenv("AGENT_BAY_CONFIG"):
        _legacy_notice(settings, warn)
    return settings


def get():
    global _settings
    if _settings is None:
        _settings = load()
    return _settings


def reload(path=None, warn=_stderr):
    global _settings
    _settings = load(path, warn=warn)
    return _settings


# --------------------------------------------------------------------------------------------
# migration 1 -> 2: line based, so comments and order survive
# --------------------------------------------------------------------------------------------
def migrate_text(text):
    """(new_text, [change descriptions]); unchanged text when the file is already current."""
    data = parse_toml(text)
    if file_version(data) >= CONFIG_VERSION:
        return text, []
    blocks, cur = [], [None, []]
    for ln in text.splitlines():
        m = re.fullmatch(r"\s*\[([A-Za-z0-9_.-]+)\]\s*(#.*)?", ln)
        if m:
            blocks.append(cur)
            cur = [m.group(1), [ln]]
        else:
            cur[1].append(ln)
    blocks.append(cur)
    changes, out, seen_general = [], [], False
    has_lang = "lang" in (data.get("general") or {})

    def insert_tail(lines, extra):
        n = len(lines)
        while n > 1 and not lines[n - 1].strip():
            n -= 1
        return lines[:n] + extra + lines[n:]

    for name, lines in blocks:
        if name == "gitlab" and "providers" not in data:
            moved, body = [], []
            for ln in lines[1:]:
                m = re.match(r"(\s*)(mr_cache_ttl|http_workers)(\s*=.*)", ln)
                if m:
                    moved.append(("cache_ttl" if m.group(2) == "mr_cache_ttl" else m.group(2)) + m.group(3))
                else:
                    body.append(ln)
            if moved:
                out.append(["providers", ["[providers]"] + moved + [""]])
            out.append(["providers.gitlab", ["[providers.gitlab]"] + body])
            changes.append("[gitlab] -> [providers.gitlab]"
                           + (" + [providers] cache_ttl/http_workers" if moved else ""))
            continue
        if name and name.startswith("bases."):
            new = [re.sub(r"^(\s*)commands(\s*=)", r"\1prepare\2", ln) for ln in lines]
            if new != lines:
                changes.append(f"[{name}] commands -> prepare")
            out.append([name, new])
            continue
        if name == "general":
            seen_general = True
            extra = ([] if has_lang else ['lang = "ru"']) + [f"config_version = {CONFIG_VERSION}"]
            out.append([name, insert_tail(lines, extra)])
            changes.append("[general] " + ("" if has_lang else 'lang = "ru" (keeps the old output language), ')
                           + f"config_version = {CONFIG_VERSION}")
            continue
        out.append([name, lines])
    if not seen_general:
        tail = ["", "[general]"] + ([] if has_lang else ['lang = "ru"']) + [f"config_version = {CONFIG_VERSION}"]
        out.append(["general", tail])
        changes.append("added [general] " + ("" if has_lang else 'lang = "ru", ')
                       + f"config_version = {CONFIG_VERSION}")
    new_text = "\n".join(ln for _, lines in out for ln in lines).rstrip("\n") + "\n"
    return new_text, changes


def effective_equal(old_text, new_text):
    a, b = build(parse_toml(old_text), environ={}), build(parse_toml(new_text), environ={})
    a["general"].pop("config_version")
    b["general"].pop("config_version")
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def migrate_file(path=None, apply=False):
    path = Path(path) if path else config_path()
    try:
        text = path.read_text()
    except OSError:
        return {"path": str(path), "exists": False, "changes": [], "applied": False}
    new_text, changes = migrate_text(text)
    res = {"path": str(path), "exists": True, "changes": changes, "applied": False, "new_text": new_text}
    if not changes:
        return res
    if not effective_equal(text, new_text):
        raise ConfigError("migration would change the effective settings; file left as is")
    if apply:
        backup = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, backup)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(new_text)
        os.replace(tmp, path)
        res.update(applied=True, backup=str(backup))
    return res
