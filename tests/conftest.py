"""Shared test fixtures for RESILIENT."""

from __future__ import annotations

import pytest

from resilient.agents.battery import BatteryModel
from resilient.core.configuration import (
    CoordinationAlgorithm,
    FailureDetectorType,
    SimulationConfig,
)
from resilient.experiments.scenarios import build_scenario


@pytest.fixture
def default_battery() -> BatteryModel:
    return BatteryModel(capacity=200.0, level=200.0)


@pytest.fixture
def small_cbba_config() -> SimulationConfig:
    return build_scenario(
        "baseline",
        seed=7,
        algorithm=CoordinationAlgorithm.CBBA,
        detector=FailureDetectorType.FIXED,
        duration_ticks=250,
        num_robots=5,
        num_tasks=12,
    )

