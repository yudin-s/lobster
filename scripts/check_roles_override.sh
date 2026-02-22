#!/usr/bin/env bash
set -euo pipefail
cd /Users/sergejudin/Develop/lobster
rm -rf /tmp/lobster-work
cat > /tmp/roles_overlay.md <<'EOF'
# overlay

```json
{"slug":"backend_api","kind":"specialized","name":"specialist_backend_api_override","raci":"R","purpose":"Переопределенный backend specialist","assignment_template":"OVERRIDE: {task_fragments}","responsibilities":["Override responsibility"],"tags":["backend","override"],"keywords":["backend","api"]}
```
EOF
PYTHONPATH=src python3 -m lobster.cli --goal "Собрать backend api и deploy" --workdir /tmp/lobster-work --roles-json /Users/sergejudin/Develop/lobster/config/roles_catalog.json --roles-md /tmp/roles_overlay.md
python3 - <<'PY'
import json
from pathlib import Path
state = json.loads(Path('/tmp/lobster-work/ai_art/state.json').read_text(encoding='utf-8'))
names = [r['name'] for r in state['roles']]
print('has_override_role', 'specialist_backend_api_override' in names)
print('names', names)
ctx = Path('/tmp/lobster-work/ai_art/specs/context_spec.md').read_text(encoding='utf-8')
print('has_override_assignment', 'OVERRIDE:' in ctx)
PY
