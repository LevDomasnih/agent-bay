---
name: agent-ops
description: Ёмкость машины под параллельных агентов и гигиена git worktree в корнях проектов (capacity, worktree inventory/cleanup). Вызывать перед запуском агентов («сколько агентов можно», «можно ещё агента?», "how many agents can I run"), когда «ноут тормозит» / «кто грузит мак», когда просят «почисти worktree», «сколько места занимают worktree», «где что лежит», «какой worktree чей», и при брифе агента (регистрация worktree и лёгкий режим из agent-rules.md).
---

# agent-ops

Все команды — через обёртку (сама ставит `nice -n 10`). Настройки — `~/.config/agent-ops/config.toml`
(корни поиска, GitLab, пороги ёмкости, кто решает); без файла работают умолчания.

```bash
A=~/.claude/skills/agent-ops/scripts/agent-ops
$A capacity                      # «можно +N агентов (упор: …)» + топ-8 процессов по CPU/RSS и чьи они
$A worktrees inventory           # сводка, классы, топ-10 по размеру; JSON в ~/.claude/agent-ops/inventory.json
$A worktrees inventory --table   # плюс строка на каждый worktree; --json — весь JSON в stdout
$A worktrees register <путь> --task <задача> --by <сессия|агент>
$A worktrees cleanup             # СУХОЙ прогон: что удалит, сколько ГБ, список «на решение»
$A worktrees cleanup --apply     # только по явному «да» владельца или координатора
$A base status                   # общие базы репо (node_modules/.nuxt для всех рабочих копий)
$A base sync <имя>               # обновить базу; install/prepare — только если сменился lockfile/конфиг
$A base link <worktree>          # симлинки из базы в рабочую копию; base unlink — снять
```

## Когда что

- **Перед запуском агентов** — `capacity`. Код выхода 1 = не запускать. Упор «своп» = система уже
  тормозит, сначала разгрузить. Блок «чьё грузит» показывает репо/worktree (по cwd и командной
  строке процесса) или `[claude-code pid N]` для сессий без проектного cwd.
- **«Ноут тормозит»** — `capacity`, потом смотреть, какой worktree/агент наверху; тяжёлые
  сборки и полные тесты гасить (см. agent-rules.md).
- **«Почисти worktree»** — `cleanup` (сухой), показать человеку сводку и список «на решение».
  `--apply` запускать только после его «да».
- **Бриф агента** — вставить `agent-rules.md` целиком; агент регистрирует свой worktree и берёт
  зависимости через `base link`.
- **Базы** — `[bases.<имя>]` в конфиге; `base sync` в спокойный момент (`capacity` > 0), он под nice
  и с блокировкой. База всегда защищена от `cleanup` (класс `base`).

## Что считается безопасным для удаления (`cleanup --apply`)

Все условия сразу: linked worktree (не основной клон); чистый (`git status --porcelain` без
node_modules/.nuxt); нет игнорируемых файлов вне `safe_ignored` (.env, .vault-pass, *.tfstate… —
`git worktree remove` удалил бы их молча; в выводе только имена); не detached; нет коммитов вне remote (`HEAD --not --remotes`, либо HEAD
совпадает с sha MR); MR merged/closed или HEAD уже в основной ветке origin; никто не работал в нём 24 ч
(mtime .git, HEAD, index и отслеживаемых файлов);
не открыт никаким процессом (cwd); не locked; ни один другой worktree или клон не ссылается на него
или внутрь него симлинком (node_modules, .nuxt, .output — любой); не в `worktrees.protect`.
Без GitLab в конфиге MR не проверяется — годится только HEAD в основной ветке.
Перед каждым удалением всё перепроверяется (MR — без кэша). Удаление — `git worktree remove`
без `--force`, потом `git worktree prune`. Локальные ветки не трогаются.

Остальное — «на решение» с готовой командой (агент её не выполняет): грязные, с игнорируемыми
файлами, открытый MR,
неотправленные коммиты, detached, ветка без MR, донор симлинков, locked, битые и не-git
каталоги `*-wt-*`. `--force` делает только человек руками.

## Реестр

`~/.claude/agent-ops/worktrees.jsonl` — строка на worktree: путь, репо, ветка, задача, кто, создан.
Inventory сверяет с диском: «без записи», «удалены с диска», «забытые» (уже можно убрать или
не менялись > 3 суток без открытого MR).

## Заметки

- MR берутся из GitLab API (`[gitlab]` в конфиге), токен из `GITLAB_TOKEN` или macOS Keychain —
  только в памяти, не печатать. Кэш MR 15 мин: `~/.claude/agent-ops/mr-cache.json`.
- Inventory тяжёлый: минуты на git status + du по сотням worktree (до 3–4 ядер под nice) и
  запросы к GitLab без кэша. При `capacity` = +0 не запускать без нужды; повтор в течение 15 мин быстрее.
- Worktree вне корней и /tmp (например, в ~/Documents) не открываются: macOS вешает git там на
  диалоге доступа. Они идут в класс `external` «на решение».
- Inventory без `git fetch`: origin/<основная ветка> может быть старой — это делает оценку строже, не мягче.
- Размер — `du -sk` без перехода по симлинкам; настоящий node_modules внутри worktree считается.
- Расписания (cron/launchd) нет намеренно. Если понадобится: LaunchAgent с `StartInterval` 3600
  на `worktrees inventory` (только отчёт); `cleanup --apply` по расписанию не ставить.
