# RESILIENT V2 Dashboard Architecture

## 1. Design Goals

Transform the V1 single-file Streamlit UI into a modular, dark-graphite robotics laboratory monitoring platform while leaving the validated `SimulationEngine`, coordination algorithms, communication models, failure detectors, and recovery mechanisms unchanged.

Visual tokens live exclusively in [theme.py](file:///home/biswa/Projects/Resilient/src/resilient/visualization/theme.py):
- Deep graphite primary surface (`#0D1114`), charcoal panels (`#141A1F`), elevated surfaces (`#1B232A`), 1 px subtle borders (`#26313A`).
- Restrained semantic accents: green (`#3FB950`), cyan (`#39C5CF`), amber (`#D29922`), fault red (`#E05D56`), isolation violet (`#A371F7`).
- Typography: `IBM Plex Sans` for UI copy and `IBM Plex Mono` for ticks, hashes, IDs, coordinates, and KPI values.

## 2. Separation of Responsibilities

```
src/resilient/visualization/
├── theme.py                 # CSS, color tokens, KPI/header/badge helpers, dark Plotly layout
├── replay.py                # Compact immutable ReplayFrame, bounded ReplayRecording, gzip save/load
├── state_manager.py         # SimulationStatus (READY/RUNNING/PAUSED/COMPLETED/FAILED) & SimulationSessionManager
├── charts.py                # Dark Plotly comparison, timeline, failure-transition, and Pareto-frontier charts
├── simulation_view.py       # 2D tactical arena map (headings, links, severed links, obstacles, reticle)
├── network_view.py          # Topology graph with active/severed edges + network event timeline
├── views/
│   ├── mission_control.py   # 1. Mission Control (landing page + lifecycle controls + KPI strip + feed)
│   ├── simulation_page.py   # 2. Simulation (config, live controls, replay timeline, 2D map, robot click-inspect)
│   ├── robot_fleet.py       # 3. Robot Fleet (state filter, telemetry table, deep per-robot inspector)
│   ├── task_management.py   # 4. Task Management (state counts, task ledger, ownership history)
│   ├── comm_network.py      # 5. Communication Network (topology, drop causes, focus node, event timeline)
│   ├── failure_detection.py # 6. Failure Detection (confusion metrics, suspicion matrix, evidence, transitions)
│   ├── recovery_ops.py      # 7. Recovery Operations (robot/task filters, sequence window inspector)
│   ├── experiments_page.py  # 8. Experiments (multi-filter CSV loader, CIs, Holm-adjusted paired tests, raw trials)
│   ├── research_analytics.py# 9. Research Analytics (scatter plots + Pareto-frontier analysis)
│   └── diagnostics.py       # 10. System Diagnostics (runtime, RSS, snapshots, events, config hash/JSON, errors)
└── dashboard.py             # Thin router shell (~125 lines)
```

## 3. Simulation Integration & Lifecycle

- `dashboard.py` never steps or constructs `SimulationEngine` directly; all actions route through `SimulationSessionManager`.
- Explicit lifecycle enum `SimulationStatus`: `READY`, `RUNNING`, `PAUSED`, `COMPLETED`, `FAILED`.
- Unstarted `READY` runs render `—` for undefined ratios (e.g., delivery ratio before any packets are sent, FPR/FNR before evaluations) instead of misleading zeros.
- **2D Truthfulness**: Because RESILIENT's validated engine uses 2D point-mass kinematics, the UI renders a high-precision 2D tactical map rather than fabricating 3D drone altitude or physics.
- **Click-to-inspect**: `st.plotly_chart(..., on_select="rerun", selection_mode="points")` extracts `customdata` (`robot_id`) directly from clicked robot markers (backed by a dropdown selector for keyboard accessibility).

## 4. Performance & Memory Discipline

- Only time-varying telemetry is recorded inside `ReplayFrame`; static world geometry (obstacles, zones, bounds) is stored once per `ReplayRecording`.
- `snapshot_interval` (default 2 ticks) and `max_snapshots` (default 400–600 frames) bound RAM usage on 8 GB hosts.
- Simulations never re-execute on Streamlit UI reruns; switching pages only re-renders the current frame or loaded CSV.
- Experiment analysis reads persisted CSVs lazily from `experiments/results/`.

