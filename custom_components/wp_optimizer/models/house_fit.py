"""The House model's fit: from a normal house, moved only as far as the measured days ask, on whole-day predictions.

Every third hour a prediction starts at the measured room temperature and runs up to 24 h ahead with the measured heat
and weather (house_model.room_step, the same steps as the plan's); the parameters are those with the smallest error over
all of them, each held to a normal house (settings: fit.house_normal) with its spread. What the data do not show stays
normal instead of taking an impossible value, and the ones that can only be positive (heat loss, wind, thermal masses,
sun) are fitted as a factor, so wind only adds heat loss and sun only gives heat. Before, the change per hour was
regressed on 11 free terms: other heat of -2.7 to +34 kW, sun that cools, and no fit with a few days of data. Tested on
the diagnostics files of 10 houses, on days left out of the fit (three of them with 60 days: the room 24 h ahead 0.146 /
0.522 / 0.288 -> 0.137 / 0.429 / 0.303 K, the heat a day needs 0.36 / 0.33 / 0.64 -> 0.34 / 0.32 / 0.38 kW). numpy; pure
(no Home Assistant)."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from ..config import CFG
from .house_model import MASS_TAU_H

_C = CFG["fit"]
NORMAL = {k: tuple(v) for k, v in _C["house_normal"].items()}   # parameter -> (a normal house, spread)
FACTOR = ("heat_loss", "thermal_mass", "mass_coupling", "sun", "wind")   # > 0: fitted as a factor (spread in ln)
HORIZON_H = _C["house_horizon_h"]
START_EVERY_H = _C["house_start_every_h"]
MIN_RUN_H = _C["house_min_run_h"]
ERROR_K = _C["house_error_k"]
LARGE_ERROR_K = _C["house_large_error_k"]
LOOP_ERROR_K = _C["loop_error_k"]
LOOP_LARGE_ERROR_K = _C["loop_large_error_k"]
_SEARCH = _C["house_search"]
_STEP = _SEARCH["slope_step"]    # of a spread: the finite difference of the Jacobian


@dataclass
class HouseData:
    """The hours as arrays (one per row, sorted by ts); ok: every input of the hour is there."""
    ts: np.ndarray
    room: np.ndarray            # °C (nan: none)
    out: np.ndarray
    heat: np.ndarray            # kW into the room (the known Other heat sources included)
    wind: np.ndarray            # km/h
    sun: np.ndarray             # W/m2: half of it now, half smoothed (SUN_TAU_H)
    cos: np.ndarray             # the 24 h wave of the internal heat gains, at the middle of the hour
    sin: np.ndarray
    mass: np.ndarray            # °C, the building mass (nan: none)
    ok: np.ndarray
    extra: np.ndarray           # (rows, sources): each learned Other heat source's column (on share, or kW at scale 1)


@dataclass
class HouseFit:
    value: dict                 # parameter -> value (NORMAL's keys)
    sd: dict                    # ... its standard error
    extra: list                 # the learned Other heat sources' values
    extra_sd: list
    r2: float                   # of the change of the room over the predictions
    hours: int                  # usable hours


def _runs(d: HouseData) -> tuple[np.ndarray, np.ndarray]:
    """The predictions' first rows and, per prediction and hour ahead, whether it can be compared (every hour up to it
    has its inputs and follows the one before, and the room reading at its end is there)."""
    n = len(d.ts)
    nxt = np.zeros(n, bool)
    nxt[:-1] = d.ok[:-1] & (np.diff(d.ts) == 3600) & np.isfinite(d.room[1:])
    k = np.flatnonzero(nxt & np.isfinite(d.room) & np.isfinite(d.mass))
    k = k[(d.ts[k] // 3600) % START_EVERY_H == 0]
    use = np.ones((len(k), HORIZON_H), bool)
    run = np.ones(len(k), bool)
    for j in range(HORIZON_H):
        i = k + j
        run = run & (i < n - 1) & nxt[np.minimum(i, n - 1)]
        use[:, j] = run
    keep = use.sum(1) >= MIN_RUN_H
    return k[keep], use[keep]


def _predict(d: HouseData, k: np.ndarray, v: dict, extra) -> np.ndarray:
    """The room temperature 1..HORIZON_H hours after each start (house_model.room_step and mass_step, all at once)."""
    n = len(d.ts)
    loss = v["heat_loss"] * (1.0 + v["wind"] * d.wind)
    gain = d.heat + v["internal_heat_gain"] + v["wave_cos"] * d.cos + v["wave_sin"] * d.sin + v["sun"] * d.sun
    if len(extra):
        gain = gain + d.extra @ np.asarray(extra)
    t, tm = d.room[k].copy(), d.mass[k].copy()
    out = np.empty((len(k), HORIZON_H))
    f = 1.0 - math.exp(-1.0 / MASS_TAU_H)
    for j in range(HORIZON_H):
        i = np.minimum(k + j, n - 1)
        t = t + (gain[i] - loss[i] * (t - d.out[i]) + v["mass_coupling"] * (tm - t)) / v["thermal_mass"]
        tm = tm + (t - tm) * f
        out[:, j] = t
    return out


def fit_house(d: HouseData, fixed: dict | None = None, extra_normal: list | None = None, loop=None) -> HouseFit | None:
    """The house from its hours; None without a usable prediction. fixed: parameters not fitted (wind 0 without wind
    readings). extra_normal: per learned Other heat source (its usual value, spread). loop: the water loop fitted along
    (fit._Loop: normal, limits, run(values) -> (heat per row, the water's errors)); d.heat then holds the known sources only."""
    fixed, extra_normal = dict(fixed or {}), list(extra_normal or [])
    d = HouseData(**{**d.__dict__, "out": np.nan_to_num(d.out), "heat": np.nan_to_num(d.heat)})
    k, use = _runs(d)
    if not len(k):
        return None
    normal = {**NORMAL, **(loop.normal if loop else {})}
    names = [n for n in normal if n not in fixed]
    limits = loop.limits if loop else {}
    ran: dict = {}                                     # the water loop's runs, per values: the house's steps reuse them
    ne = len(extra_normal)
    y = d.room[np.minimum(k[:, None] + 1 + np.arange(HORIZON_H), len(d.ts) - 1)]
    y = np.where(use, y, 0.0)
    # hourly errors of overlapping predictions are alike: an hour of the day counts as one reading of ERROR_K
    w = math.sqrt(START_EVERY_H / HORIZON_H) / ERROR_K

    def values(x) -> tuple[dict, list]:
        v = dict(fixed)
        for n, z in zip(names, x):
            m, s = normal[n]
            v[n] = m * math.exp(s * z) if n in FACTOR or n not in NORMAL else m + s * z
            if n in limits:
                v[n] = min(limits[n][1], max(limits[n][0], v[n]))
        return v, [m + s * z for (m, s), z in zip(extra_normal, x[len(names):])]

    def data_of(v) -> tuple[HouseData, np.ndarray]:
        if loop is None:
            return d, np.zeros(0)
        key = tuple(v[n] for n in loop.normal)
        if key not in ran:
            heat, water = loop.run(v)
            ran[key] = (HouseData(**{**d.__dict__, "heat": d.heat + np.array(heat)}), np.array(water))
        return ran[key]

    def residuals(x) -> np.ndarray:
        v, more = values(x)
        dv, water = data_of(v)
        with np.errstate(all="ignore"):
            e = np.where(use, _predict(dv, k, v, more) - y, 0.0)
        e = np.clip(np.nan_to_num(e, nan=1e3, posinf=1e3, neginf=-1e3), -1e3, 1e3) / LARGE_ERROR_K
        a = np.abs(e)                       # a large error (a window open, a party) counts in proportion, not squared
        e = np.where(a > 1.0, np.sign(e) * np.sqrt(np.maximum(2.0 * a - 1.0, 1.0)), e) * LARGE_ERROR_K * w
        if len(water):
            a = np.abs(water) / LOOP_LARGE_ERROR_K
            water = np.where(a > 1.0, np.sign(water) * np.sqrt(np.maximum(2.0 * a - 1.0, 1.0)),
                             water / LOOP_LARGE_ERROR_K) * LOOP_LARGE_ERROR_K
            return np.concatenate([e.ravel(), water / LOOP_ERROR_K, x])
        return np.concatenate([e.ravel(), x])

    size = len(names) + ne
    x = np.zeros(size)
    r = residuals(x)
    cost, damp = float(r @ r), _SEARCH["damping"]
    for _ in range(_SEARCH["steps"]):            # Levenberg-Marquardt from the normal house
        jac = np.stack([(residuals(x + _STEP * np.eye(size)[j]) - r) / _STEP for j in range(size)], 1)
        a, g = jac.T @ jac, jac.T @ r
        for _try in range(_SEARCH["tries"]):
            move = np.linalg.solve(a + damp * np.diag(np.diag(a)), -g)
            xn = x + np.clip(move, -_SEARCH["max_move"], _SEARCH["max_move"])
            rn = residuals(xn)
            cn = float(rn @ rn)
            if cn < cost:
                break
            damp *= 4.0
        else:
            break
        done = cost - cn < _SEARCH["tolerance"] * cost
        x, r, cost, damp = xn, rn, cn, damp / 3.0
        if done:
            break
    jac = np.stack([(residuals(x + _STEP * np.eye(size)[j]) - r) / _STEP for j in range(size)], 1)
    sdx = np.sqrt(np.maximum(np.diag(np.linalg.inv(jac.T @ jac)), 0.0))
    v, extra = values(x)
    sd = {n: 0.0 for n in fixed}
    for n, s in zip(names, sdx):
        sd[n] = float(s) * normal[n][1] * (v[n] if n in FACTOR or n not in NORMAL else 1.0)
    p = _predict(data_of(v)[0], k, v, extra)
    sse = float((((p - y) ** 2)[use]).sum())
    sst = float((((d.room[k][:, None] - y) ** 2)[use]).sum())
    return HouseFit({n: float(z) for n, z in v.items()}, sd, [float(z) for z in extra],
                    [float(s) * m[1] for s, m in zip(sdx[len(names):], extra_normal)],
                    1.0 - sse / sst if sst > 0 else 0.0, int(d.ok.sum()))
