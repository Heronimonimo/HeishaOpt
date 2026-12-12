"""The Simple model (ADR-0008, ADR-0009): the physical heat pump model the model build fits per Series on the
Model files' table points and solves into the Unit maps (build_maps.py).

  cycle.py          the closed-form R32 cycle (evaporator from moist air, condenser, compressor) and its fit (v9)
  fan_curve.py      the speed effect and one shared fan curve over the frequency (v9c, on top of cycle.py)
  model.py          the model as the build uses it: every option a switch, the fit, load_params() (v9d)
  anchor.py         a correction field through the table points' residuals (study)
  defrost_eplus.py  EnergyPlus's defrost definition against measured defrosts (study)
  params/           fitted parameter sets (the --params of build_maps and validate_oem)
"""
