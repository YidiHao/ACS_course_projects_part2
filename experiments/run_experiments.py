#!/usr/bin/env python3
"""Run every experiment in the report and write raw results to results/.

  E1 main       4 workloads x 7 policies x 3 workload seeds
  E2 phase      phase length sweep: when does migration stop paying off?
  E3 sens       one-at-a-time sensitivity: capacity ratio, remote latency,
                migration stall, migration bandwidth, page size
  E4 threshold  count threshold and payback horizon sweeps (how hot is hot enough?)
  E5 timeline   per-epoch local fraction and migrations on the phased workload
                (its run-level results are the seed-7 phased rows of E1)

Usage:  python3 experiments/run_experiments.py [--only E1,E2] [--procs 48]
"""
import argparse
import csv
import json
import os
import sys
import time
from dataclasses import replace
from multiprocessing import Pool

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from tiersim import (HWConfig, AppConfig, SimConfig, WorkloadConfig,  # noqa: E402
                     generate_trace, make_policy, simulate, POLICY_NAMES)

RESULTS = os.path.join(ROOT, "results")
HW, APP, SIMC = HWConfig(), AppConfig(), SimConfig()
WORKLOADS = ["stable", "phased", "scan", "uniform"]
SEEDS = [7, 8, 9]
SENS_POLICIES = ["static", "count", "hysteresis", "payback", "oracle"]


def task(exp, wl, policy, hw=HW, pkw=None, timeline=False, **tags):
    return dict(exp=exp, wl=wl, policy=policy, hw=hw, pkw=pkw or {},
                timeline=timeline, tags=tags)


def build_tasks(only):
    T = []
    if "E1" in only:
        for kind in WORKLOADS:
            for seed in SEEDS:
                for p in POLICY_NAMES:
                    T.append(task("E1", WorkloadConfig(kind=kind, seed=seed), p,
                                  workload=kind, seed=seed))
    if "E2" in only:
        for L in [50_000, 100_000, 200_000, 500_000, 1_000_000, 2_000_000, 4_000_000]:
            for p in ["static", "count", "recency", "hysteresis", "payback", "oracle"]:
                T.append(task("E2", WorkloadConfig(kind="phased", phase_reqs=L), p,
                              workload="phased", phase_reqs=L))
    if "E3" in only:
        axes = {
            "local_capacity_ratio": [1 / 16, 1 / 8, 1 / 4, 1 / 2],
            "lat_remote_ns": [150.0, 250.0, 400.0, 600.0],
            "mig_stall_ns": [100.0, 250.0, 500.0, 1000.0, 2000.0, 5000.0],
            "mig_bw_GBps": [1.0, 2.0, 4.0, 8.0, 16.0, 32.0],
            "page_size": [4096, 65536, 2 << 20],
        }
        for param, values in axes.items():
            for v in values:
                hw = replace(HW, **{param: v})
                for p in SENS_POLICIES:
                    T.append(task("E3", WorkloadConfig(kind="phased"), p, hw=hw,
                                  workload="phased", param=param, value=v))
        # copy bandwidth and link bandwidth matter only when pages are large
        huge = {"mig_bw_GBps": [1.0, 2.0, 4.0, 8.0, 16.0, 32.0],
                "bw_remote_GBps": [4.0, 8.0, 16.0, 32.0, 64.0]}
        for param, values in huge.items():
            for v in values:
                hw = replace(HW, page_size=2 << 20, **{param: v})
                for p in SENS_POLICIES:
                    T.append(task("E3", WorkloadConfig(kind="phased"), p, hw=hw,
                                  workload="phased", param=param + "@2MiB", value=v))
    if "E4" in only:
        for kind in ["stable", "phased", "uniform"]:
            for th in [1, 2, 4, 8, 16, 32, 64]:
                T.append(task("E4", WorkloadConfig(kind=kind), "count", pkw={"theta": th},
                              workload=kind, knob="count_theta", value=th))
            for H in [1, 2, 4, 8, 16, 32]:
                T.append(task("E4", WorkloadConfig(kind=kind), "payback", pkw={"horizon": H},
                              workload=kind, knob="payback_horizon", value=H))
            T.append(task("E4", WorkloadConfig(kind=kind), "static",
                          workload=kind, knob="static", value=0))
    if "E5" in only:
        for p in ["static", "count", "recency", "hysteresis", "payback", "oracle"]:
            T.append(task("E5", WorkloadConfig(kind="phased"), p, timeline=True,
                          workload="phased"))
    return T


def run_one(t):
    tr = generate_trace(t["wl"], APP.acc_per_req)
    r = simulate(tr, t["wl"].footprint_bytes, make_policy(t["policy"], **t["pkw"]),
                 t["hw"], APP, SIMC, timeline=t["timeline"])
    r["exp"] = t["exp"]
    r.update(t["tags"])
    r.update({f"pol_{k}": v for k, v in make_policy(t["policy"], **t["pkw"]).params().items()})
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="E1,E2,E3,E4,E5")
    ap.add_argument("--procs", type=int, default=min(48, os.cpu_count() or 1))
    args = ap.parse_args()
    only = set(args.only.split(","))
    tasks = build_tasks(only)
    os.makedirs(RESULTS, exist_ok=True)
    print(f"{len(tasks)} runs on {args.procs} processes", flush=True)
    t0 = time.time()
    with Pool(args.procs) as pool:
        rows = pool.map(run_one, tasks, chunksize=1)
    print(f"done in {time.time() - t0:.0f} s", flush=True)

    for exp in sorted(only):
        sub = [r for r in rows if r["exp"] == exp]
        if not sub:
            continue
        if exp == "E5":
            with open(os.path.join(RESULTS, "E5_timeline.json"), "w") as f:
                json.dump({r["policy"]: r["timeline"] for r in sub}, f)
            print("wrote results/E5_timeline.json")
            continue
        keys = []
        for r in sub:
            keys += [k for k in r if k not in keys]
        with open(os.path.join(RESULTS, f"{exp}.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(sub)
        print(f"wrote results/{exp}.csv ({len(sub)} rows)")

    with open(os.path.join(RESULTS, "config_defaults.json"), "w") as f:
        json.dump({"hw": HW.as_dict(), "app": APP.as_dict(), "sim": SIMC.as_dict(),
                   "workload": WorkloadConfig().as_dict(),
                   "policies": {p: make_policy(p).params() for p in POLICY_NAMES}}, f, indent=2)


if __name__ == "__main__":
    main()
