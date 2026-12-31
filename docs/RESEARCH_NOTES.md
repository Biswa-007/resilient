# Research Notes and Assumptions

## Scope Statement

RESILIENT is an experimental research platform for studying decentralized multi-agent coordination under unreliable communication. **No algorithm in this repository is claimed to be novel or superior without controlled empirical evidence across replicated seeds and scenarios.**

## Core Research Question

How can decentralized autonomous robots coordinate task allocation when communication suffers packet loss, bursts, delays, isolations, and partitions — specifically distinguishing temporary communication failures from permanent robot failures and recovering without unnecessary mission disruption?

## Explicit Assumptions Logged

1. **Discrete ticks**: Time advances in integer ticks (`dt = 1.0 s` default). Continuous physical dynamics (inertia, acceleration, slip, collision avoidance beyond waypoint steering) are abstracted out in v0.1.
2. **Global task catalog option**: By default, robots start with knowledge of the initial task manifest (`initial_task_knowledge = "full"`) so CBBA can be validated cleanly against Choi et al. (2009). Dynamic task injection / local discovery modes are supported via config (`initial_task_knowledge = "discover"` or mid-run injections).
3. **2D point-mass kinematics**: Robots move at constant nominal speed toward waypoints with simple obstacle-aware steering (`GridMap` A* when line-of-sight is blocked by an obstacle).
4. **Reliable local execution**: Task progress advances deterministically when an alive robot is within `task_reach_radius` of its assigned task (no physical actuator failure yet).
5. **No Byzantine / adversarial agents**: Robots follow the protocol honestly; dropped/stale/conflicting messages stem solely from network faults or partitions.
6. **Non-simultaneous permanent failure assumption for consensus verifier**: Consensus verification distinguishes single-node asymmetric links well, but cannot by itself distinguish a clean team partition from simultaneous death of an entire sub-group.
7. **Baseline failure classifier**: `EvidenceBasedFailureClassifier` is an extensible rule-based baseline interface, not a validated novel inference model.

## Literature References

1. H.-L. Choi, L. Brunet, and J. P. How, "Consensus-Based Decentralized Auctions for Robust Task Allocation," *IEEE Transactions on Robotics*, vol. 25, no. 4, pp. 912–926, Aug. 2009.
2. N. Hayashibara, X. Défago, R. Yared, and T. Katayama, "The $\varphi$ Accrual Failure Detector," in *Proc. 23rd IEEE Int. Symp. Reliable Distributed Systems (SRDS)*, 2004, pp. 66–78.
3. E. N. Gilbert, "Capacity of a Burst-Noise Channel," *Bell System Technical Journal*, vol. 39, no. 5, pp. 1253–1265, 1960; E. O. Elliott, "Estimates of Error Rates for Codes on Burst-Noise Channels," *BSTJ*, vol. 42, no. 5, pp. 1977–1997, 1963.
4. V. Jacobson, "Congestion Avoidance and Control," *ACM SIGCOMM*, 1988 (EWMA/variance RTO adaptation).
5. R. Jain, D. Chiu, and W. Hawe, "A Quantitative Measure of Fairness and Discrimination for Resource Allocation in Shared Computer Systems," DEC Research Report TR-301, 1984.

## Open Research Questions (Future Experiments)

- Under Gilbert-Elliott bursty loss, at what burst length does `fixed` timeout FPR exceed `adaptive_ewma` and `phi_accrual`?
- How often does `immediate_on_suspect` reallocation cause duplicate task completions in Scenario D (temporary disconnection) compared to `lease_expiry` and `conservative_hold`?
- How does consensus-based verification behave in asymmetric partial outages versus symmetric partitions (Scenario F)?
- What metadata in heartbeats/task-progress reports carries the strongest empirical signal for distinguishing isolation from node failure without inflating bandwidth overhead?

