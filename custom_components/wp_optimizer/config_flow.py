"""Setup, Reconfigure and Configure (step 8, docs/settings-placement.md).

Setup (also Reconfigure, for an existing install: the same questions with its values; entity ids and data are kept):
  1. main: the HeishaMon device, confirm the Model it reports (supported or not), the room sensor, the tariff
     kind; a box for more (Advanced); then the tariff: dynamic (price sensor, tax included?, price forecast), fixed
     (one price) or two-rate (two prices, off-peak hours, weekends, holidays);
  2. prices: markup, energy tax and VAT (only when the price excludes them);
  3. sources (Advanced, or when a required source was not found): every source, empty = automatic, and the price forecast;
  4. hybrid (Advanced): a second heat source.
Everything else is found automatically (ha/discovery.py).

Configure (the options flow): only *Hide the HeishaOpt panel in the sidebar*, so the panel can be brought back while
it is hidden. Every other setting (the advanced settings, the learned values, the Power limit schedules) and the
HeishaMon actions (the HeishaMon setup, HeishaOpt's rules) are on the panel's Settings tab (ha/panel_settings.py).

The values live in the config entry: the sources at the top level of entry.options (as before), the settings in
entry.options["settings"] (ha/settings_migrate.py), the HeishaMon device in entry.options["heishamon_device"]."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (DOMAIN, NAME, NUM_BY_KEY, OPT_DEVICE, OPT_SETTINGS, REQUIRED_SOURCES,
                    SELECTS, SRC_MODEL, SRC_PRICE, SRC_ROOM, SWITCHES)
from .plan import tariff
from .const import ORDER, SOURCE_KEYS, source_domain as _source_domain
from .ha.discovery import entities_from_hass, heishamon_devices, resolve
from .heatpump.heishamon_rules import OPT_HOST
from .ha.panel import OPT_HIDE_PANEL
from .ha.settings_migrate import coerce, entry_settings
from .models.other_heat import OPT_KEY as OPT_HEAT_SOURCES, clean_sources as _clean_heat_sources


# the setup's settings per step (settings_placement: "setup")
MAIN_SETTINGS = ("hp_model",)
DYNAMIC_SETTINGS = ("price_incl", "price_forecast")   # tariff "dynamic": with the price sensor
PRICE_SETTINGS = ("markup", "energy_tax", "vat")
SOURCES_SETTINGS = ()

# The tariff (plan/tariff.py): dynamic (a price sensor with today's prices), fixed (one price per kWh) or two-rate time of
# use (peak and off-peak price by the local clock, weekends / holidays). Its settings (settings.yaml place "setup")
# live in entry.options["settings"] like every setup setting; the price sensor is needed only for dynamic. Installs
# from before the tariff are dynamic. The prices are on the basis of *Price already includes tax and VAT*.
TARIFF_FIELDS = {"fixed": ("tariff_price", "price_incl"),
                 "two_rate": (*tariff.KEYS[1:], "price_incl")}


def tariff_kind(options) -> str:
    return tariff.kind(entry_settings(options))


def _tariff_selector(key: str):
    if key in tariff.TIME_KEYS:
        return selector.TimeSelector()
    if key in tariff.SWITCH_KEYS:
        return selector.BooleanSelector()
    return setting_selector(key)


HYBRID_SETTINGS = ("hybrid", "hybrid_source", "hybrid_modulating", "hybrid_parallel", "hybrid_boiler_min_kw",
                   "hybrid_boiler_max_kw", "hybrid_boiler_flow_max", "hybrid_gas_kwh_m3", "hybrid_boiler_eff",
                   "hybrid_cop_7", "hybrid_cop_m7", "hybrid_min_on", "hybrid_min_off")
ADVANCED = "advanced"
HEISHAMON_INTEGRATIONS = ("aquarea", "heishamon")


def _entity_selector(key: str):
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=_source_domain(key)))


def setting_selector(key: str):
    """The form field of a setting, from its definition in settings.yaml."""
    if key in NUM_BY_KEY:
        n = NUM_BY_KEY[key]
        cfg = {"min": n.min, "max": n.max, "step": n.step, "mode": selector.NumberSelectorMode.BOX}
        if n.unit:
            cfg["unit_of_measurement"] = n.unit
        return selector.NumberSelector(selector.NumberSelectorConfig(**cfg))
    if key in SELECTS:
        return selector.SelectSelector(selector.SelectSelectorConfig(
            options=list(SELECTS[key][1]), mode=selector.SelectSelectorMode.DROPDOWN))
    if key in SWITCHES:
        return selector.BooleanSelector()
    raise KeyError(key)


def _setting_fields(keys, values: dict) -> dict:
    return {vol.Required(k, default=values[k]): setting_selector(k) for k in keys}


def _suggest(value) -> dict:
    return {"description": {"suggested_value": value}} if value not in (None, "") else {}


def _take_settings(keys, user_input: dict, settings: dict) -> None:
    for k in keys:
        v = coerce(k, user_input.get(k))
        if v is not None:
            settings[k] = v


def _summary(notes: dict[str, str]) -> str:
    lines = [f"- {k}: {notes[k]}" for k in ORDER if k in notes]
    if "s0_meters" in notes:
        lines.append(f"- {notes['s0_meters']}")
    return "\n".join(lines)


def missing_sources(hass, options: dict) -> list[str]:
    """Required sources not found; the price sensor only for a dynamic tariff."""
    merged, _ = resolve(hass, options)
    return tariff.missing_sources(REQUIRED_SOURCES, merged, entry_settings(options))


def _heat_source_selector():
    """*Other heat sources* (models/other_heat.py): heat not on the water loop that HeishaOpt does not steer, observed only."""
    return selector.ObjectSelector(selector.ObjectSelectorConfig(
        multiple=True, label_field="name",
        fields={"name": {"label": "Name", "required": True, "selector": {"text": {}}},
                "on_entity": {"label": "On when (switch, binary sensor, climate heating, or a power / temperature sensor "
                                       "above the threshold)", "required": True,
                              "selector": {"entity": {"domain": ["switch", "binary_sensor", "input_boolean", "climate",
                                                                 "sensor"]}}},
                "kind": {"label": "Kind", "required": True,
                         "selector": {"select": {"options": [
                             {"value": "electric", "label": "Electric heater (COP 1)"},
                             {"value": "airco", "label": "Airco / split unit (COP from the outdoor temperature)"},
                             {"value": "fuel", "label": "Stove, fireplace, other fuel (output learned)"}],
                             "mode": "dropdown"}}},
                "power_entity": {"label": "Its electricity (optional; electric heater or airco: then its heat is "
                                          "measured, else learned)", "required": False,
                                 "selector": {"entity": {"domain": "sensor", "device_class": "power"}}},
                "threshold": {"label": "Threshold for a sensor as 'on when' (W or °C; empty: 50 W / 40 °C)",
                              "required": False, "selector": {"number": {"min": -50, "max": 100000, "step": 1,
                                                                         "mode": "box"}}}}))




def model_text(hass, options: dict) -> str:
    """The Model paragraph of the first screen: what HeishaMon reports and whether HeishaOpt supports it."""
    from .models import model_support
    merged, _ = resolve(hass, options)
    eid = merged.get(SRC_MODEL)
    st = hass.states.get(eid) if eid else None
    raw = st.state if st is not None and st.state not in ("unknown", "unavailable", "") else None
    choice = entry_settings(options).get("hp_model", "auto")
    return model_support.summary(model_support.describe(raw, choice))


def default_device(hass) -> str | None:
    try:
        devs = heishamon_devices(entities_from_hass(hass))
    except Exception:  # noqa: BLE001 - no registry: no suggestion
        return None
    return devs[0] if devs else None


class SetupSteps:
    """The setup questions, shared by the first setup and Reconfigure. self._opts: the options being built."""

    _opts: dict
    _queue: list[str]
    _reconf = None

    def _settings(self) -> dict:
        return entry_settings(self._opts)

    def _put_settings(self, s: dict) -> None:
        self._opts[OPT_SETTINGS] = s

    def _set_source(self, key: str, value) -> None:
        if value:
            self._opts[key] = value
        else:
            self._opts.pop(key, None)

    async def async_step_main(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._set_source(OPT_DEVICE, user_input.get(OPT_DEVICE))
            self._set_source(SRC_ROOM, user_input.get(SRC_ROOM))
            s = self._settings()
            _take_settings(MAIN_SETTINGS, user_input, s)
            self._put_settings(s)
            kind = user_input.get("tariff") if user_input.get("tariff") in tariff.KINDS else tariff.DYNAMIC
            s["tariff"] = kind
            self._put_settings(s)
            if not user_input.get(SRC_ROOM) and not resolve(self.hass, self._opts)[0].get(SRC_ROOM):
                errors[SRC_ROOM] = "room_needed"
            else:
                self._advanced = bool(user_input.get(ADVANCED))
                self._queue = [f"tariff_{kind}"]          # then the price parts / sources / hybrid (_after_tariff)
                return await self._next()
        s = self._settings()
        dev = self._opts.get(OPT_DEVICE) or default_device(self.hass)
        found, _ = resolve(self.hass, self._opts)
        fields: dict = {}
        fields[vol.Optional(OPT_DEVICE, **_suggest(dev))] = selector.DeviceSelector(selector.DeviceSelectorConfig(
            filter=[{"integration": i} for i in HEISHAMON_INTEGRATIONS]))
        fields[vol.Required("hp_model", default=s["hp_model"])] = setting_selector("hp_model")
        fields[vol.Optional(SRC_ROOM, **_suggest(self._opts.get(SRC_ROOM) or found.get(SRC_ROOM)))] = _entity_selector(SRC_ROOM)
        fields[vol.Required("tariff", default=tariff_kind(self._opts))] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=list(tariff.KINDS), mode=selector.SelectSelectorMode.LIST,
                                          translation_key="tariff"))
        fields[vol.Optional(ADVANCED, default=False)] = selector.BooleanSelector()
        return self.async_show_form(step_id="main", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders={"model": model_text(self.hass, self._opts)})

    def _after_tariff(self, price_parts: bool) -> list[str]:
        more = (["sources", "hybrid", "other_heat"] if getattr(self, "_advanced", False)
                else ["sources"] if missing_sources(self.hass, self._opts) else [])   # a required one not found
        return (["prices"] if price_parts else []) + more

    async def async_step_tariff_dynamic(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Dynamic tariff: the price sensor (found automatically), whether it includes tax, the price forecast."""
        s = self._settings()
        if user_input is not None:
            self._set_source(SRC_PRICE, user_input.get(SRC_PRICE))
            _take_settings(DYNAMIC_SETTINGS, user_input, s)
            self._put_settings(s)
            self._queue = self._after_tariff(not s["price_incl"]) + self._queue
            return await self._next()
        found, _ = resolve(self.hass, self._opts)
        fields = {vol.Optional(SRC_PRICE, **_suggest(self._opts.get(SRC_PRICE) or found.get(SRC_PRICE))):
                  _entity_selector(SRC_PRICE)}
        fields.update(_setting_fields(DYNAMIC_SETTINGS, s))
        return self.async_show_form(step_id="tariff_dynamic", data_schema=vol.Schema(fields))

    async def _tariff_step(self, kind: str, user_input) -> ConfigFlowResult:
        s = self._settings()
        if user_input is not None:
            _take_settings(TARIFF_FIELDS[kind], user_input, s)
            self._put_settings(s)
            self._queue = self._after_tariff(not s["price_incl"]) + self._queue
            return await self._next()
        fields = {vol.Required(k, default=s[k]): _tariff_selector(k) for k in TARIFF_FIELDS[kind]}
        return self.async_show_form(step_id=f"tariff_{kind}", data_schema=vol.Schema(fields))

    async def async_step_tariff_fixed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Fixed tariff: one price per kWh; no price sensor needed."""
        return await self._tariff_step("fixed", user_input)

    async def async_step_tariff_two_rate(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Two-rate time of use: peak and off-peak price, one or two off-peak windows, weekends and holidays."""
        return await self._tariff_step("two_rate", user_input)

    async def async_step_prices(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        s = self._settings()
        if user_input is not None:
            _take_settings(PRICE_SETTINGS, user_input, s)
            self._put_settings(s)
            return await self._next()
        return self.async_show_form(step_id="prices", data_schema=vol.Schema(_setting_fields(PRICE_SETTINGS, s)))

    async def async_step_sources(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"missing": ""}
        if user_input is not None:
            for k in SOURCE_KEYS:
                if k not in (SRC_ROOM, SRC_PRICE) or k in user_input:
                    self._set_source(k, user_input.get(k))
            s = self._settings()
            _take_settings(SOURCES_SETTINGS, user_input, s)
            self._put_settings(s)
            self._set_source(OPT_HOST, (user_input.get(OPT_HOST) or "").strip() or None)   # HeishaMon's address
            missing = missing_sources(self.hass, self._opts)
            if not missing:
                return await self._next()
            errors["base"] = "missing"
            placeholders["missing"] = ", ".join(missing)
        found, notes = resolve(self.hass, {})
        placeholders["found"] = _summary(notes)
        fields: dict = {}
        for k in SOURCE_KEYS:
            fields[vol.Optional(k, **_suggest(self._opts.get(k) or found.get(k)))] = _entity_selector(k)
        fields.update(_setting_fields(SOURCES_SETTINGS, self._settings()))
        # HeishaMon's address (empty: the HeishaMon device's URL): HeishaMon setup and the defrost-guard check
        fields[vol.Optional(OPT_HOST, **_suggest(self._opts.get(OPT_HOST)))] = selector.TextSelector()
        return self.async_show_form(step_id="sources", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders=placeholders)

    async def async_step_hybrid(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        s = self._settings()
        if user_input is not None:
            _take_settings(HYBRID_SETTINGS, user_input, s)
            self._put_settings(s)
            return await self._next()
        fields = _setting_fields(HYBRID_SETTINGS, s)
        fields[vol.Optional("boiler_active", **_suggest(self._opts.get("boiler_active")))] = _entity_selector("boiler_active")
        return self.async_show_form(step_id="hybrid", data_schema=vol.Schema(fields))

    async def async_step_other_heat(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Other heat sources (models/other_heat.py): stoves, aircos, heaters not on the water loop; observed, never steered
        (they describe the installation: setup, settings placement)."""
        if user_input is not None:
            self._opts[OPT_HEAT_SOURCES] = _clean_heat_sources(user_input.get(OPT_HEAT_SOURCES))
            return await self._next()
        return self.async_show_form(step_id="other_heat", data_schema=vol.Schema(
            {vol.Optional(OPT_HEAT_SOURCES, default=list(self._opts.get(OPT_HEAT_SOURCES) or [])): _heat_source_selector()}))

    async def _next(self) -> ConfigFlowResult:
        if self._queue:
            step = self._queue.pop(0)
            return await getattr(self, f"async_step_{step}")()
        return await self._finish()

    async def _finish(self) -> ConfigFlowResult:
        raise NotImplementedError


class WpoConfigFlow(SetupSteps, ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        self._opts, self._queue, self._reconf = {OPT_SETTINGS: entry_settings({})}, [], None
        return await self.async_step_main()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The same questions for an existing install (Settings → Devices & services → HeishaOpt → Reconfigure)."""
        entry = self.hass.config_entries.async_get_entry(self.context.get("entry_id"))
        if entry is None:
            return self.async_abort(reason="not_found")
        self._reconf, self._queue = entry, []
        self._opts = dict(entry.options or {})
        self._opts[OPT_SETTINGS] = entry_settings(entry.options)
        return await self.async_step_main()

    async def _finish(self) -> ConfigFlowResult:
        if self._reconf is not None:
            # the options change: the update listener reloads the integration (entities and their ids stay)
            self.hass.config_entries.async_update_entry(self._reconf, options=dict(self._opts))
            return self.async_abort(reason="reconfigure_successful")
        return self.async_create_entry(title=NAME, data={}, options=dict(self._opts))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return WpoOptionsFlow()


class WpoOptionsFlow(OptionsFlow):
    """Configure: hide the panel in the sidebar (reachable while the panel is hidden; the panel has the same switch)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        opts = dict(self.config_entry.options or {})
        if user_input is not None:
            opts[OPT_HIDE_PANEL] = bool(user_input.get(OPT_HIDE_PANEL))
            return self.async_create_entry(data=opts)
        return self.async_show_form(step_id="init", data_schema=vol.Schema(
            {vol.Required(OPT_HIDE_PANEL, default=bool(opts.get(OPT_HIDE_PANEL))): selector.BooleanSelector()}))
