"""The attributes the price list is read from (plan/inputs.parse_prices): the price sensor's own, and for the Octopus
Energy integration (BottlecapDave/HomeAssistant-OctopusEnergy, the UK) its rate events.

Octopus Energy's price sensor (``sensor.octopus_energy_electricity_<serial>_<mpan>_current_rate``, £/kWh with VAT) holds
only the current rate; the day's rates are on separate event entities of the same meter
(``event.octopus_energy_electricity_<serial>_<mpan>_current_day_rates`` / ``_next_day_rates``, attribute ``rates`` =
[{start, end, value_inc_vat, ...}]). They are found by the meter (``mpan`` and ``serial_number`` attributes), so a
renamed entity still matches, and added as ``rates``. Any tariff of the integration works this way (Agile, Go, Cosy,
Flux, Tracker, fixed), the rates with VAT: *Price already includes tax and VAT* on."""
from __future__ import annotations

RATE_EVENTS = ("_previous_day_rates", "_current_day_rates", "_next_day_rates")


def octopus_rates(hass, attrs: dict) -> list:
    """The rate list of the Octopus Energy meter behind a price sensor's attributes; [] when it is not one."""
    mpan, serial = attrs.get("mpan"), attrs.get("serial_number")
    if not mpan or attrs.get("is_export"):
        return []
    out = []
    for st in hass.states.async_all("event"):
        a = st.attributes
        if str(a.get("mpan")) != str(mpan) or (serial and str(a.get("serial_number")) != str(serial)):
            continue
        if st.entity_id.endswith(RATE_EVENTS) and "export" not in st.entity_id and isinstance(a.get("rates"), list):
            out.extend(r for r in a["rates"] if isinstance(r, dict))
    return out


def price_attributes(hass, state) -> dict:
    """The price sensor's attributes, with an Octopus Energy meter's rates added as ``rates``."""
    if state is None:
        return {}
    attrs = dict(state.attributes)
    if not attrs.get("rates"):
        try:
            rates = octopus_rates(hass, attrs)
        except Exception:  # noqa: BLE001 - a missing event list never breaks the price
            rates = []
        if rates:
            attrs["rates"] = rates
    return attrs
