"""Coordinator parts without a test of their own: the start-up ramp (build_ramp), the measured COP (_cop)
and the forecast fallback chain (_weather / _open_meteo / _humidity_now, _price_forecast's cache and ETag).
Uses the stand-in HA of test_coordinator_smoke, with a fake aiohttp session for the two fetchers."""
import asyncio, os, sys, time, types
from datetime import datetime, timezone
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T0   # noqa: E402   (its stand-in HA and setup; does not run its main)
import importlib   # noqa: E402
C = T0.C
FitResult = importlib.import_module("wpo.models.fit").FitResult
PANEL = importlib.import_module("wpo.ha.panel")


def close(a, b, tol=0.0015):
    return len(a) == len(b) and all(abs(x - y) <= tol for p, q in zip(a, b) for x, y in zip(p, q))


# ---------------------------------------------------------------- build_ramp
hass, c = T0.setup(T0.fc)
c.local_fit.fit = None
c.settings["start_ramp_min"] = 10
assert c.local_fit.build_ramp(15) == [(0.667, 0.667)], c.local_fit.build_ramp(15)          # one step: 10 min ramp + 5 min steady
assert c.local_fit.build_ramp(5) == [(0.25, 0.25), (0.75, 0.75)], c.local_fit.build_ramp(5)  # mid-points of the linear ramp
c.settings["start_ramp_min"] = 20
assert c.local_fit.build_ramp(15) == [(0.375, 0.375), (0.958, 0.958)], c.local_fit.build_ramp(15)
c.settings["start_ramp_min"] = 0
assert c.local_fit.build_ramp(15) == []                                           # no ramp
c.settings["start_ramp_min"] = 10
c.local_fit.fit = FitResult(ok=True, start_profile=[])                            # a fit without a profile: linear too
assert c.local_fit.build_ramp(15) == [(0.667, 0.667)]
heat = [0.3, 0.6, 0.8, 0.9, 0.98, 1.0, 1.0, 1.0, 1.0]
elec = [0.5, 0.8, 0.9, 0.95, 0.99, 1.0, 1.0, 1.0, 1.0]
c.local_fit.fit = FitResult(ok=True, start_profile=[{"minute": 5 * k, "heat": h, "elec": e} for k, (h, e) in enumerate(zip(heat, elec))])
r5, r10, r15 = c.local_fit.build_ramp(5), c.local_fit.build_ramp(10), c.local_fit.build_ramp(15)
print("ramp from the profile:", r5, r10, r15)
# per 5-min bin; trailing steps within 0.03 (heat) and 0.05 (electricity) of steady are dropped
assert r5 == [(0.3, 0.5), (0.6, 0.8), (0.8, 0.9), (0.9, 0.95)], r5
assert close(r10, [(0.45, 0.65), (0.85, 0.925)]), r10                    # bins averaged in pairs
assert close(r15, [(0.567, 0.733), (0.96, 0.98)]), r15                   # ... in threes (0.04 off steady: kept)
c.local_fit.fit = FitResult(ok=True, start_profile=[{"minute": 0, "heat": 1.0, "elec": 1.0}] * 9)
assert c.local_fit.build_ramp(15) == []                                           # already steady
print("build_ramp ok")

# ---------------------------------------------------------------- measured COP
hass, c = T0.setup(T0.fc)
t0 = 1_000_000.0
for k in range(5):                                                      # 5 readings over 240 s: span too short
    assert c.live._cop(t0 + 60 * k, 3.0, 1.0) is None
assert c.live._cop(t0 + 300, 3.0, 1.0) == 3.0                                # 6 readings over 300 s
assert c.live._cop(t0 + 360, 6.0, 1.0) == 3.43                                # net heat / electricity, to the cop decimals (tuning.yaml rounding)
assert c.live._cop(t0 + 420, None, 1.0) == 3.43 and c.live._cop(t0 + 430, 3.0, None) == 3.43   # a missing value is skipped
n = len(c.live._cop_win)
assert c.live._cop(t0 + 440, -2.0, 1.0) == 3.43 and len(c.live._cop_win) == n     # a defrost (negative heat) is skipped
c.live.dhw_now = True                                                        # hot water: not space heating
assert c.live._cop(t0 + 450, 9.0, 1.0) == 3.43 and len(c.live._cop_win) == n
c.live.dhw_now = False
assert c.live._cop(t0 + 361 + 900, 3.0, 1.0) is None and len(c.live._cop_win) == 1   # older than 15 min dropped
# #70: no COP while the compressor is off, and a new run starts a new window
for k in range(6):
    c.live._cop(t0 + 1300 + 60 * k, 3.0, 1.0)
assert c.live._cop(t0 + 1700, 3.0, 1.0) == 3.0
assert c.live._cop(t0 + 1710, 0.3, 0.05, running=False) is None and c.live._cop_win == []
assert c.live._cop(t0 + 1720, 3.0, 1.0) is None and len(c.live._cop_win) == 1
hass, c = T0.setup(T0.fc)
for k in range(6):
    v = c.live._cop(t0 + 60 * k, 0.5, 0.15)
assert v is None                                                        # mean electricity not above 0.15 kW
hass, c = T0.setup(T0.fc)
for k in range(6):
    v = c.live._cop(t0 + 60 * k, 30.0, 1.0)
assert v == 10.0                                                        # clamped to COP_MAX
print("measured COP ok")

# ---------------------------------------------------------------- the backup heater's power (heatpump/backup_heater.py)
hass, c = T0.setup(T0.fc)
c.sources; c._sources["heater_on"] = "binary_sensor.heater"
hass.states.set("binary_sensor.heater", "off")
assert c.heater._power(False, 3.1) == (0.0, None)                  # off
hass.states.set("binary_sensor.heater", "on")
assert c.heater._power(False, 3.1) == (3.1, "total")               # compressor still, your meter: measured
assert c.heater._power(False, 0.1) == (0.0, None)                  # "on" but 0.1 kW measured: not running
hk, how = c.heater._power(True, 4.0)
assert how == "setting" and hk > 0                                      # with the compressor: the setting
c._sources["heater_power"] = "sensor.heater_w"
hass.states.set("sensor.heater_w", 2950, {"unit_of_measurement": "W"})
assert c.heater._power(True, 4.0) == (2.95, "meter")              # its own meter wins
hass.states.set("sensor.heater_w", 10, {"unit_of_measurement": "W"})
assert c.heater._power(True, 4.0) == (0.0, None)                  # its meter says off
# the live COP is the heat pump's own: a metered heater comes off both; estimated only: those readings are left out
hass, c = T0.setup(T0.fc)
for k in range(6):
    v = c.live._cop(t0 + 60 * k, 6.0, 2.0, heater_kw=1.0)
assert v == 5.0, v
hass, c = T0.setup(T0.fc)
for k in range(7):
    v = c.live._cop(t0 + 60 * k, 3.0 if k < 6 else 9.0, 1.0, heater=(k == 6))
assert v == 3.0 and len(c.live._cop_win) == 6, (v, len(c.live._cop_win))
print("backup heater power ok")


# ---------------------------------------------------------------- forecast fallback
class Resp:
    def __init__(self, status=200, data=None, etag=None):
        self.status, self.data, self.headers = status, data, ({"ETag": etag} if etag else {})

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    async def json(self, content_type="application/json"):
        return self.data


class Session:
    """Answers each GET with the next queued response (an exception is raised)."""
    def __init__(self):
        self.queue, self.calls = [], []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        item = self.queue.pop(0)
        sess = self

        class Ctx:
            async def __aenter__(self):
                if isinstance(item, Exception):
                    raise item
                return item

            async def __aexit__(self, *a):
                return False
        return Ctx()


aiohttp = types.ModuleType("aiohttp")
aiohttp.ClientTimeout = lambda total=None: ("timeout", total)
sys.modules.setdefault("aiohttp", aiohttp)
client = types.ModuleType("homeassistant.helpers.aiohttp_client")
client.async_get_clientsession = lambda hass: hass.session
sys.modules["homeassistant.helpers.aiohttp_client"] = client
OM = importlib.import_module("wpo.plan.open_meteo")
PFC = importlib.import_module("wpo.plan.price_forecast")


def om_data(temp_now=4.3, rh_now=90, hours=4, start=3600):
    """Open-Meteo's JSON: `hours` hours from `start` (ts)."""
    t = [start + 3600 * k for k in range(hours)]
    base = [4.1, 4.5, 5.0, 5.5]
    return {"hourly": {"time": t, "temperature_2m": [base[k % 4] for k in range(hours)],
                       "wind_speed_10m": [[15.8, 13.7, 12.0, 11.0][k % 4] for k in range(hours)],
                       "shortwave_radiation": [[0.0, 0.0, 10.0, 20.0][k % 4] for k in range(hours)],
                       "relative_humidity_2m": [[91, 88, 85, 80][k % 4] for k in range(hours)]},
            "current": {"temperature_2m": temp_now, "wind_speed_10m": 14.0, "relative_humidity_2m": rh_now}}


def om_now_data(hours=60, **kw):
    """A forecast from the current hour on (hours long), as Open-Meteo answers now."""
    import time as _t
    return om_data(hours=hours, start=_t.time() // 3600 * 3600, **kw)


def coord(forecast=T0.fc, located=True):
    hass, c = T0.setup(forecast)
    hass.config = types.SimpleNamespace(latitude=52.1234 if located else None, longitude=5.1789 if located else None)
    hass.session = Session()
    c.forecast._om = None                            # nothing fetched yet (setup's stand-in forecast off)
    return hass, c


async def forecast_tests():
    # Open-Meteo answers: its forecast and current values; no fallback note
    hass, c = coord()
    c.forecast._weather_fallback = "old note"
    hass.session.queue.append(Resp(data=om_data()))
    fc, cur = await c.forecast._weather()
    assert cur == (4.3, 14.0, None, 90) and fc == OM.parse(om_data())[0] and c.forecast._weather_fallback is None, (cur, c.forecast._weather_fallback)
    # the weather per hour for the panel's drawing: kept from each fetch for SKY_KEEP_S, and over a restart
    F, FC = c.forecast, sys.modules["wpo.plan.forecast"]
    om_kept = F._om
    F.sky = {}
    F.sky_add({0: {"code": 3}, 3600: {"code": 61}}, 3600)
    F.sky_add({7200: {"code": 0}}, 3600 + FC.SKY_KEEP_S)          # the first hour is now older than SKY_KEEP_S
    assert F.sky_at(3700) == {"code": 61} and F.sky_at(100) is None and F.sky_at(7300) == {"code": 0}
    F.om_load({"fetched": 1, "forecast": [], "current": [None, None, None, None], "sky": {"3600": {"code": 45}}})
    assert F.sky_at(3600) == {"code": 45}
    F.om_load(None)
    assert F.sky_at(3600) is None
    F._om = om_kept
    url, kw = hass.session.calls[0]
    assert url == OM.URL and kw["params"]["latitude"] == 52.1 and kw["params"]["longitude"] == 5.2, kw
    # the local weather history: Open-Meteo's past days on the first fetch, its past hours kept (step 7)
    assert kw["params"]["past_days"] == 92 and c.wx_hist.rows == {}, kw     # (these 1970 hours: past the 400 days kept)
    # within a minute: from the cache, no new request
    assert await c.forecast._weather() == (fc, cur) and len(hass.session.calls) == 1
    # Open-Meteo without a current temperature: the first forecast hour stands in (with its humidity)
    hass, c = coord()
    hass.session.queue.append(Resp(data=om_data(temp_now=None)))
    fc, cur = await c.forecast._weather()
    first = next(x for x in fc if x[1] is not None)
    assert cur == (first[1], first[2], None, first[4]), cur
    # Open-Meteo is the only weather source: the weather entity and the removed weather sources are never read
    gone = {"weather", "wind", "irradiance", "humidity"}
    assert not gone & set(c.sources) or all(k not in T0.src for k in gone), "test setup still names removed sources"
    # Open-Meteo fails, nothing fetched before: the heat pump's outdoor reading held flat, the repair issue raised
    ir = sys.modules["homeassistant.helpers.issue_registry"]
    n_iss = len(ir.ISSUES)
    hass, c = coord()
    hass.session.queue.append(RuntimeError("no route"))
    fc, cur = await c.forecast._weather()
    assert fc == [] and cur == (2.5, None, None, None), (fc, cur)
    assert c.forecast._weather_fallback == "no weather forecast: outdoor from sensor.hp_out, held flat", c.forecast._weather_fallback
    assert ir.ISSUES[n_iss:] and ir.ISSUES[-1][1] == "no_weather_forecast", ir.ISSUES[n_iss:]
    st, info = c.health()
    assert c.forecast._weather_fallback in info["reduced"], (st, info)          # (no plan yet here: "no plan")
    # Open-Meteo down → the last forecast (stored, so also after a restart) while it covers the horizon (48 h) →
    # then the heat pump's outdoor reading held flat with the issue → back with the next fetch, the issue deleted
    hass, c = coord()
    hass.session.queue.append(Resp(data=om_now_data(hours=60)))
    fc0, cur0 = await c.forecast._weather()
    temps = lambda f: sum(1 for x in f if x[1] is not None)       # the hours (radiation adds half-hour points)
    assert c.forecast._weather_fallback is None and temps(fc0) == 60, (c.forecast._weather_fallback, temps(fc0))
    stored = c._om_store.data
    assert stored and stored["fetched"] == c.forecast._om[0] and temps(stored["forecast"]) == 60, stored and stored.keys()   # from this hour on
    hass, c = coord()                                    # a restart: the stored forecast loaded
    c.forecast._om = None
    c.forecast.om_load(stored)
    assert c.forecast._om[1] == [tuple(x) for x in stored["forecast"]]
    c.forecast._om = (c.forecast._om[0] - 3 * 3600, c.forecast._om[1], c.forecast._om[2])   # fetched 3 h ago
    hass.session.queue.append(Resp(status=500))
    fc, cur = await c.forecast._weather()
    assert fc == c.forecast._om[1] and cur[0] is not None and cur[3] is not None, cur
    assert c.forecast._weather_fallback.startswith("Open-Meteo unreachable: planning on its forecast of"), c.forecast._weather_fallback
    n_iss = len(ir.ISSUES)
    # 13 h later the 60 h forecast no longer reaches 48 h ahead: the flat fallback and the issue
    c.forecast._om = (c.forecast._om[0], [(t - 13 * 3600, *v) for t, *v in c.forecast._om[1]], c.forecast._om[2])
    hass.session.queue.append(RuntimeError("down"))
    fc, cur = await c.forecast._weather()
    assert fc == [] and cur[0] == 2.5 and "held flat" in c.forecast._weather_fallback
    assert ir.ISSUES[-1][1] == "no_weather_forecast" and len(ir.ISSUES) == n_iss + 1
    hass.session.queue.append(RuntimeError("down"))     # still down: the issue is not raised again
    await c.forecast._weather()
    assert len(ir.ISSUES) == n_iss + 1
    hass.session.queue.append(Resp(data=om_now_data(hours=60)))
    fc, cur = await c.forecast._weather()                # Open-Meteo back: its forecast, the issue deleted
    assert temps(fc) == 60 and c.forecast._weather_fallback is None
    assert ir.DELETED[-1] == ("wp_optimizer", "no_weather_forecast"), ir.DELETED[-1:]
    # Open-Meteo without a single temperature: as down (nothing kept here: the flat fallback)
    hass, c = coord()
    hass.session.queue.append(Resp(data={"hourly": {"time": [3600], "temperature_2m": [None]}, "current": {}}))
    fc, cur = await c.forecast._weather()
    assert fc == [] and cur[0] == 2.5 and c.forecast._om is None
    # the days asked for (from midnight UTC) leave a plan's 48 h covered for a day after the fetch, at any hour (#179)
    asked = OM.query(52.1, 5.2)["forecast_days"] * 24
    for fetched in (0, 12, 23.9):
        c.forecast._om = (fetched * 3600.0, [(k * 3600.0, 5.0, 10.0, None, 80.0) for k in range(asked)], (5.0, 10.0, None, 80.0))
        assert c.forecast._om_covers((fetched + 23) * 3600.0), (asked, fetched)
    # no home location: Open-Meteo never asked; the heat pump's reading held flat, said in the health note
    hass, c = coord(located=False)
    fc, cur = await c.forecast._weather()
    assert hass.session.calls == [] and fc == [] and cur[0] == 2.5 and "no home location" in c.forecast._weather_fallback
    # the humidity: Open-Meteo's (Forecast.rh_now), the forecast hour nearest
    hass, c = coord()
    hass.session.queue.append(Resp(data=om_now_data(hours=60)))
    await c.forecast._weather()
    import time as _t
    assert c.forecast.rh_now(_t.time()) in (91, 88, 85, 80) and c.forecast.rh_now(0.0) is None
    # no outdoor temperature at all: None, and the plan message says why
    hass, c = coord()
    hass.states.set("sensor.hp_out", "unavailable")
    hass.session.queue.append(RuntimeError("down"))
    assert await c.forecast._weather() is None
    assert c.plan_message == "no outdoor temperature: Open-Meteo unreachable and the heat pump's outdoor sensor unavailable", c.plan_message
    print("forecast fallback ok")

    # ------------------------------------------------------------ price forecast: fetched every few hours, kept a day
    FC = importlib.import_module("wpo.plan.forecast")
    hass, c = coord()
    hass.config.country, hass.config.currency = "NL", "EUR"
    iso = lambda ts: datetime.fromtimestamp(ts, timezone.utc).isoformat()
    data = {"prices": [{"startsAt": iso(3600), "total": 0.10}, {"startsAt": iso(4500), "total": 0.12}], "knownUntil": iso(3600)}
    hass.session.queue.append(Resp(data=data))
    pfc, why = await c.forecast._price_forecast()
    assert pfc == PFC.parse(data)[0] and why is None and hass.session.calls[0][1]["params"]["region"] == "NL"
    assert (await c.forecast._price_forecast())[0] == pfc and len(hass.session.calls) == 1      # within 3 h: kept

    def age(s):
        c.forecast._pfc = (c.forecast._pfc[0] - s, *c.forecast._pfc[1:])
        c.forecast._pfc_try = {}
    age(FC.PRICE_FC_FETCH_S)
    hass.session.queue.append(Resp(status=503))
    assert (await c.forecast._price_forecast())[0] == pfc and len(hass.session.calls) == 2      # failed: the last one
    assert (await c.forecast._price_forecast())[0] == pfc and len(hass.session.calls) == 2      # not tried at every plan
    age(86400)
    hass.session.queue.append(RuntimeError("down"))
    assert await c.forecast._price_forecast() == (None, "price forecast unavailable")           # older than a day: none
    c.forecast._pfc_try = {}
    hass.session.queue.append(Resp(data={"prices": []}))
    assert (await c.forecast._price_forecast())[0] is None                                      # empty: none
    # another zone: its own forecast, never the other's; in kroner by the ECB's rate, without a rate none
    c.settings["price_zone"], hass.config.currency = "dk1", "DKK"
    n = len(hass.session.calls)
    hass.session.queue += [Resp(data=data), RuntimeError("down")]
    assert await c.forecast._price_forecast() == (None, "price forecast unavailable") and len(hass.session.calls) == n + 2
    c.forecast._rates, c.forecast._rates_try = (c.forecast._pfc[0], {"DKK": 7.5}), 0.0
    pfc, why = await c.forecast._price_forecast()
    assert why is None and abs(pfc[0][2] - 0.75) < 1e-9 and len(hass.session.calls) == n + 2, pfc
    # a country without a zone, or with several: said, nothing fetched
    c.settings["price_zone"], hass.config.country = "auto", "DK"
    assert await c.forecast._price_forecast() == (None, "price forecast needs a price zone (Reconfigure)")
    assert len(hass.session.calls) == n + 2
    print("price forecast cache ok")

    # ------------------------------------------------------------ the prices themselves from EpexPredictor
    hass, c = coord()
    hass.config.country, hass.config.currency = "NL", "EUR"
    c.settings.update(tariff="dynamic", price_source="market", price_incl=False, price_hourly=False, price_zone="auto")
    hass.session.queue.append(RuntimeError("down"))
    assert await c.forecast.market_prices() == ([], 0.0) and c.forecast._issues == {"no_market_prices"}     # never fetched
    c.forecast._pfc_try = {}
    t0 = time.time() // 3600 * 3600
    data = {"prices": [{"startsAt": iso(t0 + i * 900), "total": 0.10 + 0.01 * (i % 4)} for i in range(4 * 160)],
            "knownUntil": iso(t0 + 3600 * 20 - 900)}
    hass.session.queue.append(Resp(data=data))
    prices, known_end = await c.forecast.market_prices()
    assert len(prices) == 640 and known_end == t0 + 3600 * 20 and not c.forecast._issues
    c.settings["price_hourly"] = True                           # billed per hour: the mean of its quarters
    assert [len(x) if isinstance(x, list) else x for x in c.forecast.market_now()] == [160, known_end]
    assert abs(c.forecast.market_now()[0][0][2] - 0.115) < 1e-9
    c.settings["price_hourly"] = False
    # unreachable for two days, also over a restart: the last prices as far as they reach, and a notice
    f = c.forecast._pfc
    kept = {"fetched": f[0] - 2 * 86400, "zone": f[2], "known_end": f[3], "prices": [[a, v] for a, _, v in f[1]], "rates": None}
    c.forecast._pfc, c.forecast._pfc_try = None, {}
    c.forecast.px_load(kept)
    hass.session.queue.append(RuntimeError("down"))
    assert await c.forecast.market_prices() == (prices, known_end) and c.forecast._issues == {"no_market_prices"}
    # reachable, but with older prices: the kept ones stay and are asked for again; published prices a day late: a notice
    c.forecast._pfc, c.forecast._pfc_try, c.forecast._issues = (f[0] - FC.PRICE_FC_FETCH_S, *f[1:]), {}, set()
    old = {"prices": data["prices"][:200], "knownUntil": iso(t0 - 900)}
    hass.session.queue.append(Resp(data=old))
    assert await c.forecast.market_prices() == (prices, known_end) and not c.forecast._issues
    assert c.forecast._pfc[0] == f[0] - FC.PRICE_FC_FETCH_S
    c.forecast._pfc, c.forecast._pfc_try = (f[0], f[1], f[2], t0 - 3 * 86400), {}
    hass.session.queue.append(Resp(data={"prices": data["prices"], "knownUntil": iso(t0 - 3 * 86400 - 900)}))
    await c.forecast.market_prices()
    assert c.forecast._issues == {"no_market_prices"}
    # used up: estimated from the last ones over the whole horizon, none of it a published price
    past = [(a - 30 * 86400, b - 30 * 86400, v) for a, b, v in f[1]]
    c.forecast._pfc = (f[0] - 30 * 86400, past, f[2], f[3] - 30 * 86400)
    est, end = c.forecast.market_now()
    assert est[-1][1] >= time.time() + 48 * 3600 and end < est[len(past)][0] <= time.time() and len(est) > len(past) + 192
    assert abs(est[-1][2] - 0.115) < 1e-9 and c.forecast._pfc[1] == past
    c.forecast.px_load(None)
    assert c.forecast.market_now() == ([], 0.0)
    c.forecast.px_load({"fetched": 1, "prices": [["x"]]})
    assert c.forecast.market_now() == ([], 0.0)
    # the plan and the panel take them; no price sensor is missed
    c.forecast.px_load(kept)
    got = await c.planner._prices(timezone.utc, datetime.now(timezone.utc))
    assert got == (prices, known_end)
    c.refresh_sources()
    assert c.sources["price"] == "sensor.wpo_market_price"
    c.check_availability()
    assert "price" not in c._unavailable
    b = PANEL.price_now_info(c, t0 + 60)
    st = c.settings
    assert b["base"] == 0.10 and abs(b["all_in"] - (0.10 + st["markup"] + st["energy_tax"]) * (1 + st["vat"] / 100)) < 1e-9, b
    print("market prices ok")


asyncio.run(forecast_tests())
# chosen sensors without long-term statistics (#43: the room sensor, 0 usable hours): a repair issue with the sensors
# and their roles, an error when the House model cannot learn at all; deleted at a fit that reads them all
_ir = sys.modules["homeassistant.helpers.issue_registry"]
_hass, _c = coord()
_room = _c.sources["room"]
_n = len(_ir.ISSUES)
_c.local_fit._stats_issue([_room])
_dom, _iid, _kw = _ir.ISSUES[-1]
assert len(_ir.ISSUES) == _n + 1 and _iid == "no_statistics" and _kw["severity"] == "error", _ir.ISSUES[_n:]
assert _room in _kw["translation_placeholders"]["sensors"] and "(room)" in _kw["translation_placeholders"]["sensors"], _kw
_c.local_fit._stats_issue(["sensor.other_thing"])
assert _ir.ISSUES[-1][2]["severity"] == "warning", _ir.ISSUES[-1]          # not one the House model needs
_c.local_fit._stats_issue([])
assert _ir.DELETED[-1] == ("wp_optimizer", "no_statistics"), _ir.DELETED[-1:]
print("statistics issue ok")
print("coordinator parts ok")
