# The heat pump model

HeishaOpt needs to know what your heat pump gives and uses at every temperature, also in weather your house has not seen
yet. That comes from the **fitted model**: one formula of the refrigerant cycle for all supported heat pumps, fitted on
public data. It ships with HeishaOpt, so nothing is downloaded and nothing about the heat pump is fitted at home.

<figure class="hd">
--8<-- "images/diagrams/heat-pump-model.svg"
</figure>

## What goes in

- **Measured points:** the HP KEYMARK certificates, and for heat pumps without one the EN 14511 tests published
  elsewhere. Each point has an outdoor temperature, a water temperature, the heat and the electricity.
- **Heat pump data:** refrigerant, compressor displacement, fan air flow, rated water flow and pressure drop, from
  Panasonic's service manuals.
- **Frequency limits** of the heat pumps HeishaOpt can steer: only those are verified. They are only a lower and an upper boundary for the compressor
  frequency of a point; no point is taken to be at a limit.
- **A rule for the efficiency (COP):** a higher compressor frequency never gives a higher COP. That the COP rises with
  warmer outdoor air and falls with warmer water follows from the formula; the tests check all three.
- **Refrigerant properties** from the equations of state (CoolProp).

Panasonic's own capacity tables are not fitted. They are the check: how well does the model predict points it never saw?

## What comes out

You put in the wanted heat, the outdoor temperature and humidity, the return water and the water flow. The model gives
the electricity and the compressor frequency.

| Checked on | Points | Electricity off by, on average |
|---|---|---|
| The certified and tested points it is fitted on | 1087 | 5.9 % |
| Panasonic's tables, not in the fit | 1309 | 5.6 % |

At home the difference is often larger, because a heat pump, its meters and its water circuit are never the same as in
a laboratory. The panel shows how far the model is off for yours.

## How HeishaOpt uses it

- **Plan:** for every quarter hour the electricity of each possible heat output, between your heat pump's lowest and
  highest frequency at that outdoor temperature. The plan picks the cheapest combination that keeps the rooms comfortable.
- **Steer:** the planned heat becomes a compressor frequency, and HeishaOpt sets the water target that leads to it.
- **Compare:** the expected electricity against the measured one, the heat balance of the house and the saving.

The model knows no limits by itself. The lowest and highest frequency come from the
[Model catalogue](supported-models.md), and HeishaOpt steers only a heat pump whose limits are verified. See
[how to help](model-reports.md) when yours is not there yet.

??? info "The formula and its parameters"
    The model solves the refrigerant cycle for one unknown, the evaporating temperature
    (`custom_components/wp_optimizer/models/fitted_unit.py`). In a few rounds it finds the point where the outdoor coil
    takes up what the compressor moves:

    - the condensing temperature follows from the water and the plate heat exchanger;
    - the compressor's work is the ideal work divided by an efficiency that depends on the pressure ratio, plus a loss
      that depends on the frequency;
    - the frequency follows from the refrigerant flow, the displacement and the filling of the cylinder;
    - the outdoor coil takes heat and moisture from the air; what freezes on it costs defrosts, counted on average;
    - the fan and the electronics are added. The water pump is not in it: HeishaOpt adds yours from its calibration.

    Twenty parameters are the same for every heat pump. What was assumed and not fitted, and how far each parameter
    may move, is in `tools/modelbuild/config/fitted.yaml`. How to fit it again:
    [tools/modelbuild](https://github.com/Heronimonimo/HeishaOpt/blob/dev/tools/modelbuild/README.md). Why it replaced
    a table per heat pump: [ADR-0013](adr/0013-fitted-model-instead-of-unit-maps.md).
