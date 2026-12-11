"""All tunable parameters, with the default values used in the report.

Units: time in ns, sizes in bytes, bandwidth in GB/s (1 GB/s == 1 byte/ns).
Every default is an assumption; REPORT.md Section 3.2 gives the reasoning for each.
"""
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class HWConfig:
    page_size: int = 4096              # migration and placement unit
    line_size: int = 64                # demand access size
    local_capacity_ratio: float = 0.25 # local DRAM frames / footprint pages
    lat_local_ns: float = 100.0        # idle load-to-use latency, local DDR5
    lat_remote_ns: float = 250.0       # idle latency, CXL memory expander
    bw_local_GBps: float = 150.0       # local DRAM bandwidth available to the app
    bw_remote_GBps: float = 32.0       # CXL link bandwidth (x8 Gen5-class device)
    queue_kappa: float = 0.1           # loaded latency L = L0 * (1 + kappa*rho/(1-rho))
    rho_max: float = 0.95              # utilization cap; beyond it the epoch stretches
    mig_bw_GBps: float = 8.0           # copy throughput of the migration engine
    mig_stall_ns: float = 500.0        # per migrated page: all app threads stall
                                       # (batched TLB shootdown + page-table update)
    max_backlog_ns: float = 2.0e6      # queued copy work above this is rejected

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class AppConfig:
    n_threads: int = 16                # closed-loop threads, one request in flight each
    cpu_ns_per_req: float = 50.0       # compute per request
    acc_per_req: int = 4               # dependent memory accesses per request

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class SimConfig:
    epoch_reqs: int = 50_000           # policy runs once per epoch
    seed: int = 1                      # seeds the stall placement in the latency model

    def as_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class WorkloadConfig:
    kind: str = "stable"               # stable | phased | scan | uniform
    footprint_bytes: int = 256 << 20   # 256 MiB
    n_requests: int = 4_000_000
    obj_mean_bytes: int = 32 << 10     # objects: lognormal sizes, contiguous layout
    obj_sigma: float = 1.0
    obj_min_bytes: int = 4 << 10
    obj_max_bytes: int = 1 << 20
    zipf_alpha: float = 0.9            # object popularity
    phase_reqs: int = 1_000_000        # phased: hot set reshuffled every phase_reqs
    scan_frac: float = 0.25            # scan: share of requests that are scan requests
    seed: int = 7

    def as_dict(self):
        return asdict(self)
