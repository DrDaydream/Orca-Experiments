#!/usr/bin/env python3
"""
Resumable 180s x 3 master benchmark orchestrator for the Orca 6-protocol evaluation suite.

Main evaluation (Phases 1-3): 4 apples-to-apples Narwhal certified-DAG protocols on 200 GB gp3:
  - Orca-A:    e295cf8 (~/experiments/Orca-A)
  - Orca-B:    a848d51 (~/experiments/Orca-B-grbc)
  - Bullshark: db6de7e (~/experiments/Bullshark-Ubuntu24-orca-fault-models)
  - DAG-Rider: db6de7e (same repo + BULLSHARK_PURE_FALLBACK=1)

Optional Phase 4 (Mahi-Mahi) remains supported if explicitly passed via --phase 4.

Features:
  - Automatic 1-second remote binary symlink switch between Orca-A / Orca-B / Bullshark-Ubuntu24.
  - Extracts ONLY the latest SUMMARY: block into summary.txt, summaries.log, and stdout.
  - Wall-hit pruning on rep=1 (skips rep 2..3 and higher rates in the same curve).
  - Full resumability (--resume default ON) + optional --auto-stop (runs fab stop in finally:).
  - Automatically computes overhead, commit-path, and replica delivery-gap metrics via analyze_paper_metrics.py.
"""

import argparse
import copy
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

EXP_ROOT = os.path.expanduser("~/experiments")
ANALYSIS_DIR = os.path.join(EXP_ROOT, "analysis")
DEFAULT_OUT_ROOT = os.path.join(EXP_ROOT, "paper_v4_180x3")

if ANALYSIS_DIR not in sys.path:
    sys.path.insert(0, ANALYSIS_DIR)

try:
    import analyze_paper_metrics as apm
except Exception:
    apm = None

BASE_ENV = os.environ.copy()
BASE_ENV["PATH"] = (
    f"{os.path.expanduser('~/.local/bin')}:{os.path.expanduser('~/.cargo/bin')}:"
    f"{BASE_ENV.get('PATH', '')}"
)

LOCKED_COMMITS = {
    "Orca-A": "718f7ea",
    "Orca-B": "bd6b44f",
    "Bullshark": "415fe43",
    "DAG-Rider": "415fe43",
    "Mysticeti": "9ab3c06",
    "Mahi-Mahi": "efae575",
}

REPO_DIRS = {
    "Orca-A": os.path.join(EXP_ROOT, "Orca-A"),
    "Orca-B": os.path.join(EXP_ROOT, "Orca-B-grbc"),
    "Bullshark": os.path.join(EXP_ROOT, "Bullshark-Ubuntu24-orca-fault-models"),
    "DAG-Rider": os.path.join(EXP_ROOT, "Bullshark-Ubuntu24-orca-fault-models"),
    "Mysticeti": os.path.join(EXP_ROOT, "mysticeti"),
    "Mahi-Mahi": os.path.join(EXP_ROOT, "mahi-mahi-ubuntu24"),
}

REMOTE_REPO_NAMES = {
    "Orca-A": "Orca-A",
    "Orca-B": "Orca-B",
    "Bullshark": "Bullshark-Ubuntu24",
    "DAG-Rider": "Bullshark-Ubuntu24",
    "Mysticeti": "mysticeti",
    "Mahi-Mahi": "mahi-mahi-ubuntu24",
}

NARWHAL_PROTOS = ["Orca-A", "Orca-B", "Bullshark", "DAG-Rider"]
UNCERTIFIED_PROTOS = ["Mysticeti", "Mahi-Mahi"]

RATE_MATRIX = {
    20: {
        "A0": [50_000, 75_000, 100_000, 125_000, 150_000, 175_000, 200_000, 225_000],
        "A0_UNCERT": [50_000, 100_000, 150_000, 175_000, 200_000, 225_000, 250_000, 275_000],
        "A1": [50_000, 100_000, 150_000, 175_000, 200_000, 225_000, 250_000],
        "A3": [25_000, 50_000, 75_000, 100_000],
        "A5": [25_000, 50_000, 75_000, 100_000],
        "Fork-A3": [50_000, 100_000],
        "Fork-A5": [50_000, 100_000],
    },
    10: {
        "A0": [50_000, 100_000, 150_000, 200_000, 250_000],
        "A0_UNCERT": [50_000, 100_000, 150_000, 200_000, 250_000],
        "A1": [50_000, 100_000, 150_000, 200_000],
        "A3": [25_000, 50_000, 75_000],
        "A5": [25_000, 50_000, 75_000],
    },
}

TS_RE = re.compile(r"\[(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z)")


def build_jobs(phases, protocols, nodes_filter, modes_filter, rates_filter, reps):
    jobs = []
    # Phase 1: n=20 Narwhal 4 protocols (A0, A1, A3, A5)
    if 1 in phases:
        for mode in ("A0", "A1", "A3", "A5"):
            for proto in NARWHAL_PROTOS:
                for rate in RATE_MATRIX[20][mode]:
                    jobs.append((1, proto, 20, mode, rate))
    # Phase 2: n=20 Uncertified 2 protocols (A0, A1, A3[DelayA3], A5[DelayA5], Fork-A3, Fork-A5)
    if 2 in phases:
        for mode in ("A0", "A1", "A3", "A5", "Fork-A3", "Fork-A5"):
            rate_key = "A0_UNCERT" if mode == "A0" else mode
            for proto in UNCERTIFIED_PROTOS:
                for rate in RATE_MATRIX[20][rate_key]:
                    jobs.append((2, proto, 20, mode, rate))
    # Phase 3: n=10 all 6 protocols (A0, A1, A3, A5) on 10 nodes (50% hourly cost)
    if 3 in phases:
        for mode in ("A0", "A1", "A3", "A5"):
            for proto in NARWHAL_PROTOS + UNCERTIFIED_PROTOS:
                rate_key = "A0_UNCERT" if (mode == "A0" and proto in UNCERTIFIED_PROTOS) else mode
                for rate in RATE_MATRIX[10][rate_key]:
                    jobs.append((3, proto, 10, mode, rate))

    filtered = []
    for phase, proto, n, mode, rate in jobs:
        if protocols and proto not in protocols:
            continue
        if nodes_filter and n not in nodes_filter:
            continue
        if modes_filter and mode not in modes_filter:
            continue
        if rates_filter and rate not in rates_filter:
            continue
        filtered.append(
            {
                "phase": phase,
                "protocol": proto,
                "nodes": n,
                "faults": (n - 1) // 3,
                "mode": mode,
                "rate": rate,
                "reps": reps,
            }
        )
    # Support ad-hoc probe rates (e.g., --rates 300000) not in default RATE_MATRIX
    if not filtered and protocols and nodes_filter and modes_filter and rates_filter:
        for proto in protocols:
            for n in nodes_filter:
                for mode in modes_filter:
                    for rate in rates_filter:
                        ph = 1 if (n == 20 and proto in NARWHAL_PROTOS) else (2 if n == 20 else 3)
                        filtered.append(
                            {
                                "phase": ph,
                                "protocol": proto,
                                "nodes": n,
                                "faults": (n - 1) // 3,
                                "mode": mode,
                                "rate": rate,
                                "reps": reps,
                            }
                        )
    return filtered


def git_short_head(repo_dir):
    return subprocess.check_output(
        ["git", "-C", repo_dir, "rev-parse", "--short", "HEAD"], text=True
    ).strip()


def switch_narwhal_symlinks(proto, min_hosts=10):
    """Switch ~/node and ~/benchmark_client symlinks across all running EC2 worker nodes."""
    orca_bench = os.path.join(REPO_DIRS["Orca-A"], "benchmark")
    if orca_bench not in sys.path:
        sys.path.insert(0, orca_bench)
    from benchmark.instance import InstanceManager

    mgr = InstanceManager.make(os.path.join(orca_bench, "settings.json"))
    hosts = mgr.hosts(flat=True)
    if len(hosts) < min_hosts:
        raise RuntimeError(f"Need at least {min_hosts} running EC2 hosts for {proto}, found {len(hosts)}")
    key_path = mgr.settings.key_path
    rname = REMOTE_REPO_NAMES[proto]
    cmd = (
        f"ln -sf $HOME/{rname}/target/release/node $HOME/node && "
        f"ln -sf $HOME/{rname}/target/release/benchmark_client $HOME/benchmark_client && "
        f"test $HOME/node -ef $HOME/{rname}/target/release/node"
    )

    def one(ip):
        p = subprocess.run(
            ["ssh", "-i", key_path, "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10", f"ubuntu@{ip}", cmd],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        return ip, p.returncode, (p.stderr or "").strip()

    with ThreadPoolExecutor(max_workers=len(hosts)) as ex:
        res = list(ex.map(one, hosts))
    bad = [x for x in res if x[1] != 0]
    if bad:
        raise RuntimeError(f"Symlink switch to {proto} failed on {len(bad)} hosts: {bad[:3]}")
    print(f"[SYMLINK] Switched {len(hosts)} nodes -> {rname}/target/release/{{node,benchmark_client}}", flush=True)


def parse_ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").timestamp()


def extract_latest_summary(txt):
    """Extract only the final SUMMARY: block from an appended Narwhal bench-*.txt file."""
    marker = " SUMMARY:\n"
    idx = txt.rfind(marker)
    if idx == -1:
        idx = txt.rfind("SUMMARY:")
        if idx == -1:
            return txt.strip()
    start = txt.rfind("-----------------------------------------", 0, idx)
    if start == -1:
        start = idx
    return txt[start:].strip()


def parse_narwhal_summary(path):
    txt = open(path, encoding="utf-8", errors="replace").read()
    latest = extract_latest_summary(txt)

    def grab_int(label):
        m = re.search(rf"{re.escape(label)}:\s*([\d,]+)", latest)
        return int(m.group(1).replace(",", "")) if m else None

    def grab_float(label):
        m = re.search(rf"{re.escape(label)}:\s*([\d,\.]+)", latest)
        return float(m.group(1).replace(",", "")) if m else None

    return {
        "exec_time_s": grab_float("Execution time"),
        "cons_dur_s": grab_float("Consensus duration"),
        "cons_tps": grab_int("Consensus TPS"),
        "cons_bps": grab_int("Consensus BPS"),
        "cons_avg_ms": grab_int("Consensus latency"),
        "cons_p50_ms": grab_int("Consensus latency P50"),
        "cons_p99_ms": grab_int("Consensus latency P99"),
        "leader_commit_ms": grab_float("Leader commit latency"),
        "leader_interval_ms": grab_float("Leader commit interval"),
        "e2e_dur_s": grab_float("End-to-end duration"),
        "e2e_tps": grab_int("End-to-end TPS"),
        "e2e_bps": grab_int("End-to-end BPS"),
        "e2e_avg_ms": grab_int("End-to-end latency"),
        "e2e_p50_ms": grab_int("End-to-end latency P50"),
        "e2e_p99_ms": grab_int("End-to-end latency P99"),
        "steady_ratio": grab_float("Steady-state leader ratio"),
        "fallback_ratio": grab_float("Fallback leader ratio"),
        "fallback_commit_ratio": grab_float("Fallback commit ratio"),
        "aba_starts": grab_int("ABA starts"),
        "aba_bps": grab_int("ABA total send rate"),
        "aba_dur_p50_ms": grab_float("ABA duration P50"),
        "aba_dur_p99_ms": grab_float("ABA duration P99"),
    }, latest


def check_narwhal_health(log_dir, expected_active, duration_s=180):
    primaries = sorted(glob.glob(os.path.join(log_dir, "primary-*.log")))
    if not primaries:
        return {"ok_liveness": False, "ok_tail": False, "reason": "no primary logs"}
    node_first, node_last, node_times = [], [], []
    g_max, g_min = 0.0, None
    for pf in primaries:
        fc, lc, ts_list = None, None, []
        with open(pf, encoding="utf-8", errors="replace") as f:
            for line in f:
                if "Committed B" in line:
                    m = TS_RE.search(line)
                    if not m:
                        continue
                    t = parse_ts(m.group(1))
                    if fc is None:
                        fc = t
                    lc = t
                    ts_list.append(t)
        if lc is not None:
            g_max = max(g_max, lc)
        if fc is not None:
            g_min = fc if g_min is None else min(g_min, fc)
        node_first.append(fc)
        node_last.append(lc)
        node_times.append(ts_list)
    if g_max == 0.0 or g_min is None:
        return {"ok_liveness": False, "ok_tail": False, "reason": "zero commits"}

    active_at_end = sum(
        1 for lc in node_last if lc is not None and (g_max - lc) <= 30.0
    )
    spans = [lc - fc for fc, lc in zip(node_first, node_last) if fc and lc]
    span_s = max(spans) if spans else 0.0
    agg_buckets = defaultdict(int)
    for ts_list in node_times:
        for t in ts_list:
            dt = t - g_min
            if dt >= 30.0:
                b = 30 + int((dt - 30.0) // 30) * 30
                agg_buckets[b] += 1
    mid_c = sum(agg_buckets[b] for b in (30, 60))
    tail_c = sum(agg_buckets[b] for b in (90, 120))
    tail_ratio = (tail_c / mid_c) if mid_c > 0 else 0.0
    zero_tail = sum(1 for b in (90, 120) if agg_buckets[b] == 0)
    min_span = max(35.0, duration_s - 40.0)
    ok_liveness = (active_at_end >= max(1, expected_active - 1)) and (span_s >= min_span)
    ok_tail = (tail_ratio >= 0.70) and (zero_tail == 0)
    return {
        "active_at_end": active_at_end,
        "expected_active": expected_active,
        "commit_span_s": round(span_s, 1),
        "tail_ratio": round(tail_ratio, 3),
        "zero_tail_buckets": zero_tail,
        "ok_liveness": ok_liveness,
        "ok_tail": ok_tail,
    }


def find_newest_bench_result(results_dir, since_ts):
    candidates = glob.glob(os.path.join(results_dir, "**", "bench-*.txt"), recursive=True)
    fresh = [(os.path.getmtime(p), p) for p in candidates if os.path.getmtime(p) >= since_ts - 2.0]
    if not fresh:
        return None
    fresh.sort()
    return fresh[-1][1]


def narwhal_cmd(proto, n, f, mode, rate, duration):
    cmd = ["fab", "remote", f"--nodes={n}", f"--rate={rate}", f"--duration={duration}", "--runs=1"]
    if mode == "A0":
        cmd += ["--adversary=A0"]
    elif mode == "A1":
        cmd += ["--adversary=A1", f"--byzantine={f}"]
    elif mode == "A3":
        ids = ",".join(str(i) for i in range(f))
        cmd += ["--adversary=A3", f"--byzantine-ids={ids}", "--delay-ms=5000", "--seed=1"]
    elif mode == "A5":
        cmd += ["--adversary=A5", "--delay-ms=5000", "--seed=1"]
    else:
        raise ValueError(f"Unsupported Narwhal mode: {mode}")

    if proto in ("Orca-A", "Orca-B"):
        cmd += ["--header-size=1000"]

    env = BASE_ENV.copy()
    if proto == "DAG-Rider":
        env["BULLSHARK_PURE_FALLBACK"] = "1"
    else:
        env.pop("BULLSHARK_PURE_FALLBACK", None)
    return cmd, env


def mahi_settings_for(base_settings, n, f, mode, rate, duration):
    cfg = copy.deepcopy(base_settings)
    cfg["instances"]["type"] = "m5d.8xlarge"
    bench = cfg["benchmark"]
    bench["nodes"] = n
    bench["rate"] = rate
    bench["tx_size"] = 512
    bench["duration"] = duration
    bench["warmup"] = 20
    bench["runs"] = 1
    bench["leaders"] = 4
    bench["wave_length"] = 5
    bench["leader_timeout_ms"] = 1000
    # Upstream Mahi-Mahi 7c928c0 preserves Mysticeti's inverted `if self.enable { return; }`
    # flag in synchronizer.rs:319, so `enable_synchronizer=False` genuinely enables RequestBlocks.
    bench["enable_synchronizer"] = False
    bench["leader_schedule"] = "round_robin"

    if mode == "A0":
        bench["faults"] = 0
        bench["adversary"] = {"mode": "A0", "byzantine_authorities": []}
    elif mode == "A1":
        bench["faults"] = f
        bench["adversary"] = {"mode": "A0", "byzantine_authorities": []}
    elif mode in ("Fork-A3", "Fork-A5"):
        native_mode = "A3" if mode == "Fork-A3" else "A5"
        late_delay_ms = 1000
        bench["faults"] = 0
        bench["adversary"] = {
            "mode": native_mode,
            "byzantine_authorities": list(range(f)),
            "seed": 1,
            "start_after_ms": 20_000,
            "duration_ms": duration * 1000 - late_delay_ms,
            "delay_ms": 250,
            "late_delay_ms": late_delay_ms,
            "max_pending_messages": 4096,
            "max_pending_bytes": 67_108_864,
            "max_extra_bytes_per_round": 8_388_608,
            "target_authority": None,
            "target_round": None,
        }
    else:
        raise ValueError(f"Unsupported Mahi-Mahi mode: {mode}")
    return cfg


def audit_mahi_logs(run_dir):
    counts = defaultdict(int)
    for log_path in glob.glob(os.path.join(run_dir, "**", "*.log"), recursive=True):
        with open(log_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                for ev in ("adversary_overflow", "adversary_fork", "adversary_fallback", "adversary_abandon"):
                    if ev in line:
                        counts[ev] += 1
    return dict(counts)


def is_wall_hit(proto, mode, rec):
    if not rec.get("ok"):
        return True
    ratio = rec.get("achieve_ratio", 0.0)
    if proto in UNCERTIFIED_PROTOS:
        lat = (rec.get("metrics") or {}).get("mean_latency_ms")
        tps = (rec.get("metrics") or {}).get("tps") or 0
        if tps <= 0:
            return True
        if mode in ("A0", "A1") and ratio < 0.65 and (lat is None or lat > 30_000):
            return True
        return False
    else:
        m = rec.get("metrics") or {}
        h = rec.get("health") or {}
        if (m.get("e2e_tps") or 0) <= 0:
            return True
        if mode in ("A0", "A1"):
            if (not h.get("ok_liveness") and not h.get("ok_tail")) or (
                ratio < 0.70 and (not h.get("ok_tail") or not h.get("ok_liveness"))
            ):
                return True
        else:
            if ratio < 0.50 and not h.get("ok_liveness"):
                return True
        return False


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def append_summary_log(out_root, header, body):
    for fname in ("summaries.log", "summaries_clean.log"):
        p = os.path.join(out_root, fname)
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"\n{'=' * 90}\n{header}\n{'=' * 90}\n{body.rstrip()}\n")


def compress_and_cleanup_logs(logs_dst, out_dir):
    """Losslessly compress logs/ -> logs.tar.gz (10x smaller) and remove uncompressed dir."""
    if not os.path.isdir(logs_dst):
        return None
    tgz_path = os.path.join(out_dir, "logs.tar.gz")
    tmp_tgz = tgz_path + ".tmp"
    with tarfile.open(tmp_tgz, "w:gz", compresslevel=6) as tf:
        tf.add(logs_dst, arcname="logs")
    os.replace(tmp_tgz, tgz_path)
    shutil.rmtree(logs_dst)
    return tgz_path


def refresh_live_tables(out_root):
    gen_py = os.path.join(ANALYSIS_DIR, "gen_paper_tables.py")
    if os.path.isfile(gen_py):
        subprocess.run(
            ["python3", gen_py, "--root", out_root],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def collect_narwhal_db_mb(n):
    """Zero-overhead post-run RocksDB disk footprint (`du -sb ~/.db-*`) across `n` worker hosts."""
    try:
        hosts, key_path = get_shared_ec2_hosts(n)
    except Exception:
        return None
    ssh_opts = ["-i", key_path, "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=8"]

    def one(ip):
        r = subprocess.run(
            ["ssh", *ssh_opts, f"ubuntu@{ip}", "du -sb $HOME/.db-* 2>/dev/null | awk '{s+=$1} END {print s+0}'"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
        )
        val = r.stdout.strip()
        return int(val) / (1024 * 1024) if r.returncode == 0 and val.isdigit() and int(val) > 0 else None

    with ThreadPoolExecutor(max_workers=len(hosts)) as ex:
        vals = [v for v in ex.map(one, hosts) if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def run_narwhal_rep(job, rep, commit, out_dir, out_root, duration):
    proto, n, f, mode, rate = job["protocol"], job["nodes"], job["faults"], job["mode"], job["rate"]
    bench_dir = os.path.join(REPO_DIRS[proto], "benchmark")
    expected_active = (n - f) if mode == "A1" else n
    offered_rate = math.ceil(rate / n) * expected_active
    cmd, env = narwhal_cmd(proto, n, f, mode, rate, duration)

    proc = None
    res_file = None
    for attempt in range(1, 4):
        print(
            f"\n>>> [{proto} ({commit})] n={n} {mode} rate={rate:,} (offered={offered_rate:,}) rep={rep} attempt={attempt}",
            flush=True,
        )
        t0 = time.time()
        proc = subprocess.run(
            cmd, cwd=bench_dir, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True
        )
        elapsed = time.time() - t0
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        res_file = find_newest_bench_result(os.path.join(bench_dir, "results"), t0)
        print(f"    exit={proc.returncode} elapsed={elapsed:.1f}s res_file={res_file}", flush=True)
        if proc.returncode == 0 and res_file and os.path.exists(res_file):
            break
        fatal = any(
            k in combined
            for k in (
                "No such file or directory",
                "Failed to update nodes",
                "There are not enough instances available",
                "Invalid nodes or bench parameters",
                "rerun fab install",
                "run fab install first",
            )
        )
        if fatal:
            print("FATAL STDOUT/STDERR:\n", combined[-2000:], flush=True)
            raise RuntimeError(f"Fatal infra error in {proto} n={n} {mode} r={rate}")
        if attempt < 3:
            print("    Transient error; running fab kill and retrying in 8s...", flush=True)
            subprocess.run(["fab", "kill"], cwd=bench_dir, env=env, stdin=subprocess.DEVNULL, capture_output=True)
            time.sleep(8)

    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    logs_src = os.path.join(bench_dir, "logs")
    logs_dst = os.path.join(out_dir, "logs")
    if os.path.isdir(logs_src):
        shutil.copytree(logs_src, logs_dst)

    rec = {
        "schema": "paper_v4_run",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "phase": job["phase"],
        "protocol": proto,
        "commit": commit,
        "nodes": n,
        "faults": f if mode == "A1" else 0,
        "byzantine": f if mode in ("A3", "A5") else 0,
        "mode": mode,
        "rate": rate,
        "offered_rate": offered_rate,
        "duration_s": duration,
        "rep": rep,
        "command": " ".join(cmd),
        "status": "complete",
    }

    if proc.returncode != 0 or not res_file or not os.path.exists(res_file):
        rec["ok"] = False
        rec["error"] = f"fab_failed(rc={proc.returncode},res_found={bool(res_file)})"
        compress_and_cleanup_logs(logs_dst, out_dir)
        save_json(os.path.join(out_dir, "record.json"), rec)
        return rec

    metrics, latest_summary = parse_narwhal_summary(res_file)
    with open(os.path.join(out_dir, "summary.txt"), "w", encoding="utf-8") as sf:
        sf.write(latest_summary + "\n")

    health = check_narwhal_health(logs_dst, expected_active, duration_s=duration)
    e2e_tps = metrics.get("e2e_tps") or 0
    ratio = e2e_tps / offered_rate if offered_rate > 0 else 0.0

    paper_metrics = None
    excl_ids = set(range(f)) if mode in ("A3", "A5") else None
    if apm is not None and os.path.isdir(logs_dst):
        try:
            paper_metrics = apm.analyze_run(logs_dst, exclude_ids=excl_ids)
            save_json(os.path.join(out_dir, "paper_metrics.json"), paper_metrics)
        except Exception as e:
            paper_metrics = {"error": str(e)}

    # Compress full raw logs losslessly after health & offline metrics are extracted
    tgz_path = compress_and_cleanup_logs(logs_dst, out_dir)
    if tgz_path:
        rec["logs_archive"] = "logs.tar.gz"
        rec["logs_archive_mb"] = round(os.path.getsize(tgz_path) / (1024 * 1024), 2)

    rocksdb_mb = collect_narwhal_db_mb(n)
    if rocksdb_mb is not None:
        metrics["rocksdb_disk_mb_mean"] = rocksdb_mb

    aba_bps_pct = (
        round(metrics["aba_bps"] / metrics["cons_bps"] * 100.0, 4)
        if metrics.get("aba_bps") is not None and metrics.get("cons_bps")
        else None
    )
    e2_obj = paper_metrics.get("e2_overhead") if isinstance(paper_metrics, dict) else None
    if rocksdb_mb is not None:
        if isinstance(e2_obj, dict):
            e2_obj["rocksdb_disk_mb_mean"] = rocksdb_mb
        else:
            e2_obj = {"rocksdb_disk_mb_mean": rocksdb_mb}
    overhead_summary = {
        "aba_bps_pct": aba_bps_pct,
        "aba_dur_p50_ms": metrics.get("aba_dur_p50_ms"),
        "aba_dur_p99_ms": metrics.get("aba_dur_p99_ms"),
        "core_queue_30s_buckets": (
            paper_metrics.get("core_queue_30s_buckets")
            if isinstance(paper_metrics, dict)
            else None
        ),
        "e2_overhead": e2_obj,
    }

    rec.update(
        ok=True,
        achieve_ratio=round(ratio, 4),
        metrics=metrics,
        health=health,
        paper_metrics_summary=(
            {
                "gap": paper_metrics.get("first_to_last_gap"),
                "deferred": paper_metrics.get("deferred_breakdown"),
                "overhead": overhead_summary,
            }
            if isinstance(paper_metrics, dict) and "error" not in paper_metrics
            else paper_metrics
        ),
    )
    save_json(os.path.join(out_dir, "record.json"), rec)

    hdr = f"{proto} ({commit}) | n={n} | {mode} | rate={rate:,} (offered={offered_rate:,}) | rep={rep}"
    append_summary_log(out_root, hdr, latest_summary)
    refresh_live_tables(out_root)
    print(f"--- VERBATIM SUMMARY ({hdr}) ---\n{latest_summary}\n--- END SUMMARY ---", flush=True)
    return rec


def get_shared_ec2_hosts(n):
    """Discover `n` balanced running EC2 hosts across all 5 AWS regions via Narwhal InstanceManager."""
    orca_bench = os.path.join(REPO_DIRS["Orca-A"], "benchmark")
    if orca_bench not in sys.path:
        sys.path.insert(0, orca_bench)
    from benchmark.instance import InstanceManager

    mgr = InstanceManager.make(os.path.join(orca_bench, "settings.json"))
    by_region = mgr.hosts(flat=False)
    regions = sorted(by_region.keys())
    selected = []
    # Round-robin across regions for exact geographic balance (4/region for n=20, 2/region for n=10)
    idx = 0
    while len(selected) < n:
        progressed = False
        for reg in regions:
            ips = by_region[reg]
            if idx < len(ips):
                selected.append(ips[idx])
                progressed = True
                if len(selected) == n:
                    break
        if not progressed:
            break
        idx += 1
    if len(selected) < n:
        raise RuntimeError(f"Need {n} running shared EC2 hosts, found {len(selected)}")
    return selected, mgr.settings.key_path


def _parse_prom_shared_count_sum(prom_text):
    cnt = None
    sm = None
    for line in prom_text.splitlines():
        if 'workload="shared"' not in line:
            continue
        if line.startswith("latency_s_count{"):
            cnt = float(line.split()[-1])
        elif line.startswith("latency_s_sum{"):
            sm = float(line.split()[-1])
    return cnt, sm


def run_uncertified_rep(proto, job, rep, commit, out_dir, out_root, duration):
    """Run Mysticeti or Mahi-Mahi directly on the shared 20-node m5d.8xlarge gp3 fleet
    with 20-way parallel launch, 30s warmup, 180s steady-state [30s..210s] Prometheus delta,
    28-bucket P50/P99 interpolation, post-run WAL du -sb (E2), and COMMIT_TS gap (E4)."""
    import shlex
    import yaml

    n, f, mode, rate = job["nodes"], job["faults"], job["mode"], job["rate"]
    warmup = 30
    expected_active = (n - f) if mode == "A1" else n
    per_node_tps = rate // n
    offered_rate = per_node_tps * expected_active
    hosts, key_path = get_shared_ec2_hosts(n)

    ctrl_bin = os.path.join(REPO_DIRS[proto], "target/release/mysticeti")
    remote_bin = f"$HOME/{REMOTE_REPO_NAMES[proto]}/target/release/mysticeti"
    if not os.path.isfile(ctrl_bin):
        raise RuntimeError(f"Missing controller binary for {proto}: {ctrl_bin}")

    # Protocol defaults (aligned 1,000 ms leader_timeout across Mysticeti and Mahi-Mahi)
    if proto == "Mysticeti":
        leaders, wave_length, leader_timeout_ms = 2, 3, 1000
    else:
        leaders, wave_length, leader_timeout_ms = 2, 5, 1000

    # Adversary configuration
    adv_base = {
        "mode": "A0",
        "byzantine_authorities": [],
        "seed": 1,
        "start_after_ms": 0,
        "duration_ms": (warmup + duration + 60) * 1000,
        "delay_ms": 200,
        "late_delay_ms": 1000,
        "max_pending_messages": 4096,
        "max_pending_bytes": 67_108_864,
        "max_extra_bytes_per_round": 8_388_608,
        "target_authority": None,
        "target_round": None,
    }
    if mode in ("A0", "A1"):
        pass
    elif mode == "A3":
        adv_base.update(mode="DelayA3", byzantine_authorities=list(range(f)), delay_ms=5000, late_delay_ms=5000)
    elif mode == "A5":
        adv_base.update(mode="DelayA5", byzantine_authorities=list(range(f)), delay_ms=5000, late_delay_ms=5000)
    elif mode in ("Fork-A3", "Fork-A5"):
        adv_base.update(
            mode="A3" if mode == "Fork-A3" else "A5",
            byzantine_authorities=list(range(f)),
            start_after_ms=warmup * 1000,
            duration_ms=duration * 1000,
            delay_ms=250,
            late_delay_ms=1000,
        )
    else:
        raise ValueError(f"Unsupported mode {mode} for {proto}")

    run_id = f"{proto.lower()}_n{n}_{mode}_r{rate}_rep{rep}_{int(time.time())}"
    remote_dir = f"/home/ubuntu/uncert_runs/{run_id}"
    tmux_sock = f"uncert-{proto.lower()}"
    ssh_opts = ["-i", key_path, "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10"]

    def ssh_run(ip, cmd, timeout=30):
        return subprocess.run(
            ["ssh", *ssh_opts, f"ubuntu@{ip}", cmd],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
        )

    def stop_all():
        stop_cmd = (
            f"tmux -L {tmux_sock} kill-server 2>/dev/null || true; "
            "pkill -9 -x mysticeti 2>/dev/null || true; "
            "for _ in $(seq 1 20); do "
            "  pgrep -x mysticeti >/dev/null 2>&1 && { sleep 1; continue; }; "
            "  ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE ':(15[0-4][0-9])$' && { sleep 1; continue; }; "
            "  break; "
            "done"
        )
        with ThreadPoolExecutor(max_workers=len(hosts)) as ex:
            list(ex.map(lambda ip: ssh_run(ip, stop_cmd, timeout=35), hosts))

    print(
        f"\n>>> [{proto} ({commit})] n={n} {mode} rate={rate:,} (offered={offered_rate:,}) rep={rep} [warmup={warmup}s + dur={duration}s]",
        flush=True,
    )
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    genesis_dir = os.path.join(out_dir, "genesis")
    os.makedirs(genesis_dir, exist_ok=True)
    logs_dst = os.path.join(out_dir, "logs")
    os.makedirs(logs_dst, exist_ok=True)
    prom_dir = os.path.join(out_dir, "metrics")
    os.makedirs(prom_dir, exist_ok=True)

    # Generate configs locally with controller binary
    if proto == "Mysticeti":
        subprocess.run(
            [ctrl_bin, "benchmark-genesis", "--ips", *hosts, "--working-directory", genesis_dir, "--number-of-leaders", str(leaders)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        p_path = os.path.join(genesis_dir, "parameters.yaml")
        params = yaml.safe_load(open(p_path))
        params["adversary"] = adv_base
        params["wave_length"] = wave_length
        params["enable_pipelining"] = True
        params["leader_timeout"] = {"secs": leader_timeout_ms // 1000, "nanos": (leader_timeout_ms % 1000) * 1_000_000}
        with open(p_path, "w") as f_out:
            yaml.safe_dump(params, f_out, sort_keys=False)
        for i in range(n):
            pr_path = os.path.join(genesis_dir, "private", f"{i}.yaml")
            pr = yaml.safe_load(open(pr_path))
            pr["storage_path"] = f"{remote_dir}/storage-{i}"
            with open(pr_path, "w") as f_out:
                yaml.safe_dump(pr, f_out, sort_keys=False)
    else:
        subprocess.run(
            [ctrl_bin, "benchmark-genesis", "--ips", *hosts, "--working-directory", genesis_dir],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        p_path = os.path.join(genesis_dir, "public-config.yaml")
        pub = yaml.safe_load(open(p_path))
        pub["parameters"]["adversary"] = adv_base
        pub["parameters"].update(
            wave_length=wave_length,
            number_of_leaders=leaders,
            leader_timeout={"secs": leader_timeout_ms // 1000, "nanos": (leader_timeout_ms % 1000) * 1_000_000},
            consensus_only=True,
            # Preserve upstream Mahi-Mahi 7c928c0 default (enable_synchronizer=True).
            enable_synchronizer=True,
            enable_pipelining=True,
        )
        with open(p_path, "w") as f_out:
            yaml.safe_dump(pub, f_out, sort_keys=False)
        with open(os.path.join(genesis_dir, "client-parameters.yaml"), "w") as f_out:
            yaml.safe_dump({"load": per_node_tps, "transaction_size": 512, "initial_delay": {"secs": 0, "nanos": 0}}, f_out, sort_keys=False)
        for i in range(n):
            pr_path = os.path.join(genesis_dir, f"private-config-{i}.yaml")
            pr = yaml.safe_load(open(pr_path))
            pr["storage_path"] = f"{remote_dir}/storage-{i}"
            with open(pr_path, "w") as f_out:
                yaml.safe_dump(pr, f_out, sort_keys=False)

    active = list(enumerate(hosts[:expected_active]))
    stop_all()

    def launch_one(item):
        i, ip = item
        ssh_run(ip, f"rm -rf /home/ubuntu/uncert_runs && mkdir -p {remote_dir}/storage-{i}", timeout=20)
        if proto == "Mysticeti":
            files = [
                (os.path.join(genesis_dir, "committee.yaml"), f"{remote_dir}/committee.yaml"),
                (os.path.join(genesis_dir, "parameters.yaml"), f"{remote_dir}/parameters.yaml"),
                (os.path.join(genesis_dir, "private", f"{i}.yaml"), f"{remote_dir}/private-{i}.yaml"),
            ]
            start_script = (
                "#!/usr/bin/env bash\nset -euo pipefail\n"
                f"export TPS={per_node_tps}\nexport TRANSACTION_SIZE=512\n"
                "export CONSENSUS_ONLY=1\nunset USE_SYNCER\nexport INITIAL_DELAY=0\nexport RUST_LOG=info\n"
                f"exec {remote_bin} run --authority {i} "
                f"--committee-path {remote_dir}/committee.yaml "
                f"--parameters-path {remote_dir}/parameters.yaml "
                f"--private-config-path {remote_dir}/private-{i}.yaml "
                f"> {remote_dir}/node.log 2>&1\n"
            )
        else:
            files = [
                (os.path.join(genesis_dir, "committee.yaml"), f"{remote_dir}/committee.yaml"),
                (os.path.join(genesis_dir, "public-config.yaml"), f"{remote_dir}/public-config.yaml"),
                (os.path.join(genesis_dir, "client-parameters.yaml"), f"{remote_dir}/client-parameters.yaml"),
                (os.path.join(genesis_dir, f"private-config-{i}.yaml"), f"{remote_dir}/private-config-{i}.yaml"),
            ]
            start_script = (
                "#!/usr/bin/env bash\nset -euo pipefail\n"
                f"cd {remote_dir}\nexport CONSENSUS_ONLY=1\nexport RUST_LOG=info\n"
                f"exec {remote_bin} run --authority {i} "
                f"--committee-path {remote_dir}/committee.yaml "
                f"--public-config-path {remote_dir}/public-config.yaml "
                f"--private-config-path {remote_dir}/private-config-{i}.yaml "
                f"--client-parameters-path {remote_dir}/client-parameters.yaml "
                f"> {remote_dir}/node.log 2>&1\n"
            )
        for src, dst in files:
            r = subprocess.run(["scp", *ssh_opts, src, f"ubuntu@{ip}:{dst}"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
            if r.returncode != 0:
                raise RuntimeError(f"scp {src} -> {ip} failed: {r.stderr}")
        local_sh = os.path.join(genesis_dir, f"start-{i}.sh")
        with open(local_sh, "w", encoding="utf-8", newline="\n") as f_sh:
            f_sh.write(start_script)
        subprocess.run(["scp", *ssh_opts, local_sh, f"ubuntu@{ip}:{remote_dir}/start.sh"], check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        r = ssh_run(ip, f"tmux -L {tmux_sock} new-session -d -s node-{i} 'bash {remote_dir}/start.sh'", timeout=15)
        if r.returncode != 0:
            raise RuntimeError(f"tmux launch failed on {ip}: {r.stderr}")

    def scrape_all():
        def scrape_one(item):
            i, ip = item
            port = 1500 + n + i
            t0 = time.monotonic()
            r = ssh_run(ip, f"curl -fsS --max-time 10 http://127.0.0.1:{port}/metrics", timeout=15)
            t1 = time.monotonic()
            if r.returncode != 0 or not r.stdout:
                return (i, None, (t0 + t1) / 2)
            return (i, r.stdout, (t0 + t1) / 2)
        with ThreadPoolExecutor(max_workers=len(active)) as ex:
            return dict((i, (txt, ts)) for i, txt, ts in ex.map(scrape_one, active))

    try:
        launched_ok = False
        for attempt in range(1, 4):
            stop_all()
            with ThreadPoolExecutor(max_workers=len(active)) as ex:
                list(ex.map(launch_one, active))

            # Wait up to 45s for ALL active Prometheus endpoints to respond
            deadline = time.monotonic() + 45
            ready = 0
            while time.monotonic() < deadline:
                probe = scrape_all()
                ready = sum(1 for txt, _ in probe.values() if txt is not None)
                if ready == len(active):
                    break
                time.sleep(2)
            if ready == len(active):
                launched_ok = True
                break
            print(f"    [WARN] Startup attempt {attempt}/3: only {ready}/{len(active)} ready; retrying cleanly...", flush=True)

        if not launched_ok:
            raise RuntimeError(f"{proto} n={n} {mode} r={rate}: failed to reach {len(active)}/{len(active)} ready nodes after 3 attempts")

        print(f"    Launched {len(active)}/{len(active)} nodes; warming up {warmup}s...", flush=True)
        time.sleep(warmup)
        before_raw = scrape_all()
        print(f"    Captured before-snapshot; measuring steady-state {duration}s...", flush=True)
        time.sleep(duration)
        after_raw = scrape_all()
    finally:
        stop_all()

    # Collect WAL disk size (du -sb) and node logs in parallel
    def fetch_artifacts(item):
        i, ip = item
        du = ssh_run(ip, f"du -sb {remote_dir}/storage-{i} 2>/dev/null | awk '{{print $1}}'", timeout=15)
        disk_bytes = int(du.stdout.strip()) if du.returncode == 0 and du.stdout.strip().isdigit() else None
        subprocess.run(
            ["scp", *ssh_opts, f"ubuntu@{ip}:{remote_dir}/node.log", os.path.join(logs_dst, f"node-{i}.log")],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
        )
        return (i, disk_bytes)

    with ThreadPoolExecutor(max_workers=len(active)) as ex:
        disk_map = dict(ex.map(fetch_artifacts, active))

    # Parse steady-state [30s..210s] TPS, Mean, P50, P99 across all active replicas
    node_tps, node_mean, node_p50, node_p99 = [], [], [], []
    agg_before_b, agg_after_b = defaultdict(float), defaultdict(float)
    for i, _ in active:
        b_txt, b_ts = before_raw.get(i, (None, 0.0))
        a_txt, a_ts = after_raw.get(i, (None, 0.0))
        if b_txt:
            open(os.path.join(prom_dir, f"before-node-{i}.prom"), "w", encoding="utf-8").write(b_txt)
        if a_txt:
            open(os.path.join(prom_dir, f"after-node-{i}.prom"), "w", encoding="utf-8").write(a_txt)
        if not b_txt or not a_txt:
            continue
        dt = max(a_ts - b_ts, 1.0)
        bc, bs = _parse_prom_shared_count_sum(b_txt)
        ac, a_s = _parse_prom_shared_count_sum(a_txt)
        if bc is None or ac is None:
            continue
        dc = max(0.0, ac - bc)
        ds = max(0.0, a_s - bs)
        node_tps.append(dc / dt)
        if dc > 0:
            node_mean.append((ds / dc) * 1000.0)
        if apm is not None:
            bb = apm.parse_prom_latency_buckets(b_txt)
            ab = apm.parse_prom_latency_buckets(a_txt)
            for le, v in bb.items():
                agg_before_b[le] += v
            for le, v in ab.items():
                agg_after_b[le] += v
            p50 = apm.interpolate_histogram_pct(bb, ab, 0.50)
            p99 = apm.interpolate_histogram_pct(bb, ab, 0.99)
            if p50 is not None:
                node_p50.append(p50)
            if p99 is not None:
                node_p99.append(p99)

    tps = round(sum(node_tps) / len(node_tps), 1) if node_tps else 0.0
    mean_ms = round(sum(node_mean) / len(node_mean), 1) if node_mean else None
    p50_ms = apm.interpolate_histogram_pct(agg_before_b, agg_after_b, 0.50) if (apm and agg_after_b) else None
    p99_ms = apm.interpolate_histogram_pct(agg_before_b, agg_after_b, 0.99) if (apm and agg_after_b) else None
    ratio = tps / offered_rate if offered_rate > 0 else 0.0
    valid_disks = [v / (1024 * 1024) for v in disk_map.values() if v is not None]
    wal_disk_mb = round(sum(valid_disks) / len(valid_disks), 2) if valid_disks else None

    excl_ids = set(range(f)) if mode in ("A3", "A5", "Fork-A3", "Fork-A5") else None
    paper_metrics = apm.analyze_uncertified_logs(logs_dst, exclude_ids=excl_ids) if apm is not None else {}
    save_json(os.path.join(out_dir, "paper_metrics.json"), paper_metrics)
    log_audit = audit_mahi_logs(logs_dst)
    tgz_path = compress_and_cleanup_logs(logs_dst, out_dir)

    e2 = paper_metrics.get("e2_overhead") if isinstance(paper_metrics, dict) else None
    if isinstance(e2, dict):
        e2["wal_disk_mb_mean"] = wal_disk_mb
    elif wal_disk_mb is not None:
        e2 = {"wal_disk_mb_mean": wal_disk_mb}

    summary_txt = (
        f"-----------------------------------------\n"
        f" SUMMARY ({proto} steady-state [{warmup}s..{warmup+duration}s]):\n"
        f"-----------------------------------------\n"
        f" Protocol: {proto} ({commit})\n"
        f" Nodes: {n} (active: {len(active)}, faults: {f if mode == 'A1' else 0})\n"
        f" Mode: {mode} (adversary={adv_base['mode']}, delay_ms={adv_base['delay_ms']})\n"
        f" Nominal rate: {rate:,} tx/s (offered: {offered_rate:,} tx/s, tx_size=512 B)\n"
        f" Steady-state TPS: {tps:,.1f} tx/s (achieve={ratio:.3f})\n"
        f" Steady-state E2E latency Mean: {mean_ms} ms\n"
        f" Steady-state E2E latency P50: {p50_ms} ms\n"
        f" Steady-state E2E latency P99: {p99_ms} ms\n"
        f" E4 First-to-Last Gap: {paper_metrics.get('first_to_last_gap')}\n"
        f" E2 Overhead (RSS/WAL): {e2}\n"
        f" Adversary log audit: {log_audit}\n"
        f"-----------------------------------------"
    )
    with open(os.path.join(out_dir, "summary.txt"), "w", encoding="utf-8") as sf:
        sf.write(summary_txt + "\n")

    rec = {
        "schema": "paper_v4_run",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "phase": job["phase"],
        "protocol": proto,
        "commit": commit,
        "nodes": n,
        "faults": f if mode == "A1" else 0,
        "byzantine": f if mode in ("A3", "A5", "Fork-A3", "Fork-A5") else 0,
        "mode": mode,
        "rate": rate,
        "offered_rate": offered_rate,
        "duration_s": duration,
        "warmup_s": warmup,
        "rep": rep,
        "status": "complete",
        "ok": len(node_tps) == len(active) and tps > 0,
        "achieve_ratio": round(ratio, 4),
        "metrics": {
            "measurement_basis": f"steady-state-{warmup}s-{warmup+duration}s",
            "tps": tps,
            "e2e_tps": tps,
            "mean_latency_ms": mean_ms,
            "e2e_avg_ms": mean_ms,
            "e2e_p50_ms": p50_ms,
            "e2e_p99_ms": p99_ms,
            "wal_disk_mb_mean": wal_disk_mb,
            "active_scraped": len(node_tps),
        },
        "paper_metrics_summary": {
            "gap": paper_metrics.get("first_to_last_gap") if isinstance(paper_metrics, dict) else None,
            "deferred": {},
            "overhead": {"e2_overhead": e2},
        },
        "log_audit": log_audit,
        "logs_archive": "logs.tar.gz" if tgz_path else None,
    }
    save_json(os.path.join(out_dir, "record.json"), rec)
    hdr = f"{proto} ({commit}) | n={n} | {mode} | rate={rate:,} (offered={offered_rate:,}) | rep={rep}"
    append_summary_log(out_root, hdr, summary_txt)
    refresh_live_tables(out_root)
    print(f"--- VERBATIM SUMMARY ({hdr}) ---\n{summary_txt}\n--- END SUMMARY ---", flush=True)
    return rec


def main():
    p = argparse.ArgumentParser(description="Orca 6-protocol 180s x 3 master benchmark matrix runner")
    p.add_argument("--phase", type=int, nargs="+", default=[1, 2, 3], choices=[1, 2, 3, 4])
    p.add_argument("--protocol", nargs="+", choices=list(LOCKED_COMMITS.keys()))
    p.add_argument("--nodes", type=int, nargs="+", choices=[10, 20])
    p.add_argument("--mode", nargs="+", choices=["A0", "A1", "A3", "A5", "Fork-A3", "Fork-A5"])
    p.add_argument("--rates", type=int, nargs="+", help="Optional subset of rates")
    p.add_argument("--reps", type=int, default=3)
    p.add_argument("--duration", type=int, default=180)
    p.add_argument("--out-root", default=DEFAULT_OUT_ROOT)
    p.add_argument("--no-resume", action="store_true")
    p.add_argument("--no-prune-wall", action="store_true")
    p.add_argument("--auto-stop", action="store_true", help="Run fab stop on Narwhal EC2 instances in finally:")
    p.add_argument("--allow-dirty-commit", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    jobs = build_jobs(args.phase, args.protocol, args.nodes, args.mode, args.rates, args.reps)

    # Count already-completed runs for dry-run visibility
    done_cnt = 0
    for j in jobs:
        for rep in range(1, j["reps"] + 1):
            rp = os.path.join(args.out_root, j["protocol"], f"n{j['nodes']}", j["mode"], f"r{j['rate']}", f"rep{rep}", "record.json")
            if os.path.isfile(rp):
                prev = json.load(open(rp, encoding="utf-8"))
                if prev.get("status") in ("complete", "pruned_wall"):
                    done_cnt += 1

    print(
        f"Planned configs: {len(jobs)} | Total runs (x{args.reps}): {len(jobs) * args.reps} | "
        f"Already done (resumable): {done_cnt} | Remaining: {len(jobs) * args.reps - done_cnt}"
    )

    commits = {}
    for proto in sorted({j["protocol"] for j in jobs}):
        rdir = REPO_DIRS[proto]
        if not os.path.isdir(rdir):
            raise RuntimeError(f"Missing repo directory for {proto}: {rdir}")
        head = git_short_head(rdir)
        expected = LOCKED_COMMITS[proto]
        commits[proto] = head
        status = "OK" if head == expected else f"MISMATCH (expected {expected})"
        print(f"  Commit lock [{proto:10s}]: {head} -> {status}")
        if head != expected and not args.allow_dirty_commit:
            raise RuntimeError(
                f"Commit mismatch for {proto}: got {head}, expected {expected}. Pass --allow-dirty-commit to override."
            )

    if args.dry_run:
        by_phase = defaultdict(int)
        for j in jobs:
            by_phase[j["phase"]] += 1
        print("\nBreakdown by phase (configs):", dict(sorted(by_phase.items())))
        print("\nSample planned configs (first 10 + last 6):")
        sample = jobs[:10] + (jobs[-6:] if len(jobs) > 10 else [])
        for j in sample:
            if j["protocol"] in UNCERTIFIED_PROTOS:
                cmd_str = f"shared-20host {j['protocol']} n={j['nodes']} {j['mode']} r={j['rate']} (30s warmup + {args.duration}s)"
            else:
                cmd, _ = narwhal_cmd(j["protocol"], j["nodes"], j["faults"], j["mode"], j["rate"], args.duration)
                prefix = "BULLSHARK_PURE_FALLBACK=1 " if j["protocol"] == "DAG-Rider" else ""
                cmd_str = prefix + " ".join(cmd)
            print(f"  [P{j['phase']}] {j['protocol']:9s} n={j['nodes']:2d} {j['mode']:7s} r={j['rate']:7,d} x{j['reps']} | {cmd_str}")
        return

    os.makedirs(args.out_root, exist_ok=True)
    wall_curves = {}
    active_symlink_repo = None

    try:
        for job in jobs:
            proto, n, mode, rate = job["protocol"], job["nodes"], job["mode"], job["rate"]
            curve_key = (proto, n, mode)
            commit = commits[proto]

            for rep in range(1, job["reps"] + 1):
                out_dir = os.path.join(args.out_root, proto, f"n{n}", mode, f"r{rate}", f"rep{rep}")
                rec_path = os.path.join(out_dir, "record.json")

                if not args.no_resume and os.path.isfile(rec_path):
                    prev = json.load(open(rec_path, encoding="utf-8"))
                    if prev.get("status") in ("complete", "pruned_wall"):
                        if (prev.get("wall_hit") or is_wall_hit(proto, mode, prev)) and not args.no_prune_wall:
                            wall_curves[curve_key] = min(wall_curves.get(curve_key, rate), rate)
                        print(f"[SKIP] {proto} n={n} {mode} r={rate:,} rep={rep} ({prev.get('status')})", flush=True)
                        continue

                if not args.no_prune_wall and curve_key in wall_curves:
                    wall_rate = wall_curves[curve_key]
                    save_json(
                        rec_path,
                        {
                            "schema": "paper_v4_run",
                            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                            "phase": job["phase"],
                            "protocol": proto,
                            "commit": commit,
                            "nodes": n,
                            "mode": mode,
                            "rate": rate,
                            "rep": rep,
                            "status": "pruned_wall",
                            "pruned_due_to_wall_at_rate": wall_rate,
                        },
                    )
                    print(
                        f"[PRUNED] {proto} n={n} {mode} r={rate:,} rep={rep} (wall hit at r={wall_rate:,})",
                        flush=True,
                    )
                    continue

                if proto in NARWHAL_PROTOS:
                    target_repo = REMOTE_REPO_NAMES[proto]
                    if target_repo != active_symlink_repo:
                        switch_narwhal_symlinks(proto, min_hosts=n)
                        active_symlink_repo = target_repo
                    rec = run_narwhal_rep(job, rep, commit, out_dir, args.out_root, args.duration)
                else:
                    rec = run_uncertified_rep(proto, job, rep, commit, out_dir, args.out_root, args.duration)

                if not args.no_prune_wall and rep == 1 and is_wall_hit(proto, mode, rec):
                    rec["wall_hit"] = True
                    save_json(rec_path, rec)
                    wall_curves[curve_key] = rate
                    print(
                        f"[WALL HIT] {proto} n={n} {mode} r={rate:,} -> pruning rep 2..{job['reps']} and higher rates.",
                        flush=True,
                    )
    finally:
        if args.auto_stop:
            print("\n=== [--auto-stop] Stopping Narwhal EC2 instances via fab stop ===", flush=True)
            subprocess.run(
                ["fab", "stop"],
                cwd=os.path.join(REPO_DIRS["Orca-A"], "benchmark"),
                env=BASE_ENV,
                stdin=subprocess.DEVNULL,
                check=False,
            )

    print(f"\n=== REQUESTED MATRIX FINISHED === Output root: {args.out_root}", flush=True)


if __name__ == "__main__":
    main()
