"""The Cycle model as the build uses it (v9d): v9c with switches, for a grid of variants in one round.

The R32 cycle of v9/v9b/v9c (see their docstrings) with every option a flag, stored in the parameter set so one
function (power) evaluates any variant:
  (no free flow scale: the refrigerant flow is displacement × the Series' rps per HeishaMon Hz (compressor_rps_per_hz,
   1.0: Panasonic's Hz are revolutions per second); the fitted hzs was removed, owner 15 Dec 2026)
  --free kv,ks       the speed losses (η_vol −= kv·(f/50)², η_is −= ks·(f/50)²); else 0
  --fan-slope s      fan rpm per Hz above 20 Hz: rpm(f) = fan_r20 + s·(f − 20) (+ fan_ta·(7 − Ta)), cap 900;
                     s = 0 uses the rated-points curve of v9c
  --fan-r20, --fan-ta, --fan-exp   the fan curve's 20 Hz speed, outdoor term (rpm/K) and the coil exponent
  --b, --split       the load approach (K at 5 kW) and its evaporator share
  --free ki          frost on the coil lowers its air flow: g_eff = g / (1 + ki·frost g/kg)
  --free kv1         a linear speed loss on η_vol (kv1·f/50) next to the quadratic one
  --free kl          leakage: η_vol −= kl·(50/f)·(r − 1)/3 (a fixed leak flow is a larger share at low speed)
  --free ks1         a linear speed loss on η_is (ks1·f/50)
  --free r0          the pressure ratio at which η_is peaks: η_is = e0 − e1·(ln r − ln r0)² (default r0 = 3, the form's
                     fixed peak until 13 Dec 2026; bounds 2.0–4.5). A fixed-geometry compressor has its best ratio
                     (valve and flow losses dominate the small work at low r, leakage and heat transfer at high r);
                     symmetric in ln r because the losses scale with the ratio, not the pressure difference
  --fix khr=V        peak efficiency falls above 60 Hz: η_is −= e0·khr·((f − 60)/30)² for f > 60 (khr = the relative
                     drop at 90 Hz; GMCC maps: flat 30–60 Hz, −5..−15 % at 90 Hz)
  --e1-rel LO,HI     the curvature relative to the peak, e1/e0, bounded (GMCC maps: 0.11–0.14 at 30–60 Hz)
  --w-voleff W       soft anchor: W·Σ ln(η_vol / map)² at the VOL_EFF_CHECK points (R32: GMCC, ratio 6.75)
  --free ua          condenser as a heat exchanger: Tc from the outlet, the return and a fitted UA (kW/K) with the
                     water's log-mean temperature difference, instead of outlet + 3 K + b·q/xref·(1 − split)
  --free kcu         motor/inverter copper loss ∝ torque² (∝ I²): + kcu·(50·P_shaft/f)² kW (P_shaft kW at f Hz)
  --fix kcut=1       the copper loss × ρ_Cu(T_winding) = 1 + 0.0039·(T_discharge − 80 °C) (winding ≈ discharge
                     temperature in a high-side shell)
  --pf-range LO,HI   bounds of pf, the speed-proportional iron/friction loss (kW at 50 Hz)
  --fix frte=D / --free frte   frost keyed to the fin surface Te + D (K) instead of the air-side coil surface
  --free ts0         frost ramp position: the deposit counts from coil surface ts0 °C (ramp form: min(1, (ts0 − Ts)/fw))
  --free ush         compressor shell heat loss (kW/K) to the outdoor air: ush·(T_discharge − Ta), lost from the heat;
                     a fixed loss, so a larger share at low speed and high discharge temperature
  --free sub_b,sub_e T-CAP subcooler bypass (ADR-0010 challenger): its share of the liquid and its effectiveness
                     (suction_sh); off unless both are freed
  --free ksc         subcooling shrinking at high condensing temperature (flash gas): liquid + ksc·(Tc − 40) K
  --free kleak       internal leakage discharge → suction, independent of speed (orifice: ṁ_leak ∝ √(ρ_dis·Δp));
                     kleak = the leak as a share of the 50 Hz swept mass flow at Te 0 / Tc 40 °C. Capacity on the
                     net flow, power on the gross flow (the leaked gas is compressed again); default 0 = no leak;
                     capped at LEAK_CAP (15 %) of the gross flow at 30 Hz, pressure ratio 7 (Te −10 °C)
  --free pf          mechanical friction: + pf·(f/50) kW on the compressor input
  --speed auto       the speed-loss form is a fitting option: every form in SPEED_OPTIONS is fitted leave-one-Model-out
                     (each Model held out once, scored on its electricity), the form with the lowest mean held-out
                     error wins and is fitted on all points (selection on public data only; 4 processes)
  --speed all        every speed-loss term free at once, each pulled to 0 by a ridge penalty --ridge·(term/scale)²
  --pin-min-above T  pin KEYMARK min-load points to min_hz only where the outdoor temperature is above T (°C): in the
                     cold Panasonic raises the minimum frequency, so a lowest setting there is not min_hz; colder
                     min-load points are fitted as ordinary points (frequency solved, checked against the range)
  --model-offset     one additive electricity per Model (kW, fitted; the 5J's offset fixed at 0): the bigger Models
                     run the same compressor with a faster fan setting / bigger pump share, KEYMARK shows them 2-12 %
                     higher at the same minimum-load heat
  --model-fan        a fan speed scale per Model instead of the free offset (5J fixed 1, the others fitted): the bigger
                     Models set the fan faster at the same compressor frequency; the scale multiplies rpm(f), so it
                     raises the fan power (∝ rpm³) and the coil air flow (g ∝ rpm^fan_exp) together
  --free fan0        the fan input at 520 rpm (kW; default 0.020 assumed): free, shared by the Series
  --pin-plaus R      pin a KEYMARK min-load point only if its heat is at most R x the lowest min-load heat of the loaded
                     Models at that outdoor temperature (a lowest setting must look like one: the 9J's +2 C point at
                     4.86 kW against the Series' 2.3 kW is a load-matching point the min-load rule mislabelled)
  --cool             also fit the Panasonic cooling capacity tables (service manual §21.3, 12 points per Model: outdoor
                     16/25/35/43 °C, water out 7/14/18 °C, capacity IQ and input IP): the same compressor run backwards,
                     evaporating in the plate exchanger (Te = Tw − 3 − b·x·(1−split)), condensing in the air coil (dry:
                     q_cond = g_eff·1006·(Ts − Ta), Tc = Ts + 2 + b·x·split), no defrost; the fan at the cooling speed
                     (the heating curve × the Model's cooling / heating rated rpm: 650/520, 670/560, 700/670); frequency solved, only the minimum checked
  --w-cool W         weight of a cooling point against a heating point (default 1)
  --cv-range LO,HI   bounds of the clearance (volumetric) loss cv: the physical range of a rolling-piston rotary
                     compressor's re-expansion loss (default 0.01,0.045, the fit limit for every Series, 13 Dec 2026;
                     rounds before then passed their own range)
  --free wl          a constant electromechanical loss W_loss (kW) while the compressor runs (Jin & Spitler 2002:
                     W = W_loss + W_isentropic / η); with --fix e1=0 the efficiency is constant as in their model
  --free kq          a loss ∝ the compressor power squared (drive / motor I²R losses): W += kq · W²
  --free sh          the suction superheat (K; default 5) fitted, as Jin & Spitler do
  --free b / split   the heat exchanger approach scale / its split over evaporator and condenser fitted
  --weight-climate C energy weighting of the table points: average | colder | warmer (EN 14825 bin hours × heat
                     demand ∝ 16 − Tj; each bin's energy goes to the nearest outdoor temperature with points of that
                     Model, shared over those points; mean weight 1). Hz/limit penalties stay unweighted.
  --weight-floor F   minimum weight as a fraction of the mean weight (default 0)
  --w-part P         extra factor on Keymark part-load / minimum points (kmod, kmin) before normalising (default 1)
  --sc-mode M        liquid leaving the condenser: fixed (tc − 3 K, default) | ret (min(tc − 1, T_return + asc): the
                     subcooling reaches down to the return water; --free asc fits the approach, default 2 K) | lin
                     (tc − 3 − kdt·(ΔT − 5); --free kdt) | eps (T_return + (1 − eps)·(tc − T_return); --free eps) |
                     rettw (T_return + asc + a1·(T_flow − 35); --free asc,a1). Table return temperatures: Panasonic ΔT 5 K; Keymark points at
                     the EN 14511 rated flow rate (ΔT 5 K for the W35 application, 8 K for W55) scaled with heat.
  --sources S        fit on: all (default) | keymark | panasonic (the scores still cover every point)
  --pan-flow F       the Panasonic table points' water flow (the manuals do not state it): dt5 (each point at ΔT 5 K,
                     default) | rated (one fixed flow for all points: the rated A7/W35 heat at ΔT 5 K, as KEYMARK)
  --dedupe           drop the 9J Keymark points identical to a 7J point (Panasonic declared the colder and warmer
                     climates of WH-MDC07J3E5 and WH-MDC09J3E5 with the same values: 64/64 and 52/52 in the CSVs)
  --pan-nofrost      the Panasonic table points without the defrost loss (tables as clean-coil figures)
  --pin-max M        full-load points computed AT the maximum frequency (heat and electricity compared, like the
                     minimum points): none (default) | 5j-low (the 5J Panasonic points W25-W35 at the 5J's known
                     maximum from the Model file) | all (every Panasonic point and every Keymark point with heat
                     < 0.9 x building load; 5J at its known maximum, 7J/9J at fitted maxima fm_<model>_c/m/w for
                     outdoor <= -7 / -7..5 / >= 5 C; with --free kw,t0 the maximum drops in the cold at high water
                     temperature: − kw·max(0, Tw − 35)·max(0, t0 − Ta); --free tdis: a discharge-temperature cap,
                     not usable with this closed-form cycle: its discharge temperatures run to 200-580 C at W55 in
                     the cold) | below: as all, but only the Panasonic cells below 0.98 x the nominal capacity (the
                     tables cap the capacity at nominal; a capped cell is not at the maximum)
  --free pfac        with --pin-max: the frequency at the maximum lowered until the electricity is at most
                     230 V x X x pfac (X: the service manual's Total Running Current Control, heating: 5J 11 A,
                     7J/9J 15 A; pfac: power factor and the share of the current outside the compressor/fan)
  --max-steps file   with --pin-max: the maximum from the Model files' frequency_max_steps (flat between the steps,
                     as the integration uses them) where known; the unknown bands fitted (fm_<model>_<band>)
  --pin-max-models M,M  pin at the maximum only the cells of these Models (default: all)
  --tmin T           fit only the points at outdoor >= T (all points still scored; the others as held_cold)
  --with-25          also the Panasonic +25 C row
  --fix n=v,...      fix a base parameter (cv, e0, e1, g, d) at a value: it is not fitted
  --holdout-model M  fit without Model M's points; M is scored as the held-out Model (leave-one-Model-out)
  --pmax             the Model's maximum electrical input (service manual PAPAMY2003034CE: 5J 12 A / 2.59 kW, 7J 17 A /
                     3.71 kW, 9J 17 A / 3.83 kW): Panasonic caps the frequency on current, so a point's model input may
                     not exceed it (penalty); the points at the cap are counted in the summary
  --skip-low-maxhz   no upper frequency penalty where the Model file's max_hz_confidence is "low" (7J/9J: one
                     unconfirmed report each)
Fitted always: cv, e0, e1, g, d (plus the --free ones). Output as v9c (models/<name>.json, _units.md).
"""
import argparse
from collections import defaultdict
import json
import functools
import math
import os
import random
import time

from . import cycle as v9
from . import fan_curve as v9c
from . import props as PX
from .. import aux_loads as AUX

CW_LPM = 4.186 / 60.0          # kW per (l/min · K): water's heat capacity per flow

SC, SH = v9.SC, v9.SH     # V, HZS, DS and the refrigerant: the Series' (apply_series); states: props.py (CoolProp)
BASE = ('cv', 'e0', 'e1', 'g', 'd')
OPT = {'pmax': False, 'skip_low': False}
SPEED_OPTIONS = {'none': '', 'ks': 'ks', 'ks1': 'ks1', 'kvks': 'kv,ks', 'kv1ks': 'kv1,ks', 'klks': 'kl,ks',
                 'klkvks': 'kl,kv,ks', 'pf': 'pf', 'klpf': 'kl,pf'}
SPEED_TERMS = ('kv', 'kv1', 'kl', 'ks', 'ks1', 'pf')
SPEED_SCALE = {'kv': 0.05, 'kv1': 0.05, 'kl': 0.05, 'ks': 0.05, 'ks1': 0.05, 'pf': 0.05}
START = {**{'fan_sc': 1.0, 'ue': 0.8, 'fw': 3.0, 'dpow': 1.0, 'dt0': 1.0, 'dtw': 8.0, 'pfac': 1.0, 'kw': 0.08, 't0': 0.0, 'tdis': 105.0, 'fm_MDC07J3E5_c': 75.0, 'fm_MDC07J3E5_m': 60.0, 'fm_MDC07J3E5_w': 55.0, 'fm_MDC09J3E5_c': 85.0, 'fm_MDC09J3E5_m': 65.0, 'fm_MDC09J3E5_w': 68.0, 'eps': 0.7, 'a1': 0.0, 'asc': 2.0, 'kdt': 0.3, 'wl': 0.05, 'sub_b': 0.1, 'sub_e': 0.5, 'kq': 0.03, 'sh': 5.0, 'b': 3.0, 'split': 0.5, 'fan0': 0.03, 'fs_MDC07J3E5': 1.1, 'fs_MDC09J3E5': 1.2}, 'kl': 0.02, 'kleak': 0.03, 'r0': 3.0, 'ua': 2.0, 'kcu': 0.01, 'ts0': 0.0, 'ush': 0.002, 'ksc': 0.1, 'frte': 3.0, 'ks1': 0.03, 'pf': 0.02, 'ki': 0.3, 'kv1': 0.03, 'cv0': 0.1, 'cv': 0.04, 'e0': 0.80, 'e1': 0.30, 'g': 0.45, 'd': 0.2, 'kv': 0.03, 'ks': 0.05, 'mat': 1.0, 'mal': 0.16, 'mwl': 1.0, 'mvic': 1.0, 'mad': 1.0}
STEP = {**{'fan_sc': 0.1, 'ue': 0.2, 'fw': 1.0, 'dpow': 0.3, 'dt0': 2.0, 'dtw': 2.0, 'pfac': 0.05, 'kw': 0.03, 't0': 3.0, 'tdis': 8.0, 'fm_MDC07J3E5_c': 6.0, 'fm_MDC07J3E5_m': 6.0, 'fm_MDC07J3E5_w': 6.0, 'fm_MDC09J3E5_c': 6.0, 'fm_MDC09J3E5_m': 6.0, 'fm_MDC09J3E5_w': 6.0, 'eps': 0.15, 'a1': 0.05, 'asc': 1.0, 'kdt': 0.2, 'wl': 0.03, 'sub_b': 0.05, 'sub_e': 0.2, 'kq': 0.03, 'sh': 2.0, 'b': 1.0, 'split': 0.15, 'fan0': 0.015, 'fs_MDC07J3E5': 0.1, 'fs_MDC09J3E5': 0.1}, 'kl': 0.02, 'kleak': 0.03, 'r0': 0.5, 'ua': 0.5, 'kcu': 0.01, 'ts0': 1.0, 'ush': 0.002, 'ksc': 0.1, 'frte': 1.0, 'ks1': 0.03, 'pf': 0.02, 'ki': 0.2, 'kv1': 0.03, 'cv0': 0.03, 'cv': 0.02, 'e0': 0.05, 'e1': 0.1, 'g': 0.15, 'd': 0.05, 'kv': 0.04, 'ks': 0.04, 'mat': 0.5, 'mal': 0.05, 'mwl': 0.4, 'mvic': 0.04, 'mad': 0.5}
LEGACY_FAN_TIE = ('MDC07J3E5', 'MDC09J3E5')    # parameter sets from before --fan-tie-models (SVA rounds): the 9J on the 7J
FM_START_UNKNOWN = 70.0                          # Hz: the fitted maximum's start where the Model file knows none
PER_MODEL = ('fs_', 'off_', 'fm_')             # parameter prefixes that belong to one Model (fs_<code>, off_<code>, fm_<code>_<band>)


def apply_series(series: str) -> dict:
    """Fit and evaluate for this Series: its refrigerant, displacement, rps per Hz, datasheet anchor and fan curve
    (cycle.use_series, from the Series file). Call before load_points / power / fit."""
    return v9.use_series(series)


def series_of(models) -> str:
    return v9.series_of(models)


def fan_tie_pair(par) -> tuple:
    """(A, B) of --fan-tie-models: B's fan scale is A's × fan_tie."""
    pr = par.get('fan_tie_pair')
    return tuple(pr) if pr else LEGACY_FAN_TIE


def model_of(name: str) -> str | None:
    """The Model a per-Model parameter belongs to (fs_X, off_X, fm_X_c → X), else None (a shared parameter)."""
    for pre in PER_MODEL:
        if name.startswith(pre):
            rest = name[len(pre):]
            return rest.rsplit('_', 1)[0] if pre == 'fm_' else rest
    return None


def start_step(name: str, models) -> tuple[float, float]:
    """Start value and first simplex step of a fitted parameter: START / STEP where listed (the J's tuned values),
    else for a per-Model parameter of any Model: fan scale = 1.0 when the Series file has a fan_curve, else its rated
    fan speed / the reference Model's (the first of --models; Model files fan_rated_rpm; 1.0 when unknown), maximum frequency = the Model's highest frequency
    limit, offset 0.02 kW; else 0.02."""
    if name in START:
        return START[name], STEP.get(name, 0.02)
    m = model_of(name)
    if name.startswith('fs_') and v9.FAN_FROM_SERIES:
        return 1.0, 0.1                              # the Series' fan curve gives each Model's speed over the frequency
    if name.startswith('fs_') and models:
        r, r0 = _hv(m, 'fan_rated_rpm'), _hv(models[0], 'fan_rated_rpm')
        sc = float(r) / float(r0) if r and r0 else 1.0
        return min(1.8, max(0.7, sc)), 0.1
    if name.startswith('fm_'):
        try:
            known = [mx for _o, _mn, mx in v9.read_model(m)[1] if mx is not None]
        except (OSError, IndexError, ValueError):
            known = []
        return (max(known), 6.0) if known else (FM_START_UNKNOWN, 12.0)   # no known maximum: a neutral start, a wide step
    return 0.02, STEP.get(name, 0.02)


def coil_airflow(model: str) -> float | None:
    """m³/s at 520 rpm of a Model's coil: its Model file's constants.coil_airflow_520rpm_m3_per_s, else its Series'."""
    from .. import core
    HC = core.load_module('hardware_config')
    m = _models().get(model) or {}
    c = HC.constants(m).get('coil_airflow_520rpm_m3_per_s')
    if c is None:
        c = HC.constants(HC.load_series().get(m.get('series')) or {}).get('coil_airflow_520rpm_m3_per_s')
    return float(c) if c else None


def airflow_scales(models) -> dict:
    """--model-airflow: air_<model> = the Model's coil air flow per rpm / the reference Model's (the first of
    --models), from the Model and Series files (the L 9: 74 m³/min at 560 rpm against the 05/07's 45 at 440, 51 at 490).
    Scales the coil's effective air flow only; the fan power stays with the rpm."""
    a0 = coil_airflow(models[0])
    return {'air_' + m: coil_airflow(m) / a0 for m in models if a0 and coil_airflow(m)}


def base_split(base: dict, base_models, models, free: set, fixed: dict) -> tuple[set, dict]:
    """--base: one more Model of a fitted Series. Every parameter of the base set is fixed (the Series' shared ones and
    the base Models' own); free stay only the per-Model parameters of the new Models (fan scale with --model-fan,
    offset with --model-offset, fm_ when listed in --free)."""
    new = [m for m in models if m not in base_models]
    if not new:
        raise SystemExit('--base: every Model of --models is already in the base set')
    free = {n for n in free if model_of(n) in new}
    if not free:
        raise SystemExit('--base: nothing to fit (use --model-fan and/or --model-offset for the new Model)')
    fixed = {**fixed, **{k: v for k, v in base.items() if k not in free}}
    if fixed.get('fan_tie') and fan_tie_pair(fixed)[1] in new and 'fs_' + fan_tie_pair(fixed)[1] in free:
        fixed['fan_tie'] = 0.0                       # the new Model gets its own fan scale (the base Models are not tied)
    fixed['_fixed'] = tuple(sorted(set(fixed.get('_fixed', ())) | set(BASE)))
    return free, fixed


# ---- the hardware values of a Model: its Model file (tools/modelbuild/hw/hardware/models, sourced; ADR-0004)
@functools.lru_cache(maxsize=None)

def load_params(fn: str) -> dict:
    """The parameter set of a fit result file (studies/params/*.json: its "params")."""
    par = json.load(open(fn))['params']
    if isinstance(par.get('cv_range'), list):
        par['cv_range'] = tuple(par['cv_range'])
    return par

_MODELS = {'stamp': None, 'checked': 0.0, 'models': None}
_MODELS_RECHECK_S = 2.0       # look for changed hardware files at most this often


def _hw_stamp() -> tuple:
    """Every file under hw/hardware and hw/data with its mtime and size: what load_models reads."""
    from .. import core
    out = []
    for d in (core.HARDWARE, os.path.join(core.HW_DIR, 'data')):
        for dp, _dn, fs in os.walk(d):
            for f in fs:
                st = os.stat(os.path.join(dp, f))
                out.append((dp, f, st.st_mtime_ns, st.st_size))
    return tuple(sorted(out))


def _models() -> dict:
    """The Model files with their public data (hardware_config.load_models), cached: they were read again a few times
    per point and evaluation (minutes per scoring). The cache is checked against the files' mtimes and sizes at most
    every _MODELS_RECHECK_S seconds and reloaded when one changed; callers only read it."""
    now = time.monotonic()
    if _MODELS['models'] is None or now - _MODELS['checked'] >= _MODELS_RECHECK_S:
        stamp = _hw_stamp()
        if _MODELS['models'] is None or stamp != _MODELS['stamp']:
            from .. import core
            _MODELS['models'] = core.load_module('hardware_config').load_models()
            _MODELS['stamp'] = stamp
        _MODELS['checked'] = now
    return _MODELS['models']


def _hv(model, key):
    e = (_models().get(model) or {}).get(key)
    return e.get('value') if isinstance(e, dict) else e


@functools.lru_cache(maxsize=None)
def cool_fan_ratio(model) -> float:
    """The outdoor fan's cooling / heating speed (Model file fan_cooling_rpm / fan_rated_rpm); 1.25 when unknown."""
    c, h = _hv(model, 'fan_cooling_rpm'), _hv(model, 'fan_rated_rpm')
    return float(c) / float(h) if c and h else 1.25


@functools.lru_cache(maxsize=None)
def current_limit_a(model):
    """The Total Running Current Control threshold in heating, A (Model file current_limit_a); None when unknown."""
    v = _hv(model, 'current_limit_a')
    return None if v is None else float(v)


def cooling_points(model) -> list:
    """The service manual's cooling capacity table (Model file cooling_table): (outdoor °C, water °C, W, W)."""
    return [(r['outdoor_c'], r['water_c'], r['heat_w'], r['elec_w'])
            for r in ((_models().get(model) or {}).get('cooling_table') or {}).get('points') or []]


def cert_a2w35(model):
    """Panasonic's EN 14511 A2/W35 declaration (heat kW, COP) from the Model file; None when not there."""
    q, c = _hv(model, 'en14511_a2w35_heat_kw'), _hv(model, 'en14511_a2w35_cop')
    return (float(q), float(c)) if q is not None and c is not None else None


def km_excluded(model, x) -> bool:
    """A KEYMARK point the Model file excludes from the fit (keymark_exclusions: climate and application, with the
    reason; ADR-0010)."""
    for r in (_models().get(model) or {}).get('keymark_exclusions') or []:
        if x.get('climate') == r.get('climate') and x.get('application') == r.get('application'):
            return True
    return False


def km_fix(model, ta, tw):
    """The corrected COP of a KEYMARK point with a data-entry slip (Model file keymark_corrections); None: none."""
    for r in ((_models().get(model) or {}).get('keymark_corrections') or {}).get('points') or []:
        if round(r['outdoor_c']) == ta and round(r['water_c']) == tw:
            return float(r['cop'])
    return None


def rpm(par, f, ta, model=None):
    if par.get('fan_slope', 0.0) > 0:
        r = par['fan_r20'] + par['fan_slope'] * (f - 20.0)
    else:
        r = v9c.rpm(f) * par.get('fan_sc', 1.0)     # --free fan_sc: one factor on the Series' fan curve
    sc = par.get('fs_' + (model or ''), 1.0)
    if par.get('fan_tie'):                             # --fan-tie R --fan-tie-models A,B: B's fan scale = A's × R (one fan)
        a_, b_ = fan_tie_pair(par)
        if model == b_:
            sc = par.get('fs_' + a_, 1.0) * par['fan_tie']
    return min(1100.0, max(250.0, (r + par.get('fan_ta', 0.0) * (7.0 - ta)) * sc))


def _state(par, te, tc, f):
    pc = PX.psat(tc)
    r = pc / PX.psat(te)
    s2 = (f / 50.0) ** 2
    # η_vol's ratio term: the default 1 − cv·(r^(1/1.15) − 1); --etav-form lin: 1 − cv0 − cv·(r − 1), flat enough for
    # a rated 0.88 near r 3.5 and a map's 0.86-0.88 at r 6.75 at the same time (13 Dec 2026)
    lead = par.get('cv0', 0.0) + par['cv'] * (r - 1) if par.get('etav_form') == 'lin' else par['cv'] * (r ** (1 / 1.15) - 1)
    etav = max(0.15, 1 - lead - par.get('kv', 0.0) * s2 - par.get('kv1', 0.0) * f / 50.0
               - par.get('kl', 0.0) * (50.0 / max(f, 5.0)) * (r - 1) / 3)
    etai = max(0.2, par['e0'] - par['e1'] * (math.log(r) - math.log(par.get('r0', 3.0))) ** 2
               - par['e0'] * par.get('khr', 0.0) * (max(0.0, f - 60.0) / 30.0) ** 2 - par.get('ks', 0.0) * s2
               - par.get('ks1', 0.0) * f / 50.0)
    return pc, etav, etai


def _leak(par, te, tc, f, rho_suc):
    """The internal leak (--free kleak) as a share of the swept volume flow at f: ṁ_leak = kleak · ṁ_swept(50 Hz, Te 0,
    Tc 40) · √(ρ_dis·Δp / (ρ_dis·Δp)_ref), ρ_dis ≈ saturated vapour at Tc; 0 without kleak."""
    k = par.get('kleak', 0.0)
    if not k:
        return 0.0
    ref = PX.rho_v(40.0) * (PX.psat(40.0) - PX.psat(0.0))
    return k * (50.0 / max(f, 5.0)) * (PX.rho_v(0.0) / rho_suc) * math.sqrt(max(0.0, PX.rho_v(tc) * (PX.psat(tc) - PX.psat(te))) / ref)


LEAK_CAP = (0.15, 30.0, 7.0, -10.0)      # the leak's cap: share of the gross flow at f Hz, pressure ratio r, Te °C
_TC_R: dict = {}


def leak_cap(par) -> float:
    """The largest kleak whose leak is LEAK_CAP[0] of the gross flow at LEAK_CAP[1] Hz, ratio LEAK_CAP[2] (Te LEAK_CAP[3])."""
    share, f, r, te = LEAK_CAP
    key = (PX.fluid(), r, te)
    if key not in _TC_R:
        lo, hi, pt = te, PX.t_crit() - 0.5, PX.psat(te) * r
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if PX.psat(mid) < pt else (lo, mid)
        _TC_R[key] = (lo + hi) / 2
    tc = _TC_R[key]
    _, etav, _ = _state(dict(par, kleak=0.0), te, tc, f)
    rho = PX.suction(te, par.get('sh', SH))[0]
    return share * etav / _leak(dict(par, kleak=1.0), te, tc, f, rho)


# A check, not fit data: the volumetric efficiency (delivered mass flow / swept at the suction density) of a published
# R32 rolling-piston map at pressure ratio about 6.7 (owner, 13 Dec 2026). Reported for an R32 Series' set.
VOL_EFF_CHECK = {'R32': {'source': 'GMCC KTN150D42UFZ (R32 rotary) map: Te -10 / Tc 60 C, 30/60/90 Hz: 0.87/0.85/0.87',
                         'te': -10.0, 'tc': 60.0, 'hz': {30.0: 0.87, 60.0: 0.85, 90.0: 0.87}, 'band': (0.86, 0.88)}}


def vol_eff(par, te, tc, f) -> float:
    """The model's volumetric efficiency at (Te, Tc, f): η_vol less the leak's share (--free kleak)."""
    _, etav, _ = _state(par, te, tc, f)
    rho = PX.suction(te, par.get('sh', SH))[0]
    return etav - _leak(par, te, tc, f, rho)


def vol_eff_check(par, raw=False) -> dict | None:
    """{'ratio', 'model': {Hz: η_vol}, 'map': {Hz: η_vol}, 'band', 'in_band', 'source'} for a Series whose refrigerant
    has a VOL_EFF_CHECK; None otherwise."""
    c = None
    for fl, c_ in VOL_EFF_CHECK.items():
        if fl == PX.fluid():
            c = c_
    if c is None:
        return None
    if OPT.get('comp') == 'moli':                      # the Molinaroli compressor: its own report (diagnostics)
        return None
    mod = {f: vol_eff(par, c['te'], c['tc'], f) for f in c['hz']}
    if not raw:
        mod = {f: round(v, 3) for f, v in mod.items()}
    return {'ratio': round(PX.psat(c['tc']) / PX.psat(c['te']), 2), 'model': mod, 'map': c['hz'], 'band': c['band'],
            'in_band': all(c['band'][0] - 0.005 <= v <= c['band'][1] + 0.005 for v in mod.values()), 'source': c['source']}


SUB_CP = 1.3   # kJ/(kg·K): R32 vapour near saturation (the subcooler bypass' effect on the suction superheat)


def suction_sh(par, te, tc, tl=None):
    """K of suction superheat at the compressor. With a subcooler bypass (T-CAP, ADR-0010 challenger: share sub_b of
    the condenser's liquid throttled to the suction pressure, evaporating against the main liquid with effectiveness
    sub_e, returned to the suction header; Series file subcooler_present): the bypass' cooler gas mixed in lowers it
    by Δh / SUB_CP, Δh = β·(h_s − h_l) − (1 − β)·(h_l − h_l2) per kg (floored at saturated vapour)."""
    sh = par.get('sh', SH)
    b = par.get('sub_b', 0.0)
    if not b:
        return sh
    tl_c = tc - SC if tl is None else tl
    hl = PX.h_liq(tc, tl_c)
    hl2 = PX.h_liq(tc, tl_c - par.get('sub_e', 0.5) * max(0.0, tl_c - te))
    hs = PX.suction(te, sh)[1]
    h_bp = min(hs, hl + (1.0 - b) * (hl - hl2) / b)    # the bypass leaves no warmer than the main suction gas
    return max(0.0, sh - b * (hs - h_bp) / SUB_CP)


def cycle(par, te, tc, f, tl=None, ta=7.0):
    if OPT.get('comp') == 'moli':
        from . import molinaroli as MO
        return MO.cycle(par, v9, te, tc, f, tl, ta, par.get('sh', SH))
    pc, etav, etai = _state(par, te, tc, f)
    sh = suction_sh(par, te, tc, tl)
    rho, hs, _ = PX.suction(te, sh)
    dh_is = PX.dh_is(te, sh, tc)
    hl = PX.h_liq(tc, tc - SC if tl is None else tl)
    w = dh_is / etai
    m = v9.V * v9.HZS * rho * etav
    dl = _leak(par, te, tc, f, rho)
    if dl:      # net flow carries the capacity; the gross flow takes the work, which stays in the refrigerant
        mn = v9.V * v9.HZS * rho * max(0.0, etav - dl)
        return mn * (hs - hl) + 0.95 * m * w, m * w
    return m * (hs + 0.95 * w - hl), m * w


def discharge_temp(par, te, tc, f, ta=7.0):
    if OPT.get('comp') == 'moli':
        from . import molinaroli as MO
        return MO.discharge_temp(par, v9, te, tc, f, ta, par.get('sh', SH))
    pc, etav, etai = _state(par, te, tc, f)
    sh = suction_sh(par, te, tc)
    hs = PX.suction(te, sh)[1]
    return PX.t_ph(tc, hs + 0.95 * PX.dh_is(te, sh, tc) / etai)


def file_steps(model):
    """The Model's frequency_max_steps as the fit reads them (limits.inputs: verified, else the Proposal's) as
    [(up_to_c or None, max_hz or None)] (a reading up to and including up_to_c takes max_hz; null max_hz: unknown
    there), or None."""
    from tools.modelbuild import limits as LIM
    st = LIM.inputs(model)['frequency_max_steps']
    out = [(None if x.get('up_to_c') is None else float(x['up_to_c']),
            None if x.get('max_hz') is None else float(x['max_hz'])) for x in st or []]
    return out or None


def known_cold_steps(model):
    """[(up_to_c, max_hz)]: the colder steps that are not a fit's own (an owner's or a manual's maximum, e.g. the
    split J's step below -10 C), up to the first fitted or unknown step; None without such a step
    (limits.known_cold_steps). A --fit-max-models Model keeps them: its fitted bands apply only warmer (owner, 15 Dec
    2026)."""
    from tools.modelbuild import limits as LIM
    return LIM.known_cold_steps(LIM.inputs(model)['frequency_max_steps'])


def cold_free(x):
    """--free-cold-max T: a heating point at or below T (Panasonic's step point -11 C) has no maximum: no known step, no
    fitted band, no ceiling, no penalty, never pinned (owner, 25 Dec 2026: no maximum that cold is established well
    enough to steer the fit). The maximum there is read from the finished fit (cold_max)."""
    t = OPT.get('cold_free')
    return t is not None and x['src'] != 'cool' and x['ta'] <= t


COLD_MAX_AT = (-15.0, 35.0)      # the full-load point cold_max reads: hotter water lowers the frequency (current limit)


def cold_max(par, pts, xref) -> dict:
    """{Model: Hz} with --free-cold-max: the frequency the fitted model needs for the manufacturer's full-load heat at
    COLD_MAX_AT: the fitted maximum of the step at -11 C and colder. A cell capped at the nominal heat gives a lower
    bound."""
    out = {}
    for x in pts:
        if (x['ta'], x['tw']) == COLD_MAX_AT and (x['src'] == 'pan' or x.get('was') == 'pan') and cold_free(x):
            f = power(par, x['q'], x['ta'], x['tw'], x['rh'], xref, model=x['model'], tret=x.get('tret'))[1]
            out[x['model']] = {'hz': round(f, 1), 'at_nominal': bool(x.get('nominal') and x['q'] >= 0.98 * x['nominal'])}
    return out


def step_cap(x):
    """Hz: the Model file's known maximum step at the point's outdoor temperature (frequency_max_steps; for a
    --fit-max-models Model only its known colder steps), else None. A known step is an upper bound in the fit as in
    the integration (owner, 15 Dec 2026): always a hard ceiling (whatever --no-max-ceiling, --skip-low-maxhz or
    --max-steps), and a point under it is never pinned at the maximum: the unit may run below it."""
    if cold_free(x):
        return None
    for th, hz in x.get('steps') or ():
        if th is None or x['ta'] <= th:
            return hz
    return None


def fmax_nominal(par, x):
    """Hz: the Model file's maximum (frequency_max_steps, flat between the steps, with --max-steps file) where known,
    else the fitted fm_<model>_<band>; without either the Model's grid maximum (colder neighbour). A --fit-max-models
    Model: its known colder steps (known_cold_steps), else the fitted band."""
    fitm = x['model'] in (OPT.get('fit_max_models') or ())
    st = x.get('steps') if (OPT.get('max_steps') == 'file' or fitm) else None
    if st:
        for th, hz in st:
            if th is None or x['ta'] <= th:
                if hz is not None:
                    return hz
                break
        band = 'c' if x['ta'] <= -7 else 'm' if x['ta'] < 5 else 'w'
        key = 'fm_' + x['model'] + '_' + band
        return par.get(key, par.get('fm_' + x['model'] + '_w', 50.0))
    if 'fm_' + x['model'] + '_c' not in par:           # no fitted maximum for this Model: its frequency limits
        mx = v9.fminmax(x['lim'], min(x['ta'], 20.0))[1]
        return mx
    band = 'c' if x['ta'] <= -7 else 'm' if x['ta'] < 5 else 'w'
    return par['fm_' + x['model'] + '_' + band]


def fmax_ceiling(par, x):
    """Hz: the hard upper bound of a point's solved frequency (--max-ceiling, default): the fitted maximum of its band
    for a --fit-max-models Model, else the Model file's (frequency_max_steps with --max-steps file where the step is
    known, else the frequency_limits max_hz); None (no bound) with --skip-low-maxhz for a low-confidence maximum."""
    if cold_free(x):
        return None
    if x['model'] in (OPT.get('fit_max_models') or ()):
        return fmax_nominal(par, x)
    if OPT.get('skip_low') and x.get('maxconf') == 'low':
        return None
    st = x.get('steps') if OPT.get('max_steps') == 'file' else None
    for th, hz in st or ():
        if th is None or x['ta'] <= th:
            if hz is not None:
                return hz
            break
    return v9.fminmax(x['lim'], x['ta'])[1]


def file_max(x):
    """Hz: the Model file's maximum at the point's outdoor temperature (frequency_max_steps where the step is known,
    else frequency_limits max_hz), whatever the fit's options."""
    for th, hz in x.get('steps') or file_steps(x['model']) or ():
        if th is None or x['ta'] <= th:
            if hz is not None:
                return hz
            break
    return v9.fminmax(x['lim'], x['ta'])[1]


def fmax_throttled(par, x):
    """Hz: the nominal maximum lowered in the cold at high water temperature (the manufacturer's maximum-frequency
    table over outdoor and water temperature): − kw·max(0, Tw − 35)·max(0, t0 − Ta), not below 20 Hz."""
    fm = fmax_nominal(par, x)
    return max(20.0, fm - par.get('kw', 0.0) * max(0.0, x['tw'] - 35.0) * max(0.0, par.get('t0', 0.0) - x['ta']))




def power_at_max(par, x, xref):
    """(electricity, heat, Hz) at the maximum frequency, lowered to the discharge-temperature cap if set."""
    fm = fmax_throttled(par, x)
    run = lambda f: power(par, x['q'], x['ta'], x['tw'], x['rh'], xref, f_fixed=f, model=x['model'], tret=x.get('tret'))
    p, qq, te = run(fm)
    if par.get('pfac') and current_limit_a(x['model']):   # the current limit: electricity at most 230 V x X x pfac
        plim = 0.230 * current_limit_a(x['model']) * par['pfac'] - x.get('sb_kw', 0.0)   # less the Electronics
        if p > plim:
            lo, hi = 15.0, fm
            for _ in range(10):
                mid = 0.5 * (lo + hi)
                if run(mid)[0] > plim:
                    hi = mid
                else:
                    lo = mid
            fm = lo
            p, qq, te = run(fm)
        return p, qq, fm
    cap = par.get('tdis')
    if cap:
        tc = cond_temp(par, x['q'], x['tw'], x.get('tret'), xref)
        if discharge_temp(par, te, tc, fm, x['ta']) > cap:
            lo, hi = 15.0, fm
            for _ in range(8):
                mid = 0.5 * (lo + hi)
                p, qq, te = run(mid)
                if discharge_temp(par, te, tc, mid, x['ta']) > cap:
                    hi = mid
                else:
                    lo = mid
            fm = lo
            p, qq, te = run(fm)
    return p, qq, fm


def cond_temp(par, q, tw, tret, xref):
    """°C condensing: outlet + 3 + b·x·(1 − split), or with ua (--free ua) the plate exchanger's LMTD: the water from
    tret to tw against a constant tc, Q = UA·LMTD → tc = (E·tw − tret) / (E − 1), E = exp(UA·(tw − tret) / Q)."""
    ua = par.get('ua')
    if not ua:
        return tw + 3 + par['b'] * (q / xref) * (1 - par.get('split', 0.5))
    tr = min(tw - 0.5, tw - 5.0 if tret is None else tret)
    e = math.exp(min(50.0, ua * (tw - tr) / max(q, 0.05)))
    return (e * tw - tr) / (e - 1)


def liquid_temp(par, tc, tw, tret):
    """°C of the liquid leaving the condenser, or None for the fixed 3 K subcooling."""
    mode = par.get('sc_mode', 0)
    if not mode:
        return None
    tret = min(tw - 0.5, tw - 5.0 if tret is None else tret)
    if mode == 1:
        if par.get('ksc'):
            return max(tret, min(tc - 1.0, tret + par.get('asc', 2.0) + par['ksc'] * max(0.0, tc - 40.0)))
        return max(tret, min(tc - 1.0, tret + par.get('asc', 2.0)))
    if mode == 3:       # effectiveness of the subcooling part: the approach ∝ (tc − T_return)
        return max(tret, min(tc - 1.0, tret + (1.0 - par.get('eps', 0.7)) * (tc - tret)))
    if mode == 4:       # the approach linear in the flow temperature
        return max(tret, min(tc - 1.0, tret + par.get('asc', 2.0) + par.get('a1', 0.0) * (tw - 35.0)))
    return tc - SC - par.get('kdt', 0.0) * ((tw - tret) - 5.0)


W35_PTS = {(-10, 35), (-7, 34), (2, 30), (7, 27), (12, 24), (-22, 35), (-15, 32), (-7, 30), (2, 27), (7, 25), (2, 35),
           (7, 31), (12, 26)}


def defrost_kw(par, pcomp, ta, rh, ts, geff, nofrost=False):
    """kW: the average defrost cost on top of the clean-coil compressor input (--defrost-form):
      share (default)  pcomp·L/(1 − L), L = min(0.5, d·fr^dpow), fr: frost g per kg air at the coil surface (dpow 1)
      abs              d·g_eff·fr: the frost mass the coil collects per second sets the melt energy (kW)
      tri              pcomp·L/(1 − L), L = min(0.5, d·rh·max(0, 1 − |Ta − dt0| / dtw)): the empirical defrost peak
                       around dt0 (EN 14825 integrated capacities), independent of the coil surface
      ramp             share with the frost weighted by min(1, −Ts / fw): just below 0 °C at the surface the deposit
                       is soft and partly runs off; it counts fully from fw K below 0 (no jump at Ts = 0)
      spread           share with the frost averaged over a coil surface spread evenly over Ts ± fw/2 (the air
                       inlet side warmer than the outlet side; 16 points): frost starts gradually
    With --defrost-heat (par dheat) the share forms cost heat instead (power(): defrost_share), and this is 0."""
    if nofrost or (par.get('dheat') and par.get('dform', 0) != 1):
        return 0.0
    if par.get('dform', 0) == 1:
        return par['d'] * geff * _frost(par, ta, rh, ts)
    lo = defrost_share(par, ta, rh, ts)
    return pcomp * lo / (1 - lo)


def defrost_share(par, ta, rh, ts):
    """L: the share of the running time's heat lost to defrosting (the defrost, the heat it takes from the water and
    the restart after it), by the share forms of defrost_kw. With --defrost-heat the unit delivers (1 − L) of its
    running heat at the same average electricity: the same COP as the electricity form, less heat per Hz."""
    form = par.get('dform', 0)
    if form == 2:
        return min(0.5, par['d'] * rh * max(0.0, 1.0 - abs(ta - par.get('dt0', 1.0)) / max(1.0, par.get('dtw', 8.0))))
    fr = _frost(par, ta, rh, ts)
    return min(0.5, par['d'] * fr ** par.get('dpow', 1.0)) if fr > 0 else 0.0


def _frost(par, ta, rh, ts):
    """g frost per kg air at the coil surface, by the form (spread: averaged over Ts ± fw/2; ramp: weighted)."""
    form = par.get('dform', 0)
    if form == 4:
        fw = max(0.1, par.get('fw', 3.0))
        fr = 1000 * sum(v9.frost_rate(ta, rh, ts + fw * ((k + 0.5) / 16 - 0.5)) for k in range(16)) / 16
    else:
        fr = v9.frost_rate(ta, rh, ts) * 1000
    if form == 3:
        fr *= min(1.0, max(0.0, par.get('ts0', 0.0) - ts) / max(0.1, par.get('fw', 3.0)))
    return fr


COOL_ELECTRONICS_KW = 0.010   # kW: the cooling fit's electronics term (the Panasonic cooling table as printed)


def power(par, q, ta, tw, rh, xref=5.0, f_fixed=None, gs=None, model=None, tret=None, nofrost=False,
          electronics_kw=None):
    """(electricity kW, frequency Hz, Te °C); with f_fixed: (electricity, heat at f_fixed, Te). electronics_kw: the
    unit's electronics while running, kW: none by default (the Map electricity, ADR-0010: the fit's KEYMARK points
    have the Auxiliary loads taken off, aux_loads.py). With par dheat (--defrost-heat) q and the returned heat are
    the delivered heat, defrosts included: the unit runs at q / (1 − L) (defrost_share) between defrosts."""
    x = q / xref
    b, sp = par['b'], par.get('split', 0.5)
    dheat = bool(par.get('dheat')) and not nofrost and par.get('dform', 0) != 1
    lsh = 0.0                                    # L: the defrost share (dheat), from the second pass on
    tc = cond_temp(par, q, tw, tret, xref)
    tl = liquid_temp(par, tc, tw, tret)
    qe, f = q * 0.75, f_fixed or q / 0.15
    ts = None                                    # the coil surface: from the second pass on
    qrun = q                                     # the running heat: q / (1 − L)
    for _ in range(4):
        if dheat and ts is not None:
            lsh = defrost_share(par, ta, rh, ts)
            qrun = q / (1 - lsh)
            tc = cond_temp(par, qrun, tw, tret, xref)
            tl = liquid_temp(par, tc, tw, tret)
        rr = rpm(par, f, ta, model)
        geff = par['g'] * (rr / 520.0) ** par.get('fan_exp', 0.75) * par.get('air_' + (model or ''), 1.0)
        if par.get('ki', 0.0) > 0 and ts is not None:
            geff /= 1 + par['ki'] * v9.frost_rate(ta, rh, ts) * 1000
        ts = v9.surface_temp(ta, rh, qe, geff)
        if OPT.get('coil_phys'):                 # refrigerant side: the gap to the coil surface is the duty over
            te = ts - par.get('ue', 0.8) * qe    # the refrigerant-side UA (K per kW), no fixed offset (--coil-phys)
        else:
            te = ts - 2 - b * x * sp
        qhz, phz = cycle(par, te, tc, f, tl, ta)
        if par.get('ush'):                       # shell loss: the compressor must make it up (heat = f·qhz − loss)
            loss = par['ush'] * max(0.0, discharge_temp(par, te, tc, f, ta) - ta)
            f = f_fixed or (qrun + loss) / qhz
            qg = f * qhz
            qq = qg - loss
        else:
            f = f_fixed or qrun / qhz
            qq = qg = f * qhz
        qe = max(0.05, qg - f * phz * 0.95)
    if dheat:
        lsh = defrost_share(par, ta, rh, te + par['frte'] if par.get('frte') is not None else ts)
        qq *= 1 - lsh
    fan = min(0.200, par.get('fan0', 0.020) * (rpm(par, f, ta, model) / 520.0) ** 3)
    pcomp = f * phz
    pcomp += par.get('pf', 0.0) * f / 50.0 + par.get('wl', 0.0) + par.get('kq', 0.0) * pcomp * pcomp
    if par.get('kcu'):                           # copper loss ∝ torque² ∝ (shaft power / speed)²
        rcu = 1.0 + 0.0039 * (discharge_temp(par, te, tc, f, ta) - 80.0) if par.get('kcut') else 1.0
        pcomp += par['kcu'] * rcu * (50.0 * phz) ** 2
    if par.get('frte') is not None:              # frost keyed to the fin surface: Te + δ
        ts = te + par['frte']
    el = 0.0 if electronics_kw is None else electronics_kw
    p = pcomp + defrost_kw(par, pcomp, ta, rh, ts, geff, nofrost) + fan + el
    return (p, f, te) if not f_fixed else (p, qq, te)


def power_cool(par, q, ta, tw, xref=5.0, model=None):
    """(electricity kW, frequency Hz) at cooling capacity q (kW): evaporating in the plate exchanger, condensing in the
    dry air coil."""
    x = q / xref
    b, sp = par['b'], par.get('split', 0.5)
    te = tw - 3 - b * x * (1 - sp)
    qc, f = q * 1.3, q / 0.15
    for _ in range(4):
        rr = rpm(par, f, ta, model) * cool_fan_ratio(model)
        geff = par['g'] * (rr / 520.0) ** par.get('fan_exp', 0.75) * par.get('air_' + (model or ''), 1.0)
        ts = ta + qc / (geff * 1.006)
        tc = ts + 2 + b * x * sp
        pc, etav, etai = _state(par, te, tc, f)
        rho, hs, _ = PX.suction(te, SH)
        w = PX.dh_is(te, SH, tc) / etai
        hl = PX.h_liq(tc, tc - SC)
        m = v9.V * v9.HZS * rho * etav
        qhz, phz = m * (hs - hl), m * w
        dl = _leak(par, te, tc, f, rho)
        if dl:
            qhz = v9.V * v9.HZS * rho * max(0.0, etav - dl) * (hs - hl)
        f = q / qhz
        qc = q + 0.95 * f * phz
    fan = min(0.200, par.get('fan0', 0.020) * (rpm(par, f, ta, model) * cool_fan_ratio(model) / 520.0) ** 3)
    pcomp = f * phz
    pcomp += par.get('pf', 0.0) * f / 50.0 + par.get('wl', 0.0) + par.get('kq', 0.0) * pcomp * pcomp
    return pcomp + fan + COOL_ELECTRONICS_KW, f


def datasheet(par):
    """(cooling kW, input kW) of the bare compressor at the Series' datasheet point (no fan, no coil: its speed loss at
    the matching HeishaMon frequency); None when the Series file has no compressor_datasheet."""
    DS = v9.DS
    if DS is None:
        return None
    if OPT.get('comp') == 'moli':
        from . import molinaroli as MO
        return MO.datasheet(par, v9, DS)
    f = DS['rps'] / v9.HZS
    pc, etav, etai = _state(par, DS['te'], DS['tc'], f)
    rho, hs, _ = PX.suction(DS['te'], DS['sh'])
    dh_is = PX.dh_is(DS['te'], DS['sh'], DS['tc'])
    m = v9.V * DS['rps'] * rho * etav
    dl = _leak(par, DS['te'], DS['tc'], f, rho)
    mq = m * max(0.0, etav - dl) / etav if dl else m
    return mq * (hs - PX.h_liq(DS['tc'], DS['tl'])), m * dh_is / etai + par.get('pf', 0.0) * f / 50.0


def ds_eff(par) -> dict:
    """η_vol and η_is at the datasheet point (its pressure ratio and speed) and η_vol at ratio 6.75 (Te −10 °C) at
    the datasheet's speed."""
    DS = v9.DS
    if DS is None or OPT.get('comp') == 'moli':
        return {}
    f = DS['rps'] / v9.HZS
    pc, etav, etai = _state(par, DS['te'], DS['tc'], f)
    lo, hi = -10.0, PX.t_crit() - 0.5
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if PX.psat(mid) < 6.75 * PX.psat(-10.0) else (lo, mid)
    _, ev7, _ = _state(par, -10.0, (lo + hi) / 2, f)
    return {'ratio': round(pc / PX.psat(DS['te']), 2), 'eta_vol': round(etav, 3), 'eta_is': round(etai, 3),
            'eta_vol_r6.75': round(ev7, 3)}


def make_unpack(free, fixed):
    base = [n for n in BASE if n not in ('cv', 'e0', 'e1')] if OPT.get('comp') == 'moli' else BASE
    names = [n for n in base if n not in fixed.get('_fixed', ())] + \
        [n for n in ('cv0', 'mat', 'mal', 'mwl', 'mvic', 'mad', 'fan_sc', 'kv', 'ks', 'ki', 'kv1', 'kl', 'ks1', 'kleak', 'r0', 'ua', 'kcu', 'ts0', 'ush', 'ksc', 'frte', 'pf', 'fan0', 'wl', 'sub_b', 'sub_e', 'kq', 'sh', 'b', 'split', 'asc', 'kdt', 'eps', 'a1', 'tdis', 'kw', 't0', 'pfac', 'dpow', 'dt0', 'dtw', 'fw', 'ue') if n in free] + \
        sorted(n for n in free if n.startswith('fm_')) + \
        sorted(n for n in free if n.startswith('off_') or n.startswith('fs_'))

    def unpack(th):
        par = dict(fixed)
        for n, v in zip(names, th):
            par[n] = v
        lo, hi = par.get('cv_range', (0.0, 0.3))
        par['cv'] = min(hi, max(lo, abs(par['cv'])))
        par['e0'] = min(0.95, abs(par['e0']))
        par['e1'] = abs(par['e1'])
        par['g'] = min(1.5, max(0.2, abs(par['g'])))
        par['d'] = abs(par['d'])
        if 'cv0' in free:
            par['cv0'] = min(0.3, max(0.0, par['cv0']))
        if 'fan_sc' in free:
            par['fan_sc'] = min(1.4, max(0.7, abs(par['fan_sc'])))
        if 'fan0' in par:
            par['fan0'] = min(0.08, max(0.005, abs(par['fan0'])))
        for n in [k for k in par if k.startswith('fs_')]:
            par[n] = min(1.8, max(0.7, abs(par[n])))
        for n in [k for k in par if k.startswith('off_')]:
            par[n] = min(0.3, max(-0.1, par[n]))
        for n in ('kv', 'ks', 'ki', 'kv1', 'kl', 'ks1', 'kleak', 'pf'):
            if n in free:
                par[n] = min(0.5, abs(par[n]))
        if 'r0' in free:
            par['r0'] = min(4.5, max(2.0, abs(par['r0'])))
        if 'ua' in free:
            par['ua'] = min(15.0, max(0.3, abs(par['ua'])))
        if 'kcu' in free:
            par['kcu'] = min(0.2, abs(par['kcu']))
        if 'pf' in free and par.get('pf_range'):
            par['pf'] = min(par['pf_range'][1], max(par['pf_range'][0], abs(par['pf'])))
        if 'frte' in free:
            par['frte'] = min(6.0, max(0.5, abs(par['frte'])))
        if 'ts0' in free:
            par['ts0'] = min(2.0, max(-4.0, par['ts0']))
        if 'ush' in free:
            par['ush'] = min(0.02, abs(par['ush']))
        if 'ksc' in free:
            par['ksc'] = min(1.0, abs(par['ksc']))
        if par.get('e1_rel'):                        # --e1-rel: the curvature relative to the peak efficiency
            lo_, hi_ = par['e1_rel']
            par['e1'] = min(hi_ * par['e0'], max(lo_ * par['e0'], par['e1']))
        if 'kleak' in free:
            par['kleak'] = min(par['kleak'], leak_cap(par))
        if 'wl' in free:
            par['wl'] = min(0.3, abs(par['wl']))
        if 'sub_b' in free:
            par['sub_b'] = min(0.4, max(0.01, abs(par['sub_b'])))
        if 'sub_e' in free:
            par['sub_e'] = min(1.0, abs(par['sub_e']))
        if 'kq' in free:
            par['kq'] = min(0.5, abs(par['kq']))
        if 'sh' in free:
            par['sh'] = min(15.0, max(0.5, abs(par['sh'])))
        if 'b' in free:
            par['b'] = min(10.0, max(0.3, abs(par['b'])))
        if 'asc' in free:
            par['asc'] = min(10.0, abs(par['asc']))
        if 'eps' in free:
            par['eps'] = min(1.0, abs(par['eps']))
        if 'a1' in free:
            par['a1'] = min(0.5, max(-0.5, par['a1']))
        if 'kdt' in free:
            par['kdt'] = min(1.5, abs(par['kdt']))
        if 'pfac' in free:
            par['pfac'] = min(1.3, max(0.7, abs(par['pfac'])))
        if 'dpow' in free:
            par['dpow'] = min(3.0, max(0.3, abs(par['dpow'])))
        if 'dt0' in free:
            par['dt0'] = min(8.0, max(-10.0, par['dt0']))
        if 'ue' in free:
            par['ue'] = min(3.0, max(0.1, abs(par['ue'])))
        if 'fw' in free:
            par['fw'] = min(12.0, max(0.3, abs(par['fw'])))
        if 'dtw' in free:
            par['dtw'] = min(20.0, max(2.0, abs(par['dtw'])))
        if 'kw' in free:
            par['kw'] = min(0.5, abs(par['kw']))
        if 't0' in free:
            par['t0'] = min(15.0, max(-20.0, par['t0']))
        if 'tdis' in free:
            par['tdis'] = min(140.0, max(80.0, abs(par['tdis'])))
        for n in names:
            if n.startswith('fm_'):
                par[n] = min(120.0, max(25.0, abs(par[n])))
        if 'split' in free:
            par['split'] = min(0.95, max(0.05, abs(par['split'])))
        if OPT.get('comp') == 'moli':                # the Molinaroli factors (molinaroli.BOUNDS)
            from . import molinaroli as MO
            for n, (lo_, hi_) in MO.BOUNDS.items():
                if n in free:
                    par[n] = min(hi_, max(lo_, abs(par[n])))
        return par
    return names, unpack


def residuals(par, pts, xref):
    out = []
    for x in pts:
        mn, mx = v9.fminmax(x['lim'], x['ta'])
        try:
            off = par.get('off_' + x['model'], 0.0)
            if x['src'] == 'cool':
                p, f = power_cool(par, x['q'], x['ta'], x['tw'], xref, model=x['model'])
                out.append((x, p + off, f, None))
            elif x['src'] == 'kmax':
                p, qq, fm = power_at_max(par, x, xref)
                out.append((x, p + off, fm, qq))
            elif x['src'] == 'kmin':
                p, qq, te = power(par, x['q'], x['ta'], x['tw'], x['rh'], xref, f_fixed=mn, model=x['model'], tret=x.get('tret'))
                out.append((x, p + off, mn, qq))
            else:
                nf = (OPT.get('pan_nofrost', False) and x['src'] == 'pan') or \
                     (OPT.get('cert_nofrost', False) and x.get('cert') == 'A2W35')
                p, f, te = power(par, x['q'], x['ta'], x['tw'], x['rh'], xref, model=x['model'], tret=x.get('tret'),
                                 nofrost=nf)
                x['floor'] = OPT.get('min_floor', True) and f < mn
                cap = fmax_ceiling(par, x) if OPT.get('max_ceiling', True) else None
                sc = step_cap(x)                         # a known step: always a hard ceiling
                if sc is not None:
                    cap = sc if cap is None else min(cap, sc)
                x['ceil'] = cap is not None and f > cap
                if x['ceil']:                            # above the maximum: computed AT it (a hard ceiling)
                    p, qq, te = power(par, x['q'], x['ta'], x['tw'], x['rh'], xref, f_fixed=cap, model=x['model'],
                                      tret=x.get('tret'), nofrost=nf)
                    out.append((x, p + off, cap, qq))
                elif x['floor']:                           # below the Model's minimum: it runs AT the minimum (a hard
                    p, qq, te = power(par, x['q'], x['ta'], x['tw'], x['rh'], xref, f_fixed=mn, model=x['model'],
                                      tret=x.get('tret'), nofrost=nf)        # floor): heat and electricity, as kmin
                    out.append((x, p + off, mn, qq))
                else:
                    out.append((x, p + off, f, None))
        except (ValueError, ZeroDivisionError, OverflowError):
            out.append((x, None, None, None))
    return out


# EN 14825 / Regulation (EU) 811/2013 bin hours per outdoor temperature (totals 4910 / 6446 / 3590 h)
BIN_HOURS = {
    'average': {-10: 1, -9: 25, -8: 23, -7: 24, -6: 27, -5: 68, -4: 91, -3: 89, -2: 165, -1: 173, 0: 240, 1: 280, 2: 320,
                3: 357, 4: 356, 5: 303, 6: 330, 7: 326, 8: 348, 9: 335, 10: 315, 11: 215, 12: 169, 13: 151, 14: 105, 15: 74},
    'colder': {-22: 1, -21: 6, -20: 13, -19: 17, -18: 19, -17: 26, -16: 39, -15: 41, -14: 35, -13: 52, -12: 37, -11: 41,
               -10: 43, -9: 54, -8: 90, -7: 125, -6: 169, -5: 195, -4: 278, -3: 306, -2: 454, -1: 385, 0: 490, 1: 533,
               2: 380, 3: 228, 4: 261, 5: 279, 6: 229, 7: 269, 8: 233, 9: 230, 10: 243, 11: 191, 12: 146, 13: 150, 14: 97,
               15: 61},
    'warmer': {2: 3, 3: 22, 4: 63, 5: 63, 6: 175, 7: 162, 8: 259, 9: 360, 10: 428, 11: 430, 12: 503, 13: 444, 14: 384,
               15: 294},
}


def set_weights(pts, climate, floor=0.0, w_part=1.0):
    """x['w'] per heating point: the climate's heating energy (hours × (16 − Tj)) of the bins nearest to the point's
    outdoor temperature, shared over that Model's points there; × w_part for Keymark points; mean 1; ≥ floor."""
    heat = [x for x in pts if x['src'] != 'cool']
    if not climate:
        for x in heat:
            x['w'] = w_part if x['src'] in ('kmod', 'kmin') else 1.0
    else:
        bins = BIN_HOURS[climate]
        for m in {x['model'] for x in heat}:
            mp = [x for x in heat if x['model'] == m]
            tas = sorted({x['ta'] for x in mp})
            e = defaultdict(float)
            for tj, h in bins.items():
                e[min(tas, key=lambda t: (abs(t - tj), t))] += h * (16 - tj)
            raw = {id(x): e[x['ta']] * (w_part if x['src'] in ('kmod', 'kmin') else 1.0) for x in mp}
            for t in tas:
                grp = [x for x in mp if x['ta'] == t]
                tot = sum(raw[id(x)] for x in grp) or 1.0
                for x in grp:
                    x['w'] = e[t] * raw[id(x)] / tot
    mean = sum(x['w'] for x in heat) / max(1, len(heat))
    for x in heat:
        x['w'] = max(floor, x['w'] / mean) if mean > 0 else 1.0
    mean = sum(x['w'] for x in heat) / max(1, len(heat))
    for x in heat:
        x['w'] /= mean


def cost(par, pts, xref, w_ds):
    s = 0.0
    for x, p, f, qq in residuals(par, pts, xref):
        if p is None or p <= 0:
            s += 25.0
            continue
        wt = OPT.get('w_cool', 1.0) if x['src'] == 'cool' else x.get('w', 1.0)
        if x.get('rated') or not (x['src'] == 'pan' or x.get('was') == 'pan'):   # Panasonic electricity: a check only (ADR-0010); a rated / certified cell is KEYMARK's EN 14511 point
            s += wt * math.log(p / x['p']) ** 2
        mn, mx = v9.fminmax(x['lim'], x['ta'])
        if x['src'] == 'cool':
            if f < mn * 0.97:
                s += wt * (math.log(mn / f) * 3) ** 2
            continue
        if qq is not None:
            s += wt * math.log(max(qq, 1e-3) / x['q']) ** 2
        else:
            if f < mn * 0.97:
                s += (math.log(mn / f) * 3) ** 2
            if x['model'] in (OPT.get('fit_max_models') or ()):   # --fit-max-models: the fitted maximum of the band
                mx = fmax_nominal(par, x)
            if mx is not None and not cold_free(x) and f > mx * 1.03 and not (OPT['skip_low'] and x.get('maxconf') == 'low') and OPT.get('max_penalty', True):
                s += (math.log(f / mx) * 3) ** 2
        pu = p + x.get('sb_kw', 0.0)                 # the unit's input: the Map electricity + the Electronics
        if OPT['pmax'] and x.get('pmax') and pu > x['pmax'] * 1.02:
            s += (math.log(pu / x['pmax']) * 3) ** 2
    if OPT.get('w_voleff'):                          # --w-voleff: the reference map's η_vol as a soft anchor
        vc = vol_eff_check(par, raw=True)
        if vc:
            s += OPT['w_voleff'] * sum(math.log(max(1e-3, vc['model'][f]) / vc['map'][f]) ** 2 for f in vc['map'])
    if w_ds > 0 and v9.DS is not None:
        try:
            qd, pd = datasheet(par)
            s += w_ds * (math.log(qd / v9.DS['q']) ** 2 + math.log(pd / v9.DS['p']) ** 2)
        except (ValueError, ZeroDivisionError):
            s += 25.0
    return s



def clean_point(x: dict) -> None:
    """Take the Auxiliary loads (aux_loads.py: the Electronics, the Internal pump share, the Unit heaters taken as on)
    off a KEYMARK point (also the EN 14511 rated points the Panasonic table repeats): its 'p' becomes the Map
    electricity the fit compares with, 'p_printed' keeps the certificate's. A Panasonic point is never fitted on its
    electricity (its basis is not stated; ADR-0010, from the refit rounds on): 'p_clean' holds it cleaned the same way,
    for the reports. 'sb_kw': the Electronics, for the whole-unit limits (current limit, maximum input)."""
    if x['src'] == 'cool':
        return
    x['sb_kw'] = AUX.standby_kw(x['model'])
    lpm = x['q'] / (CW_LPM * (x['tw'] - x['tret'])) if x.get('tret') is not None and x['tw'] > x['tret'] else None
    aux = AUX.keymark_aux_kw(x['model'], x['ta'], lpm)
    x['p_printed'], x['aux_kw'] = x['p'], aux
    if x['src'] in ('kmod', 'kmin') or x.get('rated') or x.get('cert'):
        if not x['p'] - aux > 0:
            raise ValueError(f"{x['model']} at {x['ta']} / {x['tw']} C: {x['p']} kW is not above its Auxiliary loads "
                             f"{aux:.4f} kW")
        x['p'] -= aux
    else:
        x['p_clean'] = x['p'] - aux


def rated_values(model) -> tuple[float | None, dict]:
    """(nominal, {35: (heat, elec), 55: ...}): the EN 14511 rated points A7/W35 and A7/W55 (kW) of the Model's KEYMARK
    source (hw/keymark_data.py, from the CSV; the first KEYMARK source that declares each value), and the nominal
    capacity = the rated A7/W35 heat. Read from the loaded Model (hardware_config), not from the Model file's text:
    since ADR-0011 the file no longer holds them (they were read with a regex on it, and came back None)."""
    srcs = [s for s in ((_models().get(model) or {}).get('table_points') or {}).get('sources') or []
            if s.get('kind') == 'keymark']
    srcs += [s for s in ((_models().get(model) or {}).get('table_points') or {}).get('sources') or []
             if s.get('kind') == 'tested']                 # a Model without KEYMARK: its tested points (ADR-0010 amendment)

    def first(k):
        return next((float(s[k]) for s in srcs if s.get(k) is not None), None)
    rated = {}                                       # the Panasonic table repeats them when they are equal (kept once)
    for w in (35, 55):
        h, e = first(f'rated_w{w}_heat_kw'), first(f'rated_w{w}_elec_kw')
        if h is not None and e is not None:
            rated[w] = (h, e)
    return first('rated_w35_heat_kw'), rated


def load_points(models):
    pts = []
    for m in models:
        p, lim = v9.read_model(m, 30.0 if OPT.get('with25') else 15.0)
        p = [x for x in p if x['ta'] <= 15 or x['src'] == 'pan']
        p = [x for x in p if x['src'] == 'pan' or not km_excluded(m, x)]
        from tools.modelbuild import limits as LIM
        conf = ('low' if any(r.get('max_hz_confidence') == 'low' for r in LIM.inputs(m)['frequency_limits'])
                else 'medium')
        qr, rated = rated_values(m)
        for x in p:
            x['nominal'] = qr
            fx = km_fix(m, round(x['ta']), round(x['tw'])) if OPT.get('km_fix') and x['src'] != 'pan' else None
            if fx:
                x['p'], x['km_fix'] = x['q'] / fx, True
            r = rated.get(round(x['tw'])) if x['src'] == 'pan' and round(x['ta']) == 7 else None
            if r and abs(x['q'] - r[0]) <= 0.011 * r[0] and abs(x['p'] - r[1]) <= 0.011 * r[1]:
                x['rated'] = True                    # also a KEYMARK point: kept in a KEYMARK-only fit
            c = cert_a2w35(m) if x['src'] == 'pan' and round(x['ta']) == 2 and round(x['tw']) == 35 else None
            if OPT.get('cert') and c and abs(x['q'] - c[0]) <= 0.011 * c[0] and abs(x['q'] / x['p'] - c[1]) <= 0.011 * c[1]:
                x['rated'], x['cert'] = True, 'A2W35'   # Panasonic's EN 14511 declaration (the table cell is the same)
            if x.get('tested'):                       # a tested EN 14511 point: fitted on its electricity like a rated one,
                x['rated'] = True                    # at the fixed flow of the A7 rating (EN 14511 application rating)
                x['tret'] = x['tw'] - (5.0 if round(x['tw']) <= 35 else 8.0) * (x['q'] / qr if qr else 1.0)
            elif x.get('cert') == 'A2W35' and qr:
                x['tret'] = x['tw'] - 5.0 * x['q'] / qr  # EN 14511 application rating: the flow of A7/W30-35
            elif x.get('rated'):
                x['tret'] = x['tw'] - (5.0 if round(x['tw']) == 35 else 8.0)   # EN 14511 A7/W30-35, A7/W47-55
            elif x['src'] == 'pan' and OPT.get('pan_flow') == 'rated' and qr:
                x['tret'] = x['tw'] - 5.0 * x['q'] / qr     # one fixed flow: the rated A7/W35 heat at 5 K
            elif x['src'] == 'pan' or not qr:
                x['tret'] = x['tw'] - 5.0
            else:
                dtr = 5.0 if (round(x['ta']), round(x['tw'])) in W35_PTS else 8.0
                x['tret'] = x['tw'] - dtr * x['q'] / qr
            if x['src'] == 'kmin' and x['ta'] <= OPT.get('pin_above', -99.0):
                x['src'] = 'kmod'
                x['was_kmin'] = True
            x['model'], x['lim'], x['rh'] = m, lim, v9.rh_test(x['ta'])
            x['pmax'], x['maxconf'] = _hv(m, 'max_input_kw'), conf
            x['steps'] = known_cold_steps(m) if m in (OPT.get('fit_max_models') or ()) else file_steps(m)
        pts += p
        if OPT.get('cool'):
            for ta, tw, iq, ip in cooling_points(m):
                pts.append({'src': 'cool', 'ta': float(ta), 'tw': float(tw), 'q': iq / 1000.0, 'p': ip / 1000.0,
                            'model': m, 'lim': lim, 'rh': 0.5, 'pmax': None, 'maxconf': conf})
    if OPT.get('dedupe'):                            # KEYMARK lists one test under several Models: keep the first
        seen, kept = set(), []
        for m in models:
            mine = [x for x in pts if x['model'] == m]
            key = lambda x: (x['ta'], x['tw'], x['q'], round(x['p'], 4))
            kept += [x for x in mine if x['src'] == 'pan' or key(x) not in seen]
            seen |= {key(x) for x in mine if x['src'] != 'pan'}
        pts = kept
    for x in pts:                                    # the Auxiliary loads off every KEYMARK point (ADR-0010)
        clean_point(x)
    for x in pts:                                    # KEYMARK at-capacity points (heat < 0.9 x building load): tagged
        x['atcap'] = x['src'] == 'kmod' and bool(x.get('load')) and x['q'] < 0.9 * x['load']   # whether pinned or not
    pm = OPT.get('pin_max', 'none')
    pmod = OPT.get('pin_max_models')
    for x in pts:
        if pmod and x['model'] not in pmod:
            continue
        if cold_free(x) or step_cap(x) is not None:  # no maximum there, or
                                                     # under a known step: an upper bound, never pinned at it
            continue
        if pm == '5j-low' and x['model'] == models[0] and x['src'] == 'pan' and x['tw'] <= 35:   # the reference Model's
            x['src'], x['was'] = 'kmax', 'pan'
        elif pm == 'below' and ((x['src'] == 'pan' and not x.get('rated') and x.get('nominal') and x['q'] < 0.98 * x['nominal']) or
                                (x['src'] == 'kmod' and x.get('load') and x['q'] < 0.9 * x['load'])):
            x['was'] = x['src']
            x['src'] = 'kmax'
        elif pm == 'all' and (x['src'] == 'pan' or (x['src'] == 'kmod' and x.get('load') and x['q'] < 0.9 * x['load'])):
            x['was'] = x['src']
            x['src'] = 'kmax'
    r = OPT.get('pin_plaus', 0.0)
    if r:
        low = {}
        for x in pts:
            if x['src'] == 'kmin':
                low[x['ta']] = min(low.get(x['ta'], 99.0), x['q'])
        for x in pts:
            if x['src'] == 'kmin' and x['q'] > r * low[x['ta']]:
                x['src'], x['was_kmin'] = 'kmod', True
    return pts


CLIMATE_SCORE = 'average'    # EN 14825 climate of the weighted table score (climate_scores)


def climate_scores(res, climate=CLIMATE_SCORE) -> dict:
    """The table electricity error weighted by an EN 14825 climate (owner, 13 Dec 2026), next to the plain MAPE.
    hours: a heating point's weight is the climate's bin hours at its outdoor temperature (rounded to the bin); a point
    outside the climate's bins (average: −10..+15 °C) weighs 0 (counted as n_out). Points of one Model and one source
    group (KEYMARK: kmod/kmin/kmax; Panasonic: pan) at the same temperature share that bin's hours equally, so a
    temperature with many table cells gets no extra weight; each source group carries the full hours, so 'all' weighs
    KEYMARK and Panasonic alike per temperature. energy: hours × the part-load ratio of the climate's load line,
    (16 − Tj) / (16 − Tdesign) (average: Tdesign −10). Per variant: {group: {n, n_out, mape, bias}} for all, keymark,
    pan, per Model and per Model:group."""
    bins = BIN_HOURS[climate]
    tdes = min(bins)
    rows = []
    for x, p, f, qq in res:
        if p is None or x['src'] == 'cool':
            continue
        g = 'pan' if x['src'] == 'pan' or x.get('was') == 'pan' else 'keymark'
        rows.append((x['model'], g, int(round(x['ta'])), 100 * (p / x['p'] - 1)))
    cnt = defaultdict(int)
    for m, g, t, _ in rows:
        cnt[(m, g, t)] += 1
    out = {}
    for var in ('hours', 'energy'):
        acc = defaultdict(lambda: [0, 0, 0.0, 0.0, 0.0])           # n, n_out, Σw, Σw|e|, Σw e
        for m, g, t, e in rows:
            w = bins.get(t, 0) / cnt[(m, g, t)]
            if var == 'energy':
                w *= (16 - t) / (16 - tdes)
            for k in ('all', g, m, f'{m}:{g}'):
                a_ = acc[k]
                a_[0] += 1
                a_[1] += w <= 0
                a_[2] += w
                a_[3] += w * abs(e)
                a_[4] += w * e
        out[var] = {k: {'n': v[0], 'n_out': v[1], 'mape': round(v[3] / v[2], 2) if v[2] else None,
                        'bias': round(v[4] / v[2], 2) if v[2] else None} for k, v in sorted(acc.items())}
    out['climate'] = climate
    return out


def summarize(par, pts, xref):
    res = residuals(par, pts, xref)
    groups, bad, kmin, hz = {}, 0, {}, {}
    for x, p, f, qq in res:
        if p is None:
            bad += 1
            continue
        e = 100 * (p / x['p'] - 1)
        band = 'air<=-7' if x['ta'] <= -7 else 'air-7..2' if x['ta'] <= 2 else 'air>2'
        keys = ('cool', f"{x['model']}:cool") if x['src'] == 'cool' else \
            ('all', x['src'], band, x['model'], f"{x['model']}:{x['src']}", *(('atcap', f"{x['model']}:atcap") if x.get('atcap') else ()),
             'held_cold' if x['ta'] < OPT.get('tmin', -99.0) else 'fitted')
        for k in keys:
            groups.setdefault(k, []).append(e)
        if qq is not None:
            pre = 'max:' if x['src'] == 'kmax' else 'ceil:' if x.get('ceil') and x['src'] != 'kmin' else \
                'floor:' if x.get('floor') and x['src'] != 'kmin' else ''
            for k in (pre + x['model'], pre + 'all'):
                kmin.setdefault(k, []).append(100 * (qq / x['q'] - 1))
        elif f:
            hz.setdefault(f"{x['model']}:{x['src']}", []).append(round(f, 1))
    floor, ceil = {}, {}
    for x, p, f, qq in res:                            # points solved below the minimum, computed at it (--min-floor)
        if x['src'] not in ('kmin', 'kmax', 'cool') and x.get('floor') and not x.get('ceil'):
            floor.setdefault(x['model'], []).append(x['src'])
        if x['src'] not in ('kmin', 'kmax', 'cool') and x.get('ceil'):
            ceil.setdefault(x['model'], []).append(x['src'])
    atcap, over_i = {}, {}
    for x, p, f, qq in res:                            # the KEYMARK at-capacity points: their frequency vs the file maximum
        if x.get('atcap'):
            band = 'c' if x['ta'] <= -7 else 'm' if x['ta'] < 5 else 'w'
            atcap.setdefault(x['model'], {}).setdefault(band, []).append(
                [x['ta'], x['tw'], round(f, 1) if f else None, file_max(x), round(100 * (p / x['p'] - 1), 1) if p else None])
        il = current_limit_a(x['model'])
        if p and il and x['src'] != 'cool' and p + x.get('sb_kw', 0.0) > 0.230 * il:   # above 230 V x the limit
            over_i.setdefault(x['model'], []).append([x['src'], x['ta'], x['tw'], round(p, 3)])
    ds = datasheet(par)
    vchk = vol_eff_check(par)
    cscore = climate_scores(res)
    at_cap = {}
    for x, p, f, qq in res:
        if x.get('pmax') and x.get('p_printed', x['p']) >= 0.97 * x['pmax']:   # the unit's whole input
            at_cap.setdefault(x['model'], []).append([x['ta'], x['tw'], x['q'], x['p'], round(p, 3) if p else None,
                                                      round(f, 1) if f else None])
    return {'scores': {k: v9c._grp(v) for k, v in groups.items()}, 'unsolved': bad, 'at_current_cap': at_cap,
            'min_load_heat': {k: v9c._grp(v) for k, v in kmin.items()},
            'atcap_hz': atcap, 'over_current_limit': over_i,
            'at_min_floor': {m: {'n': len(v), **{s_: v.count(s_) for s_ in sorted(set(v))}} for m, v in floor.items()},
            'at_max_ceiling': {m: {'n': len(v), **{s_: v.count(s_) for s_ in sorted(set(v))}} for m, v in ceil.items()},
            'solved_hz': {k: [min(v), sorted(v)[len(v) // 2], max(v)] for k, v in hz.items()},
            'datasheet': None if ds is None else {'q_model': round(ds[0], 3), 'q': v9.DS['q'], 'p_model': round(ds[1], 3),
                                                  'p': v9.DS['p'], **ds_eff(par)},
            'vol_eff_check': vchk, 'climate_scores': cscore,
            **({'molinaroli': _moli_diag(par)} if OPT.get('comp') == 'moli' else {}),
            'points': [{'model': x['model'], 'src': x['src'], 'ta': x['ta'], 'tw': x['tw'], 'q': x['q'], 'p': x['p'],
                        'p_model': round(p, 4) if p else None, 'hz_model': round(f, 2) if f else None}
                       for x, p, f, qq in res]}


def _moli_diag(par):
    from . import molinaroli as MO
    return MO.diagnostics(par, v9, par.get('sh', SH))


def fit(free, fixed, pts, a, log=True):
    names, unpack = make_unpack(free, fixed)
    ridge = a.ridge if a.speed == 'all' else 0.0

    def f(t):
        par = unpack(t)
        pen = ridge * sum((par.get(n, 0.0) / SPEED_SCALE[n]) ** 2 for n in SPEED_TERMS if n in free)
        return cost(par, pts, a.xref, a.w_datasheet) + pen
    random.seed(1)
    best = None
    for k in range(a.starts):
        x0 = [start_step(n, a.models_list)[0] * (1 + random.uniform(-0.15, 0.15)) for n in names]
        steps = [start_step(n, a.models_list)[1] for n in names]
        if not names:                                  # everything fixed (--base with nothing new): just evaluate
            return unpack([]), f([])
        th, c = v9.nelder_mead(f, x0, steps, a.iter)
        th, c = v9.nelder_mead(f, th, [v / 4 for v in steps], a.iter // 2)
        if log:
            print(f'start {k}: cost {c:.4f} ' + ' '.join(f'{n}={unpack(th)[n]:.4g}' for n in names), flush=True)
        if best is None or c < best[1]:
            best = (th, c)
    return unpack(best[0]), best[1]


def _lomo(job):
    opt, held, free, fixed, models, a = job
    apply_series(series_of(models))                  # a pool process: its own thread's refrigerant
    OPT['pmax'], OPT['skip_low'] = a.pmax, a.skip_low_maxhz
    OPT['pin_above'], OPT['pin_plaus'] = a.pin_min_above, a.pin_plaus
    OPT['cool'], OPT['w_cool'] = a.cool, a.w_cool
    OPT['dedupe'], OPT['pan_nofrost'] = a.dedupe, a.pan_nofrost
    OPT['pin_max'], OPT['with25'] = a.pin_max, a.with_25
    pts = [x for x in load_points(models) if x['model'] != held]
    fr = free | set(filter(None, SPEED_OPTIONS[opt].split(',')))
    par, c = fit(fr, fixed, pts, a, log=False)
    test = [x for x in load_points(models) if x['model'] == held]
    es = [abs(100 * (p / x['p'] - 1)) for x, p, f, qq in residuals(par, test, a.xref) if p]
    return opt, held, sum(es) / max(1, len(es))


def select_speed(free, fixed, pts, models, a):
    import multiprocessing as mp
    if len(models) < 2:
        raise SystemExit('--speed auto needs at least two Models (leave-one-Model-out)')
    jobs = [(o, m, free, fixed, models, a) for o in SPEED_OPTIONS for m in models]
    try:
        with mp.Pool(4) as pool:
            res = pool.map(_lomo, jobs)
    except (OSError, PermissionError):      # no process pool (sandbox): one by one
        res = [_lomo(j) for j in jobs]
    table = {}
    for o, m, e in res:
        table.setdefault(o, {})[m] = round(e, 2)
    mean = {o: round(sum(v.values()) / len(v), 2) for o, v in table.items()}
    best = min(mean, key=mean.get)
    print('speed selection (mean held-out electricity MAPE %): ' + ', '.join(f'{o} {mean[o]}' for o in sorted(mean, key=mean.get)), flush=True)
    return {'best': best, 'mean_heldout_mape': mean, 'heldout_mape': table}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('series')
    ap.add_argument('--name', required=True)
    ap.add_argument('--models', default='MDC05J3E5,MDC07J3E5,MDC09J3E5')
    ap.add_argument('--free', default='')
    ap.add_argument('--xref', type=float, default=5.0)
    ap.add_argument('--b', type=float, default=3.0)
    ap.add_argument('--split', type=float, default=0.5)
    ap.add_argument('--w-datasheet', type=float, default=5.0)
    ap.add_argument('--fan-slope', type=float, default=0.0)
    ap.add_argument('--fan-r20', type=float, default=445.0)
    ap.add_argument('--fan-ta', type=float, default=0.0)
    ap.add_argument('--fan-exp', type=float, default=0.75)
    ap.add_argument('--pmax', action='store_true')
    ap.add_argument('--holdout-model', default='')
    ap.add_argument('--speed', default='', choices=['', 'auto', 'all'])
    ap.add_argument('--ridge', type=float, default=0.05)
    ap.add_argument('--pin-min-above', type=float, default=-99.0)
    ap.add_argument('--model-offset', action='store_true')
    ap.add_argument('--model-fan', action='store_true')
    ap.add_argument('--fan-tie', type=float, default=0.0, help="--fan-tie-models A,B: B's fan scale = A's x this (0: own fs)")
    ap.add_argument('--fan-tie-models', default='', help='A,B for --fan-tie (default: the 7J and the 9J, as the SVA rounds)')
    ap.add_argument('--fit-max-models', default='',
                    help='M,M: the maximum frequency of these Models fitted (fm_<model>_c/m/w for outdoor <= -7 / '
                         '-7..5 / >= 5 C) instead of their Model file (frequency_max_steps, max_hz); their cells are '
                         'pinned at it where --pin-max pins them (see --pin-max-models); the current-limit cap stays')
    ap.add_argument('--free-cold-max', type=float, default=None, metavar='T',
                    help='no maximum frequency for the points at or below T C (-11: Panasonic\'s step point); the '
                         'maximum there is read from the fit and stored with the set (cold_max)')
    ap.add_argument('--no-max-ceiling', action='store_true',
                    help='old rule (SVA19 and before): a point may solve above the maximum (soft penalty only); default: '
                         'a point solved above its Model\'s maximum (fmax_ceiling) is computed at it')
    ap.add_argument('--no-min-floor', action='store_true',
                    help='old rule (SVA19 and before): a point may solve below the minimum (soft penalty only); default: '
                         'a point solved below its Model\'s min_hz is computed at min_hz (heat and electricity, as kmin)')
    ap.add_argument('--model-airflow', action='store_true',
                    help="coil air flow per rpm per Model from the Model files (air_<model>, relative to the first Model)")
    ap.add_argument('--base', default='', help='params JSON of a fitted Series: fix its parameters, fit only the new '
                                               'Models of --models (one Model added to a Series)')
    ap.add_argument('--pin-plaus', type=float, default=0.0)
    ap.add_argument('--cool', action='store_true')
    ap.add_argument('--cv-range', default='0.01,0.045')
    ap.add_argument('--etav-form', choices=('pow', 'lin'), default='pow',
                    help='η_vol ratio term: pow 1 − cv·(r^(1/1.15) − 1) (default); lin 1 − cv0 − cv·(r − 1) (--free cv0)')
    ap.add_argument('--fix', default='')
    ap.add_argument('--weight-climate', default='')
    ap.add_argument('--sources', default='all', choices=['all', 'keymark', 'keymark-only', 'keymark-cert', 'panasonic'],
                    help='keymark: KEYMARK + the Panasonic cells equal to the rated / declared points; keymark-only: '
                         'KEYMARK points only (no Panasonic cell at all); keymark-cert: KEYMARK + Panasonic\'s EN 14511 '
                         'A2/W35 declaration (--cert)')
    ap.add_argument('--no-max-penalty', action='store_true',
                    help='no soft upper-frequency penalty (with --no-max-ceiling and no --pin-max: no maximum at all)')
    ap.add_argument('--pan-flow', default='dt5', choices=['dt5', 'rated'])
    ap.add_argument('--cert', action='store_true', help='keep Panasonic\'s EN 14511 A2/W35 declarations (with KEYMARK only)')
    ap.add_argument('--cert-nofrost', action='store_true', help='the A2/W35 declarations as clean-coil (no defrost) figures')
    ap.add_argument('--coil-phys', action='store_true', help='Te = Ts − ue·qe (refrigerant-side UA), no fixed 2 K')
    ap.add_argument('--km-fix', action='store_true', help='correct the KEYMARK data-entry slips (Model file keymark_corrections)')
    ap.add_argument('--dedupe', action='store_true')
    ap.add_argument('--pin-max', default='none', choices=['none', '5j-low', 'all', 'below'])
    ap.add_argument('--with-25', action='store_true')
    ap.add_argument('--tmin', type=float, default=-99.0)
    ap.add_argument('--max-steps', default='grid', choices=['grid', 'file'])
    ap.add_argument('--pin-max-models', default='')
    ap.add_argument('--pan-nofrost', action='store_true')
    ap.add_argument('--defrost-form', default='share', choices=['share', 'abs', 'tri', 'ramp', 'spread'])
    ap.add_argument('--defrost-heat', action='store_true', help='defrosts cost heat (1 − L of the running heat), not '
                    'electricity (the share forms; owner, 15 Dec 2026)')
    ap.add_argument('--sc-mode', default='fixed', choices=['fixed', 'ret', 'lin', 'eps', 'rettw'])
    ap.add_argument('--weight-floor', type=float, default=0.0)
    ap.add_argument('--w-part', type=float, default=1.0)
    ap.add_argument('--w-cool', type=float, default=1.0)
    ap.add_argument('--skip-low-maxhz', action='store_true')
    ap.add_argument('--iter', type=int, default=4000)
    ap.add_argument('--starts', type=int, default=3)
    ap.add_argument('--pf-range', default='', help='LO,HI: bounds of pf (kW at 50 Hz)')
    ap.add_argument('--e1-rel', default='', help='LO,HI: bounds of e1/e0 (the curvature relative to the peak)')
    ap.add_argument('--w-voleff', type=float, default=0.0, help='weight of the η_vol soft anchor (VOL_EFF_CHECK)')
    ap.add_argument('--comp', default='eta', choices=['eta', 'moli'],
                    help='moli: the compressor of Molinaroli et al. 2017 (molinaroli.py, CoolProp) instead of η_vol / η_is; '
                         'free mat, mal, mwl, mvic, mad (molinaroli.py)')
    ap.add_argument('--score-opt', default='', help='with --score-only: k=v,... option overrides (e.g. pan_nofrost=1)')
    ap.add_argument('--score-only', default='', help='params JSON: no fit; score the set on its own models and options '
                    '(the file\'s opt; options it predates off) and write the summary as a fit would')
    ap.add_argument('--anchor-only', default='', help='params JSON: no fit; the anchor study (anchor.py) on its residuals')
    ap.add_argument('--anchor-nuggets', default='0.005,0.02,0.04')
    a, _ = ap.parse_known_args()
    t0 = time.time()
    sdoc = None
    if a.score_only:
        sdoc = json.load(open(a.score_only))
        a.models, a.xref = ','.join(sdoc['models']), sdoc.get('xref', a.xref)
    models = a.models.split(',')
    a.models_list = models
    series = apply_series(series_of(models))
    if a.w_datasheet > 0 and series['DS'] is None:
        print(f"note: series/{series['series']}.yaml has no compressor_datasheet: no datasheet anchor", flush=True)
    OPT['pmax'], OPT['skip_low'] = a.pmax, a.skip_low_maxhz
    OPT['pin_above'], OPT['pin_plaus'] = a.pin_min_above, a.pin_plaus
    OPT['cool'], OPT['w_cool'] = a.cool, a.w_cool
    OPT['dedupe'], OPT['pan_nofrost'] = a.dedupe, a.pan_nofrost
    OPT['pin_max'], OPT['with25'] = a.pin_max, a.with_25
    OPT['max_steps'] = a.max_steps
    if a.free_cold_max is not None:                  # stored with the set only when used (older sets: unchanged)
        OPT['cold_free'] = a.free_cold_max
    OPT['min_floor'] = not a.no_min_floor
    OPT['max_ceiling'] = not a.no_max_ceiling
    OPT['max_penalty'] = not a.no_max_penalty
    OPT['fit_max_models'] = sorted(filter(None, a.fit_max_models.split(',')))
    OPT['pin_max_models'] = sorted(filter(None, a.pin_max_models.split(',')))
    free = set(filter(None, a.free.split(',')))
    if 'hzs' in free:
        raise SystemExit('--free hzs: the fitted flow scale was removed (owner, 15 Dec 2026): the flow is displacement '
                         '× the Series\' rps per Hz')
    held = {kv.split('=')[0].strip() for kv in a.fix.split(',') if '=' in kv}          # a band held by --fix stays held
    free |= {f'fm_{m}_{b_}' for m in OPT['fit_max_models'] for b_ in 'cmw'} - held
    if a.model_offset:
        free |= {'off_' + m for m in models[1:]}
    if a.model_fan:
        free |= {'fs_' + m for m in models[1:]}
    tie = tuple(filter(None, a.fan_tie_models.split(','))) or LEGACY_FAN_TIE
    if a.fan_tie:
        free.discard('fs_' + tie[1])
    fixed = {'fan_tie': a.fan_tie, 'dform': {'share': 0, 'abs': 1, 'tri': 2, 'ramp': 3, 'spread': 4}[a.defrost_form],
             'dheat': 1 if a.defrost_heat else 0, 'b': a.b, 'split': a.split, 'fan_slope': a.fan_slope, 'fan_r20': a.fan_r20, 'fan_ta': a.fan_ta,
             'fan_exp': a.fan_exp, 'cv_range': tuple(float(v) for v in a.cv_range.split(','))}
    if a.etav_form == 'lin':
        fixed['etav_form'] = 'lin'
    for kv_ in filter(None, a.fix.split(',')):
        k_, v_ = kv_.split('=')
        fixed[k_] = float(v_)
    if 'r0k' in fixed or 'r0k' in free:              # removed 13 Dec 2026 (owner): old rounds that set it no longer reproduce
        raise SystemExit('r0k was removed (13 Dec 2026): the peak ratio r0 no longer moves with speed')
    if a.pf_range:
        fixed['pf_range'] = tuple(float(v) for v in a.pf_range.split(','))
    if a.e1_rel:
        fixed['e1_rel'] = tuple(float(v) for v in a.e1_rel.split(','))
    OPT['w_voleff'] = a.w_voleff
    fixed['sc_mode'] = {'fixed': 0, 'ret': 1, 'lin': 2, 'eps': 3, 'rettw': 4}[a.sc_mode]
    fixed['_fixed'] = tuple(k.split('=')[0] for k in filter(None, a.fix.split(',')))
    if a.model_airflow:                              # stored with the set: validate_oem / build_maps use it as is
        fixed.update(airflow_scales(models))
    if a.fan_tie and a.fan_tie_models:               # stored with the set (old sets: the 7J/9J pair)
        fixed['fan_tie_pair'] = list(tie)
    for k_ in ('b', 'split'):
        if k_ in free:
            fixed.pop(k_, None)
    base_doc = None
    if a.base:
        base_doc = json.load(open(a.base))
        base_par = load_params(a.base)
        if series_of(base_doc['models']) != series['series']:
            raise SystemExit(f"--base {a.base}: Series {series_of(base_doc['models'])}, --models {series['series']}")
        free, fixed = base_split(base_par, base_doc['models'], models, free, fixed)
    OPT['pan_flow'] = a.pan_flow
    OPT['cert'] = a.cert
    OPT['cert_nofrost'], OPT['km_fix'] = a.cert_nofrost, a.km_fix
    OPT['coil_phys'] = a.coil_phys
    OPT['props'] = 'coolprop'                         # refrigerant states: CoolProp HEOS (props.py), 13 Dec 2026
    if a.comp == 'moli':
        OPT['comp'] = 'moli'
        fixed.update(cv=0.03, e0=0.7, e1=0.0)           # unused by the Molinaroli compressor; kept for _state callers
        fixed['_fixed'] = tuple(fixed['_fixed']) + ('cv', 'e0', 'e1')
    if sdoc is not None:                              # the set's own options; those it predates were off
        OPT.update({'min_floor': False, 'max_ceiling': False, 'max_penalty': False, 'fit_max_models': [],
                    'pin_max_models': [], 'coil_phys': False})
        OPT.update(sdoc.get('opt') or {})
        for kv_ in filter(None, a.score_opt.split(',')):   # --score-opt: overrides after the set's own options
            k_, v_ = kv_.split('=')
            OPT[k_] = {'1': True, 'true': True, '0': False, 'false': False}.get(v_.lower(), v_)
        return score_only(a, sdoc, models, series, t0)
    pts_all = load_points(models)
    if base_doc is not None:                          # only the new Models' points: the base Models' are fitted
        pts_all = [x for x in pts_all if x['model'] not in base_doc['models']]
    pts = [x for x in pts_all if x['model'] != a.holdout_model and
           (a.sources == 'all' or (a.sources == 'keymark' and x.get('rated')) or
            (a.sources == 'keymark-cert' and x.get('cert') == 'A2W35') or
            (x['src'] == 'pan' or x.get('was') == 'pan') == (a.sources == 'panasonic')) and x['ta'] >= a.tmin]
    OPT['tmin'] = a.tmin
    set_weights(pts, a.weight_climate, a.weight_floor, a.w_part)
    if a.anchor_only:
        return anchor_study(a, models, pts, t0)
    selection = None
    if a.speed == 'auto':
        selection = select_speed(free, fixed, pts, models, a)
        free = free | set(filter(None, SPEED_OPTIONS[selection['best']].split(',')))
    elif a.speed == 'all':
        free = free | set(SPEED_TERMS)
    if base_doc is not None:                          # --base: shared terms stay the base set's (no speed terms added)
        new = [m for m in models if m not in base_doc['models']]
        free = {n for n in free if model_of(n) in new}
    par, c = fit(free, fixed, pts, a)
    best = (None, c)
    if base_doc is not None:                          # the set covers the base Models and the new ones
        models_out = list(base_doc['models']) + [m for m in models if m not in base_doc['models']]
    else:
        models_out = models
    doc = {'study': 'simple_v9d', 'seconds': round(time.time() - t0, 1), 'models': models_out, 'series': series['series'],
           'base': a.base or None, 'free': sorted(free), 'opt': dict(OPT),
           'xref': a.xref, 'w_datasheet': a.w_datasheet, 'n_points': len(pts), 'cost': round(best[1], 5),
           'holdout_model': a.holdout_model, 'speed': a.speed, 'ridge': a.ridge, 'selection': selection,
           'free_final': sorted(free), 'params': par, **summarize(par, pts_all, a.xref)}
    if OPT.get('cold_free') is not None:
        doc['cold_max'] = cold_max(par, pts_all, a.xref)
    doc['props_cache_check'] = cache_check(par, pts_all, a.xref, doc)
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    s = doc['scores']
    lines = [f"# {a.name}: Cycle model (v9d) on {', '.join(models)} (free {', '.join(sorted(free)) or '-'})", '',
             'params: ' + ', '.join(f'{k}={v:.4g}' if isinstance(v, (int, float)) else f'{k}={v}' for k, v in par.items()),
             'table electricity n/MAPE/bias: ' + '  '.join(f"{k} {v['n']}/{v['mape']}/{v['bias']:+}"
                                                           for k, v in sorted(s.items()) if v),
             *([f"maximum at -11 C and colder (fitted): {doc['cold_max']}"] if doc.get('cold_max') else []),
             f"min-load heat at min Hz: {doc['min_load_heat']}", f"points at the minimum floor: {doc['at_min_floor']}",
             f"points at the maximum ceiling: {doc['at_max_ceiling']}", f"solved Hz: {doc['solved_hz']}",
             f"speed selection: {doc['selection']}", f"datasheet: {doc['datasheet']}", f"volumetric efficiency check: {doc.get('vol_eff_check')}", f"table electricity weighted by the EN 14825 {doc['climate_scores']['climate']} climate (n/MAPE/bias; hours | energy): " + '  '.join(f"{k} {v['n']}/{v['mape']}/{v['bias']} | {doc['climate_scores']['energy'][k]['mape']}/{doc['climate_scores']['energy'][k]['bias']}" for k, v in doc['climate_scores']['hours'].items()), f"points at the current cap (ta, tw, q, p, p_model, hz): {doc['at_current_cap']}", f"unsolved points: {doc['unsolved']}", f"fit time: {doc['seconds']} s"]
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


def cache_check(par, pts, xref, doc) -> dict:
    """The scores with every refrigerant state from the equation of state (no grid) against the grid's: the largest
    difference of any group's MAPE and bias (points; owner: at most 0.01)."""
    PX.EXACT = True
    try:
        ex = summarize(par, pts, xref)
    finally:
        PX.EXACT = False
    d = 0.0
    for k, v in doc['scores'].items():
        w = ex['scores'].get(k)
        if v and w:
            d = max(d, abs(v['mape'] - w['mape']), abs(v['bias'] - w['bias']))
    for var in ('hours', 'energy'):
        for k, v in doc['climate_scores'][var].items():
            w = ex['climate_scores'][var].get(k)
            if v and w and v.get('mape') is not None and w.get('mape') is not None:
                d = max(d, abs(v['mape'] - w['mape']), abs(v['bias'] - w['bias']))
    return {'max_score_diff': round(d, 4), 'all_exact': ex['scores'].get('all'), 'ok': d <= 0.01}


def score_only(a, sdoc, models, series, t0):
    """--score-only: the summary of a fitted set without fitting (same output files as a fit); 'reproduces': whether
    its plain table score equals the one stored with the set."""
    par = load_params(a.score_only)
    pts_all = load_points(models)
    doc = {'study': 'simple_v9d_score', 'score_only': a.score_only, 'seconds': round(time.time() - t0, 1),
           'models': models, 'series': series['series'], 'opt': dict(OPT), 'xref': a.xref, 'params': par,
           **summarize(par, pts_all, a.xref)}
    old = (sdoc.get('scores') or {}).get('all')
    doc['reproduces'] = old == doc['scores'].get('all') if old else None
    if (sdoc.get('opt') or {}).get('props') != 'coolprop':
        doc['props_note'] = ('fitted with the polynomial property fits (before 13 Dec 2026); scored here with CoolProp '
                             'states, so the scores differ from the stored ones')
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    cs = doc['climate_scores']
    lines = [f"# {a.name}: score of {a.score_only} on {', '.join(models)} (no fit)", '',
             f"plain table electricity all: {doc['scores'].get('all')} (stored with the set: {old}; reproduces: {doc['reproduces']})"]
    for var in ('hours', 'energy'):
        lines.append(f"EN 14825 {cs['climate']}, {var}-weighted (n/n_out/MAPE/bias): " +
                     '  '.join(f"{k} {v['n']}/{v['n_out']}/{v['mape']}/{v['bias']}" for k, v in cs[var].items()))
    lines.append(f"volumetric efficiency check: {doc.get('vol_eff_check')}")
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


def anchor_study(a, models, pts, t0):
    """The table points' log residuals of a fitted params file, and correction fields (anchor.py) through them:
    pooled and per Model, per nugget; the length scales and size chosen by leave-one-out. Scores: in-sample, LOO,
    leave-one-air-temperature-out (per Model) and leave-one-source-out (Panasonic vs KEYMARK)."""
    import itertools
    from . import anchor as AN
    pdoc = json.load(open(a.anchor_only))
    par = pdoc['params']
    if isinstance(par.get('cv_range'), list):
        par['cv_range'] = tuple(par['cv_range'])
    rows = [(x, p) for x, p, _f, _q in residuals(par, [x for x in pts if x['src'] != 'cool'], a.xref) if p and p > 0]
    nominal = {m: next(x['nominal'] for x in pts if x['model'] == m) for m in models}
    X = [(x['ta'], x['tw'], x['q'] / nominal[x['model']]) for x, _p in rows]
    y = [math.log(x['p'] / p) for x, p in rows]
    mod = [x['model'] for x, _p in rows]
    src = ['pan' if x['src'] == 'pan' else 'keymark' for x, _p in rows]
    tgrp = [f"{x['model']}:{x['ta']:g}" for x, _p in rows]
    base = AN.mape(y, [0.0] * len(y))
    per = lambda idx: AN.mape([y[i] for i in idx], [0.0] * len(idx))
    doc = {'study': 'anchor', 'params_file': a.anchor_only, 'n_points': len(y), 'unsolved': len(pts) - len(rows),
           'model_only': {'mape': round(base, 2), **{m: round(per([i for i in range(len(y)) if mod[i] == m]), 2) for m in models}},
           'nominal': nominal, 'variants': {}, 'anchors': {}}
    grid = list(itertools.product((4.0, 8.0, 16.0), (5.0, 10.0, 20.0), (0.2, 0.4, 0.8), (0.03, 0.06, 0.12)))
    if os.environ.get('ANCHOR_QUICK'):
        grid = grid[40:42]

    def scores(idx, ls, s2, nug):
        Xs, ys = [X[i] for i in idx], [y[i] for i in idx]
        lo = AN.loo(Xs, ys, ls, s2, nug)
        lt = AN.held_out(Xs, ys, [tgrp[i] for i in idx], ls, s2, nug)
        ls_ = AN.held_out(Xs, ys, [src[i] for i in idx], ls, s2, nug)
        f = AN.fit(Xs, ys, ls, s2, nug)
        ins = [AN.delta(f, x) for x in Xs]
        return f, {'in_sample': AN.mape(ys, ins), 'loo': AN.mape(ys, lo), 'lo_air': AN.mape(ys, lt), 'lo_source': AN.mape(ys, ls_),
                   'model_only': AN.mape(ys, [0.0] * len(ys)), 'n': len(ys)}

    for nug in [float(v) for v in a.anchor_nuggets.split(',')]:
        for mode in ('pooled', 'per_model'):
            groups = {'pooled': list(range(len(y)))} if mode == 'pooled' else \
                {m: [i for i in range(len(y)) if mod[i] == m] for m in models}
            best = None
            for l1, l2, l3, s in grid:              # one set of scales per variant (chosen on the pooled LOO)
                ls, s2 = (l1, l2, l3), s * s
                err = sum(AN.mape([y[i] for i in idx], AN.loo([X[i] for i in idx], [y[i] for i in idx], ls, s2, nug)) * len(idx)
                          for idx in groups.values()) / len(y)
                if best is None or err < best[0]:
                    best = (err, ls, s2)
            _e, ls, s2 = best
            fields, sc = {}, {}
            for g, idx in groups.items():
                f, sc[g] = scores(idx, ls, s2, nug)
                fields[g] = AN.export(f)
            tot = lambda k: round(sum(v[k] * v['n'] for v in sc.values()) / len(y), 2)
            key = f"{mode}_n{nug:g}"
            doc['variants'][key] = {'scales': {'air_k': ls[0], 'water_k': ls[1], 'load': ls[2], 'size': round(math.sqrt(s2), 3)},
                                    'in_sample': tot('in_sample'), 'loo': tot('loo'), 'lo_air': tot('lo_air'),
                                    'lo_source': tot('lo_source'), 'model_only': tot('model_only'),
                                    'per_group': {g: {k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items()} for g, d in sc.items()}}
            doc['anchors'][key] = {'nominal': nominal, 'fields': fields}
            print(key, json.dumps({k: v for k, v in doc['variants'][key].items() if k != 'per_group'}), flush=True)
    doc['seconds'] = round(time.time() - t0, 1)
    os.makedirs('models', exist_ok=True)
    json.dump(doc, open(f'models/{a.name}.json', 'w'), indent=1)
    lines = [f'# {a.name}: anchor study on {a.anchor_only} ({len(y)} table points, model only MAPE {base:.2f} %)', '',
             '| variant | scales (air K, water K, load, size) | in-sample | LOO | leave air out | leave source out |', '|---|---|---|---|---|---|']
    for k, v in doc['variants'].items():
        s_ = v['scales']
        lines.append(f"| {k} | {s_['air_k']:g}, {s_['water_k']:g}, {s_['load']:g}, {s_['size']:g} | {v['in_sample']} | {v['loo']} | {v['lo_air']} | {v['lo_source']} |")
    open(f'models/{a.name}_units.md', 'w').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
