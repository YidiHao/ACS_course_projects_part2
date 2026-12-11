"""Epoch-based simulation of a two-tier memory with page migration.

Timing model (one epoch = SimConfig.epoch_reqs requests)
  * n_threads closed-loop threads each run one request at a time. A request is
    cpu_ns_per_req of compute plus acc_per_req dependent line accesses.
  * An access costs the loaded latency of the tier that holds its page:
        L = L0 * (1 + kappa * rho / (1 - rho)),  rho = tier bytes / (BW * T)
    Tier bytes are demand lines plus migration copy bytes in that epoch.
  * Migrations go through a FIFO copy engine of mig_bw_GBps. A page keeps its
    old tier until its copy finishes; tiers flip at the end of the epoch in
    which the copy completes. Each completed page migration stalls all threads
    for mig_stall_ns (TLB shootdown and page-table update).
  * Epoch time T = max(T_latency, T_bandwidth), where
        T_latency   = (sum of request latencies) / n_threads + stalls
        T_bandwidth = tier bytes / (rho_max * BW)   for each tier
    T and the copy progress depend on each other, so they are solved by a
    damped fixed-point iteration.
  * Request latency = compute + its access latencies (scaled up uniformly if
    the epoch is bandwidth-bound) + mig_stall_ns for each stall it overlaps.
    Stalls hit n_threads randomly chosen requests each, one per thread.
    By construction sum(request latency) = n_threads * T, i.e. Little's law.

Policies act once per epoch on exact per-page access counts.
"""
import math
from types import SimpleNamespace

import numpy as np

from .config import HWConfig, AppConfig, SimConfig

PINGPONG_EPOCHS = 4


def break_even_accesses(hw, app):
    """Accesses a page must receive while local to repay one migration:
    the stall costs n_threads*mig_stall_ns thread-ns, and each local access
    saves (L_remote - L_local) thread-ns at idle latencies."""
    return app.n_threads * hw.mig_stall_ns / (hw.lat_remote_ns - hw.lat_local_ns)


class _Queue:
    """FIFO of migration items: (promote page, demote page or -1, bytes)."""

    def __init__(self):
        self.prom = np.zeros(0, np.int64)
        self.dem = np.zeros(0, np.int64)
        self.nbytes = np.zeros(0, np.float64)
        self.head_progress = 0.0

    def __len__(self):
        return len(self.prom)

    def backlog(self):
        return float(self.nbytes.sum() - self.head_progress)

    def remaining_cumsum(self):
        rem = self.nbytes.copy()
        if len(rem):
            rem[0] -= self.head_progress
        return np.cumsum(rem)

    def push(self, prom, dem, nbytes):
        self.prom = np.concatenate([self.prom, prom])
        self.dem = np.concatenate([self.dem, dem])
        self.nbytes = np.concatenate([self.nbytes, nbytes])

    def advance(self, copied, k):
        """Copy `copied` bytes; the first k items complete. Returns them."""
        cs = self.remaining_cumsum()
        done = (self.prom[:k], self.dem[:k], self.nbytes[:k])
        if k > 0:
            new_progress = copied - cs[k - 1]
        else:
            new_progress = self.head_progress + copied
        self.prom, self.dem, self.nbytes = self.prom[k:], self.dem[k:], self.nbytes[k:]
        self.head_progress = max(new_progress, 0.0) if len(self.prom) else 0.0
        return done


def _solve_epoch(n_req, n_local, n_remote, q_cs, q_migcum, backlog, hw, app):
    line = hw.line_size
    bwL, bwR, bwM = hw.bw_local_GBps, hw.bw_remote_GBps, hw.mig_bw_GBps
    base = n_req * app.cpu_ns_per_req
    nth = app.n_threads

    def evaluate(T):
        copied = min(backlog, bwM * T)
        k = int(np.searchsorted(q_cs, copied * (1 + 1e-12), side="right")) if len(q_cs) else 0
        n_mig = int(q_migcum[k - 1]) if k else 0
        bytes_R = n_remote * line + copied
        bytes_L = n_local * line + copied
        rho_R = min(bytes_R / (bwR * T), hw.rho_max)
        rho_L = min(bytes_L / (bwL * T), hw.rho_max)
        LR = hw.lat_remote_ns * (1 + hw.queue_kappa * rho_R / (1 - rho_R))
        LL = hw.lat_local_ns * (1 + hw.queue_kappa * rho_L / (1 - rho_L))
        mem = n_local * LL + n_remote * LR
        T_lat = (base + mem) / nth + n_mig * hw.mig_stall_ns
        T_bw = max(bytes_R / (hw.rho_max * bwR), bytes_L / (hw.rho_max * bwL))
        info = dict(copied=copied, k=k, n_mig=n_mig, LL=LL, LR=LR, rho_L=rho_L,
                    rho_R=rho_R, mem=mem, T_lat=T_lat, T_bw=T_bw,
                    bytes_R=bytes_R, bytes_L=bytes_L)
        return max(T_lat, T_bw), info

    T = (base + n_local * hw.lat_local_ns + n_remote * hw.lat_remote_ns) / nth
    for _ in range(100):
        T_new, _ = evaluate(T)
        if abs(T_new - T) <= 1e-9 * T:
            break
        T = 0.5 * (T + T_new)
    T_final, info = evaluate(T)
    return T_final, info


def simulate(trace, footprint_bytes, policy, hw=HWConfig(), app=AppConfig(),
             simc=SimConfig(), timeline=False):
    assert trace.shape[1] == app.acc_per_req
    lines_per_page = hw.page_size // hw.line_size
    shift = int(round(math.log2(lines_per_page)))
    assert (1 << shift) == lines_per_page
    pages = trace >> shift
    n_req_total, A = pages.shape
    P = footprint_bytes // hw.page_size
    cap = int(round(hw.local_capacity_ratio * P))
    flat = pages.reshape(-1)
    E = simc.epoch_reqs
    n_epochs = math.ceil(n_req_total / E)
    rng = np.random.default_rng(simc.seed)

    is_local = policy.initial_placement(flat, P, cap, E * A).copy()
    assert is_local.sum() <= cap
    pending = np.zeros(P, dtype=bool)
    last_access = np.full(P, -1, dtype=np.int64)
    q = _Queue()
    promo_hits = np.full(P, -1.0)            # accesses since promotion, -1 if not promoted
    last_demote = np.full(P, -10**9, dtype=np.int64)
    residencies = []                         # accesses received per promoted residency
    pingpong = 0                             # promotions within PINGPONG_EPOCHS of a demotion
    max_backlog_bytes = hw.mig_bw_GBps * hw.max_backlog_ns

    # running totals
    tot = dict(T=0.0, n_local=0, n_remote=0, copied=0.0, completed_bytes=0.0,
               promotions=0, demotions=0, stalls=0, enqueued=0, rejected=0,
               free_moves=0, bw_bound_epochs=0, demand_remote_bytes=0.0,
               max_local=int(is_local.sum()), max_rho_R=0.0, mem_lat=0.0)
    req_lat_parts = []
    tl = {k: [] for k in ("local_frac", "migrations", "epoch_us")}

    for e in range(n_epochs):
        acc = flat[e * E * A:(e + 1) * E * A]
        n_req = len(acc) // A
        loc = is_local[acc]
        n_local = int(loc.sum())
        n_remote = len(acc) - n_local

        # ---- timing ----
        q_cs = q.remaining_cumsum()
        q_migcum = np.cumsum(np.where(q.dem >= 0, 2, 1)) if len(q) else np.zeros(0)
        T, info = _solve_epoch(n_req, n_local, n_remote, q_cs, q_migcum, q.backlog(), hw, app)
        n_mig = info["n_mig"]

        # ---- request latencies (Little's law holds by construction) ----
        acc_lat = np.where(loc, info["LL"], info["LR"]).reshape(n_req, A).sum(axis=1)
        mem_sum = acc_lat.sum()
        hits = n_mig * app.n_threads
        need_mem = T * app.n_threads - n_req * app.cpu_ns_per_req - hits * hw.mig_stall_ns
        scale = need_mem / mem_sum if mem_sum > 0 else 1.0
        req_lat = app.cpu_ns_per_req + acc_lat * max(scale, 1.0)
        if hits:
            np.add.at(req_lat, rng.integers(0, n_req, size=hits), hw.mig_stall_ns)
        req_lat_parts.append(req_lat)
        if info["T_bw"] > info["T_lat"]:
            tot["bw_bound_epochs"] += 1

        # ---- accesses credited to promoted residencies (placement during this epoch) ----
        cnt = np.bincount(acc, minlength=P)
        live = promo_hits >= 0
        promo_hits[live] += cnt[live]

        # ---- copy progress and completions (tiers flip at epoch end) ----
        done_p, done_d, done_b = q.advance(info["copied"], info["k"])
        is_local[done_p] = True
        dd = done_d[done_d >= 0]
        is_local[dd] = False
        pending[done_p] = False
        pending[dd] = False
        ended = dd[promo_hits[dd] >= 0]
        residencies.extend(promo_hits[ended].tolist())
        promo_hits[dd] = -1.0
        last_demote[dd] = e
        pingpong += int((e - last_demote[done_p] <= PINGPONG_EPOCHS).sum())
        promo_hits[done_p] = 0.0
        tot["promotions"] += len(done_p)
        tot["demotions"] += len(dd)
        tot["completed_bytes"] += float(done_b.sum())
        tot["copied"] += info["copied"]
        tot["stalls"] += n_mig
        tot["T"] += T
        tot["n_local"] += n_local
        tot["n_remote"] += n_remote
        tot["demand_remote_bytes"] += n_remote * hw.line_size
        tot["mem_lat"] += n_local * info["LL"] + n_remote * info["LR"]
        tot["max_rho_R"] = max(tot["max_rho_R"], info["rho_R"])

        # ---- access statistics for the policy ----
        rev = acc[::-1]
        u, ridx = np.unique(rev, return_index=True)
        last_access[u] = e * E * A + len(acc) - 1 - ridx

        pending_singles = int(pending[q.prom[q.dem < 0]].sum()) if len(q) else 0
        ctx = SimpleNamespace(
            epoch=e, is_local=is_local, pending=pending, cnt=cnt,
            last_access=last_access, cap=cap, hw=hw, app=app,
            free_slots=max(cap - int(is_local.sum()) - pending_singles, 0),
            T_prev=T, LL_prev=info["LL"], LR_prev=info["LR"],
            demand_remote_bytes_prev=n_remote * hw.line_size,
            backlog_bytes=q.backlog(), next_cnt=None)
        policy.observe(ctx)

        if e + 1 < n_epochs and policy.free_migration:
            nxt = flat[(e + 1) * E * A:(e + 2) * E * A]
            ctx.next_cnt = np.bincount(nxt, minlength=P).astype(float)
            target = policy.target(ctx)
            tot["free_moves"] += int((target & ~is_local).sum() + (~target & is_local).sum())
            is_local[:] = target
        elif e + 1 < n_epochs and policy.migrates:
            prom, dem = policy.decide(ctx)
            if len(prom):
                # defensive filtering: right tiers, not already queued, no duplicates
                ok = (~is_local[prom]) & (~pending[prom])
                has_d = dem >= 0
                ok &= ~has_d | (is_local[np.where(has_d, dem, 0)] & ~pending[np.where(has_d, dem, 0)])
                prom, dem = prom[ok], dem[ok]
                _, first = np.unique(prom, return_index=True)
                keep = np.zeros(len(prom), bool)
                keep[first] = True
                prom, dem = prom[keep], dem[keep]
                # singles need free frames
                single = dem < 0
                allowed_single = np.cumsum(single) <= ctx.free_slots
                ok = ~single | allowed_single
                prom, dem = prom[ok], dem[ok]
                # bounded queue
                nbytes = np.where(dem >= 0, 2.0, 1.0) * hw.page_size
                room = max_backlog_bytes - q.backlog()
                accept = np.cumsum(nbytes) <= room
                if len(accept) and not accept[0] and len(q) == 0:
                    accept[0] = True     # an idle engine always takes one item (large pages)
                tot["rejected"] += int((~accept).sum())
                prom, dem, nbytes = prom[accept], dem[accept], nbytes[accept]
                if len(prom):
                    q.push(prom, dem, nbytes)
                    pending[prom] = True
                    pending[dem[dem >= 0]] = True
                    tot["enqueued"] += len(prom)

        n_loc_now = int(is_local.sum())
        pend_single_now = int(pending[q.prom[q.dem < 0]].sum()) if len(q) else 0
        assert n_loc_now + pend_single_now <= cap, "capacity violated"
        tot["max_local"] = max(tot["max_local"], n_loc_now)

        if timeline:
            tl["local_frac"].append(n_local / len(acc))
            tl["migrations"].append(n_mig)
            tl["epoch_us"].append(T / 1e3)

    residencies.extend(promo_hits[promo_hits >= 0].tolist())   # censored at run end
    resid = np.asarray(residencies)
    n_star = break_even_accesses(hw, app)
    req_lat = np.concatenate(req_lat_parts)
    n_acc = tot["n_local"] + tot["n_remote"]
    p50, p95, p99 = np.percentile(req_lat, [50, 95, 99])
    mig_bytes = tot["copied"]
    res = {
        "policy": policy.name,
        "exec_time_ms": tot["T"] / 1e6,
        "throughput_Mreq_s": n_req_total / tot["T"] * 1e3,
        "local_frac": tot["n_local"] / n_acc,
        "mean_access_ns": tot["mem_lat"] / n_acc,
        "req_mean_ns": float(req_lat.mean()),
        "req_p50_ns": float(p50),
        "req_p95_ns": float(p95),
        "req_p99_ns": float(p99),
        "promotions": tot["promotions"],
        "demotions": tot["demotions"],
        "migrations": tot["promotions"] + tot["demotions"],
        "free_moves": tot["free_moves"],
        "mig_traffic_GB": mig_bytes / 1e9,
        "mig_share_of_cxl_bytes": (mig_bytes / (mig_bytes + tot["demand_remote_bytes"])
                                   if mig_bytes + tot["demand_remote_bytes"] > 0 else 0.0),
        "stall_time_ms": tot["stalls"] * hw.mig_stall_ns / 1e6,
        "pingpong_promotions": pingpong,
        "break_even_accesses": n_star,
        "residency_hits_p50": float(np.median(resid)) if len(resid) else float("nan"),
        "frac_promotions_repaid": float((resid >= 2 * n_star).mean()) if len(resid) else float("nan"),
        "enqueued": tot["enqueued"],
        "rejected": tot["rejected"],
        "backlog_end_pages": q.backlog() / hw.page_size,
        "max_rho_remote": tot["max_rho_R"],
        "bw_bound_epochs": tot["bw_bound_epochs"],
        "epochs": n_epochs,
        # bookkeeping for the correctness checks
        "chk_accesses": int(flat.size),
        "chk_local_plus_remote": int(n_acc),
        "chk_max_local": tot["max_local"],
        "chk_cap": cap,
        "chk_copied_bytes": tot["copied"],
        "chk_completed_bytes": tot["completed_bytes"],
        "chk_head_progress": q.head_progress,
        "chk_littles_law": (n_req_total / tot["T"]) * float(req_lat.mean()) / app.n_threads,
    }
    if timeline:
        res["timeline"] = {k: np.asarray(v).tolist() for k, v in tl.items()}
    return res
