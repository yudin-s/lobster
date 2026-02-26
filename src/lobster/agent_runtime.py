"""Runtime-исполнитель действий ролей: terminal/python/web-search и отчётность."""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from lobster.docker_exec import DockerCommandExecutor
from lobster.events import EventLogger
from lobster.llm import LLMClient
from lobster.models import AgentRole
from lobster.security import ExecutionPolicy
from lobster.web_search import WebSearcher


@dataclass(slots=True)
class AgentRuntime:
    ai_art_dir: Path
    output_dir: Path
    executor: DockerCommandExecutor
    policy: ExecutionPolicy
    llm: LLMClient | None = None
    event_logger: EventLogger | None = None
    report_max_bytes: int = 262_144
    runtime_dir: Path = field(init=False)
    input_requests_dir: Path = field(init=False)
    searcher: WebSearcher = field(init=False)

    def __post_init__(self) -> None:
        self.runtime_dir = self.ai_art_dir / "runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.input_requests_dir = self.runtime_dir / "input_requests"
        self.input_requests_dir.mkdir(parents=True, exist_ok=True)
        self.searcher = WebSearcher(cache_dir=self.runtime_dir / "web_search" / "cache")

    def _emit(self, event: str, **payload: object) -> None:
        if self.event_logger:
            self.event_logger.emit(event, **payload)

    def _create_input_request(self, role_name: str, command: str, stdout: str, stderr: str) -> str:
        request_id = str(uuid.uuid4())
        payload = {
            "request_id": request_id,
            "status": "pending",
            "role": role_name,
            "command": command,
            "prompt_stdout": stdout[:4000],
            "prompt_stderr": stderr[:4000],
            "created_at": time.time(),
            "attempts": [],
        }
        request_file = self.input_requests_dir / f"{request_id}.json"
        request_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return request_id

    def resolve_input_request(self, request_id: str, input_text: str) -> dict:
        request_file = self.input_requests_dir / f"{request_id}.json"
        if not request_file.exists():
            raise FileNotFoundError(f"Input request not found: {request_id}")

        payload = json.loads(request_file.read_text(encoding="utf-8"))
        if payload.get("status") != "pending":
            raise ValueError(f"Input request is not pending: {request_id}")

        command = str(payload.get("command", ""))
        role_name = str(payload.get("role", "interactive-role"))
        docker_mode = self.executor.image is not None
        if not self.policy.is_terminal_allowed(command, docker_mode=docker_mode):
            blocked = {
                "type": "terminal",
                "command": command,
                "returncode": 126,
                "stdout": "",
                "stderr": "blocked-by-policy",
            }
            payload["status"] = "blocked"
            payload.setdefault("attempts", []).append(blocked)
            request_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self._append_runtime_report(f"{role_name}:input:{request_id}", [blocked])
            self._emit("terminal_input_blocked", role=role_name, request_id=request_id)
            return {"request_id": request_id, "status": "blocked", "result": blocked}

        started = time.monotonic()
        res = self.executor.run_with_input(command, input_text)
        duration_ms = int((time.monotonic() - started) * 1000)
        still_needs_input = res.returncode == 124 and "interactive-input-required" in ((res.stderr or "").lower())
        result = {
            "type": "terminal",
            "command": command,
            "duration_ms": duration_ms,
            "returncode": res.returncode,
            "needs_input": still_needs_input,
            "stdout": (res.stdout or "").strip()[:4000],
            "stderr": (res.stderr or "").strip()[:4000],
        }

        payload.setdefault("attempts", []).append(result)
        payload["status"] = "pending" if still_needs_input else "resolved"
        payload["resolved_at"] = time.time()
        request_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        self._append_runtime_report(f"{role_name}:input:{request_id}", [result])
        self._emit(
            "terminal_input_resolved",
            role=role_name,
            request_id=request_id,
            returncode=res.returncode,
            needs_input=still_needs_input,
        )
        return {
            "request_id": request_id,
            "status": payload["status"],
            "result": result,
            "request_file": str(request_file),
        }

    def execute_role_actions(self, role: AgentRole, goal: str) -> dict:
        records: list[dict] = []
        docker_mode = self.executor.image is not None
        self._emit("role_actions_started", role=role.name, docker_mode=docker_mode)

        planned = self._plan_actions_with_llm(role=role, goal=goal)

        commands = self._merge_unique(self._goal_bootstrap_commands(goal, role), planned.get("terminal_commands", []), limit=6)
        commands = self._merge_unique(commands, role.default_terminal_commands, limit=8)

        command_modes = dict(role.terminal_command_modes)
        for command in planned.get("interactive_commands", []):
            command_modes[str(command)] = "interactive"

        snippets = self._merge_unique(self._goal_bootstrap_python_snippets(goal, role), planned.get("python_snippets", []), limit=4)
        snippets = self._merge_unique(snippets, role.default_python_snippets, limit=6)

        queries = self._merge_unique(planned.get("web_queries", []), role.default_web_queries, limit=4)

        current_dir = "."
        for raw_command in commands:
            current_dir, command = self._normalize_command(raw_command, current_dir)
            if not command:
                continue
            command = self._ensure_runtime_dependencies(command)
            command_mode = command_modes.get(raw_command, command_modes.get(command, "non-interactive"))
            non_interactive = command_mode != "interactive"

            if not self.policy.is_terminal_allowed(command, docker_mode=docker_mode):
                self._emit("terminal_blocked", role=role.name, command=command)
                records.append(
                    {
                        "type": "terminal",
                        "command": command,
                        "returncode": 126,
                        "stdout": "",
                        "stderr": "blocked-by-policy",
                    }
                )
                continue

            started = time.monotonic()
            res = self.executor.run(command, non_interactive=non_interactive)
            duration_ms = int((time.monotonic() - started) * 1000)
            self._emit("terminal_executed", role=role.name, command=command, returncode=res.returncode)
            needs_input = res.returncode == 124 and "interactive-input-required" in ((res.stderr or "").lower())
            request_id = ""
            if needs_input:
                request_id = self._create_input_request(
                    role_name=role.name,
                    command=command,
                    stdout=(res.stdout or ""),
                    stderr=(res.stderr or ""),
                )
                self._emit("terminal_input_requested", role=role.name, command=command)
            records.append(
                {
                    "type": "terminal",
                    "command": command,
                    "duration_ms": duration_ms,
                    "returncode": res.returncode,
                    "needs_input": needs_input,
                    "input_request_id": request_id,
                    "stdout": (res.stdout or "").strip()[:4000],
                    "stderr": (res.stderr or "").strip()[:4000],
                }
            )

        if not snippets:
            snippets = [
                (
                    "from pathlib import Path\n"
                    "import json\n"
                    f"p=Path('ai_art/runtime/{role.name}_auto.json')\n"
                    "p.parent.mkdir(parents=True, exist_ok=True)\n"
                    f"p.write_text(json.dumps({{'role': '{role.name}', 'goal': {goal!r}}}, ensure_ascii=False, indent=2), encoding='utf-8')"
                )
            ]

        for snippet in snippets:
            if not self.policy.is_python_allowed(snippet=snippet, docker_mode=docker_mode):
                self._emit("python_blocked", role=role.name)
                records.append(
                    {
                        "type": "python",
                        "snippet": snippet[:400],
                        "returncode": 126,
                        "stdout": "",
                        "stderr": "blocked-by-policy-python",
                    }
                )
                continue
            started = time.monotonic()
            res = self.executor.run_python(snippet)
            duration_ms = int((time.monotonic() - started) * 1000)
            self._emit("python_executed", role=role.name, returncode=res.returncode)
            records.append(
                {
                    "type": "python",
                    "snippet": snippet[:400],
                    "duration_ms": duration_ms,
                    "returncode": res.returncode,
                    "stdout": (res.stdout or "").strip()[:4000],
                    "stderr": (res.stderr or "").strip()[:4000],
                }
            )

        if not queries:
            queries = [f"{goal} {role.name}"]

        web_dir = self.runtime_dir / "web_search"
        web_dir.mkdir(parents=True, exist_ok=True)
        web_file = web_dir / f"{role.name}.md"
        web_lines = [f"# Web Search Results: {role.name}", ""]
        for query in queries[:3]:
            started = time.monotonic()
            result = self.searcher.search(query)
            duration_ms = int((time.monotonic() - started) * 1000)
            self._emit(
                "web_search_executed",
                role=role.name,
                query=query,
                items=len(result.items),
                has_error=bool(result.error),
                duration_ms=duration_ms,
            )
            records.append(
                {
                    "type": "web-search",
                    "query": query,
                    "duration_ms": duration_ms,
                    "items": len(result.items),
                    "error": result.error or "",
                }
            )
            web_lines.append(f"## Query: {query}")
            if result.error:
                web_lines.append(f"- Error: {result.error}")
                web_lines.append("")
                continue
            if not result.items:
                web_lines.append("- No results")
                web_lines.append("")
                continue
            for item in result.items:
                web_lines.append(f"- [{item['title']}]({item['url']})")
            web_lines.append("")
        web_file.write_text("\n".join(web_lines), encoding="utf-8")

        role_runtime_file = self.runtime_dir / f"{role.name}.json"
        role_runtime_file.write_text(
            json.dumps(
                {
                    "role": role.name,
                    "assignment": role.assignment,
                    "goal": goal,
                    "actions": records,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        self._append_runtime_report(role.name, records)
        self._emit("role_actions_completed", role=role.name, steps=len(records))
        return {"role": role.name, "actions": records, "file": str(role_runtime_file)}

    def _plan_actions_with_llm(self, role: AgentRole, goal: str) -> dict[str, list[str]]:
        llm = self.llm
        if llm is None or not llm.is_available():
            return self._empty_plan()

        user_prompt = "\n".join(
            [
                f"Goal: {goal}",
                f"Role: {role.name}",
                f"Purpose: {role.purpose}",
                f"Assignment: {role.assignment}",
                f"Responsibilities: {'; '.join(role.responsibilities)}",
                f"Specialization tags: {', '.join(role.specialization_tags) if role.specialization_tags else 'general'}",
                "",
                "Сгенерируй JSON с полями:",
                "terminal_commands: array[string]",
                "interactive_commands: array[string]",
                "python_snippets: array[string]",
                "web_queries: array[string]",
                "",
                "Требования:",
                "- Команды должны быть воспроизводимыми в Linux shell и безопасными",
                "- Работай строго внутри текущего workdir",
                "- Не используй удаление данных и опасные команды",
                "- Для задач Next.js/Nest.js приоритет: scaffold + минимальный рабочий MVP",
                "- Верни только JSON без markdown",
            ]
        )
        system_prompt = "Ты runtime planner мультиагентной системы. Выдай прагматичный список исполняемых шагов для роли."

        try:
            raw = llm.complete(system_prompt=system_prompt, user_prompt=user_prompt)
            payload = self._extract_json_object(raw)
            if payload is None:
                raise ValueError("planner-response-has-no-json-object")
        except Exception as exc:
            self._emit("action_plan_generation_failed", role=role.name, error=str(exc))
            return self._empty_plan()

        def as_list(name: str, limit: int) -> list[str]:
            value = payload.get(name) if isinstance(payload, dict) else None
            if not isinstance(value, list):
                return []
            cleaned: list[str] = []
            for item in value:
                text = str(item).strip()
                if not text:
                    continue
                cleaned.append(text)
                if len(cleaned) >= limit:
                    break
            return cleaned

        result = {
            "terminal_commands": as_list("terminal_commands", 6),
            "interactive_commands": as_list("interactive_commands", 3),
            "python_snippets": as_list("python_snippets", 4),
            "web_queries": as_list("web_queries", 4),
        }
        self._emit(
            "action_plan_generated",
            role=role.name,
            terminal_commands=len(result["terminal_commands"]),
            python_snippets=len(result["python_snippets"]),
            web_queries=len(result["web_queries"]),
        )
        return result

    @staticmethod
    def _empty_plan() -> dict[str, list[str]]:
        return {
            "terminal_commands": [],
            "interactive_commands": [],
            "python_snippets": [],
            "web_queries": [],
        }

    @staticmethod
    def _extract_json_object(raw: str) -> dict | None:
        if not raw:
            return None

        text = raw.strip()
        candidates: list[str] = []
        if text:
            candidates.append(text)

        fenced = re.findall(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
        candidates.extend(block.strip() for block in fenced if block.strip())

        decoder = json.JSONDecoder()
        for candidate in candidates:
            try:
                payload = json.loads(candidate)
                if isinstance(payload, dict):
                    return payload
            except Exception:
                pass

            for idx, ch in enumerate(candidate):
                if ch not in "{[":
                    continue
                try:
                    payload, _ = decoder.raw_decode(candidate[idx:])
                except Exception:
                    continue
                if isinstance(payload, dict):
                    return payload
        return None

    @staticmethod
    def _merge_unique(primary: list[str], fallback: list[str], limit: int) -> list[str]:
        merged: list[str] = []
        for source in (primary, fallback):
            for item in source:
                text = str(item).strip()
                if not text or text in merged:
                    continue
                merged.append(text)
                if len(merged) >= limit:
                    return merged
        return merged

    def _normalize_command(self, command: str, current_dir: str) -> tuple[str, str]:
        text = command.strip()
        if not text:
            return current_dir, ""

        cd_match = re.fullmatch(r"cd\s+(.+)", text)
        if cd_match:
            return cd_match.group(1).strip(), ""

        mkdir_cd_match = re.fullmatch(r"mkdir\s+-p\s+([^&;]+)\s*&&\s*cd\s+([^&;]+)", text)
        if mkdir_cd_match:
            return mkdir_cd_match.group(2).strip(), f"mkdir -p {mkdir_cd_match.group(1).strip()}"

        normalized = text
        if "create-next-app" in normalized:
            normalized = normalized.replace("@latest", "@15.2.0")
            if "create-next-app@" not in normalized:
                normalized = normalized.replace("create-next-app", "create-next-app@15.2.0")
            if "--yes" not in normalized:
                normalized += " --yes"
            if "--tailwind" not in normalized:
                normalized += " --tailwind"
            if "--eslint" not in normalized:
                normalized += " --eslint"
            if "--typescript" not in normalized and "--ts" not in normalized:
                normalized += " --typescript"

        if "npm init @nestjs/cli" in normalized:
            normalized = "npx -y @nestjs/cli@11 new app/backend --package-manager npm --skip-git"

        if current_dir and current_dir != ".":
            normalized = f"mkdir -p {current_dir} && cd {current_dir} && {normalized}"
        return current_dir, normalized

    @staticmethod
    def _goal_bootstrap_commands(goal: str, role: AgentRole) -> list[str]:
        normalized_goal = goal.lower()
        role_tags = " ".join(role.specialization_tags).lower()
        role_name = role.name.lower()
        if not ("next" in normalized_goal and "nest" in normalized_goal):
            return []
        if not (
            "implement" in role_name
            or "implementation" in role_tags
            or "frontend" in role_tags
            or "backend" in role_tags
        ):
            return []
        return [
            "mkdir -p app",
            "if [ ! -f app/frontend/package.json ]; then npx create-next-app@15.2.0 app/frontend --yes --typescript --eslint --tailwind --app --use-npm; fi",
            "if [ ! -f app/backend/package.json ]; then npx -y @nestjs/cli@11 new app/backend --package-manager npm --skip-git; fi",
        ]

    @staticmethod
    def _goal_bootstrap_python_snippets(goal: str, role: AgentRole) -> list[str]:
        normalized_goal = goal.lower()
        if "пвх" in normalized_goal and ("стакан" in normalized_goal or "cup" in normalized_goal):
            return [
                (
                    "from pathlib import Path\n"
                    "\n"
                    "spec = Path('ai_art/specs/pvc_cup_line.md')\n"
                    "diagram = Path('ai_art/diagrams/pvc_cup_line.svg')\n"
                    "spec.parent.mkdir(parents=True, exist_ok=True)\n"
                    "diagram.parent.mkdir(parents=True, exist_ok=True)\n"
                    "\n"
                    "spec.write_text('''# Линия производства ПВХ-стаканчиков\n"
                    "\n"
                    "## 1. Сырье и подготовка\n"
                    "- ПВХ-компаунд пищевого класса, стабилизаторы, пигменты.\n"
                    "- Входной контроль влажности, сыпучести и гранулометрии.\n"
                    "- Смешивание и дозирование в закрытом контуре.\n"
                    "\n"
                    "## 2. Основная технологическая цепочка\n"
                    "1. Экструзия листа ПВХ (календарь + охлаждение).\n"
                    "2. Термоформование стаканчиков из листа.\n"
                    "3. Обрезка кромки и отделение облоя.\n"
                    "4. Визуальный и размерный контроль качества.\n"
                    "5. Укладка, упаковка, маркировка.\n"
                    "\n"
                    "## 3. Узлы линии (минимальный состав)\n"
                    "- Дозатор/смеситель сырья\n"
                    "- Экструдер с плоскощелевой головкой\n"
                    "- Калибратор/охлаждающий транспортер\n"
                    "- Термоформовочный пресс\n"
                    "- Триммер и дробилка облоя (рецикл)\n"
                    "- Контроль + упаковочная станция\n"
                    "\n"
                    "## 4. Контрольные точки\n"
                    "- Толщина листа: онлайн-контроль.\n"
                    "- Геометрия стакана: диаметр/высота/масса.\n"
                    "- Брак и рецикл: отдельный учет потерь.\n"
                    "\n"
                    "## 5. Безопасность и экология\n"
                    "- Локальная вентиляция в зоне нагрева и резки.\n"
                    "- Замкнутый контур возврата технологического облоя.\n"
                    "- Ежесменный контроль температуры и давления узлов.\n"
                    "''', encoding='utf-8')\n"
                    "\n"
                    "diagram.write_text('''<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"1360\" height=\"560\" viewBox=\"0 0 1360 560\">\n"
                    "  <defs><marker id=\"arr\" markerWidth=\"10\" markerHeight=\"10\" refX=\"9\" refY=\"5\" orient=\"auto\"><path d=\"M0,0 L10,5 L0,10 Z\" fill=\"#111827\"/></marker></defs>\n"
                    "  <rect x=\"0\" y=\"0\" width=\"1360\" height=\"560\" fill=\"#ffffff\"/>\n"
                    "  <text x=\"40\" y=\"48\" font-size=\"28\" font-family=\"Arial\" fill=\"#111827\">Поток линии производства ПВХ-стаканчиков</text>\n"
                    "  <g font-family=\"Arial\" font-size=\"16\" fill=\"#111827\">\n"
                    "    <rect x=\"40\" y=\"120\" width=\"180\" height=\"80\" rx=\"10\" fill=\"#e0f2fe\" stroke=\"#0f172a\"/><text x=\"66\" y=\"165\">Сырьё/смесь</text>\n"
                    "    <rect x=\"260\" y=\"120\" width=\"180\" height=\"80\" rx=\"10\" fill=\"#dcfce7\" stroke=\"#0f172a\"/><text x=\"302\" y=\"165\">Экструзия</text>\n"
                    "    <rect x=\"480\" y=\"120\" width=\"180\" height=\"80\" rx=\"10\" fill=\"#fef9c3\" stroke=\"#0f172a\"/><text x=\"496\" y=\"165\">Охлаждение листа</text>\n"
                    "    <rect x=\"700\" y=\"120\" width=\"210\" height=\"80\" rx=\"10\" fill=\"#fee2e2\" stroke=\"#0f172a\"/><text x=\"732\" y=\"165\">Термоформование</text>\n"
                    "    <rect x=\"950\" y=\"120\" width=\"170\" height=\"80\" rx=\"10\" fill=\"#ede9fe\" stroke=\"#0f172a\"/><text x=\"988\" y=\"165\">Обрезка</text>\n"
                    "    <rect x=\"1160\" y=\"120\" width=\"160\" height=\"80\" rx=\"10\" fill=\"#ffe4e6\" stroke=\"#0f172a\"/><text x=\"1178\" y=\"165\">Контроль/упаковка</text>\n"
                    "\n"
                    "    <line x1=\"220\" y1=\"160\" x2=\"260\" y2=\"160\" stroke=\"#111827\" stroke-width=\"2\" marker-end=\"url(#arr)\"/>\n"
                    "    <line x1=\"440\" y1=\"160\" x2=\"480\" y2=\"160\" stroke=\"#111827\" stroke-width=\"2\" marker-end=\"url(#arr)\"/>\n"
                    "    <line x1=\"660\" y1=\"160\" x2=\"700\" y2=\"160\" stroke=\"#111827\" stroke-width=\"2\" marker-end=\"url(#arr)\"/>\n"
                    "    <line x1=\"910\" y1=\"160\" x2=\"950\" y2=\"160\" stroke=\"#111827\" stroke-width=\"2\" marker-end=\"url(#arr)\"/>\n"
                    "    <line x1=\"1120\" y1=\"160\" x2=\"1160\" y2=\"160\" stroke=\"#111827\" stroke-width=\"2\" marker-end=\"url(#arr)\"/>\n"
                    "\n"
                    "    <rect x=\"940\" y=\"300\" width=\"220\" height=\"70\" rx=\"10\" fill=\"#f1f5f9\" stroke=\"#0f172a\"/><text x=\"970\" y=\"340\">Дробилка облоя</text>\n"
                    "    <line x1=\"1010\" y1=\"200\" x2=\"1010\" y2=\"300\" stroke=\"#334155\" stroke-width=\"2\" marker-end=\"url(#arr)\"/>\n"
                    "    <line x1=\"940\" y1=\"335\" x2=\"200\" y2=\"335\" stroke=\"#334155\" stroke-width=\"2\" marker-end=\"url(#arr)\"/>\n"
                    "    <line x1=\"200\" y1=\"335\" x2=\"200\" y2=\"200\" stroke=\"#334155\" stroke-width=\"2\" marker-end=\"url(#arr)\"/>\n"
                    "    <text x=\"250\" y=\"320\" font-size=\"14\">Рецикл технологического облоя</text>\n"
                    "  </g>\n"
                    "</svg>\n"
                    "''', encoding='utf-8')\n"
                )
            ]

        role_tags = " ".join(role.specialization_tags).lower()
        role_name = role.name.lower()
        if not ("next" in normalized_goal and "nest" in normalized_goal):
            return []
        if not (
            "implement" in role_name
            or "implementation" in role_tags
            or "frontend" in role_tags
            or "backend" in role_tags
        ):
            return []

        snippet = (
            "from pathlib import Path\n"
            "\n"
            "frontend = Path('app/frontend')\n"
            "backend = Path('app/backend')\n"
            "\n"
            "if frontend.exists():\n"
            "    page = frontend / 'app' / 'page.tsx'\n"
            "    page.parent.mkdir(parents=True, exist_ok=True)\n"
            "    page.write_text(\"'use client';\\n\\nexport default function Home(){return <main className='min-h-screen bg-slate-950 text-slate-100 p-8'><h1 className='text-3xl font-bold'>Guestbook</h1><p className='text-slate-300 mt-2'>Frontend scaffold ready. Connect to /entries API.</p></main>}\\n\", encoding='utf-8')\n"
            "\n"
            "if backend.exists():\n"
            "    src = backend / 'src'\n"
            "    (src / 'entries.controller.ts').write_text(\"import { Body, Controller, Get, Post } from '@nestjs/common';\\n@Controller('entries')\\nexport class EntriesController {\\n  private readonly entries: { id: number; author: string; message: string; createdAt: string }[] = [];\\n  private seq = 1;\\n  @Get() findAll(){ return [...this.entries].reverse(); }\\n  @Post() create(@Body() body: { author?: string; message?: string }){ const item = { id: this.seq++, author: (body.author || 'Anonymous').trim(), message: (body.message || '').trim(), createdAt: new Date().toISOString() }; this.entries.push(item); return item; }\\n}\\n\", encoding='utf-8')\n"
            "    app_module = src / 'app.module.ts'\n"
            "    if app_module.exists():\n"
            "        text = app_module.read_text(encoding='utf-8')\n"
            "        if \"EntriesController\" not in text:\n"
            "            text = text.replace(\"import { Module } from '@nestjs/common';\\n\", \"import { Module } from '@nestjs/common';\\nimport { EntriesController } from './entries.controller';\\n\")\n"
            "            text = text.replace(\"controllers: [AppController],\", \"controllers: [AppController, EntriesController],\")\n"
            "            app_module.write_text(text, encoding='utf-8')\n"
            "    main_ts = src / 'main.ts'\n"
            "    if main_ts.exists():\n"
            "        text = main_ts.read_text(encoding='utf-8')\n"
            "        if 'app.enableCors();' not in text:\n"
            "            text = text.replace('const app = await NestFactory.create(AppModule);', 'const app = await NestFactory.create(AppModule);\\n  app.enableCors();')\n"
            "            main_ts.write_text(text, encoding='utf-8')\n"
        )
        return [snippet]

    @staticmethod
    def _ensure_runtime_dependencies(command: str) -> str:
        text = command.strip()
        if not text:
            return text
        lower = text.lower()
        needs_node = any(token in lower for token in ["npm ", "npx ", "node ", "nest ", "next "])
        if not needs_node:
            return text

        bootstrap_node = (
            "mkdir -p .tooling && "
            "if [ -x .tooling/node/bin/npm ]; then export PATH=\"$PWD/.tooling/node/bin:$PATH\"; fi && "
            "if ! command -v npm >/dev/null 2>&1; then "
            "python -c \"import tarfile, urllib.request, pathlib; "
            "import platform; "
            "arch='arm64' if platform.machine() in ('aarch64','arm64') else 'x64'; "
            "u='https://nodejs.org/dist/v20.19.0/node-v20.19.0-linux-%s.tar.gz' % arch; "
            "p=pathlib.Path('.tooling/node.tar.gz'); p.parent.mkdir(parents=True, exist_ok=True); "
            "urllib.request.urlretrieve(u, p); "
            "d=pathlib.Path('.tooling/node'); "
            "(d).mkdir(parents=True, exist_ok=True); "
            "tf=tarfile.open(p, 'r:gz'); tf.extractall(path='.tooling'); tf.close(); "
            "src=pathlib.Path('.tooling/node-v20.19.0-linux-%s' % arch); "
            "import shutil; "
            "shutil.rmtree(d, ignore_errors=True); shutil.move(str(src), str(d))\" && "
            "export PATH=\"$PWD/.tooling/node/bin:$PATH\"; "
            "fi"
        )
        return f"{bootstrap_node} && {text}"

    def _append_runtime_report(self, role_name: str, records: list[dict]) -> None:
        report = self.output_dir / "agent_runtime_report.md"
        if report.exists() and report.stat().st_size > self.report_max_bytes:
            report.write_text("# Agent Runtime Report\n\n", encoding="utf-8")

        lines = [f"## {role_name}", ""]
        for idx, rec in enumerate(records, start=1):
            lines.append(f"- Step {idx}: {rec.get('type', 'unknown')} rc={rec.get('returncode', 'n/a')}")
            if rec.get("command"):
                lines.append(f"  - command: `{rec['command']}`")
            if rec.get("query"):
                lines.append(f"  - query: {rec['query']}")
            if rec.get("stderr"):
                lines.append(f"  - stderr: {rec['stderr'][:300]}")
            if rec.get("needs_input"):
                lines.append("  - needs_input: true")
                if rec.get("input_request_id"):
                    lines.append(f"  - input_request_id: {rec['input_request_id']}")
            if rec.get("error"):
                lines.append(f"  - error: {rec['error'][:300]}")
        lines.append("")

        with report.open("a", encoding="utf-8") as stream:
            if report.stat().st_size == 0:
                stream.write("# Agent Runtime Report\n\n")
            stream.write("\n".join(lines) + "\n")
