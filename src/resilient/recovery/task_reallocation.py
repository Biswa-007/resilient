"""Task reallocation policies balancing disruption against stall time."""

from __future__ import annotations

from dataclasses import dataclass

from resilient.fault_detection.suspicion_state import SuspicionState
from resilient.recovery.task_lease import LeaseManager


@dataclass(frozen=True, slots=True)
class ReallocationDecision:
    """Decision on whether to release a peer's assigned task for re-auction."""

    should_release: bool
    reason: str


class TaskReallocationPolicy:
    """Evaluates whether an unreachable/suspected/failed peer's task should be reassigned."""

    VALID_POLICIES = frozenset(
        {
            "immediate_on_suspect",
            "wait_until_confirmed",
            "lease_expiry",
            "conservative_hold",
        }
    )

    def __init__(self, policy: str = "wait_until_confirmed") -> None:
        if policy not in self.VALID_POLICIES:
            raise ValueError(f"Unknown reallocation policy: {policy}")
        self.policy = policy

    def should_reallocate(
        self,
        *,
        task_id: str,
        owner_state: SuspicionState,
        lease_manager: LeaseManager,
        current_tick: int,
        task_deadline: int | None = None,
    ) -> ReallocationDecision:
        if owner_state in {SuspicionState.HEALTHY, SuspicionState.RECOVERED}:
            return ReallocationDecision(False, "owner_healthy")

        if self.policy == "immediate_on_suspect":
            if owner_state in {
                SuspicionState.SUSPECTED,
                SuspicionState.UNREACHABLE,
                SuspicionState.CONFIRMED_FAILED,
            }:
                return ReallocationDecision(True, f"immediate_on_{owner_state.value.lower()}")
            return ReallocationDecision(False, "not_suspected")

        if self.policy == "wait_until_confirmed":
            if owner_state == SuspicionState.CONFIRMED_FAILED:
                return ReallocationDecision(True, "owner_confirmed_failed")
            return ReallocationDecision(False, f"holding_while_{owner_state.value.lower()}")

        if self.policy == "lease_expiry":
            if owner_state == SuspicionState.CONFIRMED_FAILED:
                return ReallocationDecision(True, "owner_confirmed_failed")
            if lease_manager.is_expired(task_id, current_tick):
                return ReallocationDecision(True, "lease_expired")
            return ReallocationDecision(False, "lease_still_valid")

        # conservative_hold: only release on CONFIRMED_FAILED or imminent deadline risk
        if owner_state == SuspicionState.CONFIRMED_FAILED:
            return ReallocationDecision(True, "conservative_confirmed_failed")
        if task_deadline is not None and task_deadline - current_tick <= 30:
            return ReallocationDecision(True, "deadline_imminent")
        return ReallocationDecision(False, f"conservative_hold_{owner_state.value.lower()}")

