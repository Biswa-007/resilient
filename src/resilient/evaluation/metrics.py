"""Mathematically documented evaluation metrics for RESILIENT runs."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from resilient.core.simulation import SimulationEngine


def jains_fairness_index(values: list[float] | list[int]) -> float | None:
    """Compute Jain's fairness index: ``(sum(x))^2 / (n * sum(x^2))``.

    Returns ``None`` when ``values`` is empty or all entries are zero (0/0 undefined).
    """
    if not values:
        return None
    arr = np.asarray(values, dtype=float)
    denom = len(arr) * float(np.sum(arr * arr))
    if denom == 0.0:
        return None
    return float((np.sum(arr) ** 2) / denom)


def _safe_ratio(num: float, den: float) -> float | None:
    if den == 0.0:
        return None
    return float(num / den)


def compute_run_metrics(
    engine: SimulationEngine,
    *,
    wall_time_seconds: float | None = None,
    peak_rss_mb: float | None = None,
) -> dict[str, Any]:
    """Extract complete evaluation metrics from a finished ``SimulationEngine``.

    Carefully distinguishes:
    - ``fd_fpr`` = FP / (FP + TN)  (False Positive Rate)
    - ``fd_fdr`` = FP / (TP + FP)  (False Discovery Rate)
    - ``fd_fnr`` = FN / (TP + FN)  (False Negative Rate)
    - ``false_failure_declaration_count`` = count of distinct wrong CONFIRMED_FAILED transitions
    """
    trace = engine.trace
    tm = engine.task_manager
    net = engine.network.stats
    total_tasks = len(tm)
    completed = tm.completed_tasks()
    expired = tm.expired_tasks()

    tcr = _safe_ratio(len(completed), total_tasks)
    per_robot_counts: dict[str, int] = {rid: 0 for rid in engine.robot_ids}
    for task in completed:
        if task.completed_by in per_robot_counts:
            per_robot_counts[task.completed_by] += 1
    counts_vec = [per_robot_counts[rid] for rid in engine.robot_ids]
    wl_mean = float(np.mean(counts_vec)) if counts_vec else 0.0
    wl_std: float | None = float(np.std(counts_vec, ddof=1)) if len(counts_vec) > 1 else None
    wl_cv = (wl_std / wl_mean) if (wl_std is not None and wl_mean > 0.0) else None
    jain = jains_fairness_index(counts_vec)

    alive_ids = [rid for rid in engine.robot_ids if not engine.robots[rid].is_failed()]
    alive_vec = [per_robot_counts[rid] for rid in alive_ids]
    wl_mean_alive: float | None = float(np.mean(alive_vec)) if alive_vec else None
    wl_std_alive: float | None = float(np.std(alive_vec, ddof=1)) if len(alive_vec) > 1 else None
    wl_cv_alive = (
        (wl_std_alive / wl_mean_alive)
        if (wl_std_alive is not None and wl_mean_alive is not None and wl_mean_alive > 0.0)
        else None
    )
    jain_alive = jains_fairness_index(alive_vec)

    gt_progress_sum = sum(t.progress for t in tm.all_tasks())
    total_work_units = trace.total_work_units
    wasted_work_units = max(0.0, total_work_units - gt_progress_sum)
    work_efficiency = _safe_ratio(gt_progress_sum, total_work_units)

    # Failure detection metrics (tick-pair confusion matrix)
    tp, fp, fn, tn = trace.fd_tp, trace.fd_fp, trace.fd_fn, trace.fd_tn
    fd_fpr = _safe_ratio(fp, fp + tn)
    fd_fdr = _safe_ratio(fp, tp + fp)
    fd_fnr = _safe_ratio(fn, tp + fn)
    fd_precision = _safe_ratio(tp, tp + fp)
    fd_recall = _safe_ratio(tp, tp + fn)

    # Incident-level detection delay & recovery detection time (exact set differences)
    det_delays: list[int] = []
    undetected_count = 0
    for inc in trace.failure_incidents:
        for _obs_id, conf_tick in inc.observer_confirmed_at.items():
            det_delays.append(max(0, conf_tick - inc.failure_tick))
        undetected_count += len(inc.expected_observers - set(inc.observer_confirmed_at))

    rec_delays: list[int] = []
    unrecovered_count = 0
    for rinc in trace.recovery_incidents:
        for _obs_id, rec_tick in rinc.observer_recovered_at.items():
            rec_delays.append(max(0, rec_tick - rinc.recovery_tick))
        unrecovered_count += len(rinc.affected_observers - set(rinc.observer_recovered_at))

    in_flight_msgs = engine.network.queue.in_flight_count
    in_flight_bytes = engine.network.queue.bytes_in_flight
    reachable_hops = max(0, net.total_sent - net.unreachable_attempts - in_flight_msgs)
    channel_hops = net.total_delivered + net.lost_channel + net.lost_ttl

    avg_consistency = (
        trace.consistency_sum / trace.consistency_samples
        if trace.consistency_samples > 0
        else None
    )

    pending_heal = len(trace.pending_tasks_at_last_heal)
    post_heal_recovery_rate = (
        min(1.0, trace.repaired_after_heal_completed / pending_heal)
        if pending_heal > 0
        else None
    )

    post_heal_conv_delay = (
        trace.post_heal_convergence_tick - trace.last_perturbation_heal_tick
        if (
            trace.post_heal_convergence_tick is not None
            and trace.last_perturbation_heal_tick is not None
        )
        else None
    )

    return {
        # Identifiers
        "scenario": engine.config.scenario_name,
        "seed": engine.config.seed,
        "config_hash": engine.config.config_hash(),
        "sim_config_hash": engine.config.sim_config_hash(),
        "algorithm": engine.config.coordination.algorithm.value,
        "detector": engine.config.failure_detection.detector.value,
        "indirect_liveness_mode": engine.config.failure_detection.indirect_liveness_mode,
        "never_heard_cap_unreachable": engine.config.failure_detection.never_heard_cap_unreachable,
        "reallocation_policy": engine.config.recovery.reallocation_policy,
        "loss_model": engine.config.communication.loss_model,
        "bernoulli_loss": engine.config.communication.bernoulli_loss,
        "topology": engine.config.communication.topology,
        "comm_range": engine.config.communication.comm_range,
        "k_neighbors": engine.config.communication.k_neighbors,
        "num_robots": len(engine.robot_ids),
        "num_tasks": total_tasks,
        "duration_ticks": engine.current_tick,
        # Mission performance
        "tasks_completed": len(completed),
        "tasks_expired": len(expired),
        "task_completion_rate": tcr,
        "mission_completion_time": trace.mission_completion_tick,
        "workload_mean": wl_mean,
        "workload_std": wl_std,
        "workload_cv": wl_cv,
        "workload_jain_fairness": jain,
        "workload_mean_alive": wl_mean_alive,
        "workload_std_alive": wl_std_alive,
        "workload_cv_alive": wl_cv_alive,
        "workload_jain_fairness_alive": jain_alive,
        "total_work_units": total_work_units,
        "wasted_work_units": wasted_work_units,
        "work_efficiency": work_efficiency,
        "tasks_per_robot": per_robot_counts,
        # Failure detection
        "fd_tp": tp,
        "fd_fp": fp,
        "fd_fn": fn,
        "fd_tn": tn,
        "fd_fpr": fd_fpr,
        "fd_fdr": fd_fdr,
        "fd_fnr": fd_fnr,
        "fd_precision": fd_precision,
        "fd_recall": fd_recall,
        "false_failure_declaration_count": trace.false_failure_declarations,
        "detection_delay_mean": float(np.mean(det_delays)) if det_delays else None,
        "detection_delay_median": float(np.median(det_delays)) if det_delays else None,
        "undetected_failure_observer_pairs": undetected_count,
        "unrecovered_observer_pairs": unrecovered_count,
        "recovery_detection_time_mean": float(np.mean(rec_delays)) if rec_delays else None,
        "recovery_detection_time_median": float(np.median(rec_delays)) if rec_delays else None,
        # Coordination
        "duplicate_assignment_events": trace.duplicate_assignment_events,
        "duplicate_assignment_episodes": trace.duplicate_assignment_episodes,
        "duplicate_assignment_ticks": trace.duplicate_assignment_ticks,
        "duplicate_completion_count": tm.duplicate_completion_count,
        "reassignment_count": trace.reassignment_events,
        "task_release_events": trace.task_release_events,
        "stale_yield_events": trace.stale_yield_events,
        "stale_yield_reconcile_same_epoch": trace.stale_yield_reconcile_same_epoch,
        "stale_yield_reconcile_same_epoch_active": trace.stale_yield_reconcile_same_epoch_active,
        "stale_yield_reconcile_higher_epoch": trace.stale_yield_reconcile_higher_epoch,
        "stale_yield_reconcile_release": trace.stale_yield_reconcile_release,
        "stale_yield_task_update_release": trace.stale_yield_task_update_release,
        "stale_yield_lease_renew_higher_epoch": trace.stale_yield_lease_renew_higher_epoch,
        "stale_yield_allocator_higher_epoch": trace.stale_yield_allocator_higher_epoch,
        "handoff_completed_events": trace.handoff_completed_events,
        "lease_expired_events": trace.lease_expired_events,
        "unique_lease_expirations": trace.unique_lease_expirations,
        "reconciliation_events": trace.reconciliation_events,
        "reconciliation_active_updates": trace.reconciliation_active_updates,
        "assignment_convergence_time": trace.convergence_tick,
        "post_heal_convergence_delay": post_heal_conv_delay,
        "assignment_consistency_mean": avg_consistency,
        "assignment_consistency_final": trace.final_consistency,
        # Communication (legacy + O3 conservation-exact metrics)
        "total_messages": net.total_sent,
        "messages_delivered": net.total_delivered,
        "messages_lost_total": net.total_lost,
        "messages_lost_channel": net.lost_channel,
        "messages_lost_partition": net.lost_partition,
        "messages_lost_partition_at_send": net.lost_partition_at_send,
        "messages_lost_partition_at_delivery": net.lost_partition_at_delivery,
        "messages_lost_bandwidth": net.lost_bandwidth,
        "messages_lost_range": net.lost_range,
        "messages_lost_ttl": net.lost_ttl,
        "messages_lost_sender_failed": net.lost_sender_failed,
        "messages_lost_receiver_failed": net.lost_receiver_failed,
        "messages_lost_receiver_failed_at_send": net.lost_receiver_failed_at_send,
        "messages_lost_receiver_failed_at_delivery": net.lost_receiver_failed_at_delivery,
        "radio_tx_count": net.radio_tx_count,
        "radio_tx_allowed": net.radio_tx_allowed,
        "radio_tx_bw_dropped": net.radio_tx_bw_dropped,
        "radio_tx_bytes": net.radio_tx_bytes,
        "radio_tx_allowed_bytes": net.radio_tx_allowed_bytes,
        "radio_tx_bw_dropped_bytes": net.radio_tx_bw_dropped_bytes,
        "enqueued_pair_hops": net.enqueued_pair_hops,
        "messages_in_flight_at_end": in_flight_msgs,
        "bytes_in_flight_at_end": in_flight_bytes,
        "unreachable_at_send": net.unreachable_at_send,
        "unreachable_attempts": net.unreachable_attempts,
        "delivery_ratio": net.delivery_ratio,
        "reachable_delivery_ratio": _safe_ratio(net.total_delivered, reachable_hops),
        "channel_delivery_ratio": _safe_ratio(net.total_delivered, channel_hops),
        "comm_overhead_msgs_per_task": _safe_ratio(net.total_sent, total_tasks),
        "comm_overhead_bytes_per_task": _safe_ratio(net.bytes_sent, total_tasks),
        "comm_overhead_radio_msgs_per_task": _safe_ratio(net.radio_tx_count, total_tasks),
        "comm_overhead_radio_bytes_per_task": _safe_ratio(net.radio_tx_bytes, total_tasks),
        "comm_overhead_delivered_bytes_per_task": _safe_ratio(net.bytes_delivered, total_tasks),
        "avg_delivery_latency": net.avg_latency,
        "p95_delivery_latency": net.p95_latency,
        "out_of_order_deliveries": net.out_of_order_deliveries,
        # Robustness (filled relative to matched baseline in aggregation)
        "post_reconnection_recovery_rate": post_heal_recovery_rate,
        # Resource measurements
        "wall_time_seconds": wall_time_seconds,
        "peak_rss_mb": peak_rss_mb,
    }


def compute_robustness_against_baseline(
    impaired_tcr: float | None,
    baseline_tcr: float | None,
) -> dict[str, float | None]:
    """Compute mission degradation and relative ratio vs a matched baseline."""
    if impaired_tcr is None or baseline_tcr is None:
        return {"mission_degradation": None, "completion_ratio_vs_baseline": None}
    if math.isnan(impaired_tcr) or math.isnan(baseline_tcr):
        return {"mission_degradation": None, "completion_ratio_vs_baseline": None}
    return {
        "mission_degradation": baseline_tcr - impaired_tcr,
        "completion_ratio_vs_baseline": (impaired_tcr / baseline_tcr) if baseline_tcr > 0.0 else None,
    }

