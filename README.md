# Orca-Experiments — Evaluation & Artifact Package

This repository is the unified evaluation and artifact package for **Orca**, supporting **Available** and **Functional** artifact verification.

## Repository Layout & Branch Organization

This repository uses a clean **single-repo, multi-branch layout**:
- **`main` branch** (default): documentation, orchestration/analysis/figure-reproduction scripts, `clone_protocols.sh`, `kick_the_tires.sh`, and complete archived `n=20` AWS evaluation `results/` (`record.json`s, summary tables, LaTeX macros, and figures).
- **5 protocol branches** (each holding one clean, locked protocol implementation). All implementations below are derived from publicly available Apache-2.0 upstream repositories—namely [asonnino/narwhal](https://github.com/asonnino/narwhal) (including its [`bullshark-fallback`](https://github.com/asonnino/narwhal/tree/bullshark-fallback) branch), [MystenLabs/project-mysticeti](https://github.com/MystenLabs/project-mysticeti), and [PasinduTennage/mahi-mahi-consensus](https://github.com/PasinduTennage/mahi-mahi-consensus/tree/consensus-rework)—with original license and copyright notices preserved in each branch:
  - `orca-b` — **Orca-B** (GRBC + validated ABA fast/fallback, built on the Narwhal substrate from [asonnino/narwhal](https://github.com/asonnino/narwhal) [[paper]](https://arxiv.org/abs/2105.11827), with the worker layer from [`Bullshark-Ubuntu24`](https://github.com/DrDaydream/Bullshark-Ubuntu24)). Modified code: [branch `orca-b`](https://github.com/DrDaydream/Orca-Experiments/tree/orca-b) · [DrDaydream/Orca-B (`adversary-experiments`)](https://github.com/DrDaydream/Orca-B/tree/adversary-experiments).
  - `orca-a` — **Orca-A** (GRBC + 3-rule fallback, built on the Narwhal substrate from [asonnino/narwhal](https://github.com/asonnino/narwhal) [[paper]](https://arxiv.org/abs/2105.11827), with the worker layer from [`Bullshark-Ubuntu24`](https://github.com/DrDaydream/Bullshark-Ubuntu24)). Modified code: [branch `orca-a`](https://github.com/DrDaydream/Orca-Experiments/tree/orca-a) · [DrDaydream/Orca-A (`adversary-experiments`)](https://github.com/DrDaydream/Orca-A/tree/adversary-experiments).
  - `bullshark` — **Bullshark** (asynchronous fallback with full-committee steady-state rotation, ported from [asonnino/narwhal (`bullshark-fallback`)](https://github.com/asonnino/narwhal/tree/bullshark-fallback) [[paper]](https://arxiv.org/abs/2201.05677)) & **DAG-Rider** (pure 4-round fallback [[paper]](https://arxiv.org/abs/2102.08325)) on Narwhal. Modified code: [branch `bullshark`](https://github.com/DrDaydream/Orca-Experiments/tree/bullshark) · [DrDaydream/Bullshark-Ubuntu24](https://github.com/DrDaydream/Bullshark-Ubuntu24).
  - `mysticeti` — **Mysticeti** baseline (uncertified single-layer DAG, adapted from [MystenLabs/project-mysticeti](https://github.com/MystenLabs/project-mysticeti) [[paper]](https://arxiv.org/abs/2310.14821)). Modified code: [branch `mysticeti`](https://github.com/DrDaydream/Orca-Experiments/tree/mysticeti).
  - `mahi-mahi` — **Mahi-Mahi** baseline (uncertified single-layer DAG, adapted from [PasinduTennage/mahi-mahi-consensus (`consensus-rework`)](https://github.com/PasinduTennage/mahi-mahi-consensus/tree/consensus-rework) [[paper]](https://arxiv.org/abs/2410.08670)). Modified code: [branch `mahi-mahi`](https://github.com/DrDaydream/Orca-Experiments/tree/mahi-mahi).

Run `./clone_protocols.sh` once after cloning `main` to populate all 5 subdirectories under `protocols/` (the Zenodo archival `.tar.gz` already includes all 5 `protocols/*` directories pre-populated):

```text
Orca-Experiments/
├── README.md                    # Overview & paper-to-artifact claim mapping (this file)
├── LOCAL_README.md              # Single-machine `fab local` & 15-min Kick-the-Tires guide (Functional)
├── AWS_README.md                # Multi-region 20-node AWS `m5d.8xlarge + gp3` reproduction guide
├── ARTIFACT_APPENDIX.md         # Artifact Appendix (installation, workflow, and claim mapping)
├── clone_protocols.sh           # Clones the 5 protocol branches into protocols/*
├── kick_the_tires.sh            # 15-minute single-machine verification across all 6 protocols + figures
├── scripts/
│   ├── run_paper_matrix.py      # 6-protocol automated AWS benchmark orchestrator
│   ├── analyze_paper_metrics.py # Post-hoc analyzer for E2 (overhead), E3 (path latency), E4 (replica gap)
│   ├── gen_paper_tables.py      # Single-source-of-truth CSV/Markdown/LaTeX macro generator (E5)
│   └── reproduce_figures.py     # One-command 300-DPI PNG + vector PDF generator for Figs. 1–6
├── protocols/                   # Populated by ./clone_protocols.sh (pre-populated in Zenodo archive)
│   ├── Orca-B/                  # branch: orca-b
│   ├── Orca-A/                  # branch: orca-a
│   ├── Bullshark/               # branch: bullshark
│   ├── Mysticeti/               # branch: mysticeti
│   └── Mahi-Mahi/               # branch: mahi-mahi
└── results/
    ├── records/                 # Archived per-run `record.json` metadata (477 main + 26 E2 probes)
    ├── tables/                  # `n20_master_snapshot.json`, `paper_summary.{csv,md}`, `paper_macros.tex`, `table2_e2_overhead.{tex,md}`
    └── figures/                 # Reproduced 300-DPI PNG & vector PDF files for Figs. 1–6
```

## Paper Claims & Artifact Mapping

| Evaluation Claim | Artifact Component | Reproduction Guide |
|---|---|---|
| **E1**: 6-protocol comparison (`Orca-B`, `Orca-A`, `Bullshark`, `DAG-Rider`, `Mysticeti`, `Mahi-Mahi`) across `n=20`, `A0/A1/A3/A5` (`180s × 3`) and `Fork-A3/A5` | `protocols/*`, `scripts/run_paper_matrix.py`, `results/` | [LOCAL_README.md](./LOCAL_README.md) (4-node local smoke) / [AWS_README.md](./AWS_README.md) (full AWS) |
| **E2**: Runtime, memory, and storage overhead of evidence retention, repeated finalization checks, ABA, and GC | 5-second `E2_OVERHEAD` telemetry + post-run RocksDB/WAL `du -sb`, parsed by `scripts/analyze_paper_metrics.py` | Both guides (`E2_OVERHEAD` logged automatically) |
| **E3**: Deferred vs. recovery path frequency and recovery-path delay | `Commit rule stats` + `scripts/analyze_paper_metrics.py` | Both guides |
| **E4**: Median (P50) & P99 time difference between first and last honest replica delivering each tx | `first_to_last_gap` across all 6 protocols (`primary-*.log` & `COMMIT_TS`) | Both guides |
| **E5**: Exact consistency between abstract, main body, tables, and plots | `scripts/gen_paper_tables.py` + `scripts/reproduce_figures.py` | One-command offline reproduction below |

## Quick Start

- **Evaluating `Functional` (~10–15 minutes, single Ubuntu 24.04 machine, no AWS required)**:
  ```bash
  ./clone_protocols.sh
  ./kick_the_tires.sh
  ```
- **Reproducing all paper tables, LaTeX macros, and Figs. 1–6 offline from archived `results/` (<10 seconds)**:
  ```bash
  python3 scripts/gen_paper_tables.py results/records --out-dir results/tables_repro
  python3 scripts/reproduce_figures.py --snapshot results/tables/n20_master_snapshot.json --out-dir results/figures_repro
  ```
- **Re-running the full 20-node multi-region AWS evaluation**: follow [AWS_README.md](./AWS_README.md).
