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
  "tags": ["custom"],
  "keywords": ["custom", "example"]
}
```
