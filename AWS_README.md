# Multi-Region AWS Evaluation Guide (`20 × m5d.8xlarge + 200 GB gp3`)

This guide documents how to run the full **6-protocol** geo-distributed AWS evaluation for **Orca** (`Orca-B`, `Orca-A`, `Bullshark`, `DAG-Rider`, `Mysticeti`, `Mahi-Mahi` over `n=20`, `180s × 3`, plus `Fork-A3/A5` and `E2` memory probes).

---

## 1. AWS Infrastructure & Cost Overview

- **Regions (5)**: `us-east-1`, `eu-north-1`, `ap-southeast-2`, `us-west-1`, `ap-northeast-1` (4 nodes per region for `n=20`; `scripts/run_paper_matrix.py --phase 3` also supports optional `n=10` scaling on 2 nodes per region).
- **Instance Type**: `m5d.8xlarge` (32 vCPUs, 128 GB RAM, 10 Gbps network) + **200 GB `gp3` EBS** (3,000 baseline IOPS, 125 MiB/s throughput).
- **Shared Testbed**: All 6 protocols run sequentially on the **same 20 physical EC2 instances** (identical hardware, inter-region RTT, `chrony` `<12 µs` clock sync, and zero duplicate EBS cost).
- **Estimated Compute Budget (`n=20`)**:
  - Phase 1 (`n=20`, Narwhal 4 protocols, `~275` runs): `~32–35h`
  - Phase 2 (`n=20`, Mysticeti + Mahi-Mahi + Fork spotlight, `~180` runs): `~18–20h`
  - All runners support `--auto-stop` to stop EC2 instances automatically upon completion or abort.

---

## 2. Controller Setup & Key Configuration

1. Launch one Ubuntu 24.04 controller EC2 instance (e.g., `m5.4xlarge` with 500 GB EBS) with AWS CLI credentials configured (`aws configure`), clone `Orca-Experiments`, and run `./clone_protocols.sh` to populate all 5 protocol branches under `protocols/`.
2. Create an EC2 KeyPair with the same name across all 5 regions and copy the private key to `~/.ssh/your-aws-key.pem` (`chmod 600 ~/.ssh/your-aws-key.pem`).
3. Copy `settings.example.json` → `settings.json` in each protocol's benchmark directory and replace `YOUR_AWS_KEY_NAME` and `~/.ssh/your-aws-key.pem` with your actual key name and path.
4. Ensure TCP ports `1500–1600` (Mysticeti / Mahi-Mahi consensus & metrics) and `3000–5000` (Narwhal) are permitted in the benchmark security group across all 5 regions.

---

## 3. Provisioning the Shared 20-Node `gp3` Testbed

```bash
# Create 20 m5d.8xlarge + 200 GB gp3 nodes (4 per region across 5 regions)
cd protocols/Orca-B/benchmark
fab create --nodes=4

# Install system dependencies, Rust 1.85.0, chrony, and build all Narwhal binaries
fab install
(cd ../../Orca-A/benchmark && fab install)
(cd ../../Bullshark/benchmark && fab install)
```
Mysticeti and Mahi-Mahi automatically reuse the exact same 20 running EC2 host IPs via `scripts/run_paper_matrix.py`.

---

## 4. Protocol Parameters & Adversary Alignment

| Protocol | Substrate | Official Protocol Defaults | `A0` / `A1` Delay | `A3` / `A5` Delay |
|---|---|---|---|---|
| `Orca-B` | Narwhal (`gp3`, `RocksDB::open_default`) | `header_size=1000B`, `max_header_delay=200ms`, `batch=500KB`, `gc_depth=50` + validated ABA | `0 ms` (`A1`: `f` crashed) | `5,000 ms` (`A3`: `f` fixed; `A5`: `f` fixed + `n-f` uniform `0..5s`) |
| `Orca-A` | Narwhal (`gp3`, `RocksDB::open_default`) | Same as `Orca-B` without ABA | `0 ms` (`A1`: `f` crashed) | `5,000 ms` (same seed) |
| `Bullshark` | Narwhal (`gp3`, `RocksDB::open_default`) | `header_size=1000B`, `max_header_delay=5000ms`, full-committee `round/2` leader rotation | `0 ms` (`A1`: `f` crashed) | `5,000 ms` (`BULLSHARK_A3_TARGET_STEADY=1` targeted default, `=0` symmetric fixed-`f`; `A5` + `0..5s`) |
| `DAG-Rider` | Narwhal (`BULLSHARK_PURE_FALLBACK=1`) | Pure 4-round coin fallback | `0 ms` (`A1`: `f` crashed) | `5,000 ms` (same as Orca) |
| `Mysticeti` | Uncertified DAG (`fsync=false`) | `leaders=2`, `wave_length=3`, `leader_timeout=1000ms` | `0 ms` (`A1`: `--faults f`) | `5,000 ms` (`DelayA3`/`DelayA5`) + native `Fork-A3/A5` (`start_after=30s`) |
| `Mahi-Mahi` | Uncertified DAG (`fsync=false`) | `leaders=2`, `wave_length=5`, `leader_timeout=1000ms`, `enable_synchronizer=true` | `0 ms` (`A1`: `--faults f`) | `5,000 ms` (`DelayA3`/`DelayA5`) + native `Fork-A3/A5` (`start_after=30s`) |

- **Workload**: `tx_size = 512 B`; `180s × 3` steady-state window (`[t0, t0+180s)` UTC common clock for Narwhal; `warmup=30s`, `[30s..210s]` Prometheus delta for Mysticeti/Mahi-Mahi).
- **Primary Latency Metric**: End-to-End Latency (`local tx creation → replica commit`: Mean, P50, P99), with Narwhal Consensus Latency additionally reported in breakdown plots and tables.

---

## 5. Running the Evaluation Matrix

```bash
# Phase 1: n=20 Narwhal 4 protocols (20 nodes, auto-stops on completion)
tmux new -d -s phase1 'python3 -u scripts/run_paper_matrix.py --phase 1 --auto-stop 2>&1 | tee -a results/live_phase1.log'

# Phase 2: n=20 Mysticeti + Mahi-Mahi + Fork spotlight (20 nodes, auto-stops)
tmux new -d -s phase2 'python3 -u scripts/run_paper_matrix.py --phase 2 --auto-stop 2>&1 | tee -a results/live_phase2.log'
```

## 6. Generating Final Paper Tables, LaTeX Macros & Figures (E5)

```bash
python3 scripts/gen_paper_tables.py results/records --out-dir results/tables
python3 scripts/reproduce_figures.py --snapshot results/tables/n20_master_snapshot.json --out-dir results/figures
```

## 7. Cleanup (Avoid Ongoing AWS Charges)

```bash
cd protocols/Orca-B/benchmark
fab stop      # Stop instances (compute $0/h, keeps EBS)
fab destroy   # Terminate all instances and delete EBS volumes permanently
```
