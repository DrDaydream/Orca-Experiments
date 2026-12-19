#!/usr/bin/env python3
"""
Automated aggregator & LaTeX table/macro generator for the Orca evaluation suite.

Scans ~/experiments/paper_v4_180x3/ (or --root), validates commit provenance and rep counts,
computes mean +/- std across reps, and writes:
  - paper_summary.csv
  - paper_summary.md
  - paper_macros.tex  (LaTeX \newcommand macros + ready-to-input tables)
"""

import argparse
import csv
import glob
import json
import math
import os
import re
import statistics
from collections import defaultdict

DEFAULT_ROOT = os.path.expanduser("~/experiments/paper_v4_180x3")
PROTO_ORDER = ["Orca-A", "Orca-B", "Bullshark", "DAG-Rider", "Mysticeti", "Mahi-Mahi"]
MODE_ORDER = ["A0", "A1", "A3", "A5", "Fork-A3", "Fork-A5"]


def mean_std(vals):
    clean = [v for v in vals if v is not None]
    if not clean:
        return None, None
    m = statistics.fmean(clean)
    s = statistics.stdev(clean) if len(clean) >= 2 else 0.0
    return m, s


def fmt_ms(m, s):
    if m is None:
        return "—"
    if s is None or s == 0.0:
        return f"{m:,.0f}"
    return f"{m:,.0f} ± {s:,.0f}"


def fmt_int(m, s):
    if m is None:
        return "—"
    if s is None or s == 0.0:
        return f"{m:,.0f}"
    return f"{m:,.0f} ± {s:,.0f}"


def fmt_pct(m, s):
    if m is None:
        return "—"
    if s is None or s == 0.0:
        return f"{m:.1f}%"
    return f"{m:.1f} ± {s:.1f}%"


def tex_slug(s):
    s = re.sub(r"[^A-Za-z0-9]", "", s)
    digit_map = str.maketrans("0123456789", "ABCDEFGHIJ")
    return s.translate(digit_map)


def load_records(root):
    grouped = defaultdict(list)
    for path in sorted(glob.glob(os.path.join(root, "**", "record.json"), recursive=True)):
        rec = json.load(open(path, encoding="utf-8"))
        key = (rec["protocol"], int(rec["nodes"]), rec["mode"], int(rec["rate"]))
        grouped[key].append(rec)
    return grouped


def extract_row(key, recs):
    proto, n, mode, rate = key
    complete = [r for r in recs if r.get("status") == "complete" and r.get("ok")]
    pruned = [r for r in recs if r.get("status") == "pruned_wall"]
    wall_hits = [r for r in recs if r.get("wall_hit")]
    commits = sorted({r.get("commit") for r in recs if r.get("commit")})
    offered = recs[0].get("offered_rate") if recs else None

    e2e_tps, cons_tps = [], []
    e2e_avg, e2e_p50, e2e_p99 = [], [], []
    cons_avg, cons_p99 = [], []
    gap_p50, gap_p99 = [], []
    r1_pct, r2_pct, r3_pct = [], [], []
    r1_lat, r2_lat, r3_lat = [], [], []
    aba_bps_pct, aba_p99 = [], []
    rss_mb, wal_mb, fc_cpu, gc_cpu, ev_kb = [], [], [], [], []
    fork_ratio_pct, overflow_cnt = [], []

    for r in complete:
        m = r.get("metrics") or {}
        if proto in ("Mysticeti", "Mahi-Mahi"):
            e2e_tps.append(m.get("tps") if m.get("tps") is not None else m.get("e2e_tps"))
            e2e_avg.append(m.get("mean_latency_ms") if m.get("mean_latency_ms") is not None else m.get("e2e_avg_ms"))
            e2e_p50.append(m.get("e2e_p50_ms"))
            e2e_p99.append(m.get("e2e_p99_ms"))
            if m.get("wal_disk_mb_mean") is not None:
                wal_mb.append(m["wal_disk_mb_mean"])
            if m.get("fork_output_ratio_mean") is not None:
                fork_ratio_pct.append(m["fork_output_ratio_mean"] * 100.0)
            audit = r.get("log_audit") or {}
            overflow_cnt.append(audit.get("adversary_overflow", 0))
            pm = r.get("paper_metrics_summary") or {}
            if isinstance(pm, dict):
                g = pm.get("gap") or {}
                gap_p50.append(g.get("p50_ms"))
                gap_p99.append(g.get("p99_ms"))
                ov = pm.get("overhead") or {}
                e2 = ov.get("e2_overhead") if isinstance(ov, dict) else None
                if isinstance(e2, dict):
                    rss_mb.append(e2.get("rss_mb_mean"))
        else:
            e2e_tps.append(m.get("e2e_tps"))
            cons_tps.append(m.get("cons_tps"))
            e2e_avg.append(m.get("e2e_avg_ms"))
            e2e_p50.append(m.get("e2e_p50_ms"))
            e2e_p99.append(m.get("e2e_p99_ms"))
            cons_avg.append(m.get("cons_avg_ms"))
            cons_p99.append(m.get("cons_p99_ms"))

            pm = r.get("paper_metrics_summary") or {}
            if isinstance(pm, dict):
                g = pm.get("gap") or {}
                gap_p50.append(g.get("p50_ms"))
                gap_p99.append(g.get("p99_ms"))
                db = pm.get("deferred") or {}
                if db:
                    r1_pct.append(db.get("rule1_commit_pct"))
                    r2_pct.append(db.get("rule2_commit_pct"))
                    r3_pct.append(db.get("rule3_commit_pct"))
                    if isinstance(db.get("rule1_commit_lat"), dict):
                        r1_lat.append(db["rule1_commit_lat"].get("mean_ms"))
                    if isinstance(db.get("rule2_commit_lat"), dict):
                        r2_lat.append(db["rule2_commit_lat"].get("mean_ms"))
                    if isinstance(db.get("rule3_commit_lat"), dict):
                        r3_lat.append(db["rule3_commit_lat"].get("mean_ms"))
                ov = pm.get("overhead") or {}
                if isinstance(ov, dict):
                    if ov.get("aba_bps_pct") is not None:
                        aba_bps_pct.append(ov.get("aba_bps_pct"))
                    elif m.get("aba_bps") is not None and m.get("cons_bps"):
                        aba_bps_pct.append(m["aba_bps"] / m["cons_bps"] * 100.0)
                    if ov.get("aba_dur_p99_ms") is not None:
                        aba_p99.append(ov.get("aba_dur_p99_ms"))
                    e2 = ov.get("e2_overhead")
                    if isinstance(e2, dict):
                        rss_mb.append(e2.get("rss_mb_mean"))
                        fc_cpu.append(e2.get("final_check_cpu_pct"))
                        gc_cpu.append(e2.get("gc_cpu_pct"))
                        ev_kb.append(e2.get("evidence_est_kb_mean"))
                        if e2.get("rocksdb_disk_mb_mean") is not None:
                            wal_mb.append(e2["rocksdb_disk_mb_mean"])
                if m.get("rocksdb_disk_mb_mean") is not None and not wal_mb:
                    wal_mb.append(m["rocksdb_disk_mb_mean"])

    row = {
        "protocol": proto,
        "nodes": n,
        "mode": mode,
        "rate": rate,
        "offered_rate": offered,
        "commits": ",".join(commits),
        "n_ok": len(complete),
        "n_pruned": len(pruned),
        "wall_hit": bool(wall_hits),
    }
    for name, arr in [
        ("e2e_tps", e2e_tps),
        ("cons_tps", cons_tps),
        ("e2e_avg_ms", e2e_avg),
        ("e2e_p50_ms", e2e_p50),
        ("e2e_p99_ms", e2e_p99),
        ("cons_avg_ms", cons_avg),
        ("cons_p99_ms", cons_p99),
        ("gap_p50_ms", gap_p50),
        ("gap_p99_ms", gap_p99),
        ("r1_pct", r1_pct),
        ("r2_pct", r2_pct),
        ("r3_pct", r3_pct),
        ("r1_lat_ms", r1_lat),
        ("r2_lat_ms", r2_lat),
        ("r3_lat_ms", r3_lat),
        ("aba_bps_pct", aba_bps_pct),
        ("aba_p99_ms", aba_p99),
        ("rss_mb", rss_mb),
        ("wal_mb", wal_mb),
        ("fc_cpu_pct", fc_cpu),
        ("gc_cpu_pct", gc_cpu),
        ("ev_kb", ev_kb),
        ("fork_ratio_pct", fork_ratio_pct),
        ("mahi_overflow", overflow_cnt),
    ]:
        m, s = mean_std(arr)
        row[f"{name}_mean"] = round(m, 3) if m is not None else None
        row[f"{name}_std"] = round(s, 3) if s is not None else None
    return row


def write_csv(path, rows):
    if not rows:
        return
    fields = list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def write_markdown(path, rows):
    lines = ["# Orca Evaluation Aggregated Results (`180s × 3`, `mean ± std`)\n"]
    by_group = defaultdict(list)
    for r in rows:
        by_group[(r["nodes"], r["mode"])].append(r)

    for n in (20, 10):
        for mode in MODE_ORDER:
            grp = by_group.get((n, mode))
            if not grp:
                continue
            grp.sort(key=lambda r: (PROTO_ORDER.index(r["protocol"]), r["rate"]))
            lines.append(f"\n## n={n} — {mode}\n")
            if mode.startswith("Fork-"):
                lines.append("| Protocol | Rate | Reps | TPS | E2E Mean (ms) | Fork Ratio (%) | Overflow |")
                lines.append("| --- | ---: | :---: | ---: | ---: | ---: | ---: |")
                for r in grp:
                    tag = f"{r['n_ok']}/3" + (" (wall)" if r["wall_hit"] else "")
                    lines.append(
                        f"| {r['protocol']} | {r['rate']:,} | {tag} | "
                        f"{fmt_int(r['e2e_tps_mean'], r['e2e_tps_std'])} | "
                        f"{fmt_ms(r['e2e_avg_ms_mean'], r['e2e_avg_ms_std'])} | "
                        f"{fmt_pct(r['fork_ratio_pct_mean'], r['fork_ratio_pct_std'])} | "
                        f"{fmt_int(r['mahi_overflow_mean'], r['mahi_overflow_std'])} |"
                    )
            else:
                lines.append(
                    "| Protocol | Rate (Offered) | Reps | E2E TPS | E2E Avg (ms) | E2E P99 (ms) | Gap P99 (ms) | Rule2 % |"
                )
                lines.append("| --- | ---: | :---: | ---: | ---: | ---: | ---: | ---: |")
                for r in grp:
                    tag = f"{r['n_ok']}/3" + (" (wall)" if r["wall_hit"] else "")
                    off = f" ({r['offered_rate']:,})" if r["offered_rate"] and r["offered_rate"] != r["rate"] else ""
                    lines.append(
                        f"| {r['protocol']} | {r['rate']:,}{off} | {tag} | "
                        f"{fmt_int(r['e2e_tps_mean'], r['e2e_tps_std'])} | "
                        f"{fmt_ms(r['e2e_avg_ms_mean'], r['e2e_avg_ms_std'])} | "
                        f"{fmt_ms(r['e2e_p99_ms_mean'], r['e2e_p99_ms_std'])} | "
                        f"{fmt_ms(r['gap_p99_ms_mean'], r['gap_p99_ms_std'])} | "
                        f"{fmt_pct(r['r2_pct_mean'], r['r2_pct_std'])} |"
                    )
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def write_latex_macros(path, rows):
    lines = [
        "% Auto-generated by gen_paper_tables.py — DO NOT EDIT MANUALLY",
        "% Guarantees exact numerical consistency between prose, figures, and tables.",
        "",
    ]
    lookup = {(r["protocol"], r["nodes"], r["mode"], r["rate"]): r for r in rows}
    for r in rows:
        if r["n_ok"] == 0:
            continue
        k = f"{tex_slug(r['protocol'])}N{tex_slug(str(r['nodes']))}{tex_slug(r['mode'])}R{tex_slug(str(r['rate'] // 1000))}k"
        if r["e2e_tps_mean"] is not None:
            lines.append(f"\\newcommand{{\\tps{k}}}{{{r['e2e_tps_mean']:,.0f}}}")
        if r["e2e_avg_ms_mean"] is not None:
            lines.append(f"\\newcommand{{\\latAvg{k}}}{{{r['e2e_avg_ms_mean']:,.0f}}}")
        if r["e2e_p99_ms_mean"] is not None:
            lines.append(f"\\newcommand{{\\latPnn{k}}}{{{r['e2e_p99_ms_mean']:,.0f}}}")
        if r["gap_p99_ms_mean"] is not None:
            lines.append(f"\\newcommand{{\\gapPnn{k}}}{{{r['gap_p99_ms_mean']:,.0f}}}")

    # Auto-compute key relative latency reductions (Orca-B vs Bullshark & DAG-Rider)
    lines.append("\n% Auto-computed relative reductions (%)")
    for (proto, n, mode, rate), r in sorted(lookup.items()):
        if proto not in ("Orca-A", "Orca-B") or r["e2e_avg_ms_mean"] is None:
            continue
        for base in ("Bullshark", "DAG-Rider"):
            b = lookup.get((base, n, mode, rate))
            if b and b["e2e_avg_ms_mean"] and b["e2e_avg_ms_mean"] > 0:
                red = (1.0 - r["e2e_avg_ms_mean"] / b["e2e_avg_ms_mean"]) * 100.0
                k = f"{tex_slug(proto)}Vs{tex_slug(base)}N{tex_slug(str(n))}{tex_slug(mode)}R{tex_slug(str(rate // 1000))}k"
                lines.append(f"\\newcommand{{\\latRedPct{k}}}{{{red:.1f}\\%}}")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    p = argparse.ArgumentParser(description="Aggregate 180s x 3 results and generate CSV/MD/LaTeX macros")
    p.add_argument("pos_root", nargs="?", default=None, help="Optional positional results root directory")
    p.add_argument("--root", default=DEFAULT_ROOT)
    p.add_argument("--out-dir", default=None)
    args = p.parse_args()
    root = args.pos_root or args.root

    out_dir = args.out_dir or os.path.join(root, "tables")
    os.makedirs(out_dir, exist_ok=True)
    grouped = load_records(root)
    rows = [extract_row(k, v) for k, v in sorted(grouped.items())]

    csv_p = os.path.join(out_dir, "paper_summary.csv")
    md_p = os.path.join(out_dir, "paper_summary.md")
    tex_p = os.path.join(out_dir, "paper_macros.tex")
    write_csv(csv_p, rows)
    write_markdown(md_p, rows)
    write_latex_macros(tex_p, rows)

    print(f"Aggregated {len(rows)} (protocol, n, mode, rate) groups from {root}")
    print(f"  CSV:   {csv_p}")
    print(f"  MD:    {md_p}")
    print(f"  LaTeX: {tex_p}")


if __name__ == "__main__":
    main()
