"""What defrosts cost the plan, for a model that predicts the CLEAN-coil cycle (the series / refrigerant model). Not
for the service-manual COP tables: those are fitted to the unit's own hours, defrosts included (wet-bulb effective
air), so adding this to them would count the defrosts twice.

Per running hour at the air and humidity of a plan step:

    kWh = rate(series, air, rh) · level · (hp_kwh + heater part)

  rate     defrosts per running hour of public MID-metered units of the series (tools/modelbuild/defrostdiag.py, DFR3,
           9 Dec 2026, 1-minute data Nov 2025 - Dec 2026; defrost = negative heat ≥ 2 min and ≥ 0.05 kWh), by air band
           (2 K) and humidity band (< 80, 80-90, ≥ 90 %), pooled over the units by running hours
  level    the unit's own rate relative to the series' (units of one series differ 2-3×: J 159 ~1.4/h, J 607 ~0.5/h at
           −2..0 °C), learned from its counted defrosts (DefrostLevel), 1 until known
  hp_kwh   the heat pump's part of one defrost (no backup heater): the electricity over the defrost and 30 min after,
           beyond delivering the same net heat (the heat taken back from the water included) at the clean-coil COP
           (30-45 min after), plus the ice penalty of the interval before (the COP falling as the coil ices)
  heater   only when the backup heater may run (room heater not blocked, the air below its switch-on temperature) AND
           the service manual's deice-heater condition holds (per series, below): kWh per defrost with the heater, from
           the public units' defrosts that had it
"""
from __future__ import annotations

from dataclasses import dataclass

AIR_CENTERS = (-7.0, -5.0, -3.0, -1.0, 1.0, 3.0, 5.0, 7.0, 9.0, 11.0)   # °C: the bands' centres (2 K; ends open)
RH_BANDS = ("<80", "80-90", ">=90")

# defrosts per running hour by humidity band, per air band (AIR_CENTERS); None in the data: filled from the neighbour
RATE = {
    "J": {"<80": (0.56, 0.56, 0.56, 0.50, 0.36, 0.20, 0.10, 0.03, 0.02, 0.02),
          "80-90": (1.01, 1.02, 1.02, 0.96, 0.72, 0.30, 0.07, 0.03, 0.02, 0.02),
          ">=90": (1.35, 1.03, 1.19, 1.04, 0.87, 0.31, 0.06, 0.02, 0.02, 0.02)},
    "TC": {"<80": (0.29, 0.29, 0.29, 0.32, 0.35, 0.23, 0.12, 0.06, 0.06, 0.06),
           "80-90": (0.17, 0.17, 0.44, 0.50, 0.42, 0.21, 0.06, 0.06, 0.05, 0.05),
           ">=90": (0.09, 0.09, 0.36, 0.57, 0.41, 0.14, 0.07, 0.07, 0.06, 0.06)},
    "L": {"<80": (0.52, 0.28, 0.33, 0.43, 0.59, 0.60, 0.48, 0.19, 0.05, 0.05),
          "80-90": (0.70, 0.58, 0.66, 0.82, 0.72, 0.54, 0.37, 0.08, 0.02, 0.02),
          ">=90": (1.20, 0.83, 1.00, 0.87, 0.67, 0.31, 0.13, 0.04, 0.02, 0.02)},
    "M": {"<80": (0.17, 0.17, 0.17, 0.17, 0.16, 0.12, 0.05, 0.02, 0.02, 0.02),
          "80-90": (0.30, 0.30, 0.20, 0.24, 0.23, 0.17, 0.06, 0.03, 0.01, 0.01),
          ">=90": (0.19, 0.19, 0.25, 0.11, 0.25, 0.10, 0.03, 0.03, 0.03, 0.03)},
}
# kWh per defrost: the heat pump's part (clean-coil cost + ice penalty, medians over the units without the heater) and
# the backup heater's when it takes part (mean over the defrosts that had it)
HP_KWH = {"J": 0.23, "TC": 0.33, "L": 0.24, "M": 0.38}
HEATER_KWH = {"J": 0.17, "TC": 0.25, "L": 0.18, "M": 0.20}


def heater_condition(series: str, inlet: float | None, outlet: float | None, air: float, lpm: float | None) -> bool:
    """The service manual's condition for the backup heater during a deice (the heater only when it is enabled)."""
    i = inlet if inlet is not None else 99.0
    o = outlet if outlet is not None else 99.0
    if series == "J":                       # WH-MDC05/07/09J3E5: inlet < 27 °C, outlet < 10 °C or outdoor < −10 °C
        return i < 27.0 or o < 10.0 or air < -10.0
    if series == "TC":                      # T-CAP J: outlet < 7 °C, or flow < 20 l/min with outlet < 10 / inlet < 10
        return o < 7.0 or (lpm is not None and lpm < 20.0 and (o < 10.0 or i < 10.0 or air < -30.0))
    if series == "L":                       # L: outlet < 7 °C
        return o < 7.0
    if series == "M":                       # M: outlet or inlet < 7 °C
        return o < 7.0 or i < 7.0
    return False


def rate(series: str, air: float, rh: float | None) -> float:
    """Defrosts per running hour at this air (°C) and relative humidity (%), linear between the air bands."""
    tab = RATE.get(series)
    if tab is None:
        return 0.0
    row = tab["80-90" if rh is None else "<80" if rh < 80 else "80-90" if rh < 90 else ">=90"]
    if air <= AIR_CENTERS[0]:
        return row[0]
    if air >= AIR_CENTERS[-1]:
        return row[-1]
    k = int((air - AIR_CENTERS[0]) // 2.0)
    x = (air - AIR_CENTERS[k]) / 2.0
    return row[k] + x * (row[k + 1] - row[k])


@dataclass
class HeaterSetting:
    enabled: bool                  # the room heater is not blocked (select ..._room_heater_state)
    on_below: float | None = None  # °C: the heater's switch-on outdoor temperature (number ..._heater_on_outdoor_temp)
    kw: float | None = None        # kW: the heater's power, scales the series' kWh per defrost (3 kW reference)


def kwh_per_run_hour(series: str, air: float, rh: float | None, level: float = 1.0, heater: HeaterSetting | None = None,
                     inlet: float | None = None, outlet: float | None = None, lpm: float | None = None) -> tuple[float, float]:
    """(heat pump kWh, heater kWh) that defrosts add per hour of running at this step's weather and water."""
    n = rate(series, air, rh) * max(0.0, level)
    hp = n * HP_KWH.get(series, 0.0)
    h = 0.0
    if heater is not None and heater.enabled and (heater.on_below is None or air < heater.on_below) \
            and heater_condition(series, inlet, outlet, air, lpm):
        h = n * HEATER_KWH.get(series, 0.0) * ((heater.kw or 3.0) / 3.0)
    return hp, h


PRIOR_H = 20.0   # running hours of prior at the series' rate: the level moves from 1 as the unit's own defrosts come in


class DefrostLevel:
    """The unit's defrost rate relative to the series': (counted + PRIOR_H·r̄) / (expected + PRIOR_H·r̄), where expected
    sums the series' rate over the running minutes counted, r̄ the mean expected rate per running hour so far (so the
    prior weighs as PRIOR_H hours of the unit's own weather)."""

    def __init__(self, series: str):
        self.series, self.counted, self.expected, self.hours = series, 0, 0.0, 0.0

    def run_minutes(self, minutes: float, air: float, rh: float | None) -> None:
        self.expected += rate(self.series, air, rh) * minutes / 60.0
        self.hours += minutes / 60.0

    def defrost(self) -> None:
        self.counted += 1

    @property
    def level(self) -> float:
        rbar = self.expected / self.hours if self.hours > 0 else 0.0
        pr = PRIOR_H * rbar
        return (self.counted + pr) / (self.expected + pr) if self.expected + pr > 0 else 1.0
