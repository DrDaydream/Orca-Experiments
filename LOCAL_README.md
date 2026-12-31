# Local Evaluation & Kick-the-Tires Guide (`fab local`)

This guide explains how to build and run all **6 evaluated protocols** (`Orca-B`, `Orca-A`, `Bullshark`, `DAG-Rider`, `Mysticeti`, `Mahi-Mahi`) locally on a **single Ubuntu 24.04 x86_64 machine** (no AWS account required) for **Functional** verification in under 15 minutes.

---

## 1. Hardware & Software Prerequisites

- **OS**: Ubuntu 24.04 LTS (x86_64) — bare-metal, VM, or container
- **Minimum specs**: 8+ vCPUs, 16 GB RAM, 30 GB free disk space
- **System dependencies**:
  ```bash
  sudo apt-get update && sudo apt-get install -y \
      build-essential cmake clang-14 libclang-14-dev pkg-config \
      libssl-dev curl ca-certificates git tmux python3 python3-pip python3-venv
  python3 -m venv ~/.venv-orca
  source ~/.venv-orca/bin/activate
  pip install fabric paramiko boto3 pyyaml pytest matplotlib numpy
  export PATH="$HOME/.cargo/bin:$PATH"
  ```
  *(Ubuntu 24.04 enforces PEP 668 `externally-managed-environment`, so installing Python dependencies inside a virtual environment is required. `boto3` is imported at load time by `fabfile.py` even when running `fab local`.)*
- **Rust toolchain (`1.85.0`)**:
  ```bash
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | \
      sh -s -- -y --profile minimal --default-toolchain 1.85.0
  source "$HOME/.cargo/env"
  ```

---

## 2. One-Command Kick-the-Tires Verification (~10–15 min)

From the root of `Orca-Experiments/`:
```bash
chmod +x clone_protocols.sh kick_the_tires.sh
./clone_protocols.sh   # clones the 5 locked protocol branches into protocols/* (auto-skipped in Zenodo archive)
./kick_the_tires.sh
```
This script automatically:
1. Runs core unit tests across all 5 protocol repositories (`Orca-B`, `Orca-A`, `Bullshark`, `Mysticeti`, `Mahi-Mahi`);
2. Executes 4-node local `fab local` smoke benchmarks (`duration=30s`, `rate=10,000 tx/s`) for `Orca-B`, `Orca-A`, and `Bullshark` under both `A0` (fault-free) and `A3` (targeted delay);
3. Runs `scripts/analyze_paper_metrics.py` on the generated local logs and prints verified **E2** (`E2_OVERHEAD` RSS/evidence/finalization-check/ABA/GC), **E3** (Rule 1/2/3 ratios & latencies), and **E4** (`first_to_last_gap` P50/P99) metrics.

---

## 3. Running Individual Protocols via `fab local`

### 3.1 `Orca-B` (4 nodes, `A0` / `A1` / `A3` / `A5`)
```bash
cd protocols/Orca-B/benchmark
# A0 (fault-free)
fab local --nodes=4 --rate=10000 --duration=30 --adversary=A0 --header-size=1000
# A1 (f=1 crash-stop)
fab local --nodes=4 --rate=10000 --duration=30 --adversary=A1 --byzantine=1 --header-size=1000
# A3 (f=1 targeted 5,000 ms proposer delay)
fab local --nodes=4 --rate=10000 --duration=30 --adversary=A3 --byzantine-ids=0 --delay-ms=5000 --seed=1 --header-size=1000
# A5 (network 5,000 ms proposer delay)
fab local --nodes=4 --rate=10000 --duration=30 --adversary=A5 --delay-ms=5000 --seed=1 --header-size=1000
```

> **Note on short 30 s smoke runs under 5,000 ms delays (`A3` / `A5`)**: In Narwhal/Bullshark's upstream log parser (`benchmark/benchmark/logs.py`), the reported execution time is `max(commits) - start` (the last committed batch before shutdown minus client start) rather than the wall-clock `--duration`. Under 5 s delays, if a multi-second wave is still in flight at the 30 s shutdown boundary, the reported duration can be shorter than 30 s (e.g., ~18–25 s), and uncommitted tail batches under A5 lower short-window throughput relative to the 10,000 tx/s offered rate. Over longer runs (e.g., `--duration=180`), this startup/shutdown boundary is amortized to <10%.

### 3.2 `Orca-A` (4 nodes)
```bash
cd protocols/Orca-A/benchmark
fab local --nodes=4 --rate=10000 --duration=30 --adversary=A0 --header-size=1000
fab local --nodes=4 --rate=10000 --duration=30 --adversary=A3 --byzantine-ids=0 --delay-ms=5000 --seed=1 --header-size=1000
```

### 3.3 `Bullshark` & `DAG-Rider` (4 nodes)
```bash
cd protocols/Bullshark/benchmark
# Bullshark (steady-state + fallback; set BULLSHARK_A3_TARGET_STEADY=0 for symmetric fixed-f A3)
fab local --nodes=4 --rate=10000 --duration=30 --adversary=A0
# DAG-Rider (pure 4-round coin fallback)
BULLSHARK_PURE_FALLBACK=1 fab local --nodes=4 --rate=10000 --duration=30 --adversary=A0
```

### 3.4 `Mysticeti` & `Mahi-Mahi` (unit + adversary tests)
```bash
# Mysticeti (includes unified DelayA3 / DelayA5 unit tests)
(cd protocols/Mysticeti && cargo test -p mysticeti-core adversary)
# Mahi-Mahi (includes unified DelayA3 / DelayA5 unit tests)
(cd protocols/Mahi-Mahi && cargo test -p mysticeti-core adversary)
```

---

## 4. Inspecting E2 / E3 / E4 Metrics from Local Logs

After any `fab local` run, logs are saved under `protocols/<Proto>/benchmark/logs/`. Extract overhead, commit-path, and honest-replica delivery-gap metrics directly with:
```bash
# Default ('--exclude-ids auto'): automatically excludes 0..f-1 (set(range(f)))
# for A3/A5 runs and includes all live replicas for A0/A1, matching run_paper_matrix.py
python3 scripts/analyze_paper_metrics.py protocols/Orca-B/benchmark/logs

# Optional manual override (e.g., custom Byzantine IDs or 'none' to include all replicas)
python3 scripts/analyze_paper_metrics.py --exclude-ids 0 protocols/Orca-B/benchmark/logs
```
Expected JSON fields include:
- `first_to_last_gap`: `p50_ms`, `p99_ms`, `mean_ms` (**E4**)
- `deferred_breakdown`: `rule1_commit_pct`, `rule2_commit_pct`, `rule3_commit_pct`, `rule3_skip_pct`, and per-rule latency stats (**E3**)
- `e2_overhead`: `rss_mb_mean`, `evidence_entries_mean`, `evidence_est_kb_mean`, `final_check_cpu_pct`, `aba_cpu_pct`, `gc_cpu_pct`, `gc_pruned_total` (**E2**)
