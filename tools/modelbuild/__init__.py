"""Offline model building for HeishaOpt's refrigerant model (runs on any machine with Python ≥ 3.10, no Home Assistant).

Stage 1: per model code, the physical cycle model fitted on the service manual's capacity table, with shared generic
building blocks (part load, humidity, frost/defrost, start-up). Stage 2: per series, refined on public heat-pump
monitoring data with class-2 heat meters (heatpumpmonitor.org, CC BY 4.0). Output: models/<series>.json, which
HeishaOpt loads; the integration then only fits a small local correction.
"""
