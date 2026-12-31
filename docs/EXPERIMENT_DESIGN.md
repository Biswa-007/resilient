# Experiment Design and Evaluation Metrics

## 1. Reproducibility Protocol

- Every trial is uniquely specified by `(config_snapshot, master_seed)`.
- `SeedManager` uses `numpy.random.SeedSequence` with distinct integer domain indices to produce independent child RNGs per subsystem.
- Every batch run saves:
  - `manifest.json` (timestamp, python/package versions, git commit if available, config hash)
  - `results.csv` (one row per completed `(scenario, algorithm, detector, param, seed)` trial)
  - per-trial optional `metadata.json`, `config.yaml`, `events.jsonl`
- Trials execute **sequentially** to fit comfortably within 8 GB RAM (target < 250 MB peak RSS for standard runs).

## 2. Built-In Experimental Scenarios (A–H)

| ID | Scenario | Purpose | Default Parameters |
|---|---|---|---|
| A | `baseline` | Reference mission with perfect comms and zero faults | 10 robots, 30 tasks, 1000 ticks, loss = 0 |
| B | `random_packet_loss` | Sweep independent Bernoulli packet loss | `p` in `{0.0, 0.1, 0.2, 0.3, 0.5, 0.7}` |
| C | `bursty_packet_loss` | Correlated Gilbert-Elliott bursty channels | configurable `(p_gb, p_bg, eps_g, eps_b)` |
| D | `temporary_disconnection` | Single robot (`r3`) isolated while remaining operational, then reconnected | isolation `[150, 450]` ticks |
| E | `permanent_failure` | One or more robots permanently stop mid-mission | failure at tick `200` |
| F | `network_partition` | Team splits into disconnected groups mid-mission | split `[150, 1000]` (stays split) |
| G | `reconnection` | Partition splits mid-mission, then heals and reconciles | split `[150, 500]`, heal at `500` |
| H | `scaling` | Runtime, memory, overhead across team sizes | `(5,15)`, `(10,30)`, `(20,60)`, `(30,90)` |

## 3. Exact Mathematical Definitions of Metrics

### Mission Performance
- **Task Completion Rate**:
  $$\text{TCR} = \frac{|\mathcal{T}_{\text{completed}}|}{|\mathcal{T}_{\text{total}}|}$$
- **Mission Completion Time** ($\text{MCT}$): Earliest tick $t$ such that all non-expired tasks are completed; `None`/`NaN` (right-censored) if mission incomplete at horizon $T$.
- **Tasks Completed per Robot**: $c_i$ for each robot $i$.
- **Workload Distribution**: Sample std $\sigma_c$, coefficient of variation $\sigma_c / \bar{c}$, and Jain's fairness index:
  $$J(c) = \frac{(\sum_i c_i)^2}{N \sum_i c_i^2}$$

### Failure Detection (Strict Terminology Distinction)

Evaluated over every observer–target ordered pair $(i, k)$ with $i \neq k$, where observer $i$ is alive (`FAILED` observers excluded):

Let ground truth at tick $t$ (or incident window) be:
- `actual_failed(k, t)`: True iff robot $k$ is physically in ground-truth `FAILED` state.
- `declared_failed(i, k, t)`: True iff observer $i$ currently classifies $k$ as `CONFIRMED_FAILED`.

We evaluate at **tick-pair level** (and also report **incident-level** counts separately so researchers never conflate them!):
- $TP = \sum \mathbb{I}[\text{declared\_failed} \land \text{actual\_failed}]$
- $FP = \sum \mathbb{I}[\text{declared\_failed} \land \neg \text{actual\_failed}]$
- $FN = \sum \mathbb{I}[\neg \text{declared\_failed} \land \text{actual\_failed}]$
- $TN = \sum \mathbb{I}[\neg \text{declared\_failed} \land \neg \text{actual\_failed}]$

Strictly distinct ratios (returned as `None`/`NaN` if denominator is 0):
- **False Positive Rate (FPR)**:
  $$\text{FPR} = \frac{FP}{FP + TN}$$
- **False Discovery Rate (FDR)**:
  $$\text{FDR} = \frac{FP}{TP + FP}$$
- **False Negative Rate (FNR)**:
  $$\text{FNR} = \frac{FN}{TP + FN}$$
- **False Failure Declaration Count**: Integer count of distinct transitions into `CONFIRMED_FAILED` when target $k$ was physically alive (explicitly distinct from FPR and FDR!).
- **Detection Delay**: For each permanent failure incident $(k, t_{\text{fail}})$ and alive observer $i$, $t_{\text{confirm}}(i, k) - t_{\text{fail}}$ (aggregated as mean/median over detected incidents; undetected incidents counted in `undetected_failure_count`).
- **Recovery Detection Time**: For each reconnection/recovery incident $(k, t_{\text{rec}})$ and alive observer $i$ that had marked $k$ as `UNREACHABLE` or `CONFIRMED_FAILED`, $t_{\text{back}}(i, k) - t_{\text{rec}}$ where $t_{\text{back}}$ is the first tick $i$ transitions $k$ to `RECOVERED` or `HEALTHY`.

### Coordination
- **Duplicate Assignment Events**: Count of ticks/events where two or more distinct alive robots simultaneously believe they own the same non-completed task.
- **Duplicate Completion Count**: Count of tasks physically completed more than once by different robots (conflicting completions).
- **Reassignment Count**: Total number of ownership changes from one non-`None` robot to another non-`None` robot (plus explicit release-then-reassign transitions).
- **Assignment Convergence Time**: After initial start (or after a perturbation heal event), first tick $t$ after which all alive robots in the connected component maintain identical non-conflicting owner maps for `stability_window` consecutive ticks (default 20 ticks). `None` if never converged before horizon.
- **Assignment Consistency**: Across alive robot pairs $(i, i')$ and tasks $j$ known to both, fraction of pairs agreeing on `owner(j)` (computed at final tick and averaged across mission ticks).

### Communication
- `total_messages` (logical frame transmissions counted per hop)
- `messages_delivered`
- `messages_lost_channel`, `messages_lost_partition`, `messages_lost_bandwidth`, `messages_lost_range`, `messages_lost_ttl`, `messages_lost_sender_failed`, `messages_lost_receiver_failed`
- `delivery_ratio = messages_delivered / total_messages`
- `communication_overhead_msgs_per_task = total_messages / |T|`
- `communication_overhead_bytes_per_task = bytes_sent / |T|`
- `avg_delivery_latency`, `p95_delivery_latency` (in ticks, over delivered messages only).

### Robustness (Relative to Matched Baseline Seed)
- `mission_degradation = TCR_baseline - TCR_impaired`
- `completion_ratio_vs_baseline = TCR_impaired / TCR_baseline`
- `post_reconnection_recovery_rate`: fraction of tasks held/stalled during partition that are reconciled and completed before horizon.

## 4. Statistical Analysis Protocol

- Always inspect distribution assumptions before selecting a hypothesis test:
  - Paired trials (matched random seeds across two algorithms/detectors): run Shapiro-Wilk on paired differences $d_s = x_{A,s} - x_{B,s}$. Recommend/report **paired t-test + Cohen's $d_z$** only if normality is not rejected ($p \ge 0.05$) and $n \ge 5$; otherwise use **Wilcoxon signed-rank test + rank-biserial correlation**. (Always report both test metadata and assumption-check $p$-value!)
  - Unpaired trials: Levene variance test + Shapiro-Wilk; choose **Welch's t-test + Hedges' $g$** or **Mann-Whitney U + Cliff's $\delta$**.
- Multiple comparisons: Holm-Bonferroni step-down adjustment.
- Uncertainty intervals: report both 95% Student-$t$ CI (when sample size permits) and non-parametric percentile bootstrap CI (deterministic seeded RNG).
- Never claim scientific superiority from a single seed or unadjusted p-value.

