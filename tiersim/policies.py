"""Placement and migration policies.

Every policy sees the same per-epoch context (`ctx`, built in sim.simulate) and returns
migration requests as two aligned arrays (prom, dem): prom[i] is a remote page
to promote; dem[i] is the local page demoted to make room for it, or -1 when
prom[i] goes into a free local frame. Requests are listed best-first; the
simulator may drop the tail when the migration queue is full.

  static         first-touch placement, never migrates (baseline)
  static-oracle  places the pages with the most accesses over the whole run,
                 never migrates (best possible static placement; uses the future)
  count          promote remote pages with >= theta accesses in the last epoch;
                 demote the local pages with the fewest accesses
  recency        promote every remote page touched in the last epoch; demote the
                 least recently used local pages (LRU across tiers)
  hysteresis     decayed access counts with two thresholds: promote at heat >=
                 theta_hi, demote only pages that cooled to heat <= theta_lo
  payback        (proposed) migrate only if the expected latency savings over a
                 short horizon repay the migration stall, and cap migrations per
                 epoch by a stall budget and by spare copy/link bandwidth
  oracle         knows the next epoch's accesses and migrates for free
                 (upper bound for any epoch-based policy)
"""
import numpy as np

EMPTY = np.zeros(0, dtype=np.int64)


def first_touch(flat_pages, n_pages, cap):
    uniq, first_idx = np.unique(flat_pages, return_index=True)
    order = uniq[np.argsort(first_idx, kind="stable")]
    local = np.zeros(n_pages, dtype=bool)
    local[order[:cap]] = True
    return local


def top_by(score, cap):
    local = np.zeros(len(score), dtype=bool)
    if cap > 0:
        idx = np.argpartition(-score, cap - 1)[:cap]
        local[idx] = True
    return local


def _sorted(idx, key, descending):
    o = np.argsort(-key[idx] if descending else key[idx], kind="stable")
    return idx[o]


def _pair_prefix(cand, vict, ok_fn, limit):
    """Pair best candidates with worst victims while ok_fn holds (a prefix)."""
    m = min(len(cand), len(vict), max(int(limit), 0))
    if m == 0:
        return EMPTY, EMPTY
    ok = ok_fn(cand[:m], vict[:m])
    if not ok.all():
        m = int(np.argmin(ok))
    return cand[:m], vict[:m]


def _assemble(singles, pc, pv):
    prom = np.concatenate([singles, pc]).astype(np.int64)
    dem = np.concatenate([np.full(len(singles), -1, np.int64), pv]).astype(np.int64)
    return prom, dem


class Policy:
    name = "base"
    migrates = True
    free_migration = False

    def initial_placement(self, flat_pages, n_pages, cap, epoch_accesses):
        return first_touch(flat_pages, n_pages, cap)

    def observe(self, ctx):
        pass

    def decide(self, ctx):
        return EMPTY, EMPTY

    def params(self):
        return {}


class Static(Policy):
    name = "static"
    migrates = False


class StaticOracle(Policy):
    name = "static-oracle"
    migrates = False

    def initial_placement(self, flat_pages, n_pages, cap, epoch_accesses):
        return top_by(np.bincount(flat_pages, minlength=n_pages).astype(float), cap)


class Count(Policy):
    name = "count"

    def __init__(self, theta=8):
        self.theta = theta

    def params(self):
        return {"theta": self.theta}

    def decide(self, c):
        cnt = c.cnt
        movable = ~c.pending
        cand = _sorted(np.flatnonzero(~c.is_local & movable & (cnt >= self.theta)), cnt, True)
        singles, rest = cand[:c.free_slots], cand[c.free_slots:]
        vict = np.flatnonzero(c.is_local & movable)
        vict = vict[np.lexsort((c.last_access[vict], cnt[vict]))]
        pc, pv = _pair_prefix(rest, vict, lambda a, b: cnt[a] > cnt[b], len(rest))
        return _assemble(singles, pc, pv)


class Recency(Policy):
    name = "recency"

    def decide(self, c):
        last = c.last_access
        movable = ~c.pending
        cand = _sorted(np.flatnonzero(~c.is_local & movable & (c.cnt > 0)), last, True)
        singles, rest = cand[:c.free_slots], cand[c.free_slots:]
        vict = _sorted(np.flatnonzero(c.is_local & movable), last, False)
        pc, pv = _pair_prefix(rest, vict, lambda a, b: last[a] > last[b], len(rest))
        return _assemble(singles, pc, pv)


class _Heat(Policy):
    """Exponentially decayed access count: heat = gamma*heat + cnt."""

    def __init__(self, gamma=0.5):
        self.gamma = gamma
        self.heat = None

    def observe(self, c):
        if self.heat is None:
            self.heat = np.zeros(len(c.cnt))
        self.heat *= self.gamma
        self.heat += c.cnt


class Hysteresis(_Heat):
    name = "hysteresis"

    def __init__(self, theta_hi=16.0, theta_lo=4.0, gamma=0.5):
        super().__init__(gamma)
        self.theta_hi, self.theta_lo = theta_hi, theta_lo

    def params(self):
        return {"theta_hi": self.theta_hi, "theta_lo": self.theta_lo, "gamma": self.gamma}

    def decide(self, c):
        h = self.heat
        movable = ~c.pending
        cand = _sorted(np.flatnonzero(~c.is_local & movable & (h >= self.theta_hi)), h, True)
        singles, rest = cand[:c.free_slots], cand[c.free_slots:]
        vict = _sorted(np.flatnonzero(c.is_local & movable & (h <= self.theta_lo)), h, False)
        pc, pv = _pair_prefix(rest, vict, lambda a, b: np.ones(len(a), bool), len(rest))
        return _assemble(singles, pc, pv)


class Payback(_Heat):
    """Cost-benefit migration with a stall budget and a bandwidth budget.

    rate[p] = heat[p]*(1-gamma) estimates accesses per epoch. Moving a page
    stalls all n_threads for mig_stall_ns, a cost of n_threads*mig_stall_ns
    thread-ns. Each access that becomes local saves dL = L_remote - L_local
    thread-ns (loaded latencies of the last epoch). A promotion into a free
    frame is accepted if rate*dL*H_eff > cost; a swap if
    (rate_p - rate_v)*dL*H_eff > 2*cost. H_eff is the horizon in epochs minus
    the copy lag of the migration queue. Per epoch, migrations are capped so
    that stalls stay under stall_frac of the last epoch's time and copy bytes
    under bw_frac of the spare copy/link bandwidth. Unused budget carries over
    to later epochs, capped at four epochs' worth (a token bucket).
    """
    name = "payback"

    def __init__(self, horizon=8.0, gamma=0.5, stall_frac=0.1, bw_frac=0.5):
        super().__init__(gamma)
        self.horizon, self.stall_frac, self.bw_frac = horizon, stall_frac, bw_frac
        self.credit = 0.0    # unused migration budget carries over (token bucket)

    def params(self):
        return {"horizon": self.horizon, "gamma": self.gamma,
                "stall_frac": self.stall_frac, "bw_frac": self.bw_frac}

    def decide(self, c):
        hw, app = c.hw, c.app
        if c.T_prev <= 0:
            return EMPTY, EMPTY
        rate = self.heat * (1.0 - self.gamma)
        dL = max(c.LR_prev - c.LL_prev, 1e-9)
        cost = app.n_threads * hw.mig_stall_ns
        lag_epochs = (c.backlog_bytes + hw.page_size) / (hw.mig_bw_GBps * c.T_prev)
        h_eff = self.horizon - lag_epochs
        if h_eff <= 0:
            return EMPTY, EMPTY
        # budgets (in pages moved this epoch)
        by_stall = self.stall_frac * c.T_prev / max(hw.mig_stall_ns, 1e-9)
        spare_link = max(hw.rho_max * hw.bw_remote_GBps - c.demand_remote_bytes_prev / c.T_prev, 0.0)
        by_bw = self.bw_frac * min(hw.mig_bw_GBps, spare_link) * c.T_prev / hw.page_size
        per_epoch = min(by_stall, by_bw)
        # token bucket: a budget below one page per epoch (large pages, slow
        # engine) still allows a migration every few epochs; bursts are capped
        self.credit = min(self.credit + per_epoch, max(4 * per_epoch, 2.0))
        budget = int(self.credit)
        if budget <= 0:
            return EMPTY, EMPTY

        movable = ~c.pending
        min_rate = cost / (dL * h_eff)
        cand = _sorted(np.flatnonzero(~c.is_local & movable & (rate > min_rate)), rate, True)
        n_single = min(c.free_slots, len(cand), budget)
        singles, rest = cand[:n_single], cand[n_single:]
        vict = _sorted(np.flatnonzero(c.is_local & movable), rate, False)
        pairs_allowed = (budget - n_single) // 2
        pc, pv = _pair_prefix(rest, vict,
                              lambda a, b: (rate[a] - rate[b]) * dL * h_eff > 2 * cost,
                              pairs_allowed)
        self.credit -= len(singles) + 2 * len(pc)
        return _assemble(singles, pc, pv)


class Oracle(Policy):
    name = "oracle"
    free_migration = True

    def initial_placement(self, flat_pages, n_pages, cap, epoch_accesses):
        first = np.bincount(flat_pages[:epoch_accesses], minlength=n_pages).astype(float)
        return top_by(first, cap)

    def target(self, c):
        # next epoch's hottest pages; ties keep the current placement
        return top_by(c.next_cnt + 0.5 * c.is_local, c.cap)


POLICY_NAMES = ["static", "static-oracle", "count", "recency", "hysteresis",
                "payback", "oracle"]
_CLASSES = {"static": Static, "static-oracle": StaticOracle, "count": Count,
            "recency": Recency, "hysteresis": Hysteresis, "payback": Payback,
            "oracle": Oracle}


def make_policy(name, **kw):
    return _CLASSES[name](**kw)
