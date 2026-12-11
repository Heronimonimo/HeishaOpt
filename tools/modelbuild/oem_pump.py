"""The circulation pump's electricity as the legacy Cycle-model fits assume it (moved out of the integration, which
now uses the installation's calibrated pump curve or the Model's KEYMARK declaration: pumping.PumpMixin.pump_kw_at).
Measured on one J unit with the compressor off: 5.3 W + 1.98 W·(rpm/1000)³ at l/min = −3.15 + 10.31·rpm/1000; the
J's internal pressure drop from the service manual (12 kPa at 14.3 l/min on the 5 kW, Δp ≈ 12·(Q/14.3)^1.85)."""
from __future__ import annotations

PUMP_BASE_KW = 0.0053
PUMP_K3 = 1.98e-3
FLOW_A, FLOW_B = -3.15, 10.31
DP_INT = (12.0, 14.3, 1.85)


def rpm_of_flow(lpm: float) -> float:
    return max(0.0, (lpm - FLOW_A) / FLOW_B * 1000.0)


def pump_kw(lpm: float) -> float:
    if lpm <= 0.5:
        return 0.0
    return PUMP_BASE_KW + PUMP_K3 * (rpm_of_flow(lpm) / 1000.0) ** 3


def dp_internal_kpa(lpm: float) -> float:
    dp, q0, n = DP_INT
    return dp * (max(0.0, lpm) / q0) ** n
