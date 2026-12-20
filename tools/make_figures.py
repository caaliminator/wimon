"""Generate the three manuscript figures as vector PDFs from the framework's own data and models.

    set WIMON_DB=<copy of experiment.db>      (the script only reads; use a copy to keep the original untouched)
    python tools/make_figures.py [output_dir]  (default: figures/)

Fig. 1  architecture diagram (drawn with matplotlib patches)
Fig. 2  Atheneum ground-floor plan, plotted from the floor model in wimon/radio.py and the node layout in wimon/db.py
Fig. 3  estimated best-server RSSI before/after the greedy recommendation, from the fitted plan-aware model

Coverage percentages printed on Fig. 3 are computed on the 2-m optimisation grid (radio.coverage_map), exactly as in
Table V; the finer 0.2-m mesh is used for display only.  Requires matplotlib (not needed by the framework itself).
"""
from __future__ import annotations

import os
import sys

import numpy as np

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

from wimon import db, radio

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"],
    "mathtext.fontset": "stix", "font.size": 8, "axes.labelsize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7,
    "legend.fontsize": 7, "pdf.fonttype": 42, "axes.linewidth": 0.6, "xtick.major.width": 0.6,
    "ytick.major.width": 0.6, "savefig.dpi": 600,
})
COL_W, TEXT_W = 3.5, 7.16            # IEEE two-column widths in inches
NODE_C, AP_C, SRV_C, STAR_C = "#b2312a", "#1f7a3a", "#2b4c7e", "#1f3fbf"
GUIDE = ("Greedy recommendation on the primary survey (experiment_results.json): "
         "C8 (10, 6) and C23 (30, 6)")
GREEDY = [dict(id="C8", x=10.0, y=6.0, tx=20.0), dict(id="C23", x=30.0, y=6.0, tx=20.0)]


# ---------------------------------------------------------------- Fig. 1
def _box(ax, x, y, w, h, text, dashed=False, bold_first=False, fc="white", fs=7.5):
    ax.add_patch(Rectangle((x, y), w, h, fill=True, fc=fc, ec="black", lw=0.6, ls=(0, (3, 2)) if dashed else "-"))
    lines = text.split("\n")
    if bold_first and len(lines) > 1:
        ax.text(x + w / 2, y + h / 2, lines[0], ha="center", va="bottom", fontsize=fs, fontweight="bold")
        ax.text(x + w / 2, y + h / 2, "\n".join(lines[1:]), ha="center", va="top", fontsize=fs - 0.5)
    else:
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs,
                fontweight="bold" if bold_first else "normal", linespacing=1.1)


def _arrow(ax, x0, y0, x1, y1, text=None, both=False, tx=0.0, ty=0.0, dashed=False):
    ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                arrowprops=dict(arrowstyle="<|-|>" if both else "-|>", lw=0.6, color="black", mutation_scale=6,
                                shrinkA=0, shrinkB=0, ls=(0, (3, 2)) if dashed else "-"))
    if text:
        ax.text((x0 + x1) / 2 + tx, (y0 + y1) / 2 + ty, text, ha="center", va="center", fontsize=6.5,
                style="italic", bbox=dict(fc="white", ec="none", pad=0.4))


def fig_architecture(path):
    W, H = COL_W, 2.30
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, W); ax.set_ylim(0, H); ax.axis("off")
    # client-side nodes: designed, not yet deployed (dashed)
    ax.text(0.50, 2.20, "ESP32-C5 nodes (planned)", ha="center", va="center", fontsize=7.5, fontweight="bold")
    ys = (1.76, 1.42, 1.08)
    for y, t in zip(ys, ("N1: reading hall", "N2: east wing", "N3: west wing")):
        _box(ax, 0.05, y, 0.90, 0.27, t, dashed=True)
    _box(ax, 1.08, 1.40, 0.40, 0.48, "AP")
    _box(ax, 1.58, 1.40, 0.38, 0.65, "LAN")
    for y in ys:
        _arrow(ax, 0.95, y + 0.135, 1.08, 1.64)
    ax.text(1.12, 1.97, "Wi-Fi", ha="center", va="center", fontsize=6.5, style="italic")
    _arrow(ax, 1.48, 1.64, 1.58, 1.64)
    # analysis server
    sx, sw = 2.06, 1.39
    ax.add_patch(Rectangle((sx, 0.05), sw, 2.22, fill=False, ec="black", lw=0.9))
    ax.text(sx + sw / 2, 2.16, "Analysis server (wired PC)", ha="center", va="center", fontsize=7.5, fontweight="bold")
    bx, bw, bh = sx + 0.07, sw - 0.14, 0.27
    rows = [("Wired reference test", 1.76), ("Ingestion and database", 1.45),
            ("Anomaly detection: fixed\nthresholds, z-score, IForest", 1.14),
            ("Forecasting: seasonal\nnaive, RF, GB", 0.83),
            ("Estimation and placement:\nplan-aware, greedy/GA/exh.", 0.52), ("Dashboard (IT office)", 0.13)]
    for t, y in rows[:5]:
        _box(ax, bx, y, bw, bh, t, fs=7)
    _box(ax, bx, 0.13, bw, 0.30, rows[5][0], fs=7)
    _arrow(ax, 1.96, 1.895, bx, 1.895, both=True)      # wired reference test over the LAN
    _arrow(ax, 1.96, 1.64, bx, 1.64)                   # node records into the database
    # synthetic testbed used in this study (replaces node data and the site survey)
    _box(ax, 0.05, 0.13, 1.60, 0.46, "Synthetic testbed (this study)\n12-week telemetry, 70-point survey",
         bold_first=True, fc="#f2f2f2", dashed=True)
    ax.plot([1.65, 2.00, 2.00], [0.36, 0.36, 1.51], color="black", lw=0.6, ls=(0, (3, 2)))
    ax.annotate("", xy=(bx, 1.51), xytext=(2.00, 1.51),
                arrowprops=dict(arrowstyle="-|>", lw=0.6, color="black", mutation_scale=6, shrinkA=0, shrinkB=0,
                                ls=(0, (3, 2))))
    fig.savefig(path, bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)


# ---------------------------------------------------------------- floor drawing shared by Figs. 2 and 3
def _draw_walls(ax, f, color="black", scale=1.0):
    for w in f["walls"]:
        loss = float(w.get("loss", 5.0))
        lw = (1.3 if loss >= 10 else 0.8 if loss >= 5 else 0.45) * scale
        ax.plot([w["x1"], w["x2"]], [w["y1"], w["y2"]], color=color if loss >= 5 else "0.35", lw=lw,
                solid_capstyle="butt", zorder=3)


def _plan_axes(ax, f):
    ax.set_xlim(0, f["width_m"]); ax.set_ylim(f["height_m"], 0); ax.set_aspect("equal")
    ax.set_xlabel("x (m)", labelpad=1); ax.set_ylabel("y (m)", labelpad=1)
    ax.set_xticks(range(0, int(f["width_m"]) + 1, 5)); ax.set_yticks(range(0, int(f["height_m"]) + 1, 2))
    ax.tick_params(length=2, pad=1)


def fig_plan(path, f):
    fig, ax = plt.subplots(figsize=(TEXT_W, 1.90))
    zones = (f.get("zones") or {}).get("rooms", radio.zone_boxes())
    for z in zones:
        if z["key"] != "HALL":
            ax.add_patch(Rectangle((z["x1"], z["y1"]), z["x2"] - z["x1"], z["y2"] - z["y1"], fc="#eef3ee", ec="none", zorder=1))
    LAB = {"STACKS": ("Stacks", 2.2, 12.6), "GRAD": ("Graduates room", None, 4.35),
           "LIBOFF": ("Librarian office", None, 12.4), "TECH": ("Tech.", None, 7.45),
           "PWD": ("PWD", None, 5.4), "ANTE": ("Ante-\nroom", None, 1.05), "HALL": (None, 15.5, 4.9)}
    for z in zones:
        lab, cx, cy = LAB.get(z["key"], (None, None, None))
        lab = lab or z["label"]
        cx = cx if cx is not None else (z["x1"] + z["x2"]) / 2
        cy = cy if cy is not None else (1.05 if z["y1"] < 1 else (z["y1"] + z["y2"]) / 2)
        ax.text(cx, cy, lab, ha="center", va="center", fontsize=6, color="#2f4f2f", zorder=4, linespacing=0.95)
    _draw_walls(ax, f)
    for o in (f.get("zones") or {}).get("openings", radio.openings()):
        ax.plot([o["x1"], o["x2"]], [o["y"], o["y"]], color="#c07a12", lw=2.0, zorder=4, solid_capstyle="butt")
        ax.text((o["x1"] + o["x2"]) / 2, o["y"] - 0.45, o["label"], ha="center", va="center", fontsize=6.5,
                color="#8a5a0c", zorder=4)
    c = f["candidates"]
    ax.scatter([p["x"] for p in c], [p["y"] for p in c], s=5, color="0.55", zorder=5)
    for a in f["aps"]:
        ax.scatter([a["x"]], [a["y"]], marker="^", s=42, color=AP_C, zorder=6)
        ax.text(a["x"] + 0.55, a["y"] + 0.05, a["id"], ha="left", va="center", fontsize=6.5, color=AP_C, zorder=6)
    for nid, (x, y) in db.NODE_PLAN_XY.items():
        if nid.startswith("N"):
            ax.scatter([x], [y], s=34, color=NODE_C, zorder=6)
            dx = -1.35 if nid == "N2" else 0.0; dy = 0.0 if nid == "N2" else 0.8
            ax.text(x + dx, y + dy, nid, ha="center", va="center", fontsize=7, color=NODE_C, fontweight="bold", zorder=6)
        else:
            ax.scatter([x], [y], marker="s", s=30, color=SRV_C, zorder=6)
            ax.text(x, y + 0.92, nid, ha="center", va="center", fontsize=6, color=SRV_C, fontweight="bold", zorder=6)
    _plan_axes(ax, f)
    handles = [Line2D([], [], ls="", marker="o", ms=4.5, color=NODE_C, label="Sensing node (planned)"),
               Line2D([], [], ls="", marker="s", ms=4, color=SRV_C, label="Analysis server"),
               Line2D([], [], ls="", marker="^", ms=5, color=AP_C, label="Existing AP (assumed)"),
               Line2D([], [], ls="", marker="o", ms=2, color="0.55", label="Candidate AP position"),
               Line2D([], [], ls="", marker="s", ms=4, mfc="none", mec="black", label="Structural column"),
               Line2D([], [], color="black", lw=1.3, label="Exterior wall (10 dB)"),
               Line2D([], [], color="black", lw=0.8, label="Partition (5 dB)"),
               Line2D([], [], color="0.35", lw=0.45, label="Glazing/shelving (3 dB)")]
    ax.legend(handles=handles, loc="center left", bbox_to_anchor=(1.01, 0.5), frameon=False, handlelength=1.6,
              borderaxespad=0.2, labelspacing=0.45)
    fig.savefig(path, bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)


# ---------------------------------------------------------------- Fig. 3
def fig_coverage(path, fid, f):
    _, px, py, rs = radio.survey(fid)
    _, params = radio.estimator_predictors(f, px, py, rs)
    aware = params["aware"]
    cov_a = radio.coverage_map(fid)["coverage"]
    cov_b = radio.coverage_map(fid, extra_aps=GREEDY)["coverage"]
    tau = float(db.settings()["coverage_tau_dbm"])
    step = 0.2
    xs = np.arange(step / 2, f["width_m"], step); ys = np.arange(step / 2, f["height_m"], step)
    gx, gy = np.meshgrid(xs, ys)
    za = radio.best_server(gx.ravel(), gy.ravel(), f["aps"], f["walls"], aware).reshape(gx.shape)
    zb = radio.best_server(gx.ravel(), gy.ravel(), f["aps"] + GREEDY, f["walls"], aware).reshape(gx.shape)
    vmin, vmax = -85, -45
    fig, axs = plt.subplots(1, 2, figsize=(TEXT_W, 1.68), layout="constrained")
    for ax, z, cov, extra, ttl in ((axs[0], za, cov_a, [], "(a) Existing AP"),
                                   (axs[1], zb, cov_b, GREEDY, "(b) After two greedy-selected APs")):
        im = ax.imshow(z, extent=(0, f["width_m"], f["height_m"], 0), cmap="RdYlGn", vmin=vmin, vmax=vmax,
                       interpolation="bilinear", zorder=0)
        ax.contour(gx, gy, z, levels=[tau], colors="black", linewidths=0.7, linestyles="--", zorder=2)
        _draw_walls(ax, f, scale=0.8)
        for a in f["aps"]:
            ax.scatter([a["x"]], [a["y"]], marker="^", s=40, facecolor="white", edgecolor="black", lw=0.7, zorder=6)
        for a in extra:
            ax.scatter([a["x"]], [a["y"]], marker="*", s=70, facecolor=STAR_C, edgecolor="white", lw=0.5, zorder=6)
        _plan_axes(ax, f)
        ax.set_title(f"{ttl}: estimated coverage {100 * cov:.1f}%", fontsize=7.5, pad=3)
    cb = fig.colorbar(im, ax=axs, shrink=0.95, pad=0.01, aspect=18)
    cb.set_label("Estimated best-server RSSI (dBm)", fontsize=7); cb.ax.tick_params(labelsize=6.5, length=2)
    handles = [Line2D([], [], ls="", marker="^", ms=5, mfc="white", mec="black", label="Existing AP"),
               Line2D([], [], ls="", marker="*", ms=7, mfc=STAR_C, mec="white", label="Added AP"),
               Line2D([], [], color="black", lw=0.7, ls="--", label="$-70$ dBm contour")]
    fig.legend(handles=handles, loc="outside lower center", ncol=3, fontsize=7, frameon=False, handlelength=1.6,
               columnspacing=2.0, borderaxespad=0.0)
    fig.savefig(path, bbox_inches="tight", pad_inches=0.01)
    plt.close(fig)
    return cov_a, cov_b


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "figures")
    os.makedirs(out, exist_ok=True)
    fid = db.q("SELECT id FROM floors")[0]["id"]
    f = radio.floor_row(fid)
    fig_architecture(os.path.join(out, "fig1_architecture.pdf"))
    fig_plan(os.path.join(out, "fig2_atheneum_plan.pdf"), f)
    ca, cb = fig_coverage(os.path.join(out, "fig3_coverage.pdf"), fid, f)
    print(f"written to {out}; coverage on the 2-m grid: before {100 * ca:.1f}%, after {100 * cb:.1f}% ({GUIDE})")


if __name__ == "__main__":
    main()
