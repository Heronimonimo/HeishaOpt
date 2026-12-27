"""Auxiliary loads (ADR-0010): what a certificate's electricity holds besides the refrigerant cycle, and what the
manifest declares of it for the integration.

  Electronics          the Model's KEYMARK standby power P_SB (Model file table_points, keymark p_sb_w); a Model no
                       certificate lists: its stand-in (Model file standby_power_w, confidence low; ADR-0010
                       amendment of 17 Dec 2026); a Model with neither is refused, not defaulted
  Internal pump share  q * internal pressure drop / eta, eta from EN 14511-3:2022 Annex F (config/aux_loads.yaml)
  Unit heaters         the Series file's unit_heaters"""
from __future__ import annotations

import functools
import math
import os

from . import core

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, 'config', 'aux_loads.yaml')


@functools.lru_cache(maxsize=None)
def config(path: str = CONFIG) -> dict:
    return core.load_module('config').load(path)


@functools.lru_cache(maxsize=None)
def _hw() -> tuple[dict, dict]:
    HC = core.load_module('hardware_config')
    return HC.load_models(), HC.load_series()


def resolved(code: str) -> dict:
    """The Model with its Series under it (hardware_config.resolve)."""
    models, series = _hw()
    if code not in models:
        raise ValueError(f'{code}: no Model file')
    m = models[code]
    return core.load_module('hardware_config').resolve(m, series[m['series']])


def _v(entry):
    return core.load_module('hardware_config').value(entry)


def pump_efficiency(p_hyd_w: float, cfg: dict | None = None) -> float:
    """EN 14511-3:2022 Annex F, F.3.1 (glandless circulators): the pump efficiency at a hydraulic power (W)."""
    pe = (cfg or config())['pump_efficiency']
    p = max(1.0, float(p_hyd_w))                       # the standard's range starts at 1 W (Figure F.1)
    return 0.35844 * p * pe['c20'] / ((1.7 * p + 17.0 * (1.0 - math.exp(-0.3 * p))) * pe['eei'])


def standby_kw(code: str) -> float:
    """The Electronics: the Model's KEYMARK standby power P_SB, kW; for a Model no certificate lists, its stand-in
    (Model file standby_power_w, ADR-0010 amendment of 17 Dec 2026). ValueError when the Model declares neither."""
    m = resolved(code)
    for s in (m.get('table_points') or {}).get('sources') or []:
        if s.get('kind') == 'keymark' and s.get('p_sb_w') is not None:
            return round(float(s['p_sb_w']) / 1000.0, 4)
    sb = _v(m.get('standby_power_w'))
    if isinstance(sb, (int, float)) and sb > 0:
        return round(float(sb) / 1000.0, 4)
    raise ValueError(f'{code}: the Model file declares no KEYMARK p_sb_w and no standby_power_w stand-in (the '
                     'Electronics): refused, not defaulted (ADR-0010)')


def internal_pump_kw(lpm: float, q_r: float, dp_r: float) -> float:
    """The Internal pump share, kW: flow * pressure drop / eta, the drop scaled with flow² from dp_r (kPa) at the rated
    flow q_r (l/min)."""
    q = float(lpm)
    p_hyd = q / 60000.0 * dp_r * 1000.0 * (q / q_r) ** 2          # W: m3/s × Pa
    return p_hyd / pump_efficiency(p_hyd) / 1000.0


def heaters(code: str) -> dict:
    """The Series' Unit heaters with plain values: {name: {power_kw, on_below_c, off_above_c, runs, enabled_by, modes}}."""
    out = {}
    for name, h in (resolved(code).get('unit_heaters') or {}).items():
        d = {k: _v(v) for k, v in h.items() if k != 'modes'}
        if h.get('modes'):
            d['modes'] = {mn: {k: _v(v) for k, v in m.items()} for mn, m in h['modes'].items()}
        out[name] = d
    return out


def current_limit(mf: dict) -> float | None:
    """The Model's heating current limit, kW: the Total Running Current Control threshold (A, current_limit_a) × the
    service manual's kW per A (max_input_kw / max_current_a, the same specification line), all from the Model file
    (owner, 13 Dec 2026; no fitted factor); None when one of them is not known."""
    amp, kw, amp_max = (_v(mf.get(k)) for k in ('current_limit_a', 'max_input_kw', 'max_current_a'))
    return round(amp * kw / amp_max, 4) if amp and kw and amp_max else None
