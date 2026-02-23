# Copilot Instructions for Lobster

## Project intent
Lobster — локальная мультиагентная orchestration-система с:
- pre-run аналитиком (initial assignment v1),
- RACI-ролевой декомпозицией,
- BMAD/FMA+A3 артефактами,
- безопасным выполнением команд (локально/Docker),
- persistent memory и runtime/event логами.

## Quick start (preferred)
1. `python -m venv .venv && source .venv/bin/activate`
2. `pip install -e '.[dev]'`
3. `lobster-orchestrator --settings ./config/settings/test.yaml`

## Common run profiles
- test: `--settings ./config/settings/test.yaml`
- strict: `--settings ./config/settings/strict.yaml`
- full llm docker: `--settings ./config/settings/full_llm_docker.yaml`

## Key architecture files
- `src/lobster/orchestrator.py` — основной orchestration loop
- `src/lobster/analyst.py` — pre-run аналитик
- `src/lobster/agent_runtime.py` — выполнение terminal/python/web-search
- `src/lobster/docker_exec.py` — executor + interactive detection
- `src/lobster/raci.py` — загрузка и валидация role catalog
- `src/lobster/settings.py` — typed settings + extends/deep-merge

## Coding guardrails
- Сохраняй secure-by-default поведение.
- Не отключай policy-ограничения по умолчанию.
- Любые новые CLI-флаги должны иметь эквивалент в YAML-профилях.
- Если меняешь контур выполнения команд, обновляй тесты `tests/test_docker_exec.py` и `tests/test_agent_runtime_input_requests.py`.
- Для изменений в ролях проверяй: `lobster-orchestrator --validate-catalog --roles-json ./config/roles_catalog.json --roles-md ./config/roles_catalog.md`.

## Testing checklist
Перед финализацией изменений запускай:
1. `pytest -q`
2. `mypy src`
3. `ruff check src tests`

## Output expectations
- Новые артефакты должны попадать в `workdir/ai_art` и `workdir/output`.
- Для запуска с аналитиком должен существовать `ai_art/specs/analyst_initial_assignment.md`.
- Для интерактивных команд используй flow через `ai_art/runtime/input_requests/*.json` и `--resolve-input-request`.
