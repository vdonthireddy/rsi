"""Tests for RSI Foundry event streaming, custom tasks, and FastAPI server."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from rsi_demo.custom_tasks import (
    build_custom_task_spec,
    save_custom_task,
)
from rsi_demo.foundry_server import app
from rsi_demo.loop import run_rsi_loop
from rsi_demo.password_task import build_password_task_spec


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_loop_emits_live_events() -> None:
    events: list[dict] = []
    summary = run_rsi_loop(
        project_root=PROJECT_ROOT,
        max_cycles=2,
        run_id="test-foundry-events",
        task="text_parser",
        event_callback=events.append,
    )
    assert summary.cycles_executed == 2
    event_types = [e["type"] for e in events]
    assert "run_started" in event_types
    assert "baseline_evaluated" in event_types
    assert "proposal_generated" in event_types
    assert "guardrails_checked" in event_types
    assert "evaluation_completed" in event_types
    assert "gate_decided" in event_types
    assert "run_completed" in event_types


def test_custom_task_sandboxed_loop(tmp_path: Path) -> None:
    # Copy guardrails into tmp_path? No, run against PROJECT_ROOT with a temp task id
    custom = save_custom_task(
        project_root=PROJECT_ROOT,
        task_id="custom_buggy_cart_calculator",
        name="Buggy Cart Calculator (Custom Demo)",
        description="Fix cart calculator bugs.",
        entrypoint="calculate_total",
        baseline_code='''SOLVER_VERSION = "v0-buggy"
def calculate_total(cart: dict) -> float:
    return round(sum(float(it["price"]) for it in cart.get("items", [])), 2)
''',
        test_cases=[
            {"case_id": "single", "tags": ["basic"], "input": {"items": [{"price": 10.0, "qty": 1}]}, "expected": 10.0},
            {"case_id": "multi", "tags": ["quantity_bug"], "input": {"items": [{"price": 12.5, "qty": 3}]}, "expected": 37.5},
            {"case_id": "discount", "tags": ["discount_bug"], "input": {"items": [{"price": 50.0, "qty": 2}], "discount_pct": 10, "tax_rate": 0.08}, "expected": 97.2},
            {"case_id": "empty", "tags": ["edge_cases"], "input": {"items": []}, "expected": 0.0},
        ],
    )
    spec = build_custom_task_spec(custom)
    events: list[dict] = []
    summary = run_rsi_loop(
        project_root=PROJECT_ROOT,
        max_cycles=4,
        run_id="test-custom-cart",
        task_spec_override=spec,
        event_callback=events.append,
    )
    assert summary.final_accuracy == 1.0
    assert summary.accepted_cycles >= 1
    assert summary.rolled_back_cycles >= 1


def test_foundry_api_endpoints() -> None:
    client = TestClient(app)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    tasks_resp = client.get("/api/tasks")
    assert tasks_resp.status_code == 200
    task_ids = {t["id"] for t in tasks_resp.json()["tasks"]}
    assert {"password_validator", "text_parser", "route_optimizer", "task_scheduler"}.issubset(task_ids)


def test_password_validator_20_steps() -> None:
    spec, _ = build_password_task_spec(
        PROJECT_ROOT,
        {
            "min_length": 12,
            "require_uppercase": True,
            "require_lowercase": True,
            "require_digit": True,
            "require_special": True,
            "disallow_spaces": True,
            "disallow_common": True,
            "disallow_repeats": True,
            "require_two_specials": True,
            "disallow_sequential": True,
        },
    )
    summary = run_rsi_loop(
        project_root=PROJECT_ROOT,
        max_cycles=20,
        run_id="test-password-20",
        task_spec_override=spec,
        stop_on_perfect_score=True,
    )
    assert summary.cycles_executed == 11
    assert summary.final_score == 1.0
    assert summary.final_accuracy == 1.0
    assert summary.accepted_cycles >= 5
    assert summary.rolled_back_cycles >= 2
