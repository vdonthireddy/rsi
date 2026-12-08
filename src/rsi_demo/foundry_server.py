"""FastAPI + WebSocket backend for the RSI Foundry UI."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import threading
import time
from typing import Any
import uuid

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import uvicorn

from rsi_demo.custom_tasks import (
    CustomTaskDefinition,
    GenericLLMProposer,
    build_custom_task_spec,
    list_custom_tasks,
    load_custom_task,
    save_custom_task,
)
from rsi_demo.loop import run_rsi_loop
from rsi_demo.password_task import (
    BASELINE_PASSWORD_CODE,
    PasswordStrengthOptions,
    build_password_task_spec,
)
from rsi_demo.tasks import TASKS, build_proposer


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


BUILTIN_TASK_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "text_parser": {
        "title": "Semi-Structured Text Parser",
        "description": (
            "Extract normalized key-value records from messy JSON, Markdown fences, "
            "inline key=value pairs, comments, currency strings, quoted delimiters, and URLs."
        ),
    },
    "route_optimizer": {
        "title": "2D Delivery Route Optimizer",
        "description": (
            "Order delivery stops into a closed loop starting at the depot (stops[0]) "
            "to minimize total Euclidean travel distance."
        ),
    },
    "task_scheduler": {
        "title": "Deadline-Aware Job Scheduler",
        "description": (
            "Schedule jobs (job_id, duration_hours, deadline_hour) on a single machine "
            "to minimize total lateness."
        ),
    },
}


def _ensure_sample_custom_task() -> None:
    """Seed a sample custom task so users can try custom tasks offline immediately."""
    target = PROJECT_ROOT / "runs" / "custom_tasks" / "custom_buggy_cart_calculator" / "task.json"
    if target.exists():
        return
    save_custom_task(
        project_root=PROJECT_ROOT,
        task_id="custom_buggy_cart_calculator",
        name="Buggy Cart Calculator (Custom Demo)",
        description=(
            "Fix bugs in calculate_total(cart: dict) -> float: multiply item price by qty, "
            "apply discount_pct before tax_rate, handle empty carts, and round to 2 decimals."
        ),
        entrypoint="calculate_total",
        baseline_code='''"""Shopping cart total calculator (v0 buggy baseline)."""

SOLVER_VERSION = "v0-buggy-baseline"


def calculate_total(cart: dict) -> float:
    # Bug 1: ignores qty!
    # Bug 2: ignores discount_pct and tax_rate!
    items = cart.get("items", [])
    return round(sum(float(it["price"]) for it in items), 2)
''',
        test_cases=[
            {
                "case_id": "single_item",
                "tags": ["basic"],
                "input": {"items": [{"price": 10.0, "qty": 1}]},
                "expected": 10.0,
            },
            {
                "case_id": "multi_qty",
                "tags": ["quantity_bug"],
                "input": {"items": [{"price": 12.5, "qty": 3}]},
                "expected": 37.5,
            },
            {
                "case_id": "discount_and_tax",
                "tags": ["discount_bug", "tax_bug"],
                "input": {
                    "items": [{"price": 50.0, "qty": 2}],
                    "discount_pct": 10,
                    "tax_rate": 0.08,
                },
                "expected": 97.2,
            },
            {
                "case_id": "empty_cart",
                "tags": ["edge_cases"],
                "input": {"items": []},
                "expected": 0.0,
            },
        ],
    )


class RunCancelledError(RuntimeError):
    """Raised when the user stops an active run from the UI."""


@dataclass
class ActiveRunState:
    run_id: str
    task: str
    backend: str
    max_cycles: int
    step_delay_ms: int
    step_mode: bool
    status: str = "running"  # running | paused | completed | stopped | error
    events: list[dict[str, Any]] = field(default_factory=list)
    pause_event: threading.Event = field(default_factory=threading.Event)
    step_requested: bool = False
    stop_requested: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)
    subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = field(
        default_factory=list
    )

    def __post_init__(self) -> None:
        if not self.step_mode:
            self.pause_event.set()

    def push_event(self, event: dict[str, Any]) -> None:
        with self.lock:
            self.events.append(event)
            subs = list(self.subscribers)
        for loop, queue in subs:
            loop.call_soon_threadsafe(queue.put_nowait, event)

    def control_hook(self, stage: str, cycle: int) -> None:
        if self.stop_requested:
            raise RunCancelledError("Run stopped by user")

        if self.step_delay_ms > 0 and not self.step_mode:
            # Sleep in small increments so stop/pause remain responsive
            remaining = self.step_delay_ms / 1000.0
            while remaining > 0:
                if self.stop_requested:
                    raise RunCancelledError("Run stopped by user")
                time.sleep(min(0.05, remaining))
                remaining -= 0.05

        while True:
            if self.stop_requested:
                raise RunCancelledError("Run stopped by user")
            with self.lock:
                if self.step_requested:
                    self.step_requested = False
                    self.status = "paused" if self.step_mode else "running"
                    return
                is_paused = not self.pause_event.is_set()
            if not is_paused:
                return
            self.pause_event.wait(timeout=0.1)


_RUNS: dict[str, ActiveRunState] = {}
_RUNS_LOCK = threading.Lock()


class CustomTaskRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field(..., min_length=1)
    entrypoint: str = Field(default="solve", min_length=1, max_length=64)
    baseline_code: str = Field(..., min_length=1)
    test_cases: list[dict[str, Any]] = Field(..., min_length=1)


class StartRunRequest(BaseModel):
    task: str = "text_parser"
    backend: str = "mock"
    max_cycles: int = Field(default=5, ge=1, le=20)
    step_delay_ms: int = Field(default=450, ge=0, le=5000)
    step_mode: bool = False
    options: dict[str, Any] | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None


class ControlRequest(BaseModel):
    action: str  # pause | resume | step | stop


app = FastAPI(title="RSI Foundry API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    _ensure_sample_custom_task()


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/tasks")
def get_tasks() -> dict[str, Any]:
    _ensure_sample_custom_task()
    items: list[dict[str, Any]] = [
        {
            "id": "password_validator",
            "title": "Password Strength Validator (20-Step Interactive)",
            "description": (
                "Iteratively build and harden validate_password(password) -> dict across up to 20 steps "
                "using your selected strength rules (length, case, digits, specials, spaces, common words, repeats, sequences)."
            ),
            "entrypoint": "validate_password",
            "kind": "builtin",
            "baseline_code": BASELINE_PASSWORD_CODE,
            "supports_mock": True,
            "has_options": True,
            "default_cycles": 20,
        }
    ]
    for key, spec in TASKS.items():
        meta = BUILTIN_TASK_DESCRIPTIONS.get(key, {})
        baseline_path = PROJECT_ROOT / spec.baseline_rel_path
        items.append(
            {
                "id": key,
                "title": meta.get("title", key),
                "description": meta.get("description", ""),
                "entrypoint": spec.entrypoint,
                "kind": "builtin",
                "baseline_code": baseline_path.read_text(encoding="utf-8"),
                "supports_mock": True,
            }
        )
    for custom in list_custom_tasks(PROJECT_ROOT):
        items.append(
            {
                "id": custom.task_id,
                "title": custom.name,
                "description": custom.description,
                "entrypoint": custom.entrypoint,
                "kind": "custom",
                "baseline_code": custom.baseline_code,
                "test_cases": custom.test_cases,
                "supports_mock": custom.task_id == "custom_buggy_cart_calculator",
            }
        )
    return {"tasks": items}


@app.post("/api/tasks/custom")
def create_custom_task(req: CustomTaskRequest) -> dict[str, Any]:
    saved = save_custom_task(
        project_root=PROJECT_ROOT,
        name=req.name,
        description=req.description,
        entrypoint=req.entrypoint,
        baseline_code=req.baseline_code,
        test_cases=req.test_cases,
    )
    return {
        "task": {
            "id": saved.task_id,
            "title": saved.name,
            "description": saved.description,
            "entrypoint": saved.entrypoint,
            "kind": "custom",
            "baseline_code": saved.baseline_code,
            "test_cases": saved.test_cases,
            "supports_mock": False,
        }
    }


@app.get("/api/runs")
def list_runs() -> dict[str, Any]:
    runs_dir = PROJECT_ROOT / "runs"
    summaries: list[dict[str, Any]] = []
    if runs_dir.exists():
        for child in sorted(runs_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            summary_file = child / "summary.json"
            if child.is_dir() and summary_file.exists():
                try:
                    summaries.append(json.loads(summary_file.read_text(encoding="utf-8")))
                except Exception:
                    continue
    return {"runs": summaries[:20]}


def _resolve_llm_base_url(raw_url: str | None) -> str | None:
    if not raw_url:
        return None
    if os.environ.get("RSI_IN_DOCKER") == "1":
        return (
            raw_url.replace("://127.0.0.1:", "://host.docker.internal:")
            .replace("://localhost:", "://host.docker.internal:")
        )
    return raw_url


@app.post("/api/runs/start")
def start_run(req: StartRunRequest) -> dict[str, Any]:
    run_id = f"foundry-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    task_spec_override = None
    proposer = None
    resolved_base_url = _resolve_llm_base_url(req.llm_base_url)

    if req.task == "password_validator":
        spec, opts = build_password_task_spec(PROJECT_ROOT, req.options)
        task_spec_override = spec
        if req.backend == "llm":
            try:
                proposer = GenericLLMProposer(
                    task_name="password_validator",
                    task_description=(
                        f"Implement validate_password(password: str) -> {{'valid': bool, 'failed_rules': list[str]}} "
                        f"enforcing options: {opts}"
                    ),
                    entrypoint=spec.entrypoint,
                    api_key=req.llm_api_key,
                    base_url=resolved_base_url,
                    model=req.llm_model,
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"{exc} Click the gear icon next to Backend to enter your API key, or switch Backend to 'Mock (Offline Demo)'.",
                ) from exc
        else:
            proposer = spec.mock_proposer_factory()
    elif req.task in TASKS:
        if req.backend == "llm":
            spec = TASKS[req.task]
            meta = BUILTIN_TASK_DESCRIPTIONS.get(req.task, {})
            try:
                proposer = GenericLLMProposer(
                    task_name=req.task,
                    task_description=meta.get("description", req.task),
                    entrypoint=spec.entrypoint,
                    api_key=req.llm_api_key,
                    base_url=resolved_base_url,
                    model=req.llm_model,
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"{exc} Click the gear icon next to Backend to enter your API key, or switch Backend to 'Mock (Offline Demo)'.",
                ) from exc
        else:
            proposer = build_proposer(req.task, "mock")
    else:
        try:
            custom: CustomTaskDefinition = load_custom_task(PROJECT_ROOT, req.task)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        task_spec_override = build_custom_task_spec(custom)
        if req.backend == "llm":
            try:
                proposer = GenericLLMProposer(
                    task_name=custom.name,
                    task_description=custom.description,
                    entrypoint=custom.entrypoint,
                    api_key=req.llm_api_key,
                    base_url=resolved_base_url,
                    model=req.llm_model,
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"{exc} Click the gear icon next to Backend to enter your API key, or switch Backend to 'Mock (Offline Demo)'.",
                ) from exc
        else:
            proposer = task_spec_override.mock_proposer_factory()

    state = ActiveRunState(
        run_id=run_id,
        task=req.task,
        backend=req.backend,
        max_cycles=req.max_cycles,
        step_delay_ms=req.step_delay_ms,
        step_mode=req.step_mode,
        status="paused" if req.step_mode else "running",
    )
    with _RUNS_LOCK:
        _RUNS[run_id] = state

    def _worker() -> None:
        try:
            run_rsi_loop(
                project_root=PROJECT_ROOT,
                max_cycles=req.max_cycles,
                proposer=proposer,
                run_id=run_id,
                reset_to_baseline=True,
                task=req.task if task_spec_override is None else "text_parser",
                task_spec_override=task_spec_override,
                event_callback=state.push_event,
                control_hook=state.control_hook,
                stop_on_perfect_score=True,
            )
            with state.lock:
                state.status = "completed"
        except RunCancelledError:
            with state.lock:
                state.status = "stopped"
            state.push_event({"type": "run_stopped", "ts": time.time(), "run_id": run_id})
        except Exception as exc:  # noqa: BLE001
            with state.lock:
                state.status = "error"
            state.push_event(
                {
                    "type": "run_error",
                    "ts": time.time(),
                    "run_id": run_id,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    thread = threading.Thread(target=_worker, daemon=True, name=f"rsi-{run_id}")
    thread.start()
    return {"run_id": run_id, "status": state.status}


@app.post("/api/runs/{run_id}/control")
def control_run(run_id: str, req: ControlRequest) -> dict[str, Any]:
    with _RUNS_LOCK:
        state = _RUNS.get(run_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")

    action = req.action.lower()
    with state.lock:
        if action == "pause":
            state.step_mode = False
            state.pause_event.clear()
            state.status = "paused"
        elif action == "resume":
            state.step_mode = False
            state.pause_event.set()
            state.status = "running"
        elif action == "step":
            state.step_mode = True
            state.step_requested = True
            state.pause_event.clear()
            state.status = "paused"
        elif action == "stop":
            state.stop_requested = True
            state.pause_event.set()
            state.status = "stopped"
        else:
            raise HTTPException(status_code=400, detail=f"Unknown control action: {action}")
        current_status = state.status

    state.push_event({"type": "control_updated", "ts": time.time(), "run_id": run_id, "status": current_status})
    return {"run_id": run_id, "status": current_status}


@app.websocket("/ws/runs/{run_id}")
async def ws_run_events(websocket: WebSocket, run_id: str) -> None:
    await websocket.accept()
    with _RUNS_LOCK:
        state = _RUNS.get(run_id)
    if state is None:
        await websocket.send_json({"type": "run_error", "error": f"Unknown run '{run_id}'"})
        await websocket.close()
        return

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    with state.lock:
        backlog = list(state.events)
        state.subscribers.append((loop, queue))

    try:
        for ev in backlog:
            await websocket.send_json(ev)
        while True:
            ev = await queue.get()
            await websocket.send_json(ev)
    except WebSocketDisconnect:
        pass
    finally:
        with state.lock:
            state.subscribers = [s for s in state.subscribers if s[1] is not queue]


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")


def main() -> None:
    host = os.environ.get("RSI_HOST", "127.0.0.1")
    port = int(os.environ.get("RSI_PORT", "8420"))
    uvicorn.run("rsi_demo.foundry_server:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
