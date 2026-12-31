# RESILIENT

**Decentralized Multi-Agent Coordination Under Unreliable Communication**

RESILIENT is a CPU-only, deterministic, modular Python research platform for studying how autonomous robot teams allocate tasks, detect faults, distinguish temporary communication outages from permanent robot failures, and recover/reconcile state after disconnections and partitions.

> **Scientific Note:** This is an experimental simulation framework. No algorithm implemented here is claimed to be novel or superior without controlled empirical evidence across replicated seeds and scenarios.

## Key Features

- **Strict agent locality**: `RobotAgent` instances never access global simulator state or sibling agents; every interaction travels through `CommunicationNetwork`.
- **Discrete-time deterministic engine**: Configurable world, obstacles, communication dead-zones, robot speeds/capabilities/batteries, task priorities/deadlines, and `SeedSequence`-isolated RNG streams.
- **Task allocation**:
  - Decentralized **Greedy** allocator with configurable distance/priority/cost/battery cost function and message-based claim resolution.
  - **CBBA** (Choi, Brunet & How, 2009) with bundle/path construction, diminishing marginal gain time-discounted scoring, and exact Table I conflict resolution (documented extensions in [docs/ALGORITHMS.md](docs/ALGORITHMS.md)).
  - Extensible `ExperimentalAllocatorBase` hook for future communication-aware allocators.
- **Realistic communication network**: `NoLoss`, `Bernoulli`, `Gilbert-Elliott` (2-state Markov bursty loss per link), `DistanceBased`, and `Composite` loss; constant/uniform/normal/distance/heavy-tail latency (with reordering and causal invariant `delivery_time >= send_time`); FIFO/priority bandwidth limiting; NetworkX topologies (`full`, `range`, `k_nearest`, `ring`); dynamic partitions and node isolations; mutually exclusive drop-cause accounting.
- **Failure detection**: `immediate`, `fixed`, `adaptive_ewma` (Jacobson/Karels loss-aware), `phi_accrual` (Hayashibara et al., 2004), `consensus` (indirect liveness + neighbor quorum), and extensible `EvidenceBasedFailureClassifier` with explicit uncertainty and missing-evidence reporting.
- **Recovery & reconciliation**: Epoch-versioned task leases, configurable reallocation policies (`immediate_on_suspect`, `wait_until_confirmed`, `lease_expiry`, `conservative_hold`), two-phase message-based handoffs, and deterministic post-reconnection reconciliation with duplicate-completion auditing.
- **Experiments & evaluation**: Built-in Scenarios A–H, sequential memory-bounded `BatchRunner` with resumable CSV output, mathematically exact metrics (explicitly separating FPR, FDR, FNR, and false declaration count), assumption-checked paired/unpaired statistical tests, and Markdown/JSON/plot report generation.
- **RESILIENT V2 dark-graphite Streamlit dashboard**: 10 laboratory views (`Mission Control`, `Simulation`, `Robot Fleet`, `Task Management`, `Communication Network`, `Failure Detection`, `Recovery Operations`, `Experiments`, `Research Analytics` with Pareto frontiers, and `System Diagnostics`) backed by decoupled `SimulationSessionManager` and bounded gzip-serializable `ReplayRecording` ([docs/DASHBOARD_ARCHITECTURE.md](docs/DASHBOARD_ARCHITECTURE.md), [docs/SIMULATION_REPLAY.md](docs/SIMULATION_REPLAY.md)).

## Quickstart

```bash
# Clone the repository (once pushed/committed)
git clone <repository-url>
cd Resilient

# Create and activate an isolated Python 3.12 virtual environment
python3.12 -m venv .venv
source .venv/bin/activate

# Install editable package with core + visualization + dev/test tools.
# Note: `.[dev]` omits `[viz]` (`matplotlib`, `plotly`, `streamlit`), which are
# required by the full test suite (`test_visualization_and_smoke.py`, `test_dashboard_v2.py`).
python -m pip install --upgrade pip
python -m pip install -e ".[all]"

# Run a single simulation
python scripts/run_simulation.py --scenario temporary_disconnection --algorithm cbba --detector consensus --seed 42

# Run a sequential batch experiment
python scripts/run_experiment.py \
  --scenarios baseline random_packet_loss bursty_packet_loss temporary_disconnection permanent_failure network_partition reconnection \
  --algorithms cbba greedy \
  --detectors fixed \
  --seeds 3 \
  --output-dir experiments/results/demo

# Generate statistical report and plot
python scripts/analyze_results.py --results experiments/results/demo/results.csv --output-dir experiments/analysis/demo

# Launch the interactive dashboard
streamlit run src/resilient/visualization/dashboard.py
```

## Testing & Quality Checks

Canonical validation command (runs Ruff, Mypy, and the full Pytest suite including `@pytest.mark.performance` benchmarks; also executed by `.github/workflows/ci.yml`):

```bash
python scripts/validate.py
```

Optional flags:

```bash
python scripts/validate.py --fast   # skip performance benchmarks during quick local iteration
python scripts/validate.py --cov    # collect pytest coverage metrics (adds tracing overhead)
```

> **ROS 2 Host Note:** On Ubuntu machines that source `/opt/ros/jazzy/setup.bash` in `~/.bashrc`, `pyproject.toml` disables foreign ROS `pytest11` plugins (`launch_testing`, `launch_ros`, `ament_*`) via `addopts`, so `pytest` and `python scripts/validate.py` run directly without needing `PYTHONPATH=""`. On non-ROS hosts, those `-p no:<plugin>` flags are ignored silently. (If running `pip check` on a ROS-sourced shell, clear `PYTHONPATH` first so ROS packages expecting `setuptools` are not inspected inside `.venv`.)

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/ALGORITHMS.md](docs/ALGORITHMS.md)
- [docs/COMMUNICATION_MODEL.md](docs/COMMUNICATION_MODEL.md)
- [docs/FAILURE_MODEL.md](docs/FAILURE_MODEL.md)
- [docs/EXPERIMENT_DESIGN.md](docs/EXPERIMENT_DESIGN.md)
- [docs/RESEARCH_NOTES.md](docs/RESEARCH_NOTES.md)
- [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md)

