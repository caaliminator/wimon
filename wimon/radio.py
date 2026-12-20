"""Signal estimation and access-point placement (plan-aware log-distance model, greedy vs genetic search).

The study site is the CSUCC Atheneum (university library), ground floor.  The plan shipped with the prototype is
TRACED FROM THE LAYOUT SKETCH but its dimensions are ESTIMATED, so it is still marked synthetic=1.  Replace the
estimated dimensions, wall losses and the real AP positions with measured values from the site survey and the
CSUCC network office, then tick "Plan is measured".
"""
from __future__ import annotations

import itertools
import json
import time

import numpy as np
from sklearn.ensemble import RandomForestRegressor

from . import db

GRID_M = 2.0
# Ground-truth propagation used ONLY to synthesise a survey for synthetic plans (5 GHz indoor).
TRUTH = dict(pl0=47.0, n=3.0, wall_scale=1.0, shadow_sigma=3.0, noise_sigma=2.0)


# ------------------------------------------------------------------ synthetic plans
def _wall(x1, y1, x2, y2, loss=5.0):
    return dict(x1=x1, y1=y1, x2=x2, y2=y2, loss=loss)


# CSUCC Atheneum, ground floor - ESTIMATED footprint in metres (confirm by tape/laser measurement on site).
ATHE_W, ATHE_H = 32.0, 14.0
# Wall losses in dB at 5 GHz (indicative values - refine from the survey residuals).
L_EXT, L_PART, L_GLASS, L_STACK = 10.0, 5.0, 3.0, 3.0

# Named zones of the Atheneum, traced from the layout sketch (metres, origin = north-west corner).
# (key, label, x1, y1, x2, y2)
ATHE_ZONES = [
    ("TECH", "Technical room", 0.3, 6.9, 3.3, 9.8),
    ("PWD", "PWD room", 0.3, 4.1, 3.3, 6.7),
    ("MUSEUM", "Museum", 0.3, 0.3, 8.3, 3.9),
    ("BIBLIO", "Biblioteca", 9.0, 0.3, 16.2, 3.9),
    ("ANTE", "Ante-room", 16.9, 0.3, 20.0, 3.9),
    ("QUAMS", "QUAMS", 20.0, 0.3, 25.0, 3.9),
    ("GARDEN", "Garden", 25.2, 0.3, 31.7, 3.6),
    ("GRAD", "Graduates room", 25.2, 3.6, 31.7, 9.4),
    ("LIBOFF", "Librarian office", 25.0, 9.7, 31.7, 13.7),
    ("STACKS", "Stack / stair bay", 0.3, 10.6, 6.3, 13.7),
    ("HALL", "Main reading hall", 6.5, 4.2, 24.8, 13.7),
]
# Openings on the south wall of the sketch, in metres: exit door and main entrance.
ATHE_EXIT = (8.5, 12.5)
ATHE_ENTRANCE = (19.5, 23.5)


def _box(x1, y1, x2, y2, loss, doors=()):
    """Four wall segments around a room, with optional door gaps.

    `doors` is a sequence of ("N"|"S"|"E"|"W", a, b) where a..b is the gap along that side, in metres.
    """
    sides = {"N": (x1, y1, x2, y1, "x"), "S": (x1, y2, x2, y2, "x"),
             "W": (x1, y1, x1, y2, "y"), "E": (x2, y1, x2, y2, "y")}
    gaps: dict[str, list] = {}
    for side, a, b in doors:
        gaps.setdefault(side, []).append((min(a, b), max(a, b)))
    out = []
    for side, (ax, ay, bx, by, axis) in sides.items():
        lo, hi = (ax, bx) if axis == "x" else (ay, by)
        cuts = sorted(g for g in gaps.get(side, []) if g[1] > lo and g[0] < hi)
        pos = lo
        for g0, g1 in cuts:
            if g0 > pos:
                out.append(_wall(pos, ay, g0, by, loss) if axis == "x" else _wall(ax, pos, bx, g0, loss))
            pos = max(pos, g1)
        if pos < hi:
            out.append(_wall(pos, ay, hi, by, loss) if axis == "x" else _wall(ax, pos, bx, hi, loss))
    return out


def atheneum_walls() -> list[dict]:
    """Wall segments of the Atheneum ground floor, traced from the layout sketch."""
    W, H = ATHE_W, ATHE_H
    w: list[dict] = []
    # Perimeter (concrete), with the exit door and the main entrance left open on the south wall.
    w += [_wall(0, 0, W, 0, L_EXT), _wall(0, 0, 0, H, L_EXT), _wall(W, 0, W, H, L_EXT)]
    w += [_wall(0, H, ATHE_EXIT[0], H, L_EXT), _wall(ATHE_EXIT[1], H, ATHE_ENTRANCE[0], H, L_EXT),
          _wall(ATHE_ENTRANCE[1], H, W, H, L_EXT)]
    # North range of enclosed rooms, each with a doorway onto the hall.
    w += _box(0.3, 0.3, 8.3, 3.9, L_PART, doors=[("S", 6.0, 7.2)])            # 3 Museum
    w += _box(9.0, 0.3, 16.2, 3.9, L_PART, doors=[("S", 12.0, 13.2)])         # 4 Biblioteca
    w += _box(16.9, 0.3, 20.0, 3.9, L_PART, doors=[("S", 17.6, 18.8)])        # ante-room
    w += _box(20.0, 0.3, 25.0, 3.9, L_PART, doors=[("S", 21.8, 23.0)])        # 5 QUAMS
    # East wing: garden (glazed), graduates room, librarian office.
    w += _box(25.2, 0.3, 31.7, 3.6, L_GLASS, doors=[("S", 27.5, 28.7)])       # 6 Garden
    w += _box(25.2, 3.6, 31.7, 9.4, L_PART, doors=[("W", 5.6, 6.8)])          # 7 Graduates
    w += _box(25.0, 9.7, 31.7, 13.7, L_PART, doors=[("W", 10.8, 12.0)])       # 8 Librarian office
    # West wing: PWD room and technical room (network equipment).
    w += _box(0.3, 4.1, 3.3, 6.7, L_PART, doors=[("E", 5.0, 6.0)])            # 2 PWD room
    w += _box(0.3, 6.9, 3.3, 9.8, L_PART, doors=[("E", 7.8, 8.8)])            # 1 Technical room
    # South-west stack / stair bay: open shelving rather than solid walls.
    w += [_wall(0.3, 10.6, 6.3, 10.6, L_STACK), _wall(6.3, 10.6, 6.3, 13.7, L_STACK)]
    for x in (4.4, 5.0, 5.6):
        w += [_wall(x, 10.6, x, 13.7, L_STACK)]
    # Two structural columns in the middle of the reading hall.
    for cx in (8.9, 19.3):
        w += _box(cx - 0.25, 8.05, cx + 0.25, 8.55, L_EXT)
    return w


def zone_boxes() -> list[dict]:
    """The named rooms of the Atheneum, for drawing and labelling the plan in the dashboard."""
    return [dict(key=k, label=lab, x1=x1, y1=y1, x2=x2, y2=y2)
            for k, lab, x1, y1, x2, y2 in ATHE_ZONES]


def openings() -> list[dict]:
    """Doorways on the south wall, drawn as gaps in the perimeter."""
    return [dict(label="Exit door", x1=ATHE_EXIT[0], x2=ATHE_EXIT[1], y=ATHE_H),
            dict(label="Main entrance", x1=ATHE_ENTRANCE[0], x2=ATHE_ENTRANCE[1], y=ATHE_H)]


def default_floors() -> list[dict]:
    """(building code, floor, name, W, H, aps, walls) - one floor: the CSUCC Atheneum ground floor."""
    aps = [dict(id="AP-ATH1", x=21.0, y=11.0, tx=20,
                label="Existing AP (assumed near the circulation desk - confirm with CSUCC IT)")]
    return [("ATHE", "G", "CSUCC Atheneum · ground floor", ATHE_W, ATHE_H, aps, atheneum_walls())]


def candidate_grid(W: float, H: float, step: float = 4.0, margin: float = 2.0) -> list[dict]:
    xs = np.arange(margin, W - margin + 1e-6, step); ys = np.arange(margin, H - margin + 1e-6, step)
    return [dict(id=f"C{i + 1}", x=float(x), y=float(y)) for i, (x, y) in enumerate(itertools.product(xs, ys))]


def seed_floors() -> None:
    if db.scalar("SELECT COUNT(*) FROM floors"):
        return
    bm = {b["code"]: b["id"] for b in db.q("SELECT id,code FROM buildings")}
    for code, floor, name, W, H, aps, walls in default_floors():
        if code not in bm:
            continue
        db.ex("""INSERT INTO floors(building_id,floor,name,width_m,height_m,aps,walls,candidates,truth,zones,synthetic,note)
                 VALUES(?,?,?,?,?,?,?,?,?,?,1,?)""",
              (bm[code], floor, name, W, H, json.dumps(aps), json.dumps(walls), json.dumps(candidate_grid(W, H)),
               json.dumps(TRUTH),
               json.dumps(dict(rooms=zone_boxes(), openings=openings())),
               "Layout traced from the Atheneum sketch; dimensions are ESTIMATED ("
               f"{ATHE_W:.0f} x {ATHE_H:.0f} m) and the AP position is assumed. Replace with measured "
               "values and the AP register from CSUCC IT, then tick 'Plan is measured'."))


# ------------------------------------------------------------------ geometry / propagation
def _ccw(ax, ay, bx, by, cx, cy):
    return (cy - ay) * (bx - ax) > (by - ay) * (cx - ax)


def wall_loss_matrix(px: np.ndarray, py: np.ndarray, ax: float, ay: float, walls: list[dict]) -> np.ndarray:
    """Sum of wall losses (dB) on the straight line AP -> each point."""
    tot = np.zeros(len(px))
    for w in walls:
        cx, cy, dx, dy = w["x1"], w["y1"], w["x2"], w["y2"]
        d1 = _ccw(ax, ay, cx, cy, dx, dy) != _ccw(px, py, cx, cy, dx, dy)
        d2 = _ccw(ax, ay, px, py, cx, cy) != _ccw(ax, ay, px, py, dx, dy)
        tot += np.where(d1 & d2, float(w.get("loss", 5.0)), 0.0)
    return tot


def grid_points(W: float, H: float, step: float = GRID_M):
    xs = np.arange(step / 2, W, step); ys = np.arange(step / 2, H, step)
    gx, gy = np.meshgrid(xs, ys)
    return xs, ys, gx.ravel(), gy.ravel()


def rssi_from_ap(px, py, ap, walls, p) -> np.ndarray:
    d = np.maximum(np.hypot(px - ap["x"], py - ap["y"]), 1.0)
    return ap.get("tx", 20.0) - p["pl0"] - 10 * p["n"] * np.log10(d) - p.get("wall_scale", 1.0) * wall_loss_matrix(px, py, ap["x"], ap["y"], walls)


def best_server(px, py, aps, walls, p) -> np.ndarray:
    if not aps:
        return np.full(len(px), -120.0)
    return np.max(np.stack([rssi_from_ap(px, py, a, walls, p) for a in aps]), axis=0)


# ------------------------------------------------------------------ survey
def floor_row(fid: int) -> dict:
    r = db.one("SELECT * FROM floors WHERE id=?", (fid,))
    if not r:
        raise ValueError("Unknown floor")
    for k in ("aps", "walls", "candidates", "truth", "zones"):
        r[k] = json.loads(r[k]) if r.get(k) else ([] if k != "truth" else None)
    return r


def simulate_survey(fid: int, n_points: int = 70, seed: int = 5) -> int:
    f = floor_row(fid)
    rng = np.random.default_rng(seed)
    t = f["truth"] or TRUTH
    px = rng.uniform(1, f["width_m"] - 1, n_points); py = rng.uniform(1, f["height_m"] - 1, n_points)
    r = best_server(px, py, f["aps"], f["walls"], t)
    r = r + rng.normal(0, t["shadow_sigma"], n_points) + rng.normal(0, t["noise_sigma"], n_points) * 0.5
    r = np.clip(r, -100, -20)
    db.ex("DELETE FROM survey_points WHERE floor_id=? AND source='SIMULATED'", (fid,))
    db.exmany("INSERT INTO survey_points(floor_id,x,y,rssi_dbm,source,ts) VALUES(?,?,?,?,?,?)",
              [(fid, float(px[i]), float(py[i]), float(round(r[i], 1)), "SIMULATED", time.time()) for i in range(n_points)])
    db.bump()
    return n_points


def survey(fid: int):
    rows = db.q("SELECT x,y,rssi_dbm,source FROM survey_points WHERE floor_id=?", (fid,))
    return rows, np.array([r["x"] for r in rows]), np.array([r["y"] for r in rows]), np.array([r["rssi_dbm"] for r in rows])


# ------------------------------------------------------------------ estimators
def _assign(px, py, aps, walls):
    """Strongest-AP assignment by distance + walls using unit parameters (used for fitting only)."""
    best = None
    for a in aps:
        d = np.maximum(np.hypot(px - a["x"], py - a["y"]), 1.0)
        score = 30 * np.log10(d) + wall_loss_matrix(px, py, a["x"], a["y"], walls)
        if best is None:
            best = (score, np.zeros(len(px), int), d, wall_loss_matrix(px, py, a["x"], a["y"], walls))
        else:
            m = score < best[0]
            best = (np.where(m, score, best[0]), np.where(m, aps.index(a), best[1]), np.where(m, d, best[2]),
                    np.where(m, wall_loss_matrix(px, py, a["x"], a["y"], walls), best[3]))
    return best[1], best[2], best[3]


def fit_models(f: dict, px, py, rs):
    """Fit the log-distance (no walls) and plan-aware models on survey data (tx fixed per AP)."""
    aps, walls = f["aps"], f["walls"]
    _, d, wl = _assign(px, py, aps, walls)
    tx = np.mean([a.get("tx", 20.0) for a in aps]) if aps else 20.0
    y = rs - tx
    # plain: y = -pl0 - 10 n log10 d
    A = np.column_stack([-np.ones(len(d)), -10 * np.log10(d)])
    c1, *_ = np.linalg.lstsq(A, y, rcond=None)
    plain = dict(pl0=float(c1[0]), n=float(c1[1]), wall_scale=0.0)
    # plan-aware: y = -pl0 - 10 n log10 d - k * wall_loss
    A2 = np.column_stack([-np.ones(len(d)), -10 * np.log10(d), -wl])
    c2, *_ = np.linalg.lstsq(A2, y, rcond=None)
    aware = dict(pl0=float(c2[0]), n=float(max(c2[1], 1.2)), wall_scale=float(np.clip(c2[2], 0.0, 3.0)))
    return plain, aware


def _idw(qx, qy, px, py, rs, power=2.0, k=8):
    out = np.empty(len(qx))
    for i in range(len(qx)):
        d = np.hypot(px - qx[i], py - qy[i])
        idx = np.argsort(d)[:k]
        w = 1.0 / np.maximum(d[idx], 0.5) ** power
        out[i] = np.sum(w * rs[idx]) / np.sum(w)
    return out


def _rf_features(x, y, aps, walls):
    cols = [x, y]
    if aps:
        d = np.stack([np.hypot(x - a["x"], y - a["y"]) for a in aps])
        wl = np.stack([wall_loss_matrix(x, y, a["x"], a["y"], walls) for a in aps])
        j = np.argmin(d + 0.4 * wl, axis=0)
        cols += [d[j, np.arange(len(x))], wl[j, np.arange(len(x))], d.min(axis=0), wl.min(axis=0)]
    return np.column_stack(cols)


def estimator_predictors(f, px, py, rs, seed=3):
    plain, aware = fit_models(f, px, py, rs)
    aps, walls = f["aps"], f["walls"]
    rf = RandomForestRegressor(n_estimators=150, min_samples_leaf=2, random_state=seed).fit(_rf_features(px, py, aps, walls), rs)

    def tx_shift(model):
        # fitted pl0 already absorbs tx (average); keep per-AP tx in best_server via ap['tx']
        return model
    preds = {
        "IDW (k=8, p=2)": lambda x, y: _idw(x, y, px, py, rs),
        "Log-distance (no walls)": lambda x, y: best_server(x, y, aps, walls, plain),
        "Plan-aware log-distance": lambda x, y: best_server(x, y, aps, walls, aware),
        "Random Forest": lambda x, y: rf.predict(_rf_features(x, y, aps, walls)),
    }
    return preds, dict(plain=plain, aware=aware)


def compare_estimators(fid: int, folds: int = 5, seed: int = 1) -> dict:
    f = floor_row(fid)
    rows, px, py, rs = survey(fid)
    n = len(rs)
    if n < 20:
        return {"ok": False, "error": f"Need at least 20 survey points (have {n}). Simulate or import a survey first."}
    rng = np.random.default_rng(seed)
    idx = rng.permutation(n); chunks = np.array_split(idx, folds)
    errs: dict[str, list] = {}
    for k in range(folds):
        te = chunks[k]; tr = np.concatenate([chunks[j] for j in range(folds) if j != k])
        preds, _ = estimator_predictors(f, px[tr], py[tr], rs[tr], seed)
        for name, fn in preds.items():
            errs.setdefault(name, []).extend((fn(px[te], py[te]) - rs[te]).tolist())
    table = []
    for name, e in errs.items():
        e = np.array(e)
        table.append(dict(model=name, mae=float(np.mean(np.abs(e))), rmse=float(np.sqrt(np.mean(e ** 2))), bias=float(np.mean(e))))
    table.sort(key=lambda r: r["rmse"])
    _, params = estimator_predictors(f, px, py, rs, seed)
    return dict(ok=True, n=n, folds=folds, table=table, params=params, source=sorted({r["source"] for r in rows}))


def coverage_map(fid: int, estimator: str = "Plan-aware log-distance", extra_aps: list[dict] | None = None) -> dict:
    f = floor_row(fid)
    rows, px, py, rs = survey(fid)
    xs, ys, gx, gy = grid_points(f["width_m"], f["height_m"])
    aps = f["aps"] + (extra_aps or [])
    if len(rs) >= 20:
        preds, params = estimator_predictors(f, px, py, rs)
        if extra_aps and estimator not in ("Plan-aware log-distance", "Log-distance (no walls)"):
            estimator = "Plan-aware log-distance"   # only model-based estimators can place hypothetical APs
        if estimator in preds and not extra_aps:
            z = preds[estimator](gx, gy)
        else:
            mdl = params["aware"] if estimator == "Plan-aware log-distance" else params["plain"]
            z = best_server(gx, gy, aps, f["walls"], mdl)
    else:
        estimator = "Nominal model (no survey)"
        z = best_server(gx, gy, aps, f["walls"], dict(pl0=TRUTH["pl0"], n=TRUTH["n"], wall_scale=1.0))
    tau = float(db.settings()["coverage_tau_dbm"])
    return dict(ok=True, estimator=estimator, xs=len(xs), ys=len(ys), grid=[round(float(v), 1) for v in z],
                coverage=float(np.mean(z >= tau)), tau=tau, width=f["width_m"], height=f["height_m"], step=GRID_M,
                mean_rssi=float(np.mean(z)), p10=float(np.percentile(z, 10)))


# ------------------------------------------------------------------ placement optimisation
def _fit_params_for_floor(f, px, py, rs):
    if len(rs) >= 20:
        _, aware = fit_models(f, px, py, rs)
        return aware, "fitted to survey"
    return dict(pl0=TRUTH["pl0"], n=TRUTH["n"], wall_scale=1.0), "nominal (no survey)"


def optimize(fid: int, tau: float | None = None, lam: float | None = None, kmax: int | None = None, seed: int = 0) -> dict:
    st = db.settings()
    tau = float(tau if tau is not None else st["coverage_tau_dbm"]); lam = float(lam if lam is not None else st["place_lambda"])
    kmax = int(kmax if kmax is not None else st["place_kmax"])
    f = floor_row(fid)
    rows, px, py, rs = survey(fid)
    params, ptxt = _fit_params_for_floor(f, px, py, rs)
    xs, ys, gx, gy = grid_points(f["width_m"], f["height_m"])
    cands = f["candidates"] or candidate_grid(f["width_m"], f["height_m"])
    base = best_server(gx, gy, f["aps"], f["walls"], params)
    R = np.stack([rssi_from_ap(gx, gy, dict(x=c["x"], y=c["y"], tx=20.0), f["walls"], params) for c in cands])  # (C, cells)
    cov0 = float(np.mean(base >= tau))

    def cov(sel):
        if not sel:
            return cov0
        return float(np.mean(np.maximum(base, R[list(sel)].max(axis=0)) >= tau))

    def F(sel):
        return cov(sel) - lam * len(sel)

    out = {}
    # greedy
    t0 = time.time(); sel = []; cur = F(sel)
    while len(sel) < kmax:
        gains = [(F(sel + [j]), j) for j in range(len(cands)) if j not in sel]
        if not gains:
            break
        fb, jb = max(gains)
        if fb <= cur + 1e-12:
            break
        sel.append(jb); cur = fb
    out["greedy"] = dict(sel=sel, F=F(sel), cov=cov(sel), seconds=time.time() - t0)
    # genetic algorithm
    rng = np.random.default_rng(seed); t0 = time.time()
    C = len(cands); pop_n = int(st["ga_pop"]); gens = int(st["ga_gens"])

    def repair(ch):
        on = np.flatnonzero(ch)
        if len(on) > kmax:
            drop = rng.choice(on, len(on) - kmax, replace=False); ch[drop] = 0
        return ch

    pop = []
    for _ in range(pop_n):
        ch = np.zeros(C, int); ch[rng.choice(C, rng.integers(0, kmax + 1), replace=False)] = 1; pop.append(ch)
    best, bestF, hist = None, -9, []
    for g in range(gens):
        fit = np.array([F(list(np.flatnonzero(c))) for c in pop])
        i = int(np.argmax(fit))
        if fit[i] > bestF:
            bestF, best = float(fit[i]), pop[i].copy()
        hist.append(bestF)
        newp = [best.copy()]
        while len(newp) < pop_n:
            a = max(rng.choice(pop_n, 3, replace=False), key=lambda j: fit[j]); b = max(rng.choice(pop_n, 3, replace=False), key=lambda j: fit[j])
            mask = rng.random(C) < 0.5
            child = np.where(mask, pop[a], pop[b]).copy()
            flip = rng.random(C) < 1.5 / C
            child[flip] = 1 - child[flip]
            newp.append(repair(child))
        pop = newp
    gsel = list(np.flatnonzero(best))
    out["ga"] = dict(sel=[int(j) for j in gsel], F=F(gsel), cov=cov(gsel), seconds=time.time() - t0, history=hist, pop=pop_n, gens=gens)
    # exhaustive reference when small
    from math import comb
    total = sum(comb(C, k) for k in range(1, kmax + 1))
    if total <= 60000:
        t0 = time.time(); bF, bS = F([]), []
        for k in range(1, kmax + 1):
            for comb_ in itertools.combinations(range(C), k):
                v = F(comb_)
                if v > bF:
                    bF, bS = v, list(comb_)
        out["exhaustive"] = dict(sel=bS, F=bF, cov=cov(bS), seconds=time.time() - t0, combos=total)
    # random baseline (mean of 200 random k-subsets)
    rr = [F(list(rng.choice(C, kmax, replace=False))) for _ in range(200)]
    out["random"] = dict(F=float(np.mean(rr)), cov=float(np.mean([cov(list(rng.choice(C, kmax, replace=False))) for _ in range(60)])), sel=[], seconds=0.0)
    out["none"] = dict(F=cov0, cov=cov0, sel=[], seconds=0.0)
    for k, v in out.items():
        v["sel"] = [int(j) for j in v["sel"]]
        v["aps"] = [dict(id=cands[j]["id"], x=cands[j]["x"], y=cands[j]["y"]) for j in v["sel"]]
    # check against the (simulated) ground truth propagation, if this floor is synthetic
    truth = None
    if f.get("truth"):
        t = f["truth"]
        tb = best_server(gx, gy, f["aps"], f["walls"], t)
        def tcov(sel):
            if not sel:
                return float(np.mean(tb >= tau))
            Rt = np.stack([rssi_from_ap(gx, gy, dict(x=cands[j]["x"], y=cands[j]["y"], tx=20.0), f["walls"], t) for j in sel])
            return float(np.mean(np.maximum(tb, Rt.max(axis=0)) >= tau))
        truth = dict(none=tcov([]), greedy=tcov(out["greedy"]["sel"]), ga=tcov(out["ga"]["sel"]))
    # blind-spot cells (for the map)
    return dict(ok=True, tau=tau, lam=lam, kmax=kmax, params=params, params_note=ptxt, candidates=cands, results=out,
                cells=int(len(gx)), truth_check=truth, synthetic=bool(f["synthetic"]), n_survey=int(len(rs)))
