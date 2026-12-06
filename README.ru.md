# agent-ops

[![CI](https://github.com/LevDomasnih/agent-ops/actions/workflows/ci.yml/badge.svg)](https://github.com/LevDomasnih/agent-ops/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)
![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Linux-lightgrey.svg)
![Dependencies](https://img.shields.io/badge/core%20dependencies-none-brightgreen.svg)

**Много агентов на одной машине — без перегрева и без завалов из worktree.**

[English version](README.md)

agent-ops говорит агентам, сколько ещё их поместится на машину прямо сейчас, сам сообщает, когда
ресурсы освободились или кончились, и держит под контролем гору git worktree, которую агенты оставляют:

- **capacity** — свободные места по загрузке CPU, свободной памяти, свопу / давлению памяти и диску,
  плюс *кто* грузит машину: по репо, worktree и сессиям агентов.
- **worktrees** — опись всех worktree в корнях проектов, реестр «кто какой создал» и уборка, которая
  удаляет только те worktree, безопасность удаления которых доказана.
- **общая база** — одна всегда свежая база на репо с прогретым store пакетов; новая рабочая копия
  получает из него настоящий `node_modules` за секунды и без сети (копирование при записи / жёсткие
  ссылки), а не качает зависимости сама и не берёт у соседей. Для остального есть режим симлинков.

Работает как CLI, как **MCP-сервер** (инструменты для агента) и как **hooks Claude Code** (сигналы,
которые агент получает, не спрашивая). Ядро — только стандартная библиотека Python 3.9+.

## Как устроено

```mermaid
flowchart LR
    subgraph agents["Агенты"]
        A1["сессия Claude Code"]
        A2["сабагенты"]
        A3["другие MCP-клиенты"]
    end
    subgraph entry["Входы agent-ops"]
        H["hooks<br/>PreToolUse / UserPromptSubmit / PostToolUse"]
        M["MCP-сервер<br/>agent-ops mcp"]
        C["CLI<br/>agent-ops ..."]
    end
    subgraph core["ядро (только stdlib)"]
        CAP["capacity<br/>load, RAM, своп, PSI, диск,<br/>кто грузит"]
        WT["worktrees<br/>опись, реестр, безопасная уборка"]
        BASE["общие базы<br/>sync, офлайн-установка или ссылки,<br/>только чтение, целостность"]
        PRV["провайдеры MR/PR<br/>gitlab, github"]
    end
    A1 -- "события hooks" --> H
    A1 & A2 & A3 -- "вызовы инструментов" --> M
    A1 -- "навык / shell" --> C
    H --> CAP
    H --> BASE
    M --> CAP & WT & BASE
    C --> CAP & WT & BASE
    WT --> PRV
```

## Быстрый старт

```bash
pipx install "git+https://github.com/LevDomasnih/agent-ops.git"   # или: uv tool install ...
agent-ops capacity                       # сколько ещё агентов поместится и кто грузит машину
agent-ops install-hooks --print          # блок hooks для ~/.claude/settings.json
```

Затем укажите `worktrees.roots` в `~/.config/agent-ops/config.toml` (см.
[`config.example.toml`](config.example.toml)) и попробуйте `agent-ops worktrees cleanup` (сухой прогон).

Без установки: склонируйте репо и запускайте `scripts/agent-ops ...`; `./install.sh` заодно ставит
навык Claude Code в `~/.claude/skills/agent-ops`. Вывод по-русски: `[general] lang = "ru"`.

### Пример: `agent-ops capacity`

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

### Пример: `agent-ops worktrees inventory --table`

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

```mermaid
sequenceDiagram
    participant Agent as агент Claude Code
    participant CC as Claude Code
    participant AO as agent-ops hook PreToolUse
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
agent-ops install-hooks --print                    # напечатать блок и вставить самому
agent-ops install-hooks --apply --scope user       # влить в ~/.claude/settings.json (сначала бэкап)
agent-ops install-hooks --apply --scope project    # .claude/settings.json текущего репо
agent-ops install-hooks --remove --scope user      # убрать
```

`--apply` сохраняет все прочие настройки и hooks, заменяет только прежние записи agent-ops, проверяет
результат (`jq`, если есть) и сначала пишет `settings.json.bak-<время>`. Блок — как в
[английском README](README.md#signals-to-the-agent-claude-code-hooks); `install-hooks` подставляет
абсолютный путь к найденному `agent-ops`.

## MCP-сервер

```bash
pipx install "agent-ops[mcp] @ git+https://github.com/LevDomasnih/agent-ops.git"   # Python 3.10+
claude mcp add agent-ops -- agent-ops mcp                                         # Claude Code
```

Или в `.mcp.json` / конфиге любого MCP-клиента:

```json
{ "mcpServers": { "agent-ops": { "command": "agent-ops", "args": ["mcp"] } } }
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

Ресурс `agent-ops://capacity` (JSON) и подсказки `before_launching_agents`, `clean_up_worktrees`.
В инструкциях сервера описано, когда что вызывать. Необязательная зависимость — официальный SDK
[`mcp`](https://pypi.org/project/mcp/) (работают 1.x и 2.x).

## Worktree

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
копии получают из него зависимости командой `agent-ops base link <worktree>` в одном из двух режимов.

### Режим install (по умолчанию для pnpm)

База держит прогретый store пакетов (`store_dir`, по умолчанию `~/.cache/agent-ops/stores/<имя>`);
`base link` делает офлайн-установку из него **внутри рабочей копии** и затем запускает там
`link_prepare` (для Nuxt — `nuxi prepare`). `node_modules` и `.nuxt` — настоящие каталоги внутри
проекта: `server.fs.allow` у Vite, vitest, eslint и lint-staged разрешают пути как обычно, а записать в
базу из рабочей копии нечем.

```mermaid
flowchart LR
    subgraph sync["base sync (в спокойный момент, под nice)"]
        R["origin/main"] --> B["worktree базы"]
        B -- "prepare: pnpm install<br/>store-dir = store базы" --> S[("store базы<br/>~/.cache/agent-ops/stores/имя")]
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
# mode = "install"; store_dir = "~/.cache/agent-ops/stores/web"; allow_online = false   (умолчания)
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
| `agent-ops capacity [--json] [--top N] [--no-procs]` | свободные места и потребители; код 1 при 0 |
| `agent-ops worktrees inventory [--table] [--json] [--no-cache]` | все worktree, классы, размеры |
| `agent-ops worktrees register <путь> --task T --by КТО` | запись в реестр |
| `agent-ops worktrees cleanup [--apply]` | сухой прогон / удалить безопасные |
| `agent-ops base status [--json]` / `sync <имя> [--force]` / `link <wt> [--allow-online]` / `unlink <wt>` | общие базы |
| `agent-ops hook <Event>` | обработчик hooks Claude Code (JSON в stdin) |
| `agent-ops install-hooks --print \| --apply \| --remove [--scope user\|project\|local]` | settings.json |
| `agent-ops mcp` | MCP-сервер на stdio |
| `agent-ops config show` / `config migrate [--apply]` | итоговые настройки / перевод старого конфига |

## Настройки

Приоритет: умолчания < `~/.config/agent-ops/config.toml` (или `$AGENT_OPS_CONFIG`) < переменные
окружения `AGENT_OPS_<СЕКЦИЯ>_<КЛЮЧ>` (списки через `:` или `,`), плюс `AGENT_OPS_LANG`. Все ключи
описаны в [`config.example.toml`](config.example.toml).

Конфиг от agent-ops 0.1 продолжает работать как есть (и выводит по-русски, как раньше).
`agent-ops config migrate` показывает перевод в текущий формат (`[gitlab]` → `[providers.gitlab]`,
`commands` → `prepare`), а `--apply` записывает его, предварительно проверив, что итоговые настройки
не меняются, и оставляет `config.toml.bak-<время>`.

## Вопросы

**Работает без Claude Code?** Да. CLI и MCP-сервер работают с любым агентом или вручную; только hooks
специфичны для Claude Code.

**Может ли он удалить мою работу?** Удаляются только чистые, отправленные, слитые (или уже в основной
ветке) worktree, которые не правились 24 ч и на которые нет симлинков; всё это перепроверяется прямо
перед удалением, без `--force`. Для остального печатается команда для человека.

**Почему «ask», а не «deny», когда места нет?** Ёмкость — оценка, человеку может быть виднее.
`[hooks] on_full = "deny"` (и/или `on_overload`) делает проверку строгой.

**Hook говорит «0 мест», а машина простаивает.** Агенты, запущенные за последние
`launch_grace_minutes`, ещё считаются: их нагрузка пока не видна. Сырые цифры — `agent-ops capacity`.

**Инструменту нужно писать в `node_modules`.** В режиме install это собственный каталог рабочей копии.
В режиме link добавьте путь его кэша в `writable` базы, перенаправьте кэш переменной `*_CACHE_DIR` или
поставьте `readonly = false` для этой базы.

**Почему опись медленная?** Она запускает `git status` и `du` по каждому worktree, под `nice`. MCP
переиспользует скан моложе 15 минут, если не попросить свежий.

**Он делает `git fetch`?** Во время описи — нет. Устаревший `origin/<основная>` делает вердикт только
строже. `base sync` подтягивает свой ref сам.

**Windows?** Не поддерживается. WSL считается Linux.

## Участие

См. [CONTRIBUTING.md](CONTRIBUTING.md) и [CHANGELOG.md](CHANGELOG.md). Лицензия — [MIT](LICENSE).
