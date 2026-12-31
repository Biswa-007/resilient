"""Epoch-numbered temporary task leases and renewal tracking."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class TaskLease:
    """Temporary lease authorizing ``holder_id`` to execute ``task_id`` under ``epoch``."""

    task_id: str
    holder_id: str
    epoch: int
    granted_tick: int
    expires_at: int
    last_renewed_tick: int

    def is_expired(self, current_tick: int, grace_period: int = 0) -> bool:
        return current_tick > self.expires_at + max(0, grace_period)


class LeaseManager:
    """Tracks local leases held by self and leases known to be held by peers.

    Note: As documented in ``docs/FAILURE_MODEL.md``, a lease alone cannot prevent
    split-brain execution when an isolated robot continues working locally; it
    must be paired with explicit post-reconnection reconciliation.
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        lease_duration: int = 45,
        renew_interval: int = 15,
        grace_period: int = 10,
    ) -> None:
        self.enabled = enabled
        self.lease_duration = lease_duration
        self.renew_interval = renew_interval
        self.grace_period = grace_period
        self.leases: dict[str, TaskLease] = {}

    def grant_or_renew(
        self,
        task_id: str,
        holder_id: str,
        epoch: int,
        tick: int,
    ) -> TaskLease:
        """Grant or renew a lease relative to ``tick`` (issuance time for remote renewals).

        ``last_renewed_tick`` and ``expires_at`` advance monotonically so delayed
        out-of-order renewals cannot regress renewal timestamps or shorten a lease.
        Callers handling remote ``LEASE_RENEW`` messages must check expiration
        against arrival time before calling this method.
        """
        existing = self.leases.get(task_id)
        if existing is not None and existing.epoch > epoch:
            return existing
        if (
            existing is not None
            and existing.holder_id == holder_id
            and existing.epoch == epoch
        ):
            existing.last_renewed_tick = max(existing.last_renewed_tick, tick)
            existing.expires_at = max(existing.expires_at, tick + self.lease_duration)
            return existing
        lease = TaskLease(
            task_id=task_id,
            holder_id=holder_id,
            epoch=epoch,
            granted_tick=tick,
            expires_at=tick + self.lease_duration,
            last_renewed_tick=tick,
        )
        self.leases[task_id] = lease
        return lease

    def needs_renewal(self, task_id: str, holder_id: str, tick: int) -> bool:
        if not self.enabled:
            return False
        lease = self.leases.get(task_id)
        if lease is None or lease.holder_id != holder_id:
            return True
        return tick - lease.last_renewed_tick >= self.renew_interval

    def is_expired(self, task_id: str, current_tick: int) -> bool:
        if not self.enabled:
            return False
        lease = self.leases.get(task_id)
        if lease is None:
            return False
        return lease.is_expired(current_tick, grace_period=self.grace_period)

    def remove(self, task_id: str) -> None:
        self.leases.pop(task_id, None)

    def reset(self) -> None:
        self.leases.clear()

