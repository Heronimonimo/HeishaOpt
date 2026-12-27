"""Auxiliary loads in the model build (ADR-0010): what a KEYMARK point holds besides the refrigerant cycle, taken off
before a fit, and what the unit map's header declares for the integration to add.

A KEYMARK point (EN 14825 / EN 14511 effective power input) holds, besides the Map electricity:
  Electronics          the Model's KEYMARK standby power P_SB (Model file table_points, keymark p_sb_w); a Model no
                       certificate lists: its stand-in (Model file standby_power_w, confidence low; ADR-0010
                       amendment of 17 Dec 2026); a Model with neither is refused, not defaulted
  Internal pump share  q * internal pressure drop / eta at the Model's rated flow (Model file pump.rated_flow_lpm,
                       pump.internal_pressure_drop_kpa), eta from EN 14511-3:2022 Annex F (config/aux_loads.yaml)
  Unit heaters         those config/aux_loads.yaml takes as on during the tests (keymark_heaters_on) where they would
                       run: below their on_below_c (Series file unit_heaters)

Hardware facts from the Model and Series files, method constants and assumptions from config/aux_loads.yaml."""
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


def pump_share_kw(code: str, lpm: float | None = None) -> float:
    """The Internal pump share, kW: q * internal pressure drop(q) / eta, the drop scaled with q² from the Model's rated
    flow; lpm None: at the rated flow (config pump_share_flow "rated"). ValueError without the pump data."""
    pm = resolved(code).get('pump') or {}
    q_r, dp_r = _v(pm.get('rated_flow_lpm')), _v(pm.get('internal_pressure_drop_kpa'))
    if not (isinstance(q_r, (int, float)) and isinstance(dp_r, (int, float)) and q_r > 0 and dp_r > 0):
        raise ValueError(f'{code}: pump.rated_flow_lpm and pump.internal_pressure_drop_kpa needed (ADR-0010)')
    q = float(q_r if lpm is None else lpm)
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


def keymark_heaters_kw(code: str, outdoor_c: float) -> float:
    """The Unit heaters taken as on during a KEYMARK test at this outdoor temperature (config keymark_heaters_on), kW.
    A heater taken as on with an unknown power is refused (it cannot be taken off)."""
    kw = 0.0
    for name in config().get('keymark_heaters_on') or []:
        h = heaters(code).get(name)
        if h is None or h.get('on_below_c') is None or not outdoor_c < h['on_below_c']:
            continue
        if h.get('runs') not in ('always', 'heating'):
            continue                                   # a KEYMARK point runs in heating, compressor on
        if not isinstance(h.get('power_kw'), (int, float)):
            raise ValueError(f'{code}: {name} is taken as on during KEYMARK but its power is unknown')
        kw += h['power_kw']
    return kw


def keymark_aux_kw(code: str, outdoor_c: float, point_lpm: float | None = None) -> float:
    """Everything a KEYMARK point of this Model at this outdoor temperature holds besides the Map electricity, kW.
    point_lpm: the point's own flow, used when config pump_share_flow is "point" (else the rated flow)."""
    mode = config().get('pump_share_flow', 'rated')
    if mode not in ('rated', 'point'):
        raise ValueError(f'config/aux_loads.yaml pump_share_flow: "rated" or "point", not {mode!r}')
    lpm = point_lpm if mode == 'point' else None
    return standby_kw(code) + pump_share_kw(code, lpm) + keymark_heaters_kw(code, outdoor_c)


def header(code: str) -> dict:
    """The map header's aux_loads block: what the integration adds to the Map electricity, and for the record what the
    build took off the KEYMARK points."""
    pm = resolved(code).get('pump') or {}
    return {
        'electronics_kw': standby_kw(code),
        'pump': {'rated_flow_lpm': _v(pm.get('rated_flow_lpm')),
                 'internal_pressure_drop_kpa': _v(pm.get('internal_pressure_drop_kpa')),
                 'motor_input_w': _v(pm.get('motor_input_w')),
                 'keymark_share_kw': round(pump_share_kw(code), 4)},
        'unit_heaters': heaters(code),
        'keymark_heaters_on': list(config().get('keymark_heaters_on') or []),
    }


def current_limit(mf: dict) -> tuple[float | None, dict]:
    """(kW, header block) of the Model's heating current limit: the Total Running Current Control threshold X (A,
    current_limit_a) × the service manual's kW per A (max_input_kw / max_current_a, the same specification line), all
    from the Model file (owner, 13 Dec 2026; no fitted factor). A value missing: no cut (None) and the block says why."""
    v = lambda k: (mf.get(k) or {}).get('value') if isinstance(mf.get(k), dict) else mf.get(k)
    src = lambda k: (mf.get(k) or {}).get('source') if isinstance(mf.get(k), dict) else None
    x, kw, amp = v('current_limit_a'), v('max_input_kw'), v('max_current_a')
    info = {'current_limit_a': x, 'max_input_kw': kw, 'max_current_a': amp,
            'sources': {k: src(k) for k in ('current_limit_a', 'max_input_kw', 'max_current_a')}}
    if not all(isinstance(t, (int, float)) and t > 0 for t in (x, kw, amp)):
        info['warning'] = 'no current-limit cut: ' + ', '.join(k for k, t in (('current_limit_a', x), ('max_input_kw', kw),
                                                                           ('max_current_a', amp)) if not t) + ' missing'
        return None, info
    info['kw_per_a'] = round(kw / amp, 5)
    return round(x * kw / amp, 4), info
