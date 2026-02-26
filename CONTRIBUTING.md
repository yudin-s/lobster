# Contributing

Спасибо за интерес к проекту Lobster.

## Как предложить изменения

1. Откройте issue с описанием проблемы или предложения.
2. Создайте ветку от `main`.
3. Сделайте минимальные и фокусные изменения.
4. Добавьте/обновите тесты, если затронута логика.
5. Запустите проверки локально:

```bash
ruff check src tests
mypy src
pytest -q
```

6. Откройте Pull Request с понятным описанием:
   - что изменено,
   - почему это нужно,
   - как проверено.

## Требования к изменениям

- Сохраняйте secure-by-default поведение.
- Не ослабляйте policy-ограничения по умолчанию.
- Для изменений ролей проверяйте:

```bash
lobster-orchestrator --validate-catalog --roles-json ./config/roles_catalog.json --roles-md ./config/roles_catalog.md
```

- Для изменений рантайма команд обновляйте и прогоняйте тесты:
  - `tests/test_docker_exec.py`
  - `tests/test_agent_runtime_input_requests.py`

## Стиль коммитов

Рекомендуется формат:

- `feat: ...`
- `fix: ...`
- `docs: ...`
- `test: ...`
- `refactor: ...`
