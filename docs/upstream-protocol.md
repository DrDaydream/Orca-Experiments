# Upstream Protocol Behavior and Measurement Boundaries

This build is anchored to `PasinduTennage/mahi-mahi-consensus` (`consensus-rework`, commit `7c928c06bd436c96b94065119e0e8c2d4ac1bcb6`), preserving upstream protocol semantics while integrating the A0-A5 adversary module, equivocation-aware storage/indexing, and Prometheus telemetry.

## Protocol Scope

- **Synchronizer Semantics**: Preserves the upstream `synchronizer.rs::sync_strategy` guard (`if self.enable { return; }`) and default `enable_synchronizer=true` setting. Standard block dissemination, forwarding, and network request handling remain unchanged.
- **Consensus Core**: Proposal generation, voting, leader decision rules, commit ordering, and transaction timestamping follow the upstream implementation. Under `A0` (and crash-only `A1`), the adversary wrapper forwards messages transparently without extra scheduling or equivocation.
- **Adversary Integration**: Equivocation-aware WAL/index support, committed fork-output counters, and zero-initialized shared histograms are retained for `A3`/`A5` and `Fork-A3`/`Fork-A5` evaluation.

## Measurement Modes

| Outer Mode | Native Adversary | Crash Faults (`faults`) | Active Nodes |
| --- | --- | --- | --- |
| `A0` | `A0` (empty set) | `0` | `n` |
| `A1` | `A0` (empty set) | `floor((n - 1) / 3)` omitted | `n - f` |
| `A3` / `A5` | Delay-based `DelayA3` / `DelayA5` | `0` | `n` |
| `Fork-A3` / `Fork-A5` | Equivocation `A3` / `A5` | `0` | `n` |

Each active node receives its per-authority share (`offered_rate / n`) of the full committee's target load without redistributing crashed authorities' load. End-to-end latency is measured from the 8-byte millisecond timestamp written by the transaction generator to shared-transaction commit observation.
