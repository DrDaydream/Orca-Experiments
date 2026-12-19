# Artifact Appendix — Orca Evaluation Suite

## A.1 Description & Requirements

### A.1.1 How to Access
The complete artifact package **`Orca-Experiments`** uses a single-repository, multi-branch GitHub structure (`main` for documentation, scripts, and archived results; five locked branches `orca-b`, `orca-a`, `bullshark`, `mysticeti`, `mahi-mahi` cloned via `./clone_protocols.sh`), together with a self-contained Zenodo archival `.tar.gz` with all five `protocols/*` directories pre-populated:
- **Persistent Archive (Zenodo DOI)**: `<TO_BE_FILLED_UPON_RELEASE>`
- **Source Repository**: `https://github.com/DrDaydream/Orca-Experiments`
- **Target Badges**: **Available** and **Functional**

### A.1.2 Hardware Dependencies
- **Functional / Kick-the-Tires Evaluation (Single Machine)**: Any Ubuntu 24.04 x86_64 machine with ≥ 8 vCPUs, ≥ 16 GB RAM, and ≥ 30 GB free disk space (no AWS account required).
- **Full Geo-Distributed Evaluation (AWS, optional)**: 20 × `m5d.8xlarge` instances (32 vCPUs, 128 GB RAM, 200 GB `gp3` EBS) distributed evenly across 5 AWS regions (`us-east-1`, `eu-north-1`, `ap-southeast-2`, `us-west-1`, `ap-northeast-1`), plus 1 controller node. All 6 protocols share the exact same 20 physical instances.

### A.1.3 Software Dependencies
- Ubuntu 24.04 LTS, Rust `1.85.0`, Clang 14, CMake, OpenSSL dev libraries, `tmux`, `chrony`, Python 3.10+ (`fabric`, `paramiko`, `pyyaml`, `pytest`, `matplotlib`, `numpy`).

### A.1.4 Benchmarks
Synthetic 512 B transaction workloads generated across `A0` (fault-free), `A1` (`f` crash-stop), `A3` (unified 5,000 ms targeted proposer delay), `A5` (unified 5,000 ms network proposer delay), and native equivocation `Fork-A3/A5` (uncertified DAG baselines).

---

## A.2 Artifact Installation & Configuration

Complete step-by-step instructions are provided in:
- `LOCAL_README.md`: Single-machine dependency installation and `fab local` setup (~5 min).
- `AWS_README.md`: Multi-region AWS provisioning and `run_paper_matrix.py` configuration.

---

## A.3 Experiment Workflow & Major Claims

- **(C1) Throughput-Latency Comparison Across 6 Protocols (E1)**: `Orca-B`, `Orca-A`, `Bullshark`, `DAG-Rider`, `Mysticeti`, and `Mahi-Mahi` over `n=20` (`180s × 3`, `gp3`) across `A0/A1/A3/A5` and `Fork-A3/A5`. Verified locally at 4-node scale via `./kick_the_tires.sh` and offline via archived `results/`.
- **(C2) Runtime, Memory & Storage Overhead Profiling (E2)**: Built-in 5-second `E2_OVERHEAD` counters (evidence retention entries/KB, repeated finalization checks count/CPU%/max µs, ABA instances/CPU%/bandwidth/latency, GC calls/CPU%/pruned entries, process `VmRSS`) plus post-run RocksDB/WAL disk footprint (`du -sb`).
- **(C3) Deferred vs. Recovery Path Analysis & Replica Delivery Gap (E3, E4)**: Extracted directly from honest replica logs via `scripts/analyze_paper_metrics.py`, reporting Rule 1/2/3 ratios, recovery-path latencies, and first-to-last honest replica delivery gap (P50 / P99).
- **(C4) Traceable Paper Tables & Figures (E5)**: `scripts/gen_paper_tables.py` and `scripts/reproduce_figures.py` deterministically regenerate `paper_summary.{csv,md}`, `paper_macros.tex`, and Figs. 1–6 directly from archived `results/`.

---

## A.4 Evaluation & Expected Results

1. **Kick-the-Tires (~10–15 min)**: Execute `./clone_protocols.sh && ./kick_the_tires.sh` on a single machine. Expected outcome: all 5 protocol unit-test suites pass with 0 failures, 4-node `fab local` runs complete with positive throughput across `A0` and `A3`, and `analyze_paper_metrics.py` prints non-empty `first_to_last_gap` (E4), `deferred_breakdown` (E3), and `e2_overhead` (E2) records.
2. **Offline Table & Figure Reproduction (<10 s)**: Run `gen_paper_tables.py` and `reproduce_figures.py` (automatically invoked in Step 3 of `kick_the_tires.sh`) on the archived `results/` to verify exact numerical consistency with every table and figure in the paper.
