"""What a new setup or a reload must not keep from before: the target and comfort style of a removed HeishaOpt, a repair issue
that is solved, the prices of another price zone, the system's clock. Run: python tests/test_setup_again.py"""
import asyncio, importlib, os, sys, time, types
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub  # noqa: E402

ha_stub.install()


def mod(name, **what):
    sys.modules[name] = types.ModuleType(name)
    sys.modules[name].__dict__.update(what)


class Entity:
    async def async_added_to_hass(self): pass
    def async_write_ha_state(self): pass


class Restore(Entity):
    number = state = None
    async def async_get_last_number_data(self): return Restore.number
    async def async_get_last_state(self): return Restore.state


class RestoreEntity(Restore):
    pass


class SelectEntity:
    pass


mod("homeassistant.components.number", NumberMode=NS(BOX="box"), RestoreNumber=Restore)
mod("homeassistant.components.select", SelectEntity=SelectEntity)
mod("homeassistant.helpers.restore_state", RestoreEntity=RestoreEntity, async_get=lambda hass: None)
mod("homeassistant.helpers.device_registry", DeviceInfo=dict)
mod("homeassistant.helpers.entity", Entity=Entity)
sys.modules["homeassistant.const"].EntityCategory = NS(CONFIG="config", DIAGNOSTIC="diagnostic")
mod("wpo")
sys.modules["wpo"].__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]
C, N, S, F, H, CO = (importlib.import_module("wpo." + m) for m in (
    "const", "number", "select", "plan.forecast", "models.house_model", "plan.comfort"))
ER, IR = (sys.modules["homeassistant.helpers." + m] for m in ("entity_registry", "issue_registry"))
ER.async_get = lambda hass: NS(async_get_entity_id=lambda *a: None)


async def setup(options, created):
    got = {}
    c = NS(entry=NS(entry_id="new", created_at=created), settings={}, hass=None, register_entity=lambda *a: None,
           set_setting=lambda key, value, replan=True: got.__setitem__(key, value))
    entry, entities = NS(entry_id="new", options=options, runtime_data=c), []
    for platform in (N, S):
        await platform.async_setup_entry(None, entry, entities.extend)
    for e in entities:
        if e.key in ("target_temp", "comfort_style", "min_on"):
            await e.async_added_to_hass()
    return got["target_temp"], got["comfort_style"]


now = datetime.now(timezone.utc)
asked = {C.OPT_FIRST: {"target_temp": 19.5, "comfort_style": "comfort"}}
assert asyncio.run(setup(asked, now)) == (19.5, "comfort")
Restore.number = NS(native_value=21.5)
Restore.state = NS(state="flexible", attributes={}, last_updated=now - timedelta(hours=1))
assert asyncio.run(setup(asked, now)) == (19.5, "comfort")                         # the states of the removed HeishaOpt
assert asyncio.run(setup(asked, now - timedelta(days=9))) == (21.5, "flexible")    # a restart: what the user chose since
assert asyncio.run(setup({}, now)) == (21.5, "flexible")                           # nothing asked
print("setup again ok")


def forecast(zone="nl", country="NL"):
    f = F.Forecast(NS(entry=None, sources={}, settings={"tariff": "dynamic", "price_source": "market", "price_zone": zone,
                                                        "horizon_h": 48, "price_hourly": False},
                      hass=NS(config=NS(country=country, time_zone="Europe/Amsterdam", currency="EUR"))))
    f._http_get = lambda: (_ for _ in ()).throw(OSError("down"))
    return f


f, t = forecast(), time.time()
asyncio.run(f.market_prices())
assert [i[1] for i in IR.ISSUES] == [F.NO_PRICES_ISSUE]
f.clear_issues()                                       # at the unload
assert [i[1] for i in IR.DELETED] == [F.NO_PRICES_ISSUE]
print("price notice ok")

for chosen, prices in (("dk2", True), ("dk1", False)):  # dk2's prices stored
    f = forecast(chosen, "DK")
    f._pfc = (t, [(t - 900 + 900 * i, t + 900 * i, 0.5) for i in range(200)], "dk2", t + 86400)
    assert bool(asyncio.run(f.market_prices())[0]) is prices, chosen
print("price zone ok")

ams = ZoneInfo("Europe/Amsterdam")
for zone, hours in ((ams, range(17, 23)), (timezone.utc, range(18, 24))):
    H.set_zone(zone)                                   # 5 January, by the clock in Amsterdam
    on = [h for h in range(24) if CO.counts_at(("17:00", "23:00"), datetime(2027, 1, 5, h, 30, tzinfo=ams).timestamp())]
    assert on == list(hours), (zone, on)
H.set_zone(None)
ts = time.time()
assert abs(H.local_hour(ts) - (lambda q: q.tm_hour + q.tm_min / 60 + q.tm_sec / 3600)(time.localtime(ts))) < 1e-9
print("clock ok")
