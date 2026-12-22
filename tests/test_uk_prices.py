"""The pound and the UK's Octopus Energy prices: ha/currency.py, ha/price_source.py, plan/inputs.parse_prices
(the rates of its event entities), history/saving.price_value (pence)."""
import importlib
from datetime import datetime, timezone
import test_coordinator_smoke  # noqa: F401  stand-in HA, the package as "wpo"
CUR = importlib.import_module("wpo.ha.currency")
PS = importlib.import_module("wpo.ha.price_source")
IN = importlib.import_module("wpo.plan.inputs")
SV = importlib.import_module("wpo.history.saving")

class _Cfg:
    def __init__(self, c): self.currency = c
class _H:
    def __init__(self, c=None, states=()): self.config = _Cfg(c); self.states = _States(states)
class _St:
    def __init__(self, eid, attrs): self.entity_id, self.attributes = eid, attrs
class _States:
    def __init__(self, sts): self.sts = list(sts)
    def async_all(self, domain=None): return [s for s in self.sts if domain is None or s.entity_id.startswith(domain + ".")]

# the currency: Home Assistant's, € when not set
assert CUR.info(_H("GBP")) == {"code": "GBP", "sign": "£", "sub": "p", "after": False}
assert CUR.info(_H("PLN")) == {"code": "PLN", "sign": "zł", "sub": "gr", "after": True} and not CUR.info(_H("EUR"))["after"]
assert CUR.info(_H(None))["sign"] == "€" and CUR.info(_H("EUR"))["sub"] == "ct"
assert CUR.unit("€/kWh", _H("GBP")) == "£/kWh" and CUR.unit("€/K·d", _H("EUR")) == "€/K·d" and CUR.unit(None, _H("GBP")) is None
assert CUR.sign(_H("XYZ")) == "XYZ"

# Octopus Energy: the price sensor has the meter, the rates are on its event entities
M = {"mpan": "1900000000001", "serial_number": "21L000001", "tariff": "E-1R-AGILE-24-10-01-C", "is_export": False,
     "start": "2026-12-18T16:00:00+00:00", "end": "2026-12-18T16:30:00+00:00"}
def rates(day, vals):
    return [{"start": f"2026-12-{day}T{h:02d}:{m:02d}:00+00:00", "end": f"2026-12-{day}T{h + (m == 30):02d}:{(m + 30) % 60:02d}:00+00:00",
             "value_inc_vat": v, "is_capped": False} for (h, m), v in zip([(h, m) for h in range(24) for m in (0, 30)], vals)]
ev_today = _St("event.octopus_energy_electricity_21l000001_1900000000001_current_day_rates", {"mpan": M["mpan"], "serial_number": M["serial_number"], "rates": rates(18, [0.20] * 48)})
ev_next = _St("event.octopus_energy_electricity_21l000001_1900000000001_next_day_rates", {"mpan": M["mpan"], "serial_number": M["serial_number"], "rates": rates(19, [0.10] * 48)})
other = _St("event.octopus_energy_electricity_99_2000000000002_current_day_rates", {"mpan": "2000000000002", "serial_number": "99", "rates": rates(18, [9.0] * 48)})
gas = _St("event.octopus_energy_gas_x_y_current_day_rates", {"mprn": "123", "rates": rates(18, [0.05] * 48)})
h = _H("GBP", [ev_today, ev_next, other, gas])
sensor = _St("sensor.octopus_energy_electricity_21l000001_1900000000001_current_rate", M)
attrs = PS.price_attributes(h, sensor)
assert len(attrs["rates"]) == 96, len(attrs["rates"])
now = datetime(2026, 12, 18, 16, 10, tzinfo=timezone.utc)
p = IN.parse_prices(attrs, timezone.utc, now)
assert len(p) == 96 and p[0][2] == 0.20 and p[-1][2] == 0.10 and p[0][1] - p[0][0] == 1800, (len(p), p[:2])
# a renamed sensor still finds its meter; an export meter and a sensor without a meter get nothing added
assert len(PS.price_attributes(h, _St("sensor.my_price", M))["rates"]) == 96
assert "rates" not in PS.price_attributes(h, _St("sensor.x", dict(M, is_export=True)))
assert "rates" not in PS.price_attributes(h, _St("sensor.nordpool", {"raw_today": []}))
assert PS.price_attributes(h, None) == {}

# pence as cents; pounds as they are
assert abs(SV.price_value(24.5, "p/kWh") - 0.245) < 1e-12 and SV.price_value(0.245, "GBP/kWh") == 0.245
print("uk prices ok")

# setup finds the import meter's current rate (not the export meter's)
DI = importlib.import_module("wpo.ha.discovery")
ents = [DI.Ent("sensor.octopus_energy_electricity_21l000001_1900000000009_export_current_rate", "octopus_energy", "x", attributes=dict(M, is_export=True)),
        DI.Ent("sensor.octopus_energy_electricity_21l000001_1900000000001_current_rate", "octopus_energy", "y", attributes=M)]
assert DI.find_price(ents) == "sensor.octopus_energy_electricity_21l000001_1900000000001_current_rate"
print("uk discovery ok")

# grosze and öre per kWh as cents; zł/MWh and zł/kWh
SV = importlib.import_module("wpo.history.saving")
assert [round(SV.price_value(v, u), 4) for v, u in ((62, "gr/kWh"), (110, "öre/kWh"), (620, "PLN/MWh"), (1.2, "zł/kWh"), (30, "p/kWh"))] == [0.62, 1.1, 0.62, 1.2, 0.3]
print("price units ok")
