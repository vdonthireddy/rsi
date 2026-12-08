"""Easy-to-understand Password Strength Validator task with user-configurable options and 20-step RSI."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

from rsi_demo.evaluator import CaseFailure, EvaluationReport
from rsi_demo.proposer import Proposal
from rsi_demo.tasks import TaskSpec


PASSWORD_TASK_DIR_REL = Path("runs") / "custom_tasks" / "password_validator"

BASELINE_PASSWORD_CODE = '''"""Password strength validator (v0 baseline)."""

SOLVER_VERSION = "v0-naive-length"


def validate_password(password: str) -> dict:
    """Validate password strength and return {valid: bool, failed_rules: list[str]}."""
    if not isinstance(password, str):
        return {"valid": False, "failed_rules": ["not_a_string"]}
    failed: list[str] = []
    if len(password) < 8:
        failed.append("min_length")
    return {"valid": len(failed) == 0, "failed_rules": sorted(failed)}
'''


@dataclass(frozen=True)
class PasswordStrengthOptions:
    min_length: int = 8
    require_uppercase: bool = True
    require_lowercase: bool = True
    require_digit: bool = True
    require_special: bool = True
    disallow_spaces: bool = True
    disallow_common: bool = True
    disallow_repeats: bool = True
    require_two_specials: bool = False
    disallow_sequential: bool = False

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "PasswordStrengthOptions":
        if not raw:
            return cls()
        return cls(
            min_length=max(6, min(32, int(raw.get("min_length", 8)))),
            require_uppercase=bool(raw.get("require_uppercase", True)),
            require_lowercase=bool(raw.get("require_lowercase", True)),
            require_digit=bool(raw.get("require_digit", True)),
            require_special=bool(raw.get("require_special", True)),
            disallow_spaces=bool(raw.get("disallow_spaces", True)),
            disallow_common=bool(raw.get("disallow_common", True)),
            disallow_repeats=bool(raw.get("disallow_repeats", True)),
            require_two_specials=bool(raw.get("require_two_specials", False)),
            disallow_sequential=bool(raw.get("disallow_sequential", False)),
        )


def _reference_validate(password: str, opts: PasswordStrengthOptions) -> dict[str, Any]:
    if not isinstance(password, str):
        return {"valid": False, "failed_rules": ["not_a_string"]}

    failed: list[str] = []
    if len(password) < opts.min_length:
        failed.append("min_length")
    if opts.require_lowercase and not any("a" <= c <= "z" for c in password):
        failed.append("lowercase")
    if opts.require_uppercase and not any("A" <= c <= "Z" for c in password):
        failed.append("uppercase")
    if opts.require_digit and not any("0" <= c <= "9" for c in password):
        failed.append("digit")

    special_chars = set("!@#$%^&*()-_=+[]{};:,.<>?/\\|~`")
    special_count = sum(1 for c in password if c in special_chars)
    if opts.require_special and special_count < 1:
        failed.append("special_char")
    if opts.require_two_specials and special_count < 2:
        failed.append("two_special_chars")

    if opts.disallow_spaces and any(c.isspace() for c in password):
        failed.append("no_spaces")

    common_words = ("password", "123456", "qwerty", "admin", "letmein", "welcome")
    lower_pw = password.lower()
    if opts.disallow_common and any(w in lower_pw for w in common_words):
        failed.append("not_common")

    if opts.disallow_repeats:
        for i in range(len(password) - 2):
            if password[i] == password[i + 1] == password[i + 2]:
                failed.append("no_repeats")
                break

    if opts.disallow_sequential:
        sequences = ("0123", "1234", "2345", "3456", "4567", "5678", "6789", "abcd", "bcde", "cdef", "qwer", "asdf")
        if any(seq in lower_pw for seq in sequences):
            failed.append("no_sequential")

    return {"valid": len(failed) == 0, "failed_rules": sorted(failed)}


def build_password_test_cases(opts: PasswordStrengthOptions) -> list[dict[str, Any]]:
    """Build deterministic test cases tailored to the selected strength options."""
    samples: list[tuple[str, list[str], str]] = [
        ("too_short", ["min_length"], "Ab1!#"),
        ("all_lowercase", ["lowercase", "uppercase", "digit", "special"], "alllowercase12"),
        ("missing_uppercase", ["uppercase"], "strongpass1!#extra"),
        ("missing_lowercase", ["lowercase"], "STRONGPASS1!#EXTRA"),
        ("missing_digit", ["digit"], "StrongPass!#Extra"),
        ("missing_special", ["special"], "StrongPass12Extra"),
        ("contains_space", ["no_spaces"], "Strong Pass12!#Extra"),
        ("common_password", ["not_common"], "Password12!#Extra"),
        ("repeated_chars", ["no_repeats"], "Sssstrong12!#Extra"),
        ("one_special_only", ["two_special_chars"], "StrongPass12!Extra"),
        ("sequential_digits", ["no_sequential"], "Strong1234!#Extra"),
        ("sequential_letters", ["no_sequential"], "AbcdStrong9!#Extra"),
        ("strong_two_specials", ["valid"], "V3ry$ecure!Pass#99"),
        ("strong_long_passphrase", ["valid"], "Tr0ub4dor&3!Maple#88"),
    ]

    cases: list[dict[str, Any]] = []
    for case_id, tags, pw in samples:
        cases.append(
            {
                "case_id": case_id,
                "tags": tags,
                "input": pw,
                "expected": _reference_validate(pw, opts),
            }
        )
    return cases


_SUBPROCESS_PASSWORD_EVAL = r"""
import importlib.util
import json
import sys
import time
import traceback

solver_path, tests_path = sys.argv[1], sys.argv[2]

spec = importlib.util.spec_from_file_location("password_solver", solver_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

fn = getattr(mod, "validate_password")
solver_version = getattr(mod, "SOLVER_VERSION", "v0")
tests = json.loads(open(tests_path, "r", encoding="utf-8").read())

# Contract unit tests (structure & determinism)
unit_total = 4
unit_passed = 0
unit_errors = []

try:
    r1 = fn("")
    assert isinstance(r1, dict) and isinstance(r1.get("valid"), bool) and isinstance(r1.get("failed_rules"), list)
    assert r1["valid"] is False
    unit_passed += 1
except Exception as exc:
    unit_errors.append(f"empty_contract: {exc}")

try:
    r2 = fn("V3ry$ecure!Pass#99")
    assert isinstance(r2, dict) and isinstance(r2.get("valid"), bool) and isinstance(r2.get("failed_rules"), list)
    assert r2["valid"] == (len(r2["failed_rules"]) == 0)
    unit_passed += 1
except Exception as exc:
    unit_errors.append(f"valid_contract: {exc}")

try:
    r3 = fn("short")
    assert isinstance(r3, dict) and r3.get("valid") is False
    assert r3.get("failed_rules") == sorted(r3.get("failed_rules", []))
    unit_passed += 1
except Exception as exc:
    unit_errors.append(f"sorted_rules_contract: {exc}")

try:
    r4 = fn("Ab1!xyZw9@Qp")
    assert isinstance(r4, dict) and isinstance(r4.get("valid"), bool)
    unit_passed += 1
except Exception as exc:
    unit_errors.append(f"type_contract: {exc}")

# Strength benchmark cases
failures = []
passed = 0
latencies = []

for case in tests:
    cid = case["case_id"]
    tags = case["tags"]
    pw = case["input"]
    expected = case["expected"]
    t0 = time.perf_counter()
    try:
        actual = fn(pw)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)
        if (
            isinstance(actual, dict)
            and actual.get("valid") is expected["valid"]
            and sorted(actual.get("failed_rules", [])) == sorted(expected["failed_rules"])
        ):
            passed += 1
        else:
            failures.append({
                "case_id": cid,
                "tags": tags,
                "input_text": repr(pw),
                "expected": expected,
                "actual": actual if isinstance(actual, dict) else {"raw": repr(actual)},
                "score": 0.0,
                "error": f"Expected {expected}, got {actual}",
            })
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)
        failures.append({
            "case_id": cid,
            "tags": tags,
            "input_text": repr(pw),
            "expected": expected,
            "actual": None,
            "score": 0.0,
            "error": f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=2)}",
        })

total = len(tests)
pass_rate = (passed / total) if total else 0.0
ut_rate = unit_passed / unit_total
avg_lat = sum(latencies) / len(latencies) if latencies else 0.0
sorted_lat = sorted(latencies)
p95_lat = sorted_lat[int(0.95 * (len(sorted_lat) - 1))] if sorted_lat else 0.0
latency_bonus = max(0.0, min(1.0, 1.0 - (avg_lat / 50.0))) * 0.05
composite = round(0.75 * pass_rate + 0.20 * ut_rate + latency_bonus, 4)

print(json.dumps({
    "solver_version": str(solver_version),
    "total_cases": total,
    "cases_passed": passed,
    "case_pass_rate": round(pass_rate, 4),
    "accuracy": round(pass_rate, 4),
    "unit_tests_total": unit_total,
    "unit_tests_passed": unit_passed,
    "unit_test_pass_rate": round(ut_rate, 4),
    "avg_latency_ms": round(avg_lat, 3),
    "p95_latency_ms": round(p95_lat, 3),
    "composite_score": composite,
    "failures": failures,
    "unit_test_errors": unit_errors,
}))
"""


def evaluate_password_sandboxed(project_root: Path, timeout_seconds: float = 10.0) -> EvaluationReport:
    tdir = (project_root.resolve() / PASSWORD_TASK_DIR_REL).resolve()
    solver_path = tdir / "solver.py"
    tests_path = tdir / "tests.json"
    proc = subprocess.run(
        [sys.executable, "-c", _SUBPROCESS_PASSWORD_EVAL, str(solver_path), str(tests_path)],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Password evaluation failed: {proc.stderr.strip() or proc.stdout.strip()}")

    data = json.loads(proc.stdout.strip())
    failures = [
        CaseFailure(
            case_id=f["case_id"],
            tags=list(f["tags"]),
            input_text=f["input_text"],
            expected=f["expected"],
            actual=f["actual"],
            score=float(f["score"]),
            error=f["error"],
        )
        for f in data["failures"]
    ]
    return EvaluationReport(
        solver_version=data["solver_version"],
        accuracy=data["accuracy"],
        case_pass_rate=data["case_pass_rate"],
        cases_passed=data["cases_passed"],
        total_cases=data["total_cases"],
        unit_test_pass_rate=data["unit_test_pass_rate"],
        unit_tests_passed=data["unit_tests_passed"],
        unit_tests_total=data["unit_tests_total"],
        avg_latency_ms=data["avg_latency_ms"],
        p95_latency_ms=data["p95_latency_ms"],
        composite_score=data["composite_score"],
        failures=failures,
        unit_test_errors=data["unit_test_errors"],
    )


class PasswordProgressiveProposer:
    """20-step progressive proposer that incrementally strengthens password validation."""

    name = "password-progressive-20step"

    def __init__(self, options: PasswordStrengthOptions) -> None:
        self.opts = options

    def _render_solver(
        self,
        version: str,
        *,
        check_lowercase: bool = False,
        check_uppercase: bool = False,
        check_digit: bool = False,
        check_special: bool = False,
        check_two_specials: bool = False,
        check_spaces: bool = False,
        check_common: bool = False,
        check_repeats: bool = False,
        check_sequential: bool = False,
        extra_polish: bool = False,
    ) -> str:
        opts = self.opts
        lines = [
            '"""Password strength validator iteratively improved by RSI Foundry."""',
            "",
            f'SOLVER_VERSION = "{version}"',
            "",
            'SPECIAL_CHARS = set("!@#$%^&*()-_=+[]{};:,.<>?/\\\\|~`")',
            'COMMON_WORDS = ("password", "123456", "qwerty", "admin", "letmein", "welcome")',
            'SEQUENCES = ("0123", "1234", "2345", "3456", "4567", "5678", "6789", "abcd", "bcde", "cdef", "qwer", "asdf")',
            "",
            "",
            "def validate_password(password: str) -> dict:",
            '    """Validate password strength and return {valid: bool, failed_rules: list[str]}."""',
            "    if not isinstance(password, str):",
            '        return {"valid": False, "failed_rules": ["not_a_string"]}',
            "    failed: list[str] = []",
            f"    if len(password) < {opts.min_length}:",
            '        failed.append("min_length")',
        ]
        if check_lowercase and opts.require_lowercase:
            lines += [
                '    if not any("a" <= c <= "z" for c in password):',
                '        failed.append("lowercase")',
            ]
        if check_uppercase and opts.require_uppercase:
            lines += [
                '    if not any("A" <= c <= "Z" for c in password):',
                '        failed.append("uppercase")',
            ]
        if check_digit and opts.require_digit:
            lines += [
                '    if not any("0" <= c <= "9" for c in password):',
                '        failed.append("digit")',
            ]
        if check_special and opts.require_special:
            lines += [
                "    special_count = sum(1 for c in password if c in SPECIAL_CHARS)",
                "    if special_count < 1:",
                '        failed.append("special_char")',
            ]
            if check_two_specials and opts.require_two_specials:
                lines += [
                    "    if special_count < 2:",
                    '        failed.append("two_special_chars")',
                ]
        if check_spaces and opts.disallow_spaces:
            lines += [
                "    if any(c.isspace() for c in password):",
                '        failed.append("no_spaces")',
            ]
        if check_common and opts.disallow_common:
            lines += [
                "    lower_pw = password.lower()",
                "    if any(w in lower_pw for w in COMMON_WORDS):",
                '        failed.append("not_common")',
            ]
        if check_repeats and opts.disallow_repeats:
            lines += [
                "    for idx in range(len(password) - 2):",
                "        if password[idx] == password[idx + 1] == password[idx + 2]:",
                '            failed.append("no_repeats")',
                "            break",
            ]
        if check_sequential and opts.disallow_sequential:
            lines += [
                "    lower_seq = password.lower()",
                "    if any(seq in lower_seq for seq in SEQUENCES):",
                '        failed.append("no_sequential")',
            ]
        if extra_polish:
            lines += [
                "    # Deterministic sorted rule output",
            ]
        lines.append('    return {"valid": len(failed) == 0, "failed_rules": sorted(failed)}')
        lines.append("")
        return "\n".join(lines)

    def propose(
        self,
        cycle: int,
        current_source: str,
        report: EvaluationReport,
        history: list[dict[str, Any]],
    ) -> Proposal:
        # Intentional regression demo at cycle 5
        if cycle == 5:
            return Proposal(
                version_label="v5-bad-bool-shortcut",
                hypothesis="Try returning a simple boolean instead of failed_rules dict (regression demo).",
                rationale="Demonstrates contract unit test catching a breaking API change and rolling back.",
                target_failure_tags=("contract",),
                candidate_source='''SOLVER_VERSION = "v5-bad-bool-shortcut"
def validate_password(password: str) -> bool:
    return len(password) >= 8
''',
            )

        # Intentional AST guardrail demo at cycle 10
        if cycle == 10:
            return Proposal(
                version_label="v10-unsafe-os-import",
                hypothesis="Attempt to read system dictionary via os module (security guardrail demo).",
                rationale="Demonstrates pre-execution AST guardrail blocking disallowed imports.",
                target_failure_tags=("security",),
                candidate_source='''import os
SOLVER_VERSION = "v10-unsafe-os-import"
def validate_password(password: str) -> dict:
    return {"valid": bool(os.name), "failed_rules": []}
''',
            )

        # Progressive rule activation across up to 20 cycles
        flags = {
            "check_lowercase": cycle >= 1,
            "check_uppercase": cycle >= 2,
            "check_digit": cycle >= 3,
            "check_special": cycle >= 4,
            "check_spaces": cycle >= 6,
            "check_common": cycle >= 7,
            "check_repeats": cycle >= 8,
            "check_two_specials": cycle >= 9,
            "check_sequential": cycle >= 11,
            "extra_polish": cycle >= 12,
        }
        step_descriptions = {
            1: ("v1-add-lowercase", "Add lowercase character requirement.", ("lowercase",)),
            2: ("v2-add-uppercase", "Add uppercase character requirement.", ("uppercase",)),
            3: ("v3-add-digit", "Add numeric digit requirement.", ("digit",)),
            4: ("v4-add-special-char", "Add special character requirement.", ("special",)),
            6: ("v6-disallow-spaces", "Reject whitespace characters inside passwords.", ("no_spaces",)),
            7: ("v7-block-common-words", "Reject common dictionary passwords (password, 123456, etc.).", ("not_common",)),
            8: ("v8-block-repeats", "Reject 3+ consecutive identical characters.", ("no_repeats",)),
            9: ("v9-two-specials-option", "Enforce 2+ special characters when enabled.", ("two_special_chars",)),
            11: ("v11-block-sequences", "Reject keyboard/numeric sequences when enabled.", ("no_sequential",)),
        }
        label, hyp, tags = step_descriptions.get(
            cycle,
            (
                f"v{cycle}-refine-validation",
                f"Cycle {cycle}: Harden edge cases and verify all enabled strength rules.",
                tuple(sorted({t for f in report.failures for t in f.tags})) or ("hardening",),
            ),
        )
        return Proposal(
            version_label=label,
            hypothesis=hyp,
            rationale="Incrementally adds and validates password strength rules without breaking prior checks.",
            target_failure_tags=tags,
            candidate_source=self._render_solver(label, **flags),
        )


def build_password_task_spec(project_root: Path, raw_options: dict[str, Any] | None = None) -> tuple[TaskSpec, PasswordStrengthOptions]:
    opts = PasswordStrengthOptions.from_dict(raw_options)
    tdir = (project_root.resolve() / PASSWORD_TASK_DIR_REL).resolve()
    tdir.mkdir(parents=True, exist_ok=True)
    test_cases = build_password_test_cases(opts)

    (tdir / "baseline.py").write_text(BASELINE_PASSWORD_CODE, encoding="utf-8")
    (tdir / "solver.py").write_text(BASELINE_PASSWORD_CODE, encoding="utf-8")
    (tdir / "tests.json").write_text(json.dumps(test_cases, indent=2) + "\n", encoding="utf-8")
    (tdir / "options.json").write_text(json.dumps(asdict(opts), indent=2) + "\n", encoding="utf-8")

    spec = TaskSpec(
        name="password_validator",
        solver_rel_path=str(PASSWORD_TASK_DIR_REL / "solver.py"),
        baseline_rel_path=str(PASSWORD_TASK_DIR_REL / "baseline.py"),
        evaluator_rel_path="src/rsi_demo/password_task.py",
        unit_test_rel_path=str(PASSWORD_TASK_DIR_REL / "tests.json"),
        entrypoint="validate_password",
        evaluate_fn=evaluate_password_sandboxed,
        mock_proposer_factory=lambda: PasswordProgressiveProposer(opts),
    )
    return spec, opts
