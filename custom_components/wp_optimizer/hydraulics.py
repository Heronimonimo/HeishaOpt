"""The water side between the heat pump and the house: the pump and the circuit's resistance. Separate from the
refrigerant model (the machine, refrigerant.py) because it changes with the house: thermostatic valves, pump settings,
the fancoils in cooling, our own pump steering.

Pressure drop Δp = Δp_internal(Q) + k_ext·Q²: the heat pump's own part from the service manual (12 kPa at 14.3 l/min
on the 5 kW J, 22 at 20.1 on the 7, 32 at 25.8 on the 9: Δp ≈ 12·(Q/14.3)^1.85 kPa), the circuit's part learned.
The pump's electricity on the developer's unit, measured with the compressor off: 5.3 W + 1.98 W·(rpm/1000)³ at
l/min = −3.15 + 10.31·rpm/1000 (the radiator circuit; 28 W at ~2000 rpm)."""
from __future__ import annotations

PUMP_BASE_KW = 0.0053      # the pump's electronics while running
PUMP_K3 = 1.98e-3          # kW per (rpm/1000)³ on the radiator circuit
FLOW_A, FLOW_B = -3.15, 10.31   # l/min = a + b·rpm/1000 on the radiator circuit
DP_INT = (12.0, 14.3, 1.85)     # kPa at l/min, exponent: the heat pump's internal pressure drop (5 kW J)


def rpm_of_flow(lpm: float) -> float:
    return max(0.0, (lpm - FLOW_A) / FLOW_B * 1000.0)


def pump_kw(lpm: float) -> float:
    """The pump's electricity at a flow on the current circuit (0 when not pumping)."""
    if lpm <= 0.5:
        return 0.0
    return PUMP_BASE_KW + PUMP_K3 * (rpm_of_flow(lpm) / 1000.0) ** 3


def dp_internal_kpa(lpm: float) -> float:
    """The heat pump's own pressure drop (service manual) at a flow."""
    dp, q0, n = DP_INT
    return dp * (max(0.0, lpm) / q0) ** n
