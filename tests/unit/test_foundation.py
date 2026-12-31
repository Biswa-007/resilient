"""Unit tests for core config, events, environment, battery, robot state, and task lifecycle."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticValidationError

from resilient.agents.battery import BatteryModel
from resilient.agents.capabilities import capability_efficiency, has_required_capabilities
from resilient.agents.robot_state import (
    InvalidRobotTransitionError,
    OperationalState,
    validate_robot_transition,
)
from resilient.core.configuration import FailureDetectionConfig, SimulationConfig
from resilient.core.events import EventLog, EventType
from resilient.environment.obstacles import CircleObstacle, RectObstacle
from resilient.environment.world import World
from resilient.environment.zones import Zone, ZoneType
from resilient.tasks.task import Task
from resilient.tasks.task_state import InvalidTaskTransitionError, TaskState


@pytest.mark.unit
def test_config_validation_and_roundtrip(tmp_path: Path) -> None:
    cfg = SimulationConfig(seed=99, duration_ticks=300)
    h1 = cfg.config_hash()
    yaml_path = tmp_path / "cfg.yaml"
    json_path = tmp_path / "cfg.json"
    cfg.to_yaml(yaml_path)
    cfg.to_json(json_path)

    loaded_yaml = SimulationConfig.from_file(yaml_path)
    loaded_json = SimulationConfig.from_file(json_path)
    assert loaded_yaml.config_hash() == h1
    assert loaded_json.config_hash() == h1

    with pytest.raises(PydanticValidationError):
        FailureDetectionConfig(suspect_timeout=40, unreachable_timeout=20, confirmed_fail_timeout=60)

    with pytest.raises(PydanticValidationError):
        SimulationConfig(unknown_field=123)  # type: ignore[call-arg]


@pytest.mark.unit
def test_event_log_jsonl_roundtrip(tmp_path: Path) -> None:
    log = EventLog()
    log.record(0, EventType.SIM_START, data={"seed": 1})
    log.record(10, EventType.TASK_ASSIGNED, "t0", {"owner": "r1"})
    out = tmp_path / "events.jsonl"
    log.write_jsonl(out)
    reloaded = EventLog.read_jsonl(out)
    assert len(reloaded) == 2
    assert reloaded.events[1].entity_id == "t0"
    assert reloaded.events[1].event_type == EventType.TASK_ASSIGNED


@pytest.mark.unit
def test_world_obstacles_zones_and_astar_routing() -> None:
    wall = RectObstacle("w1", 40.0, 20.0, 50.0, 80.0)
    pillar = CircleObstacle("c1", 20.0, 20.0, 5.0)
    degraded = Zone("z1", ZoneType.COMM_DEGRADED, 10.0, 60.0, 30.0, 90.0, attenuation=0.5)
    dead = Zone("z2", ZoneType.COMM_DEAD_ZONE, 60.0, 60.0, 75.0, 75.0, attenuation=0.0)
    world = World(width=100.0, height=100.0, obstacles=[wall, pillar], zones=[degraded, dead], grid_resolution=5.0)

    assert not world.has_line_of_sight((20.0, 50.0), (70.0, 50.0))
    assert world.has_line_of_sight((5.0, 5.0), (80.0, 5.0))
    assert world.is_blocked(45.0, 50.0)
    assert world.is_blocked(20.0, 24.0)
    assert world.comm_attenuation_between((5.0, 75.0), (35.0, 75.0)) == pytest.approx(0.5)
    assert world.comm_attenuation_between((55.0, 65.0), (80.0, 65.0)) == pytest.approx(1.0)

    path = world.grid_map.find_path((25.0, 50.0), (65.0, 50.0))
    assert len(path) > 1
    for px, py in path:
        assert not wall.contains(px, py)


@pytest.mark.unit
def test_battery_and_capabilities() -> None:
    bat = BatteryModel(capacity=100.0, level=100.0, low_threshold_fraction=0.2)
    est = bat.estimate_task_cost(10.0, 10.0)
    assert bat.can_afford(est)
    bat.consume_move(100.0)
    bat.consume_work(1200.0)
    assert bat.is_depleted
    assert bat.is_low

    caps = frozenset({"survey", "inspect"})
    assert has_required_capabilities(caps, {"survey"})
    assert not has_required_capabilities(caps, {"manipulate"})
    assert capability_efficiency(caps, {"survey"}, specialist_bonus=0.1) == pytest.approx(1.1)
    assert capability_efficiency(caps, {"manipulate"}) == 0.0


@pytest.mark.unit
def test_robot_and_task_lifecycle_validation() -> None:
    validate_robot_transition(OperationalState.IDLE, OperationalState.ACTIVE)
    validate_robot_transition(OperationalState.ACTIVE, OperationalState.FAILED)
    with pytest.raises(InvalidRobotTransitionError):
        validate_robot_transition(OperationalState.FAILED, OperationalState.ACTIVE)

    task = Task(task_id="t0", position=(10.0, 10.0), priority=2.0, execution_cost=5.0)
    with pytest.raises(InvalidTaskTransitionError):
        task.complete("r0", tick=1)  # cannot jump UNASSIGNED -> COMPLETED

    task.assign("r0", tick=2, epoch=1)
    with pytest.raises(InvalidTaskTransitionError):
        task.assign("r1", tick=3, epoch=0)  # stale epoch rejected
    with pytest.raises(InvalidTaskTransitionError):
        task.advance(2.0, "r1", tick=4)  # wrong owner rejected

    assert task.advance(2.0, "r0", tick=4) is False
    assert task.state == TaskState.IN_PROGRESS
    assert task.advance(3.0, "r0", tick=5) is True
    assert task.state == TaskState.COMPLETED
    with pytest.raises(InvalidTaskTransitionError):
        task.release()  # terminal state cannot transition

