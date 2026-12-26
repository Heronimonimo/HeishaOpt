"""A step's comfort penalty and the tie-break on its heat, as Options and the backward pass count them (for the tests)."""
import importlib


def comfort_cost(s, st, t: float, q: float) -> float:
    """€ at room t and heat q."""
    SP = importlib.import_module("wpo.plan.step_physics")
    w_lo, w_hi = SP.soft_widths(st)
    pen = SP.soft_penalty(st.tmin - t, w_lo) + SP.soft_penalty(t - st.tmax, w_hi)
    return s.below_min_penalty * pen * st.dt_h + SP.TIE_BREAK * q * st.dt_h
