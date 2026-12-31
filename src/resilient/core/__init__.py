"""Core simulation framework exports.

``SimulationEngine`` is lazily imported via PEP 562 ``__getattr__`` so importing
foundation modules (e.g. ``resilient.core.configuration``) never creates import cycles.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from resilient.core.configuration import (
    CommunicationConfig,
    CoordinationAlgorithm,
    CoordinationConfig,
    CostFunctionConfig,
    FailureDetectionConfig,
    FailureDetectorType,
    FaultEventSpec,
    FaultEventType,
    ObstacleSpec,
    RecoveryConfig,
    RobotSpec,
    RobotTeamConfig,
    SimulationConfig,
    TaskSetConfig,
    TaskSpec,
    WorldConfig,
    ZoneSpec,
)
from resilient.core.events import EventLog, EventType, SimulationEvent
from resilient.core.scheduler import DiscreteScheduler
from resilient.core.state import (
    FailureIncident,
    NetworkSnapshot,
    RecoveryIncident,
    RobotSnapshot,
    SimulationSnapshot,
    SimulationTrace,
    TaskSnapshot,
)

if TYPE_CHECKING:
    from resilient.core.simulation import SimulationEngine

__all__ = [
    "CommunicationConfig",
    "CoordinationAlgorithm",
    "CoordinationConfig",
    "CostFunctionConfig",
    "DiscreteScheduler",
    "EventLog",
    "EventType",
    "FailureDetectionConfig",
    "FailureDetectorType",
    "FailureIncident",
    "FaultEventSpec",
    "FaultEventType",
    "NetworkSnapshot",
    "ObstacleSpec",
    "RecoveryConfig",
    "RecoveryIncident",
    "RobotSnapshot",
    "RobotSpec",
    "RobotTeamConfig",
    "SimulationConfig",
    "SimulationEngine",
    "SimulationEvent",
    "SimulationSnapshot",
    "SimulationTrace",
    "TaskSetConfig",
    "TaskSnapshot",
    "TaskSpec",
    "WorldConfig",
    "ZoneSpec",
]


def __getattr__(name: str) -> Any:
    if name == "SimulationEngine":
        from resilient.core.simulation import SimulationEngine

        return SimulationEngine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
