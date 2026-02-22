# Lobster — всесторонний аудит проекта

Дата: 2026-02-22

## 1) Область анализа

Проверены:
- архитектурные документы (`README.md`, `docs/*`)
- ключевые модули рантайма (`orchestrator.py`, `agent_runtime.py`, `docker_exec.py`, `security.py`, `raci.py`, `memory.py`, `bmad.py`, `cli.py`, `settings.py`, `web_search.py`, `linker.py`)
- конфигурации (`config/settings.yaml`, `config/roles_catalog.*`)
- эксплуатационный скрипт (`scripts/check_roles_override.sh`)

## 2) Executive summary

Проект хорошо структурирован как MVP оркестратора: есть разделение на orchestration/runtime/memory/catalog, понятная документация и рабочий CLI-контур.

Ключевые риски сосредоточены в 4 зонах:
1. **Безопасность исполнения** (слишком permissive поведение по умолчанию в Docker и отсутствие реальных ограничений Python-сниппетов).
2. **Надёжность рантайма** (нет timeout/resource guardrails и fallback-логики).
3. **Корректность исполнения команд** (локальный executor не поддерживает shell-конструкции, хотя каталог ролей их использует).
4. **Качество и сопровождение** (нет тестов, схемной валидации каталогов ролей и наблюдаемости).

## 3) Критические и высокие проблемы

### C1 — Некорректное локальное выполнение shell-команд
- Где: `src/lobster/docker_exec.py` (`run`) + `config/roles_catalog.json`.
- Факт: локально используется `subprocess.run(shlex.split(command), ...)`, а в каталоге ролей есть команды с pipe (`find ... | sort`).
- Риск: команды в локальном режиме выполняются не так, как задумано (pipe/redirect/compound-операторы ломаются), что искажает поведение агентов.
- Что добавить/исправить:
  - унифицированный shell-режим локально (`sh -lc`) с явным policy-контролем,
  - тесты на команды с `|`, `&&`, `>`.

### C2 — Policy по умолчанию в Docker фактически выключена
- Где: `config/settings.yaml` (`policy.unrestricted_in_docker: true`), `src/lobster/security.py`.
- Факт: при Docker-режиме команды разрешены полностью, deny/allow не применяются.
- Риск: высокий операционный риск при запуске произвольных role-команд и Python-сниппетов.
- Что добавить/исправить:
  - безопасный дефолт (`unrestricted_in_docker: false`),
  - обязательный allowlist для production-профиля,
  - профили безопасности (`dev`, `strict`).

### C3 — `is_python_allowed` всегда возвращает `True`
- Где: `src/lobster/security.py`.
- Факт: `return docker_mode or True` => всегда `True`.
- Риск: отсутствует реальная политика для Python-кода агентов.
- Что добавить/исправить:
  - отдельные флаги policy для Python (`allow_python`, denylist модулей/операций),
  - минимальная sandbox-стратегия (таймаут, лимиты, ограничение import).

### C4 — Нет таймаутов/лимитов на выполнение команд и сниппетов
- Где: `src/lobster/docker_exec.py` (`subprocess.run` без `timeout`).
- Риск: зависание запуска, неуправляемое потребление ресурсов, слабая устойчивость CI/локальных прогонов.
- Что добавить/исправить:
  - timeout в конфиге (`runtime.command_timeout_sec`),
  - kill/cleanup для зависших процессов,
  - лимиты ресурсов Docker (`--cpus`, `--memory`, `--pids-limit`).

## 4) Средние риски

### M1 — Слабая контейнерная изоляция
- Где: `src/lobster/docker_exec.py`.
- Факт: контейнер стартует без ограничений (`--network`, `--read-only`, `--cap-drop`, user remap не заданы).
- Что добавить:
  - baseline hardening-параметры Docker,
  - режим без сети для задач, которым интернет не нужен.

### M2 — Невалидируемый каталог ролей
- Где: `src/lobster/raci.py`, `config/roles_catalog.*`.
- Факт: нет схемной проверки структуры ролей; ошибки markdown-json парсинга тихо игнорируются.
- Риск: незаметная деградация планирования/назначений.
- Что добавить:
  - JSON Schema/Pydantic-валидацию,
  - fail-fast режим для битых ролей,
  - CLI-команду `validate-catalog`.

### M3 — Рост артефактов без lifecycle-политики
- Где: `src/lobster/memory.py`, `src/lobster/bmad.py`, `src/lobster/agent_runtime.py`.
- Факт: отчёты и index дописываются, возможны дубли и неограниченный рост.
- Что добавить:
  - ротацию/TTL для runtime-отчётов,
  - дедупликацию `specs/INDEX.md`,
  - ограничение размера памяти и summarization по правилам.

### M4 — Хрупкий web-search слой
- Где: `src/lobster/web_search.py`.
- Факт: парсинг HTML DuckDuckGo regex-ом без retry/backoff/cache.
- Риск: нестабильность результатов и частые сбои при изменении HTML.
- Что добавить:
  - retry + backoff + timeout policy,
  - адаптер источников (несколько провайдеров),
  - кэш результатов в `ai_art/runtime/web_search/cache`.

### M5 — Ошибки скрываются без достаточной диагностики
- Где: `memory.try_mem0_store`, `web_search.search`.
- Факт: исключения сводятся к строке статуса без структурированного лог-контекста.
- Что добавить:
  - structured logging (JSON),
  - error codes + correlation/session id.

## 5) Низкие, но важные улучшения

### L1 — Отсутствие тестового контура
- Факт: в репозитории нет unit/integration тестов.
- Что добавить:
  - минимальный `pytest`-каркас,
  - unit-тесты: `security`, `raci`, `settings`, `docker_exec` (mock subprocess),
  - smoke-тест CLI + golden tests для генерации `ai_art/specs`.

### L2 — Ограниченная наблюдаемость
- Факт: отчёты markdown/json есть, но нет единого event-лога.
- Что добавить:
  - единый `runtime/events.jsonl`,
  - метрики по этапам (duration, rc, blocked_by_policy).

### L3 — Конфиги без строгой модели
- Где: `src/lobster/settings.py`.
- Факт: YAML читается как произвольный dict.
- Что добавить:
  - typed settings schema (Pydantic/dataclass validation),
  - валидация путей и значений на старте.

### L4 — Dependency hygiene
- Где: `pyproject.toml`.
- Факт: базовые зависимости минимальны, но нет dev-зависимостей качества.
- Что добавить:
  - dev-group: `pytest`, `ruff`, `mypy`, `types-PyYAML`,
  - стандартные задачи качества (`lint`, `typecheck`, `test`).

## 6) Что необходимо добавить в проект (приоритетный backlog)

## P0 (срочно, до следующего активного использования)
1. Исправить executor локальных команд для корректной shell-семантики.
2. Включить policy-ограничения в Docker по умолчанию (secure-by-default).
3. Реализовать рабочую policy для Python-сниппетов.
4. Добавить timeout/resource-limits для команд/сниппетов.
5. Добавить smoke-тест, который прогоняет запуск и проверяет генерацию ключевых артефактов.

## P1 (ближайший спринт)
1. Ввести schema validation для `roles_catalog.json` + markdown overlay.
2. Добавить structured logging и event timeline.
3. Harden Docker-run параметры (user, ro fs, cap-drop, optional no-network).
4. Сделать retry/backoff/caching для web-search.

## P2 (последующие итерации)
1. Ввести профили запуска (`dev`, `ci`, `strict`) с разными guardrails.
2. Добавить lifecycle-менеджмент артефактов (retention/rotation).
3. Подготовить CI pipeline: lint + unit + smoke.

## 7) Плюсы текущей реализации

- Чёткое модульное разделение ответственности.
- Понятный CLI и документация для онбординга.
- Ролевой каталог вынесен в данные (JSON/MD), а не захардкожен.
- Наличие контуров памяти и восстановления контекста между сессиями.

## 8) Короткий итог

Проект в хорошем состоянии как **рабочий MVP-оркестратор**, но перед интенсивной эксплуатацией нужно усилить **безопасность исполнения, устойчивость рантайма и тестируемость**. Главный практический фокус: сделать контур выполнения по-настоящему контролируемым и предсказуемым (policy + timeouts + sandbox + тесты).