#!/usr/bin/env python3
"""Turn results/*.csv into figures/*.png and results/tables.md."""
import csv
import json
import os
import statistics as st
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RES, FIG = os.path.join(ROOT, "results"), os.path.join(ROOT, "figures")
sys.path.insert(0, ROOT)

# ---- palette (reference light palette, fixed entity -> color mapping) ----
SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
POL = {  # policy: (label, color, marker, linestyle)
    "payback":       ("payback (proposed)", "#2a78d6", "o", "-"),
    "count":         ("count",              "#eb6834", "s", "-"),
    "recency":       ("recency",            "#1baf7a", "^", "-"),
    "hysteresis":    ("hysteresis",         "#eda100", "D", "-"),
    "static-oracle": ("static oracle",      MUTED,     "v", "--"),
    "oracle":        ("oracle (bound)",     INK2,      "x", "--"),
}
WL = {"stable": ("stable", "#e87ba4", "o"), "phased": ("phased", "#008300", "s"),
      "uniform": ("uniform", "#6250d6", "^"), "scan": ("scan", "#e34948", "D")}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8.5,
    "axes.facecolor": SURFACE, "figure.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "axes.titlesize": 9,
    "axes.titlecolor": INK, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "text.color": INK, "xtick.color": MUTED, "ytick.color": MUTED,
    "xtick.labelcolor": INK2, "ytick.labelcolor": INK2,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.6,
    "legend.frameon": False, "legend.fontsize": 8, "lines.linewidth": 1.6,
    "lines.markersize": 5.5, "lines.markeredgewidth": 0.0,
})


def load(name):
    with open(os.path.join(RES, name)) as f:
        return list(csv.DictReader(f))


def save(fig, name):
    os.makedirs(FIG, exist_ok=True)
    fig.savefig(os.path.join(FIG, name + ".png"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("wrote figures/" + name + ".png")


def ref_line(ax, y=1.0, text="static = 1.0", side="right"):
    ax.axhline(y, color=INK2, lw=0.9, ls=(0, (4, 3)), zorder=1)
    x, ha, dx = (1.0, "right", -2) if side == "right" else (0.0, "left", 2)
    ax.annotate(text, xy=(x, y), xycoords=("axes fraction", "data"), xytext=(dx, 3),
                textcoords="offset points", ha=ha, va="bottom", color=INK2, fontsize=7.5)


def line(ax, x, y, pol, **kw):
    lab, col, mk, ls = POL[pol]
    edge = (col, 1.3) if mk == "x" else (SURFACE, 0.8)
    ax.plot(x, y, color=col, marker=mk, ls=ls, label=lab,
            markeredgecolor=edge[0], markeredgewidth=edge[1], **kw)


# ------------------------------------------------------------------ E1
def fig_main():
    rows = load("E1.csv")
    g = defaultdict(list)
    for r in rows:
        g[(r["workload"], r["policy"])].append(r)
    wls = ["stable", "phased", "scan", "uniform"]
    pols = ["static-oracle", "count", "recency", "hysteresis", "payback", "oracle"]

    def norm(w, p, key="exec_time_ms"):
        base = {r["seed"]: float(r[key]) for r in g[(w, "static")]}
        v = [float(r[key]) / base[r["seed"]] for r in g[(w, p)]]
        return st.mean(v), min(v), max(v)

    fig, ax = plt.subplots(figsize=(7.0, 2.8))
    width = 0.135
    for i, p in enumerate(pols):
        xs = [k + (i - (len(pols) - 1) / 2) * width for k in range(len(wls))]
        ys = [norm(w, p)[0] for w in wls]
        lab, col, _, _ = POL[p]
        hatch = "////" if p in ("static-oracle", "oracle") else None
        ax.bar(xs, ys, width, color=col if not hatch else SURFACE, edgecolor=col if hatch else SURFACE,
               linewidth=1.0 if not hatch else 0.8, hatch=hatch, label=lab, zorder=2)
        if p == "payback":
            for x, y in zip(xs, ys):
                ax.annotate(f"{y:.2f}", (x, y), xytext=(0, 2), textcoords="offset points",
                            ha="center", va="bottom", fontsize=7, color=INK)
        if p == "recency":
            for x, y in zip(xs, ys):
                ax.annotate(f"{y:.2f}", (x, y), xytext=(0, 2), textcoords="offset points",
                            ha="center", va="bottom", fontsize=7, color=INK2)
    ref_line(ax, side="left")
    ax.set_xticks(range(len(wls)))
    ax.set_xticklabels([f"{w}" for w in wls], color=INK)
    ax.tick_params(axis="x", length=0)
    ax.set_ylabel("Execution time vs. static")
    ax.set_ylim(0, 2.25)
    ax.legend(ncol=6, loc="upper left", bbox_to_anchor=(0, 1.16), handlelength=1.2,
              columnspacing=1.0)
    save(fig, "fig1_main_exec_time")

    # ---- tail latency and payback share
    fig, axs = plt.subplots(1, 2, figsize=(7.0, 2.6), gridspec_kw={"wspace": 0.28})
    dyn = ["count", "recency", "hysteresis", "payback"]
    width = 0.17
    ax = axs[0]
    for i, p in enumerate(["static"] + dyn):
        xs = [k + (i - 2) * width for k in range(len(wls))]
        ys = [st.mean(float(r["req_p99_ns"]) for r in g[(w, p)]) / 1000 for w in wls]
        col = POL[p][1] if p in POL else "#c3c2b7"
        ax.bar(xs, ys, width, color=col, edgecolor=SURFACE, linewidth=1.0, zorder=2,
               label=POL[p][0] if p in POL else "static")
    ax.set_xticks(range(len(wls)))
    ax.set_xticklabels(wls, color=INK)
    ax.tick_params(axis="x", length=0)
    ax.set_ylabel("p99 request latency (µs)")
    ax.set_title("(a) Tail latency")
    ax.legend(ncol=5, loc="upper left", bbox_to_anchor=(0, 1.25), handlelength=1.0,
              columnspacing=0.8)
    ax = axs[1]
    for i, p in enumerate(dyn):
        xs = [k + (i - 1.5) * width for k in range(len(wls))]
        ys = []
        for w in wls:
            v = [float(r["frac_promotions_repaid"]) for r in g[(w, p)]
                 if r["frac_promotions_repaid"] not in ("nan", "")]
            ys.append(100 * st.mean(v) if v else 0.0)
            if not v:
                ax.annotate("none", (xs[len(ys) - 1], 0), xytext=(0, 2), textcoords="offset points",
                            ha="center", va="bottom", fontsize=6.5, color=INK2, rotation=90)
        ax.bar(xs, ys, width, color=POL[p][1], edgecolor=SURFACE, linewidth=1.0, zorder=2)
    ax.set_xticks(range(len(wls)))
    ax.set_xticklabels(wls, color=INK)
    ax.tick_params(axis="x", length=0)
    ax.set_ylim(0, 100)
    ax.set_ylabel("Promotions that repaid (%)")
    ax.set_title("(b) Promotions whose savings repaid the stall")
    save(fig, "fig2_tail_and_payoff")


# ------------------------------------------------------------------ E2
def fig_phase():
    rows = load("E2.csv")
    d = {(int(r["phase_reqs"]), r["policy"]): float(r["exec_time_ms"]) for r in rows}
    Ls = sorted({k[0] for k in d})
    fig, ax = plt.subplots(figsize=(4.6, 2.9))
    ax.axhspan(1.0, 2.2, color="#f0efec", zorder=0)
    ax.text(0.02, 0.97, "migration hurts", transform=ax.transAxes, ha="left", va="top",
            color=INK2, fontsize=7.5)
    for p in ["recency", "count", "hysteresis", "payback", "oracle"]:
        line(ax, Ls, [d[(L, p)] / d[(L, "static")] for L in Ls], p, zorder=3)
    ref_line(ax)
    ax.set_xscale("log")
    ax.set_xticks(Ls)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v/1e6:g}M" if v >= 1e6 else f"{v/1e3:g}K"))
    ax.minorticks_off()
    ax.set_xlabel("Requests per phase (hot set moves after each phase)")
    ax.set_ylabel("Execution time vs. static")
    ax.set_ylim(0.55, 2.1)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), ncol=1, fontsize=7.5)
    save(fig, "fig4_phase_length")


# ------------------------------------------------------------------ E3
def fig_sens():
    rows = load("E3.csv")
    d = {(r["param"], float(r["value"]), r["policy"]): r for r in rows}
    panels = [
        ("local_capacity_ratio", "(a) Local capacity\nas share of footprint", lambda v: f"1/{round(1/v)}", True),
        ("lat_remote_ns", "(b) CXL idle latency\n(ns)", lambda v: f"{v:g}", False),
        ("mig_stall_ns", "(c) Stall per migrated page\n(µs)", lambda v: f"{v/1000:g}", True),
        ("page_size", "(d) Page size\n(bytes)", lambda v: {4096: "4K", 65536: "64K", 2097152: "2M"}[int(v)], True),
        ("mig_bw_GBps@2MiB", "(e) Copy bandwidth (GB/s)\n2 MiB pages", lambda v: f"{v:g}", True),
        ("bw_remote_GBps@2MiB", "(f) CXL link bandwidth (GB/s)\n2 MiB pages", lambda v: f"{v:g}", True),
    ]
    fig, axs = plt.subplots(2, 3, figsize=(7.2, 5.0), gridspec_kw={"hspace": 0.62, "wspace": 0.3})
    for ax, (param, title, fmt, logx) in zip(axs.ravel(), panels):
        vals = sorted({k[1] for k in d if k[0] == param})
        ax.axhspan(1.0, 1.8, color="#f0efec", zorder=0)
        for p in ["count", "hysteresis", "payback", "oracle"]:
            ys = [float(d[(param, v, p)]["exec_time_ms"]) / float(d[(param, v, "static")]["exec_time_ms"])
                  for v in vals]
            line(ax, vals, ys, p, zorder=3)
        ax.axhline(1.0, color=INK2, lw=0.9, ls=(0, (4, 3)), zorder=1)
        if logx:
            ax.set_xscale("log")
        ax.set_xticks(vals)
        ax.set_xticklabels([fmt(v) for v in vals])
        ax.minorticks_off()
        ax.set_ylim(0.4, 1.8)
        ax.grid(axis="x", visible=False)
        ax.set_title(title, fontsize=8)
    axs[0, 0].set_ylabel("Execution time vs. static")
    axs[1, 0].set_ylabel("Execution time vs. static")
    handles, labels = axs[0, 0].get_legend_handles_labels()
    fig.legend(handles, labels, ncol=4, loc="upper left", bbox_to_anchor=(0.07, 1.03))
    fig.text(0.075, 0.955, "Phased workload. Above the dashed line (shaded), the policy is slower than static.",
             color=INK2, fontsize=7.5)
    save(fig, "fig6_sensitivity")


# ------------------------------------------------------------------ E4
def fig_threshold():
    rows = load("E4.csv")
    base = {r["workload"]: float(r["exec_time_ms"]) for r in rows if r["knob"] == "static"}
    fig, axs = plt.subplots(1, 3, figsize=(7.2, 2.5), gridspec_kw={"wspace": 0.35})
    for w in ["stable", "phased", "uniform"]:
        lab, col, mk = WL[w]
        sub = [r for r in rows if r["workload"] == w and r["knob"] == "count_theta"]
        xs = [float(r["value"]) for r in sub]
        axs[0].plot(xs, [float(r["exec_time_ms"]) / base[w] for r in sub], color=col, marker=mk,
                    label=lab, markeredgecolor=SURFACE, markeredgewidth=0.8)
        rep = [(float(r["value"]), 100 * float(r["frac_promotions_repaid"])) for r in sub
               if r["frac_promotions_repaid"] not in ("nan", "")]
        axs[1].plot([a for a, _ in rep], [b for _, b in rep], color=col, marker=mk, label=lab,
                    markeredgecolor=SURFACE, markeredgewidth=0.8)
        sub = [r for r in rows if r["workload"] == w and r["knob"] == "payback_horizon"]
        axs[2].plot([float(r["value"]) for r in sub],
                    [float(r["exec_time_ms"]) / base[w] for r in sub], color=col, marker=mk,
                    label=lab, markeredgecolor=SURFACE, markeredgewidth=0.8)
    for i, ax in enumerate(axs):
        ax.set_xscale("log", base=2)
        ax.set_xticks([1, 2, 4, 8, 16, 32, 64] if i < 2 else [1, 2, 4, 8, 16, 32])
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
        ax.minorticks_off()
        ax.grid(axis="x", visible=False)
    for ax in (axs[0], axs[2]):
        ax.axhline(1.0, color=INK2, lw=0.9, ls=(0, (4, 3)))
        ax.set_ylabel("Execution time vs. static")
    axs[0].set_title("(a) count: threshold", fontsize=8)
    axs[0].set_xlabel("Accesses per epoch to promote")
    axs[1].set_title("(b) count: promotions repaid", fontsize=8)
    axs[1].set_xlabel("Accesses per epoch to promote")
    axs[1].set_ylabel("Repaid (%)")
    axs[1].set_ylim(0, 100)
    axs[2].set_title("(c) payback: horizon", fontsize=8)
    axs[2].set_xlabel("Horizon (epochs)")
    axs[1].legend(loc="lower right")
    save(fig, "fig3_threshold")


# ------------------------------------------------------------------ E5
def fig_timeline():
    with open(os.path.join(RES, "E5_timeline.json")) as f:
        tl = json.load(f)
    defaults = json.load(open(os.path.join(RES, "config_defaults.json")))
    E = defaults["sim"]["epoch_reqs"]
    phase = defaults["workload"]["phase_reqs"]
    n = len(tl["static"]["local_frac"])
    x = [(i + 1) * E / 1e6 for i in range(n)]
    fig, axs = plt.subplots(2, 1, figsize=(7.0, 4.3), sharex=True, gridspec_kw={"hspace": 0.42})
    ax = axs[0]
    ax.plot(x, tl["static"]["local_frac"], color="#b5b3ab", lw=2.2, label="static")
    for p in ["oracle", "count", "hysteresis", "payback"]:
        lab, col, _, ls = POL[p]
        ax.plot(x, tl[p]["local_frac"], color=col, ls=(0, (1.5, 1.5)) if p == "oracle" else ls,
                label=lab, lw=1.4)
    ax.set_ylabel("Local access fraction")
    ax.set_ylim(0, 1)
    ax.legend(ncol=5, loc="lower left", bbox_to_anchor=(0, 1.0))
    ax = axs[1]
    for p in ["recency", "count", "hysteresis", "payback"]:
        lab, col, _, ls = POL[p]
        ax.plot(x, [max(m, 0.8) for m in tl[p]["migrations"]], color=col, label=lab, lw=1.4)
    ax.set_yscale("log")
    ax.set_ylim(0.8, 2e4)
    ax.set_ylabel("Pages migrated per epoch")
    ax.set_xlabel("Requests (millions); vertical dotted lines mark phase changes")
    ax.legend(ncol=4, loc="lower left", bbox_to_anchor=(0, 1.0))
    for a in axs:
        for b in range(phase, int(x[-1] * 1e6), phase):
            a.axvline(b / 1e6, color=MUTED, lw=0.8, ls=":")
        a.grid(axis="x", visible=False)
    save(fig, "fig5_timeline")


# ------------------------------------------------------------------ tables
def tables():
    from tiersim import WorkloadConfig, generate_trace
    from tiersim.workloads import describe
    out = ["# Result tables (generated by experiments/make_figures.py)\n"]
    out.append("## Workloads (seed 7)\n")
    out.append("| Workload | Requests | Accesses | Pages touched | Share of accesses to hottest 10% of pages | hottest 25% (4 KiB) | hottest 25% (2 MiB) |")
    out.append("|---|---|---|---|---|---|---|")
    for k in ["stable", "phased", "scan", "uniform"]:
        cfg = WorkloadConfig(kind=k)
        tr = generate_trace(cfg)
        d, d2 = describe(cfg, tr), describe(cfg, tr, 2 << 20)
        out.append(f"| {k} | {d['requests']:,} | {d['accesses']:,} | {d['pages_touched']:,} of {d['pages']:,} | "
                   f"{100*d['access_share_hottest_10pct_pages']:.0f}% | {100*d['access_share_hottest_25pct_pages']:.0f}% | "
                   f"{100*d2['access_share_hottest_25pct_pages']:.0f}% |")
    rows = load("E1.csv")
    g = defaultdict(list)
    for r in rows:
        g[(r["workload"], r["policy"])].append(r)
    out.append("\n## Main comparison (E1, mean of 3 workload seeds)\n")
    out.append("| Workload | Policy | Exec time vs static | Seed range | Local fraction | Migrations | Ping-pong | Repaid | Migration share of CXL bytes | p50 (ns) | p95 (ns) | p99 (ns) |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for w in ["stable", "phased", "scan", "uniform"]:
        base = {r["seed"]: float(r["exec_time_ms"]) for r in g[(w, "static")]}
        for p in ["static", "static-oracle", "count", "recency", "hysteresis", "payback", "oracle"]:
            rs = g[(w, p)]
            n = [float(r["exec_time_ms"]) / base[r["seed"]] for r in rs]
            f = lambda k: st.mean(float(r[k]) for r in rs)  # noqa: E731
            rep = [float(r["frac_promotions_repaid"]) for r in rs if r["frac_promotions_repaid"] not in ("nan", "")]
            out.append(f"| {w} | {p} | {st.mean(n):.3f} | {min(n):.3f}-{max(n):.3f} | {f('local_frac'):.3f} | "
                       f"{f('migrations'):,.0f} | {f('pingpong_promotions'):,.0f} | "
                       f"{(100*st.mean(rep)):.0f}% | {100*f('mig_share_of_cxl_bytes'):.0f}% | "
                       f"{f('req_p50_ns'):.0f} | {f('req_p95_ns'):.0f} | {f('req_p99_ns'):.0f} |"
                       if rep else
                       f"| {w} | {p} | {st.mean(n):.3f} | {min(n):.3f}-{max(n):.3f} | {f('local_frac'):.3f} | "
                       f"{f('migrations'):,.0f} | {f('pingpong_promotions'):,.0f} | - | "
                       f"{100*f('mig_share_of_cxl_bytes'):.0f}% | {f('req_p50_ns'):.0f} | {f('req_p95_ns'):.0f} | {f('req_p99_ns'):.0f} |")
    d = defaultdict(dict)
    for r in load("E2.csv"):
        d[int(r["phase_reqs"])][r["policy"]] = float(r["exec_time_ms"])
    out.append("\n## Phase length sweep (E2): execution time vs static\n")
    pols = ["count", "recency", "hysteresis", "payback", "oracle"]
    out.append("| Requests per phase | " + " | ".join(pols) + " |")
    out.append("|---" * (len(pols) + 1) + "|")
    for L in sorted(d):
        out.append(f"| {L:,} | " + " | ".join(f"{d[L][p]/d[L]['static']:.3f}" for p in pols) + " |")
    e3 = defaultdict(dict)
    for r in load("E3.csv"):
        e3[(r["param"], float(r["value"]))][r["policy"]] = r
    out.append("\n## Sensitivity (E3, phased workload): execution time vs static, migrations in brackets\n")
    pols = ["count", "hysteresis", "payback", "oracle"]
    out.append("| Parameter | Value | " + " | ".join(pols) + " |")
    out.append("|---" * (len(pols) + 2) + "|")
    for (param, v), dd in e3.items():
        b = float(dd["static"]["exec_time_ms"])
        out.append(f"| {param} | {v:g} | " + " | ".join(
            f"{float(dd[p]['exec_time_ms'])/b:.3f} [{int(dd[p]['migrations']):,}]" for p in pols) + " |")
    e4 = load("E4.csv")
    base = {r["workload"]: float(r["exec_time_ms"]) for r in e4 if r["knob"] == "static"}
    out.append("\n## Threshold and horizon (E4): execution time vs static, promotions repaid in brackets\n")
    out.append("| Workload | Knob | Value | Exec vs static | Repaid |")
    out.append("|---|---|---|---|---|")
    for r in e4:
        if r["knob"] == "static":
            continue
        rep = r["frac_promotions_repaid"]
        rep = "-" if rep in ("nan", "") else f"{100*float(rep):.0f}%"
        out.append(f"| {r['workload']} | {r['knob']} | {r['value']} | {float(r['exec_time_ms'])/base[r['workload']]:.3f} | {rep} |")
    with open(os.path.join(RES, "tables.md"), "w") as f:
        f.write("\n".join(out) + "\n")
    print("wrote results/tables.md")


if __name__ == "__main__":
    fig_main()
    fig_phase()
    fig_sens()
    fig_threshold()
    fig_timeline()
    tables()
