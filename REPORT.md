# Track B Topic 3: Page Migration in Heterogeneous Memory

ECSE 4320/6320 Advanced Computer Systems, Track B. Author: Yidi Hao.

## 1. Introduction

A server with CXL memory has two memory tiers: fast but small local DRAM, and larger but
slower memory behind a CXL link. The operating system decides which pages live in local
DRAM. Migrating a page that has become hot makes its later accesses faster. But the copy
uses link bandwidth, and remapping the page stalls the application. This project builds a
trace-driven simulator of a two-tier memory and measures when migration repays its cost.
It compares static placement with four dynamic policies, one of which is a cost-aware
policy proposed here, called "payback".

Migration pays off only when first-touch placement is wrong:
- **Moving hot set.** Hysteresis, payback and count run 17%, 16% and 15% faster than static placement.
- **Stable hot set.** No policy gains more than 3%.

At the default costs, a migrated page must receive about 53 accesses while local to repay
its stall. Migration hurts in five regimes:
- the hot set moves every 100,000 requests or faster;
- the stall per page reaches 2 µs or more;
- there is no locality;
- the local tier is very small;
- 2 MiB pages saturate a narrow CXL link.

Promoting every touched page, as the recency policy does, is 1.6–2.0× slower than never
migrating on every workload. Payback is never more than 0.4% slower than static in any
tested setting, but it trails hysteresis by 0.8–1.6% where migration helps.

The handout's questions and where this report answers them:

| | Question | Section |
|---|---|---|
| Q1 | How hot must a page become before future latency savings repay the migration cost? | §4.2 |
| Q2 | How should a policy react to phase changes without thrashing pages between tiers? | §4.3 |
| Q3 | How do page size, migration bandwidth, remote latency and local capacity affect the best policy? | §4.4 |
| Q4 | Can hysteresis or bandwidth-aware migration outperform simple access-count or recency policies? | §4.6 |
| – | At least one regime where migration hurts | §4.5 |

## 2. Related work

*Tiered-memory management.* Tiered-memory managers decide which pages are hot and keep them
in the fast tier, and they differ mainly in how they detect hotness. Thermostat [1] samples
page accesses to find cold huge pages and moves them to slower memory. HeteroOS [2] lets the
guest OS place pages across heterogeneous memories. HeMem [4] samples accesses with hardware
performance counters and classifies pages as hot or cold by thresholds. When a single page
reaches the cooling threshold, HeMem halves every page's count. Our hysteresis policy
approximates this with periodic cooling, halving every page's heat once per epoch.
AutoTiering [5] builds on NUMA balancing for multi-tiered memory. It promotes a page when
the page triggers one of the hint faults that NUMA balancing already generates. For
anonymous pages, it ranks demotion candidates by how many of their last eight scans saw an
access. MULTI-CLOCK [6] adds a promote list to each tier, next to the kernel's active and
inactive lists. A page joins it when it is referenced again while already active. TPP [7]
targets CXL: it demotes pages through the reclaim path and promotes them on NUMA hint
faults, which our recency policy resembles. Memtis [10] sets its hotness threshold from an
access histogram so that the hot set matches the fast tier's capacity. It also splits huge
pages whose subpages differ in hotness, the dilution that our page-size sweep measures. Each
of these systems picks one policy and tunes it on real workloads, so it is hard to see where
migration stops paying off and why. This project reduces their rules to simple
representatives and gives every policy exact access counts. It makes each cost an explicit
parameter, so it can sweep the costs and find the regimes where each policy wins or loses.

*Migration cost.* Other work makes migration cheaper or limits how often it happens. Nimble
[3] speeds up migration with parallel copying and page exchange. Nomad [11] keeps a copy of
promoted pages in the slow tier and migrates them transactionally, so a page that thrashes
costs less to move back. Linux's tiering mode [13] caps the promotion rate. Colloid [12]
argues that tiering should balance loaded access latency across tiers rather than always fill
the fast tier, because a congested fast tier can be slower than the slow one. This project
models these costs instead of reducing them. It has a per-page stall, a copy engine whose
bounded queue acts like the Linux rate limit, and a loaded latency for each tier. Its
proposed policy, payback, migrates a page only when the expected savings exceed these costs.

*CXL memory.* Pond [8] used no CXL hardware. It emulated the memory pool with a two-socket
server whose second socket had its cores switched off, and it projected CXL latencies of
roughly 70–90 ns above local DRAM. On bandwidth, it argues that one x8 CXL port keeps up with
a DDR5-4800 channel at a typical 2:1 read:write mix. Sun et al. [9] measured three real CXL
devices. Their latency was 1.35× to about 3× that of remote-socket DDR5, and one device
reached under a third of the load bandwidth of the host's two local DDR5 channels. This
project's CXL latency sweep, from 150 to 600 ns, spans both sources. Its default CXL
bandwidth, 32 GB/s against 150 GB/s local, follows Sun et al.'s measured device rather than
Pond's argument; the link-bandwidth sweep with 2 MiB pages (4–64 GB/s) covers both. It
measures no hardware itself.


## 3. Methodology

### 3.1 Problem setup

One application runs on a host with a local DRAM tier and a CXL tier. The local tier holds
25% of the application's footprint. Pages start in first-touch order: the first pages
touched fill local DRAM. Once per epoch, a policy sees exact per-page access counts for that
epoch and may queue migrations. The success metric is the execution time of a fixed trace,
normalized to static first-touch placement. Lower is better.

### 3.2 Environment and simulator

| item | value |
|---|---|
| Host (runs the simulator) | AMD EPYC 9334, 2 sockets × 32 cores; RHEL 9.8 |
| Software | Python 3.9.25, numpy 2.0.2, matplotlib 3.9.4 |
| Simulator | `tiersim/`, 748 lines of Python; trace-driven and epoch-based |
| Run time | All 344 runs, plus the tests and figures, in under 1 minute on 48 processes |

Modeled system. Every default is in `tiersim/config.py`.

| parameter | default | swept | rationale |
|---|---|---|---|
| Local / CXL idle latency | 100 / 250 ns | CXL 150–600 ns | Pond projects 70–90 ns above local DRAM [8]; real devices measured 1.35–3× remote-socket DDR5 [9]; 600 ns stands for switched or pooled CXL |
| Local / CXL bandwidth | 150 / 32 GB/s | CXL 4–64 GB/s (2 MiB pages) | 32 GB/s is roughly one x8 PCIe Gen5-class link; a measured device reached under a third of two local DDR5 channels [9] |
| Loaded-latency slope κ | 0.1 | no | Latency roughly doubles near 90% utilization; not calibrated |
| Local capacity / footprint | 1/4 | 1/16 – 1/2 | Typical tiering ratios |
| Stall per migrated page | 0.5 µs, all threads | 0.1–5 µs | TLB shootdown and remap, assuming batched shootdowns |
| Copy-engine bandwidth | 8 GB/s | 1–32 GB/s | Kernel page-copy throughput |
| Page size | 4 KiB | 4 KiB, 64 KiB, 2 MiB | Base pages, a middle size, huge pages |
| Threads; compute per request | 16; 50 ns | no | A memory-intensive service |
| Epoch length | 50,000 requests (≈ 2 ms) | no | Policies run once per epoch |

**Timing model.** 16 threads run in a closed loop, each with one request in flight. A request
is 50 ns of compute followed by 4 dependent 64 B accesses. Each access costs the loaded
latency of the tier that holds its page:

$$L = L_0 \left(1 + \kappa \frac{\rho}{1-\rho}\right), \qquad \rho = \frac{\text{bytes moved on the tier in the epoch}}{\text{tier bandwidth} \times T}$$

Utilization ρ counts both demand lines and migration copies, and is capped at 0.95. The epoch
time T is the larger of two bounds:
- **Latency bound:** the sum of request latencies divided by the thread count, plus migration stalls.
- **Bandwidth bound:** the bytes on each tier divided by 95% of its bandwidth.

T and the copy progress depend on each other, so the simulator solves for both with a damped
fixed-point iteration. In bandwidth-bound epochs, latencies are scaled up so that Little's
law still holds.

**Migration engine.**

* **Queue.** A FIFO copy engine moves pages at 8 GB/s. It holds at most 2 ms of copy work,
  which is about 3,900 pages of 4 KiB per epoch, like the kernel's promotion rate limit.
* **Timing.** A page keeps its old tier until its copy finishes. Tiers flip at the end of the
  epoch in which the copy completes, so for the rest of that epoch the page's accesses are
  still charged its old tier's latency. This delays the benefit of a promotion and the
  penalty of a demotion; §6 estimates the effect. A page cannot be queued again while its
  copy is in flight, so every migrated page spends at least one full epoch in its new tier.
* **Swaps.** A promotion into a full local tier is paired with a demotion, so a swap moves
  two pages.
* **Stall.** Each completed page migration stalls all threads for 0.5 µs. This stands for the
  TLB shootdown and the page-table update.

### 3.3 Policies and baselines

| policy | rule | role |
|---|---|---|
| static | First-touch placement, never migrates | Baseline (the handout's "no migration") |
| static-oracle | Places the pages with the most accesses over the whole run, never migrates | Upper bound for any static placement |
| count | Promotes remote pages with ≥ 8 accesses in the last epoch; demotes the local pages with the fewest | Dynamic (access-count) |
| recency | Promotes every remote page touched in the last epoch; demotes the least recently used local pages | Dynamic (recency) |
| hysteresis | heat = 0.5 × heat + accesses; promotes at heat ≥ 16, demotes only pages with heat ≤ 4 | Dynamic (threshold/hysteresis) |
| payback | Migrates only if the expected savings over a horizon exceed the stall, within stall and bandwidth budgets | Proposed (cost- and bandwidth-aware) |
| oracle | Knows the next epoch's accesses and migrates for free | Upper bound for epoch-based policies |

**Payback rule.** Payback keeps the same decayed heat as hysteresis and estimates each page's
accesses per epoch as r = 0.5 × heat. Moving one page costs C = n_threads × t_stall
thread-nanoseconds. Each access that becomes local saves ΔL = L_remote − L_local, using the
loaded latencies of the last epoch. Over a horizon of H epochs, payback:

* promotes into a free frame if r · ΔL · H_eff > C;
* swaps if (r_promoted − r_demoted) · ΔL · H_eff > 2C.

H_eff is H minus the queue's copy lag, so a slow copy engine shortens the useful horizon. Two
budgets cap migrations per epoch:
- **Stall budget:** stalls may use at most 10% of the last epoch's time.
- **Bandwidth budget:** copies may use at most half of the spare copy or link bandwidth.

Unused budget carries over, up to four epochs' worth, so that 2 MiB pages can still move when
one epoch's budget is smaller than a page. The default horizon is H = 8 epochs.

### 3.4 Workloads

Every trace has 4 million requests, or 16 million line accesses, over a 256 MiB footprint.
The application sees **objects**, such as the items of a key-value store. The footprint is
tiled with about 8,400 objects whose sizes are lognormal, clipped to 4 KiB–1 MiB (mean 32 KiB,
median about 19 KiB). Object popularity follows a Zipf distribution with α = 0.9, and
popularity ranks are scattered over the address space by a random permutation, as in a heap
or a key-value store. A request picks one object by popularity and reads 4 random 64 B lines
inside it. The operating system sees **pages**, the fixed-size units it places and migrates.
The 256 MiB footprint is 65,536 pages of 4 KiB or 128 pages of 2 MiB. Objects and pages are
independent: a typical object spans a few 4 KiB pages, and one 2 MiB page holds about 64
objects.

| workload | locality | models | hottest 10% of memory, 4 KiB pages | hottest 25% of memory, 4 KiB pages | hottest 25% of memory, 2 MiB pages |
|---|---|---|---|---|---|
| stable | One hot set for the whole run | A long-running service | 73% | 86% | 51% |
| phased | Hot set redrawn every 1 M requests (4 phases) | Job or query changes | 63% | 80% | 43% |
| scan | Stable hot set, but 25% of requests sweep the footprint sequentially | A periodic scan or garbage collection | 57% | 70% | 44% |
| uniform | Every line equally likely | Negative control | 11% | 27% | 25% |

Each of the last three columns gives the share of all accesses that goes to the hottest pages.
Pages are sorted by their total accesses over the run, and the hottest ones are taken until
they make up 10% or 25% of memory. All three columns come from the same trace (seed 7), so
they are not separate runs: only the page size used to group addresses differs. The local
tier holds 25% of memory, so the 25% columns give the best local fraction that any static
placement can reach at that page size. At 4 KiB the static oracle comes close to this limit,
with 0.86, 0.80, 0.71 and 0.27.

The handout accepts synthetic traces if they are justified. Here they let us change one
property at a time: whether the hot set moves, how often, and how skewed it is. The 2 MiB
column shows that large pages dilute hotness. Hot objects are scattered, so each 2 MiB page
mixes a few hot objects with many cold ones. With 2 MiB pages, the best 25% of memory holds
only 51% of the stable trace's accesses, against 86% with 4 KiB pages.

**Access order.** Within a phase, requests are independent draws. Their order carries no
information beyond each page's access frequency, so there are no bursts or reuse patterns
for a policy to exploit. Order matters in three places:

1. **First-touch placement.** The local tier fills within the first 15,000 requests, under
   0.4% of the run, so the first accesses decide static placement for the whole run.
   - **Stable:** hot pages tend to be touched early. The first-touch pages receive 77% of
     all accesses, against 86% for the best 25% of pages.
   - **Phased:** they fit only the first phase (49% against 80%).
   - **Scan:** 49% of the first-touch local pages were placed by the sweep, in address order
     (59% against 70%).
2. **Phase changes** in the phased trace.
3. **The scan sweep.** It is spread evenly over time, so in every epoch it adds about 0.77
   accesses per page.

Within an epoch, order does not matter to the simulator (§6). These numbers come from
`experiments/extra_checks.py` (`results/extra_checks.md`).

### 3.5 Measurement

* **Runs.** Five experiments, 344 runs in total:
  - E1: main comparison
  - E2: phase length
  - E3: sensitivity
  - E4: threshold and horizon
  - E5: timeline

  E1 uses 3 trace seeds (7, 8, 9); the others use seed 7. Supplementary checks on the traces
  and the timing model are in `experiments/extra_checks.py`, with results in
  `results/extra_checks.md`.
* **Reported.** E1 values are means over the seeds. The seeds differ by less than 1%; the
  ranges are in `results/tables.md`. The simulator is deterministic, so each point in the
  other experiments is a single run.
* **Execution time.** Normalized to static placement on the same trace and hardware setting.
* **Latency.** p50, p95 and p99 of request latency, including any stall the request overlapped.
* **Repaid.** The share of promoted pages that received at least 2n* accesses while local
  (§4.2), which is enough to repay a swap.
* **Ping-pong.** A page promoted again within 4 epochs of its own demotion.
* **Time compression.** One simulated run lasts about 140–380 ms, and a default phase about
  50 ms. Real phases last seconds. What decides whether migration pays is the ratio of
  migration cost to accesses per page during a phase, and the phase-length and stall sweeps
  vary exactly that ratio. Absolute times are not predictions.

### 3.6 Correctness validation

`tests/test_sim.py` runs 9 checks on small traces (32 MiB, 300,000 requests) across every
policy and workload.

| check | condition |
|---|---|
| Access conservation | Local + remote accesses = trace accesses |
| Capacity | The local tier never holds more pages than its capacity, counting frames reserved for copies in flight |
| Byte conservation | Bytes copied = completed migrations × page size + partial progress of the queue head |
| Little's law | Throughput × mean request latency = thread count, to 9 decimal places, also in bandwidth-bound runs |
| Closed form | Without contention or migration, mean latency = f·L_local + (1 − f)·L_remote, and f matches the capacity ratio on uniform traffic within 1% |
| Bandwidth cap | CXL traffic never exceeds 95% of link bandwidth |
| Hand calculation, static | A 3-request trace matches a hand-computed execution time exactly |
| Hand calculation, one swap | A 9-request trace with one swap matches a hand-computed time, including the copy delay and two stalls |
| Bounds and determinism | The oracle's local fraction is at least every policy's. Payback never migrates when stalls are huge and does migrate when they are free. Repeated runs are identical |

Result: **9 / 9 pass**. Little's law holds by construction of the latency model. It checks
the bookkeeping, not whether the model is realistic.

## 4. Results

### 4.1 Static vs. dynamic placement

**Hypothesis.** Since the stable and phased workloads are fairly static, I expect static placement to perform well on them. Recency will pay extra overhead, because a few accesses to "random" pages act as noise, while count and the other policies should perform reasonably well. On the scan workload, recency will still perform poorly, because the scan always moves on to the next position rather than returning to previous ones. On the uniform workload, I expect all policies to behave about the same, since there is little pattern for them to follow.

Execution time vs. static (local access fraction in brackets), mean of 3 seeds:

| policy | stable | phased | scan | uniform |
|---|---|---|---|---|
| static | 1.000 (0.77) | 1.000 (0.49) | 1.000 (0.59) | 1.000 (0.25) |
| count | 0.977 (0.84) | 0.852 (0.80) | 0.999 (0.67) | 1.225 (0.25) |
| recency | 2.012 (0.81) | 1.592 (0.77) | 1.836 (0.66) | 1.686 (0.25) |
| hysteresis | **0.974** (0.81) | **0.827** (0.77) | **0.969** (0.65) | 1.001 (0.25) |
| payback | 0.989 (0.79) | 0.835 (0.73) | 0.985 (0.61) | 1.000 (0.25) |
| static-oracle (bound) | 0.914 (0.86) | 0.752 (0.80) | 0.903 (0.71) | 0.987 (0.27) |
| oracle (bound) | 0.866 (0.90) | 0.670 (0.90) | 0.859 (0.76) | 0.873 (0.44) |

Migrations and p99 request latency:

| policy | migrations: stable / phased / scan / uniform | p99 (ns): stable / phased / scan / uniform |
|---|---|---|
| static | 0 | 1055 / 1061 / 1058 / 1062 |
| count | 12,623 / 35,969 / 21,547 / 100,811 | 1255 / 1645 / 1559 / 2065 |
| recency | 308,574 on every workload | 2952 / 2952 / 3069 / 3070 |
| hysteresis | 3,523 / 17,960 / 4,824 / 309 | 1056 / 1558 / 1060 / 1062 |
| payback | 742 / 9,043 / 1,023 / 0 | 1055 / 1438 / 1058 / 1062 |

![](figures/fig1_main_exec_time.png)

*Figure 1. Execution time normalized to static placement. Hatched bars are bounds that use
future knowledge.*

![](figures/fig2_tail_and_payoff.png)

*Figure 2. (a) p99 request latency. (b) Share of promotions that received at least 2n*
accesses while local.*

**Observations.**

1. Static placement does well on the stable trace, as expected, but not on the phased one.
   - **Stable:** first touch already sends 77% of accesses to DRAM, against 86% for the best
     possible placement, so the best dynamic policy gains only 2.6%.
   - **Phased:** first touch locks in the first phase's hot set (local fraction 0.49), and
     hysteresis, payback and count run 15–17% faster.

   Still, a static placement chosen with hindsight beats them all (0.752, §5). So the weak
   point is first touch, not static placement itself.
2. Recency loses on every workload (1.59–2.01×), but because it moves too many pages, not
   because of noise. Its placement is good: on the stable trace its local fraction is 0.81,
   above static's 0.77. But it fills the migration queue in every epoch, and its 308,574
   migrations cost 154 ms of stall, more than its whole 148 ms loss. The median page it
   promotes receives 3 accesses while local, against the 53 needed to repay a move (§4.2).
3. On the uniform trace the policies do not act alike; each policy's reaction to noise
   decides its result.
   - **Count:** about 860 pages per epoch reach its threshold by chance, and only 1% of them
     do so again in the next epoch (`results/extra_checks.md`). Count promotes them anyway:
     100,811 migrations, only 15% repaid. It ends 22% slower than static.
   - **Payback and hysteresis** make 0 and 309 migrations and match static.
4. The scan hurts static and count more than recency.
   - **Recency** loses as much as on stable (146 vs. 148 ms).
   - **Static:** 49% of its first-touch local pages were placed by the sweep (§3.4).
   - **Count:** the sweep pushes about 440 borderline pages per epoch over its threshold.
     Count breaks even, with 1,119 ping-pong promotions against 99 on stable.
   - **Hysteresis** gains 3%, because its decayed heat smooths out one-off touches.
5. Overall, migration cost decides the result more than placement accuracy.
   - **Stable:** count raises the local fraction from 0.77 to 0.84, but its stalls take
     6.5 ms of a 144 ms run, leaving a 2.3% gain.
   - **Phased:** payback is faster than count despite a lower local fraction (0.73 vs. 0.80).
   - **Tail:** migration lowers p50 (phased: 756 → 452 ns) but raises p99, by 19–94% for
     count and nearly 3× for recency. Payback keeps the lowest p99 of the migrating policies.

### 4.2 How hot must a page be? (Q1)

Moving one page stalls all n_threads threads for t_stall. Each later access to that page saves
ΔL while it stays local. The break-even number of accesses per migrated page is

$$n^* = \frac{n_{\text{threads}} \, t_{\text{stall}}}{L_{\text{remote}} - L_{\text{local}}} = \frac{16 \times 500\ \text{ns}}{150\ \text{ns}} \approx 53.$$

A swap moves two pages, so the promoted page needs about 107 accesses during its stay. The
copy itself runs in the background and adds a smaller cost through link utilization.

**Hypothesis.** A threshold that is too high will behave like static placement and fail to take advantage of locality. A threshold that is too low will spend too much time moving pages around instead of serving requests.

Count threshold θ and payback horizon H (seed 7). Each cell gives execution time vs. static,
with the share of promotions that repaid in brackets; – means no promotions. Defaults are in
bold.

| count θ | stable | phased | uniform |
|---|---|---|---|
| 1 | 1.983 [3%] | 1.565 [8%] | 1.686 [1%] |
| 2 | 1.983 [3%] | 1.565 [8%] | 1.686 [1%] |
| 4 | 1.745 [4%] | 1.423 [10%] | 1.686 [1%] |
| **8** | 0.977 [63%] | 0.853 [56%] | 1.225 [15%] |
| 16 | 0.984 [86%] | 0.832 [89%] | 1.000 [100%] |
| 32 | 0.998 [95%] | 0.856 [97%] | 1.000 [–] |
| 64 | 1.000 [100%] | 0.884 [99%] | 1.000 [–] |

| payback H | stable | phased | uniform |
|---|---|---|---|
| 1 | 1.000 [–] | 0.914 [99%] | 1.000 [–] |
| 2 | 1.000 [–] | 0.885 [99%] | 1.000 [–] |
| 4 | 0.999 [94%] | 0.858 [97%] | 1.000 [–] |
| **8** | 0.989 [91%] | 0.836 [92%] | 1.000 [–] |
| 16 | 0.969 [82%] | 0.833 [69%] | 1.006 [52%] |
| 32 | 1.017 [34%] | 0.858 [53%] | 1.111 [29%] |

![](figures/fig3_threshold.png)

*Figure 3. (a) Count execution time against its threshold. (b) Share of count's promotions that
repaid. (c) Payback execution time against its horizon.*

**Observations.**

1. Both ends behave as expected, but they are not symmetric.
   - **Too low** is costly: with θ ≤ 4, count is 1.4–2.0× slower than static on every
     workload.
   - **Too high** is mild: θ = 64 equals static on the stable trace and still gains 12% on
     the phased one, because the hottest pages of each new phase clear even that bar.

   A strict threshold loses a little; a loose one loses a lot.
2. What makes a threshold "too low" is noise, not only migration overhead. With 200,000
   accesses per epoch over 65,536 pages, an average page receives about 3 accesses per
   epoch, so thresholds near 3 promote pages that are merely lucky. On the uniform trace even
   θ = 8 loses 22%, and only θ = 16 is safe. θ = 1 and θ = 2 give identical results, because
   both hit the migration-queue cap in every epoch (§5).
3. The break-even count says where the threshold should sit, and which promotions will pay.
   - **Repaying a swap** takes about 2n* ≈ 107 accesses, so a page promoted at θ accesses
     per epoch needs about 2n*/θ epochs as a local page: 13 epochs at θ = 8.
   - **Measured repaid shares** on the three traces with locality follow how strictly each
     policy filters (median accesses per promoted page in brackets):
     - payback: 92–95% (378–633);
     - hysteresis: 79–89% (223–349);
     - count: 46–62% (92–151);
     - recency: 2–7% (3).
4. Payback's horizon behaves like the threshold, but in time.
   - **H ≤ 2** makes no promotions on the stable trace, so payback acts like static.
   - **H = 32** promotes pages that cool before they repay: only 29–53% repay, and payback
     loses 11% on the uniform trace.

   Both defaults were chosen on these same workloads (§6), and count's θ = 8 is not even its
   best value: θ = 16 reaches 0.832 on the phased trace.

### 4.3 Phase changes and thrashing (Q2)

**Hypothesis.** Among the dynamic policies, I think recency will break down first, since it already performs very poorly in the default setting. Count will be next, because after each phase change it moves a whole new set of pages into DRAM, and with only a few epochs per phase those moves will not be paid back. Hysteresis will follow.

Execution time vs. static as the hot set moves more often. With 4,000,000 requests per phase
there is a single phase, so the trace behaves like the stable one.

| requests per phase | count | recency | hysteresis | payback | oracle |
|---|---|---|---|---|---|
| 50,000 | 1.573 | 1.689 | 1.179 | **0.998** | 0.619 |
| 100,000 | 1.338 | 1.691 | 1.108 | **1.004** | 0.620 |
| 200,000 | 1.085 | 1.614 | 0.963 | **0.914** | 0.625 |
| 500,000 | 0.901 | 1.561 | 0.853 | **0.846** | 0.639 |
| 1,000,000 | 0.853 | 1.593 | **0.828** | 0.836 | 0.670 |
| 2,000,000 | 0.842 | 1.660 | **0.834** | 0.848 | 0.708 |
| 4,000,000 | 0.977 | 2.005 | **0.974** | 0.989 | 0.863 |

| | |
|:-:|:-:|
| ![](figures/fig4_phase_length.png) | ![](figures/fig5_timeline.png) |
| *Figure 4. Execution time vs. phase length; shaded = slower than static* | *Figure 5. One phased run: local fraction (top) and pages migrated (bottom) per epoch* |

**Observations.**

1. The order matches the hypothesis: recency first, then count, then hysteresis. But recency
   never works to begin with: it is slower than static at every phase length (1.56–2.01×),
   because the queue cap limits it, not the workload.
   - **Count** becomes a loss at 200,000 requests per phase (1.085) and is 57% slower at
     50,000.
   - **Hysteresis** holds on until 100,000 (1.108) and is 18% slower at 50,000.
2. The reason given for count is right. In the epoch after each phase change, count moves
   about 3,600 pages, against 1,900 for hysteresis and 1,100 for payback (Figure 5). Between
   changes it keeps moving 150–250 pages per epoch, as noise reorders the pages near its
   threshold. It made 379 ping-pong promotions, against 7 for hysteresis and 0 for payback:
   the two thresholds of hysteresis are what stop the thrashing.
3. Payback, which the hypothesis did not rank, never breaks.
   - **At 100,000 and 50,000 requests per phase,** it stays within 0.4% of static.
   - **At 200,000,** it still gains 9%.

   When the hot set lives only one or two epochs, its estimate of future savings stays below
   the cost, so it mostly stops migrating.
4. The opportunity grows as phases shorten, while every real policy falls behind. The oracle
   gains 38% at 50,000 requests per phase, against 14% with a single phase, because first
   touch is wrong for more of the run. Real policies need two epochs to react to each change:
   one to see the new counts and one to copy (Figure 5). Capturing that gain needs cheaper
   migration, not a smarter trigger.
5. This model makes short phases look somewhat worse than they are. Pages switch tier only
   at the end of the epoch in which their copy finishes. §6 estimates this costs 4–7% of run
   time at 100,000–200,000 requests per phase. Without it, payback would gain about 6% at
   100,000, while count and hysteresis would still lose.

### 4.4 Sensitivity (Q3)

**Hypothesis.** I think the stall is a very sensitive parameter, since it stops all threads and every page migration pays it. With an extremely long stall, all policies should approach static placement, since moving pages is simply not worth it.

One parameter at a time on the phased trace, execution time vs. static at the same setting.
Defaults: 1/4 capacity, 250 ns, 0.5 µs stall, 8 GB/s copy, 32 GB/s link, 4 KiB pages. The full
sweep is in `results/tables.md`.

| parameter | value | count | hysteresis | payback | oracle |
|---|---|---|---|---|---|
| (defaults) | | 0.853 | 0.828 | 0.836 | 0.670 |
| local capacity / footprint | 1/16 | 1.183 | 0.816 | **0.805** | 0.699 |
| | 1/2 | 0.907 | **0.902** | 0.907 | 0.751 |
| CXL idle latency | 150 ns | 1.017 | 0.963 | **0.946** | 0.846 |
| | 600 ns | **0.635** | 0.650 | 0.641 | 0.437 |
| stall per migrated page | 0.1 µs | **0.776** | 0.790 | 0.792 | 0.670 |
| | 2 µs | 1.139 | 0.971 | **0.898** | 0.670 |
| | 5 µs | 1.713 | 1.258 | **0.933** | 0.670 |
| copy bandwidth (4 KiB) | 1 GB/s | 0.855 | **0.835** | 0.842 | 0.670 |
| | 32 GB/s | 0.853 | **0.828** | 0.836 | 0.670 |
| page size | 64 KiB | 0.811 | 0.887 | **0.769** | 0.711 |
| | 2 MiB | 0.869 | 1.000 | **0.866** | 0.837 |
| copy bandwidth (2 MiB) | 1 GB/s | **0.915** | 1.000 | 0.939 | 0.837 |
| CXL link bandwidth (2 MiB) | 4 GB/s | 1.307 | 1.000 | **0.967** | 0.776 |

![](figures/fig6_sensitivity.png)

*Figure 6. One-at-a-time sensitivity on the phased trace. Panels (e) and (f) use 2 MiB pages.*

**Observations.**

1. The stall is the most sensitive cost, as expected, because it enters the break-even count
   directly: n* grows from about 11 accesses at 0.1 µs to 533 at 5 µs.
   - **Count** goes from 22% faster than static to 71% slower over that range.
   - **Hysteresis** goes from 21% faster to 26% slower.
   - **CXL latency** acts on the same formula from the other side. At 150 ns n* is 160 and
     count loses 2%; at 600 ns every policy gains 35–37%.
2. But a long stall does not pull every policy toward static; count and hysteresis move away
   from it. Their thresholds ignore the cost, so they make the same 36,454 and 18,250
   migrations at every stall. Only payback, whose rule contains the stall, approaches static:
   it cuts its migrations from 89,074 to 450 and still gains 7% at 5 µs. A policy falls back
   to static under a high cost only if it knows the cost.
3. Migration bandwidth, which the handout stresses, barely matters at 4 KiB pages. Between 1
   and 32 GB/s results change by less than 1%, because a 4 KiB copy takes 0.5 µs and runs in
   the background. Bandwidth matters only with 2 MiB pages:
   - **A slow copy engine** makes pages arrive late. At 1 GB/s, count's gain falls from 13% to
     9% and payback's from 13% to 6%.
   - **A narrow link** saturates. On a 4 GB/s link, count's copies make it 31% slower than
     static.
4. Capacity and page size change which policy wins, not just by how much.
   - **A small local tier (1/16)** hurts count (1.183, with 196,338 migrations), while
     hysteresis and payback gain more than at the default capacity (0.816 and 0.805). When
     many pages compete for few frames, noisy promotions turn into swaps.
   - **Medium pages work best:** payback gains 23% at 64 KiB. They spread the per-page stall
     over more data without diluting hotness as much as 2 MiB pages.
   - **At 2 MiB**, hysteresis's fixed thresholds stop it from migrating at all (§5).

### 4.5 Where migration hurts

| regime | worst loss vs. static | section | why |
|---|---|---|---|
| Hot set moves every ≤ 100,000 requests | count 1.57×, hysteresis 1.18× | §4.3 | Migrated pages cool before they repay the stall |
| Stall ≥ 2 µs per page | count 1.71×, hysteresis 1.26× (at 5 µs) | §4.4 | n* rises above what most pages receive |
| No locality (uniform) | count 1.22×, recency 1.69× | §4.1 | Random count fluctuations look like heat |
| Local tier 1/16 of the footprint | count 1.18× | §4.4 | Many pages compete for few frames, so noise causes swaps |
| 2 MiB pages on a 4 GB/s link | count 1.31× | §4.4 | Copies saturate the link and delay demand accesses |
| Promote on every touch | recency 1.59–2.01×, every workload | §4.1 | The median promoted page receives 3 accesses, against n* = 53 |

The cause is the same in all six regimes: migrated pages receive fewer than n* accesses while
local, or the copies take bandwidth that demand accesses need. Pages fall short of n* when
they cool too fast, when n* is high, or when the policy cannot tell hot pages from lucky ones.

### 4.6 Hysteresis vs. payback (Q4)

**Hypothesis.** I think a policy that prices the cost will generally perform better on the metric it optimizes, on most workloads. But when a workload is too specific, the new policy may actually perform worse. Also, the objective is more often than not multi-objective, so which factors a policy considers is very important. For example, an energy-efficient policy cannot be guaranteed to beat the original one on latency.

| policy | phased, vs. static | worst result in E1–E3 | ping-pong (phased) | repaid (phased) | p99 (phased) |
|---|---|---|---|---|---|
| count | 0.852 | 1.713 (5 µs stall) | 379 | 56% | 1.65 µs |
| recency | 1.592 | 2.012 (stable) | 31,673 | 7% | 2.95 µs |
| hysteresis | **0.827** | 1.258 (5 µs stall) | 7 | 79% | 1.56 µs |
| payback | 0.835 | **1.004** (100,000-request phases) | **0** | **92%** | **1.44 µs** |

**Observations.**

1. Neither policy wins on every metric, which fits the multi-objective view in the hypothesis.
   - **Speed at the default costs:** hysteresis is 0.8–1.6% faster than payback on the
     stable, phased and scan traces, because it promotes more pages once they are hot.
   - **Safety:** payback's worst result in E1–E3 is 1.004, against 1.258 for hysteresis.
   - **Tail latency:** payback has the lowest p99 (1.44 µs on the phased trace, against
     1.56 µs).
2. Pricing the cost pays off when the costs change, not on the default machine.
   - **At a 5 µs stall,** hysteresis is 26% slower than static, while payback still gains 7%.
   - **With 2 MiB pages,** hysteresis stops migrating, while payback gains 13%.

   Fixed thresholds encode one setting of the costs, while a rule that contains the costs
   adapts to new ones.
3. Both beat the simple policies wherever migration helps, and both nearly eliminate
   thrashing: 7 and 0 ping-pong promotions, against 379 for count and 31,673 for recency. But
   a better-tuned count narrows the gap. With θ = 16 it reaches 0.832 on the phased trace and
   does not lose on the uniform trace (§4.2), although it was not tested under changed costs.
4. The concern about specific workloads also applies to tuning. Payback's horizon and the
   thresholds of count and hysteresis were chosen on these same workloads (§6), so the gaps
   between them may differ on new ones. And neither policy gets close to the oracle on the
   phased trace (16–17% against 33%). Most of that gap is the two-epoch reaction delay, which
   no trigger rule removes.

## 5. Anomalies

1. **Recency makes exactly 308,574 migrations on every workload and seed.** That is
   79 × 3,906 pages: from the second epoch on, it fills the queue to its 2 ms cap in every
   epoch (2 ms ÷ 0.512 µs per 4 KiB copy = 3,906). It asks for far more, and 460,000–820,000
   of its requests are rejected. So the cap, not the workload, sets its migration count and
   its 154 ms of stall. Count with θ ≤ 2 hits the same cap, which is why θ = 1 and θ = 2
   give identical results. *Test:* raise or remove the queue cap; recency's loss should grow
   with the cap.
2. **Hysteresis never migrates with 2 MiB pages, so its results equal static's.** With 128
   pages of 2 MiB, an average page receives about 1,560 accesses per epoch, so no local
   page's heat ever falls to the demotion threshold of 4. The local tier is full from first
   touch, so without a demotion there is no free frame and no promotion. The same effect
   nearly stops it at 64 KiB (334 migrations). *Test:* scale θ_hi and θ_lo with the mean
   accesses per page per epoch: ×16 at 64 KiB, ×512 at 2 MiB.
3. **A static placement beats every dynamic policy on the phased trace.** The static oracle
   (0.752) beats hysteresis (0.827). Each phase's hot set is small (Zipf α = 0.9). The
   hottest pages of all four phases likely fit in the local tier together, so one fixed
   placement captures 80% of accesses with no migration cost. This is a property of the
   trace. The phased result should not be read as "migration beats any static placement".
   *Test:* add the static oracle to the capacity and Zipf-skew sweeps. If this explanation is
   right, its lead over hysteresis should shrink as the local tier shrinks or the skew
   flattens.
4. **The oracle gains 13% on the uniform trace, which has no locality.** Per-epoch counts on a
   uniform trace still vary randomly around about 3 accesses per page. An oracle that knows
   the next epoch's counts and migrates for free places the pages that will be lucky, which
   raises the local fraction from 0.25 to 0.44. No real policy can predict this noise, so
   the oracle bound is loose, and looser when per-epoch counts are small. *Test:* charge the
   oracle the real stall, or compute its target from counts over several future epochs.

## 6. Limitations

* **Synthetic traces.** The workloads are generated, not captured from applications. Their
  locality is controlled and documented, but real programs mix behaviors and can change
  gradually.
* **Exact hotness.** Policies see exact per-page counts. Real systems sample with page-table
  access bits or hardware counters, which adds noise, delay and overhead of its own.
  Sampling noise would hurt count most, since its failures already come from noise.
* **Uncalibrated costs.** The loaded-latency curve, the stall per page and the copy bandwidth
  are assumptions, not measurements. Each is swept, but one at a time with the others fixed.
* **Stall model.** Every migrated page stalls all threads. Real kernels batch shootdowns and
  overlap work, so the cost per page depends on batch size. The model folds this into one
  parameter.
* **No TLB benefit from huge pages.** The page-size study captures migration cost and hotness
  dilution only. It leaves out the fewer TLB misses that large pages bring, so it
  understates their benefit.
* **Tuning on the test set.** Payback's horizon and the count and hysteresis thresholds were
  chosen by looking at results on these same workloads. Count's θ = 8 is not even its best
  value (§4.2). A held-out workload set would give a fairer comparison.
* **Simplified copies and a single tenant.** Copies do not track writes, so pages written
  during a copy are never re-copied. One application runs with no interference from other
  tenants.
* **Time compression.** See §3.5. Ratios carry over; absolute times do not.
* **End-of-epoch flip.** A page switches tier at the end of the epoch in which its copy
  completes, not when the copy completes. For the rest of that epoch:
  - a promoted page is still charged CXL latency, so its benefit is withheld;
  - a demoted page is still charged DRAM latency, so its penalty is postponed.

  The promoted page of a swap is the hotter one, so the net bias is against migration.
  `experiments/extra_checks.py` estimates its size. It records each completed copy, assumes
  accesses are spread evenly over the epoch (true for these traces), and counts the accesses
  that fall after the copy finished. Selected rows (full table in `results/extra_checks.md`):

  | requests per phase | policy | reported vs. static | withheld, share of run time | estimate with flip on completion |
  |---|---|---|---|---|
  | 100,000 | count | 1.338 | 6.6% | ≈ 1.250 |
  | | hysteresis | 1.108 | 6.7% | ≈ 1.034 |
  | | payback | 1.004 | 6.2% | ≈ 0.941 |
  | 200,000 | count | 1.085 | 4.2% | ≈ 1.039 |
  | | hysteresis | 0.963 | 4.2% | ≈ 0.922 |
  | | payback | 0.914 | 4.1% | ≈ 0.876 |
  | 1,000,000 (default) | count | 0.853 | 1.1% | ≈ 0.844 |
  | | hysteresis | 0.828 | 1.1% | ≈ 0.819 |
  | | payback | 0.836 | 1.0% | ≈ 0.828 |

  Effect on the conclusions:
  - **Unchanged:** at the default phase length the results move by about 1%, and the ranking
    of policies does not change. Count and hysteresis still lose to static when the hot set
    moves every 100,000 requests.
  - **Changed:** at 100,000 requests per phase, payback would gain about 6% instead of
    breaking even.

  This is a first-order estimate. It does not re-run the simulation with earlier flips, so
  it ignores knock-on effects on later decisions and loaded latencies. A finer model would
  flip each page when its copy completes.
* **Order within an epoch is ignored.** Placement is fixed within an epoch, policies see only
  per-epoch counts, and stalls are charged to randomly chosen requests. Shuffling the 50,000
  requests inside an epoch would therefore give the same results. The model cannot represent
  bursts shorter than an epoch (about 2 ms), or a page that is hot for part of an epoch and
  then cold.

**Failed attempts during development.**

1. **Run too short.** The first setup had a 1 GiB footprint, 2 million requests and a 1 µs
   stall. Almost no migration repaid its cost, because the whole run lasted about 70 ms of
   simulated time. Shrinking the footprint and lengthening the run restored the ratio of
   accesses per page to migration cost that defines the problem.
2. **Payback too conservative.** With H = 4, payback barely migrated on the stable trace
   (0.999). The horizon sweep in §4.2 led to H = 8.
3. **Queue-bound artifact.** With 2 MiB pages and a slow copy engine, the queue bound rejected
   every migration. It was fixed by letting an idle engine always accept one item.
4. **Payback budget rounding.** Payback's per-epoch budget rounded to zero for 2 MiB pages.
   Letting unused budget carry over fixed it (§3.3).

## 7. AI-use note

* **Tools:**
  - Claude Code (Claude Opus 5.5), to compare the suggested topics, and for the code, the
    experiments and this report;
  - a separate Claude conversation with web search, to check the references.
* **AI-generated:**
  - the simulator (`tiersim/`) and the design of the payback policy;
  - the correctness tests, the experiment, figure and supplementary-check scripts, the README
    and the proposal;
  - this report's text, tables and observations, including a first related-work section and
    reference list written from the model's memory;
  - grammar corrections to my hypotheses.
* **Done by me:**
  - wrote the hypotheses in §4; the AI corrected only their grammar, and the observations
    reply to them;
  - questioned the model until I could explain it: the difference between objects and pages
    in the workload table, how access order affects each workload, and how time and
    migrations are counted within an epoch;
  - noticed that a page keeps its old tier's latency for the rest of the epoch in which its
    copy completes. Measuring it showed a bias against migration of about 1% at the default
    phase length and 4–7% at short phases. On the AI's advice, I documented it (§6) instead
    of changing the model before the deadline;
  - had every reference and every related-work description checked against its source.
* **Modified or rejected:**
  - **Related work.** The reference check found three descriptions that the AI had written
    wrongly from memory: HeMem's cooling is triggered, not periodic; AutoTiering builds on
    NUMA balancing's hint faults; Pond used no CXL hardware. It also corrected two author
    lists and the kernel documentation citation. All are fixed in §2, §3.2 and the references.
  - **Form.** I replaced the AI's related-work table with prose, and cut its first, 13-point
    version of the §4.1 observations to five points.
  - **Scan explanation.** My questions about the workloads led to a correction of the AI's
    explanation of the scan result (§4.1).

## 8. Conclusion

* **When migration pays.** Only when first-touch placement is wrong: 15–17% faster with a
  moving hot set, at most 3% with a stable one. To repay its stall, a migrated page must
  receive about n* = n_threads·t_stall / ΔL ≈ 53 accesses while local, or 107 for a swap.
  This one number explains most of the results.
* **Stall, not copy bandwidth.** At 4 KiB pages the stall per page decides the outcome. Count
  goes from 22% faster to 71% slower than static as the stall rises from 0.1 to 5 µs. Copy
  bandwidth matters only for 2 MiB pages.
* **Thresholds.** A promotion threshold must clear both n* and the noise floor of per-epoch
  counts, about 3 accesses per page here. Thresholds tuned for one page size or one cost
  setting do not transfer.
* **Phase changes.** Hysteresis prevents ping-pong (7 ping-pong promotions, against 379 for
  count). But count and hysteresis lose when the hot set moves every 100,000 requests or
  faster, and payback only breaks even there in this model. It would gain about 6% at
  100,000 requests per phase if pages switched tier as soon as their copy finished (§6).
  The oracle's growing headroom at short phases needs cheaper migration, not a smarter
  trigger.
* **Policy choice.** Pricing the cost explicitly, as payback does, makes a policy robust: it
  is never more than 0.4% slower than static and has the lowest p99. The price is 0.8–1.6%
  of peak gain compared with hysteresis.

**Next steps.**

1. Replay real memory traces, for example from a key-value store or a graph workload.
2. Add sampled hotness with a configurable sampling rate.
3. Model batched shootdowns and Nomad-style non-exclusive promotion.
4. Choose thresholds on held-out workloads, and scale the hysteresis thresholds with page size.
5. Calibrate the latency and stall costs on a real CXL machine.

## 9. Reproduction

From the repository root:

```bash
pip install -r requirements.txt
./run_all.sh                                      # 9 tests, 344 runs, figures, tables, extra checks; < 1 min on 48 cores
python3 -m unittest discover -s tests -v          # correctness checks only
python3 experiments/run_experiments.py --only E2  # one experiment
```

Outputs:
- **Raw results:** `results/E1.csv` to `results/E4.csv`, one row per run, and
  `results/E5_timeline.json`, per epoch.
- **Defaults:** `results/config_defaults.json`.
- **All tables:** `results/tables.md`.
- **Supplementary checks:** `results/extra_checks.md`.
- **Figures:** `figures/fig1_main_exec_time.png` to `figures/fig6_sensitivity.png`.

Repeated runs are bit-identical.

## References

1. N. Agarwal and T. F. Wenisch. Thermostat: Application-transparent page management for two-tiered main memory. ASPLOS 2017.
2. S. Kannan, A. Gavrilovska, V. Gupta and K. Schwan. HeteroOS: OS design for heterogeneous memory management in datacenter. ISCA 2017.
3. Z. Yan, D. Lustig, D. Nellans and A. Bhattacharjee. Nimble page management for tiered memory systems. ASPLOS 2019.
4. A. Raybuck, T. Stamler, W. Zhang, M. Erez and S. Peter. HeMem: Scalable tiered memory management for big data applications and real NVM. SOSP 2021.
5. J. Kim, W. Choe and J. Ahn. Exploring the design space of page management for multi-tiered memory systems. USENIX ATC 2021.
6. A. Maruf, A. Ghosh, J. Bhimani, D. Campello, A. Rudoff and R. Rangaswami. MULTI-CLOCK: Dynamic tiering for hybrid memory systems. HPCA 2022.
7. H. Al Maruf et al. TPP: Transparent page placement for CXL-enabled tiered-memory. ASPLOS 2023.
8. H. Li et al. Pond: CXL-based memory pooling systems for cloud platforms. ASPLOS 2023.
9. Y. Sun et al. Demystifying CXL memory with genuine CXL-ready systems and devices. MICRO 2023.
10. T. Lee, S. K. Monga, C. Min and Y. I. Eom. Memtis: Efficient memory tiering with dynamic page classification and page size determination. SOSP 2023.
11. L. Xiang et al. Nomad: Non-exclusive memory tiering via transactional page migration. OSDI 2024.
12. M. Vuppalapati and R. Agarwal. Tiered memory management: Access latency is the key! SOSP 2024.
13. Linux kernel documentation. Documentation/admin-guide/sysctl/kernel.rst: `numa_balancing` (memory tiering mode) and `numa_balancing_promote_rate_limit_MBps`. <https://docs.kernel.org/admin-guide/sysctl/kernel.html>, accessed 11 December 2026.
