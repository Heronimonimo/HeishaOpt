"""Load the integration's pure-Python model modules without Home Assistant (cycle_model, measured_history,
reference_tables_data, hardware_config) as the package 'wpocore', and common helpers."""
from __future__ import annotations

import importlib
import json
import os
import sys
import types

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PKG_DIR = os.path.join(REPO, 'custom_components', 'wp_optimizer')
MODELS_DIR = os.path.join(REPO, 'models')


def load_module(name: str):
    """One of the integration's pure-Python modules (e.g. 'config', 'hardware_config') as wpocore.<name>."""
    if 'wpocore' not in sys.modules:
        pkg = types.ModuleType('wpocore')
        pkg.__path__ = [PKG_DIR]                      # a namespace for the relative imports; __init__ (HA) is not run
        sys.modules['wpocore'] = pkg
    return importlib.import_module(f'wpocore.{name}')


def load():
    """(cycle_model, cycle_fit, measured_history, reference_tables_data): the integration's pure-Python modules from its
    source tree plus the build's own cycle fit (cycle_fit.py, model-build only), with the hardware (Series and Model
    files) registered in the cycle model."""
    from . import cycle_fit
    mods = (load_module('cycle_model'), cycle_fit, load_module('measured_history'), load_module('reference_tables_data'))
    load_module('hardware_config').register_all()
    return mods


def save_model(name: str, doc: dict) -> str:
    os.makedirs(MODELS_DIR, exist_ok=True)
    path = os.path.join(MODELS_DIR, f'{name}.json')
    with open(path, 'w') as f:
        json.dump(doc, f, indent=1, sort_keys=False)
    return path


def load_model(name: str) -> dict:
    with open(os.path.join(MODELS_DIR, f'{name}.json')) as f:
        return json.load(f)
