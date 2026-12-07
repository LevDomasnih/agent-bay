"""Output messages in English (default) and Russian: [general] lang = "en" | "ru"."""
from agent_bay import config

EN = {
    "unit.gb": "GB", "unit.mb": "MB", "unit.h": "h",
    # capacity
    "limiter.cpu": "CPU", "limiter.memory": "memory", "limiter.disk": "disk", "limiter.swap": "swap",
    "limiter.memory_pressure": "memory pressure",
    "cap.verdict": "room for +{n} agents (limit: {lim})",
    "cap.metrics": "cpu: load {l1}/{l5} (1m/5m) on {cpus} cores -> {cpu} | memory: {free}% free of {total} GB -> {mem}"
                   " | swap: {swap} MB | disk: {disk} GB free -> {dslots}",
    "cap.psi": " | memory PSI some avg10: {v}%",
    "cap.counts": "worktree dirs: {wt} | node processes: {node}",
    "cap.top_cpu": "top {n} by CPU:", "cap.top_mem": "top {n} by memory (RSS):",
    "cap.owners": "who is using it (totals per owner, top {n} by CPU, then by memory):", "cap.procs": "procs",
    # inventory
    "class.removable": "safe to remove", "class.recent": "touched < {hours} h ago, wait",
    "class.busy": "open in a process, wait", "class.dirty": "uncommitted changes",
    "class.ignored_files": "ignored files (.env etc.)", "class.open_mr": "open MR/PR",
    "class.unpushed": "unpushed commits", "class.detached": "detached, no MR/PR",
    "class.no_mr": "branch without MR/PR, not in default", "class.link_donor": "symlink donor for others",
    "class.protected": "protected (worktrees.protect)", "class.base": "shared base (agent-bay base)",
    "class.locked": "locked", "class.broken": ".git points nowhere", "class.nongit": "not git (*{marker}* dir)",
    "class.prunable": "directory gone (prune)", "class.mr_unknown": "MR/PR state unknown (API error)",
    "class.external": "outside roots and /tmp (not inspected)", "class.main": "main clone",
    "inv.no_roots": "missing search roots: {roots} (worktrees.roots in {path})",
    "inv.found": "found {mains} main clones, {rows} rows; collecting git status/du...",
    "inv.git_done": "git/du done in {s} s", "inv.asking": "; asking the MR/PR provider...",
    "inv.summary": "worktrees (linked): {linked}, {gb} GB | *{marker}* dirs: {dirs} | main clones: {mains} ({mgb} GB)"
                   " | not git/broken: {strays}",
    "inv.registry": "registry: {records} records, {unreg} unregistered, {deleted} deleted from disk,"
                    " {forgotten} forgotten",
    "inv.top": "top {n} by size (without main clones):",
    "inv.no_provider": "no MR/PR provider configured: only worktrees whose HEAD is in the default branch"
                       " count as removable",
    "inv.json": "JSON: {path}  ({s} s)",
    "note.head_is_mr": "HEAD equals the MR/PR head (remote branch deleted after merge)",
    "register.pattern": "warning: task {task!r} does not match the pattern {pattern}",
    "register.ok": "registered: {path}  {repo}  {branch}  {task}  {by}",
    "err.no_dir": "no such directory: {path}", "err.not_git": "not a git work tree: {path}",
    # manual commands (printed, never run)
    "cmd.dirty": "git -C {p} status --short   # inspect; to discard the changes:"
                 " git -C {m} worktree remove --force {p}",
    "cmd.ignored_unknown": "git -C {p} status --ignored --short   # git status failed",
    "cmd.and_more": " and {n} more",
    "cmd.ignored": "# ignored: {names} - worktree remove would delete them silently; move what you need, then:"
                   " git -C {m} worktree remove {p}",
    "cmd.open_mr": "# {ref} is open {url}; after the merge: git -C {m} worktree remove {p}",
    "cmd.unpushed": "git -C {p} log --oneline -5 HEAD --not --remotes   # push: git -C {p} push -u origin HEAD;"
                    " or remove (commits stay in the local branch): git -C {m} worktree remove {p}",
    "cmd.detached_in": "the commit is already in the default branch",
    "cmd.detached_out": "the commit is not in the default branch",
    "cmd.detached": "git -C {p} log --oneline -3   # {note}; remove: git -C {m} worktree remove {p}",
    "cmd.no_mr": "# branch {branch} has no MR/PR; remove (the branch stays local): git -C {m} worktree remove {p}",
    "cmd.link_donor": "# {n} worktree(s) symlink into it ({deps}); after moving them: git -C {m} worktree remove {p}",
    "cmd.broken": "ls -la {p}   # check; move to the trash: trash {p}",
    "cmd.mr_unknown": "# rerun inventory --no-cache",
    "cmd.external": "# not inspected (outside the probed paths, e.g. a macOS-protected folder); check by hand:"
                    " git -C {p} status --short; remove: git -C {m} worktree remove {p}",
    # cleanup
    "decider.default": "the owner",
    "clean.apply": "REMOVING", "clean.dry": "DRY RUN",
    "clean.head": "{mode}: remove {n} worktrees, frees ~{gb} GB; registry entries without a directory (prune):"
                  " {prunable}",
    "clean.in_default": "in default",
    "clean.wait": "wait ({n}): touched less than {hours} h ago or open in a process",
    "clean.protected": "protected by worktrees.protect ({n}): ",
    "clean.decide": "for {who} to decide ({n}); commands were not run:",
    "clean.more": "... {n} more (full list: {path}, field command)",
    "clean.dry_tail": "dry run: nothing removed. Remove the safe ones: agent-bay worktrees cleanup --apply",
    "clean.done": "removed {removed}, freed ~{gb} GB, skipped {skipped}; pruned in {repos} repos."
                  " Local branches untouched.",
    "re.gone": "directory already gone", "re.protected": "in worktrees.protect",
    "re.donor": "symlinked from: {deps}", "re.dirty": "became dirty", "re.ignored": "ignored files: {names}",
    "re.unpushed": "unpushed commits: {n}", "re.unpushed_unknown": "could not check unpushed commits",
    "re.mr": "MR/PR {state}", "re.recent": "changed less than {hours} h ago", "re.busy": "open in a process",
    "apply.skip": "skip    {path}: {why}", "apply.removed": "removed {path}",
    "apply.git_refused": "git worktree remove refused",
    "apply.refused": "refused {path}: git worktree remove exited {rc}",
    # bases
    "base.unknown": "no base {name!r} in [bases.*] of {path} (known: {known})", "base.none_known": "none",
    "base.bad_repo": "bases.{name}.repo is not a main git clone: {repo}",
    "base.locked": "a sync of base {name!r} is already running (lock {lock})",
    "base.fetch_failed": "git fetch {remote} {branch} in {repo} failed",
    "base.no_ref": "no {ref} in {repo}", "base.add_failed": "git worktree add {dir} failed",
    "base.created": "created base {dir}",
    "base.foreign": "{dir} exists but is not a worktree of {repo}; leaving it alone",
    "base.checkout_failed": "checkout {sha} in {dir} failed", "base.submodules_failed": "git submodule update failed",
    "base.why_first": "no previous successful run", "base.why_missing": "missing {names}",
    "base.why_changed": "lockfile/config changed",
    "base.preparing": "preparing the base ({why}): {n} commands under nice",
    "base.env_unexpanded": "warning: a variable in bases.{name}.env did not expand for {key}",
    "base.cmd_failed": "command failed (exit {rc}): {cmd}; log {log}",
    "base.synced": "base {name}: {dir} at {ref} {sha}; {what}; {s} s",
    "base.prepared": "prepare done", "base.not_needed": "prepare not needed (same hash)",
    "base.missing_links": "warning: the base has no {names}; base link will not create them",
    "base.no_base_for": "no base for {wt}: add [bases.<name>] with repo = its main clone, or pass --base",
    "base.not_self": "refusing to link the base or the main clone itself",
    "base.link_missing": "  {x} missing in the base; first: agent-bay base sync {name}",
    "base.link_ok": "  {x}: already from the base", "base.link_replaced": "  {x}: was a symlink to {old}, replaced",
    "base.link_real": "  {x}: a real directory/file in the working copy, not touching it; move it away and retry"
                      " (e.g. mv {dst} {dst}.old)",
    "base.link_not_ignored": "  warning: {x} is not in .gitignore; the worktree will look dirty",
    "base.unlinked": "  removed {x}", "base.unlinked_total": "symlinks into bases removed: {n}",
    "base.unlinked_none": " (other links are left alone)",
    "base.none": "no bases: add [bases.<name>] to {path}", "base.not_ready": "NOT ready",
    "base.readonly": "made read-only: {names} (writable exceptions: bases.<name>.writable)",
    "base.readonly_failed": "warning: could not make every linked dir read-only (chmod failed)",
    "base.foreign_link": "  warning: {link} -> {target} leads into another worktree ({root}); it may vanish or get"
                         " written to through the link. Replace it with base link or remove it",
    "base.tampered": "base {name} changed after sync ({n} paths: {paths}); restore: agent-bay base sync {name} --force",
    "base.locked_yes": "read-only", "base.locked_no": "writable",
    "base.install_unsupported": "install mode is not supported for package manager {pm!r} (bases.{name}): set"
                                " bases.{name}.install_command or mode = \"link\"",
    "base.store_not_ready": "the store of base {name} is not filled yet ({store}): first agent-bay base sync {name}"
                            " (in a quiet moment, capacity > 0)",
    "base.install_unlinked": "  {x}: removed the old symlink into the base (link mode)",
    "base.installing": "offline install from the store of base {name} ({store}); full output: {log}",
    "base.step_done": "  done in {s} s",
    "base.offline_miss": "the store of base {name} lacks packages from this lockfile, nothing was fetched from the"
                         " network. Lockfile as in the base's ref: agent-bay base sync {name}, then retry. New"
                         " dependencies in this branch: base link --allow-online (or bases.{name}.allow_online = true)",
    "base.install_missing": "warning: after the install the working copy still has no {names}",
    "base.installed": "dependencies installed in {wt} in {s} s (real dirs, the base is not linked)",
    "base.unlink_install": "base {name} works in install mode: node_modules and the rest are real dirs of this"
                           " working copy; nothing to unlink, they go away together with the worktree",
    "base.mode": "mode {mode}",
    "hook.sig.tampered": "agent-bay: shared base changed after its sync: {items}. Working copies linked to it may see"
                         " foreign files; nothing should write through base symlinks. Restore: agent-bay base sync"
                         " <name> --force.",
    "base.status_line": "{name}: {dir}  HEAD {head}  {ref} {tip}  sync {synced}  prepared {prepared}  {ok}"
                        "  links: {links}",
    # hooks
    "hook.m.load": "load {l1} on {cpus} cores", "hook.m.mem": "free RAM {free}%", "hook.m.swap": "swap {gb} GB",
    "hook.m.disk": "free disk {gb} GB", "hook.m.psi": "memory pressure {v}%",
    "hook.owner": "{owner} ({cpu}% CPU, {gb} GB)",
    "hook.pre.ok": "agent-bay: capacity check passed; after this launch about {left} more agent(s) fit (limit: {lim}).",
    "hook.pre.full": "agent-bay: no free capacity for another agent.",
    "hook.pre.overloaded": "agent-bay: the machine is already overloaded.",
    "hook.pre.detail": "Limit: {lim} ({metrics}).",
    "hook.pre.reserved": "Agents started in the last {min} min that may not show in the load yet: {n}.",
    "hook.pre.top": "Biggest consumers: {who}.",
    "hook.pre.advice": "Options: wait for running agents to finish, stop one of the consumers above, or run the task"
                       " in this session. Details: agent-bay capacity.",
    "hook.sig.start": "agent-bay: room for {n} more agent(s) right now (limit: {lim}).",
    "hook.sig.freed": "agent-bay: resources freed up; room for {n} more agent(s) now (limit: {lim}).",
    "hook.sig.full": "agent-bay: the machine is at capacity, 0 free agent slots (limit: {lim}; {metrics}). New agents"
                     " should wait until it frees up.",
    "hook.sig.overloaded": "agent-bay: the machine is overloaded (limit: {lim}; {metrics}).",
    "hook.sig.overloaded_advice": "Starting new agents now makes everything slower; finishing or stopping some work"
                                  " helps.",
    "hooks.bad_json": "{path} is not valid JSON ({err}); not touching it",
    "hooks.jq_failed": "jq rejected the merged settings ({path}); nothing written",
    "hooks.unchanged": "{path}: already up to date",
    "hooks.applied": "{path}: agent-bay hooks merged", "hooks.removed": "{path}: agent-bay hooks removed",
    "hooks.backup": "; backup {path}",
    "hooks.print_tail": "Merge the \"hooks\" block above into {user} (or .claude/settings.json of a project),"
                        " or run: agent-bay install-hooks --apply --scope user",
    # mcp
    "cli.deprecated_alias": "agent-bay: `agent-ops` is the old name of `agent-bay`; it keeps working for now,"
                            " switch to `agent-bay`",
    "mcp.missing": "the MCP server needs the optional dependency: pip install 'agent-bay[mcp]' (Python 3.10+)",
    "mcp.need_confirm": "apply=true removes worktrees: show the dry run to the human and pass confirm=true"
                        " only after they agreed",
    # config
    "cfg.no_file": "no config file at {path}; built-in defaults are used",
    "cfg.current": "{path} is already in the current format",
    "cfg.migrated": "migrated {path}; backup {backup}",
    "cfg.dry": "dry run: {path} not changed. Write it: agent-bay config migrate --apply",
}

RU = {
    "unit.gb": "ГБ", "unit.mb": "МБ", "unit.h": "ч",
    "limiter.cpu": "CPU", "limiter.memory": "память", "limiter.disk": "диск", "limiter.swap": "своп",
    "limiter.memory_pressure": "давление памяти",
    "cap.verdict": "можно +{n} агентов (упор: {lim})",
    "cap.metrics": "cpu: load {l1}/{l5} (1м/5м) на {cpus} ядер → {cpu} | память: свободно {free}% из {total} ГБ → {mem}"
                   " | своп: {swap} МБ | диск: {disk} ГБ свободно → {dslots}",
    "cap.psi": " | PSI памяти some avg10: {v}%",
    "cap.counts": "worktree: {wt} | процессов node: {node}",
    "cap.top_cpu": "топ-{n} по CPU:", "cap.top_mem": "топ-{n} по памяти (RSS):",
    "cap.owners": "чьё грузит (сумма по владельцу, топ-{n} по CPU, затем по памяти):", "cap.procs": "проц.",
    "class.removable": "можно убрать", "class.recent": "моложе {hours} ч — подождать",
    "class.busy": "открыт процессом — подождать", "class.dirty": "грязные",
    "class.ignored_files": "игнорируемые файлы (.env и т. п.)", "class.open_mr": "открытый MR/PR",
    "class.unpushed": "неотправленные коммиты", "class.detached": "detached без MR/PR",
    "class.no_mr": "ветка без MR/PR, не в основной ветке", "class.link_donor": "донор симлинков для других",
    "class.protected": "защищён (worktrees.protect)", "class.base": "общая база (agent-bay base)",
    "class.locked": "locked", "class.broken": ".git ведёт в никуда", "class.nongit": "не git (каталог *{marker}*)",
    "class.prunable": "каталога нет (prune)", "class.mr_unknown": "MR/PR не узнали (ошибка API)",
    "class.external": "вне корней поиска и /tmp (не проверялся)", "class.main": "основной клон",
    "inv.no_roots": "нет корней поиска: {roots} (worktrees.roots в {path})",
    "inv.found": "найдено: основных клонов {mains}, строк {rows}; собираю git status/du…",
    "inv.git_done": "git/du готово за {s} с", "inv.asking": "; спрашиваю провайдера MR/PR…",
    "inv.summary": "worktree (linked): {linked}, {gb} ГБ | каталогов *{marker}*: {dirs} | основных клонов: {mains}"
                   " ({mgb} ГБ) | не git/битых: {strays}",
    "inv.registry": "реестр: записей {records}, без записи {unreg}, удалены с диска {deleted}, забытые {forgotten}",
    "inv.top": "топ-{n} по размеру (без основных клонов):",
    "inv.no_provider": "провайдер MR/PR не настроен: «можно убрать» только если HEAD в основной ветке",
    "inv.json": "JSON: {path}  (за {s} с)",
    "note.head_is_mr": "HEAD совпадает с MR/PR (ветку на сервере удалили после слияния)",
    "register.pattern": "предупреждение: задача «{task}» не подходит под шаблон {pattern}",
    "register.ok": "записано: {path}  {repo}  {branch}  {task}  {by}",
    "err.no_dir": "нет каталога: {path}", "err.not_git": "не git: {path}",
    "cmd.dirty": "git -C {p} status --short   # посмотреть; выбросить правки: git -C {m} worktree remove --force {p}",
    "cmd.ignored_unknown": "git -C {p} status --ignored --short   # git status не прочитался",
    "cmd.and_more": " и ещё {n}",
    "cmd.ignored": "# игнорируемые: {names} — worktree remove удалит их молча; перенести нужное, затем:"
                   " git -C {m} worktree remove {p}",
    "cmd.open_mr": "# {ref} открыт {url}; после слияния: git -C {m} worktree remove {p}",
    "cmd.unpushed": "git -C {p} log --oneline -5 HEAD --not --remotes   # отправить: git -C {p} push -u origin HEAD;"
                    " или убрать (коммиты останутся в локальной ветке): git -C {m} worktree remove {p}",
    "cmd.detached_in": "коммит уже в основной ветке", "cmd.detached_out": "коммита нет в основной ветке",
    "cmd.detached": "git -C {p} log --oneline -3   # {note}; убрать: git -C {m} worktree remove {p}",
    "cmd.no_mr": "# ветка {branch} без MR/PR; убрать (ветка останется локально): git -C {m} worktree remove {p}",
    "cmd.link_donor": "# на него ссылаются симлинками {n} worktree ({deps}); после переноса:"
                      " git -C {m} worktree remove {p}",
    "cmd.broken": "ls -la {p}   # проверить; в корзину: trash {p}",
    "cmd.mr_unknown": "# повторить inventory --no-cache",
    "cmd.external": "# не проверялся (вне проверяемых путей, например защищённая папка macOS); руками:"
                    " git -C {p} status --short; убрать: git -C {m} worktree remove {p}",
    "decider.default": "владельца",
    "clean.apply": "УДАЛЕНИЕ", "clean.dry": "СУХОЙ ПРОГОН",
    "clean.head": "{mode}: убрать {n} worktree, освободится ~{gb} ГБ; записей без каталога (prune): {prunable}",
    "clean.in_default": "в осн. ветке",
    "clean.wait": "подождать ({n}): моложе {hours} ч или открыт процессом",
    "clean.protected": "защищены worktrees.protect ({n}): ",
    "clean.decide": "на решение {who} ({n}), команды не выполнялись:",
    "clean.more": "… ещё {n} (полный список: {path}, поле command)",
    "clean.dry_tail": "сухой прогон: ничего не удалено. Удалить безопасные: agent-bay worktrees cleanup --apply",
    "clean.done": "удалено {removed}, освобождено ~{gb} ГБ, пропущено {skipped}; prune в {repos} репо."
                  " Локальные ветки не тронуты.",
    "re.gone": "каталога уже нет", "re.protected": "в worktrees.protect",
    "re.donor": "на него ссылаются симлинками: {deps}", "re.dirty": "стал грязным",
    "re.ignored": "игнорируемые файлы: {names}", "re.unpushed": "неотправленных коммитов: {n}",
    "re.unpushed_unknown": "не удалось проверить неотправленные коммиты", "re.mr": "MR/PR {state}",
    "re.recent": "менялся меньше {hours} ч назад", "re.busy": "открыт процессом",
    "apply.skip": "пропуск {path}: {why}", "apply.removed": "удалён  {path}",
    "apply.git_refused": "git worktree remove отказал",
    "apply.refused": "отказ  {path}: git worktree remove вернул {rc}",
    "base.unknown": "нет базы «{name}» в [bases.*] {path} (есть: {known})", "base.none_known": "нет ни одной",
    "base.bad_repo": "bases.{name}.repo — не основной клон git: {repo}",
    "base.locked": "sync базы «{name}» уже идёт (блокировка {lock})",
    "base.fetch_failed": "git fetch {remote} {branch} в {repo} не удался",
    "base.no_ref": "нет {ref} в {repo}", "base.add_failed": "git worktree add {dir} не удался",
    "base.created": "создана база {dir}",
    "base.foreign": "{dir} существует, но это не worktree {repo}; не трогаю",
    "base.checkout_failed": "checkout {sha} в {dir} не удался",
    "base.submodules_failed": "git submodule update не удался",
    "base.why_first": "нет прошлого успешного запуска", "base.why_missing": "нет {names}",
    "base.why_changed": "поменялись lockfile/конфиг",
    "base.preparing": "подготовка базы ({why}): {n} команд под nice",
    "base.env_unexpanded": "внимание: в bases.{name}.env не раскрылась переменная для {key}",
    "base.cmd_failed": "команда упала (код {rc}): {cmd}; лог {log}",
    "base.synced": "база {name}: {dir} на {ref} {sha}; {what}; за {s} с",
    "base.prepared": "подготовка выполнена", "base.not_needed": "подготовка не нужна (хэш тот же)",
    "base.missing_links": "внимание: в базе нет {names} — base link их не поставит",
    "base.no_base_for": "для {wt} нет базы: добавь [bases.<имя>] с repo = основной клон или укажи --base",
    "base.not_self": "базу и основной клон не линкую",
    "base.link_missing": "  нет {x} в базе — сначала: agent-bay base sync {name}",
    "base.link_ok": "  {x}: уже из базы", "base.link_replaced": "  {x}: был симлинк на {old}, заменён",
    "base.link_real": "  {x}: в рабочей копии настоящий каталог/файл — не трогаю; убери сам и повтори"
                      " (например: mv {dst} {dst}.old)",
    "base.link_not_ignored": "  внимание: {x} не в .gitignore — worktree будет выглядеть грязным",
    "base.unlinked": "  снят {x}", "base.unlinked_total": "снято симлинков на базы: {n}",
    "base.unlinked_none": " (других не трогаю)",
    "base.none": "баз нет: добавь [bases.<имя>] в {path}", "base.not_ready": "НЕ готова",
    "base.readonly": "только чтение: {names} (исключения — bases.<имя>.writable)",
    "base.readonly_failed": "внимание: не все связанные каталоги удалось сделать только для чтения (chmod)",
    "base.foreign_link": "  внимание: {link} -> {target} ведёт в чужой worktree ({root}); он может пропасть, а через"
                         " ссылку в него могут писать. Замени на base link или убери",
    "base.tampered": "база {name} изменена после sync ({n} путей: {paths}); восстановить:"
                     " agent-bay base sync {name} --force",
    "base.locked_yes": "только чтение", "base.locked_no": "запись разрешена",
    "base.install_unsupported": "режим install не поддерживается для менеджера пакетов {pm!r} (bases.{name}):"
                                " задай bases.{name}.install_command или mode = \"link\"",
    "base.store_not_ready": "store базы {name} ещё не наполнен ({store}): сначала agent-bay base sync {name}"
                            " (в спокойный момент, capacity > 0)",
    "base.install_unlinked": "  {x}: снят старый симлинк на базу (режим link)",
    "base.installing": "установка офлайн из store базы {name} ({store}); полный вывод: {log}",
    "base.step_done": "  готово за {s} с",
    "base.offline_miss": "в store базы {name} нет пакетов из этого lockfile, из сети ничего не качалось. Lockfile как"
                         " в ref базы: agent-bay base sync {name} и повтори. В ветке новые зависимости:"
                         " base link --allow-online (или bases.{name}.allow_online = true)",
    "base.install_missing": "внимание: после установки в рабочей копии всё ещё нет {names}",
    "base.installed": "зависимости установлены в {wt} за {s} с (настоящие каталоги, база не подключена ссылками)",
    "base.unlink_install": "база {name} в режиме install: node_modules и прочее — настоящие каталоги этой рабочей"
                           " копии; снимать нечего, они уйдут вместе с worktree",
    "base.mode": "режим {mode}",
    "hook.sig.tampered": "agent-bay: общая база изменена после sync: {items}. Подключённые к ней рабочие копии могут"
                         " видеть чужие файлы; через симлинки базы ничего писать нельзя. Восстановить:"
                         " agent-bay base sync <имя> --force.",
    "base.status_line": "{name}: {dir}  HEAD {head}  {ref} {tip}  sync {synced}  подготовка {prepared}  {ok}"
                        "  ссылки: {links}",
    "hook.m.load": "load {l1} на {cpus} ядер", "hook.m.mem": "свободно RAM {free}%", "hook.m.swap": "своп {gb} ГБ",
    "hook.m.disk": "свободно на диске {gb} ГБ", "hook.m.psi": "давление памяти {v}%",
    "hook.owner": "{owner} ({cpu}% CPU, {gb} ГБ)",
    "hook.pre.ok": "agent-bay: ёмкость есть; после этого запуска останется примерно {left} (упор: {lim}).",
    "hook.pre.full": "agent-bay: места под ещё одного агента нет.",
    "hook.pre.overloaded": "agent-bay: машина уже перегружена.",
    "hook.pre.detail": "Упор: {lim} ({metrics}).",
    "hook.pre.reserved": "Агентов запущено за последние {min} мин, их нагрузка может быть ещё не видна: {n}.",
    "hook.pre.top": "Больше всех грузят: {who}.",
    "hook.pre.advice": "Варианты: дождаться завершения агентов, остановить кого-то из списка выше или сделать задачу"
                       " в этой сессии. Подробно: agent-bay capacity.",
    "hook.sig.start": "agent-bay: сейчас можно запустить ещё агентов: {n} (упор: {lim}).",
    "hook.sig.freed": "agent-bay: ресурсы освободились, можно запустить ещё агентов: {n} (упор: {lim}).",
    "hook.sig.full": "agent-bay: машина заполнена, свободных мест под агентов 0 (упор: {lim}; {metrics})."
                     " Новые агенты подождут, пока освободится.",
    "hook.sig.overloaded": "agent-bay: нагрузка высокая (упор: {lim}; {metrics}).",
    "hook.sig.overloaded_advice": "Новые агенты сейчас замедлят всё; поможет завершить или остановить часть работы.",
    "hooks.bad_json": "{path} — не JSON ({err}); не трогаю",
    "hooks.jq_failed": "jq не принял итоговые настройки ({path}); ничего не записано",
    "hooks.unchanged": "{path}: уже актуально",
    "hooks.applied": "{path}: hooks agent-bay добавлены", "hooks.removed": "{path}: hooks agent-bay убраны",
    "hooks.backup": "; бэкап {path}",
    "hooks.print_tail": "Блок \"hooks\" выше — в {user} (или .claude/settings.json проекта),"
                        " либо: agent-bay install-hooks --apply --scope user",
    "cli.deprecated_alias": "agent-bay: `agent-ops` — старое имя `agent-bay`; пока работает, переходи на"
                            " `agent-bay`",
    "mcp.missing": "MCP-серверу нужна необязательная зависимость: pip install 'agent-bay[mcp]' (Python 3.10+)",
    "mcp.need_confirm": "apply=true удаляет worktree: покажи человеку сухой прогон и передай confirm=true"
                        " только после его согласия",
    "cfg.no_file": "конфига нет ({path}); работают встроенные умолчания",
    "cfg.current": "{path} уже в текущем формате",
    "cfg.migrated": "{path} переведён в новый формат; бэкап {backup}",
    "cfg.dry": "сухой прогон: {path} не менялся. Записать: agent-bay config migrate --apply",
}

CATALOGS = {"en": EN, "ru": RU}


def lang():
    try:
        return config.get().lang
    except Exception:  # noqa: BLE001 - messages must work even with a broken config
        return "en"


def t(key, **kw):
    msg = CATALOGS.get(lang(), EN).get(key) or EN.get(key) or key
    try:
        return msg.format(**kw)
    except (KeyError, IndexError, ValueError):
        return msg
