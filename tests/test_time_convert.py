"""0.28: stored day/night start times from before (transition centred on them) are moved once at start-up, so the
ramps stay where they were; times saved since (attribute `transition`) and new installs are left alone."""
import importlib, os, sys, types
from datetime import time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # stand-in HA, the package as "wpo"


def stub(name, **attrs):
    m = sys.modules.get(name) or types.ModuleType(name)
    for k, v in attrs.items():
        if not hasattr(m, k):
            setattr(m, k, v)
    sys.modules[name] = m
    return m


def base(name):
    return type(name, (), {"__init__": lambda self, *a, **k: None})


stub("homeassistant.components.time", TimeEntity=base("TimeEntity"))
stub("homeassistant.const", EntityCategory=types.SimpleNamespace(CONFIG="config"))
rs = stub("homeassistant.helpers.restore_state", RestoreEntity=base("RestoreEntity"))
stub("homeassistant.helpers.device_registry", DeviceInfo=dict)
stub("homeassistant.helpers.entity", Entity=base("Entity"))
TM = importlib.import_module("wpo.time")
K = importlib.import_module("wpo.const")


class St:
    def __init__(self, state, attributes=None):
        self.state, self.attributes = state, attributes or {}


class Reg:
    def async_get_entity_id(self, platform, domain, unique_id):
        return f"{platform}.{unique_id.removeprefix('E1_')}"


sys.modules["homeassistant.helpers.entity_registry"].async_get = lambda hass: Reg()
entry = types.SimpleNamespace(entry_id="E1")


class Data:                                  # HA 2024+ (2026.11 has no last_states): async_get_stored_state
    def __init__(self, last):
        self._d = {k: types.SimpleNamespace(state=v) for k, v in last.items()}

    def async_get_stored_state(self, eid):
        return self._d.get(eid)


def run(last, old_api=False):
    if old_api:                               # HA before 2024: the dict last_states
        rs.async_get = lambda hass: types.SimpleNamespace(last_states={k: types.SimpleNamespace(state=v) for k, v in last.items()})
    else:
        rs.async_get = lambda hass: Data(last)
    return TM._converted(None, entry)


old = {"time.night_start": St("22:00:00"), "time.day_start": St("07:00:00"),
       "number.night_transition_min": St("120.0"), "number.night_reduction": St("0.5")}
assert run(old) == {"night_start": time(21, 0), "day_start": time(8, 0)}, run(old)
assert run(old, old_api=True) == {"night_start": time(21, 0), "day_start": time(8, 0)}
mark = {"transition": TM.TRANSITION_MARK}
saved = {**old, "time.night_start": St("22:00:00", mark), "time.day_start": St("07:00:00", mark)}
assert run(saved) == {}                                         # saved since 0.28: already the new meaning
assert run({}) == {}                                            # a new install
assert run({**old, "number.night_transition_min": St("0.0")}) == {}
assert run({**old, "number.night_reduction": St("unavailable")}) == {}
assert set(TM.TIMES) - TM.ENTRY_SETTING_KEYS == {f"{p}_start" for p in K.PERIODS}   # the time entities (the tariff's
assert all(k.startswith(("tariff_", "dhw_")) for k in set(TM.TIMES) & TM.ENTRY_SETTING_KEYS)   # are setup settings, no entities)
print("time conversion tests ok")
