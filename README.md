# Page Migration in Heterogeneous Memory

ECSE 4320/6320 Advanced Computer Systems, Track B, Suggested Topic 3. Author: Yidi Hao.

A trace-driven simulator of a two-tier memory system, with fast but small local DRAM and slower, larger CXL-attached memory. It measures when page migration repays its cost, by comparing static placement with four dynamic migration policies on four synthetic workloads.

- **Report**, including the AI-use note in Section 7: [REPORT.md](REPORT.md)
- **Proposal:** [PROPOSAL.md](PROPOSAL.md)

## Reproduce

Requires Python 3.9+ with numpy and matplotlib (tested with Python 3.9.25, numpy 2.0.2, matplotlib 3.9.4).

```bash
pip install -r requirements.txt
./run_all.sh
```

`run_all.sh` runs the 9 correctness tests, the 344 simulation runs, the figures and tables, and the supplementary checks. It takes about 16 CPU-minutes, or under 1 minute on 48 cores. The simulator is deterministic, so a rerun rewrites `results/` and `figures/` with identical files.

Each step can also be run on its own:

```bash
python3 -m unittest discover -s tests -v          # correctness checks
python3 experiments/run_experiments.py            # all experiments -> results/
python3 experiments/run_experiments.py --only E2  # one experiment
python3 experiments/make_figures.py               # figures/ and results/tables.md
python3 experiments/extra_checks.py               # results/extra_checks.md
```

## Layout

| Path | Contents |
|---|---|
| `tiersim/config.py` | Every parameter and its default value |
| `tiersim/workloads.py` | Trace generators: stable, phased, scan, uniform |
| `tiersim/policies.py` | static, static-oracle, count, recency, hysteresis, payback, oracle |
| `tiersim/sim.py` | Epoch-based timing model, migration queue, metrics |
| `tests/test_sim.py` | Conservation, Little's law, closed-form and hand-calculated checks |
| `experiments/run_experiments.py` | Experiments E1 to E5, run in parallel |
| `experiments/make_figures.py` | Figures and result tables |
| `experiments/extra_checks.py` | Supplementary checks cited in the report: first-touch fill, per-epoch counts, scan effect, end-of-epoch flip delay |
| `results/E1.csv` to `results/E4.csv` | Raw results: one row per run, every metric |
| `results/E5_timeline.json` | Per-epoch local fraction, migrations and epoch time for Figure 5 |
| `results/config_defaults.json` | The default parameters used for every run |
| `results/tables.md` | Every result table, generated from the raw results |
| `results/extra_checks.md` | Output of the supplementary checks |
| `figures/` | The six figures in the report |

## Experiments

| ID | Question | Raw output | In the report |
|---|---|---|---|
| E1 | How do the policies compare on four workloads? | `results/E1.csv` | §4.1, Figures 1 and 2 |
| E2 | How fast can the hot set move before migration stops paying off? | `results/E2.csv` | §4.3, Figure 4 |
| E3 | How do capacity, CXL latency, migration cost, page size and bandwidth change the answer? | `results/E3.csv` | §4.4, Figure 6 |
| E4 | How hot must a page be before migrating it pays off? | `results/E4.csv` | §4.2, Figure 3 |
| E5 | What happens epoch by epoch around a phase change? | `results/E5_timeline.json` | §4.3, Figure 5 |
