"""Refrigerant states for the model build: CoolProp's Helmholtz equation of state (HEOS) at every state (owner,
13 Dec 2026). Never CoolProp's bicubic / TTSE tables (their (p, T) states were wrong for R290: suction density 37
instead of 3.8 kg/m³), never the polynomial fits (those stay only for what the integration needs at runtime: the
saturation temperature, hardware/refrigerants/*.yaml).

The build needs CoolProp (pip install CoolProp; the GitHub build and test jobs install it); without it the first state
stops the job with a clear message.

Speed: the equation of state is called at grid nodes (0.05 K for one temperature, 0.1 K for two, 0.2 kJ/kg) and interpolated
linearly between them, the nodes computed on first use and kept (exact=True or WPO_PROPS_EXACT=1: no grid, every
state from the equation of state). State functions (temperatures °C, pressures MPa, kJ/kg, kg/m³):
  psat(t)                         saturation pressure (dew point)
  rho_v(t)                        saturated vapour density
  suction(te, sh)                 (density, enthalpy, entropy kJ/kgK) of the vapour at (p_sat(te), te + sh)
  dh_is(te, sh, tc)               isentropic enthalpy rise from that suction state to p_sat(tc)
  h_liq(tc, tl)                   liquid enthalpy at (p_sat(tc), tl): subcooled below tc
  t_ph(tc, h)                     temperature at (p_sat(tc), h): the discharge
"""
from __future__ import annotations

import math
import os

T0 = 273.15
CP_NAME = {'R32': 'R32', 'R290': 'n-Propane', 'R410A': 'R410A'}
STEP_T = 0.05          # K between temperature nodes (one temperature)
STEP_T2 = 0.1          # K between temperature nodes (two temperatures)
STEP_H = 0.2           # kJ/kg between enthalpy nodes
EXACT = os.environ.get('WPO_PROPS_EXACT') == '1'

_FLUID = 'R32'
_AS: dict = {}
_CACHE: dict = {}


def _cp():
    try:
        import CoolProp.CoolProp as CP
    except ImportError as e:                                   # the build cannot run without it
        raise SystemExit('the model build needs CoolProp for refrigerant states (pip install CoolProp); the '
                         'polynomial property fits were removed from the build on 13 Dec 2026') from e
    return CP


def use_fluid(name: str | None) -> None:
    """The refrigerant of the following states (a Series' refrigerant: R32, R290, ...)."""
    global _FLUID
    _FLUID = name or 'R32'


def fluid() -> str:
    return _FLUID


def _state():
    if _FLUID not in _AS:
        CP = _cp()
        _AS[_FLUID] = (CP, CP.AbstractState('HEOS', CP_NAME.get(_FLUID, _FLUID)))
    return _AS[_FLUID]


def t_crit() -> float:
    CP, a = _state()
    return a.T_critical() - T0


# ---- the equation of state (exact)

def _psat(t):
    CP, a = _state()
    a.update(CP.QT_INPUTS, 1.0, t + T0)
    return a.p() / 1e6


def _rho_v(t):
    CP, a = _state()
    a.update(CP.QT_INPUTS, 1.0, t + T0)
    return a.rhomass()


def _suction(te, sh):
    CP, a = _state()
    p = _psat(te) * 1e6
    if sh <= 0:
        a.update(CP.PQ_INPUTS, p, 1.0)
    else:
        a.update(CP.PT_INPUTS, p, te + sh + T0)
    return a.rhomass(), a.hmass() / 1e3, a.smass() / 1e3


def _h_ps(p_mpa, s):
    CP, a = _state()
    a.update(CP.PSmass_INPUTS, p_mpa * 1e6, s * 1e3)
    return a.hmass() / 1e3


def _dh_is(te, sh, tc):
    _, h, s = _suction(te, sh)
    return _h_ps(_psat(tc), s) - h


def _h_liq(tc, tl):
    CP, a = _state()
    p = _psat(tc) * 1e6
    if tl >= tc - 1e-6:
        a.update(CP.PQ_INPUTS, p, 0.0)
    else:
        a.update(CP.PT_INPUTS, p, tl + T0)
    return a.hmass() / 1e3


def _t_ph(tc, h):
    CP, a = _state()
    a.update(CP.HmassP_INPUTS, h * 1e3, _psat(tc) * 1e6)
    return a.T() - T0


# ---- grid nodes on first use, linear interpolation between them

def _node(key, fn, *x):
    c = _CACHE.setdefault((_FLUID, key), {})
    v = c.get(x)
    if v is None:
        v = c[x] = fn(*x)
    return v


def _lin1(key, fn, x, step, *fixed):
    if EXACT:
        return fn(*fixed, x)
    i = math.floor(x / step)
    u = x / step - i
    k = key + fixed
    g = lambda xi: fn(*fixed, xi * step)
    a, b = _node(k, g, i), _node(k, g, i + 1)
    if isinstance(a, tuple):
        return tuple(p + u * (q - p) for p, q in zip(a, b))
    return a + u * (b - a)


def _lin2(key, fn, x, y, sx, sy, *fixed):
    if EXACT:
        return fn(*fixed, x, y)
    i, j = math.floor(x / sx), math.floor(y / sy)
    u, v = x / sx - i, y / sy - j
    g = lambda xi, yj: fn(*fixed, xi * sx, yj * sy)
    k = key + fixed
    f00, f10 = _node(k, g, i, j), _node(k, g, i + 1, j)
    f01, f11 = _node(k, g, i, j + 1), _node(k, g, i + 1, j + 1)
    return (1 - u) * (1 - v) * f00 + u * (1 - v) * f10 + (1 - u) * v * f01 + u * v * f11


def psat(t: float) -> float:
    return math.exp(_lin1(('lnp',), _lnp, t, STEP_T))


def _lnp(t):
    return math.log(_psat(t))


def rho_v(t: float) -> float:
    return _lin1(('rhov',), _rho_v, t, STEP_T)


def suction(te: float, sh: float) -> tuple:
    return _lin1(('suc',), _suction_te, te, STEP_T, float(sh))


def _suction_te(sh, te):
    return _suction(te, sh)


def dh_is(te: float, sh: float, tc: float) -> float:
    return _lin2(('dhis',), _dh_is_te_tc, te, tc, STEP_T2, STEP_T2, float(sh))


def _dh_is_te_tc(sh, te, tc):
    return _dh_is(te, sh, tc)


def h_liq(tc: float, tl: float) -> float:
    return _lin2(('hliq',), _h_liq, tc, tl, STEP_T2, STEP_T2)


def t_ph(tc: float, h: float) -> float:
    return _lin2(('tph',), _t_ph, tc, h, STEP_T2, STEP_H)


def clear_cache() -> None:
    _CACHE.clear()
