import asyncio, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T
import importlib
P = importlib.import_module("wpo.pumpctl")
from test_pump import PTS
async def main():
    hass, co = T.setup(T.fc)
    co.update_target(); await co.async_replan()
    import json
    MF = importlib.import_module("wpo.mapfile")
    man = json.load(open(os.path.join(HERE, "..", "custom_components/wp_optimizer/maps/manifest.json")))
    e = next(x for x in man["maps"] if x["code"] == "MDC05J3E5")
    real = MF.load(open("/homeassistant/.storage/wp_optimizer_maps/MDC05J3E5-2026.12.11-3.map.gz", "rb").read(), e,
                   lpm=13.0, pump_kw=co.pump_kw_at)
    co.model_code = "MDC05J3E5"; co.unit_model = lambda: real
    co.manifest_entry = lambda: e
    u = real; n = [0]; orig = u.by_heat
    def cnt(*a, **k): n[0] += 1; return orig(*a, **k)
    u.by_heat = cnt
    for steer in (False, True):
        co.pump_curve = P.PumpCurve.fit(PTS, 1.0) if steer else None
        co.settings["control_pump"] = steer
        n[0] = 0; t = time.perf_counter(); co._loop_dt = None; await co.async_replan()
        print(f"steer={steer}: {n[0]} map lookups, {time.perf_counter()-t:.1f} s, pump_flows={len(co.pump_flows())}")
asyncio.run(main())
