"""Load the pure-Python modules without Home Assistant as the package 'wpocore': the integration's (config,
measured_history, ...) and the build-only ones in tools/modelbuild/hw (refrigerant, hardware_config,
reference_tables_data; the hardware files in hw/hardware), and common helpers."""
from __future__ import annotations

import importlib
import os
import sys
import types

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PKG_DIR = os.path.join(REPO, 'custom_components', 'wp_optimizer')
HW_DIR = os.path.join(REPO, 'tools', 'modelbuild', 'hw')      # the build-only modules and the hardware files
HARDWARE = os.path.join(HW_DIR, 'hardware')


def load_module(name: str):
    """One of the integration's pure-Python modules (e.g. 'config', 'hardware_config') as wpocore.<name>."""
    if 'wpocore' not in sys.modules:
        pkg = types.ModuleType('wpocore')
        pkg.__path__ = [PKG_DIR, HW_DIR]                      # a namespace for the relative imports; __init__ (HA) is not run
        sys.modules['wpocore'] = pkg
    return importlib.import_module(f'wpocore.{name}')


def frequency_header(mf: dict) -> dict:
    """A Model file's frequency limits as a unit map's header carries them (the Model file is their one source,
    ADR-0010: build_maps writes this, publish_maps refuses a map whose header differs)."""
    return {'frequency_limits': [{k: r.get(k) for k in ('outdoor_c', 'min_hz', 'max_hz', 'min_stable_hz')}
                                 for r in mf.get('frequency_limits') or [] if isinstance(r, dict)],
            'frequency_max_steps': [{k: r.get(k) for k in ('up_to_c', 'max_hz')}
                                    for r in mf.get('frequency_max_steps') or [] if isinstance(r, dict)] or None}
