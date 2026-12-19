# Mahi-Mahi (Ubuntu 24.04 Evaluation Baseline)

This repository is the Ubuntu 24.04 evaluation harness for **Mahi-Mahi** (aligned with upstream `mahi-mahi-consensus`) used in the Orca evaluation suite.

- **Protocol defaults preserved**: `leaders=4`, `wave_length=5`, `leader_timeout_ms=250`, `enable_synchronizer=true`, `fsync=false` (`CoreOptions::default()`), `tx_size=512 B`.
- **Adversary modes**:
  - `A0` (fault-free) and `A0 --faults f` (crash-stop `A1`).
  - `DelayA3` / `DelayA5` (unified 5,000 ms proposer-delay models matching the Narwhal-based evaluation suite).
  - Native `A3` / `A5` (equivocation / fork-based Byzantine adversary for uncertified DAG evaluation).
- **Telemetry**: 28-bucket steady-state Prometheus latency histograms (P50/P99), lightweight `COMMIT_TS` logs for first-to-last honest replica delivery gap, and 5-second `E2_OVERHEAD` memory telemetry.

See the top-level `Orca-Experiments/LOCAL_README.md` and `Orca-Experiments/AWS_README.md` for complete reproduction instructions.
