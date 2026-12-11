# Proposal: When Does Page Migration Pay Off in DRAM + CXL Tiered Memory?

ECSE 4320/6320 Track B, Suggested Topic 3. Author: Yidi Hao.

## Problem statement

CXL lets a server add memory that is larger but slower than local DRAM. The operating system must then decide which pages live in the fast tier. Migrating a hot page to local DRAM lowers the latency of its future accesses. However, each migration copies the page over the CXL link and stalls the application while page tables and TLBs are updated. This project asks when that cost is repaid, and how a policy can avoid migrations that are not.

## Motivation

Tiered-memory managers such as Linux NUMA-balancing tiering, TPP, HeMem and Memtis all migrate pages by some measure of hotness. They differ in how they measure hotness and how aggressively they move pages. Workloads with phase changes, scans or no locality can make an aggressive policy move pages that are never used enough to repay the move. A small, controllable model makes this trade-off visible, and lets us sweep the hardware parameters that set it: capacity ratio, remote latency, migration cost and bandwidth, and page size.

## Approach

- **Simulator.** A trace-driven, epoch-based simulator in Python with two tiers, a closed-loop application model, loaded latency per tier, a bounded copy engine and a per-page migration stall.
- **Workloads.** Synthetic traces whose locality is controlled and justified: a stable skewed hot set, a hot set that moves in phases, a stable hot set mixed with a sequential scan, and uniform accesses as a negative control.
- **Policies.** Static first-touch placement, the access-count and recency policies named in the handout, a threshold policy with hysteresis, and a proposed cost-aware policy. The proposed policy migrates only when expected savings exceed the stall, within stall and bandwidth budgets.

## Baselines and bounds

- **Static first-touch placement** that never migrates. This is the required no-migration baseline.
- **Static oracle**, which places the most-accessed pages of the whole run and never migrates. This bounds any static placement.
- **Oracle**, which knows the next epoch's accesses and migrates for free. This bounds any epoch-based policy.

## Planned metrics

- Execution time or throughput, normalized to static placement.
- Local and remote access fractions.
- Migration count, migration traffic, and its share of CXL bytes.
- p50, p95 and p99 request latency.
- Share of promotions that repaid their stall, and pages re-promoted shortly after demotion, which measures thrashing.

## Expected contribution

1. A quantified answer to how hot a page must be before migration pays off, as a closed-form break-even access count checked against the simulator.
2. At least one measured regime where migration hurts, with an explanation.
3. A sensitivity study over capacity ratio, remote latency, migration cost, migration bandwidth and page size.
4. A simple cost-aware policy, and an honest comparison with hysteresis.

## Scope

- **In scope.** Two tiers, one application, synthetic traces, an analytical timing model with stated assumptions, and user-space simulation only.
- **Out of scope.** Kernel changes, gem5, real hardware measurement, multi-tenant interference and hotness sampling error. Exact access counts are an optimistic assumption.

## Risks

- **Synthetic traces may not represent real applications.** Mitigation: use four traces with different locality, and state the generator's parameters.
- **Results depend on assumed costs.** Mitigation: sweep every cost parameter, and report where the conclusions flip.
- **Simulated time is compressed.** A simulated phase lasts tens of milliseconds, whereas real phases last seconds. Mitigation: what matters is the ratio of migration cost to accesses per page during a phase, so sweep phase length and stall cost to cover that ratio.
