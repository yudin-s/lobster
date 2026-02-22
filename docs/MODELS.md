# Модели и железо (MacBook Pro M1 Pro, 32GB)

Для тестов в локальной разработке целевые варианты:

- `Qwen3-Instruct`
- `KIMI 2.5`

Рекомендации:

- Использовать Metal-совместимый рантайм (например, Ollama/MLX/LM Studio с Metal backend)
- Держать модельный сервер нативно на macOS
- Агентов запускать в Docker-контейнере, а `workdir` монтировать volume

Связанные документы: [Runbook](RUNBOOK.md)
