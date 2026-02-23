# Runbook

## Установка

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Запуск без Docker

```bash
lobster-orchestrator
```

Конфиг по умолчанию: `config/settings.yaml`.

## Запуск с конкретным YAML

```bash
lobster-orchestrator --settings ./config/settings.yaml
```

Профильные настройки вынесены в отдельные YAML:
- `config/settings/dev.yaml`
- `config/settings/ci.yaml`
- `config/settings/strict.yaml`
- `config/settings/test.yaml`
- `config/settings/full_llm_docker.yaml`

Можно запускать напрямую:

```bash
lobster-orchestrator --settings ./config/settings/ci.yaml
```

Файлы поддерживают `extends` (наследование настроек от `base.yaml`).

## Готовые профили запуска

Тестовый прогон (быстро, без выполнения agent actions):

```bash
lobster-orchestrator --settings ./config/settings/test.yaml
```

Полноценный прогон (Docker-агенты + реальная LLM модель):

```bash
lobster-orchestrator --settings ./config/settings/full_llm_docker.yaml
```

Для реальной LLM модели задайте переменные окружения/endpoint вашего модельного рантайма перед запуском.

Пример для Qwen2.5-7B-Instruct (Metal через Ollama OpenAI-compatible API):

```bash
ollama serve
ollama pull qwen2.5:7b-instruct
lobster-orchestrator --settings ./config/settings/full_llm_docker.yaml
```

`full_llm_docker.yaml` поддерживает блок `llm`:
- `provider`: `ollama-openai` или `openai-compatible`
- `base_url`: endpoint формата `http://127.0.0.1:11434/v1`
- `model`: имя модели, например `qwen2.5:7b-instruct`
- `context_window_tokens`: целевое контекстное окно
- `cpu_threads`: количество потоков CPU для inference

Для live-отладки в терминале используйте блок `observability`:
- `terminal_trace`: печатать runtime events в stdout
- `trace_show_payload`: добавлять payload (включая превью LLM request/response)
- `trace_payload_max_chars`: лимит длины payload-preview

## Запуск с Docker

```bash
lobster-orchestrator --goal "Собрать MVP backend" --workdir /tmp/lobster-work --docker-image python:3.11-slim
```

## Профили запуска

```bash
lobster-orchestrator --profile dev
lobster-orchestrator --profile ci --goal "..." --workdir /tmp/lobster-work
lobster-orchestrator --profile strict --goal "..." --workdir /tmp/lobster-work
```

- `dev`: базовый режим разработки.
- `ci`: отключает agent actions и усиливает guardrails.
- `strict`: максимальные ограничения выполнения (policy + read-only/network controls).

## Подключение вспомогательных проектов (hardlink)

```bash
lobster-orchestrator --goal "Собрать MVP backend" --workdir /tmp/lobster-work --hardlink-source /path/to/shared-lib --hardlink-source /path/to/legacy-module
```

Подключенные ресурсы попадут в `workdir/linked_projects/*`.

## Внешний каталог ролей

```bash
lobster-orchestrator --goal "..." --workdir /tmp/lobster-work --roles-json ./config/roles_catalog.json --roles-md ./config/roles_catalog.md
```

Если в markdown и json есть роль с одинаковым `slug`, используется markdown-версия.

## Проверка каталога ролей

```bash
lobster-orchestrator --validate-catalog --roles-json ./config/roles_catalog.json --roles-md ./config/roles_catalog.md
```

## Результаты запуска

- Initial assignment аналитика: `/tmp/lobster-work/ai_art/specs/analyst_initial_assignment.md`
- Merged-каталог ролей: `/tmp/lobster-work/ai_art/specs/effective_roles_catalog.json`

## Analyst pre-run

- По умолчанию перед оркестратором запускается агент-аналитик (режим `ultra-thinking`).
- Он получает внешний `goal` и формирует первую версию задания для оркестратора.
- Отключение: `--no-analyst-prepass`.

## Политика выполнения команд

- По умолчанию policy-ограничения применяются и в Docker
- Python-сниппеты по умолчанию запрещены; для включения используйте `--allow-python`
- Для принудительного режима ограничений используйте `--restricted-in-docker`
- Для настройки правил используйте `--allow-command-pattern` и `--deny-command-pattern`

## Лимиты исполнения

- Таймаут команд: `--command-timeout-sec`
- Docker ресурсы: `--docker-cpus`, `--docker-memory`, `--docker-pids-limit`
- Docker hardening: `--docker-network none`, `--docker-read-only`, `--docker-user`

## Разбор интерактивных команд

Если команда зависла и ждёт ввод, рантайм сохраняет запрос в:
- `ai_art/runtime/input_requests/<request_id>.json`

Повторный запуск команды с вводом:

```bash
lobster-orchestrator --workdir /tmp/lobster-work --resolve-input-request <request_id> --input-text "y\n"
```

Альтернатива через файл:

```bash
lobster-orchestrator --workdir /tmp/lobster-work --resolve-input-request <request_id> --input-file ./input.txt
```

## Локальные проверки качества

```bash
pip install -e .[dev]
pytest
```

CI workflow: `.github/workflows/ci.yml`.

## Быстрое восстановление контекста

1. Открыть [INDEX](INDEX.md)
2. Проверить [Память](MEMORY.md)
3. Проверить `ai_art/specs/INDEX.md` в `workdir`
