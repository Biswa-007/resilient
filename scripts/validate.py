#!/usr/bin/env python3
"""Canonical validation runner for RESILIENT (Ruff, Mypy, and full Pytest suite)."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class CheckResult:
    name: str
    command: list[str]
    returncode: int
    duration_s: float


def _run_step(name: str, command: list[str], cwd: Path) -> CheckResult:
    print(f"\n=== {name} ===")
    print(f"$ {' '.join(command)}")
    t0 = time.perf_counter()
    proc = subprocess.run(command, cwd=cwd, check=False)
    elapsed = time.perf_counter() - t0
    status = "PASS" if proc.returncode == 0 else f"FAIL (exit {proc.returncode})"
    print(f"--- {name}: {status} in {elapsed:.2f}s ---")
    return CheckResult(name=name, command=command, returncode=proc.returncode, duration_s=elapsed)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run RESILIENT canonical validation checks (ruff, mypy, pytest)."
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Skip @pytest.mark.performance benchmarks for faster local iteration.",
    )
    parser.add_argument(
        "--cov",
        action="store_true",
        help="Collect coverage metrics during pytest (adds tracing overhead to benchmarks).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    py = sys.executable

    pytest_cmd = [py, "-m", "pytest"]
    if args.fast:
        pytest_cmd.extend(["-m", "not performance"])
    if args.cov:
        pytest_cmd.extend(["--cov=resilient", "--cov-report=term-missing"])

    steps = [
        ("Ruff lint", [py, "-m", "ruff", "check", "src", "tests", "scripts"]),
        ("Mypy type check", [py, "-m", "mypy", "src"]),
        ("Pytest suite" + (" (fast)" if args.fast else " (full)"), pytest_cmd),
    ]

    results = [_run_step(name, cmd, REPO_ROOT) for name, cmd in steps]

    print("\n=== Validation Summary ===")
    failed = False
    for res in results:
        tag = "PASS" if res.returncode == 0 else f"FAIL({res.returncode})"
        print(f"  {tag:<8} {res.name:<24} {res.duration_s:6.2f}s")
        if res.returncode != 0:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

