#!/usr/bin/env python3
"""
Post-hoc paper metrics analyzer (v4) for ALL 6 protocols:
  Orca-A, Orca-B, Bullshark, DAG-Rider, Mysticeti, Mahi-Mahi

Extracts unified evaluation metrics across all protocols:
  - E2: Runtime & storage costs of evidence retention, repeated finalization checks,
        ABA, and garbage collection (`E2_OVERHEAD` 5s telemetry + post-run disk bytes)
  - E3: Deferred vs. recovery path (Rule 1 / Rule 2 / Rule 3) ratio & empirical latency
  - E4: First-to-Last Honest Replica Delivery Gap (Mean / P50 / P90 / P99 / Max),
        both per-batch/block and transaction-weighted (for Mysticeti & Mahi-Mahi)
  - Prometheus steady-state [warmup..warmup+duration] P50 / P99 latency interpolation
"""
import glob
import json
import os
import re
import statistics
import sys
from collections import defaultdict
from datetime import datetime

TS_RE = re.compile(r"\[(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z)")
COMMIT_BATCH_RE = re.compile(r"Committed B\d+\([^)]+\) -> ([A-Za-z0-9+/=]+)")
HDR_CREATED_RE = re.compile(r"Header created round (\d+) digest ([A-Za-z0-9+/=]+)")
RULE_STATS_RE = re.compile(
    r"Commit rule stats leader ([A-Za-z0-9+/=\-]+) rule (\d+) outcome (commit|skip) blocks (\d+)"
)
QUEUE_RE = re.compile(r"ready_us (\d+) permit_us (\d+) core_us (\d+)")
E2_KV_RE = re.compile(r"([a-z0-9_]+)=(\d+)")
COMMIT_TS_RE = re.compile(r"COMMIT_TS block=(\S+) ts_ms=(\d+) n_tx=(\d+)")
ADV_MODE_RE = re.compile(r"BENCH_ADVERSARY\s+mode=(\w+)")
PROFILE_MODE_RE = re.compile(r"BENCH_PROPOSAL_PROFILE\s+mode=(\w+)")
BUCKET_RE = re.compile(
    r'^latency_s_bucket\{[^}]*le="([^"]+)"[^}]*\}\s+([0-9eE.+-]+)$'
)


def _detect_default_exclude_ids(log_dir, log_files):
    """Auto-detect Byzantine IDs to exclude when `exclude_ids` is None.

    Matches `scripts/run_paper_matrix.py`: returns `set(range(f))` with
    `f = (n - 1) // 3` for A3/A5 runs (or explicit `byzantine_ids` from the
    matching run parameters snapshot when present), and `set()` for A0/A1.
    """
    n = len(log_files)
    f = (n - 1) // 3 if n >= 4 else 0
    if f <= 0:
        return set()

    # 1. Inspect log markers emitted directly by Orca-A/B and Bullshark.
    detected_mode = None
    for lf in log_files:
        try:
            with open(lf, errors="replace") as fh:
                for idx, line in enumerate(fh):
                    m = ADV_MODE_RE.search(line)
                    if m:
                        detected_mode = m.group(1).lower()
                        break
                    m = PROFILE_MODE_RE.search(line)
                    if m:
                        detected_mode = m.group(1).lower()
                        break
                    if idx >= 4000:
                        break
        except OSError:
            continue
        if detected_mode:
            break

    if detected_mode in ("none", "silent", "a0", "a1"):
        return set()

    # 2. Check a recent sibling `../results/*.parameters.json` snapshot (for explicit byzantine_ids or Bullshark mode).
    try:
        log_mtime = max(os.path.getmtime(lf) for lf in log_files)
        results_dir = os.path.join(os.path.dirname(os.path.abspath(log_dir)), "results")
        if os.path.isdir(results_dir):
            snaps = sorted(
                glob.glob(os.path.join(results_dir, "*.parameters.json")),
                key=os.path.getmtime,
                reverse=True,
            )
            for snap in snaps[:3]:
                if abs(os.path.getmtime(snap) - log_mtime) > 300:
                    continue
                with open(snap, encoding="utf-8", errors="replace") as fh:
                    meta = json.load(fh)
                if meta.get("nodes") != n:
                    continue
                adv = meta.get("adversary") or (meta.get("benchmark_parameters") or {}).get("adversary") or {}
                mode = str(adv.get("mode", "")).lower()
                if mode in ("targeted", "network", "a3", "a5"):
                    explicit_ids = (
                        (meta.get("benchmark_parameters") or {}).get("adversary", {}).get("byzantine_ids")
                        or adv.get("byzantine_ids")
                        or []
                    )
                    if explicit_ids:
                        return {int(i) for i in explicit_ids}
                    return set(range(f))
                if mode in ("none", "silent", "a0", "a1"):
                    return set()
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        pass

    if detected_mode in ("targeted", "network", "a3", "a5"):
        return set(range(f))

    return set()


def parse_ts_ms(line):
    m = TS_RE.search(line)
    if not m:
        return None
    return datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S.%fZ").timestamp() * 1000.0


def pct(arr, p):
    if not arr:
        return None
    idx = min(len(arr) - 1, int(len(arr) * p))
    return arr[idx]


def weighted_pct(pairs, p):
    """Weighted quantile from sorted list of (value, weight) pairs."""
    if not pairs:
        return None
    total = sum(w for _, w in pairs)
    if total <= 0:
        return None
    target = total * p
    acc = 0.0
    for val, w in pairs:
        acc += w
        if acc >= target:
            return val
    return pairs[-1][0]


def parse_e2_line(line):
    if "E2_OVERHEAD " not in line:
        return None
    tail = line.split("E2_OVERHEAD ", 1)[1]
    return {k: int(v) for k, v in E2_KV_RE.findall(tail)}


def summarize_e2_samples(samples):
    if not samples:
        return None
    rss_mb = [s["rss_kb"] / 1024.0 for s in samples if "rss_kb" in s and s["rss_kb"] > 0]
    ev_n = [s["evidence_entries"] for s in samples if "evidence_entries" in s]
    ev_kb = [s["evidence_est_kb"] for s in samples if "evidence_est_kb" in s]

    total_win_us = sum(s.get("window_ms", 5000) * 1000 for s in samples)
    tot_fc = sum(s.get("final_checks", 0) for s in samples)
    tot_fc_us = sum(s.get("final_check_us", 0) for s in samples)
    max_fc_us = max((s.get("final_check_max_us", 0) for s in samples), default=0)

    aba_inst = [s["aba_instances"] for s in samples if "aba_instances" in s]
    aba_act = [s["aba_active"] for s in samples if "aba_active" in s]
    aba_kb = [s["aba_est_kb"] for s in samples if "aba_est_kb" in s]
    tot_aba_us = sum(s.get("aba_cpu_us", 0) for s in samples)

    tot_gc = sum(s.get("gc_calls", 0) for s in samples)
    tot_gc_us = sum(s.get("gc_us", 0) for s in samples)
    max_gc_us = max((s.get("gc_max_us", 0) for s in samples), default=0)
    tot_gc_pruned = sum(s.get("gc_pruned", 0) for s in samples)

    win_s = max(total_win_us / 1e6, 1e-6)
    return {
        "samples": len(samples),
        "rss_mb_mean": round(statistics.mean(rss_mb), 2) if rss_mb else None,
        "rss_mb_max": round(max(rss_mb), 2) if rss_mb else None,
        "evidence_entries_mean": round(statistics.mean(ev_n), 1) if ev_n else None,
        "evidence_entries_max": max(ev_n) if ev_n else None,
        "evidence_est_kb_mean": round(statistics.mean(ev_kb), 1) if ev_kb else None,
        "evidence_est_kb_max": max(ev_kb) if ev_kb else None,
        "final_checks_per_sec": round(tot_fc / win_s, 1) if "final_checks" in samples[0] else None,
        "final_check_us_per_call": round(tot_fc_us / tot_fc, 2) if tot_fc > 0 else None,
        "final_check_cpu_pct": round(100.0 * tot_fc_us / total_win_us, 4) if total_win_us > 0 and "final_check_us" in samples[0] else None,
        "final_check_max_us": max_fc_us if "final_check_max_us" in samples[0] else None,
        "aba_instances_mean": round(statistics.mean(aba_inst), 1) if aba_inst else None,
        "aba_active_max": max(aba_act) if aba_act else None,
        "aba_cpu_pct": round(100.0 * tot_aba_us / total_win_us, 4) if total_win_us > 0 and "aba_cpu_us" in samples[0] else None,
        "aba_est_kb_mean": round(statistics.mean(aba_kb), 1) if aba_kb else None,
        "gc_calls_per_sec": round(tot_gc / win_s, 2) if "gc_calls" in samples[0] else None,
        "gc_us_per_call": round(tot_gc_us / tot_gc, 2) if tot_gc > 0 else None,
        "gc_cpu_pct": round(100.0 * tot_gc_us / total_win_us, 4) if total_win_us > 0 and "gc_us" in samples[0] else None,
        "gc_max_us": max_gc_us if "gc_max_us" in samples[0] else None,
        "gc_pruned_total": tot_gc_pruned if "gc_pruned" in samples[0] else None,
    }


def analyze_run(log_dir, exclude_ids=None):
    """Analyze Narwhal-based protocol logs (Orca-A, Orca-B, Bullshark, DAG-Rider)."""
    primaries = sorted(glob.glob(os.path.join(log_dir, "primary-*.log")))
    if not primaries:
        # Fallback: check if this is an uncertified-DAG log dir (Mysticeti / Mahi-Mahi)
        node_logs = sorted(glob.glob(os.path.join(log_dir, "node-*.log")))
        if node_logs:
            return analyze_uncertified_logs(log_dir, exclude_ids=exclude_ids)
        return {"error": f"No primary-*.log or node-*.log in {log_dir}"}
    excl = _detect_default_exclude_ids(log_dir, primaries) if exclude_ids is None else set(exclude_ids)
    honest_primaries = []
    for pf in primaries:
        m_id = re.search(r"primary-(\d+)\.log$", os.path.basename(pf))
        nid = int(m_id.group(1)) if m_id else None
        if nid is None or nid not in excl:
            honest_primaries.append(pf)
    n_honest = len(honest_primaries)

    batch_min_ts = {}
    batch_max_ts = {}
    batch_count = defaultdict(int)

    hdr_create_ms = {}
    round_start_ms = {}
    rule_events = defaultdict(list)
    rule_skip_events = defaultdict(list)
    rule_counts = defaultdict(int)

    q_t0_us = None
    q_buckets = defaultdict(lambda: ([], []))
    e2_samples = []

    honest_set = set(honest_primaries)
    for idx, pf in enumerate(primaries):
        is_honest = pf in honest_set
        with open(pf, errors="replace") as f:
            for line in f:
                if is_honest and "Committed B" in line:
                    m = COMMIT_BATCH_RE.search(line)
                    if m:
                        t = parse_ts_ms(line)
                        if t is not None:
                            d = m.group(1)
                            batch_count[d] += 1
                            prev_min = batch_min_ts.get(d)
                            if prev_min is None or t < prev_min:
                                batch_min_ts[d] = t
                            prev_max = batch_max_ts.get(d)
                            if prev_max is None or t > prev_max:
                                batch_max_ts[d] = t
                elif "Header created round " in line:
                    m = HDR_CREATED_RE.search(line)
                    if m:
                        t = parse_ts_ms(line)
                        if t is not None:
                            rnd = int(m.group(1))
                            hdr_create_ms[m.group(2)] = t
                            prev_r = round_start_ms.get(rnd)
                            if prev_r is None or t < prev_r:
                                round_start_ms[rnd] = t
                elif "Commit rule stats leader " in line:
                    m = RULE_STATS_RE.search(line)
                    if m:
                        digest, rule, outcome, _blocks = m.groups()
                        rule_i = int(rule)
                        rule_counts[(rule_i, outcome)] += 1
                        t = parse_ts_ms(line)
                        if t is not None:
                            if outcome == "commit":
                                rule_events[rule_i].append((digest, t))
                            elif outcome == "skip" and digest.startswith("round-"):
                                try:
                                    rule_skip_events[rule_i].append((int(digest[6:]), t))
                                except ValueError:
                                    pass
                elif "E2_OVERHEAD " in line:
                    e2 = parse_e2_line(line)
                    if e2:
                        e2_samples.append(e2)
                elif idx == 0 and "ready_us " in line:
                    m = QUEUE_RE.search(line)
                    if m:
                        r_us, p_us, c_us = map(int, m.groups())
                        if q_t0_us is None:
                            q_t0_us = r_us
                        b = int((r_us - q_t0_us) // 30_000_000) * 30
                        q_buckets[b][0].append((p_us - r_us) / 1000.0)
                        q_buckets[b][1].append((c_us - p_us) / 1000.0)

    # 1. E4: First-to-Last Honest Replica Delivery Gap
    gaps = [
        batch_max_ts[d] - batch_min_ts[d]
        for d, cnt in batch_count.items()
        if cnt == n_honest
    ]
    gaps.sort()
    gap_stats = {
        "n_honest": n_honest,
        "excluded_ids": sorted(excl),
        "matched_batches": len(gaps),
        "total_batches_seen": len(batch_count),
        "mean_ms": round(statistics.mean(gaps), 1) if gaps else None,
        "p50_ms": round(pct(gaps, 0.50), 1) if gaps else None,
        "p90_ms": round(pct(gaps, 0.90), 1) if gaps else None,
        "p99_ms": round(pct(gaps, 0.99), 1) if gaps else None,
        "max_ms": round(gaps[-1], 1) if gaps else None,
    }

    # 2. E3: Per-Rule Empirical Leader Commit Latency (Deferred vs Recovery Path)
    total_decisions = sum(rule_counts.values())
    rule_summary = {}
    if total_decisions > 0:
        for (rule, outcome), cnt in sorted(rule_counts.items()):
            rule_summary[f"rule{rule}_{outcome}_pct"] = round(100.0 * cnt / total_decisions, 2)
        r3_all_lats = []
        for rule in (1, 2, 3):
            lats = []
            for digest, fin_ms in rule_events.get(rule, []):
                cr = hdr_create_ms.get(digest)
                if cr is not None and fin_ms >= cr:
                    lats.append(fin_ms - cr)
            lats.sort()
            if lats:
                rule_summary[f"rule{rule}_commit_lat"] = {
                    "samples": len(lats),
                    "mean_ms": round(statistics.mean(lats), 1),
                    "p50_ms": round(pct(lats, 0.50), 1),
                    "p99_ms": round(pct(lats, 0.99), 1),
                }
                if rule == 3:
                    r3_all_lats.extend(lats)
            skip_lats = []
            for rnd, fin_ms in rule_skip_events.get(rule, []):
                rs = round_start_ms.get(rnd)
                if rs is not None and fin_ms >= rs:
                    skip_lats.append(fin_ms - rs)
            skip_lats.sort()
            if skip_lats:
                rule_summary[f"rule{rule}_skip_lat"] = {
                    "samples": len(skip_lats),
                    "mean_ms": round(statistics.mean(skip_lats), 1),
                    "p50_ms": round(pct(skip_lats, 0.50), 1),
                    "p99_ms": round(pct(skip_lats, 0.99), 1),
                }
                if rule == 3:
                    r3_all_lats.extend(skip_lats)
        r3_all_lats.sort()
        if r3_all_lats:
            rule_summary["rule3_final_lat"] = {
                "samples": len(r3_all_lats),
                "mean_ms": round(statistics.mean(r3_all_lats), 1),
                "p50_ms": round(pct(r3_all_lats, 0.50), 1),
                "p99_ms": round(pct(r3_all_lats, 0.99), 1),
            }

    # 3. 30s time-bucket queue latency
    bucket_summary = {}
    for b in sorted(q_buckets.keys()):
        if b < 0 or b >= 180:
            continue
        p_arr, c_arr = q_buckets[b]
        p_arr.sort()
        c_arr.sort()
        bucket_summary[f"{b}-{b+30}s"] = {
            "n": len(c_arr),
            "permit_p99_ms": round(pct(p_arr, 0.99), 3) if p_arr else None,
            "core_q_avg_ms": round(statistics.mean(c_arr), 3) if c_arr else None,
            "core_q_p99_ms": round(pct(c_arr, 0.99), 3) if c_arr else None,
        }

    return {
        "log_dir": log_dir,
        "first_to_last_gap": gap_stats,
        "deferred_breakdown": rule_summary,
        "core_queue_30s_buckets": bucket_summary,
        "e2_overhead": summarize_e2_samples(e2_samples),
    }


def analyze_uncertified_logs(log_dir, exclude_ids=None):
    """Analyze Mysticeti / Mahi-Mahi node-*.log files for E4 gap & E2 RSS."""
    node_logs = sorted(glob.glob(os.path.join(log_dir, "node-*.log")))
    if not node_logs:
        return {"error": f"No node-*.log in {log_dir}"}
    excl = _detect_default_exclude_ids(log_dir, node_logs) if exclude_ids is None else set(exclude_ids)
    honest_logs = []
    for nf in node_logs:
        m_id = re.search(r"node-(\d+)\.log$", os.path.basename(nf))
        nid = int(m_id.group(1)) if m_id else None
        if nid is None or nid not in excl:
            honest_logs.append(nf)
    n_honest = len(honest_logs)

    blk_min_ts = {}
    blk_max_ts = {}
    blk_count = defaultdict(int)
    blk_txs = {}
    e2_samples = []

    honest_set = set(honest_logs)
    for nf in node_logs:
        is_honest = nf in honest_set
        with open(nf, errors="replace") as f:
            for line in f:
                if is_honest and "COMMIT_TS block=" in line:
                    m = COMMIT_TS_RE.search(line)
                    if m:
                        blk, ts_s, ntx_s = m.groups()
                        ts = int(ts_s)
                        ntx = int(ntx_s)
                        blk_count[blk] += 1
                        blk_txs[blk] = ntx
                        prev_min = blk_min_ts.get(blk)
                        if prev_min is None or ts < prev_min:
                            blk_min_ts[blk] = ts
                        prev_max = blk_max_ts.get(blk)
                        if prev_max is None or ts > prev_max:
                            blk_max_ts[blk] = ts
                elif "E2_OVERHEAD " in line:
                    e2 = parse_e2_line(line)
                    if e2:
                        e2_samples.append(e2)

    gaps = []
    tx_weighted = []
    for blk, cnt in blk_count.items():
        if cnt == n_honest:
            g = float(blk_max_ts[blk] - blk_min_ts[blk])
            gaps.append(g)
            tx_weighted.append((g, blk_txs.get(blk, 1)))
    gaps.sort()
    tx_weighted.sort(key=lambda x: x[0])

    gap_stats = {
        "n_honest": n_honest,
        "excluded_ids": sorted(excl),
        "matched_blocks": len(gaps),
        "total_blocks_seen": len(blk_count),
        "mean_ms": round(statistics.mean(gaps), 1) if gaps else None,
        "p50_ms": round(pct(gaps, 0.50), 1) if gaps else None,
        "p90_ms": round(pct(gaps, 0.90), 1) if gaps else None,
        "p99_ms": round(pct(gaps, 0.99), 1) if gaps else None,
        "max_ms": round(gaps[-1], 1) if gaps else None,
        "tx_weighted_p50_ms": round(weighted_pct(tx_weighted, 0.50), 1) if tx_weighted else None,
        "tx_weighted_p99_ms": round(weighted_pct(tx_weighted, 0.99), 1) if tx_weighted else None,
    }
    return {
        "log_dir": log_dir,
        "first_to_last_gap": gap_stats,
        "deferred_breakdown": {},
        "core_queue_30s_buckets": {},
        "e2_overhead": summarize_e2_samples(e2_samples),
    }


def parse_prom_latency_buckets(prom_text):
    """Parse shared workload latency_s_bucket cumulative counts from Prometheus text."""
    buckets = {}
    for line in prom_text.splitlines():
        if 'workload="shared"' not in line or not line.startswith("latency_s_bucket{"):
            continue
        m = BUCKET_RE.match(line.strip())
        if m:
            le_str, val_str = m.groups()
            le = float("inf") if le_str == "+Inf" else float(le_str)
            buckets[le] = float(val_str)
    return buckets


def interpolate_histogram_pct(before_buckets, after_buckets, p):
    """Linear histogram interpolation of percentile `p` in ms from steady-state bucket delta."""
    les = sorted(set(after_buckets.keys()))
    deltas = []
    for le in les:
        d = max(0.0, after_buckets.get(le, 0.0) - before_buckets.get(le, 0.0))
        deltas.append((le, d))
    if not deltas:
        return None
    total = deltas[-1][1]
    if total <= 0:
        return None
    target = total * p
    prev_le = 0.0
    prev_cnt = 0.0
    for le, cnt in deltas:
        if cnt >= target:
            if le == float("inf"):
                return round(prev_le * 1000.0, 1)
            span = max(cnt - prev_cnt, 1e-9)
            frac = (target - prev_cnt) / span
            return round((prev_le + frac * (le - prev_le)) * 1000.0, 1)
        prev_le = le
        prev_cnt = cnt
    return None


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Extract E2 (overhead), E3 (commit paths), and E4 (honest-replica delivery gap) metrics from protocol logs."
    )
    parser.add_argument(
        "--exclude-ids",
        default="auto",
        help="Replica IDs to exclude from the honest-replica E4 delivery gap: 'auto' (default, excludes 0..f-1 for A3/A5 runs and none for A0/A1), 'none', or comma-separated IDs (e.g., '0' or '0,1,2,3,4,5').",
    )
    parser.add_argument("log_dirs", nargs="+", help="One or more benchmark log directories.")
    args = parser.parse_args()

    raw_excl = args.exclude_ids.strip().lower()
    if raw_excl in ("", "auto"):
        exclude_ids = None
    elif raw_excl == "none":
        exclude_ids = set()
    else:
        exclude_ids = {int(tok.strip()) for tok in args.exclude_ids.split(",") if tok.strip()}

    for raw in args.log_dirs:
        d = os.path.expanduser(raw)
        if not os.path.isdir(d):
            print(f"{raw}: MISSING")
            continue
        print(json.dumps(analyze_run(d, exclude_ids=exclude_ids), indent=2))
