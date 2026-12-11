"""Supplementary checks cited in REPORT.md (Sections 3.4, 4.1 and 6).

These are not part of experiments E1 to E5. They answer four questions about
the traces and the timing model:

  1. First-touch fill. How early does the local tier fill under first-touch
     placement, and (scan trace) how many of the first-touch local pages were
     placed by scan requests rather than by hot objects?
  2. Per-epoch counts. How many pages does one epoch touch, how many reach
     count's threshold, and how many of those reach it again next epoch?
     (Separates real heat from per-epoch noise.)
  3. Scan effect on count. How many extra accesses per page per epoch does the
     scan add, and how many pages does it push over count's threshold?
  4. Flip delay. The simulator flips a page's tier at the END of the epoch in
     which its copy completes, so for the rest of that epoch its accesses are
     still charged the old tier's latency. This estimates how much benefit that
     withholds, by recording each completed migration and assuming accesses are
     spread evenly over the epoch (true for these traces, whose requests are
     independent draws within a phase). It is a first-order estimate: it does
     not re-run the simulation with earlier flips, so it ignores knock-on
     effects on later decisions and loaded latencies.

Writes results/extra_checks.md.
Usage:  python3 experiments/extra_checks.py [--procs 48]
"""
import argparse
import os
import sys
from multiprocessing import Pool

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
RESULTS = os.path.join(ROOT, "results")

import tiersim.sim as S                                        # noqa: E402
from tiersim import (HWConfig, AppConfig, SimConfig, WorkloadConfig,  # noqa: E402
                     generate_trace, make_policy, simulate)

HW, APP, SIMC = HWConfig(), AppConfig(), SimConfig()
PHASES = [50_000, 100_000, 200_000, 500_000, 1_000_000, 2_000_000, 4_000_000]
POLICIES = ["count", "hysteresis", "payback"]
COUNT_THETA = 8

# ---- record every completed migration (one advance() call per epoch) --------
_REC = []
_orig_advance = S._Queue.advance


def _recording_advance(self, copied, k):
    nbytes = self.nbytes[:k].copy()
    head = self.head_progress
    done = _orig_advance(self, copied, k)
    _REC.append((done[0].copy(), done[1].copy(), nbytes, head))
    return done


S._Queue.advance = _recording_advance


def _pages(trace, hw=HW):
    shift = int(np.log2(hw.page_size // hw.line_size))
    return trace >> shift


def flip_delay(args):
    phase_reqs, policy = args
    wc = WorkloadConfig(kind="phased", phase_reqs=phase_reqs)
    trace = generate_trace(wc, APP.acc_per_req)
    _REC.clear()
    r = simulate(trace, wc.footprint_bytes, make_policy(policy), HW, APP, SIMC,
                 timeline=(policy != "static"))
    out = dict(phase_reqs=phase_reqs, policy=policy, exec_time_ms=r["exec_time_ms"])
    if policy == "static":
        return out
    flat = _pages(trace).ravel()
    P = wc.footprint_bytes // HW.page_size
    EA = SIMC.epoch_reqs * APP.acc_per_req
    T_ns = np.array(r["timeline"]["epoch_us"]) * 1e3
    up = pro = 0.0
    for e, (prom, dem, nbytes, head) in enumerate(_REC):
        if len(prom) == 0:
            continue
        cnt = np.bincount(flat[e * EA:(e + 1) * EA], minlength=P)
        # net accesses that would have changed tier: promoted page gains, demoted page loses
        net = cnt[prom] - np.where(dem >= 0, cnt[np.maximum(dem, 0)], 0)
        t_done = (np.cumsum(nbytes) - head) / HW.mig_bw_GBps      # bytes / (B/ns) = ns
        frac_after = np.clip(1.0 - t_done / T_ns[e], 0.0, 1.0)
        up += net.sum()
        pro += (frac_after * net).sum()
    dL = HW.lat_remote_ns - HW.lat_local_ns
    to_ms = lambda acc: acc * dL / APP.n_threads / 1e6          # thread-ns -> wall ms
    out.update(withheld_ms=to_ms(pro), withheld_upper_ms=to_ms(up))
    return out


def first_touch_and_scan():
    cap = int(round(HW.local_capacity_ratio * (256 << 20) // HW.page_size))
    EA = SIMC.epoch_reqs * APP.acc_per_req
    rows, scan = [], None
    for kind in ("stable", "phased", "scan", "uniform"):
        wc = WorkloadConfig(kind=kind)
        pages = _pages(generate_trace(wc, APP.acc_per_req))
        flat = pages.ravel()
        P = wc.footprint_bytes // HW.page_size
        uniq, first = np.unique(flat, return_index=True)
        order = np.argsort(first, kind="stable")
        local_pages, when = uniq[order][:cap], first[order][:cap]
        cnt = np.bincount(flat, minlength=P)
        row = dict(kind=kind, fill_request=int(when[-1] // APP.acc_per_req),
                   first_touch_share=cnt[local_pages].sum() / cnt.sum(),
                   best_share=np.sort(cnt)[::-1][:cap].sum() / cnt.sum())
        if kind == "scan":
            # scan requests touch 4 consecutive 4 KiB pages (wrap-around requests
            # and rare object requests with that shape are misclassified)
            is_scan = (np.diff(pages, axis=1) == 1).all(axis=1)
            row["placed_by_scan"] = is_scan[when // APP.acc_per_req].mean()
            n_ep = len(pages) // SIMC.epoch_reqs
            per_page, over_all, over_obj = [], [], []
            for e in range(n_ep):
                sl = slice(e * SIMC.epoch_reqs, (e + 1) * SIMC.epoch_reqs)
                c_all = np.bincount(pages[sl].ravel(), minlength=P)
                c_obj = np.bincount(pages[sl][~is_scan[sl]].ravel(), minlength=P)
                per_page.append((c_all - c_obj).mean())
                over_all.append((c_all >= COUNT_THETA).sum())
                over_obj.append((c_obj >= COUNT_THETA).sum())
            scan = dict(scan_share=is_scan.mean(), scan_per_page=np.mean(per_page),
                        over_obj=np.mean(over_obj), over_all=np.mean(over_all))
        rows.append(row)
    return rows, scan, cap


def per_epoch_counts():
    rows = []
    for kind in ("stable", "phased", "scan", "uniform"):
        wc = WorkloadConfig(kind=kind)
        pages = _pages(generate_trace(wc, APP.acc_per_req))
        P = wc.footprint_bytes // HW.page_size
        E = SIMC.epoch_reqs
        cnts = [np.bincount(pages[e * E:(e + 1) * E].ravel(), minlength=P)
                for e in range(len(pages) // E)]
        touched = np.mean([(c > 0).sum() for c in cnts])
        over = np.mean([(c >= COUNT_THETA).sum() for c in cnts])
        low = np.mean([((c > 0) & (c < COUNT_THETA)).sum() / (c > 0).sum() for c in cnts])
        again = np.mean([(b[a >= COUNT_THETA] >= COUNT_THETA).mean()
                         for a, b in zip(cnts[:-1], cnts[1:])])
        rows.append(dict(kind=kind, touched=touched, low=low, over=over, again=again))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--procs", type=int, default=min(48, os.cpu_count() or 1))
    args = ap.parse_args()
    tasks = [(L, p) for L in PHASES for p in ["static"] + POLICIES]
    with Pool(min(args.procs, len(tasks))) as pool:
        res = pool.map(flip_delay, tasks)
    base = {r["phase_reqs"]: r["exec_time_ms"] for r in res if r["policy"] == "static"}
    fd = [r for r in res if r["policy"] != "static"]
    for r in fd:
        b = base[r["phase_reqs"]]
        r["exec_vs_static"] = r["exec_time_ms"] / b
        r["withheld_share"] = r["withheld_ms"] / r["exec_time_ms"]
        r["est_flip_on_completion_vs_static"] = (r["exec_time_ms"] - r["withheld_ms"]) / b

    ft, scan, cap = first_touch_and_scan()
    L = ["# Supplementary checks (generated by experiments/extra_checks.py)", ""]
    L += ["## First-touch placement (seed 7, 4 KiB pages)", "",
          f"The local tier holds {cap:,} pages. Share = share of all accesses in the run.", "",
          "| Workload | Local tier full after request | Share to first-touch local pages | Share to best 25% of pages | First-touch local pages placed by scan requests |",
          "|---|---|---|---|---|"]
    for r in ft:
        ps = f"{r['placed_by_scan']:.0%}" if "placed_by_scan" in r else "-"
        L.append(f"| {r['kind']} | {r['fill_request']:,} | {r['first_touch_share']:.0%} | {r['best_share']:.0%} | {ps} |")
    L += ["", "## Per-epoch access counts (seed 7, 4 KiB pages, averaged over epochs)", "",
          f"| Workload | Pages touched per epoch | Touched pages with < {COUNT_THETA} accesses | Pages with >= {COUNT_THETA} accesses | Of those, >= {COUNT_THETA} again next epoch |",
          "|---|---|---|---|---|"]
    for r in per_epoch_counts():
        L.append(f"| {r['kind']} | {r['touched']:,.0f} | {r['low']:.0%} | {r['over']:,.0f} | {r['again']:.0%} |")
    L += ["", "## Scan trace: effect on count's threshold (averaged over epochs)", "",
          f"- Requests identified as scan requests: {scan['scan_share']:.1%}",
          f"- Scan accesses per page per epoch: {scan['scan_per_page']:.2f}",
          f"- Pages with >= {COUNT_THETA} accesses per epoch, object requests only: {scan['over_obj']:,.0f}",
          f"- Pages with >= {COUNT_THETA} accesses per epoch, all requests: {scan['over_all']:,.0f}",
          "", "## Flip delay (phased trace, seed 7)", "",
          "Withheld = estimated benefit lost because tiers flip at the end of the epoch in which a copy completes, as a share of run time. "
          "Upper bound assumes every copy completes at the start of its epoch.", "",
          "| Requests per phase | Policy | Reported vs static | Withheld (share of run) | Upper bound (ms) | Estimate with flip on completion |",
          "|---|---|---|---|---|---|"]
    for r in fd:
        L.append(f"| {r['phase_reqs']:,} | {r['policy']} | {r['exec_vs_static']:.3f} | {r['withheld_share']:.1%} | "
                 f"{r['withheld_upper_ms']:.2f} | {r['est_flip_on_completion_vs_static']:.3f} |")
    os.makedirs(RESULTS, exist_ok=True)
    with open(os.path.join(RESULTS, "extra_checks.md"), "w") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
