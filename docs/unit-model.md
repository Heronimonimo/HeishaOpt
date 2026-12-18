# The unit model and its fit

HeishaOpt's unit maps are solved from one physical model of the heat pump, the **Cycle model** (called the Simple model until 16 Dec 2026). This page describes it as the code computes it ([`cycle_model/model.py`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/cycle_model/model.py), [`cycle_model/cycle.py`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/cycle_model/cycle.py)), how it is fitted, and how a map is built from it. The terms (Model, Series, Fit round, Recipe, Verified limit, Fitted maximum, Map electricity, Auxiliary load, ...) are those of the [GLOSSARY](https://github.com/Heronimonimo/HeishaOpt/blob/dev/GLOSSARY.md).

- **What is modelled:** one outdoor unit in heating, in steady state: compressor, condenser (the plate exchanger), outdoor coil with its fan, and the average cost of frost and defrosts. Hot water, cooling (except an optional fit check) and start-ups are not in it.
- **What it is fitted on:** public data only: the Panasonic capacity tables of the service manuals and the HP KEYMARK declared points (EN 14825 / EN 14511). No data of a live unit enters the fit.
- **What a unit map is:** the fitted model solved on a grid per Model: outdoor humidity, pump flow, outdoor air, return water and compressor frequency, giving the heat to the water and the Map electricity at every point ([ADR-0009](adr/0009-unit-maps-built-per-model.md), [Unit maps](unit-maps.md)).
- **Which fit:** maps are built only from the parameter sets of the Current round ([ADR-0011](adr/0011-fit-rounds-verified-limits-and-dashboard.md)); today that is round R0.

One parameter set covers one Series. Most parameters are shared by the Series' Models; a few (the fan scale `fs_<code>`, the fitted maximum `fm_<code>_<band>`) belong to one Model. The [parameter table](#parameters) lists them all.

## The model step by step {#the-model}

The model answers one question: at outdoor air $T_a$, relative humidity $\varphi$, water outlet $T_w$ and return $T_r$, what frequency $f$ and electricity $P$ give the heat $Q$? With the frequency given instead (as the map build does), it returns the heat at that frequency. Refrigerant states (saturation pressure, densities, enthalpies, the isentropic compression) come from CoolProp's equation of state for the Series' refrigerant ([`cycle_model/props.py`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/cycle_model/props.py)).

### Condensing temperature {#condensing}

The condenser is the plate exchanger on the water side. By default (no `ua` in the set, so in every R0 set):

$$
T_c = T_w + 3 + b \cdot \frac{Q_{run}}{x_{ref}} \cdot (1 - s)
$$

where

- $T_c$: the condensing temperature (°C), $T_w$ the water outlet (°C);
- $3$ K: a fixed approach;
- $b$ ([`b`](#p-b)): the load approach, K at $x_{ref}$; $s$ ([`split`](#p-split)): its share on the evaporator side, so $1 - s$ is the condenser's;
- $Q_{run}$: the heat while running (kW), equal to $Q$ unless defrosts cost heat ([below](#defrost)); $x_{ref} = 5$ kW (the set's `xref`).

With [`ua`](#p-ua) set, the condenser is a heat exchanger instead: the water warms from $T_r$ to $T_w$ against a constant $T_c$, with $Q = UA \cdot \text{LMTD}$:

$$
T_c = \frac{E \cdot T_w - T_r}{E - 1}, \quad E = \exp\left(\frac{UA \cdot (T_w - T_r)}{Q}\right)
$$

### Liquid temperature (subcooling) {#liquid}

The liquid leaving the condenser sets the enthalpy $h_l$ the evaporator starts from. [`sc_mode`](#p-sc_mode) chooses the rule. With $T_r' = \min(T_w - 0.5,\ T_r)$:

- `fixed` (0): $T_l = T_c - 3$ K.
- `ret` (1, every R0 set): the liquid is cooled towards the return water, $T_l = \max\left(T_r',\ \min\left(T_c - 1,\ T_r' + a_{sc}\right)\right)$, with $a_{sc}$ = [`asc`](#p-asc) (2 K by default). With [`ksc`](#p-ksc) set, $a_{sc} + k_{sc} \cdot \max(0, T_c - 40)$ replaces $a_{sc}$.
- `lin` (2): $T_l = T_c - 3 - k_{dt} \cdot \left((T_w - T_r) - 5\right)$ ([`kdt`](#p-kdt)).
- `eps` (3): $T_l = \max\left(T_r',\ \min\left(T_c - 1,\ T_r' + (1 - \varepsilon)(T_c - T_r')\right)\right)$ ([`eps`](#p-eps)).
- `rettw` (4): as `ret` with $a_{sc} + a_1 \cdot (T_w - 35)$ ([`a1`](#p-a1)).

### Outdoor coil and evaporating temperature {#coil}

The fan speed follows the compressor frequency. With [`fan_slope`](#p-fan_slope) 0 (every R0 set) it is the Series' fan curve: a line through three points $(f_i, n_i)$ (the Series file's `fan_curve`; without one the J's 520 / 560 / 670 rpm at 33 / 47 / 60 Hz), the lower part not below 300 rpm, the upper part not above 900 rpm. Then

$$
n = \min\left(1100,\ \max\left(250,\ \left(n_{curve}(f) \cdot k_{fan} + c_{ta} \cdot (7 - T_a)\right) \cdot \sigma_m\right)\right)
$$

where $k_{fan}$ is [`fan_sc`](#p-fan_sc) (1 unless fitted), $c_{ta}$ is [`fan_ta`](#p-fan_ta) (0 in R0) and $\sigma_m$ is the Model's fan scale [`fs_<code>`](#p-fs) (1 for the Series' reference Model, the first in its list). With `fan_slope` above 0, $n_{curve}(f)$ is replaced by $n_{20} + s_f \cdot (f - 20)$ ($n_{20}$: [`fan_r20`](#p-fan_r20), $s_f$: `fan_slope`). With [`fan_tie`](#p-fan_tie) set, the second Model of the tied pair takes the first one's fan scale times `fan_tie`.

The air flow through the coil scales with the fan speed:

$$
g_{eff} = g \cdot \left(\frac{n}{520}\right)^{n_g} \cdot a_m
$$

with $g$ ([`g`](#p-g)) the air flow in kg/s at 520 rpm, $n_g$ ([`fan_exp`](#p-fan_exp), 0.75) and $a_m$ the Model's air-flow scale [`air_<code>`](#p-air) (1 unless the set has one). With [`ki`](#p-ki) set, frost lowers it: $g_{eff} / (1 + k_i \cdot F)$, $F$ the frost in g/kg below.

The **coil surface temperature** $T_s$ is the temperature at which the air, cooled from its state to saturation at $T_s$, gives the evaporator duty $Q_e$:

$$
Q_e = g_{eff} \cdot \left(h_a - h_{sat}(T_s)\right)
$$

where $h_a$ is the moist-air enthalpy at $T_a$ and $\varphi$ (kJ/kg dry air) and $h_{sat}(T_s)$ that of saturated air at $T_s$; below 0 °C the water leaves as ice, so $h_{sat}$ is lowered by the heat of fusion of its moisture. The duty is 0 when $T_s \ge T_a$. $T_s$ is solved in $[T_a - 40, T_a]$ (a safeguarded Newton, `cycle.surface_temp`).

The **evaporating temperature** is a fixed 2 K plus the load approach below the surface:

$$
T_e = T_s - 2 - b \cdot x \cdot s, \quad x = \frac{Q}{x_{ref}}
$$

(with the option `coil_phys`: $T_e = T_s - u_e \cdot Q_e$, [`ue`](#p-ue), no fixed 2 K.)

### Compressor {#compressor}

The pressure ratio is $r = p_{sat}(T_c) / p_{sat}(T_e)$. The compressor has two efficiencies.

**Volumetric efficiency** (the delivered share of the swept volume):

$$
\eta_{vol} = \max\left(0.15,\ 1 - c_v \cdot \left(r^{1/1.15} - 1\right) - k_v \left(\frac{f}{50}\right)^2 - k_{v1} \frac{f}{50} - k_l \cdot \frac{50}{f} \cdot \frac{r - 1}{3}\right)
$$

$c_v$ ([`cv`](#p-cv)) is the clearance (re-expansion) loss, bounded by [`cv_range`](#p-cv_range). The speed and leakage terms $k_v$, $k_{v1}$, $k_l$ ([`kv`](#p-kv), [`kv1`](#p-kv1), [`kl`](#p-kl)) are 0 unless freed; none is used in R0. The option `etav_form: lin` replaces the ratio term by $c_{v0} + c_v \cdot (r - 1)$ ([`cv0`](#p-cv0)).

**Isentropic efficiency**, the overall efficiency from electricity to refrigerant (motor and inverter losses included):

$$
\eta_{is} = \max\left(0.2,\ e_0 - e_1 \cdot \left(\ln r - \ln r_0\right)^2 - k_s \left(\frac{f}{50}\right)^2 - k_{s1} \frac{f}{50} - e_0 \cdot k_{hr} \cdot \left(\frac{\max(0, f - 60)}{30}\right)^2\right)
$$

$e_0$ ([`e0`](#p-e0)) is the peak efficiency, reached at the pressure ratio $r_0$ ([`r0`](#p-r0)); $e_1$ ([`e1`](#p-e1)) the curvature in $\ln r$; $k_s$ ([`ks`](#p-ks)) the speed loss. $k_{s1}$ ([`ks1`](#p-ks1)) and $k_{hr}$ ([`khr`](#p-khr)) are 0 unless set.

**Mass flow and enthalpies.** Per Hz of compressor frequency:

$$
\dot m = V \cdot z \cdot \rho_s \cdot \eta_{vol}, \quad w = \frac{\Delta h_{is}}{\eta_{is}}
$$

where

- $V$: the displacement per revolution (m³, Series file `compressor_displacement_m3`); $z$: revolutions per second per HeishaMon Hz (Series file `compressor_rps_per_hz`, 1.0 when absent; never fitted);
- $\rho_s$, $h_s$: density and enthalpy of the suction gas at $p_{sat}(T_e)$ and $T_e + 5$ K (superheat [`sh`](#p-sh), 5 K);
- $\Delta h_{is}$: the isentropic enthalpy rise from the suction state to $p_{sat}(T_c)$; $w$ the work per kg.

The heat to the water and the compressor input per Hz are

$$
q_{Hz} = \dot m \cdot \left(h_s + 0.95\, w - h_l\right), \quad p_{Hz} = \dot m \cdot w
$$

with $h_l$ the liquid enthalpy at $p_{sat}(T_c)$ and $T_l$. 95 % of the compressor input reaches the refrigerant; 5 % is lost from the shell. With the internal leak [`kleak`](#p-kleak) set, the capacity is carried by the net flow ($\eta_{vol}$ less the leak share) and the work by the gross flow. With the T-CAP subcooler bypass ([`sub_b`](#p-sub_b), [`sub_e`](#p-sub_e)) the bypass gas lowers the suction superheat. Neither is in an R0 set.

### The fixed point: frequency, heat and the coil {#fixed-point}

The coil depends on the evaporator duty, which depends on the frequency, which depends on the cycle. `power()` solves this by four passes, starting from $Q_e = 0.75\, Q$ and $f = Q / 0.15$:

1. fan speed $n(f)$ and air flow $g_{eff}$;
2. surface temperature $T_s$ from $Q_e$, then $T_e$;
3. the cycle at $(T_e, T_c, f)$: $q_{Hz}$, $p_{Hz}$;
4. the frequency $f = Q_{run} / q_{Hz}$ (or kept, when the frequency is given), the condenser heat $Q_g = f \cdot q_{Hz}$, and the next duty $Q_e = \max(0.05,\ Q_g - 0.95\, f \cdot p_{Hz})$.

From the second pass on, with defrosts as heat lost, the defrost share $L$ of the last pass sets $Q_{run} = Q / (1 - L)$ and $T_c$, $T_l$ are recomputed with it. With [`ush`](#p-ush) set, a shell heat loss $u_{sh} \cdot (T_{dis} - T_a)$ is added to what the compressor must make up and taken off the heat.

With the frequency given (the map build), the delivered heat is $Q = f \cdot q_{Hz} \cdot (1 - L)$, and the map build repeats the solve until the heat it assumed for $T_w$ is the heat returned ([below](#maps)).

### Electricity {#electricity}

The compressor with its inverter:

$$
P_{comp} = f \cdot p_{Hz} + p_f \cdot \frac{f}{50} + W_l + k_q \cdot \left(f \cdot p_{Hz}\right)^2 + k_{cu} \cdot \rho_{cu} \cdot \left(50\, p_{Hz}\right)^2
$$

Only the first term is used in R0. The others are optional: friction $p_f$ ([`pf`](#p-pf)), a constant running loss $W_l$ ([`wl`](#p-wl); kept at 0 since ADR-0010), a loss in the square of the compressor power $k_q$ ([`kq`](#p-kq)), and the copper loss $k_{cu}$ ([`kcu`](#p-kcu)) with $\rho_{cu} = 1 + 0.0039 \cdot (T_{dis} - 80)$ when `kcut` is set, else 1.

The outdoor fan:

$$
P_{fan} = \min\left(0.200,\ P_{fan,0} \cdot \left(\frac{n}{520}\right)^3\right)
$$

with $P_{fan,0}$ ([`fan0`](#p-fan0)) the fan input at 520 rpm, 0.020 kW unless fitted.

The **Map electricity** is

$$
P = P_{comp} + P_{fan} + P_{def}
$$

with $P_{def}$ the defrost electricity of the electricity forms below (0 in R0, where defrosts cost heat). It holds no Auxiliary load ([ADR-0010](adr/0010-map-electricity-and-auxiliary-loads.md)). The integration adds, where they run, the **Auxiliary loads** the map header declares ([`aux_loads.py`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/aux_loads.py)):

- the **Electronics**: the Model's KEYMARK standby power $P_{SB}$ (a Model without one is refused);
- the **pump**: in the header for the record as the Internal pump share at the rated flow, $Q_v \cdot \Delta p_{int}(Q_v) / \eta_{pump}$, with $\Delta p_{int}$ scaled with $Q_v^2$ from the Model's rated flow and internal pressure drop, and $\eta_{pump}$ from EN 14511-3:2022 Annex F (`config/aux_loads.yaml`); the integration counts the pump from its own calibration or history;
- the **Unit heaters** of the Series file (power, switching temperatures).

The fit removes the same loads from every KEYMARK point first ([below](#points)), so each is counted once.

### Defrosts {#defrost}

Frost forms where the coil surface is below 0 °C. The frost per kg of air (g/kg) is the humidity the air gives up down to saturation at the surface:

$$
F_0 = 1000 \cdot \max\left(0,\ \omega_a - \omega_{sat}(T_s)\right) \text{ for } T_s < 0, \text{ else } 0
$$

($\omega$: humidity ratio, kg water per kg dry air). [`dform`](#p-dform) chooses the form; R0 uses `ramp` (3), where the deposit counts fully only from [`fw`](#p-fw) below [`ts0`](#p-ts0):

$$
F = F_0 \cdot \min\left(1,\ \frac{\max(0,\ t_{s0} - T_s)}{f_w}\right)
$$

($t_{s0} = 0$ °C, $f_w = 3$ K in R0). The share of the running time's heat lost to defrosts is

$$
L = \min\left(0.5,\ d \cdot F^{p_d}\right)
$$

with $d$ ([`d`](#p-d)) the defrost level and $p_d$ ([`dpow`](#p-dpow), 1). The other forms: `share` (0) as `ramp` without the ramp; `spread` (4) $F_0$ averaged over a surface spread evenly over $T_s \pm f_w/2$; `tri` (2) $L = \min(0.5,\ d \cdot \varphi \cdot \max(0, 1 - |T_a - d_{t0}| / d_{tw}))$ ([`dt0`](#p-dt0), [`dtw`](#p-dtw)), independent of the coil; `abs` (1) an electricity $d \cdot g_{eff} \cdot F$ in kW. With [`frte`](#p-frte) set, the frost is keyed to $T_e + \delta$ instead of $T_s$.

How the loss enters, by [`dheat`](#p-dheat):

- **Heat lost** (`dheat` 1, every R0 set): the unit runs at $Q_{run} = Q / (1 - L)$ between defrosts and delivers $Q = (1 - L) \cdot Q_{run}$ at the same average electricity; $P_{def} = 0$. For the last pass, $L$ is taken at the final $T_s$.
- **Electricity** (`dheat` 0): the heat is the running heat, and $P_{def} = P_{comp} \cdot L / (1 - L)$ (or the `abs` form's kW).

Both give about the same COP; with heat lost, the heat per Hz falls as well. The defrosts are in the map on average: single defrosts are not modelled.

### Capacity limits {#limits}

**Frequency limits.** The fit reads, per Model, the Verified limits of the Model file and otherwise the Proposal of the Series' Frequency log (`limits.inputs`); never a fitted value. Per outdoor temperature it uses the row with the highest `outdoor_c` at or below $T_a$ (`cycle.fminmax`): its `min_hz` and `max_hz`. The map uses the limits a Unit uses (`limits.resolve`, [How it works](how-it-works.md)): a Verified limit; else for the maximum the current round's Fitted maximum of the band (or a Proposal where the fit has none, or under a known colder step); else the Proposal. Every value carries its origin (verified with its date, proposal, fitted with its round) in the map header.

**Maximum steps.** A Model's `frequency_max_steps` (a maximum per range of outdoor temperature, flat between steps) that is known (an owner's or a manual's value) is always a hard ceiling in the fit: a point solved above it is computed at it, and it is never a target.

**Panasonic's step pattern** (owner, 18 Dec 2026). Every J, L and K with known steps changes its maximum at a reading of −4 and +4 °C (and at −11 °C; the L also at +9 °C). A Model without steps of its own takes that pattern from its grid maxima (`limits.pattern_steps`): up to −4 °C the −7 °C value, up to +4 °C the +2 °C value, warmer the +7 °C value; a step at −11 °C when −15 °C is higher than −7 °C, at +9 °C when +12 °C is lower than +7 °C. Between grid points HeishaOpt then uses the step, not the warmer grid point's value. The steps go to the manifest with the origin of their grid point and `placed: panasonic step pattern`; the fit never reads them (only Verified limits and Proposals).

**Fitted maximum.** For the Models a Recipe names (`--fit-max-models`), the maximum is a parameter per outdoor band, [`fm_<code>_c/m/w`](#p-fm):

- `c` for $T_a \le -7$ °C, `m` for $-7 < T_a < 5$ °C, `w` for $T_a \ge 5$ °C.

The fit takes it from the points pinned at the maximum ([below](#points)). The round stores the bands in its `round.yaml` (`fitted_max`), rounded to 0.5 Hz, never rising with the outdoor temperature and not above a known colder step ([`fitted_max.py`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/fitted_max.py)); those stored values, not the raw parameters, are what the map's limits use. In R0, 7 Models have one (UD03JE5, UD05JE5, UD07JE5, UD09JE5, UDZ05KE5, UDZ07KE5, UDZ09KE5).

**Cold and hot water throttle.** For the points pinned at the maximum, the maximum is lowered in the cold at a high water temperature:

$$
f_{max} = \max\left(20,\ f_{max,nom} - k_w \cdot \max(0,\ T_w - 35) \cdot \max(0,\ t_0 - T_a)\right)
$$

with [`kw`](#p-kw) in Hz per K² and [`t0`](#p-t0) in °C. This term lives in the fit only: it shapes how the fitted maximum is read from the table points, but the map does not apply it (the map's frequency axis runs to the highest maximum, and the integration applies the limits).

**Current limit.** The service manual's Total Running Current Control caps the unit's input. The map build converts it to kW from the Model file:

$$
P_{lim} = I_X \cdot \frac{P_{in,max}}{I_{max}}
$$

with $I_X$ = `current_limit_a`, $P_{in,max}$ = `max_input_kw` and $I_{max}$ = `max_current_a` (the same specification line). On the Map electricity the limit is $P_{lim} - P_{SB}$. Along each frequency column, the first point above it is replaced by the heat interpolated to the limit, and that value is held for the higher frequencies. A missing value means no cut (the header says which). In the fit, a current limit applies only to points pinned at the maximum, and only when the set has [`pfac`](#p-pfac): $P \le 0.230 \cdot I_X \cdot p_{fac} - P_{SB}$, the frequency lowered by bisection until it holds. No R0 set has `pfac`.

**Column end.** A map column also ends where the heat no longer rises with the frequency (the points above are left empty), and where the lowest frequency is already above the current limit.

**COP cap.** Where the air is warmer than the water the lift goes to 0 and the modelled work with it. The map build caps the COP at `cop_cap` from [`config/maps.yaml`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/config/maps.yaml) (20): a cell with $Q > 20 \cdot P$ keeps its heat and gets $P = Q / 20$.

### Heat and COP on the map {#maps}

At each grid point (frequency $f$, air $T_a$, return $T_r$, humidity $\varphi$, flow $\dot V$ in l/min) the map build ([`build_maps.py`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/build_maps.py)) starts from $Q = \max(0.3,\ 0.13 f)$ and repeats, at most 12 times, until the heat changes less than 0.1 W:

$$
T_w = T_r + \frac{Q}{c_w \cdot \dot V}, \quad Q \leftarrow Q_{model}(f, T_a, T_w, T_r, \varphi)
$$

with $c_w \approx 0.0698$ kW per (l/min · K). The map stores $Q$ and the Map electricity $P$ (after the COP cap and the current limit). The COP the map implies is

$$
\text{COP} = \frac{Q}{P}
$$

and the integration's COP is $Q / (P + P_{aux})$, with the Auxiliary loads it adds.

The grid ([`config/maps.yaml`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/config/maps.yaml); ranges from the Series file's `operating_range.heating` and the limits): humidity 50–100 % in steps of 5 %; flow from the Series' minimum to maximum in geometric steps of 20 %; outdoor air over the operating range in steps of 1 K; return water from 5 K below the lowest outlet to the highest outlet in steps of 4 K; frequency from the lowest `min_hz` to the highest `max_hz` of the Model's limits in steps of 4 Hz.

## Parameters {#parameters}

**Scope:** *per Series* is fitted (or fixed) once for all Models of a Series; *per Model* belongs to one Model (its code in the name); *Recipe* is set by the fit's options for the Series and stored in the set unchanged; *hardware* comes from the Series or Model file with its source. *R0* gives the values of the 13 R0 sets (`rounds/R0/params/*.json`, key `params`); *clamp* is the bound `make_unpack` applies while fitting.

**Fitted in R0:** every set fits `cv`, `e0`, `e1` and `g` (the base parameters; `d` and `fw` are fixed by the Recipe, listed under `_fixed`), plus those listed in its `free_final`: `ks` and `r0` in all 13 sets, the fan scales `fs_<code>` of every Model but the reference, the fitted maxima `fm_<code>_c/m/w` of 7 Models (sets JS, JS5, K) and `kw`, `t0` in the same 3 sets. `free_final` lists only the parameters freed on top of the base ones.

### Parameters of the R0 sets

| Symbol | Name in the code / parameter files | Unit | Meaning | Typical range | Scope |
|---|---|---|---|---|---|
| <a id="p-b"></a>$b$ | `b` | K | Load approach at $x_{ref}$ = 5 kW, split over evaporator and condenser | 3.0 in all R0 sets; clamp 0.3–10 when fitted | Recipe (fixed) |
| <a id="p-split"></a>$s$ | `split` | – | Evaporator share of the load approach $b$ | 0.5 in all R0 sets; clamp 0.05–0.95 | Recipe (fixed) |
| <a id="p-cv"></a>$c_v$ | `cv` | – | Clearance (re-expansion) loss of $\eta_{vol}$ | 0.010–0.045 (most sets at 0.045, the upper end; HS12 at 0.010, the lower); clamp `cv_range` | per Series, fitted |
| <a id="p-cv_range"></a> | `cv_range` | – | Bounds of `cv`: the physical range of a rolling-piston compressor's re-expansion loss | [0.01, 0.045] in all R0 sets | Recipe |
| <a id="p-e0"></a>$e_0$ | `e0` | – | Peak isentropic (overall) efficiency | 0.79–0.95; clamp ≤ 0.95 (TC16 at it) | per Series, fitted |
| <a id="p-e1"></a>$e_1$ | `e1` | – | Curvature of $\eta_{is}$ in $\ln r$ around $r_0$ | 0.14–0.48 | per Series, fitted |
| <a id="p-r0"></a>$r_0$ | `r0` | – | Pressure ratio at which $\eta_{is}$ peaks | 2.0–4.14 (5 sets at the lower clamp 2.0); clamp 2.0–4.5; default 3 when not fitted | per Series, fitted |
| <a id="p-ks"></a>$k_s$ | `ks` | – | Speed loss of $\eta_{is}$, $k_s (f/50)^2$ | 0–0.075 (most sets 0); clamp 0–0.5 | per Series, fitted |
| <a id="p-g"></a>$g$ | `g` | kg/s | Coil air flow at 520 rpm | 0.28–1.5 (HS12 at the upper clamp); clamp 0.2–1.5 | per Series, fitted |
| <a id="p-d"></a>$d$ | `d` | (g/kg)<sup>−1</sup> | Defrost level: $L = d \cdot F$ | 0.2045 (L: 0.23); fixed by `--fix` in R0 | Recipe (fixed) |
| <a id="p-dform"></a> | `dform` | – | Defrost form: 0 share, 1 abs, 2 tri, 3 ramp, 4 spread | 3 (ramp) in all R0 sets | Recipe |
| <a id="p-dheat"></a> | `dheat` | – | 1: defrosts cost heat ($Q = (1 - L) Q_{run}$); 0: they cost electricity | 1 in all R0 sets | Recipe |
| <a id="p-fw"></a>$f_w$ | `fw` | K | Width of the frost ramp (ramp form) or the surface spread (spread form) | 3.0 (fixed); clamp 0.3–12 | Recipe (fixed) |
| <a id="p-sc_mode"></a> | `sc_mode` | – | Liquid rule: 0 fixed, 1 ret, 2 lin, 3 eps, 4 rettw | 1 (ret) in all R0 sets | Recipe |
| <a id="p-fan_exp"></a>$n_g$ | `fan_exp` | – | Exponent of the coil air flow on the fan speed | 0.75 | Recipe |
| <a id="p-fan_slope"></a> | `fan_slope` | rpm/Hz | Fan speed per Hz above 20 Hz; 0 uses the Series' fan curve | 0 in all R0 sets | Recipe |
| <a id="p-fan_r20"></a>$n_{20}$ | `fan_r20` | rpm | Fan speed at 20 Hz when `fan_slope` > 0 | 445 (stored, unused in R0) | Recipe |
| <a id="p-fan_ta"></a>$c_{ta}$ | `fan_ta` | rpm/K | Extra fan speed per K below 7 °C outdoor | 0 | Recipe |
| <a id="p-fan_tie"></a> | `fan_tie` (with `fan_tie_pair`) | – | The second Model of the pair gets the first one's fan scale × this; 0: each its own | 0; J: 1.0 (the 9J on the 7J) | Recipe |
| <a id="p-fs"></a>$\sigma_m$ | `fs_<code>` | – | The Model's fan speed scale on the Series' fan curve (fan power and coil air flow together) | 0.74–1.74; clamp 0.7–1.8; the reference Model has none (1.0) | per Model, fitted |
| <a id="p-fm"></a>$f_{max,nom}$ | `fm_<code>_c`, `fm_<code>_m`, `fm_<code>_w` | Hz | Fitted maximum frequency in the cold (≤ −7 °C), mid (−7..5 °C) and warm (≥ 5 °C) band | 37–120 (UDZ07KE5 warm at the upper clamp, UD07JE5 warm 111); clamp 25–120; the round stores them non-rising, to 0.5 Hz | per Model, fitted (7 Models in R0) |
| <a id="p-kw"></a>$k_w$ | `kw` | Hz/K² | Cold and hot water throttle of the maximum (fit only) | 0.032–0.062; clamp 0–0.5 | per Series, fitted (3 sets) |
| <a id="p-t0"></a>$t_0$ | `t0` | °C | Outdoor temperature below which the throttle acts | 6.5–15 (JS at the upper clamp); clamp −20..15 | per Series, fitted (3 sets) |

Every R0 set also stores `_fixed` (the parameters held by `--fix`: `fw`, `d`) and the top-level `xref` (5 kW) and `w_datasheet` (2000), next to the fit's options in `opt`.

### Other parameters the code knows

All are optional: absent from a set, they take the default shown and the term they belong to is off (a speed or loss term at 0) or at its fixed value. START and STEP in `model.py` give the fit's start value and first step when one is freed.

| Symbol | Name in the code / parameter files | Unit | Meaning | Default; clamp | Scope |
|---|---|---|---|---|---|
| <a id="p-kv"></a>$k_v$ | `kv` | – | Quadratic speed loss of $\eta_{vol}$ | 0; 0–0.5 | per Series |
| <a id="p-kv1"></a>$k_{v1}$ | `kv1` | – | Linear speed loss of $\eta_{vol}$ | 0; 0–0.5 | per Series |
| <a id="p-kl"></a>$k_l$ | `kl` | – | Leakage on $\eta_{vol}$, larger at low speed | 0; 0–0.5 | per Series |
| <a id="p-ks1"></a>$k_{s1}$ | `ks1` | – | Linear speed loss of $\eta_{is}$ | 0; 0–0.5 | per Series |
| <a id="p-khr"></a>$k_{hr}$ | `khr` | – | Relative drop of $e_0$ at 90 Hz (above 60 Hz) | 0; fixed only (`--fix`) | per Series |
| <a id="p-e1_rel"></a> | `e1_rel` | – | Bounds of $e_1 / e_0$ | none | Recipe |
| <a id="p-cv0"></a>$c_{v0}$ | `cv0`, with `etav_form: lin` | – | Constant term of the linear $\eta_{vol}$ form | 0; 0–0.3 | per Series |
| <a id="p-etav_form"></a> | `etav_form` | – | `lin`: $\eta_{vol} = 1 - c_{v0} - c_v (r - 1)$; else the power form | power form | Recipe |
| <a id="p-kleak"></a> | `kleak` | – | Internal leak, discharge to suction, as a share of the 50 Hz swept flow at Te 0 / Tc 40 °C | 0; 0–0.5 and at most 15 % of the gross flow at 30 Hz, ratio 7 | per Series |
| <a id="p-pf"></a>$p_f$ | `pf` (with `pf_range`) | kW | Friction loss at 50 Hz, $p_f f / 50$ | 0; 0–0.5 or `pf_range` | per Series |
| <a id="p-pf_range"></a> | `pf_range` | kW | Bounds of `pf` | none | Recipe |
| <a id="p-wl"></a>$W_l$ | `wl` | kW | Constant running loss | 0 (ADR-0010: stays 0); 0–0.3 | per Series |
| <a id="p-kq"></a>$k_q$ | `kq` | 1/kW | Loss in the square of the compressor power | 0; 0–0.5 | per Series |
| <a id="p-kcu"></a>$k_{cu}$ | `kcu` (with `kcut`) | 1/kW | Copper loss in the square of the torque; `kcut` makes it rise with the discharge temperature | 0; 0–0.2 | per Series |
| <a id="p-ush"></a>$u_{sh}$ | `ush` | kW/K | Compressor shell heat loss to the outdoor air | 0; 0–0.02 | per Series |
| <a id="p-sh"></a> | `sh` | K | Suction superheat | 5; 0.5–15 | per Series |
| <a id="p-sub_b"></a> | `sub_b` | – | Subcooler bypass share of the liquid (T-CAP) | 0 (off); 0.01–0.4 | per Series |
| <a id="p-sub_e"></a> | `sub_e` | – | Subcooler effectiveness | 0.5; 0–1 | per Series |
| <a id="p-ua"></a>$UA$ | `ua` | kW/K | Condenser as a heat exchanger (LMTD form) instead of the approach form | off; 0.3–15 | per Series |
| <a id="p-asc"></a>$a_{sc}$ | `asc` | K | Liquid approach to the return water (`sc_mode` ret, rettw) | 2; 0–10 | per Series |
| <a id="p-ksc"></a>$k_{sc}$ | `ksc` | – | Approach growing with $T_c$ above 40 °C (ret) | 0; 0–1 | per Series |
| <a id="p-kdt"></a>$k_{dt}$ | `kdt` | – | Subcooling change per K of water ΔT above 5 K (lin) | 0; 0–1.5 | per Series |
| <a id="p-eps"></a>$\varepsilon$ | `eps` | – | Subcooling effectiveness (eps) | 0.7; 0–1 | per Series |
| <a id="p-a1"></a>$a_1$ | `a1` | – | Approach per K of flow above 35 °C (rettw) | 0; −0.5–0.5 | per Series |
| <a id="p-ue"></a>$u_e$ | `ue` | K/kW | Refrigerant-side gap per kW of duty (option `coil_phys`) | 0.8; 0.1–3 | per Series |
| <a id="p-fan_sc"></a>$k_{fan}$ | `fan_sc` | – | One factor on the Series' fan curve | 1; 0.7–1.4 | per Series |
| <a id="p-fan0"></a>$P_{fan,0}$ | `fan0` | kW | Fan input at 520 rpm | 0.020; 0.005–0.08 | per Series |
| <a id="p-air"></a>$a_m$ | `air_<code>` | – | The Model's coil air flow per rpm relative to the reference Model (option `--model-airflow`, from `coil_airflow_520rpm_m3_per_s`) | 1 (not in R0) | per Model, from hardware |
| <a id="p-off"></a> | `off_<code>` | kW | Additive electricity per Model (option `--model-offset`; scores and fit only) | 0; −0.1–0.3 | per Model |
| <a id="p-ki"></a>$k_i$ | `ki` | kg/g | Frost lowers the coil air flow | 0; 0–0.5 | per Series |
| <a id="p-ts0"></a>$t_{s0}$ | `ts0` | °C | Surface temperature where the frost ramp starts | 0; −4–2 | per Series |
| <a id="p-frte"></a>$\delta$ | `frte` | K | Frost keyed to $T_e + \delta$ instead of $T_s$ | off; 0.5–6 | per Series |
| <a id="p-dpow"></a>$p_d$ | `dpow` | – | Exponent of the frost in $L$ | 1; 0.3–3 | per Series |
| <a id="p-dt0"></a>$d_{t0}$ | `dt0` | °C | Peak of the `tri` defrost form | 1; −10–8 | per Series |
| <a id="p-dtw"></a>$d_{tw}$ | `dtw` | K | Half-width of the `tri` form | 8; 2–20 | per Series |
| <a id="p-pfac"></a>$p_{fac}$ | `pfac` | – | Share of 230 V × the current limit the Map electricity may reach at the maximum (fit only) | off; 0.7–1.3 | per Series |
| <a id="p-tdis"></a> | `tdis` | °C | Discharge temperature cap at the maximum (fit only; not usable with this cycle) | off; 80–140 | per Series |
| <a id="p-mat"></a><a id="p-mal"></a><a id="p-mwl"></a><a id="p-mvic"></a><a id="p-mad"></a> | `mat`, `mal`, `mwl`, `mvic`, `mad` | – | Factors of the alternative Molinaroli compressor (option `--comp moli`, `cycle_model/molinaroli.py`); replaces $\eta_{vol}$, $\eta_{is}$ | not in R0 | per Series |

`hzs`, a fitted flow scale, was removed on 15 Dec 2026: a set that has one is refused by the map build.

### Fixed values in the code

| Symbol | Value | Meaning |
|---|---|---|
| <a id="p-xref"></a>$x_{ref}$ | 5 kW | Reference heat of the load approach (`xref` in the set) |
| | 3 K | Condenser approach; also the fixed subcooling of `sc_mode` fixed (`SC`) |
| | 2 K | Coil surface to evaporating temperature |
| | 5 K | Suction superheat (`SH`, unless `sh`) |
| | 0.95 | Share of the compressor input that reaches the refrigerant |
| | 520 rpm | Reference fan speed of $g$ and $P_{fan,0}$ |
| | 0.5 | Largest defrost share $L$ |
| | 0.200 kW | Largest fan input |

### Hardware the model reads

| Name in the files | Unit | Used for | File |
|---|---|---|---|
| <a id="p-refrigerant"></a>`refrigerant` | – | CoolProp fluid of every state (R32, R290, R410A) | Series |
| <a id="p-compressor_displacement_m3"></a>`constants.compressor_displacement_m3` | m³ | $V$, displacement per revolution (required) | Series |
| <a id="p-compressor_rps_per_hz"></a>`constants.compressor_rps_per_hz` | rev/s per Hz | $z$ (1.0 when absent) | Series |
| <a id="p-fan_curve"></a>`fan_curve` | [[Hz, rpm] × 3] | $n_{curve}(f)$; without it the J curve | Series |
| <a id="p-compressor_datasheet"></a>`compressor_datasheet` | °C, K, rps, kW | The datasheet anchor of the fit (J and L in R0) | Series |
| <a id="p-coil_airflow_520rpm_m3_per_s"></a>`constants.coil_airflow_520rpm_m3_per_s` | m³/s | `air_<code>` with `--model-airflow` only | Model, else Series |
| <a id="p-fan_rated_rpm"></a>`fan_rated_rpm` | rpm | Start value of `fs_<code>` when the Series has no fan curve | Model |
| <a id="p-fan_cooling_rpm"></a>`fan_cooling_rpm` | rpm | Fan speed of the optional cooling fit | Model |
| <a id="p-operating_range"></a>`operating_range.heating` | °C, l/min | The map's air, return and flow axes | Series |
| <a id="p-frequency_limits"></a>`frequency_limits`, `frequency_max_steps` | Hz | Verified limits (else the Frequency log's Proposal) | Model / Frequency log |
| <a id="p-current_limit_a"></a>`current_limit_a` | A | $I_X$, the Total Running Current Control threshold in heating | Model |
| <a id="p-max_input_kw"></a>`max_input_kw` | kW | $P_{in,max}$ of the current limit; with `--pmax` a penalty in the fit | Model |
| <a id="p-max_current_a"></a>`max_current_a` | A | $I_{max}$ of the current limit | Model |
| <a id="p-p_sb_w"></a>`p_sb_w` (KEYMARK source of the table points) | W | The Electronics $P_{SB}$ | KEYMARK data |
| <a id="p-pump"></a>`pump.rated_flow_lpm`, `pump.internal_pressure_drop_kpa` | l/min, kPa | The Internal pump share | Model |
| <a id="p-unit_heaters"></a>`unit_heaters` | kW, °C | Unit heaters: taken off KEYMARK points, declared in the map header | Series |
| <a id="p-keymark_exclusions"></a>`keymark_exclusions`, `keymark_corrections` | – | KEYMARK points left out of the fit; corrected COPs (option `--km-fix`) | Model |
| <a id="p-en14511_a2w35"></a>`en14511_a2w35_heat_kw`, `en14511_a2w35_cop` | kW, – | Panasonic's A2/W35 declaration (option `--cert`) | Model |

The Series file's plate exchanger data (`plate_hex`) is not read by the model: the condenser is the approach form above.

## How the fit works {#the-fit}

A fit covers one Series: all its Models' points at once ([`model.py`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/cycle_model/model.py) `main`, `load_points`, `cost`, `fit`).

### The points {#points}

The table points come from the public data (`hw/data/`: the raw KEYMARK CSVs and the Panasonic tables, ADR-0011), read through `cycle.read_model`:

- **KEYMARK** points: `kmod` (a declared point at its heat), or `kmin` (a minimum-load or cycling point). Points the Model file excludes (`keymark_exclusions`: climate and application) are dropped.
- **Panasonic** points: `pan`, the full-load capacity tables.
- Only points at an outdoor temperature of **15 °C or below** (30 °C with `--with-25`).
- The **humidity** of a point follows EN 14511's wet-bulb conditions at +2, +7, −7 and +12 °C; elsewhere 84 %, or 60 % below −10 °C (`cycle.rh_test`).
- The **return water** of a Panasonic point is the outlet less 5 K. A KEYMARK point runs at the EN 14511 rated flow: the outlet less 5 K (the points of the 35 °C application) or 8 K (the 55 °C application) times its heat over the rated A7/W35 heat; without a rated heat in the Model file, less 5 K.
- **Auxiliary loads off** (`clean_point`): every KEYMARK point, and every Panasonic cell equal to an EN 14511 rated or declared point, loses its Electronics, Internal pump share and the Unit heaters taken as on during the test (`keymark_heaters_on`: the expansion vessel heater, below its switching temperature). What is left is the Map electricity the fit compares with. A point whose electricity is not above its Auxiliary loads stops the fit.
- **Panasonic electricity is never fitted** (its basis is not stated, ADR-0010): it is kept as printed and reported as a check. A Panasonic point enters the cost only through its heat where it runs at a frequency limit.
- `--dedupe` (all R0 sets): a KEYMARK test listed under several Models is kept once.

How a point is computed:

- **Ordinary** points: the model solves the frequency for the point's heat and compares the electricity.
- **Minimum-load** points (`kmin`) are computed **at the minimum frequency** of their outdoor temperature: heat and electricity are both compared. In R0 (`--pin-min-above 1.9`) only those above +1.9 °C are pinned; colder ones, where Panasonic raises the minimum frequency, are fitted as ordinary points. `--pin-plaus 1.3` also unpins a point whose heat is more than 1.3 × the lowest minimum-load heat at that temperature.
- **Points at the maximum** (`kmax`, `--pin-max`): computed **at the maximum frequency** $f_{max}$ (the throttled one above), heat and electricity compared. With `below` (the R0 sets JS, JS5, K) these are the Panasonic cells below 0.98 × the Model's nominal heat (a capped cell is not at the maximum) and the KEYMARK points with heat below 0.9 × the building load. A point under a known maximum step is never pinned.
- **Floor and ceiling:** a point that solves below its minimum frequency is computed at it (every R0 set); one that solves above its maximum (the maximum ceiling, on in the J and L sets; `--no-max-ceiling` in the others) or above a known maximum step (always) is computed at that.

### Cost and weights {#cost}

The fit minimises a sum of squared log errors:

$$
C = \sum_{i \in K} w_i \left(\ln \frac{P_i}{P_i^{obs}}\right)^2 + \sum_{i \in A} w_i \left(\ln \frac{Q_i}{Q_i^{obs}}\right)^2 + \Pi + w_{ds} \left[\left(\ln \frac{q_{ds}}{q_{ds}^{obs}}\right)^2 + \left(\ln \frac{p_{ds}}{p_{ds}^{obs}}\right)^2\right]
$$

where

- $K$: the KEYMARK points and the rated Panasonic cells (electricity compared); $P_i$ the model's Map electricity (plus `off_<code>` if set), $P_i^{obs}$ the cleaned value;
- $A$: the points computed at a frequency limit (minimum, maximum, floor, ceiling), whose heat $Q_i$ is compared with the table's $Q_i^{obs}$;
- $w_i$ ([`set_weights`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/cycle_model/model.py)): 1 per heating point, times `--w-part` for KEYMARK points, normalised to mean 1. With `--weight-climate` the weight is the EN 14825 climate's heating energy (bin hours × $(16 - T_j)$) of the bins nearest to the point's outdoor temperature, shared over that Model's points there. No R0 set used climate weights;
- $\Pi$: penalties, unweighted: $(3 \ln(f_{min}/f))^2$ for a solved frequency below 0.97 × the minimum (without the floor), $(3 \ln(f/f_{max}))^2$ above 1.03 × the maximum (unless `--no-max-penalty`, as in every R0 set), the maximum input with `--pmax`, the η_vol anchor with `--w-voleff`, and 25 for a point that does not solve;
- the last term: the **datasheet anchor**, the bare compressor's cooling capacity and input at the Series' `compressor_datasheet` point, weighted by $w_{ds}$ (`w_datasheet`, 2000 in R0; only the J and L Series have a datasheet).

### The optimiser {#optimiser}

Nelder–Mead (`cycle.nelder_mead`) on the free parameters, clamped by `make_unpack` on every evaluation. Three starts (`--starts`) from the START values (or, for a per-Model parameter, the Model's own start: fan scale 1.0 with a Series fan curve, else its rated fan speed over the reference's; the maximum from its known limits, else 70 Hz) each moved by up to ±15 % at random (seed 1); each runs 4000 iterations (`--iter`) and is restarted once with a quarter of the steps for 2000 more. The start with the lowest cost is kept. `--speed auto` chooses the speed-loss form by leave-one-Model-out first; no R0 set used it.

### The scores {#scores}

The fit writes, for all points (fitted or not), the **MAPE of the electricity**, $100 \cdot |P / P^{obs} - 1|$ averaged, with the bias, per group: all, per source (`kmod`, `kmin`, `kmax`, `pan`), per outdoor band, per Model and per Model and source (`summarize`). A Panasonic point is scored against its printed electricity.

`climate_scores` weights the same errors by the **EN 14825 average climate** (`BIN_HOURS`, −10 to +15 °C):

- *hours*: a point's weight is the bin hours at its rounded outdoor temperature, shared equally over the points of one Model and one source group (KEYMARK or Panasonic) at that temperature; outside the climate's bins the weight is 0 (counted as `n_out`);
- *energy*: the hours times the part-load ratio $(16 - T_j) / (16 - T_{design})$, $T_{design} = -10$ °C.

$$
\text{MAPE}_w = \frac{\sum_i w_i \cdot |e_i|}{\sum_i w_i}, \quad e_i = 100 \cdot \left(\frac{P_i}{P_i^{obs}} - 1\right)
$$

per all, KEYMARK, Panasonic, per Model and per Model and group. The [unit pages](models/index.md) show these scores per Model.

### The tilt {#tilt}

A low MAPE can hide an error that drifts across the table: too good at one corner, too poor at the opposite one. The **tilt** (`unit_pages/data.py` `tilt`) fits the COP error of each point, $e_i = 100 \cdot (\text{COP}_i / \text{COP}_i^{obs} - 1)$ (model against table, the COP as printed), as a plane over the outdoor and the flow temperature, by least squares, separately for the KEYMARK and the Panasonic points:

$$
e \approx c + a \cdot T_a + w \cdot T_w
$$

It reports the slopes $a$ and $w$ (% per K), $R^2$ (the share of the error's variance the plane explains) and the plane's value at four corners: −15/55, −7/35, 7/55 and 12/35 °C (outdoor / flow). Near-zero slopes and corners within a few % mean no systematic drift. The unit pages show it per Model and per Series (all the Series' Models pooled) next to the scores.

### Recipes and rounds {#rounds}

- A **Recipe** is how a Series is fitted: its sources, free and fixed parameters, bounds, which maxima are fitted, options, weights and search. The recipes are named in [`config/recipes.yaml`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/config/recipes.yaml) (ADR-0011 decision 6): `shared`, one recipe for every Series, whose per-Series overrides each name the hardware feature behind them; the recipes the R0 sets were made with (`r0_j`, `r0_l`, `r0_fitmax`, `r0_keymark`); and small study recipes (`tilt_*`) composed onto another with `+`. `python -m tools.modelbuild.recipes <spec> <SERIES>` prints the fit's flag line; the options a set ran with are also stored in its `opt`.
- A **Fit round** lives in `tools/modelbuild/rounds/<ROUND>/`: `round.yaml` lists one parameter set per Series (`params/<SERIES>.json`, as `model.py` writes it: `models`, `opt`, `free_final`, `params`, the scores) and the round's Fitted maxima (`fitted_max`). R0 was assembled without refitting from the 13 sets current before ADR-0011. A round may hold **variants** instead (R1: `A`, the shared recipe; `B`, the per-Series recipes; partial variants for studies of one Series): each with its sets (`params/<VARIANT>/<SERIES>.json`, each naming its recipe and flag line) and its Fitted maxima, named `R1/A`; one full variant is kept.
- The **Current round** is named in `tools/modelbuild/config/current_round.yaml` (today R0). Accepting a round is the owner's decision, one line in a commit.
- A map is built only from the Current round: its parameter set with the options it was fitted with (`opt`), and the limits as `limits.resolve` gives them with the round's Fitted maxima. Studies (`studies/`) are never current and never the source of a map.
