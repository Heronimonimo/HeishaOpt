"""Load the integration's pure-Python model modules without Home Assistant (refrigerant, refrigerant_fit, hydraulics,
hp_tables_data) as the package 'wpocore', and common helpers."""
from __future__ import annotations

import importlib
import json
import os
import sys
import types

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PKG_DIR = os.path.join(REPO, 'custom_components', 'wp_optimizer')
MODELS_DIR = os.path.join(REPO, 'models')


def load():
    """(refrigerant, refrigerant_fit, hydraulics, hp_tables_data) from the integration's source tree."""
    if 'wpocore' not in sys.modules:
        pkg = types.ModuleType('wpocore')
        pkg.__path__ = [PKG_DIR]                      # a namespace for the relative imports; __init__ (HA) is not run
        sys.modules['wpocore'] = pkg
    return tuple(importlib.import_module(f'wpocore.{m}') for m in ('refrigerant', 'refrigerant_fit', 'hydraulics', 'hp_tables_data'))


def save_model(name: str, doc: dict) -> str:
    os.makedirs(MODELS_DIR, exist_ok=True)
    path = os.path.join(MODELS_DIR, f'{name}.json')
    with open(path, 'w') as f:
        json.dump(doc, f, indent=1, sort_keys=False)
    return path


def load_model(name: str) -> dict:
    with open(os.path.join(MODELS_DIR, f'{name}.json')) as f:
        return json.load(f)
