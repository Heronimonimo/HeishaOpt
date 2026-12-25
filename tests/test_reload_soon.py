"""Several changes on the panel's Settings tab give one reload, after the last one (ha/reload_soon.py, __init__._reload):
stored at once, shown by the panel while the reload waits, other option changes reload at once, a HeishaMon action and
the alternative sensor's gate reload first, and unloading stops the wait."""
import asyncio
import importlib
import importlib.util
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_coordinator_smoke as _T  # noqa: E402,F401  stand-in HA, the package as "wpo"
from parts_stub import flat  # noqa: E402

PS = importlib.import_module("wpo.ha.panel_settings")
RS = importlib.import_module("wpo.ha.reload_soon")
K = importlib.import_module("wpo.const")
sys.modules["homeassistant.const"].Platform = types.SimpleNamespace(
    **{k: k.lower() for k in ("NUMBER", "SELECT", "TIME", "SWITCH", "SENSOR", "BUTTON")})
# the integration's own __init__.py: the stand-in package "wpo" does not run it
_spec = importlib.util.spec_from_file_location("wpo.start", os.path.join(os.path.dirname(K.__file__), "__init__.py"))
_spec.submodule_search_locations = None               # its relative imports are those of "wpo"
INIT = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(INIT)
run = asyncio.run
timers = []                                             # [delay, action, running]


def call_later(hass, delay, action):
    t = [delay, action, True]
    timers.append(t)

    def stop():
        t[2] = False
    return stop


sys.modules["homeassistant.helpers.event"].async_call_later = call_later


class Coord:
    def __init__(self):
        flat(self)
        self.gated = 0

    async def async_use_alt_gate(self):
        self.gated += 1
        return None


class Entries:
    """Like Home Assistant: the listener is called for a real change only; a reload makes a new coordinator."""

    def __init__(self):
        self.reloads = 0

    def async_update_entry(self, entry, options=None):
        if options == entry.options:
            return False
        entry.options = options
        asyncio.get_running_loop().create_task(INIT._reload(hass, entry))
        return True

    async def async_reload(self, entry_id):
        self.reloads += 1
        RS.cancel(entry.runtime_data)                   # as the unload does
        entry.runtime_data = Coord()


hass = types.SimpleNamespace(config_entries=Entries())
entry = types.SimpleNamespace(options={K.OPT_SETTINGS: {}}, runtime_data=Coord(), entry_id="E1")
waiting = lambda: [t for t in timers if t[2]]  # noqa: E731
n = K.NUM_BY_KEY["flow_max"]


async def several():
    first = entry.runtime_data
    for v in (n.min, n.min + 1, n.min + 2):
        assert await PS.set_setting(hass, entry, "flow_max", v) is None
        await asyncio.sleep(0)
    assert entry.options[K.OPT_SETTINGS]["flow_max"] == n.min + 2 and hass.config_entries.reloads == 0
    assert RS.pending(first) and len(waiting()) == 1 and waiting()[0][0] == RS.RELOAD_WAIT_S    # stored, one wait
    t = waiting()[0]
    t[2] = False
    await t[1](None)
    assert hass.config_entries.reloads == 1 and not RS.pending(entry.runtime_data) and entry.runtime_data is not first
    assert not waiting()
run(several())
print("three changes, one reload ok")


async def others():
    # Reconfigure (not through the panel's Settings tab): at once, and a waiting reload goes with it
    await PS.set_setting(hass, entry, "flow_max", n.min)
    await asyncio.sleep(0)
    k = hass.config_entries.reloads
    hass.config_entries.async_update_entry(entry, options={**entry.options, "x": 1})
    await asyncio.sleep(0)
    assert hass.config_entries.reloads == k + 1 and not waiting()
    # the same options again: no listener, and the next change by someone else is not held back
    RS.store(hass, entry, dict(entry.options))
    assert not RS.take(entry.runtime_data)
    # HeishaOpt's own write (persist_option_setting): no reload
    entry.runtime_data.skip_reload = True
    hass.config_entries.async_update_entry(entry, options={**entry.options, "x": 2})
    await asyncio.sleep(0)
    assert hass.config_entries.reloads == k + 1 and not waiting()
run(others())
print("other option changes ok")


async def first():
    # the boost's gate and the HeishaMon actions work with the new settings: the waiting reload comes first
    await PS.set_setting(hass, entry, "flow_max", n.min + 1)
    await asyncio.sleep(0)
    k, old = hass.config_entries.reloads, entry.runtime_data
    assert await PS.set_setting(hass, entry, "use_alt", True) is None
    assert hass.config_entries.reloads == k + 1 and old.gated == 0
    await asyncio.sleep(0)
    s = entry.options[K.OPT_SETTINGS]
    assert s["use_alt"] is True and s["flow_max"] == n.min + 1 and len(waiting()) == 1
    await PS.heishamon(hass, entry, "none")
    assert hass.config_entries.reloads == k + 2 and not waiting()
    await PS.heishamon(hass, entry, "none")
    assert hass.config_entries.reloads == k + 2                                 # nothing waits: no reload
run(first())
print("reload before an action ok")


async def failed():
    # a reload that fails does not leave the panel waiting
    await PS.set_setting(hass, entry, "flow_max", n.min + 3)
    await asyncio.sleep(0)
    c = entry.runtime_data

    async def bad(_id):
        raise RuntimeError("busy")
    hass.config_entries.async_reload = bad
    try:
        await RS.now(hass, entry, c)
        raise AssertionError("the error should be passed on")
    except RuntimeError:
        pass
    assert not RS.pending(c) and not waiting()
run(failed())
print("reload soon tests ok")
