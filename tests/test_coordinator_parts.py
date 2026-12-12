"""Coordinator parts without a test of their own: the start-up ramp (build_ramp), the measured COP (_cop)
and the forecast fallback chain (_weather / _open_meteo / _humidity_now, _price_forecast's cache and ETag).
Uses the stand-in HA of test_coordinator_smoke, with a fake aiohttp session for the two fetchers."""
import asyncio, os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T0   # noqa: E402   (its stand-in HA and setup; does not run its main)
import importlib   # noqa: E402
C = T0.C
FitResult = importlib.import_module("wpo.models.fit").FitResult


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
assert c.live._cop(t0 + 360, 6.0, 1.0) == 3.43                                # net heat / electricity, to the cop decimals (settings.yaml rounding)
assert c.live._cop(t0 + 420, None, 1.0) == 3.43 and c.live._cop(t0 + 430, 3.0, None) == 3.43   # a missing value is skipped
n = len(c.live._cop_win)
assert c.live._cop(t0 + 440, -2.0, 1.0) == 3.43 and len(c.live._cop_win) == n     # a defrost (negative heat) is skipped
c.live.dhw_now = True                                                        # hot water: not space heating
assert c.live._cop(t0 + 450, 9.0, 1.0) == 3.43 and len(c.live._cop_win) == n
c.live.dhw_now = False
assert c.live._cop(t0 + 361 + 900, 3.0, 1.0) is None and len(c.live._cop_win) == 1   # older than 15 min dropped
hass, c = T0.setup(T0.fc)
for k in range(6):
    v = c.live._cop(t0 + 60 * k, 0.5, 0.15)
assert v is None                                                        # mean electricity not above 0.15 kW
hass, c = T0.setup(T0.fc)
for k in range(6):
    v = c.live._cop(t0 + 60 * k, 30.0, 1.0)
assert v == 10.0                                                        # clamped to COP_MAX
print("measured COP ok")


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


def om_data(temp_now=4.3, rh_now=90):
    return {"hourly": {"time": [3600 * k for k in range(1, 5)], "temperature_2m": [4.1, 4.5, 5.0, 5.5],
                       "wind_speed_10m": [15.8, 13.7, 12.0, 11.0], "shortwave_radiation": [0.0, 0.0, 10.0, 20.0],
                       "relative_humidity_2m": [91, 88, 85, 80]},
            "current": {"temperature_2m": temp_now, "wind_speed_10m": 14.0, "relative_humidity_2m": rh_now}}


def coord(forecast=T0.fc, located=True):
    hass, c = T0.setup(forecast)
    hass.config = types.SimpleNamespace(latitude=52.1234 if located else None, longitude=5.1789 if located else None)
    hass.session = Session()
    return hass, c


async def forecast_tests():
    # Open-Meteo answers: its forecast and current values; no fallback note
    hass, c = coord()
    c.forecast._weather_fallback = "old note"
    hass.session.queue.append(Resp(data=om_data()))
    fc, cur = await c.forecast._weather()
    assert cur == (4.3, 14.0, None, 90) and fc == OM.parse(om_data())[0] and c.forecast._weather_fallback is None, (cur, c.forecast._weather_fallback)
    url, kw = hass.session.calls[0]
    assert url == OM.URL and kw["params"]["latitude"] == 52.1 and kw["params"]["longitude"] == 5.2, kw
    # the local weather history: Open-Meteo's past days on the first fetch, its past hours kept (step 7)
    assert kw["params"]["past_days"] == 92 and c.wx_hist.rows == {}, kw     # (these 1970 hours: past the 400 days kept)
    # within a minute: from the cache, no new request
    assert await c.forecast._weather() == (fc, cur) and len(hass.session.calls) == 1
    # Open-Meteo without a current temperature: the first forecast hour stands in; the humidity source overrides
    hass, c = coord()
    T0.src["humidity"] = "sensor.rh"; hass.states.set("sensor.rh", 77.0); c.refresh_sources()
    hass.session.queue.append(Resp(data=om_data(temp_now=None)))
    fc, cur = await c.forecast._weather()
    first = next(x for x in fc if x[1] is not None)
    assert cur == (first[1], first[2], None, 77.0), cur
    del T0.src["humidity"]
    # Open-Meteo fails, nothing cached: the weather entity, with the note
    hass, c = coord()
    hass.session.queue.append(RuntimeError("no route"))
    fc, cur = await c.forecast._weather()
    assert len(fc) == 24 and cur[0] == 3.0 and abs(cur[1] - 4.0 * 3.6) < 1e-9, cur
    assert c.forecast._weather_fallback == "Open-Meteo unavailable: forecast from weather.knmi", c.forecast._weather_fallback
    # Open-Meteo fails with a forecast from under 6 h ago: that one is kept
    hass, c = coord()
    hass.session.queue += [Resp(data=om_data()), Resp(status=500)]
    first = await c.forecast._weather()
    c.forecast._om = (c.forecast._om[0] - 3600, c.forecast._om[1], c.forecast._om[2])                       # an hour old: fetched again, fails
    assert await c.forecast._weather() == first and len(hass.session.calls) == 2 and c.forecast._weather_fallback is None
    c.forecast._om = (c.forecast._om[0] - 6 * 3600, c.forecast._om[1], c.forecast._om[2])                   # 7 h old: too old, the weather entity
    hass.session.queue.append(Resp(status=500))
    fc, cur = await c.forecast._weather()
    assert len(fc) == 24 and c.forecast._weather_fallback.startswith("Open-Meteo unavailable")
    # Open-Meteo without a single temperature: the weather entity
    hass, c = coord()
    hass.session.queue.append(Resp(data={"hourly": {"time": [3600], "temperature_2m": [None]}, "current": {}}))
    fc, cur = await c.forecast._weather()
    assert len(fc) == 24 and c.forecast._weather_fallback.startswith("Open-Meteo unavailable") and c.forecast._om is None
    # no home location: the weather entity, Open-Meteo never asked, no fallback note (since step 7 the only way to
    # the weather entity besides an Open-Meteo failure: the setting *Forecast source* was removed)
    hass, c = coord(located=False)
    fc, cur = await c.forecast._weather()
    assert hass.session.calls == [] and c.forecast._weather_fallback is None and cur[3] is None and len(fc) == 24
    # the humidity: the source, else the weather entity's attribute
    hass.states.set("weather.knmi", "cloudy", {"temperature": 3.0, "wind_speed": 4.0, "wind_speed_unit": "m/s", "humidity": 93})
    assert c.forecast._humidity_now() == 93.0 and (await c.forecast._weather())[1][3] == 93.0
    T0.src["humidity"] = "sensor.rh"; hass.states.set("sensor.rh", 81.5); c.refresh_sources()
    assert c.forecast._humidity_now() == 81.5 and (await c.forecast._weather())[1][3] == 81.5
    hass.states.set("sensor.rh", "unavailable")
    assert c.forecast._humidity_now() == 93.0
    hass.states.set("weather.knmi", "cloudy", {"temperature": 3.0, "humidity": "n/a"})
    assert c.forecast._humidity_now() is None
    del T0.src["humidity"]
    # weather entity without a forecast: current weather held flat
    hass, c = coord(forecast=None, located=False)
    fc, cur = await c.forecast._weather()
    assert fc == [] and cur[0] == 3.0 and c.forecast._weather_fallback == "no hourly forecast: current weather held flat"
    # no weather at all: the real outdoor sensor, then the heat pump's reading
    hass, c = coord(forecast=None, located=False)
    hass.states.set("weather.knmi", "unavailable", {})
    fc, cur = await c.forecast._weather()
    assert cur[0] == 3.0 and c.forecast._weather_fallback == "no weather: outdoor from sensor.knmi_t, held flat"
    hass.states.set("sensor.knmi_t", "unavailable")
    fc, cur = await c.forecast._weather()
    assert cur[0] == 2.5 and c.forecast._weather_fallback == "no weather: outdoor from sensor.hp_out, held flat"
    # ... and with Open-Meteo also failing: no Open-Meteo note over the outdoor-sensor note
    hass.config = types.SimpleNamespace(latitude=52.1234, longitude=5.1789)
    hass.session.queue.append(RuntimeError("down"))
    fc, cur = await c.forecast._weather()
    assert cur[0] == 2.5 and c.forecast._weather_fallback == "no weather: outdoor from sensor.hp_out, held flat"
    # no outdoor temperature at all: None, and the plan message says why
    hass.states.set("sensor.hp_out", "unavailable")
    hass.session.queue.append(RuntimeError("down"))
    assert await c.forecast._weather() is None
    assert c.plan_message == "no outdoor temperature: weather and outdoor sensors unavailable"
    print("forecast fallback ok")

    # ------------------------------------------------------------ price forecast: cache, ETag, keep a day
    hass, c = coord()
    data = {"unit": "EUR/MWh", "forecasts": [{"time": "2026-12-01T00:00:00+00:00", "predicted": 100.0},
                                             {"time": "2026-12-01T01:00:00+00:00", "predicted": 120.0}]}
    hass.session.queue.append(Resp(data=data, etag='"v1"'))
    pfc = await c.forecast._price_forecast()
    assert pfc == PFC.parse(data) and c.forecast._pfc[2] == '"v1"' and hass.session.calls[0][1]["headers"] == {}
    assert await c.forecast._price_forecast() == pfc and len(hass.session.calls) == 1        # within a minute: cached
    c.forecast._pfc = (c.forecast._pfc[0] - 120, c.forecast._pfc[1], c.forecast._pfc[2])
    hass.session.queue.append(Resp(status=304))
    t_before = c.forecast._pfc[0]
    assert await c.forecast._price_forecast() == pfc and c.forecast._pfc[0] > t_before                # not modified: kept, re-checked
    assert hass.session.calls[1][1]["headers"] == {"If-None-Match": '"v1"'}
    c.forecast._pfc = (c.forecast._pfc[0] - 120, c.forecast._pfc[1], c.forecast._pfc[2])
    hass.session.queue.append(Resp(status=503))
    assert await c.forecast._price_forecast() == pfc                                         # failed: the last one (< a day)
    c.forecast._pfc = (c.forecast._pfc[0] - 86400, c.forecast._pfc[1], c.forecast._pfc[2])
    hass.session.queue.append(RuntimeError("down"))
    assert await c.forecast._price_forecast() is None                                        # older than a day: none
    hass.session.queue.append(Resp(data={"forecasts": []}))
    keep = c.forecast._pfc
    assert await c.forecast._price_forecast() is None and c.forecast._pfc == keep                     # empty: none, cache untouched
    hass, c = coord()
    hass.session.queue.append(Resp(status=304))                                     # 304 without a cache: nothing parsed
    assert await c.forecast._price_forecast() is None
    print("price forecast cache ok")


asyncio.run(forecast_tests())
print("coordinator parts ok")
