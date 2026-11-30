"""Fit day 'prices': a fit is due when the price list grows (next day's prices published), not on
every replan, not on the first list after a restart, and only with that setting."""
import asyncio, importlib, os, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ha_stub
ha_stub.install()
pkg = types.ModuleType("wpo"); pkg.__path__ = [os.path.join(HERE, "..", "custom_components", "wp_optimizer")]; sys.modules["wpo"] = pkg
C = importlib.import_module("wpo.coordinator")
CONST = importlib.import_module("wpo.const")
assert CONST.SELECTS["fit_day"][1][0] == "prices"

H = 3600.0
def prices(hours):                                  # (start, end, value) per hour from t = 0
    return [(k * H, (k + 1) * H, 0.3) for k in range(hours)]


async def main():
    hass = ha_stub.Hass([])
    src = {"room": "sensor.room", "price": "sensor.price", "weather": "weather.w"}
    c = C.WpoCoordinator(hass, ha_stub.sys.modules["homeassistant.config_entries"].ConfigEntry(src))
    await c.async_load()
    c.settings["fit_day"] = "prices"
    c._new_prices(prices(24)); assert not c._fit_due            # first list: only the mark
    c._new_prices(prices(24)); assert not c._fit_due            # same list
    c._new_prices(prices(25)); assert not c._fit_due            # an hour more: not a new day
    c._new_prices(prices(48)); assert c._fit_due                 # tomorrow published
    c._fit_due = False
    c._new_prices(prices(48)); assert not c._fit_due
    assert c._stored()["price_end"] == 48 * H
    c.settings["fit_day"] = "sun"
    c._new_prices(prices(72)); assert not c._fit_due            # weekly fit: prices do not trigger
    # the mark survives a restart
    c._store.async_delay_save(c._stored, 0)
    c2 = C.WpoCoordinator(hass, ha_stub.sys.modules["homeassistant.config_entries"].ConfigEntry(src))
    c2._store = c._store
    await c2.async_load()
    c2.settings["fit_day"] = "prices"
    assert c2._price_end == 72 * H
    c2._new_prices(prices(96)); assert c2._fit_due

asyncio.run(main())
print("fit on new prices tests ok")
