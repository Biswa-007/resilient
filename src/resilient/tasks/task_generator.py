"""Deterministic task generation utilities."""

from __future__ import annotations

import numpy as np

from resilient.core.configuration import TaskSetConfig
from resilient.environment.world import World
from resilient.tasks.task import Task


def _sample_free_point(
    rng: np.random.Generator,
    world: World,
    center: tuple[float, float] | None = None,
    spread: float = 12.0,
    margin: float = 2.0,
    max_attempts: int = 100,
) -> tuple[float, float]:
    for _ in range(max_attempts):
        if center is None:
            x = float(rng.uniform(margin, max(margin + 1e-3, world.width - margin)))
            y = float(rng.uniform(margin, max(margin + 1e-3, world.height - margin)))
        else:
            x = float(rng.normal(center[0], spread))
            y = float(rng.normal(center[1], spread))
            x, y = world.clamp(x, y)
        if not world.is_blocked(x, y, margin=0.5):
            return (x, y)
    return world.clamp(world.width * 0.5, world.height * 0.5)


def generate_tasks(
    config: TaskSetConfig,
    world: World,
    rng: np.random.Generator,
    *,
    capability_pool: list[str] | tuple[str, ...] = ("survey", "inspect", "manipulate"),
) -> list[Task]:
    """Generate a deterministic list of tasks matching ``config``."""
    if config.explicit_tasks is not None:
        return [
            Task(
                task_id=spec.task_id,
                position=world.clamp(*spec.position),
                priority=spec.priority,
                execution_cost=spec.execution_cost,
                required_capabilities=frozenset(spec.required_capabilities),
                estimated_duration=spec.estimated_duration,
                deadline=spec.deadline,
                zone_id=spec.zone_id,
                release_time=spec.release_time,
            )
            for spec in config.explicit_tasks
        ]

    centers: list[tuple[float, float]] = []
    if config.distribution in {"clustered", "mixed"}:
        n_clusters = max(2, min(5, config.count // 5 or 2))
        for _ in range(n_clusters):
            centers.append(_sample_free_point(rng, world))

    tasks: list[Task] = []
    pool = list(capability_pool)
    for idx in range(config.count):
        if config.distribution == "clustered" and centers or config.distribution == "mixed" and centers and idx % 2 == 0:
            c = centers[int(rng.integers(0, len(centers)))]
            pos = _sample_free_point(rng, world, center=c, spread=min(world.width, world.height) * 0.12)
        else:
            pos = _sample_free_point(rng, world)

        priority = round(float(rng.uniform(config.priority_min, config.priority_max)), 2)
        exec_cost = round(float(rng.uniform(config.cost_min, config.cost_max)), 2)
        req_caps: frozenset[str] = frozenset()
        if pool and float(rng.random()) < config.capability_prob:
            if config.require_single_capability or len(pool) == 1:
                req_caps = frozenset([pool[int(rng.integers(0, len(pool)))]])
            else:
                k = int(rng.integers(1, min(len(pool), 2) + 1))
                chosen = rng.choice(pool, size=k, replace=False)
                req_caps = frozenset(str(c) for c in chosen)

        deadline: int | None = None
        if config.deadline_fraction > 0.0 and float(rng.random()) < config.deadline_fraction:
            deadline = int(rng.integers(config.deadline_min, config.deadline_max + 1))

        zones = world.zones_at(pos[0], pos[1])
        zone_id = zones[0].zone_id if zones else None

        tasks.append(
            Task(
                task_id=f"t{idx}",
                position=pos,
                priority=priority,
                execution_cost=exec_cost,
                required_capabilities=req_caps,
                estimated_duration=exec_cost,
                deadline=deadline,
                zone_id=zone_id,
            )
        )
    return tasks

