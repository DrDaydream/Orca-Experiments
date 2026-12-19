#!/usr/bin/env bash
# Quick Local Verification Script (~10-15 min on a single Ubuntu 24.04 machine)
# Verifies: (1) all 5 protocol unit test suites, (2) 4-node local runs of Narwhal protocols
# under A0 and A3, (3) E2/E3/E4 metric extraction via analyze_paper_metrics.py, and
# (4) offline table + figure reproduction from archived results/.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
export RUSTUP_TOOLCHAIN="${RUSTUP_TOOLCHAIN:-1.85.0}"

if [ ! -d "$ROOT/protocols/Orca-B" ] || [ ! -d "$ROOT/protocols/Mahi-Mahi" ]; then
  echo "=== [0/3] Populating protocols/* from repository branches via clone_protocols.sh ==="
  bash "$ROOT/clone_protocols.sh"
fi

echo "=== [1/3] Running unit tests across all 5 protocol repositories ==="
(cd "$ROOT/protocols/Orca-B"    && cargo test -p store -p primary -p worker -p consensus --features benchmark --quiet)
(cd "$ROOT/protocols/Orca-A"    && cargo test -p store -p primary -p worker -p consensus --features benchmark --quiet)
(cd "$ROOT/protocols/Bullshark" && cargo test -p store -p primary -p worker -p consensus --features benchmark --quiet)
(cd "$ROOT/protocols/Mysticeti" && cargo test -p mysticeti-core adversary --quiet)
(cd "$ROOT/protocols/Mahi-Mahi" && cargo test -p mysticeti-core adversary --quiet)
echo "All 5 protocol unit-test suites PASSED."

echo "=== [2/3] Running 4-node local smoke benchmarks (30s, A0 & A3) ==="
(cd "$ROOT/protocols/Orca-B/benchmark" && fab local --nodes=4 --rate=10000 --duration=30 --adversary=A0 --header-size=1000)
echo "--- Extracting E2/E3/E4 metrics from Orca-B local A0 logs ---"
python3 "$ROOT/scripts/analyze_paper_metrics.py" "$ROOT/protocols/Orca-B/benchmark/logs"

(cd "$ROOT/protocols/Orca-B/benchmark" && fab local --nodes=4 --rate=10000 --duration=30 --adversary=A3 --byzantine-ids=0 --delay-ms=5000 --seed=1 --header-size=1000)
echo "--- Extracting E2/E3/E4 metrics from Orca-B local A3 logs ---"
python3 "$ROOT/scripts/analyze_paper_metrics.py" "$ROOT/protocols/Orca-B/benchmark/logs"

(cd "$ROOT/protocols/Orca-A/benchmark" && fab local --nodes=4 --rate=10000 --duration=30 --adversary=A0 --header-size=1000)
echo "--- Extracting E2/E3/E4 metrics from Orca-A local A0 logs ---"
python3 "$ROOT/scripts/analyze_paper_metrics.py" "$ROOT/protocols/Orca-A/benchmark/logs"

(cd "$ROOT/protocols/Bullshark/benchmark" && fab local --nodes=4 --rate=10000 --duration=30 --adversary=A0)
echo "--- Extracting E2/E3/E4 metrics from Bullshark local A0 logs ---"
python3 "$ROOT/scripts/analyze_paper_metrics.py" "$ROOT/protocols/Bullshark/benchmark/logs"

echo "=== [3/3] Checking archived result table & figure reproduction ==="
if [ -d "$ROOT/results/records" ] && [ -f "$ROOT/scripts/gen_paper_tables.py" ]; then
  python3 "$ROOT/scripts/gen_paper_tables.py" "$ROOT/results/records" --out-dir "$ROOT/results/tables_repro"
fi
if [ -f "$ROOT/results/tables/n20_master_snapshot.json" ] && [ -f "$ROOT/scripts/reproduce_figures.py" ]; then
  if python3 -c "import matplotlib, numpy" 2>/dev/null; then
    python3 "$ROOT/scripts/reproduce_figures.py" \
      --snapshot "$ROOT/results/tables/n20_master_snapshot.json" \
      --out-dir "$ROOT/results/figures_repro"
  else
    echo "[NOTE] Install matplotlib and numpy (pip3 install matplotlib numpy) to reproduce Figs. 1-6."
  fi
fi

echo "=== KICK-THE-TIRES VERIFICATION COMPLETE ==="
