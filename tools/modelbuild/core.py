"""Load the pure-Python modules without Home Assistant as the package 'wpocore': the integration's (config,
measured_history, ...) and the build-only ones in tools/modelbuild/hw (cycle_model, hardware_config,
reference_tables_data, defrost_plan; the hardware files in hw/hardware), and common helpers."""
from __future__ import annotations

import importlib
import json
import os
import sys
import types

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PKG_DIR = os.path.join(REPO, 'custom_components', 'wp_optimizer')
HW_DIR = os.path.join(REPO, 'tools', 'modelbuild', 'hw')      # the build-only modules and the hardware files
HARDWARE = os.path.join(HW_DIR, 'hardware')
MODELS_DIR = os.path.join(REPO, 'models')


def load_module(name: str):
    """One of the integration's pure-Python modules (e.g. 'config', 'hardware_config') as wpocore.<name>."""
    if 'wpocore' not in sys.modules:
        pkg = types.ModuleType('wpocore')
        pkg.__path__ = [PKG_DIR, HW_DIR]                      # a namespace for the relative imports; __init__ (HA) is not run
        sys.modules['wpocore'] = pkg
    return importlib.import_module(f'wpocore.{name}')


def save_model(name: str, doc: dict) -> str:
    os.makedirs(MODELS_DIR, exist_ok=True)
    path = os.path.join(MODELS_DIR, f'{name}.json')
    with open(path, 'w') as f:
        json.dump(doc, f, indent=1, sort_keys=False)
    return path


def load_model(name: str) -> dict:
    with open(os.path.join(MODELS_DIR, f'{name}.json')) as f:
        return json.load(f)
