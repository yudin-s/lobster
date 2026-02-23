# Roles Catalog (Markdown Overlay)

Этот файл позволяет переопределять/добавлять роли без изменения Python-кода.

Правило: каждый блок `json` ниже — это одна роль; если `slug` совпадает с JSON-каталогом, markdown-версия имеет приоритет.

```json
{
  "slug": "example_custom_specialist",
  "kind": "specialized",
  "name": "specialist_custom",
  "raci": "R",
  "purpose": "Пример кастомного специалиста",
  "assignment_template": "Сфокусироваться на подзадачах: {task_fragments}. Приоритет: custom.",
  "responsibilities": ["Выполняет кастомную подзадачу", "Фиксирует handoff"],
  "default_terminal_commands": [
    "ls -la",
    {"command": "python manage.py createsuperuser", "interactive_mode": "interactive"}
  ],
  "tags": ["custom"],
  "keywords": ["custom", "example"]
}
```
