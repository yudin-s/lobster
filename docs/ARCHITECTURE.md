# Архитектура

Система состоит из:

- Оркестратора (`LocalOrchestrator`)
- Набора динамически назначаемых субагентов (роли через RACI)
- Динамической специализации ролей под цель/подзадачи (assignment + system prompt на агента)
- Подсистемы памяти (`markdown` + `Mem0`)
- BMAD-хранилища спеков
- Исполнителя команд (локально или в Docker)
- Policy-слоя выполнения команд
- Web-search подсистемы для агентного ресерча

## Ключевые файлы

- `src/lobster/orchestrator.py`
- `src/lobster/raci.py`
- `src/lobster/frameworks.py`
- `src/lobster/memory.py`
- `src/lobster/bmad.py`
- `src/lobster/docker_exec.py`
- `src/lobster/linker.py`
- `config/roles_catalog.json`
- `config/roles_catalog.md`
- `config/settings.yaml`

## Связанные документы

- [Потоки исполнения](FLOW.md)
- [Память](MEMORY.md)
- [Runbook](RUNBOOK.md)
