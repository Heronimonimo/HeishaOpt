"""Capacity tables: lookup of HeishaMon model strings, interpolation, use in the optimiser."""
import importlib, os, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
from unit_fixture import DefaultUnit  # noqa: E402  (the stand-in heat pump; the integration has only unit maps)
ht = importlib.import_module("wpo.reference_tables"); opt = importlib.import_module("wpo.optimizer")
model = importlib.import_module("wpo.model"); T = importlib.import_module("wpo.reference_tables_data").TABLES

for s, want in [("WH-MDC05J3E5", "MDC05J3E5"), ("IDU:WH-SDC0305J3E5, ODU:WH-UD05JE5", "UD05JE5"),
                ("wh-ud09je5-1", "UD09JE5"), ("WH-ADC0309J3E5 / WH-UD07JE5", "UD07JE5"),
                ("WH-MDC05H3E5", "MDC05H3E5"), ("IDU:WH-SDC09H3E5-1, ODU:WH-UD09HE5-1", "UD09HE5"),
                ("WH-UDZ07KE5", "UDZ07KE5"), ("WH-WDG09LE5", "WDG09LE5"), ("WH-UX12HE8", "UX12HE8"),
                ("WH-MXC12J9E8", "MXC12J9E8"), ("WH-WXG09ME8", "WXG09ME8"), ("WH-UDZ09KE8", None), ("", None), (None, None)]:
    assert ht.lookup(s) == want, (s, ht.lookup(s))
t = T["MDC05J3E5"]
assert ht.capacity_kw(t, 7, 35) == 5.0                       # table point
assert ht.capacity_kw(t, -11, 35) == 5.0                     # -15 and -7 rows both 5000 W at 35 °C
assert abs(ht.capacity_kw(t, -17.5, 35) - (4160 + 5000) / 2000) < 1e-9
mid = ht.capacity_kw(t, -3.0, 40)                            # between -7/2 and 35/45
assert 4.8 <= mid <= 5.0, mid
assert ht.capacity_kw(t, -18, 58) is None                    # 60 °C not available at -20/-15
assert ht.capacity_kw(t, 7, 65) is None                      # above 60 °C
assert ht.capacity_kw(t, -30, 35) == 4.16                    # clamped to -20 row
assert abs(ht.cop(t, 7, 35) - 5000 / 990) < 1e-9
print("lookup + interpolation ok; MDC05 at -3 °C/40 °C: %.2f kW, COP A7W35 %.2f" % (mid, ht.cop(t, 7, 35)))

# optimiser: cold day, the table caps the output below the linear default (5 kW + 0.08/K)
p = model.Params(heat_loss=0.25, thermal_mass=8, unit=DefaultUnit(qmin=1.5, qmax0=9.0, qmax1=0.0))
steps = [opt.Step(ts=i * 900, dt_h=0.25, price=0.25, t_out=-15, wind=10, irr=0, tmin=20, target=20.5, tmax=21.5)
         for i in range(48)]
for name, s in [("no table", opt.Settings()), ("MDC05 table", opt.Settings(table=t, flow_max=45)),
                ("MDC05 table + table COP", opt.Settings(table=t, flow_max=45))]:
    plan = opt.optimise(p, s, steps, 20.5, True)
    qm = max(x["q"] for x in plan.steps)
    print(f"{name:25s} max heat {qm:.2f} kW, room end {plan.steps[-1]['t_room']:.2f}, cost €{plan.cost:.2f}, "
          f"cop range {min(x['cop'] or 9 for x in plan.steps):.2f}-{max(x['cop'] or 0 for x in plan.steps):.2f}")
    if s.table:
        assert qm <= ht.max_capacity_kw(t, -15, 45) + 1e-6
print("optimiser with table ok")
