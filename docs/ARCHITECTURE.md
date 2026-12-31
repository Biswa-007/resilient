# RESILIENT Architecture

## 1. Purpose and Design Principles

RESILIENT is a CPU-only, reproducible, discrete-time multi-agent simulation framework for investigating **decentralized multi-agent coordination under unreliable communication**, with emphasis on distinguishing temporary communication failures from permanent robot failures.

Core engineering invariants:

1. **Strict agent locality**: Individual `RobotAgent` instances never receive references to `SimulationEngine`, `World`, `TaskManager`, or other `RobotAgent` instances. Every decision runs strictly on local state, local `LocalObservation`, and delivered `Message` objects.
2. **Message-only inter-agent interaction**: All coordination, heartbeats, failure votes, lease renewals, handoffs, and state reconciliation traverse `CommunicationNetwork`.
3. **Deterministic reproducibility**: A master seed spawns independent `numpy.random.SeedSequence` child streams per subsystem (`world`, `tasks`, `comm_loss`, `comm_latency`, `comm_bandwidth`, `robots`, `faults`). Toggling a subsystem does not scramble another subsystem's randomness.
4. **Separation of concerns**: Simulation execution, batch experimentation, statistical evaluation, and Streamlit visualization are decoupled. Experiments run sequentially with bounded memory.
5. **No fake results or hidden shortcuts**: Ground-truth simulation ledgers (`TaskManager`, fault schedule) are kept strictly separate from agent beliefs (`local_tasks`, `PeerAssessment`) and are used only for orchestration and evaluation.
6. **Hardware compliance**: Pure Python + NumPy/SciPy/NetworkX/Pandas/Pydantic on CPU, zero GPU or deep-learning requirement, ROS 2 / Gazebo left as optional future adapters.

## 2. Layered Module Architecture

Dependencies strictly flow downward (no cycles):

```
Layer 6: visualization/ (theme, replay, state_manager, charts, simulation_view, network_view, views/*, dashboard)
         scripts/ (run_simulation, run_experiment, analyze_results)
            |
Layer 5: experiments/ (seeds, scenarios, runner, batch_runner)
         evaluation/ (metrics, statistics, aggregation, reports)
            |
Layer 4: core/ (state, scheduler, simulation)
            |
Layer 3: communication/network.py
         fault_detection/failure_monitor.py
         coordination/{greedy, cbba}.py
         agents/{perception, decision_engine, robot}.py
            |
Layer 2: tasks/{task_manager, task_generator}.py
         communication/{packet_loss, latency, bandwidth, topology, partitions, message_queue}.py
         fault_detection/{heartbeat, timeout, adaptive_timeout, failure_classifier}.py
         coordination/{base_allocator, consensus, assignment_manager}.py
         recovery/{task_lease, task_reallocation, handoff, reconciliation}.py
            |
Layer 1: core/{configuration, events}.py
         environment/{obstacles, zones, map, world}.py
         tasks/{task_state, task}.py
         agents/{capabilities, battery, robot_state}.py
         communication/message.py
         fault_detection/suspicion_state.py
            |
Layer 0: utils/{logging, validation}.py
```

## 3. Simulation Engine Choice

RESILIENT uses a **discrete-time tick-based engine** (`dt` configurable, default 1.0 s/tick, 1000 ticks default).

Rationale:
- Robot movement, battery drain, task execution progress, heartbeat intervals, and discrete packet-delay bounds map naturally to deterministic integer ticks.
- Eliminates floating-point event-ordering jitter across platforms and simplifies replay and metric sampling (e.g., per-tick assignment consistency).
- Efficient in CPU and RAM for 5–50 agents and 1000–5000 ticks on an 8 GB laptop (single-threaded sequential execution; avoids loading hundreds of full replays into memory).

### Per-Tick Execution Order

Each tick $t \in \{0, 1, \dots, T-1\}$ executes in a fixed causal order:

1. **Scheduled Fault & Network Events**: Apply permanent robot failures, robot recoveries, forced communication isolations, network partition splits/heals, and task injections scheduled at tick $t$.
2. **Task Deadline Audit**: Ground-truth `TaskManager` marks overdue non-completed tasks as `EXPIRED`.
3. **Topology Update**: `CommunicationNetwork` recomputes reachability graph from current alive robot positions, world obstacles/dead-zones, and active partitions.
4. **Message Delivery**: `CommunicationNetwork.deliver_due(t)` pops all in-flight messages with `delivery_time <= t` (guaranteeing `delivery_time >= send_time`), dropping messages whose receiver is permanently `FAILED`, and places them into receiver inbox queues.
5. **Agent Perception & Decision Step**: For each robot $i$ (sorted deterministically by `robot_id`):
   - If `FAILED`, skip execution (no heartbeats, no messages, no movement).
   - Build strictly local `LocalObservation` containing self pose/battery/state, obstacle proximity within sensing radius, local task progress if working on own task at task site, and **only** delivered inbox messages.
   - Run `DecisionEngine.step(t, observation)`:
     a. Process incoming messages (heartbeats, consensus, task updates, completions, failure votes, lease renewals, handoffs, reconciliation).
     b. Update `FailureMonitor` (heartbeat check, detector step, consensus verification votes).
     c. Run `ReconciliationEngine` & `TaskReallocationPolicy` / `LeaseManager` / `HandoffProtocol`.
     d. Run allocator (`GreedyAllocator` or `CBBAAllocator` or future extension) to update bundle/bids/assignments.
     e. Execute movement toward target task (using obstacle-aware steering) and task execution work if within task radius.
     f. Emit periodic heartbeat + outgoing coordination/recovery messages.
6. **Message Transmission**: Enqueue outgoing messages into `CommunicationNetwork.send(msg, t)` applying sender-state checks, partition checks, range/topology checks, bandwidth budgets, packet-loss models, and latency models.
7. **Ground-Truth Synchronization & Validation**: Apply robot physical movement bounds, ground-truth task execution increments / completion claims (recording any duplicate/conflicting completion claims explicitly instead of silently overwriting), update battery depletion (`DEGRADED` or `FAILED` if battery hits 0 when enabled), record `SimulationEvent`s and optional compact `SimulationSnapshot`.

Because messages sent during step 6 have `delivery_time >= t + min_delay` (with `min_delay >= 1` by default, or `0` only if intra-tick delivery is explicitly enabled — default `min_delay = 1` prevents intra-tick causal order bias), no robot observes another robot's tick-$t$ decision before tick $t + 1$.

## 4. Locality Enforcement

- `RobotAgent.__init__` accepts only its own `RobotSpec`, local config copies, an initial local task catalog snapshot (configurable: full initial mission manifest vs discovery-only), and its own RNG stream.
- `DecisionEngine` receives only `RobotInternalState` and `LocalObservation`.
- Unit and integration tests assert that no attribute on `RobotAgent` holds a reference to `SimulationEngine`, `World`, `TaskManager`, or sibling `RobotAgent` objects, and that mutating another robot's internal state directly never occurs.

## 5. Reconciliation & Conflict Rules

When robots reconnect after isolation or partition, `ReconciliationEngine` resolves divergent task views deterministically:

1. **Completed dominance**: `COMPLETED` dominates `IN_PROGRESS`, `ASSIGNED`, and `UNASSIGNED`. If two robots both physically complete the same task while partitioned, `TaskManager` retains the first completion timestamp as canonical owner and explicitly increments `duplicate_completion_count` and logs a `DUPLICATE_COMPLETION` conflict event.
2. **Epoch precedence**: For non-completed tasks, higher `epoch` wins (epochs are incremented when recovery explicitly releases/reallocates a task).
3. **Deterministic tie-breaking (same epoch)**: Higher `progress` wins; then earlier `assigned_at` tick wins; then lexicographically smaller `robot_id` wins.
4. **Yield action**: The losing robot clears the conflicting assignment locally, updates its local knowledge to match the winning record, and logs a `STALE_ASSIGNMENT_YIELDED` event.

## 6. Optional Future Extensions (Out of Scope for v0.1)

- ROS 2 (`rclpy`) transport adapter implementing the `CommunicationNetwork` / message serialization boundary.
- Gazebo kinematic/physics bridge replacing `environment.map` movement step.
- Communication-aware experimental task allocator plugging into `ExperimentalAllocatorBase`.
- Learned/ML failure classifier plugging into `FailureClassifier`.

