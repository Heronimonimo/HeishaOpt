"""What goes into a plan and what comes out: the settings, the steps, the hot-water tank and the plan itself."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..config import CFG, setting_default

if TYPE_CHECKING:
    from .timers import Act

OFF_KW = CFG["heat_pump"]["off_kw"]  # kW drawn in heating mode with the compressor off (water pump)
OFF_KW_STOPPED = CFG["heat_pump"]["off_kw_stopped"]  # kW with the heat pump switched off in off steps (pump stopped)


@dataclass
class Settings:
    # the coordinator fills these from the setting entities: the defaults are theirs (min_on / min_off at 15-min steps)
    # €/K·h: the slope at and beyond the hard limits
    below_min_penalty: float = float(setting_default("below_min_penalty"))
    # how heavily a room off the target counts (plan/comfort.py; 0: only the limits count)
    comfort_weight: float = 0.0
    flow_min: float = CFG["target"]["t_low"]
    flow_max: float = float(setting_default("flow_max"))
    min_on_steps: int = 2
    min_off_steps: int = 1
    ramp: list | None = None         # [(heat fraction, electricity fraction)] per step after a start
    # kW above Q_min still counted as minimum load (block averages land there)
    minload_margin: float = float(setting_default("minload_margin"))
    # kW in an off step: the water pump running, or the unit idle when it is switched off
    off_kw: float = OFF_KW
    # the pump flows (l/min) the pump steering can set while heating, from the calibrated pump curve (Pump: steer pump
    # duty on); the plan takes per step the one with the least heat pump + pump electricity. Empty: the pump's usual
    # flow (the model's lpm)
    pump_flows: tuple = ()
    # hybrid: a second heat source (off: the heat pump alone, as before). The "boiler" fields hold for every kind:
    # a gas boiler or an electric element in the water circuit, a pellet stove or an airco in the room
    hybrid: bool = False
    hybrid_parallel: bool = False    # both may run at the same time (else one at a time; a room source always may)
    boiler_modulating: bool = True   # the source takes a level / water temperature (else on/off at its maximum)
    gas_eur_kwh: float = 0.0         # € per kWh of heat from a fuel: fuel price / (kWh per unit × efficiency)
    source_room: bool = False        # the source heats the room directly (pellet stove, airco), not the water
    source_elec: bool = False        # the source runs on electricity: each step's price ÷ its COP (src_cop_at)
    # the source is the heat pump's own backup heater (electric, COP 1): only next to the heat pump heating the house
    source_heater: bool = False
    src_cop7: float = 1.0            # COP of an electric source at +7 °C outdoor ...
    src_copm7: float = 1.0           # ... and at −7 °C (linear in between and beyond; never below 1); element: 1, 1
    # the source may be used (Hybrid: second heat source available now; off: the plan leaves it off)
    source_available: bool = True
    src_min_on_steps: int | None = None   # the source's own minimum on / off time in steps (None: the heat pump's)
    src_min_off_steps: int | None = None
    gas_kwh_m3: float = float(setting_default("hybrid_gas_kwh_m3"))         # kWh per m³ (for the m³ in the plan)
    boiler_eff: float = float(setting_default("hybrid_boiler_eff")) / 100
    boiler_min_kw: float = float(setting_default("hybrid_boiler_min_kw"))
    boiler_max_kw: float = float(setting_default("hybrid_boiler_max_kw"))
    # °C: the highest water temperature the boiler is asked for
    boiler_flow_max: float = float(setting_default("hybrid_boiler_flow_max"))


@dataclass
class Step:
    ts: float                        # unix seconds, start of step
    dt_h: float
    price: float                     # €/kWh, all-in
    t_out: float
    wind: float
    irr: float
    tmin: float
    target: float
    tmax: float
    hmin: float | None = None        # hard limits (None: the soft edge itself, no soft zone)
    hmax: float | None = None
    irr_slow: float | None = None    # 3 h smoothed irradiance (None: steady state, = irr)
    qmin: float | None = None        # the minimum load's heat (None: looked up; once per plan: plan/step_limits.py)
    qmax: float | None = None        # learned max output allowed in this step (with the alternative sensor if any)
    qmax_off: float | None = None    # learned max output without the alternative sensor
    q_limit: float | None = None     # the max output *Power limit for the plan* allows (None: no limit or it fits)
    qmax_cond: float | None = None   # the max output under the conditions alone, before the plan limit capped qmax
    # kW: the step's power limit (*Power limit for the plan* and the schedules on in it)
    p_limit: float | None = None
    # the max output next to the backup heater: the water is warmer, so at the current limit it is less (step_limits)
    qmax_heater: float | None = None
    source_ok: bool = True           # the backup heater fits under that limit next to the heat pump (step_limits)
    limit_by: tuple = ()             # what sets it: "plan" and / or schedule entity ids
    q_other: float = 0.0             # kW: the Other heat sources' heat into the room (observed now, fading out)
    hz_lim: float | None = None      # the frequency limit behind qmax: the unit's step at the reading it will see
                                     # (with the alternative sensor, its shifted reading, when that gives more)
    hz_lim_off: float | None = None  # the same without the alternative sensor (None: no sensor or not known)
    t_air_unit: float | None = None  # °C the air at the outdoor unit: the forecast t_out + the local shift
                                     # (model.local_air); the fitted model of the step is read there (unit_air),
                                     # the house's weather stays t_out. None: t_out (history/fit_run.py sets it)
    t_reading: float | None = None   # °C the heat pump's own outdoor reading expected in this step, alternative sensor
                                     # off: the forecast + the local shift (model.local_air, learned from that reading,
                                     # so = t_air_unit); the frequency limits (minimum, maximum) go by it.
                                     # None: t_out (history/fit_run.py sets it)
    # the same with the alternative sensor on: T + offset + slope·T (live.alt_expect; None: no sensor in use)
    t_reading_alt: float | None = None
    price_est: bool = False          # price from a forecast, not yet published
    rh: float | None = None          # outdoor relative humidity (%), None: not known (COP at the dry temperature)
    aux_on_kw: float = 0.0           # kW: the Unit heaters that run in this step with the compressor running (ADR-0010;
    aux_off_kw: float = 0.0          # ... and with it off); a heater of unknown power is not in them (model info)
    t_nom: float | None = None       # nominal room temperature (the previous plan's) for the building mass in the
                                     # backward pass (None: the target)
    # where the previous plan is after this step: the water's excess over the room (K) and the tank (°C), and what it
    # does in it (timers.Act). Only for which values this plan keeps (values.Nearby); None: not known
    x_nom: float | None = None
    tank_nom: float | None = None
    act_nom: Act | None = None
    heat_eur: float = 0.0            # €/kWh: what heat kept in the house is worth (step_limits.with_heat_value) ...
    make_eur: float = 0.0            # ... and what a kWh of heat costs to make, for the comfort and changing the heat
    price_nom: float | None = None   # €/kWh: the previous plan's price of this step (values.Nearby.known)
    counts: bool = True              # the target counts (False: outside the comfort hours, only the limits do)


@dataclass
class Plan:
    ok: bool = False
    message: str = ""
    steps: list = field(default_factory=list)
    cost: float = 0.0
    baseline_cost: float = 0.0       # € of a thermostat over the same hours, ending with as much heat in the house
    stored_heat_credit: float = 0.0  # € of the heat the plan leaves in the house above the thermostat's (included in
                                     # baseline_cost; < 0: the thermostat leaves more)
    energy_heat: float = 0.0
    energy_el: float = 0.0
    starts: int = 0
    comfort_kh_below: float = 0.0    # K·h below target
    gas_cost: float = 0.0            # € of the second heat source (fuel or electricity; included in cost)
    gas_m3: float = 0.0              # fuel units of the second heat source (m³ gas, kg pellets)
    tank_cost: float = 0.0           # € of the planned Tank runs' electricity (included in cost; ADR-0012)
    tank_el_kwh: float = 0.0         # kWh of electricity of the planned Tank runs (included in energy_el)
    tank_heat_kwh: float = 0.0       # kWh of heat the planned Tank runs give the tank
    tank_runs: int = 0               # planned Tank runs (a run of consecutive tank steps counts once)
    baseline_tank_cost: float = 0.0  # € of the heat pump's own reheat over the horizon (included in baseline_cost;


@dataclass
class TankIn:
    """The hot-water tank in the plan (ADR-0012; plan/tank_plan.py makes it from the Tank model): the tank temperature
    is one more continuous state (linear between `nodes`), a Tank run one more action. Per plan step: `fall` (K the
    tank falls outside a run), `gain` (K a whole run step adds; 0: no run allowed in the step: no learned run there, or
    its electricity above the step's power limit), the run's electricity `pel0 + pel1 · (tank − target)` (kW: the
    learned run's, else the run's heat over the fitted model's COP at the tank's water temperature) and `heat` (kW).
    Tank preloading (ADR-0012 decision 11): a run may go on up to `top` (the Maximum tank target; None: the target);
    above the target the fall grows by `fall2` K per K and the run's electricity by `pel2` kW per K (both 0 without
    preloading: the plan as before). The end value counts the tank only up to the target."""
    floor: float                     # °C: the Tank floor (a hard limit, its penalty like the room's)
    target: float                    # °C: the Normal tank target (a run ends there; a step that crosses it is partial)
    nodes: list                      # °C: the tank axis (floor − 1 … target + 1)
    min_run_steps: int               # the Minimum run time in plan steps: a run pauses earlier only at the target
    t0: float                        # °C: the tank now
    fall: list
    gain: list
    pel0: list
    pel1: list
    heat: list
    # €/K: the tank's shortfall below the target at the horizon end (the cost to reheat)
    end_k: float = 0.0
    # K: a run starts or continues only with the tank this far below the target
    below_k: float = float(CFG["tank"]["run_below_k"])
    run0: int = 0                    # plan steps a run in progress has run (0: none)
    top: float | None = None         # °C: the Maximum tank target (a run ends there; None: the target, no preloading)
    fall2: list | None = None        # K per K above the target: the extra fall there (None: 0)
    pel2: list | None = None         # kW per K above the target: the run's extra electricity there (None: 0)
    # the hot-water hours (tank_plan.run_hours; None: runs at any hour): per plan step whether a run may start in it and
    # whether a run past its Minimum run time may go on in it. In the other steps only for a tank that would fall below
    # the floor + rescue_k, and such a start counts as rescue_eur, so the plan doesn't let the tank run down for it
    start_ok: list | None = None
    go_ok: list | None = None
    rescue_k: float = float(CFG["tank"]["rescue_k"])
    rescue_eur: float = 0.0

    def __post_init__(self):
        if self.top is None or self.top < self.target:
            self.top = self.target
        n = len(self.fall)
        self.fall2 = list(self.fall2) if self.fall2 is not None else [0.0] * n
        self.pel2 = list(self.pel2) if self.pel2 is not None else [0.0] * n

    def after(self, k: int, tank: float) -> tuple[float, float]:
        """°C: the lowest and the highest the tank can be after step k from here (without and with a run)."""
        fallen = tank - (self.fall[k] + self.fall2[k] * max(0.0, tank - self.target))
        return fallen, max(fallen, min(self.top, fallen + self.gain[k]))
