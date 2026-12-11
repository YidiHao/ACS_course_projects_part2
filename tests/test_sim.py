"""Correctness checks for tiersim. Run:  python3 -m unittest discover -s tests -v"""
import os
import sys
import unittest
from dataclasses import replace

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tiersim import (HWConfig, AppConfig, SimConfig, WorkloadConfig,  # noqa: E402
                     generate_trace, make_policy, simulate, POLICY_NAMES)

SMALL = dict(footprint_bytes=32 << 20, n_requests=300_000, phase_reqs=60_000)
SIMC = SimConfig(epoch_reqs=10_000)


def run(kind, policy, hw=HWConfig(), app=AppConfig(), simc=SIMC, **pkw):
    cfg = WorkloadConfig(kind=kind, **SMALL)
    tr = generate_trace(cfg, app.acc_per_req)
    return simulate(tr, cfg.footprint_bytes, make_policy(policy, **pkw), hw, app, simc)


class Conservation(unittest.TestCase):
    def test_accesses_capacity_bytes(self):
        for kind in ("stable", "phased", "scan", "uniform"):
            for pol in POLICY_NAMES:
                with self.subTest(kind=kind, policy=pol):
                    r = run(kind, pol)
                    # every access is served by exactly one tier
                    self.assertEqual(r["chk_local_plus_remote"], r["chk_accesses"])
                    # local tier never exceeds its capacity
                    self.assertLessEqual(r["chk_max_local"], r["chk_cap"])
                    # bytes copied = bytes of completed migrations + partial head
                    self.assertAlmostEqual(r["chk_copied_bytes"],
                                           r["chk_completed_bytes"] + r["chk_head_progress"],
                                           delta=1e-6 * max(1.0, r["chk_copied_bytes"]))
                    # completed bytes = pages moved * page size
                    self.assertAlmostEqual(r["chk_completed_bytes"],
                                           r["migrations"] * HWConfig().page_size, delta=1e-6)
                    # migrations come in balanced pairs or fill free frames
                    self.assertGreaterEqual(r["promotions"], r["demotions"])


class Timing(unittest.TestCase):
    def test_littles_law(self):
        """Closed system: throughput * mean request latency = n_threads."""
        slow_link = HWConfig(bw_remote_GBps=0.5)   # forces bandwidth-bound epochs
        for hw in (HWConfig(), slow_link):
            for pol in ("static", "count", "recency", "payback"):
                with self.subTest(bw=hw.bw_remote_GBps, policy=pol):
                    r = run("phased", pol, hw=hw)
                    self.assertAlmostEqual(r["chk_littles_law"], 1.0, places=9)
        self.assertGreater(run("phased", "static", hw=slow_link)["bw_bound_epochs"], 0)

    def test_closed_form_static_uniform(self):
        """No contention, no migration: mean latency = f*L_local + (1-f)*L_remote."""
        hw = HWConfig(queue_kappa=0.0)
        app = AppConfig()
        r = run("uniform", "static", hw=hw, app=app)
        f = r["local_frac"]
        self.assertAlmostEqual(r["mean_access_ns"],
                               f * hw.lat_local_ns + (1 - f) * hw.lat_remote_ns, places=6)
        self.assertAlmostEqual(f, hw.local_capacity_ratio, delta=0.01)
        n_req = SMALL["n_requests"]
        expect_ms = (n_req * app.cpu_ns_per_req
                     + r["chk_accesses"] * r["mean_access_ns"]) / app.n_threads / 1e6
        self.assertAlmostEqual(r["exec_time_ms"], expect_ms, places=9)

    def test_bandwidth_never_exceeded(self):
        hw = HWConfig(bw_remote_GBps=0.5)
        r = run("phased", "count", hw=hw)
        remote_bytes = (1 - r["local_frac"]) * r["chk_accesses"] * hw.line_size + r["chk_copied_bytes"]
        achieved = remote_bytes / (r["exec_time_ms"] * 1e6)        # bytes/ns == GB/s
        self.assertLessEqual(achieved, hw.rho_max * hw.bw_remote_GBps * (1 + 1e-9))


class HandCalculation(unittest.TestCase):
    """Tiny traces whose execution time can be computed by hand."""
    hw = HWConfig(queue_kappa=0.0, local_capacity_ratio=0.25)
    app = AppConfig(n_threads=1, cpu_ns_per_req=50.0, acc_per_req=4)
    footprint = 4 * 4096                                    # 4 pages, 1 local frame

    def trace(self, pages_per_req):
        return np.array([[p * 64] * 4 for p in pages_per_req], dtype=np.int64)

    def test_static(self):
        # page 0 is touched first -> local; page 1 stays remote
        tr = self.trace([0, 1, 1])
        r = simulate(tr, self.footprint, make_policy("static"), self.hw, self.app,
                     SimConfig(epoch_reqs=3))
        self.assertAlmostEqual(r["exec_time_ms"] * 1e6, (50 + 400) + 2 * (50 + 1000), places=6)

    def test_one_swap(self):
        # epoch 0: page 1 (remote, 8 accesses) beats page 0 (local, 4) -> one swap queued
        # epoch 1: copy runs, page 1 still remote; 2 pages migrate -> 2 stalls
        # epoch 2: page 1 is local
        tr = self.trace([0, 1, 1] + [1, 1, 1] + [1, 1, 1])
        r = simulate(tr, self.footprint, make_policy("count", theta=1), self.hw, self.app,
                     SimConfig(epoch_reqs=3))
        stall = self.hw.mig_stall_ns
        expect = (450 + 1050 + 1050) + (3 * 1050 + 2 * stall) + 3 * 450
        self.assertAlmostEqual(r["exec_time_ms"] * 1e6, expect, places=6)
        self.assertEqual((r["promotions"], r["demotions"]), (1, 1))


class PolicyBounds(unittest.TestCase):
    def test_oracles_bound_the_others(self):
        for kind in ("stable", "phased"):
            res = {p: run(kind, p) for p in POLICY_NAMES}
            for p in POLICY_NAMES:
                with self.subTest(kind=kind, policy=p):
                    self.assertGreaterEqual(res["oracle"]["local_frac"] + 1e-12,
                                            res[p]["local_frac"])
            self.assertGreaterEqual(res["static-oracle"]["local_frac"],
                                    res["static"]["local_frac"])

    def test_payback_respects_cost(self):
        expensive = HWConfig(mig_stall_ns=1e9)
        self.assertEqual(run("phased", "payback", hw=expensive)["migrations"], 0)
        free = HWConfig(mig_stall_ns=0.0)
        self.assertGreater(run("phased", "payback", hw=free)["local_frac"],
                           run("phased", "static", hw=free)["local_frac"])

    def test_deterministic(self):
        a, b = run("scan", "hysteresis"), run("scan", "hysteresis")
        self.assertEqual(a["exec_time_ms"], b["exec_time_ms"])
        self.assertEqual(a["req_p99_ns"], b["req_p99_ns"])


if __name__ == "__main__":
    unittest.main()
