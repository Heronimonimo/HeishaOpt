"""Offline model build for HeishaOpt (runs on GitHub Actions, Python ≥ 3.10, no Home Assistant, public data only).

The Simple model is fitted per Series on table points (Panasonic, KEYMARK) and public heat-pump monitoring data with
class-2 heat meters (heatpumpmonitor.org, CC BY 4.0), then solved on a grid into one Unit map per Model
(studies/build_maps.py); the maps go to the orphan branch `maps`. The integration downloads them and never fits the
heat pump's side locally.
"""
