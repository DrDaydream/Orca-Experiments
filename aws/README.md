# Mahi-Mahi A0-A5: AWS Fabric Harness

This Fabric harness deploys the Mahi-Mahi evaluation build with the A0-A5 adversary profiles described in [docs/adversary.md](../docs/adversary.md). See [docs/upstream-protocol.md](../docs/upstream-protocol.md) for upstream protocol alignment and measurement boundaries.

## Controller Setup

Configure `settings.json` from `settings.example.json` with your SSH key path, AWS regions, instance type, and SSH CIDR allowlist. Do not commit local `settings.json` or generated `results/` artifacts to Git.

## Build and Deployment

- `fab install` installs dependencies and compiles the locked Rust release binary (`--locked --release`, `-C target-cpu=native`) on the controller and worker instances, recording source commit, toolchain, build flags, and binary SHA-256 in `.mahi-build.json`.
- `fab remote` verifies the installed build manifest and binary checksum on every worker without recompiling, then runs the selected benchmark configuration.
- `fab create` / `fab start` / `fab stop` / `fab destroy` manage EC2 instance lifecycle; `fab kill` stops running node processes.

## Adversary Modes (A0-A5)

- `--adversary A0|A1|A3|A5` selects the adversary profile (default `A0`).
- `--byzantine K` selects fixed authorities `[0, ..., K-1]`; `--byzantine-ids` selects explicit authority indices (mutually exclusive). When omitted in A1-A5, the harness defaults to the first `f = floor((n - 1) / 3)` authorities.
- `faults` specifies omitted crash processes from the tail of the committee and is disjoint from the Byzantine set (`faults + |byzantine| <= f`).
- The protocol uses `round_robin` leader scheduling, 5-round waves, and pipelining enabled. Upstream synchronizer behavior (`enable_synchronizer=true`) is preserved by default; see [docs/upstream-protocol.md](../docs/upstream-protocol.md).

## Results and Offline Verification

Each run writes `run.json`, `summary.json`, `summary.csv`, `summary.txt`, generated configs, raw Prometheus snapshots, and node logs under `results/run-*`. Offline Python tests in `aws/tests/` validate configuration parsing, provenance checks, and reporting without AWS access.
