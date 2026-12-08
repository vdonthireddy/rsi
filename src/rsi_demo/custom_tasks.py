"""Custom user-defined task support and generic LLM proposer for RSI Foundry."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
import urllib.error
import urllib.request

from rsi_demo.evaluator import CaseFailure, EvaluationReport
from rsi_demo.proposer import Proposal, Proposer
from rsi_demo.tasks import TaskSpec


CUSTOM_TASKS_DIR_REL = Path("runs") / "custom_tasks"


@dataclass(frozen=True)
class CustomTaskDefinition:
    """User-submitted task definition stored under runs/custom_tasks/<task_id>/."""

    task_id: str
    name: str
    description: str
    entrypoint: str
    baseline_code: str
    test_cases: list[dict[str, Any]]


_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


def slugify_task_id(name: str) -> str:
    slug = _SLUG_RE.sub("_", name.strip().lower()).strip("_-")
    return slug or "custom_task"


def custom_task_dir(project_root: Path, task_id: str) -> Path:
    root = project_root.resolve()
    target = (root / CUSTOM_TASKS_DIR_REL / task_id).resolve()
    if not target.is_relative_to(root / "runs"):
        raise ValueError(f"Invalid custom task id: {task_id}")
    return target


def save_custom_task(
    project_root: Path,
    name: str,
    description: str,
    entrypoint: str,
    baseline_code: str,
    test_cases: list[dict[str, Any]],
    task_id: str | None = None,
) -> CustomTaskDefinition:
    """Persist a custom task under runs/custom_tasks/<task_id>/."""
    resolved_id = task_id or f"custom_{slugify_task_id(name)}"
    tdir = custom_task_dir(project_root, resolved_id)
    tdir.mkdir(parents=True, exist_ok=True)

    meta = {
        "task_id": resolved_id,
        "name": name.strip() or resolved_id,
        "description": description.strip(),
        "entrypoint": entrypoint.strip() or "solve",
        "test_cases": test_cases,
    }
    (tdir / "task.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    (tdir / "tests.json").write_text(json.dumps(test_cases, indent=2) + "\n", encoding="utf-8")
    (tdir / "baseline.py").write_text(baseline_code, encoding="utf-8")
    (tdir / "solver.py").write_text(baseline_code, encoding="utf-8")

    return CustomTaskDefinition(
        task_id=resolved_id,
        name=meta["name"],
        description=meta["description"],
        entrypoint=meta["entrypoint"],
        baseline_code=baseline_code,
        test_cases=test_cases,
    )


def load_custom_task(project_root: Path, task_id: str) -> CustomTaskDefinition:
    tdir = custom_task_dir(project_root, task_id)
    meta_path = tdir / "task.json"
    if not meta_path.exists():
        raise ValueError(f"Unknown custom task '{task_id}'")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    baseline_code = (tdir / "baseline.py").read_text(encoding="utf-8")
    return CustomTaskDefinition(
        task_id=meta["task_id"],
        name=meta["name"],
        description=meta["description"],
        entrypoint=meta["entrypoint"],
        baseline_code=baseline_code,
        test_cases=meta["test_cases"],
    )


def list_custom_tasks(project_root: Path) -> list[CustomTaskDefinition]:
    base = (project_root.resolve() / CUSTOM_TASKS_DIR_REL).resolve()
    if not base.exists():
        return []
    items: list[CustomTaskDefinition] = []
    for child in sorted(base.iterdir()):
        if child.is_dir() and (child / "task.json").exists():
            try:
                items.append(load_custom_task(project_root, child.name))
            except Exception:
                continue
    return items


_SUBPROCESS_EVAL_SCRIPT = r"""
import importlib.util
import json
import sys
import time
import traceback

solver_path, tests_path, entrypoint = sys.argv[1], sys.argv[2], sys.argv[3]

spec = importlib.util.spec_from_file_location("custom_solver", solver_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

fn = getattr(mod, entrypoint)
solver_version = getattr(mod, "SOLVER_VERSION", "custom-v0")
tests = json.loads(open(tests_path, "r", encoding="utf-8").read())

failures = []
passed = 0
latencies = []

for idx, case in enumerate(tests):
    case_id = str(case.get("case_id", f"case_{idx + 1}"))
    tags = tuple(case.get("tags", ["custom"]))
    inp = case.get("input")
    expected = case.get("expected")
    t0 = time.perf_counter()
    try:
        if isinstance(inp, dict) and "__args__" in inp:
            actual = fn(*inp["__args__"], **inp.get("__kwargs__", {}))
        else:
            actual = fn(inp)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)
        if actual == expected and type(actual) is type(expected):
            passed += 1
        else:
            failures.append({
                "case_id": case_id,
                "tags": list(tags),
                "input_text": json.dumps(inp),
                "expected": expected if isinstance(expected, dict) else {"value": expected},
                "actual": actual if isinstance(actual, dict) else {"value": actual},
                "case_score": 0.0,
                "error": f"Expected {expected!r}, got {actual!r}",
            })
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)
        failures.append({
            "case_id": case_id,
            "tags": list(tags),
            "input_text": json.dumps(inp),
            "expected": expected if isinstance(expected, dict) else {"value": expected},
            "actual": None,
            "case_score": 0.0,
            "error": f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}",
        })

total = len(tests)
pass_rate = (passed / total) if total else 0.0
avg_lat = sum(latencies) / len(latencies) if latencies else 0.0
sorted_lat = sorted(latencies)
p95_lat = sorted_lat[int(0.95 * (len(sorted_lat) - 1))] if sorted_lat else 0.0
latency_bonus = max(0.0, min(1.0, 1.0 - (avg_lat / 50.0))) * 0.05
composite = round(0.85 * pass_rate + 0.10 * pass_rate + latency_bonus, 4)

print(json.dumps({
    "solver_version": str(solver_version),
    "total_cases": total,
    "cases_passed": passed,
    "case_pass_rate": round(pass_rate, 4),
    "accuracy": round(pass_rate, 4),
    "unit_tests_total": total,
    "unit_tests_passed": passed,
    "unit_test_pass_rate": 1.0 if passed == total else round(pass_rate, 4),
    "avg_latency_ms": round(avg_lat, 3),
    "p95_latency_ms": round(p95_lat, 3),
    "composite_score": composite,
    "failures": failures,
}))
"""


def evaluate_custom_task_sandboxed(
    project_root: Path,
    task_id: str,
    entrypoint: str,
    timeout_seconds: float = 10.0,
) -> EvaluationReport:
    """Run a custom task's solver against its locked tests.json in a fresh subprocess."""
    tdir = custom_task_dir(project_root, task_id)
    solver_path = tdir / "solver.py"
    tests_path = tdir / "tests.json"

    proc = subprocess.run(
        [sys.executable, "-c", _SUBPROCESS_EVAL_SCRIPT, str(solver_path), str(tests_path), entrypoint],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Custom evaluation subprocess failed: {proc.stderr.strip() or proc.stdout.strip()}")

    data = json.loads(proc.stdout.strip())
    failures = [
        CaseFailure(
            case_id=f["case_id"],
            tags=list(f["tags"]),
            input_text=f["input_text"],
            expected=f["expected"],
            actual=f["actual"],
            score=float(f["case_score"]),
            error=f["error"],
        )
        for f in data["failures"]
    ]
    return EvaluationReport(
        solver_version=data["solver_version"],
        total_cases=data["total_cases"],
        cases_passed=data["cases_passed"],
        case_pass_rate=data["case_pass_rate"],
        accuracy=data["accuracy"],
        unit_tests_total=data["unit_tests_total"],
        unit_tests_passed=data["unit_tests_passed"],
        unit_test_pass_rate=data["unit_test_pass_rate"],
        avg_latency_ms=data["avg_latency_ms"],
        p95_latency_ms=data["p95_latency_ms"],
        composite_score=data["composite_score"],
        failures=failures,
        unit_test_errors=[],
    )


class GenericLLMProposer:
    """Task-agnostic OpenAI-compatible LLM proposer for any Foundry task."""

    name = "llm-foundry"

    def __init__(
        self,
        task_name: str,
        task_description: str,
        entrypoint: str,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 45.0,
    ) -> None:
        self.task_name = task_name
        self.task_description = task_description
        self.entrypoint = entrypoint
        self.api_key = api_key or os.environ.get("RSI_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
        self.base_url = (
            base_url
            or os.environ.get("RSI_LLM_BASE_URL")
            or "http://127.0.0.1:11434/v1"
        ).rstrip("/")
        self.model = model or os.environ.get("RSI_LLM_MODEL") or "qwen3.8"
        self.timeout_seconds = timeout_seconds

        is_local = any(
            h in self.base_url for h in ("127.0.0.1", "localhost", "host.docker.internal", ":11434")
        )
        if not self.api_key:
            if is_local:
                self.api_key = "ollama"
            else:
                raise ValueError(
                    "LLM backend requires an API key (RSI_LLM_API_KEY, OPENAI_API_KEY, or UI config)."
                )
        self._is_local = is_local

    def propose(
        self,
        cycle: int,
        current_source: str,
        report: EvaluationReport,
        history: list[dict[str, Any]],
    ) -> Proposal:
        failure_preview = [
            {
                "case_id": f.case_id,
                "tags": f.tags,
                "input": f.input_text,
                "expected": f.expected,
                "actual": f.actual,
                "error": f.error,
            }
            for f in report.failures[:6]
        ]
        recent_history = [
            {
                "cycle": h.get("cycle"),
                "proposed_version": h.get("proposed_version"),
                "decision": h.get("decision"),
                "decision_reason": h.get("decision_reason"),
            }
            for h in history[-3:]
        ]
        prompt = (
            f"Task: {self.task_name}\n"
            f"Description: {self.task_description}\n"
            f"Required entrypoint: `def {self.entrypoint}(...)` and module constant `SOLVER_VERSION`.\n\n"
            "Constraints:\n"
            "- Only import from: __future__, collections, dataclasses, json, math, re, string, typing.\n"
            "- Never use eval, exec, open, os, sys, subprocess, getattr, globals, or dunder escapes.\n"
            "- Fix bugs revealed by failing test cases without breaking already passing cases.\n"
            "- Return ONLY valid JSON with keys: version_label, hypothesis, rationale, candidate_source.\n\n"
            f"Cycle: {cycle}\n"
            f"Current score={report.composite_score}, accuracy={report.accuracy}, "
            f"cases_passed={report.cases_passed}/{report.total_cases}\n"
            f"Recent history: {json.dumps(recent_history)}\n"
            f"Failing cases:\n{json.dumps(failure_preview, indent=2)}\n\n"
            f"Current solver code:\n```python\n{current_source}\n```"
        )

        payload = json.dumps(
            {
                "model": self.model,
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a careful Python engineer in an automated RSI Foundry. Output pure JSON only.",
                    },
                    {"role": "user", "content": prompt},
                ],
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            opener = (
                urllib.request.build_opener(urllib.request.ProxyHandler({}))
                if self._is_local
                else urllib.request.build_opener()
            )
            with opener.open(req, timeout=self.timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"LLM proposal request failed (HTTP {exc.code}): {err_body or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LLM proposal request failed: {exc}") from exc

        content = data["choices"][0]["message"]["content"].strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()
        parsed = json.loads(content)
        return Proposal(
            version_label=str(parsed.get("version_label", f"v{cycle}-llm")),
            hypothesis=str(parsed.get("hypothesis", "LLM-proposed fix")),
            rationale=str(parsed.get("rationale", "")),
            target_failure_tags=tuple(sorted({t for f in report.failures for t in f.tags})),
            candidate_source=str(parsed["candidate_source"]),
        )


def build_custom_task_spec(custom: CustomTaskDefinition) -> TaskSpec:
    """Wrap a CustomTaskDefinition into a TaskSpec compatible with run_rsi_loop."""
    rel_dir = CUSTOM_TASKS_DIR_REL / custom.task_id
    return TaskSpec(
        name=custom.task_id,
        solver_rel_path=str(rel_dir / "solver.py"),
        baseline_rel_path=str(rel_dir / "baseline.py"),
        evaluator_rel_path="src/rsi_demo/custom_tasks.py",
        unit_test_rel_path=str(rel_dir / "tests.json"),
        entrypoint=custom.entrypoint,
        evaluate_fn=lambda root, timeout: evaluate_custom_task_sandboxed(
            root, custom.task_id, custom.entrypoint, timeout
        ),
        mock_proposer_factory=lambda: _CustomFallbackProposer(custom),
    )


class _CustomFallbackProposer:
    """Offline fallback proposer for custom tasks when no LLM key is configured."""

    name = "custom-offline-fallback"

    def __init__(self, custom: CustomTaskDefinition) -> None:
        self.custom = custom

    def propose(
        self,
        cycle: int,
        current_source: str,
        report: EvaluationReport,
        history: list[dict[str, Any]],
    ) -> Proposal:
        # Built-in progressive bug-fix demo if the user uses the sample preset
        if self.custom.task_id == "custom_buggy_cart_calculator":
            return _buggy_cart_demo_proposal(cycle, current_source)
        raise ValueError(
            "Custom tasks require the LLM backend (set OPENAI_API_KEY / RSI_LLM_API_KEY or configure it in the UI)."
        )


def _buggy_cart_demo_proposal(cycle: int, current_source: str) -> Proposal:
    if cycle == 1:
        return Proposal(
            version_label="v1-fix-qty-multiply",
            hypothesis="Multiply unit price by quantity instead of summing price once.",
            rationale="Items with qty > 1 were undercounted.",
            target_failure_tags=("quantity_bug",),
            candidate_source='''"""Shopping cart total calculator."""

SOLVER_VERSION = "v1-fix-qty-multiply"


def calculate_total(cart: dict) -> float:
    items = cart.get("items", [])
    subtotal = sum(float(it["price"]) * int(it.get("qty", 1)) for it in items)
    return round(subtotal, 2)
''',
        )
    if cycle == 2:
        return Proposal(
            version_label="v2-apply-discount-and-tax",
            hypothesis="Apply percentage discount before tax and add tax_rate.",
            rationale="Discounts and tax_rate were ignored in v1.",
            target_failure_tags=("discount_bug", "tax_bug"),
            candidate_source='''"""Shopping cart total calculator."""

SOLVER_VERSION = "v2-apply-discount-and-tax"


def calculate_total(cart: dict) -> float:
    items = cart.get("items", [])
    subtotal = sum(float(it["price"]) * int(it.get("qty", 1)) for it in items)
    discount_pct = max(0.0, min(100.0, float(cart.get("discount_pct", 0.0))))
    discounted = subtotal * (1.0 - discount_pct / 100.0)
    tax_rate = max(0.0, float(cart.get("tax_rate", 0.0)))
    return round(discounted * (1.0 + tax_rate), 2)
''',
        )
    if cycle == 3:
        return Proposal(
            version_label="v3-bad-shipping-shortcut",
            hypothesis="Test flat $5 shipping fee on all orders (regression demo).",
            rationale="Demonstrates automatic rollback when a change breaks existing tests.",
            target_failure_tags=("shipping",),
            candidate_source='''"""Shopping cart total calculator."""

SOLVER_VERSION = "v3-bad-shipping-shortcut"


def calculate_total(cart: dict) -> float:
    items = cart.get("items", [])
    subtotal = sum(float(it["price"]) * int(it.get("qty", 1)) for it in items)
    return round(subtotal + 5.0, 2)
''',
        )
    return Proposal(
        version_label="v4-handle-empty-and-free-shipping",
        hypothesis="Preserve discount+tax and clamp negative/empty totals to 0.0.",
        rationale="Handles empty carts and edge-case rounding cleanly.",
        target_failure_tags=("edge_cases",),
        candidate_source='''"""Shopping cart total calculator."""

SOLVER_VERSION = "v4-handle-empty-and-free-shipping"


def calculate_total(cart: dict) -> float:
    items = cart.get("items", [])
    if not items:
        return 0.0
    subtotal = sum(max(0.0, float(it["price"])) * max(0, int(it.get("qty", 1))) for it in items)
    discount_pct = max(0.0, min(100.0, float(cart.get("discount_pct", 0.0))))
    discounted = subtotal * (1.0 - discount_pct / 100.0)
    tax_rate = max(0.0, float(cart.get("tax_rate", 0.0)))
    return round(discounted * (1.0 + tax_rate), 2)
''',
    )
