# agent-ops

A Claude Code skill and a small CLI for running many coding agents on one machine:

- **`capacity`** — how many more agents the machine can take right now (CPU load, free memory,
  swap, free disk), and which repos/worktrees/processes are using the resources.
- **`worktrees`** — an inventory of every git worktree under your project roots (size, dirty state,
  unpushed commits, MR state, age, who has it open), a registry of who created which worktree,
  and a conservative cleanup that removes only provably safe worktrees.
- **`base`** — one always-fresh shared base per repo that every working copy symlinks its
  `node_modules`, `.nuxt` and similar from, instead of borrowing them from random worktrees.

Python 3 standard library only (3.11+ recommended; older versions use a built-in TOML subset parser).
CLI output is in Russian.

## Install

```bash
git clone <this repo> ~/code/agent-ops
~/code/agent-ops/install.sh
```

`install.sh` symlinks `~/.claude/skills/agent-ops` to `<repo>/skill` (which links `scripts/` back to
the repo), moves an existing non-symlink skill directory to `~/.claude/skills/agent-ops.bak-<date>`,
and creates `~/.config/agent-ops/config.toml` from `config.example.toml` if there is none.
Updating is `git pull`.

Run it directly or put it on your `PATH`:

```bash
~/.claude/skills/agent-ops/scripts/agent-ops capacity
```

The wrapper runs everything under `nice -n 10`.

## Configuration

Precedence: built-in defaults < `~/.config/agent-ops/config.toml` (or `$AGENT_OPS_CONFIG`) <
environment variables `AGENT_OPS_<SECTION>_<KEY>` (lists split on `:` or `,`). See
[`config.example.toml`](config.example.toml) for every key.

| Key | Default | Meaning |
| --- | --- | --- |
| `worktrees.roots` | `["~/projects"]` | Directories scanned for clones and worktrees |
| `worktrees.extra_probe_paths` | `/tmp`, `/private/tmp`, `/private/var/folders` | Other places linked worktrees may live and may be inspected |
| `worktrees.marker` | `-wt-` | Worktree directory naming convention (`repo-wt-task`) |
| `worktrees.stale_hours` | `24` | Never remove a worktree someone worked in more recently |
| `worktrees.safe_ignored` | `node_modules`, `.nuxt`, `.output`, `dist`, `.turbo`, `__pycache__`, `.venv` | Ignored names that do not block removal |
| `worktrees.task_pattern` | empty | Regex that `register --task` should match |
| `worktrees.protect` | `[]` | Paths/globs cleanup never removes (with everything under them) |
| `worktrees.link_scan_depth` | `3` | How deep to look for symlinks inside each worktree |
| `gitlab.api_url` / `gitlab.host` | empty | Enables MR checks; empty = off |
| `gitlab.token_env` | `GITLAB_TOKEN` | Env var with the GitLab token |
| `gitlab.keychain_service` | empty | macOS Keychain item with the token (fallback) |
| `capacity.*` | see example | CPU/RAM/disk per agent, reserves, swap rule, `max_agents` |
| `general.decider` | `владельца` | Who the "needs a decision" list is for |
| `general.state_dir` | `~/.claude/agent-ops` | Registry, MR cache, `inventory.json` |

The GitLab token is read into memory only and is never printed or written to disk.

## Commands

```bash
agent-ops capacity [--top N] [--no-procs]   # exit code 1 = do not start another agent
agent-ops worktrees inventory [--table] [--json] [--no-cache]
agent-ops worktrees register <path> --task ABC-123 --by <session|agent> [--note ...]
agent-ops worktrees cleanup [--apply] [--limit N] [--no-cache]
```

- `capacity` — verdict "+N agents (bottleneck: CPU/memory/disk/swap)", then the top processes by CPU
  and RSS and a per-owner sum. The owner is the repo/worktree found in the process cwd or command line,
  or `[claude-code pid N]` for agent sessions without a project cwd.
- `inventory` — summary by class, top-N by size; the full JSON goes to `<state_dir>/inventory.json`.
- `register` — appends a line to `<state_dir>/worktrees.jsonl`; the inventory reports unregistered,
  deleted and forgotten worktrees.
- `cleanup` — a dry run by default: what would be removed, how much space, and a "needs a decision"
  list with a ready-to-run command for each item (never executed by the tool).

## Shared base

Agents working in many worktrees of one repo should not install dependencies in each, and should not
symlink them from each other's worktrees (those get cleaned up). A base is a detached worktree of the
repo on a fresh `origin/main`, prepared once and shared:

```toml
[bases.web]
repo = "~/projects/web"                       # main clone
# dir = "~/.cache/agent-ops/bases/web"        # default
ref = "origin/main"
links = ["node_modules", ".nuxt"]
hash_files = ["pnpm-lock.yaml", "package.json", "pnpm-workspace.yaml", ".npmrc"]
commands = ["pnpm install --frozen-lockfile", "pnpm exec nuxi prepare"]
env = ["CI=1"]
```

```bash
agent-ops base sync web          # fetch, checkout ref (+ submodules); commands only if the hash changed
agent-ops base link <worktree>   # symlink each `links` entry from the base into the working copy
agent-ops base unlink <worktree> # remove symlinks that point into a base (nothing else)
agent-ops base status
```

- `sync` runs `git fetch <remote> <branch>`, `checkout --force --detach` (the base is machine-managed:
  tracked edits there are discarded, ignored files stay) and `submodule update --init --recursive`.
  The commands run under `nice -n 10`, only when the hash of `hash_files` + the base settings differs
  from the last successful run (or a `links` entry is missing, or `--force`). A lock file prevents
  parallel syncs. Output goes to `<state_dir>/bases/<name>.log`.
- `link` replaces an existing symlink, but never a real directory or file: move it away first.
  The base is picked by the worktree's main clone, or with `--base`.
- Bases are always protected from `cleanup` (class `base`). Prepare the base in a quiet moment:
  working copies see `node_modules` change while `install` runs.
- `env` values expand `${VAR}` at run time, so registry tokens stay out of the config file.
- Bases are configured in the file only (no environment variables). If the repo pins a package
  manager version (`packageManager`, `engines.pnpm`), run it through `corepack pnpm ...`.

## Safe cleanup criteria

`cleanup --apply` removes a worktree only when **all** of these hold:

- it is a linked worktree, not a main clone, and not locked;
- it is clean (`git status --porcelain`, ignoring `node_modules`/`.nuxt`) and not detached;
- it has no ignored files outside `safe_ignored` (`git status --ignored`): `.env`, `.vault-pass`,
  `*.tfstate` and the like would be deleted silently by `git worktree remove`; such worktrees are
  listed for a human with the file **names** only;
- it has no commits outside the remotes (`HEAD --not --remotes`), or HEAD equals the MR's sha;
- its MR is merged or closed, **or** HEAD is already in `origin/<default branch>`
  (without GitLab configured only the second condition applies);
- nobody worked in it for `stale_hours` (mtime of `.git`, HEAD, index, the last commit and every
  tracked file) and no process has its cwd inside it;
- no other worktree or clone has a symlink pointing at it or inside it (`node_modules`, `.nuxt`,
  `.output`, anything; scanned down to `link_scan_depth` directories), and it is not in `worktrees.protect`.

Right before each removal every condition is re-checked (the MR without cache, symlinks rescanned). Removal is
`git worktree remove` **without `--force`**, followed by `git worktree prune`. Local branches are
never deleted. Dirty worktrees, worktrees with ignored files, open MRs, unpushed commits, detached HEADs, branches without MR,
symlink donors, locked, broken and non-git directories are only listed for a human.

## Limitations

- **macOS** is the primary platform: memory uses `memory_pressure -Q` (free percentage) and
  `sysctl` (`hw.memsize`, `vm.swapusage`, `hw.ncpu`); the token fallback uses Keychain (`security`).
  Worktrees outside the roots and probe paths (e.g. in `~/Documents`) are not inspected because
  macOS privacy prompts can block `git` there; they are reported as `external`.
- **Linux**: `capacity` falls back to `/proc/meminfo` (`MemAvailable`, swap) and `os.cpu_count()`;
  Keychain is unavailable, use `GITLAB_TOKEN`. Process ownership needs `lsof` and `ps`. Not tested
  as thoroughly as macOS. Windows is not supported.
- MR checks support GitLab only. No `git fetch` is done, so a stale `origin/<default>` makes the
  verdict stricter, not looser.
- Inventory is I/O heavy (git status + `du` per worktree): minutes for hundreds of worktrees.
- There is no scheduler on purpose; never schedule `cleanup --apply`.

## License

MIT

---

# agent-ops (по-русски)

Навык Claude Code и небольшая CLI для работы многих агентов на одной машине:

- **`capacity`** — сколько ещё агентов потянет машина прямо сейчас (загрузка CPU, свободная память,
  своп, свободный диск) и какие репо/worktree/процессы её грузят.
- **`worktrees`** — опись всех git worktree в корнях проектов (размер, грязный ли, неотправленные
  коммиты, состояние MR, возраст, кто держит открытым), реестр «кто какой worktree создал» и
  осторожная уборка, которая удаляет только доказуемо безопасное.

Только стандартная библиотека Python 3 (лучше 3.11+; на старых — встроенный разбор подмножества TOML).
Вывод CLI — на русском.

## Установка

```bash
git clone <этот репо> ~/code/agent-ops
~/code/agent-ops/install.sh
```

`install.sh` делает симлинк `~/.claude/skills/agent-ops` → `<репо>/skill` (внутри `scripts/` ссылается
обратно на репо), переносит существующий каталог навыка в `~/.claude/skills/agent-ops.bak-<дата>` и
создаёт `~/.config/agent-ops/config.toml` из `config.example.toml`, если конфига ещё нет.
Обновление — `git pull`. Обёртка `scripts/agent-ops` запускает всё под `nice -n 10`.

## Конфиг

Порядок: встроенные умолчания < `~/.config/agent-ops/config.toml` (или `$AGENT_OPS_CONFIG`) <
переменные окружения `AGENT_OPS_<СЕКЦИЯ>_<КЛЮЧ>` (списки через `:` или `,`). Все ключи — в
[`config.example.toml`](config.example.toml):

- `worktrees.roots` — где искать клоны и worktree (по умолчанию `~/projects`);
  `extra_probe_paths` — где ещё могут лежать worktree (`/tmp` и т. п.); `marker` — шаблон имени
  каталога worktree (`-wt-`); `stale_hours` — если в worktree работали за это время (24 ч), не удалять;
  `safe_ignored` — игнорируемые имена, которые не мешают удалению; `task_pattern` — регулярка для `--task`; `protect` — пути/шаблоны,
  которые уборка не трогает никогда; `link_scan_depth` — глубина поиска симлинков внутри worktree.
- `gitlab.api_url` / `gitlab.host` — включают проверку MR; пусто — выключена, и «можно убрать»
  только если HEAD уже в основной ветке origin. Токен — из `GITLAB_TOKEN` (`token_env`) или из
  macOS Keychain (`keychain_service`); хранится только в памяти, не печатается.
- `capacity.*` — CPU/память/диск на агента, резервы, правило свопа, потолок `max_agents`.
- `general.decider` — для кого список «на решение …» (по умолчанию «владельца»);
  `general.state_dir` — реестр, кэш MR и `inventory.json`.

## Команды

```bash
agent-ops capacity [--top N] [--no-procs]   # код выхода 1 = нового агента не запускать
agent-ops worktrees inventory [--table] [--json] [--no-cache]
agent-ops worktrees register <путь> --task ABC-123 --by <сессия|агент> [--note ...]
agent-ops worktrees cleanup [--apply] [--limit N] [--no-cache]
```

`cleanup` без `--apply` — сухой прогон: что удалится, сколько места освободится и список
«на решение» с готовой командой на каждый пункт (сам инструмент её не выполняет).

## Общая база

Агенты в разных worktree одного репо не ставят зависимости в каждом и не берут их симлинком из чужих
worktree (их убирает уборка). База — detached worktree репо на свежем `origin/main`, подготовленный
один раз и общий для всех. Конфиг — секция `[bases.<имя>]` (пример выше): `repo` — основной клон,
`dir` — каталог базы (по умолчанию `~/.cache/agent-ops/bases/<имя>`), `ref`, `links` — что ставить
симлинками, `hash_files` — от чего зависит подготовка, `commands` — команды подготовки, `env`.

```bash
agent-ops base sync <имя>        # fetch, checkout ref (+ сабмодули); команды — только если сменился хэш
agent-ops base link <worktree>   # симлинки links из базы в рабочую копию
agent-ops base unlink <worktree> # снять симлинки, ведущие в базу (больше ничего)
agent-ops base status
```

- `sync`: `git fetch <remote> <ветка>`, `checkout --force --detach` (база управляется инструментом:
  правки отслеживаемых файлов в ней выбрасываются, игнорируемые остаются), `submodule update --init
  --recursive`. Команды — под `nice -n 10` и только если хэш `hash_files` + настроек базы отличается
  от прошлого успешного запуска (или нет чего-то из `links`, или `--force`). Блокировка не даёт
  запустить два sync сразу. Лог — `<state_dir>/bases/<имя>.log`.
- `link` заменяет существующий симлинк, но не настоящий каталог или файл — его сначала убрать.
  База выбирается по основному клону worktree или через `--base`.
- База всегда защищена от `cleanup` (класс `base`). Готовить базу в спокойный момент: пока идёт
  `install`, рабочие копии видят меняющийся `node_modules`.
- В `env` раскрываются `${VAR}` во время запуска — токены реестров не попадают в файл конфига.
- Базы задаются только в файле конфига (без переменных окружения). Если репо закрепляет версию
  менеджера пакетов (`packageManager`, `engines.pnpm`), запускать через `corepack pnpm ...`.

## Критерии безопасной уборки

`cleanup --apply` удаляет worktree, только если выполнено **всё**: linked worktree (не основной клон),
не locked; чистый (`git status --porcelain` без `node_modules`/`.nuxt`) и не detached; нет коммитов вне
remote (или HEAD совпадает с sha MR); MR merged/closed **или** HEAD уже в `origin/<основная ветка>`
(без GitLab — только второе); нет игнорируемых файлов вне `safe_ignored` (`.env`, `.vault-pass`,
`*.tfstate` и т. п. `git worktree remove` удалил бы молча — такие worktree идут человеку, в выводе
только имена файлов); никто не работал в нём `stale_hours` (mtime `.git`, HEAD, index, коммита и
отслеживаемых файлов), ни один процесс не стоит в нём (cwd); ни один
другой worktree или клон не ссылается на него или внутрь него симлинком (`node_modules`, `.nuxt`,
`.output` — любой); его нет в `worktrees.protect`.

Перед каждым удалением всё перепроверяется (MR — без кэша, симлинки — заново). Удаление — `git worktree remove`
**без `--force`**, затем `git worktree prune`. Локальные ветки не удаляются. Грязные, с игнорируемыми файлами, с открытым MR,
с неотправленными коммитами, detached, ветки без MR, доноры симлинков, locked, битые и не-git
каталоги только попадают в список для человека.

## Ограничения

- Основная платформа — **macOS**: память через `memory_pressure -Q` и `sysctl` (`hw.memsize`,
  `vm.swapusage`, `hw.ncpu`), токен — через Keychain (`security`). Worktree вне корней и путей проверки
  (например, в `~/Documents`) не открываются — там macOS может повесить `git` на диалоге доступа;
  они идут в класс `external`.
- **Linux**: `capacity` берёт `/proc/meminfo` (`MemAvailable`, своп) и `os.cpu_count()`; Keychain нет —
  только `GITLAB_TOKEN`; для владельцев процессов нужны `lsof` и `ps`. Проверено меньше, чем macOS.
  Windows не поддерживается.
- MR — только GitLab. `git fetch` не делается: устаревший `origin/<основная>` делает оценку строже.
- Опись тяжёлая по диску (git status + `du` на каждый worktree): минуты на сотни worktree.
- Расписания нет намеренно; `cleanup --apply` по расписанию не ставить.
