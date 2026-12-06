## Лёгкий режим на машине (вставить в бриф агента)

Машина общая, рядом работают другие агенты.

- Перед стартом: `~/.claude/skills/agent-ops/scripts/agent-ops capacity`. Код 1 — не начинать тяжёлое, сказать координатору.
- Тесты точечно: `npx vitest run <файлы> --maxWorkers=2`. Полные прогоны, `nuxt build`, `npm install`, preflight — не локально, это делает CI или стенд.
- Тяжёлые команды (vitest, eslint, tsc, du, git gc) — через `nice -n 10`.
- node_modules, .nuxt и т. п. не ставить и не брать из чужих worktree — только из общей базы репо:
  `~/.claude/skills/agent-ops/scripts/agent-ops base link <свой worktree>` (снять — `base unlink`).
  Базы для репо нет или она устарела — сказать координатору (`base status`), а не подвязываться к соседям.
- Создал worktree — сразу зарегистрируй:
  `~/.claude/skills/agent-ops/scripts/agent-ops worktrees register <путь> --task <задача> --by <твоё имя/сессия>`
- После слияния MR: `git -C <основной клон> worktree remove <путь>` (без `--force`; если git отказал — оставь и сообщи). Локальную ветку не удалять.
