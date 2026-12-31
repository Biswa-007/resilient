"""Performance benchmarks measuring actual CPU runtime and RSS memory."""

from __future__ import annotations

import resource
import time

import pytest

from resilient.core.configuration import CoordinationAlgorithm
from resilient.core.simulation import SimulationEngine
from resilient.experiments.scenarios import build_scenario


@pytest.mark.performance
@pytest.mark.parametrize("num_robots", [5, 10, 20, 30])
def test_scaling_benchmark_cpu_and_memory(num_robots: int) -> None:
    """Measure real execution time & RSS for 5/10/20/30 robots (no fabricated claims)."""
    cfg = build_scenario(
        "scaling",
        seed=42,
        algorithm=CoordinationAlgorithm.CBBA,
        duration_ticks=200,
        num_robots=num_robots,
        num_tasks=num_robots * 3,
    )
    cfg.record_events = False
    t0 = time.perf_counter()
    eng = SimulationEngine(cfg)
    eng.run()
    elapsed = time.perf_counter() - t0
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    print(f"[BENCH] robots={num_robots} tasks={num_robots*3} ticks=200 time={elapsed:.3f}s max_rss={rss_mb:.1f}MB")
    assert eng.current_tick == 200
    assert rss_mb < 1024.0  # comfortable margin for 8 GB laptop

