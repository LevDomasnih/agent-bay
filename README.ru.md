# agent-bay

[![CI](https://github.com/LevDomasnih/agent-bay/actions/workflows/ci.yml/badge.svg)](https://github.com/LevDomasnih/agent-bay/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/agent-bay.svg)](https://pypi.org/project/agent-bay/)
[![Python versions](https://img.shields.io/pypi/pyversions/agent-bay.svg)](https://pypi.org/project/agent-bay/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Linux-lightgrey.svg)
![Dependencies](https://img.shields.io/badge/core%20dependencies-none-brightgreen.svg)

**«Можно +2 агентов»: сколько ещё агентов-программистов выдержит машина — и уборка worktree, которые
они оставляют, без потери работы.**

[English version](README.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/capacity-dark.gif">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/capacity-light.gif">
  <img alt="agent-bay capacity: можно +2 агентов (упор: память), топ процессов и чьи они: worktree и сессии агентов" src="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/capacity-light.gif" width="100%">
</picture>

## Зачем

Несколько агентов параллельно (Claude Code, Codex CLI, Cursor, Gemini CLI, ...) — это обычно по git
worktree на задачу. Быстро ломаются две вещи:

- **Машина плавится.** N агентов гоняют тесты, сборки и установки. Что машина уже в свопе, становится
  понятно, когда всё встало, и непонятно, *какой* агент или worktree её ест.
- **Кончается диск.** Копятся M worktree, у каждого свой `node_modules` или `.venv`. Удалять руками
  страшно: какие слиты, где незакоммиченная работа, неотправленные коммиты или `.env`, который
  `git worktree remove` молча удалит?

agent-bay отвечает на «можно ещё агента?» числом, раскладывает нагрузку по репо, worktree и сессиям
агентов и удаляет только те worktree, безопасность удаления которых доказана.

## Возможности

- **Ёмкость: «можно +N агентов»** по загрузке CPU, свободной памяти, свопу / давлению памяти и диску,
  плюс *кто* грузит машину — по репо, worktree и сессиям агентов. Код выхода 1, когда места нет, —
  скрипты и агенты могут на это опираться.
- **Опись worktree и безопасная уборка**: все worktree в корнях проектов с классом (слит, грязный,
  не отправлен, открытый MR/PR, ...), размером и возрастом; реестр «кто какой создал и зачем»; уборка —
  по умолчанию сухой прогон, никогда не `--force`, всё перепроверяется прямо перед удалением.
- **Общие базы зависимостей**: одна всегда свежая база на репо с прогретым store пакетов; новый
  worktree получает из него настоящий `node_modules` за секунды и без сети (копирование при записи /
  жёсткие ссылки), а не качает сам и не берёт у соседа. Режим симлинков — для `.venv` и своих сборок.
- **Работает с вашим агентом**: CLI, **MCP-сервер** для любого MCP-клиента (Claude Code, Codex CLI,
  Cursor, Gemini CLI, ...), **навык Claude Code** и **hooks Claude Code**, которые сами сообщают
  агенту, что ресурсы освободились или кончились.
- **Знает про MR/PR**: провайдеры GitLab и GitHub (токен или CLI `gh`) — чтобы понимать, что слито.
- **Маленький и скучный**: ядро — только стандартная библиотека Python 3.9+; macOS и Linux.

## Быстрый старт

```bash
uv tool install agent-bay          # или: pipx install agent-bay
agent-bay capacity                 # сколько ещё агентов поместится и кто грузит машину
agent-bay worktrees cleanup        # сухой прогон: что можно убрать, сколько ГБ, что решать человеку
```

Укажите `worktrees.roots` (где лежат клоны) в `~/.config/agent-bay/config.toml`; все ключи описаны в
[`config.example.toml`](config.example.toml). Вывод по-русски: `[general] lang = "ru"`. С MCP-сервером
(Python 3.10+): `uv tool install 'agent-bay[mcp]'` или `pipx install 'agent-bay[mcp]'`.

До первого релиза на PyPI — из GitHub:
`uv tool install 'agent-bay[mcp] @ git+https://github.com/LevDomasnih/agent-bay'`.

Без установки: `git clone https://github.com/LevDomasnih/agent-bay && cd agent-bay`, затем
`scripts/agent-bay ...` (запускается под `nice`).

## Подключение к агенту

MCP-сервер — способ, не зависящий от агента: это обычный MCP поверх stdio, его может запустить любой
клиент с поддержкой локальных stdio-серверов. Claude Code дополнительно получает навык и hooks.

| | CLI | MCP-сервер | Навык | Hooks (сигналы сами) |
| --- | --- | --- | --- | --- |
| Claude Code | да | да | да | да |
| OpenAI Codex CLI | да | да | да (`~/.agents/skills`) | нет, вместо них инструкции в AGENTS.md |
| Cursor, Gemini CLI, другие MCP-клиенты | да | да | - | нет |

### Claude Code

```bash
claude mcp add agent-bay -- agent-bay mcp          # MCP-инструменты: capacity, worktree_*, base_*
agent-bay install-hooks --apply --scope user       # hooks в ~/.claude/settings.json (сначала бэкап)
./install.sh                                       # из клона: навык -> ~/.claude/skills/agent-bay
```

Навык учит агента, когда проверять ёмкость, как регистрировать worktree и как инструктировать
сабагентов (`skill/agent-rules.md`). Hooks описаны [ниже](#сигналы-агенту-hooks-claude-code).

### OpenAI Codex CLI

Подключите MCP-сервер командой:

```bash
codex mcp add agent-bay -- agent-bay mcp
```

или в `~/.codex/config.toml`:

```toml
[mcp_servers.agent-bay]
command = "agent-bay"
args = ["mcp"]
tool_timeout_sec = 600     # опись и sync базы на сотнях worktree идут минутами (по умолчанию 300)
```

Аналога hooks Claude Code у Codex нет, поэтому скажите ему, когда звать инструменты: положите текст
ниже в `~/.codex/AGENTS.md` (для всех проектов) или в `AGENTS.md` репо (текст на английском — агенты
понимают оба языка, правьте как удобно):

```markdown
## Shared machine: agent-bay

Several coding agents share this machine.
- Before starting a subagent or a heavy command (full test run, build, dependency install), call the
  `capacity` tool of the agent-bay MCP server (or run `agent-bay capacity`). If slots is 0 or state is
  "overloaded", start nothing heavy and tell the user which owners use the most CPU/memory.
- After creating a git worktree: `worktree_register` with the path, the task and `by = "codex"`.
- Need node_modules/.venv in a new worktree: `base_link`; never copy them from another worktree.
- Cleaning up worktrees: `worktree_cleanup` without `apply` (dry run), show the plan, and call it with
  `apply=true, confirm=true` only after the user says yes.
```

Навыки Codex тоже читает — из `~/.agents/skills`; тот же навык, что у Claude Code:
`ln -s "$PWD/skill" ~/.agents/skills/agent-bay` (из клона).

### Cursor, Gemini CLI и другие MCP-клиенты

Cursor: `~/.cursor/mcp.json` (все проекты) или `.cursor/mcp.json` (один проект):

```json
{ "mcpServers": { "agent-bay": { "type": "stdio", "command": "agent-bay", "args": ["mcp"] } } }
```

Gemini CLI: `gemini mcp add --scope user agent-bay agent-bay mcp` или в `~/.gemini/settings.json`:

```json
{ "mcpServers": { "agent-bay": { "command": "agent-bay", "args": ["mcp"] } } }
```

Остальные клиенты обычно принимают такую же запись `mcpServers`: команда `agent-bay`, аргумент `mcp`,
stdio. Сервер сам отдаёт инструкции, когда что звать; текст для AGENTS.md выше годится как файл правил
для клиентов, которые такие читают. Если клиент не находит `agent-bay` в PATH — укажите абсолютный путь
из `which agent-bay`.

## Как устроено

```mermaid
flowchart LR
    subgraph agents["Агенты"]
        A1["сессия Claude Code"]
        A2["сабагенты"]
        A3["Codex CLI, Cursor, Gemini CLI,<br/>другие MCP-клиенты"]
    end
    subgraph entry["Входы agent-bay"]
        H["hooks (Claude Code)<br/>PreToolUse / UserPromptSubmit / PostToolUse"]
        M["MCP-сервер<br/>agent-bay mcp"]
        C["CLI<br/>agent-bay ..."]
    end
    subgraph core["ядро (только stdlib)"]
        CAP["capacity<br/>load, RAM, своп, PSI, диск,<br/>кто грузит"]
        WT["worktrees<br/>опись, реестр, безопасная уборка"]
        BASE["общие базы<br/>sync, офлайн-установка или ссылки,<br/>только чтение, целостность"]
        PRV["провайдеры MR/PR<br/>gitlab, github"]
    end
    A1 -- "события hooks" --> H
    A1 & A2 & A3 -- "вызовы инструментов" --> M
    A1 & A3 -- "навык / shell" --> C
    H --> CAP
    H --> BASE
    M --> CAP & WT & BASE
    C --> CAP & WT & BASE
    WT --> PRV
```

## Примеры

### `agent-bay capacity`

```text
можно +2 агентов (упор: память)
cpu: load 3.10/2.95 (1м/5м) на 10 ядер → 4 | память: свободно 31% из 32.0 ГБ → 2 | своп: 512 МБ | диск: 180.4 ГБ свободно → 77
worktree: 14 | процессов node: 22

топ-3 по CPU:
   142.0%     2310 МБ  web-wt-ABC-101                                pnpm vitest run src/cart --maxWorkers=2
    61.5%      880 МБ  [claude-code pid 4242 @ ~/projects]           claude
    40.2%     1210 МБ  api                                           python -m pytest tests/unit

чьё грузит (сумма по владельцу, топ-3 по CPU, затем по памяти):
   188.3%    4.1 ГБ    37 проц.  web-wt-ABC-101
    61.5%    1.2 ГБ     9 проц.  [claude-code pid 4242 @ ~/projects]
    40.2%    1.3 ГБ     4 проц.  api
```

Код выхода 0, если есть хотя бы одно место, иначе 1; `--json` — то же структурой.

### `agent-bay worktrees inventory --table`

```text
worktree (linked): 9, 6.3 ГБ | каталогов *-wt-*: 9 | основных клонов: 3 (4.8 ГБ) | не git/битых: 0
  можно убрать                            3      1.9 ГБ
  моложе 24 ч — подождать                 2      1.1 ГБ
  грязные                                 1      0.4 ГБ
  открытый MR/PR                          2      1.6 ГБ
  донор симлинков для других              1      1.3 ГБ
  основной клон                           3      4.8 ГБ
реестр: записей 8, без записи 1, удалены с диска 0, забытые 3

link_donor  1.3G  2026-05-02 10:14 clean MR:merged   feature/ABC-90                           web-wt-ABC-90
open_mr     0.9G  2026-05-06 18:40 clean MR:opened   feature/ABC-120                          web-wt-ABC-120
removable   0.8G  2026-05-01 09:02 clean MR:merged   feature/ABC-77                           web-wt-ABC-77
...
```

Попробовать на одноразовой песочнице: `docs/demo/setup.sh` собирает в фейковом домашнем каталоге
`/tmp/agent-bay-demo` два репо с worktree в разных состояниях; `source /tmp/agent-bay-demo/.bay/env.sh`
направляет на них `agent-bay`. GIF в этом README записаны с этой песочницы через
[VHS](https://github.com/charmbracelet/vhs): `make demo` перерисовывает их (тёмная и светлая тема), а
workflow «Demo GIFs» делает то же на каждом релизе.

## Ёмкость

```text
места  = min(cpu, память, диск, max_agents)
cpu    = (ядра * cpu_usable_fraction - max(load1, load5)) / cpu_per_agent
память = (свободно RAM % - mem_reserve_pct) / mem_pct_per_agent
диск   = (свободно ГБ - disk_reserve_gb) / disk_gb_per_agent
```

Машина **перегружена** (мест принудительно 0), если своп больше `swap_limit_mb` при свободной памяти
меньше `swap_min_free_pct`, либо на Linux давление памяти (`/proc/pressure/memory`, *some avg10*)
выше `psi_some_limit`.

| | macOS | Linux |
| --- | --- | --- |
| load | `os.getloadavg` | `/proc/loadavg` |
| свободная память | `memory_pressure -Q` | `MemAvailable` из `/proc/meminfo` |
| своп | `sysctl vm.swapusage` | `SwapTotal - SwapFree` |
| давление памяти | — | PSI `/proc/pressure/memory` |
| cwd процессов | `lsof` | `/proc/<pid>/cwd` |

Windows не поддерживается (CLI так и пишет и выходит с кодом 2; hooks молчат).

## Сигналы агенту: hooks Claude Code

Hooks — родной механизм Claude Code для подачи контекста агенту, опрашивать ничего не нужно.
Другие агенты получают то же, вызывая MCP-инструмент `capacity`.

```mermaid
sequenceDiagram
    participant Agent as агент Claude Code
    participant CC as Claude Code
    participant AO as agent-bay hook PreToolUse
    participant Cap as capacity
    Agent->>CC: запустить сабагента (инструмент Agent / Task)
    CC->>AO: JSON hook в stdin (tool_name, session_id)
    AO->>Cap: замер load, RAM, свопа, диска
    AO->>AO: минус агенты, запущенные за последние 3 мин
    alt места есть
        AO-->>CC: additionalContext «после запуска останется примерно N»
        CC->>Agent: сабагент стартует, заметка рядом с результатом
    else места нет / перегрузка
        AO->>Cap: кто грузит машину (топ владельцев)
        AO-->>CC: permissionDecision "ask" (или "deny") + причина и кто грузит
        CC->>Agent: решает человек, агент видит причину
    end
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/agent-dark.gif">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/agent-light.gif">
  <img alt="Сценарий сессии агента: запуск трёх сабагентов; hook agent-bay пропускает двух и спрашивает перед третьим, потому что машина заполнена" src="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/agent-light.gif" width="100%">
</picture>

- **PreToolUse** на инструменте сабагентов (`Agent|Task`): если места нет — `ask` (по умолчанию)
  или `deny` с причиной и главными потребителями; иначе только заметка «после запуска останется
  примерно N». Каждый пропущенный запуск резервирует место на `launch_grace_minutes`, чтобы пачка
  запусков не прошла по одному и тому же устаревшему замеру.
- **UserPromptSubmit / PostToolUse** (Bash и сабагенты): короткая заметка *только при смене
  состояния* (освободилось, заполнено, перегрузка с главными потребителями), не чаще раза в
  `interval_minutes` на сессию; PostToolUse смотрит на машину не чаще раза в `check_seconds`.
  Если общую базу изменили после sync, это тоже приходит агенту.
- Hooks не блокируют при сбое: любая ошибка — пустой вывод и код 0.

Подключение:

```bash
agent-bay install-hooks --print                    # напечатать блок и вставить самому
agent-bay install-hooks --apply --scope user       # влить в ~/.claude/settings.json (сначала бэкап)
agent-bay install-hooks --apply --scope project    # .claude/settings.json текущего репо
agent-bay install-hooks --remove --scope user      # убрать
```

`--apply` сохраняет все прочие настройки и hooks, заменяет только прежние записи agent-bay (или
agent-ops), проверяет результат (`jq`, если есть) и сначала пишет `settings.json.bak-<время>`. Блок — как в
[английском README](README.md#signals-to-the-agent-claude-code-hooks); `install-hooks` подставляет
абсолютный путь к найденному `agent-bay`.

## MCP-сервер

`agent-bay mcp` запускает сервер на stdio (нужен extra `mcp`, Python 3.10+); как подключить его к
каждому агенту — в разделе [Подключение к агенту](#подключение-к-агенту). В `.mcp.json` проекта:

```json
{ "mcpServers": { "agent-bay": { "command": "agent-bay", "args": ["mcp"] } } }
```

| Инструмент | Что делает |
| --- | --- |
| `capacity` | места, упор, состояние (`available` / `full` / `overloaded`), метрики, топ процессов и владельцев |
| `worktree_inventory` | все worktree с классом, размером, состоянием MR/PR; фильтр `classes`; свежий скан переиспользуется |
| `worktree_register` | записать путь, задачу и автора нового worktree |
| `worktree_cleanup` | по умолчанию сухой прогон; удаляет только при `apply=true` **и** `confirm=true` |
| `base_status` | общие базы: коммит, подготовка, только чтение, изменения после sync |
| `base_sync` | обновить базу; подготовка — только если сменились hash-файлы |
| `base_link` / `base_unlink` | дать рабочей копии зависимости базы (офлайн-установка или симлинки) / снять симлинки |

Ресурс `agent-bay://capacity` (JSON) и подсказки `before_launching_agents`, `clean_up_worktrees`.
В инструкциях сервера описано, когда что вызывать. Необязательная зависимость — официальный SDK
[`mcp`](https://pypi.org/project/mcp/) (работают 1.x и 2.x).

## Worktree

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/inventory-dark.gif">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/inventory-light.gif">
  <img alt="agent-bay worktrees inventory: все worktree по классам (можно убрать, грязные, не отправлены, ignored-файлы, без MR) с размерами и датами" src="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/inventory-light.gif" width="100%">
</picture>

```mermaid
stateDiagram-v2
    [*] --> created: git worktree add
    created --> registered: worktrees register
    registered --> linked: base link
    linked --> working
    working --> mr_open: push + MR/PR
    mr_open --> merged: слит / закрыт
    merged --> cooling: < 24 ч с последней правки
    cooling --> safe: перепроверка перед удалением
    safe --> [*]: git worktree remove (без --force)

    working --> decide: грязный / неотправленные / нет MR
    merged --> decide: донор симлинков, игнорируемые файлы (.env), protect
    decide --> [*]: человек выполняет напечатанную команду
```

`worktrees cleanup` — сухой прогон, если не указан `--apply`:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/cleanup-dark.gif">
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/cleanup-light.gif">
  <img alt="agent-bay worktrees cleanup, сухой прогон: уйдут два worktree и 1.1 ГБ, остальное — человеку с готовыми командами" src="https://raw.githubusercontent.com/LevDomasnih/agent-bay/main/docs/demo/gifs/cleanup-light.gif" width="100%">
</picture>

Решение по каждому worktree, по порядку:

```mermaid
flowchart TD
    S["linked worktree"] --> B{"общая база или<br/>в worktrees.protect?"}
    B -- да --> P["protected / base: не удаляется никогда"]
    B -- нет --> D{"на него ссылаются<br/>симлинками другие?"}
    D -- да --> LD["link_donor: на решение"]
    D -- нет --> L{"locked?"}
    L -- да --> LK["locked: на решение"]
    L -- нет --> DI{"незакоммиченные правки?"}
    DI -- да --> DR["dirty: на решение"]
    DI -- нет --> IG{"игнорируемые файлы вне<br/>safe_ignored (.env ...)?"}
    IG -- да --> IF["ignored_files: на решение"]
    IG -- нет --> DT{"detached HEAD?"}
    DT -- да --> DE["detached: на решение"]
    DT -- нет --> UP{"коммиты, которых<br/>нет на remote?"}
    UP -- да --> UN["unpushed: на решение"]
    UP -- нет --> MR{"состояние MR/PR"}
    MR -- открыт --> OM["open_mr: на решение"]
    MR -- "слит / закрыт<br/>или HEAD в основной ветке" --> BU{"открыт процессом или<br/>правился < 24 ч назад?"}
    MR -- "нет" --> NM["no_mr: на решение"]
    MR -- "ошибка API" --> MU["mr_unknown: на решение"]
    BU -- да --> W["busy / recent: подождать"]
    BU -- нет --> R["removable: можно убрать"]
```

Прочие классы: `main` (основной клон), `prunable` (каталога уже нет), `broken` / `nongit`
(каталоги `*-wt-*`, которые не worktree), `external` (вне проверяемых путей, не открывается).

### Провайдеры MR/PR

| Провайдер | Как | Конфиг |
| --- | --- | --- |
| `gitlab` | REST API; токен из `token_env` (по умолчанию `GITLAB_TOKEN`), затем Keychain macOS | `[providers.gitlab] host = "gitlab.example.com"` |
| `github` | токен из `GITHUB_TOKEN` / `GH_TOKEN` / Keychain, иначе CLI `gh` с его входом | `[providers.github]` (host по умолчанию `github.com`) |
| нет | консервативно: можно убрать, только если HEAD уже в `origin/<основная>` | — |

Remote сопоставляется по хосту (`aliases` — для ssh-алиасов). Токены живут только в памяти,
не печатаются и не пишутся.

## Общая база

Один detached worktree на репо на `ref` (по умолчанию `origin/main`), подготовленный один раз. Рабочие
копии получают из него зависимости командой `agent-bay base link <worktree>` в одном из двух режимов.

### Режим install (по умолчанию для pnpm)

База держит прогретый store пакетов (`store_dir`, по умолчанию `~/.cache/agent-bay/stores/<имя>`);
`base link` делает офлайн-установку из него **внутри рабочей копии** и затем запускает там
`link_prepare` (для Nuxt — `nuxi prepare`). `node_modules` и `.nuxt` — настоящие каталоги внутри
проекта: `server.fs.allow` у Vite, vitest, eslint и lint-staged разрешают пути как обычно, а записать в
базу из рабочей копии нечем.

```mermaid
flowchart LR
    subgraph sync["base sync (в спокойный момент, под nice)"]
        R["origin/main"] --> B["worktree базы"]
        B -- "prepare: pnpm install<br/>store-dir = store базы" --> S[("store базы<br/>~/.cache/agent-bay/stores/имя")]
    end
    subgraph link["base link worktree"]
        W["worktree"] -- "git submodule update --init<br/>(только если не инициализированы)" --> W
        S -- "pnpm install --frozen-lockfile --offline<br/>клоны / жёсткие ссылки, без сети" --> NM["worktree/node_modules<br/>(настоящий каталог)"]
        NM -- "link_prepare: nuxi prepare" --> NX["worktree/.nuxt<br/>(настоящий каталог)"]
    end
    S -. "пакета нет" .-> E["ошибка: base sync<br/>или --allow-online"]
```

- pnpm: `pnpm install --frozen-lockfile --offline --store-dir <store>`. Где файловая система умеет
  (APFS, btrfs, XFS), pnpm клонирует файлы из store с копированием при записи, иначе (ext4) ставит
  жёсткие ссылки: место почти не тратится, сеть не нужна. Store должен быть на той же файловой
  системе, что и worktree.
- npm: `npm ci --offline --cache <store>`; база наполняет кэш через `npm_config_cache`.
- yarn: в режиме install не поддерживается (офлайн-зеркало настраивается в `.yarnrc` самого репо);
  задайте `install_command` или `mode = "link"`.
- Пакета нет в store — понятная ошибка, а не тихая установка из сети: lockfile как в ref базы —
  `base sync <имя>`; в ветке новые зависимости — `base link <wt> --allow-online` (или
  `allow_online = true`), тогда недостающее берётся из реестра.
- `env` базы (токен реестра через `${VAR}`) действует и на установку, и на `link_prepare`; значения не
  печатаются. Полный вывод — в лог в каталоге состояния, в терминал — шаги и хвост при ошибке.
- Симлинки, оставшиеся от режима link, снимаются первыми; `base unlink` в этом режиме ничего не
  удаляет (каталоги уйдут вместе с worktree).
- `link_prepare` по умолчанию — `prepare` без команд установки.
- После установки `pnpm install` в рабочей копии без `--store-dir` сообщит о чужом store: зависимости
  ставит `base link`, а не ручная установка.

### Режим link

`links` базы подключаются в рабочую копию симлинками (единственный вариант для `python-venv` и
`custom` без pnpm; для остальных — `mode = "link"`).

- После каждого sync подключаемые каталоги становятся **только для чтения** (`chmod -R a-w`; пути из
  `writable`, например `node_modules/.cache`, остаются записываемыми), так что рабочая копия не может
  записать в базу через симлинк. Следующий sync сначала возвращает права.
- После sync снимается отпечаток (mtime/размеры каталогов и файлов до глубины `integrity_depth`);
  `base status`, `base link` и hooks сообщают «база изменена после sync: <пути>».
- `base link` никогда не заменяет настоящий каталог и предупреждает о симлинках в чужие worktree.
- Инструменты, которым нужны зависимости внутри корня проекта (`server.fs.allow` у Vite, конфиг eslint,
  сгенерированный в `.nuxt`), на симлинках ломаются — для них режим install.

### Sync и пресеты

`base sync <имя>` — fetch, checkout и `prepare` только если поменялись `hash_files` или настройки
(под `nice`, с блокировкой). Перевод базы в режим install (или смена `store_dir`) — смена настроек:
следующий sync наполнит store.

Пресеты заполняют `links`, `hash_files` и `prepare` (и задают режим); заданные вами ключи важнее — см.
таблицу в [английском README](README.md#sync-and-presets). Пример для Nuxt (pnpm плюс
сгенерированные типы `.nuxt`):

```toml
[bases.web]
preset = "pnpm"
repo = "~/projects/web"
links = ["node_modules", ".nuxt"]          # режим install: проверяется, что появились после base link
hash_files = ["pnpm-lock.yaml", "package.json", "pnpm-workspace.yaml", ".npmrc", "nuxt.config.ts"]
prepare = ["corepack pnpm install --frozen-lockfile", "corepack pnpm exec nuxi prepare"]
link_prepare = ["corepack pnpm exec nuxi prepare"]   # так и по умолчанию: prepare без установки
env = ["CI=1", "COREPACK_ENABLE_DOWNLOAD_PROMPT=0", "NODE_AUTH_TOKEN=${MY_REGISTRY_TOKEN}"]
# mode = "install"; store_dir = "~/.cache/agent-bay/stores/web"; allow_online = false   (умолчания)
```

Секреты в конфиг не попадают: `${VAR}` в `env` раскрывается при запуске.

## Гарантии безопасности

- **Никогда `--force`.** Удаление — `git worktree remove` + `git worktree prune`; от чего git отказался,
  то остаётся. Локальные ветки не удаляются.
- **Перепроверка прямо перед удалением**: чистый, без игнорируемых файлов, без неотправленных
  коммитов, состояние MR/PR запрошено заново без кэша, давно не правился, не открыт процессом,
  не донор.
- **Доноры симлинков остаются**: worktree, на который ссылается любой другой worktree или клон
  (node_modules, .nuxt, сборка — что угодно), первым не удаляется.
- **Игнорируемые файлы блокируют удаление**: `git worktree remove` молча удаляет игнорируемые файлы,
  поэтому `.env`, `*.tfstate` и подобные оставляют worktree «на решение»; печатаются только имена.
- **`worktrees.protect`** и общие базы не удаляются никогда.
- **24 часа**: worktree, в котором git-метаданные или любой отслеживаемый файл менялись в пределах
  `stale_hours`, ждёт.
- **По умолчанию сухой прогон** — и в CLI, и в MCP (`apply` требует `confirm=true`).
- **Неизвестно — значит нет**: сбой git или API даёт «на решение», а не «можно убрать».
- Пути вне корней и проверяемых путей (например, защищённые папки macOS) не открываются.

## Команды

| Команда | |
| --- | --- |
| `agent-bay capacity [--json] [--top N] [--no-procs]` | свободные места и потребители; код 1 при 0 |
| `agent-bay worktrees inventory [--table] [--json] [--no-cache]` | все worktree, классы, размеры |
| `agent-bay worktrees register <путь> --task T --by КТО` | запись в реестр |
| `agent-bay worktrees cleanup [--apply]` | сухой прогон / удалить безопасные |
| `agent-bay base status [--json]` / `sync <имя> [--force]` / `link <wt> [--allow-online]` / `unlink <wt>` | общие базы |
| `agent-bay hook <Event>` | обработчик hooks Claude Code (JSON в stdin) |
| `agent-bay install-hooks --print \| --apply \| --remove [--scope user\|project\|local]` | settings.json |
| `agent-bay mcp` | MCP-сервер на stdio |
| `agent-bay config show` / `config migrate [--apply]` | итоговые настройки / перевод старого конфига |

## Настройки

Приоритет: встроенные умолчания < `~/.config/agent-bay/config.toml` (или файл из `$AGENT_BAY_CONFIG`) <
переменные окружения `AGENT_BAY_<СЕКЦИЯ>_<КЛЮЧ>` (списки через `:` или `,`), плюс `AGENT_BAY_LANG`.
Итоговые настройки — `agent-bay config show`. Все ключи с умолчаниями — в
[`config.example.toml`](config.example.toml); чаще всего нужны эти:

| Ключ | По умолчанию | |
| --- | --- | --- |
| `general.lang` | `"en"` | язык вывода, `"en"` или `"ru"` |
| `general.state_dir` | `~/.local/state/agent-bay` | реестр, опись, кэши, состояние hooks (учитывает `$XDG_STATE_HOME`) |
| `general.decider` | `""` | кто решает по worktree, которые нельзя удалить автоматически (в плане уборки) |
| `worktrees.roots` | `["~/projects"]` | где лежат клоны (обход на 4 уровня) |
| `worktrees.marker` | `"-wt-"` | каталоги worktree называются `<репо>-wt-<задача>` |
| `worktrees.stale_hours` | `24` | worktree, тронутый позже, ждёт |
| `worktrees.safe_ignored` | `node_modules`, `.nuxt`, `.venv`, ... | ignored-файлы, которые не мешают удалению |
| `worktrees.protect` | `[]` | пути/маски, которые не удаляются никогда |
| `worktrees.task_pattern` | `""` | regex; `register --task` предупреждает при несовпадении |
| `capacity.cpu_per_agent` | `1.5` | ядер на агента |
| `capacity.mem_pct_per_agent` | `8` | % памяти на агента |
| `capacity.disk_gb_per_agent` / `disk_reserve_gb` | `2` / `25` | диск на агента / ниже не опускаться |
| `capacity.swap_limit_mb` | `6144` | своп выше этого при малой свободной памяти = перегрузка |
| `capacity.max_agents` | `10` | жёсткий потолок |
| `hooks.on_full` / `on_overload` | `"ask"` | ответ PreToolUse, когда места нет / перегрузка: `ask`, `deny`, `allow` |
| `hooks.agent_tools` | `["Agent", "Task"]` | инструменты, запускающие сабагентов |
| `providers.gitlab.host` / `providers.github.host` | выкл. / `github.com` | состояние MR/PR для уборки |
| `bases.<имя>.*` | - | общие базы, см. [Общая база](#общая-база) |

Конфиг от agent-ops 0.1 продолжает работать как есть (и выводит по-русски, как раньше).
`agent-bay config migrate` показывает перевод в текущий формат (`[gitlab]` → `[providers.gitlab]`,
`commands` → `prepare`), а `--apply` записывает его, предварительно проверив, что итоговые настройки
не меняются, и оставляет `config.toml.bak-<время>`.

## Переименование из agent-ops

До 0.2 включительно agent-bay назывался **agent-ops** (новое имя — чтобы не пересекаться с другим,
несвязанным пакетом на PyPI). Для существующей установки после обновления ничего не меняется:

- `agent-ops` остаётся устаревшим псевдонимом команды (и `scripts/agent-ops` в клоне, так что пути
  вида `~/.claude/skills/agent-ops/scripts/agent-ops` работают). В терминале он печатает однострочное
  напоминание в stderr; вызовы из hooks, MCP и скриптов разницы не видят.
- `~/.config/agent-ops/config.toml` читается, пока нет `~/.config/agent-bay/config.toml`; разовое
  сообщение подскажет, как его перенести.
- Переменные `AGENT_OPS_*` читаются, если не задана соответствующая `AGENT_BAY_*`.
- Существующие `~/.local/state/agent-ops` и `~/.cache/agent-ops` (реестр, кэши, базы, store)
  используются, пока рядом не появится каталог `agent-bay`.
- `install-hooks --apply` заменяет hooks, записанные agent-ops, а не добавляет второй набор.
- Имя для импорта в Python сменилось с `agent_ops` на `agent_bay`.

## Сравнение

| Задача | Руками | agent-bay |
| --- | --- | --- |
| «Можно ещё агента?» | смотреть в Мониторинг системы / `htop` и гадать | число и ресурс-упор; код выхода для скриптов; агент спрашивает сам (MCP, hooks) |
| «Кто тормозит машину?» | список процессов `node` и `python` | нагрузка, сложенная по репо, worktree и сессиям агентов |
| Убрать старые worktree | `git worktree list` и проверка каждого; `git worktree prune` убирает только записи, чей каталог уже удалён | классы: слит / грязный / не отправлен / открытый MR / ignored-файлы / донор симлинков; удаляются только доказанно безопасные, никогда `--force` |
| Зависимости для нового worktree | свой `pnpm install` в каждом или рискованный симлинк к соседу | офлайн-установка из одного прогретого store на репо или ссылки только для чтения |

agent-bay не создаёт worktree и не запускает агентов: он работает рядом с тем, что это делает (ваш
агент, менеджер worktree, скрипты), и отвечает на «есть ли место» и «безопасно ли удалить».

## Вопросы

**Работает без Claude Code?** Да. CLI и MCP-сервер работают с любым агентом или вручную; только hooks
специфичны для Claude Code. См. [Подключение к агенту](#подключение-к-агенту).

**Может ли он удалить мою работу?** Удаляются только чистые, отправленные, слитые (или уже в основной
ветке) worktree, которые не правились 24 ч и на которые нет симлинков; всё это перепроверяется прямо
перед удалением, без `--force`. Для остального печатается команда для человека.

**Почему «ask», а не «deny», когда места нет?** Ёмкость — оценка, человеку может быть виднее.
`[hooks] on_full = "deny"` (и/или `on_overload`) делает проверку строгой.

**Hook говорит «0 мест», а машина простаивает.** Агенты, запущенные за последние
`launch_grace_minutes`, ещё считаются: их нагрузка пока не видна. Сырые цифры — `agent-bay capacity`.

**Откуда цифры на агента?** Это умолчания для типичного агента, который гоняет тесты и сборки
(1.5 ядра, 8 % памяти, 2 ГБ диска). Подстройте `[capacity]` под свою нагрузку; `capacity --json`
показывает число мест по каждому ресурсу отдельно.

**Инструменту нужно писать в `node_modules`.** В режиме install это собственный каталог рабочей копии.
В режиме link добавьте путь его кэша в `writable` базы, перенаправьте кэш переменной `*_CACHE_DIR` или
поставьте `readonly = false` для этой базы.

**Почему опись медленная?** Она запускает `git status` и `du` по каждому worktree, под `nice`. MCP
переиспользует скан моложе 15 минут, если не попросить свежий.

**Он делает `git fetch`?** Во время описи — нет. Устаревший `origin/<основная>` делает вердикт только
строже. `base sync` подтягивает свой ref сам.

**Он что-нибудь куда-нибудь отправляет?** Телеметрии нет. В сеть ходят только API провайдера MR/PR
(если настроен) и `git fetch` / установка пакетов во время `base sync`.

**Windows?** Не поддерживается. WSL считается Linux.

## Участие

Issues и pull request'ы приветствуются: см. [CONTRIBUTING.md](CONTRIBUTING.md) (правила, запуск тестов,
соглашения) и [CHANGELOG.md](CHANGELOG.md). Лицензия — [MIT](LICENSE).
