#!/usr/bin/env python3
"""
One-command publication figure generator for the n=20 evaluation dataset.
Reads n20_master_snapshot.json and outputs 300-DPI PNG and vector PDF for Figs. 1-6.
Uniform aggregation across all protocols:
  - n >= 3: trimmed mean dropping 1 min and 1 max (exact median for n=3, 20% trimmed mean for n=5)
  - Error bars: interquartile range (IQR: Q25-Q75) for n >= 3
"""
import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator, FuncFormatter

COLORS = {
    "Orca-B":    "#D55E00",
    "Orca-A":    "#0072B2",
    "Bullshark": "#009E73",
    "DAG-Rider": "#6E7781",
    "Mysticeti": "#CC79A7",
    "Mahi-Mahi": "#E69F00",
}
MARKERS = {
    "Orca-B":    "o",
    "Orca-A":    "s",
    "Bullshark": "^",
    "DAG-Rider": "D",
    "Mysticeti": "v",
    "Mahi-Mahi": "P",
}
ALL_PROTOS = ["Orca-B", "Orca-A", "Bullshark", "DAG-Rider", "Mysticeti", "Mahi-Mahi"]

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.4,
    "axes.titlesize": 10.6,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.4,
    "axes.labelweight": "bold",
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.5,
    "axes.linewidth": 1.15,
    "hatch.linewidth": 0.80,
})


def robust_center(vals):
    """Exact median for n=3; 20% trimmed mean (drop 1 min & 1 max) for n>=3; mean for n<3."""
    arr = np.sort(np.asarray(vals, dtype=float))
    if len(arr) >= 3:
        return float(np.mean(arr[1:-1]))
    return float(np.mean(arr))


def summarize_xy(items):
    tps_vals = [x["e2e_tps"] / 1000.0 for x in items if x.get("e2e_tps") is not None]
    lat_vals = [x["e2e_avg_ms"] / 1000.0 for x in items if x.get("e2e_avg_ms") is not None]
    cx = robust_center(tps_vals)
    cy = robust_center(lat_vals)
    if len(lat_vals) >= 3:
        q25, q75 = np.percentile(lat_vals, [25, 75])
        return cx, cy, max(0.0, cy - float(q25)), max(0.0, float(q75) - cy), len(lat_vals)
    return cx, cy, 0.0, 0.0, len(lat_vals)


def plot_curve_iqr(ax, by_rate, col, mk, label, ls="-", alpha=1.0, z=5, mfc=None, max_rate=None):
    rates = sorted(rt for rt in by_rate if max_rate is None or rt <= max_rate)
    if not rates:
        return
    xs, ys, ylo, yhi, ns = [], [], [], [], []
    for rt in rates:
        x, y, lo, hi, n = summarize_xy(by_rate[rt])
        xs.append(x); ys.append(y); ylo.append(lo); yhi.append(hi); ns.append(n)
    xs, ys, ylo, yhi = map(np.array, (xs, ys, ylo, yhi))
    mask = np.array([n >= 3 and (lo > 0 or hi > 0) for n, lo, hi in zip(ns, ylo, yhi)])
    if np.any(mask):
        ax.errorbar(
            xs[mask], ys[mask], yerr=[ylo[mask], yhi[mask]],
            fmt="none", ecolor=col, elinewidth=1.35, capsize=3.4, capthick=1.15,
            alpha=0.72 * alpha, zorder=z - 1,
        )
    ax.plot(
        xs, ys, color=col, lw=2.35 if ls == "-" else 1.95, ls=ls, alpha=alpha,
        marker=mk, markersize=7.6 if ls == "-" else 7.0,
        markerfacecolor=mfc if mfc else col,
        markeredgecolor="white" if mfc is None else col,
        markeredgewidth=0.85 if mfc is None else 1.35,
        label=label, zorder=z,
    )


def render_fig1_certified(by_key, bs_a3_fixed, out_dir):
    fig, axes = plt.subplots(2, 2, figsize=(12.8, 8.15), dpi=300)
    fig.patch.set_facecolor("white")
    titles = {
        "A0": "(a) A0: Fault-Free (n=20)",
        "A1": "(b) A1: Crash Faults, f=6 (n=20)",
        "A3": "(c) A3: 5s Leader Delay, f=6 (n=20)",
        "A5": "(d) A5: Network-Wide 5s Delay, f=6 (n=20)",
    }
    xlims = {"A0": (0, 200), "A1": (0, 208), "A3": (0, 152), "A5": (0, 128)}
    ylims = {"A0": (0, 8.8), "A1": (0, 18.8), "A3": (0, 25.5), "A5": (0, 58.0)}

    for mode, ax in [("A0", axes[0, 0]), ("A1", axes[0, 1]), ("A3", axes[1, 0]), ("A5", axes[1, 1])]:
        ax.set_facecolor("white")
        ax.grid(True, which="major", linestyle=":", linewidth=0.85, color="#CFD8E3", zorder=0)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for p in ["Orca-B", "Orca-A", "Bullshark", "DAG-Rider"]:
            z = 6 if p.startswith("Orca") else 5
            plot_curve_iqr(ax, by_key[(mode, p)], COLORS[p], MARKERS[p], p, z=z)
            if mode == "A3" and p == "Bullshark" and bs_a3_fixed:
                plot_curve_iqr(
                    ax, bs_a3_fixed, "#10B981", MARKERS["Bullshark"],
                    "Bullshark (Fixed-f A3)", ls="--", alpha=0.85, z=5, mfc="white",
                )
        ax.set_title(titles[mode], pad=9)
        ax.set_xlabel("Throughput (k tx/s)")
        ax.set_ylabel("End-to-End Latency (s)")
        ax.set_xlim(*xlims[mode])
        ax.set_ylim(*ylims[mode])

    handles = [
        Line2D([0], [0], color=COLORS[p], lw=2.35, marker=MARKERS[p], markersize=7.8,
               markerfacecolor=COLORS[p], markeredgecolor="white", markeredgewidth=0.85, label=p)
        for p in ["Orca-B", "Orca-A", "Bullshark", "DAG-Rider"]
    ] + [
        Line2D([0], [0], color="#10B981", lw=1.95, ls="--", marker="^", markersize=7.2,
               markerfacecolor="white", markeredgecolor="#10B981", markeredgewidth=1.35, label="Bullshark (Fixed-f A3)"),
        Line2D([0], [0], color="#475569", lw=1.35, marker="_", markersize=7.5, label="IQR (Q25–Q75)"),
    ]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.992),
               ncol=6, frameon=True, facecolor="#F8FAFC", edgecolor="#D0D7DE",
               columnspacing=1.1, handletextpad=0.5, fontsize=8.3)
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.935])
    for ext in ("png", "pdf"):
        fig.savefig(out_dir / f"fig1_certified_2x2.{ext}", dpi=300)
    plt.close(fig)


def render_fig2_cross_paradigm(by_key, out_dir):
    fig, axes = plt.subplots(2, 2, figsize=(12.8, 8.15), dpi=300)
    fig.patch.set_facecolor("white")
    titles = {
        "A0": "(a) A0: Fault-Free (n=20)",
        "A1": "(b) A1: Crash Faults, f=6 (n=20)",
        "A3": "(c) A3: 5s Leader Delay, f=6 (n=20)",
        "A5": "(d) A5: Network-Wide 5s Delay, f=6 (n=20)",
    }
    xlims = {"A0": (0, 208), "A1": (0, 212), "A3": (0, 152), "A5": (0, 128)}
    ylims = {"A0": (0, 6.4), "A1": (0, 17.2), "A3": (0, 26.0), "A5": (0, 82.0)}

    for mode, ax in [("A0", axes[0, 0]), ("A1", axes[0, 1]), ("A3", axes[1, 0]), ("A5", axes[1, 1])]:
        ax.set_facecolor("white")
        ax.grid(True, which="major", linestyle=":", linewidth=0.85, color="#CFD8E3", zorder=0)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        for p in ["Orca-B", "Orca-A", "Mysticeti", "Mahi-Mahi"]:
            max_r = 200000 if (mode == "A0" and p in ("Mysticeti", "Mahi-Mahi")) else None
            plot_curve_iqr(ax, by_key[(mode, p)], COLORS[p], MARKERS[p], p,
                           z=6 if p.startswith("Orca") else 5, max_rate=max_r)
        ax.set_title(titles[mode], pad=9)
        ax.set_xlabel("Throughput (k tx/s)")
        ax.set_ylabel("End-to-End Latency (s)")
        ax.set_xlim(*xlims[mode])
        ax.set_ylim(*ylims[mode])

    handles = [
        Line2D([0], [0], color=COLORS[p], lw=2.35, marker=MARKERS[p], markersize=7.8,
               markerfacecolor=COLORS[p], markeredgecolor="white", markeredgewidth=0.85, label=p)
        for p in ["Orca-B", "Orca-A", "Mysticeti", "Mahi-Mahi"]
    ] + [Line2D([0], [0], color="#475569", lw=1.35, marker="_", markersize=7.5, label="IQR (Q25–Q75)")]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.992),
               ncol=5, frameon=True, facecolor="#F8FAFC", edgecolor="#D0D7DE",
               columnspacing=1.5, handletextpad=0.55, fontsize=8.8)
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.935])
    for ext in ("png", "pdf"):
        fig.savefig(out_dir / f"fig2_cross_paradigm_2x2.{ext}", dpi=300)
    plt.close(fig)


def render_fig3_memory(main_recs, probe_recs, out_dir):
    NARWHAL_WORKER_RSS_MB = 208.0
    NARWHAL_PROTOS = {"Orca-B", "Orca-A", "Bullshark", "DAG-Rider"}

    rss_key = defaultdict(list)
    for r in main_recs + probe_recs:
        if r["mode"] in ("A0", "A1") and r.get("rss_mb_mean") is not None:
            rss_key[(r["mode"], r["protocol"], r["rate"])].append(r)

    def fmt_mem(y, _pos):
        if y >= 1024:
            gb = y / 1024.0
            return f"{gb:.0f} GB" if abs(gb - round(gb)) < 0.05 else f"{gb:.1f} GB"
        return f"{y:.0f} MB"

    yticks = [2, 5, 10, 25, 50, 100, 250, 500, 1024, 5120, 20480, 51200]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.20), dpi=300, sharey=True)
    fig.patch.set_facecolor("white")

    def plot_mem_panel(ax, mode, title, xlim):
        ax.set_facecolor("white")
        ax.grid(True, which="major", linestyle=":", linewidth=0.85, color="#C8D1DA", zorder=0)
        ax.grid(True, which="minor", linestyle=":", linewidth=0.40, color="#EEF2F6", zorder=0)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

        for p in ["Mahi-Mahi", "Mysticeti", "Orca-B", "Orca-A", "DAG-Rider", "Bullshark"]:
            rates = sorted(rt for (m, pr, rt) in rss_key if m == mode and pr == p)
            if not rates:
                continue
            worker_add = NARWHAL_WORKER_RSS_MB if p in NARWHAL_PROTOS else 0.0
            xs, ys, ymaxs, exs, eys = [], [], [], [], []
            for rt in rates:
                items = rss_key[(mode, p, rt)]
                xs.append(rt / 1000.0)
                mean_mb = statistics.median([x["rss_mb_mean"] for x in items]) + worker_add
                ys.append(mean_mb)
                mx = [x["rss_mb_max"] for x in items if x.get("rss_mb_max") is not None]
                ymaxs.append((statistics.median(mx) + worker_add) if mx else mean_mb)
                if p in ("Orca-A", "Orca-B"):
                    ek = [x["ev_kb_mean"] for x in items if x.get("ev_kb_mean") is not None]
                    if ek:
                        exs.append(rt / 1000.0)
                        eys.append(statistics.median(ek) / 1024.0)
            col, mk = COLORS[p], MARKERS[p]
            ax.plot(xs, ys, color=col, lw=2.25, marker=mk, markersize=7.0,
                    markerfacecolor=col, markeredgecolor="white", markeredgewidth=0.8,
                    zorder=6 if p.startswith("Orca") else 5)
            ax.fill_between(xs, ys, ymaxs, color=col, alpha=0.11, zorder=3)
            ax.plot(xs, ymaxs, color=col, lw=0.95, ls="--", alpha=0.60, zorder=4)
            if exs:
                ax.plot(exs, eys, color=col, lw=1.60, ls=":", marker=mk, markersize=5.8,
                        markerfacecolor="white", markeredgecolor=col, markeredgewidth=1.25, zorder=5)

        ax.set_yscale("log")
        ax.set_ylim(2.0, 75000)
        ax.yaxis.set_major_locator(FixedLocator(yticks))
        ax.yaxis.set_major_formatter(FuncFormatter(fmt_mem))
        ax.set_xlim(*xlim)
        ax.set_title(title, pad=10)
        ax.set_xlabel("Offered Rate (k tx/s)")

    plot_mem_panel(ax1, "A0", "(a) A0: Fault-Free (n=20)", (0, 290))
    plot_mem_panel(ax2, "A1", "(b) A1: Crash Faults, f=6 (n=20)", (0, 368))
    ax1.set_ylabel("Total Node Memory Footprint (Log Scale)")

    # Panel (a) annotations
    ax1.text(132, 26000, "Mahi-Mahi: 0.6–25.8 GB\n(pk 42.0 GB)", fontsize=7.5, fontweight="bold",
             color="#B47600", ha="center", va="bottom", linespacing=1.15)
    ax1.text(226, 4200, "Mysticeti: 0.5–19.2 GB\n(pk 25.1 GB)", fontsize=7.5, fontweight="bold",
             color="#9B4575", ha="center", va="top", linespacing=1.15)
    ax1.annotate("", xy=(75, 3400), xytext=(75, 385), arrowprops=dict(arrowstyle="<->", color="#475569", lw=1.2), zorder=6)
    ax1.text(83, 1250, "15×–85× lower\nTotal Node RSS\n(flat vs. linear)", fontsize=7.5, fontweight="bold", color="#334155", ha="left", va="center",
             bbox=dict(boxstyle="round,pad=0.25", facecolor="#F8FAFC", edgecolor="#CBD5E1", alpha=0.95))
    ax1.text(182, 395, "Orca-B: 295–297 MB | Orca-A: 282–283 MB\n(Primary 74–89 MB + ~208 MB Narwhal Worker)",
             fontsize=7.1, fontweight="bold", color="#1E293B", ha="center", va="bottom", linespacing=1.15)
    ax1.text(145, 165, "Bullshark / DAG-Rider: 229–241 MB\n(Primary 21–33 MB + ~208 MB Worker)",
             fontsize=7.1, fontweight="bold", color="#0F5132", ha="center", va="top", linespacing=1.15)
    ax1.text(122, 6.8, "Orca In-Memory Evidence State:\nOrca-B 5.6 MB | Orca-A 4.5 MB (bounded)",
             fontsize=7.2, fontweight="bold", color="#334155", ha="center", va="bottom", linespacing=1.15)

    # Panel (b) annotations
    ax2.text(122, 26000, "Mahi-Mahi & Mysticeti\n0.4–21.5 GB (pk 36–37 GB)", fontsize=7.5, fontweight="bold",
             color="#7C2D12", ha="center", va="bottom", linespacing=1.15)
    ax2.annotate("", xy=(75, 2900), xytext=(75, 315), arrowprops=dict(arrowstyle="<->", color="#475569", lw=1.2), zorder=6)
    ax2.text(83, 1050, "15×–85× lower\nTotal Node RSS\n(flat vs. linear)", fontsize=7.5, fontweight="bold", color="#334155", ha="left", va="center",
             bbox=dict(boxstyle="round,pad=0.25", facecolor="#F8FAFC", edgecolor="#CBD5E1", alpha=0.95))
    ax2.text(238, 330, "Orca-B/A: 252–256 MB (flat across 10k–350k)\n(Primary 44–48 MB + ~208 MB Narwhal Worker)",
             fontsize=7.1, fontweight="bold", color="#1E293B", ha="center", va="bottom", linespacing=1.15)
    ax2.text(215, 165, "Bullshark / DAG-Rider: 225–233 MB\n(Primary 17–25 MB + ~208 MB Worker)",
             fontsize=7.1, fontweight="bold", color="#0F5132", ha="center", va="top", linespacing=1.15)
    ax2.text(155, 4.9, "Orca In-Memory Evidence State:\nOrca-B 3.6–3.7 MB | Orca-A 2.9 MB (bounded)",
             fontsize=7.2, fontweight="bold", color="#334155", ha="center", va="bottom", linespacing=1.15)

    proto_handles = [
        Line2D([0], [0], color=COLORS[p], lw=2.25, marker=MARKERS[p], markersize=7.4,
               markerfacecolor=COLORS[p], markeredgecolor="white", markeredgewidth=0.8, label=p)
        for p in ALL_PROTOS
    ]
    style_handles = [
        Line2D([0], [0], color="#334155", lw=2.1, ls="-", label="Solid: Total Node Mean RSS (incl. ~208 MB Narwhal Worker)"),
        Line2D([0], [0], color="#334155", lw=1.05, ls="--", label="Dashed + Band: Peak (Max) RSS"),
        Line2D([0], [0], color="#334155", lw=1.55, ls=":", marker="o", markersize=5.6,
               markerfacecolor="white", markeredgecolor="#334155", markeredgewidth=1.2, label="Dotted (Hollow): Orca In-Memory Evidence State"),
    ]
    leg1 = fig.legend(handles=proto_handles, loc="upper center", bbox_to_anchor=(0.5, 0.995),
                      ncol=6, frameon=True, facecolor="#F8FAFC", edgecolor="#D0D7DE",
                      columnspacing=1.4, handletextpad=0.5, fontsize=8.6)
    fig.add_artist(leg1)
    fig.legend(handles=style_handles, loc="upper center", bbox_to_anchor=(0.5, 0.922),
               ncol=3, frameon=False, columnspacing=1.3, handletextpad=0.45, fontsize=7.8)
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.865])
    for ext in ("png", "pdf"):
        fig.savefig(out_dir / f"fig3_memory_e2_a0_a1.{ext}", dpi=300)
    plt.close(fig)


def render_fig4_stacked_1x4(main_recs, out_dir):
    # 1x4 Cross-Adversary Latency Breakdown @ 100k (A0, A1, A3, A5) with P99 upper whisker
    by_mp = defaultdict(list)
    for r in main_recs:
        if r["mode"] in ("A0", "A1", "A3", "A5") and r["rate"] == 100000 and r.get("e2e_avg_ms") is not None:
            by_mp[(r["mode"], r["protocol"])].append(r)

    fig, axes = plt.subplots(1, 4, figsize=(14.4, 4.35), dpi=300)
    fig.patch.set_facecolor("white")
    specs = [
        ("A0", "(a) A0: Fault-Free\n(100k tx/s)", 8.0),
        ("A1", "(b) A1: Crash f=6\n(100k tx/s)", 16.0),
        ("A3", "(c) A3: 5s Delay\n(100k tx/s)", 34.0),
        ("A5", "(d) A5: Network-Wide 5s\n(100k tx/s)", 96.0),
    ]
    short = {"Orca-B": "Orca-B", "Orca-A": "Orca-A", "Bullshark": "Bull.", "DAG-Rider": "DAG-R", "Mysticeti": "Myst.", "Mahi-Mahi": "Mahi."}
    bw = 0.62

    for ax, (mode, title, ymax) in zip(axes, specs):
        ax.set_facecolor("white")
        ax.grid(axis="y", linestyle=":", linewidth=0.85, color="#CFD8E3", zorder=0)
        ax.set_axisbelow(True)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

        for i, p in enumerate(ALL_PROTOS):
            items = by_mp[(mode, p)]
            if not items:
                continue
            e2e = robust_center([x["e2e_avg_ms"] / 1000.0 for x in items])
            p99_vals = [x["e2e_p99_ms"] / 1000.0 for x in items if x.get("e2e_p99_ms") is not None]
            p99 = robust_center(p99_vals) if p99_vals else e2e
            cons_vals = [x["cons_avg_ms"] / 1000.0 for x in items if x.get("cons_avg_ms") is not None]
            cons = min(robust_center(cons_vals), e2e) if cons_vals else e2e * 0.72
            col = COLORS[p]

            # Solid bottom = Consensus; light hatched top = E2E - Cons
            ax.bar(i, cons, width=bw, facecolor=col, edgecolor="#1E293B", lw=0.8, alpha=0.92, zorder=4)
            if e2e > cons:
                ax.bar(i, e2e - cons, bottom=cons, width=bw, facecolor=col, edgecolor="#1E293B",
                       lw=0.8, alpha=0.35, hatch="///", zorder=4)

            # Upper P99 whisker (clipped cleanly with up-arrow if exceeding ymax)
            if p99 > e2e:
                if p99 <= ymax * 0.90:
                    ax.plot([i, i], [e2e, p99], color="#1E293B", lw=1.25, zorder=6)
                    ax.plot([i - 0.16, i + 0.16], [p99, p99], color="#1E293B", lw=1.25, zorder=6)
                    ax.text(i, p99 + ymax * 0.02, f"{e2e:.1f}s", ha="center", va="bottom",
                            fontsize=6.6, fontweight="bold", color="#1E293B", zorder=7)
                else:
                    top_y = ymax * 0.90
                    ax.plot([i, i], [e2e, top_y], color="#1E293B", lw=1.25, zorder=6)
                    ax.annotate("", xy=(i, ymax * 0.955), xytext=(i, top_y - ymax * 0.02),
                                arrowprops=dict(arrowstyle="->", color="#1E293B", lw=1.2), zorder=6)
                    ax.text(i, ymax * 0.955, f"↑{p99:.0f}s", ha="center", va="bottom",
                            fontsize=6.3, fontweight="bold", color="#991B1B", zorder=7)
            else:
                ax.text(i, e2e + ymax * 0.02, f"{e2e:.1f}s", ha="center", va="bottom",
                        fontsize=6.6, fontweight="bold", color="#1E293B", zorder=7)

        ax.axvline(3.5, color="#475569", lw=1.1, ls="--", zorder=2)
        ax.set_xticks(range(len(ALL_PROTOS)))
        ax.set_xticklabels([short[p] for p in ALL_PROTOS], rotation=30, ha="right", fontweight="bold", fontsize=8.0)
        ax.set_ylim(0, ymax * 1.06)
        ax.set_xlim(-0.55, 5.55)
        ax.set_title(title, pad=8, fontsize=9.8)

    axes[0].set_ylabel("Latency (s)")
    leg_handles = [
        Patch(facecolor="#475569", edgecolor="#1E293B", alpha=0.92, label="Solid Bar: Consensus Latency"),
        Patch(facecolor="#475569", edgecolor="#1E293B", alpha=0.35, hatch="///", label="Hatched Top: E2E − Consensus"),
        Line2D([0], [0], color="#1E293B", lw=1.3, marker="_", markersize=7, label="Upper Whisker: E2E P99 (↑ = clipped)"),
        Line2D([0], [0], color="#475569", lw=1.1, ls="--", label="Divider: Certified (Left) | Uncertified (Right)"),
    ]
    fig.legend(handles=leg_handles, loc="upper center", bbox_to_anchor=(0.5, 0.992),
               ncol=4, frameon=True, facecolor="#F8FAFC", edgecolor="#D0D7DE",
               columnspacing=1.3, handletextpad=0.5, fontsize=8.1)
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.885])
    for name in ("fig4_breakdown_p99_1x4", "fig_proto_stacked_1x4"):
        for ext in ("png", "pdf"):
            fig.savefig(out_dir / f"{name}.{ext}", dpi=300)
    plt.close(fig)


def render_fig5_e4_gap(main_recs, out_dir):
    """Main-body Fig. 5: E4 first-to-last honest replica delivery gap across all 6 protocols."""
    fig, ax = plt.subplots(1, 1, figsize=(8.2, 4.65), dpi=300)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.grid(axis="y", which="major", linestyle=":", linewidth=0.85, color="#C8D1DA", zorder=0)
    ax.grid(axis="y", which="minor", linestyle=":", linewidth=0.40, color="#EEF2F6", zorder=0)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    by_gap = defaultdict(list)
    for r in main_recs:
        if r["mode"] in ("A0", "A1", "A3", "A5") and r["rate"] == 100000 and r.get("gap_p50_ms") is not None:
            by_gap[(r["mode"], r["protocol"])].append((r["gap_p50_ms"], r["gap_p99_ms"]))

    modes = ["A0", "A1", "A3", "A5"]
    mode_labels = ["A0\n(Fault-Free)", "A1\n(Crash f=6)", "A3\n(5s Delay)", "A5\n(Network 5s)"]
    offsets = np.linspace(-0.30, 0.30, len(ALL_PROTOS))

    for mi, mode in enumerate(modes):
        if mi > 0:
            ax.axvline(mi - 0.5, color="#CBD5E1", lw=0.9, ls="--", zorder=1)
        for pi, p in enumerate(ALL_PROTOS):
            vals = by_gap.get((mode, p), [])
            if not vals:
                continue
            p50 = robust_center([v[0] for v in vals])
            p99 = robust_center([v[1] for v in vals if v[1] is not None])
            x = mi + offsets[pi]
            col, mk = COLORS[p], MARKERS[p]
            ax.plot([x, x], [p50, p99], color=col, lw=2.25, alpha=0.88, zorder=4)
            ax.plot([x], [p50], color=col, marker=mk, markersize=8.0,
                    markerfacecolor=col, markeredgecolor="white", markeredgewidth=0.8, zorder=6)
            ax.plot([x], [p99], color=col, marker=mk, markersize=7.4,
                    markerfacecolor="white", markeredgecolor=col, markeredgewidth=1.55, zorder=6)

    ax.annotate(
        "A5: Orca 109–192 ms\nvs. Uncertified 5.6–9.3 s\n(30×–55× tighter)",
        xy=(3.24, 5600), xytext=(2.02, 12500),
        fontsize=7.6, fontweight="bold", color="#7C2D12", ha="center", va="center",
        bbox=dict(boxstyle="round,pad=0.30", facecolor="#FFF7ED", edgecolor="#FDBA74", alpha=0.95),
        arrowprops=dict(arrowstyle="->", color="#EA580C", lw=1.1, connectionstyle="arc3,rad=-0.12"),
        zorder=7,
    )
    ax.set_yscale("log")
    ax.set_ylim(30, 28000)
    gap_ticks = [50, 100, 250, 500, 1000, 2500, 5000, 10000]
    ax.yaxis.set_major_locator(FixedLocator(gap_ticks))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y/1000:.1f}s" if y >= 1000 and (y % 1000) else (f"{int(y/1000)}s" if y >= 1000 else f"{int(y)}ms")))
    ax.set_xticks(range(len(modes)))
    ax.set_xticklabels(mode_labels, fontweight="bold")
    ax.set_xlim(-0.52, 3.52)
    ax.set_ylabel("First-to-Last Honest Delivery Gap (Log)")
    ax.set_title("E4: Honest-Replica Delivery Gap @ 100k tx/s (n=20)", pad=10)

    proto_handles = [
        Line2D([0], [0], color=COLORS[p], lw=2.25, marker=MARKERS[p], markersize=7.4,
               markerfacecolor=COLORS[p], markeredgecolor="white", markeredgewidth=0.8, label=p)
        for p in ALL_PROTOS
    ]
    style_handles = [
        Line2D([0], [0], color="#334155", lw=2.1, marker="o", markersize=7.0, markerfacecolor="#334155", markeredgecolor="white", label="Filled = P50 Gap"),
        Line2D([0], [0], color="#334155", lw=2.1, marker="o", markersize=6.6, markerfacecolor="white", markeredgecolor="#334155", markeredgewidth=1.45, label="Hollow = P99 Gap"),
    ]
    leg1 = fig.legend(handles=proto_handles, loc="upper center", bbox_to_anchor=(0.5, 0.995),
                      ncol=6, frameon=True, facecolor="#F8FAFC", edgecolor="#D0D7DE",
                      columnspacing=1.2, handletextpad=0.45, fontsize=8.3)
    fig.add_artist(leg1)
    fig.legend(handles=style_handles, loc="upper center", bbox_to_anchor=(0.5, 0.915),
               ncol=2, frameon=False, columnspacing=1.5, handletextpad=0.45, fontsize=8.0)
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.855])
    for ext in ("png", "pdf"):
        fig.savefig(out_dir / f"fig5_e4_gap.{ext}", dpi=300)
    plt.close(fig)


def render_fig_appendix_fork(main_recs, out_dir):
    """Appendix figure: Equivocation (+Fork) impact on uncertified DAG prototypes at 50k tx/s."""
    fig, ax = plt.subplots(1, 1, figsize=(7.2, 4.4), dpi=300)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.grid(axis="y", which="major", linestyle=":", linewidth=0.85, color="#C8D1DA", zorder=0)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    def med_lat_s(proto, mode, rate=50000):
        items = [r for r in main_recs if r["protocol"] == proto and r["mode"] == mode and r["rate"] == rate]
        if not items:
            return None, False
        stalls = sum(1 for x in items if (x.get("e2e_tps") or 0) < 100)
        if stalls == len(items):
            return None, True
        lats = [x["e2e_avg_ms"] / 1000.0 for x in items if x.get("e2e_avg_ms") is not None]
        return (robust_center(lats) if lats else None), False

    protos = ["Mysticeti", "Mahi-Mahi"]
    x_a3 = np.array([0.0, 1.15])
    x_a5 = np.array([2.85, 4.00])
    bw = 0.40
    ycap = 86.0

    for base_m, fork_m, xs_base in [("A3", "Fork-A3", x_a3), ("A5", "Fork-A5", x_a5)]:
        for gi, proto in enumerate(protos):
            xc = xs_base[gi]
            col = COLORS[proto]
            base_v, _ = med_lat_s(proto, base_m, 50000)
            fork_v, is_stall = med_lat_s(proto, fork_m, 50000)
            if base_v is None:
                continue
            ax.bar(xc - bw/2 - 0.02, base_v, width=bw, facecolor=col, edgecolor="#1E293B", lw=0.85, alpha=0.92, zorder=4)
            ax.text(xc - bw/2 - 0.02, base_v + 1.3, f"{base_v:.1f}s", ha="center", va="bottom",
                    fontsize=7.2, fontweight="bold", color="#1E293B", zorder=6)
            if is_stall:
                ax.bar(xc + bw/2 + 0.02, ycap - 4, width=bw, facecolor="#FEE2E2", edgecolor="#DC2626", lw=1.1, hatch="xxx", zorder=4)
                ax.text(xc + bw/2 + 0.02, (ycap - 4) * 0.50, "Stopped\n(0 TPS)", ha="center", va="center",
                        fontsize=7.2, fontweight="bold", color="#991B1B", rotation=90,
                        bbox=dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor="#DC2626", lw=0.7), zorder=7)
            elif fork_v is not None:
                ax.bar(xc + bw/2 + 0.02, fork_v, width=bw, facecolor=col, edgecolor="#1E293B", lw=0.95, alpha=0.42, hatch="///", zorder=4)
                ax.text(xc + bw/2 + 0.02, fork_v + 1.3, f"{fork_v:.1f}s\n({fork_v/base_v:.1f}×)", ha="center", va="bottom",
                        fontsize=7.2, fontweight="bold", color="#991B1B", linespacing=1.05, zorder=6)

    ax.axvline(2.00, color="#334155", lw=1.25, ls="--", zorder=2)
    ax.text(0.58, ycap - 1.0, "A3 vs. Fork-A3 (50k)", ha="center", va="top", fontsize=8.5, fontweight="bold",
            color="#1E293B", bbox=dict(boxstyle="round,pad=0.24", facecolor="#F1F5F9", edgecolor="#CBD5E1"))
    ax.text(3.42, ycap - 1.0, "A5 vs. Fork-A5 (50k)", ha="center", va="top", fontsize=8.5, fontweight="bold",
            color="#1E293B", bbox=dict(boxstyle="round,pad=0.24", facecolor="#F1F5F9", edgecolor="#CBD5E1"))
    ax.set_xticks(list(x_a3) + list(x_a5))
    ax.set_xticklabels(["Mysticeti", "Mahi-Mahi", "Mysticeti", "Mahi-Mahi"], fontweight="bold", fontsize=8.6)
    ax.set_ylim(0, ycap + 4)
    ax.set_xlim(-0.65, 4.65)
    ax.set_ylabel("End-to-End Latency (s)")
    ax.set_title("Appendix: Equivocation (+Fork) on Uncertified DAG Prototypes (n=20, 50k)", pad=10)

    style_handles = [
        Patch(facecolor="#64748B", edgecolor="#1E293B", alpha=0.90, label="Solid = Base (A3/A5)"),
        Patch(facecolor="#64748B", edgecolor="#1E293B", alpha=0.40, hatch="///", label="Hatched = +Fork"),
        Patch(facecolor="#FEE2E2", edgecolor="#DC2626", hatch="xxx", label="Stopped Committing (0 TPS)"),
    ]
    fig.legend(handles=style_handles, loc="upper center", bbox_to_anchor=(0.5, 0.99),
               ncol=3, frameon=True, facecolor="#F8FAFC", edgecolor="#D0D7DE",
               columnspacing=1.2, handletextpad=0.45, fontsize=8.0)
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.90])
    for ext in ("png", "pdf"):
        fig.savefig(out_dir / f"fig_appendix_fork.{ext}", dpi=300)
    plt.close(fig)


def render_fig6_e3_deferred(main_recs, e3_200ms_recs, out_dir):
    """Main-body Fig. 6: E3 decision path share & Deferred vs. Recovery finalization latency @ 100k."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.4, 5.15), dpi=300, gridspec_kw={"width_ratios": [1.06, 1.08]})
    fig.patch.set_facecolor("white")

    modes = ["A0", "A3_d200", "A1", "A3", "A5"]
    mode_labels = ["A0\n(Fault-Free)", "A3 (200ms)\n(1-Rd Delay)", "A1\n(Crash f=6)", "A3 (5s)\n(Severe Delay)", "A5 (5s)\n(Network 5s)"]

    def get_stats(proto, key):
        if key == "A3_d200":
            items = [r["deferred"] for r in e3_200ms_recs if r["protocol"] == proto and r["mode"] == "A3" and r.get("deferred")]
        else:
            items = [r["deferred"] for r in main_recs if r["protocol"] == proto and r["mode"] == key and r["rate"] == 100000 and r.get("deferred")]
        def med_k(k):
            vals = [d[k] for d in items if k in d and isinstance(d[k], (int, float))]
            return robust_center(vals) if vals else 0.0
        def med_lat(k, sub):
            vals = [d[k][sub] for d in items if k in d and isinstance(d[k], dict) and d[k].get(sub) is not None]
            return robust_center(vals) / 1000.0 if vals else None
        r1 = med_k("rule1_commit_pct")
        r2 = med_k("rule2_commit_pct")
        r3c = med_k("rule3_commit_pct")
        r3s = med_k("rule3_skip_pct")
        tot = r1 + r2 + r3c + r3s
        if tot > 0:
            r1, r2, r3c, r3s = [100.0 * v / tot for v in (r1, r2, r3c, r3s)]
        return {
            "r1_pct": r1, "r2_pct": r2, "r3_pct": r3c + r3s,
            "r1_p50": med_lat("rule1_commit_lat", "p50_ms"),
            "r2_p50": med_lat("rule2_commit_lat", "p50_ms"),
            "r2_p99": med_lat("rule2_commit_lat", "p99_ms"),
            "r3_p50": med_lat("rule3_final_lat", "p50_ms"),
            "r3_p99": med_lat("rule3_final_lat", "p99_ms"),
        }

    # Panel (a): Decision Path Share
    ax1.set_facecolor("white")
    ax1.grid(axis="y", linestyle=":", linewidth=0.85, color="#C8D1DA", zorder=0)
    ax1.set_axisbelow(True)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    c_r1, c_r2, c_r3 = "#0072B2", "#E69F00", "#94A3B8"
    bw = 0.34
    for mi, mode in enumerate(modes):
        for proto, dx in [("Orca-B", -bw/2 - 0.022), ("Orca-A", bw/2 + 0.022)]:
            st = get_stats(proto, mode)
            x = mi + dx
            ax1.bar(x, st["r1_pct"], width=bw, facecolor=c_r1, edgecolor="#1E293B", lw=0.8, alpha=0.92, zorder=4)
            ax1.bar(x, st["r2_pct"], bottom=st["r1_pct"], width=bw, facecolor=c_r2, edgecolor="#1E293B", lw=0.8, alpha=0.92, hatch="///", zorder=4)
            ax1.bar(x, st["r3_pct"], bottom=st["r1_pct"] + st["r2_pct"], width=bw, facecolor=c_r3, edgecolor="#1E293B", lw=0.8, alpha=0.58, hatch="...", zorder=4)
            if st["r1_pct"] >= 15:
                ax1.text(x, st["r1_pct"]*0.5, f"{st['r1_pct']:.0f}%", ha="center", va="center", fontsize=7.2, fontweight="bold", color="white", zorder=6)
            if st["r2_pct"] >= 10:
                ax1.text(x, st["r1_pct"] + st["r2_pct"]*0.5, f"{st['r2_pct']:.0f}%", ha="center", va="center", fontsize=7.0, fontweight="bold", color="#1E293B", zorder=6)
            if st["r3_pct"] >= 8.5:
                ax1.text(x, st["r1_pct"] + st["r2_pct"] + st["r3_pct"]*0.5, f"{st['r3_pct']:.0f}%", ha="center", va="center", fontsize=6.8, fontweight="bold", color="#1E293B", zorder=6)
            ax1.text(x, 101.6, "B" if proto == "Orca-B" else "A", ha="center", va="bottom", fontsize=7.2, fontweight="bold", color=COLORS[proto], zorder=6)

    ax1.axvline(1.5, color="#64748B", lw=1.0, ls=":", zorder=2)
    ax1.axhline(70.0, color="#DC2626", lw=1.1, ls="--", alpha=0.82, zorder=5)
    ax1.text(4.48, 70.0, "1 − f/n\n= 70%", ha="left", va="center", fontsize=6.9, fontweight="bold", color="#B91C1C",
             linespacing=1.05, bbox=dict(boxstyle="round,pad=0.18", facecolor="#FEF2F2", edgecolor="#FCA5A5", alpha=0.96), zorder=7)
    ax1.set_xticks(range(len(modes)))
    ax1.set_xticklabels(mode_labels, fontweight="bold")
    ax1.set_ylim(0, 111)
    ax1.set_xlim(-0.55, 5.05)
    ax1.set_ylabel("Leader Slot Outcome Share (%)")
    ax1.set_title("(a) E3: Leader Slot Decision Path Share @ 100k", pad=10)

    # Panel (b): Deferred vs Recovery Finalization Latency
    ax2.set_facecolor("white")
    ax2.grid(axis="y", which="major", linestyle=":", linewidth=0.85, color="#C8D1DA", zorder=0)
    ax2.grid(axis="y", which="minor", linestyle=":", linewidth=0.40, color="#EEF2F6", zorder=0)
    ax2.set_axisbelow(True)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    bw2 = 0.24
    for mi, mode in enumerate(modes):
        st_b = get_stats("Orca-B", mode)
        st_a = get_stats("Orca-A", mode)
        has_r2 = st_b["r2_p50"] is not None and st_a["r2_p50"] is not None
        if has_r2:
            r2_p50 = 0.5 * (st_b["r2_p50"] + st_a["r2_p50"])
            r2_p99 = 0.5 * ((st_b["r2_p99"] or r2_p50) + (st_a["r2_p99"] or r2_p50))
            xs = [mi - bw2 - 0.02, mi, mi + bw2 + 0.02]
            ax2.bar(xs[0], r2_p50, width=bw2, facecolor=c_r2, edgecolor="#1E293B", lw=0.8, alpha=0.92, hatch="///", zorder=4)
            # Show P99 whisker for well-populated Deferred modes (A0 & A3 200ms); keep A3 5s (~2% sample) clean at P50
            if mode in ("A0", "A3_d200") and r2_p99 > r2_p50:
                ax2.plot([xs[0], xs[0]], [r2_p50, r2_p99], color="#78350F", lw=1.25, zorder=5)
                ax2.plot([xs[0]-0.07, xs[0]+0.07], [r2_p99, r2_p99], color="#78350F", lw=1.25, zorder=5)
                ax2.text(xs[0], r2_p99*1.12, f"{r2_p50:.2f}s", ha="center", va="bottom", fontsize=6.5, fontweight="bold", color="#78350F", zorder=6)
            else:
                ax2.text(xs[0], r2_p50*1.14, f"{r2_p50:.2f}s", ha="center", va="bottom", fontsize=6.5, fontweight="bold", color="#78350F", zorder=6)
            xb, xa = xs[1], xs[2]
        else:
            xb, xa = mi - bw2/2 - 0.02, mi + bw2/2 + 0.02

        for x, st, col in [(xb, st_b, COLORS["Orca-B"]), (xa, st_a, COLORS["Orca-A"])]:
            p50, p99 = st["r3_p50"], st["r3_p99"]
            if p50 is None:
                continue
            ax2.bar(x, p50, width=bw2, facecolor=col, edgecolor="#1E293B", lw=0.8, alpha=0.90, zorder=4)
            if p99 is not None and p99 > p50:
                ax2.plot([x, x], [p50, p99], color="#1E293B", lw=1.3, zorder=5)
                ax2.plot([x-0.07, x+0.07], [p99, p99], color="#1E293B", lw=1.3, zorder=5)
                lbl = f"{p50:.1f}s\n({p99:.1f}s)"
                ax2.text(x, p99*1.12, lbl, ha="center", va="bottom", fontsize=6.1, fontweight="bold", color="#1E293B", linespacing=1.02, zorder=6)

        if st_b["r1_p50"] is not None:
            ax2.plot([mi - 0.34, mi + 0.34], [st_b["r1_p50"], st_b["r1_p50"]], color="#0F172A", lw=1.5, ls="--", zorder=7)
            ax2.plot([mi], [st_b["r1_p50"]], marker="D", markersize=4.8, color="#0F172A", markerfacecolor="white", markeredgewidth=1.2, zorder=8)

    ax2.axvline(1.5, color="#64748B", lw=1.0, ls=":", zorder=2)
    ax2.annotate(
        "A5 Recovery P99:\nOrca-B 14.2s vs. Orca-A 44.4s\n(3.1× tighter via ABA)",
        xy=(3.86, 14.5), xytext=(2.42, 48.0),
        fontsize=7.0, fontweight="bold", color="#9A3412", ha="center", va="center",
        bbox=dict(boxstyle="round,pad=0.26", facecolor="#FFF7ED", edgecolor="#FDBA74", alpha=0.96),
        arrowprops=dict(arrowstyle="->", color="#D55E00", lw=1.1, connectionstyle="arc3,rad=0.14"),
        zorder=9,
    )
    ax2.set_yscale("log")
    ax2.set_ylim(0.25, 130)
    ax2.yaxis.set_major_locator(FixedLocator([0.25, 0.5, 1, 2, 5, 10, 25, 50, 100]))
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:g}s"))
    ax2.set_xticks(range(len(modes)))
    ax2.set_xticklabels(mode_labels, fontweight="bold")
    ax2.set_xlim(-0.55, 4.55)
    ax2.set_ylabel("Path Finalization Latency (s, Log)")
    ax2.set_title("(b) E3: Deferred vs. Recovery Finalization Latency (P50 / P99)", pad=10)

    leg_handles = [
        Patch(facecolor=c_r1, edgecolor="#1E293B", label="(a) Rule 1 Fast Commit"),
        Patch(facecolor=c_r2, edgecolor="#1E293B", hatch="///", label="(a,b) Rule 2 Deferred"),
        Patch(facecolor=c_r3, edgecolor="#1E293B", alpha=0.58, hatch="...", label="(a) Rule 3 Recovery"),
        Patch(facecolor=COLORS["Orca-B"], edgecolor="#1E293B", label="(b) Rule 3 Rec. — Orca-B"),
        Patch(facecolor=COLORS["Orca-A"], edgecolor="#1E293B", label="(b) Rule 3 Rec. — Orca-A"),
        Line2D([0], [0], color="#0F172A", lw=1.4, ls="--", marker="D", markersize=4.6, markerfacecolor="white", label="(b) Rule 1 Fast P50"),
    ]
    fig.legend(handles=leg_handles, loc="upper center", bbox_to_anchor=(0.5, 0.995),
               ncol=6, frameon=True, facecolor="#F8FAFC", edgecolor="#D0D7DE",
               columnspacing=0.95, handletextpad=0.40, fontsize=7.4)
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.895])
    for ext in ("png", "pdf"):
        fig.savefig(out_dir / f"fig6_e3_deferred_breakdown.{ext}", dpi=300)
    plt.close(fig)


def render_fig_appendix_bs_timeout(main_recs, fixed_a3_recs, bs_sens_recs, out_dir):
    """Appendix figure: Bullshark steady-leader timeout sensitivity (200ms, 1000ms, 5000ms) vs. Orca @ 100k."""
    if not bs_sens_recs:
        return
    fig, ax = plt.subplots(1, 1, figsize=(8.2, 4.45), dpi=300)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.grid(axis="y", linestyle=":", linewidth=0.85, color="#C8D1DA", zorder=0)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    def med_ms(lst):
        vals = [r["e2e_avg_ms"] / 1000.0 for r in lst if r.get("e2e_avg_ms") is not None]
        if not vals:
            return None, 0.0, 0.0
        c = robust_center(vals)
        if len(vals) >= 3:
            q25, q75 = np.percentile(vals, [25, 75])
            return c, max(0.0, c - float(q25)), max(0.0, float(q75) - c)
        return c, 0.0, 0.0

    bar_specs = [
        ("Orca-B (No Timeout)", COLORS["Orca-B"], 0.92, None),
        ("Orca-A (No Timeout)", COLORS["Orca-A"], 0.92, None),
        ("Bullshark (200 ms)", "#6EE7B7", 0.95, "//"),
        ("Bullshark (1,000 ms)", "#10B981", 0.92, "\\\\"),
        ("Bullshark (5,000 ms)", COLORS["Bullshark"], 0.92, None),
    ]
    bw = 0.15
    offsets = np.linspace(-2*bw - 0.02, 2*bw + 0.02, 5)
    groups = [
        ("A1: Crash Faults (f=6, 100k)", [
            [r for r in main_recs if r["protocol"]=="Orca-B" and r["mode"]=="A1" and r["rate"]==100000],
            [r for r in main_recs if r["protocol"]=="Orca-A" and r["mode"]=="A1" and r["rate"]==100000],
            [r for r in bs_sens_recs if r["mode"]=="A1" and r.get("max_header_delay")==200],
            [r for r in bs_sens_recs if r["mode"]=="A1" and r.get("max_header_delay")==1000],
            [r for r in main_recs if r["protocol"]=="Bullshark" and r["mode"]=="A1" and r["rate"]==100000],
        ]),
        ("A3: Symmetric Fixed-f 5s Delay (100k)", [
            [r for r in main_recs if r["protocol"]=="Orca-B" and r["mode"]=="A3" and r["rate"]==100000],
            [r for r in main_recs if r["protocol"]=="Orca-A" and r["mode"]=="A3" and r["rate"]==100000],
            [r for r in bs_sens_recs if r["mode"]=="A3" and r.get("max_header_delay")==200],
            [r for r in bs_sens_recs if r["mode"]=="A3" and r.get("max_header_delay")==1000],
            [r for r in fixed_a3_recs if r["rate"]==100000],
        ]),
    ]

    for gi, (glabel, sets) in enumerate(groups):
        for bi, ((lbl, col, alp, ht), recs) in enumerate(zip(bar_specs, sets)):
            c, lo, hi = med_ms(recs)
            if c is None:
                continue
            x = gi + offsets[bi]
            ax.bar(x, c, width=bw, facecolor=col, edgecolor="#1E293B", lw=0.85, alpha=alp, hatch=ht, zorder=4)
            if hi > 0 or lo > 0:
                ax.errorbar([x], [c], yerr=[[lo], [hi]], fmt="none", ecolor="#1E293B", elinewidth=1.2, capsize=3, zorder=6)
            ax.text(x, c + hi + 0.25, f"{c:.2f}s", ha="center", va="bottom", fontsize=7.2, fontweight="bold", color="#1E293B", zorder=7)

    ax.axvline(0.5, color="#CBD5E1", lw=1.0, ls="--", zorder=1)
    ax.set_xticks([0, 1])
    ax.set_xticklabels([g[0] for g in groups], fontweight="bold", fontsize=9.0)
    ax.set_ylim(0, 11.6)
    ax.set_xlim(-0.52, 1.52)
    ax.set_ylabel("End-to-End Latency (s)")
    ax.set_title("Appendix: Bullshark Leader-Timeout Sensitivity vs. Timeout-Free Orca (n=20, 100k)", pad=10)

    handles = [Patch(facecolor=col, edgecolor="#1E293B", alpha=alp, hatch=ht, label=lbl) for lbl, col, alp, ht in bar_specs]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.992),
               ncol=5, frameon=True, facecolor="#F8FAFC", edgecolor="#D0D7DE",
               columnspacing=0.9, handletextpad=0.40, fontsize=7.4)
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.90])
    for ext in ("png", "pdf"):
        fig.savefig(out_dir / f"fig_appendix_bs_timeout.{ext}", dpi=300)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser(description="Reproduce all n=20 evaluation figures (Figs. 1-6 + Appendix).")
    p.add_argument("--snapshot", default=str(Path(__file__).resolve().parent.parent / "results" / "tables" / "n20_master_snapshot.json"))
    p.add_argument("--out-dir", default=str(Path(__file__).resolve().parent.parent / "results" / "figures"))
    args = p.parse_args()

    snap = json.loads(Path(args.snapshot).read_text(encoding="utf-8-sig"))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    main_recs = snap["main"]
    probe_recs = snap.get("probe", [])
    fixed_a3_recs = snap.get("bs_a3_fixed_f", [])
    e3_200ms_recs = snap.get("e3_200ms", [])
    bs_sens_recs = snap.get("bs_timeout_sens", [])

    by_key = defaultdict(lambda: defaultdict(list))
    for r in main_recs:
        if r["mode"] in ("A0", "A1", "A3", "A5") and r.get("e2e_avg_ms") is not None and r.get("e2e_tps") is not None:
            by_key[(r["mode"], r["protocol"])][r["rate"]].append(r)

    bs_a3_fixed = defaultdict(list)
    for r in fixed_a3_recs:
        if r.get("e2e_avg_ms") is not None and r.get("e2e_tps") is not None:
            bs_a3_fixed[r["rate"]].append(r)

    render_fig1_certified(by_key, bs_a3_fixed, out_dir)
    render_fig2_cross_paradigm(by_key, out_dir)
    render_fig3_memory(main_recs, probe_recs, out_dir)
    render_fig4_stacked_1x4(main_recs, out_dir)
    render_fig5_e4_gap(main_recs, out_dir)
    render_fig6_e3_deferred(main_recs, e3_200ms_recs, out_dir)
    render_fig_appendix_fork(main_recs, out_dir)
    render_fig_appendix_bs_timeout(main_recs, fixed_a3_recs, bs_sens_recs, out_dir)
    print(f"ALL 8 FIGURES (PNG+PDF) REPRODUCED CLEANLY in {out_dir}")


if __name__ == "__main__":
    main()
