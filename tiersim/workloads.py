"""Synthetic request traces.

A trace is an int64 array of shape (n_requests, acc_per_req) holding 64-byte
line addresses. Page ids are derived later by the simulator, so the same trace
can be replayed with 4 KiB or 2 MiB pages.

Address space: the footprint is tiled with contiguous objects whose sizes are
lognormal. Object popularity is Zipf, and popularity ranks are assigned to
objects by a random permutation, so hot objects are scattered over the address
space (as with a heap or a key-value store's slab memory).

Workload kinds
  stable   one popularity permutation for the whole run (stable locality)
  phased   the permutation is redrawn every `phase_reqs` requests, so the hot
           set moves abruptly (phase-changing locality)
  scan     stable Zipf requests, but a fraction `scan_frac` of requests are a
           sequential sweep touching one line in each of 4 consecutive 4 KiB
           blocks (e.g. a scan or GC pass): many pages, each touched once
  uniform  every line equally likely (negative control: no locality to exploit)
"""
from functools import lru_cache

import numpy as np

from .config import WorkloadConfig

LINE = 64


def _object_layout(cfg: WorkloadConfig, rng):
    n_lines = cfg.footprint_bytes // LINE
    mu = np.log(cfg.obj_mean_bytes) - 0.5 * cfg.obj_sigma ** 2
    est = int(cfg.footprint_bytes / cfg.obj_mean_bytes * 1.5) + 16
    sizes = rng.lognormal(mu, cfg.obj_sigma, size=est)
    sizes = np.clip(sizes, cfg.obj_min_bytes, cfg.obj_max_bytes)
    sizes = np.maximum(1, np.round(sizes / LINE)).astype(np.int64)
    ends = np.cumsum(sizes)
    k = int(np.searchsorted(ends, n_lines)) + 1
    sizes = sizes[:k].copy()
    sizes[-1] -= ends[k - 1] - n_lines          # trim the last object to fit
    if sizes[-1] <= 0:
        sizes = sizes[:-1]
    starts = np.concatenate(([0], np.cumsum(sizes)[:-1]))
    assert starts[-1] + sizes[-1] == n_lines
    return starts, sizes


def _zipf_ranks(n_obj, alpha, n, rng):
    w = 1.0 / np.arange(1, n_obj + 1) ** alpha
    cdf = np.cumsum(w)
    cdf /= cdf[-1]
    return np.searchsorted(cdf, rng.random(n), side="right").clip(0, n_obj - 1)


def _object_requests(starts, sizes, perm, n, acc, alpha, rng):
    obj = perm[_zipf_ranks(len(starts), alpha, n, rng)]
    off = (rng.random((n, acc)) * sizes[obj, None]).astype(np.int64)
    return starts[obj, None] + off


@lru_cache(maxsize=8)
def generate_trace(cfg: WorkloadConfig, acc_per_req: int = 4) -> np.ndarray:
    rng = np.random.default_rng(cfg.seed)
    n, acc = cfg.n_requests, acc_per_req
    n_lines = cfg.footprint_bytes // LINE

    if cfg.kind == "uniform":
        out = rng.integers(0, n_lines, size=(n, acc), dtype=np.int64)
        out.setflags(write=False)
        return out

    starts, sizes = _object_layout(cfg, rng)
    n_obj = len(starts)

    if cfg.kind in ("stable", "scan"):
        out = _object_requests(starts, sizes, rng.permutation(n_obj), n, acc,
                               cfg.zipf_alpha, rng)
    elif cfg.kind == "phased":
        parts = []
        for lo in range(0, n, cfg.phase_reqs):
            m = min(cfg.phase_reqs, n - lo)
            parts.append(_object_requests(starts, sizes, rng.permutation(n_obj),
                                          m, acc, cfg.zipf_alpha, rng))
        out = np.concatenate(parts)
    else:
        raise ValueError(f"unknown workload kind {cfg.kind!r}")

    if cfg.kind == "scan":
        is_scan = rng.random(n) < cfg.scan_frac
        n_scan = int(is_scan.sum())
        lines_per_block = 4096 // LINE
        n_blocks = n_lines // lines_per_block
        blk = (np.arange(n_scan * acc, dtype=np.int64) % n_blocks).reshape(n_scan, acc)
        line_in_blk = rng.integers(0, lines_per_block, size=(n_scan, acc))
        out[is_scan] = blk * lines_per_block + line_in_blk

    out.setflags(write=False)
    return out


def describe(cfg: WorkloadConfig, trace: np.ndarray, page_size: int = 4096) -> dict:
    """Locality statistics of a trace, used in the report's workload table."""
    pages = (trace >> int(np.log2(page_size // LINE))).ravel()
    n_pages = cfg.footprint_bytes // page_size
    cnt = np.bincount(pages, minlength=n_pages)
    srt = np.sort(cnt)[::-1]
    cum = np.cumsum(srt) / srt.sum()
    touched = int((cnt > 0).sum())
    return {
        "kind": cfg.kind,
        "requests": int(trace.shape[0]),
        "accesses": int(trace.size),
        "pages": n_pages,
        "pages_touched": touched,
        "access_share_hottest_10pct_pages": float(cum[int(0.10 * n_pages) - 1]),
        "access_share_hottest_25pct_pages": float(cum[int(0.25 * n_pages) - 1]),
    }
