"""Setup, Reconfigure and Configure (step 8, docs/settings-placement.md).

Setup (also Reconfigure, for an existing install: the same questions with its values; entity ids and data are kept):
  1. main: the HeishaMon device, confirm the Model it reports (with its support level), the room sensor, the price
     sensor and whether that price includes tax; a box for more (Advanced);
  2. prices: markup, energy tax and VAT (only when the price excludes them);
  3. sources (Advanced, or when a required source was not found): every source, empty = automatic, and the price forecast;
  4. hybrid (Advanced): a second heat source.
Everything else is found automatically (discovery.py).

Configure (the options flow, expert): the expert settings in groups, a manual override of the learned values, the
HeishaMon setup (Installer settings, rule executions; hmweb.py) and hiding the panel.

The values live in the config entry: the sources at the top level of entry.options (as before), the settings in
entry.options["settings"] (settings_migrate.py), the HeishaMon device in entry.options["heishamon_device"]."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (DOMAIN, LEARNED_KEYS, NAME, NUM_BY_KEY, OPT_DEVICE, OPT_SETTINGS, OPTIONAL_SOURCES, REQUIRED_SOURCES,
                    SELECTS, SRC_MODEL, SRC_PRICE, SRC_ROOM, SRC_WEATHER, SWITCHES)
from .discovery import entities_from_hass, heishamon_devices, resolve
from .heishamon_rules import OPT_HOST
from .panel import OPT_HIDE_PANEL
from .settings_migrate import coerce, entry_settings
from .otherheat import KINDS, OPT_KEY as OPT_HEAT_SOURCES
from .powersched import OPT_KEY as OPT_SCHEDULES, parse_links

ORDER = ["room", "price", "weather", "outdoor", "wind", "irradiance", "humidity", "heat_power", "elec_power", "dhw_power",
         "outlet", "inlet", "pump_flow", "compressor_freq", "model", "defrost", "three_way_valve", "heater_hours",
         "outdoor_pipe", "outdoor_hp", "alt_sensor", "water_target_set", "pump_duty_set", "pump_speed",
         "heatpump_switch", "dhw_installed", "room_heater_set", "heater_on", "heater_capacity", "heater_outdoor_set",
         "high_pressure", "boiler_active", "hex_outlet", "discharge_temp", "inside_pipe", "eva_outlet", "ipm_temp",
         "fan_speed", "error"]
SOURCE_KEYS = [k for k in ORDER if k in REQUIRED_SOURCES + OPTIONAL_SOURCES]

# the setup's settings per step (settings_placement: "setup")
MAIN_SETTINGS = ("hp_model",)
DYNAMIC_SETTINGS = ("price_incl", "price_forecast")   # tariff "dynamic": with the price sensor
PRICE_SETTINGS = ("markup", "energy_tax", "vat")
SOURCES_SETTINGS = ()

# The tariff (user requirement 10 Dec 2026): dynamic (a price sensor with today's prices), fixed (one price per kWh) or
# two-rate time-of-use (peak and off-peak price, off-peak hours, weekends off-peak). The price sensor is needed only
# for dynamic.
# TODO(fixed-tariff): the backend (branch fixed-tariff) defines the setting keys and reads them; until it lands on dev
# the answers are kept as they are in entry.options["tariff"] (keys below) and the planner still uses the price
# sensor. When it lands: map these keys to its settings (settings.yaml place "setup") and drop OPT_TARIFF. Existing
# installs (no "tariff") are "dynamic".
OPT_TARIFF = "tariff"
TARIFF_KINDS = ["dynamic", "fixed", "two_rate"]
TARIFF_FIELDS = {"fixed": ("price_kwh",),
                 "two_rate": ("peak_price_kwh", "offpeak_price_kwh", "offpeak_start", "offpeak_end", "weekend_offpeak")}
TARIFF_DEFAULTS = {"price_kwh": 0.30, "peak_price_kwh": 0.32, "offpeak_price_kwh": 0.26, "offpeak_start": "23:00",
                   "offpeak_end": "07:00", "weekend_offpeak": True}


def tariff_of(options) -> dict:
    t = dict((options or {}).get(OPT_TARIFF) or {})
    t.setdefault("kind", "dynamic")
    return t


def _tariff_selector(key: str):
    if key in ("offpeak_start", "offpeak_end"):
        return selector.TimeSelector()
    if key == "weekend_offpeak":
        return selector.BooleanSelector()
    return selector.NumberSelector(selector.NumberSelectorConfig(min=0, max=5, step=0.0001, unit_of_measurement="€/kWh",
                                                                 mode=selector.NumberSelectorMode.BOX))
HYBRID_SETTINGS = ("hybrid", "hybrid_source", "hybrid_modulating", "hybrid_parallel", "hybrid_boiler_min_kw",
                   "hybrid_boiler_max_kw", "hybrid_boiler_flow_max", "hybrid_gas_kwh_m3", "hybrid_boiler_eff",
                   "hybrid_cop_7", "hybrid_cop_m7", "hybrid_min_on", "hybrid_min_off")
# Configure → Expert settings, in groups (settings_placement: "options")
OPTION_GROUPS = {
    "water": ("flow_min", "flow_max", "target_low", "fallback_target"),
    "controller": ("min_on", "min_off"),
    "pump": ("pump_min_flow", "pump_dt_k"),
    "backup_heater": ("heater_kw",),
    "alt_sensor": ("use_alt", "control_alt", "alt_offset_k", "alt_slope"),
    "fitting": ("fit_days", "fit_auto_apply", "correct_water_temps"),
}
ADVANCED = "advanced"
HEISHAMON_INTEGRATIONS = ("aquarea", "heishamon")


def _source_domain(key: str):
    if key == SRC_WEATHER:
        return "weather"
    return {"defrost": ["switch", "sensor", "binary_sensor"], "heatpump_switch": ["switch"],
            "dhw_installed": ["binary_sensor", "sensor"], "heater_on": ["binary_sensor", "sensor"],
            "room_heater_set": ["select", "input_select"], "alt_sensor": ["switch", "binary_sensor", "input_boolean"],
            "water_target_set": ["number", "input_number"], "pump_duty_set": ["number", "input_number"],
            "heater_outdoor_set": ["number", "input_number"]}.get(key, "sensor")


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


def _schedule_selector():
    """*Power limit schedules*: a list of {schedule helper, kW} (an object selector with fields, HA 2025.6+)."""
    return selector.ObjectSelector(selector.ObjectSelectorConfig(
        multiple=True, label_field="entity_id",
        fields={"entity_id": {"label": "Schedule helper", "required": True,
                              "selector": {"entity": {"domain": "schedule"}}},
                "kw": {"label": "Power limit while it is on (kW)", "required": True,
                       "selector": {"number": {"min": 0.1, "max": 20, "step": 0.1, "unit_of_measurement": "kW",
                                               "mode": "box"}}}}))


def _summary(notes: dict[str, str]) -> str:
    lines = [f"- {k}: {notes[k]}" for k in ORDER if k in notes]
    if "s0_meters" in notes:
        lines.append(f"- {notes['s0_meters']}")
    return "\n".join(lines)


def missing_sources(hass, options: dict) -> list[str]:
    """Required sources not found; the price sensor only for a dynamic tariff."""
    merged, _ = resolve(hass, options)
    dynamic = tariff_of(options)["kind"] == "dynamic"
    return [k for k in REQUIRED_SOURCES if not merged.get(k) and (dynamic or k != SRC_PRICE)]


def _heat_source_selector():
    """*Other heat sources* (otherheat.py): heat not on the water loop that HeishaOpt does not steer, observed only."""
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


def _clean_heat_sources(raw) -> list[dict]:
    """The list as stored: entries with a name and an on-entity, a known kind."""
    out = []
    for e in raw or ():
        if isinstance(e, dict) and e.get("on_entity"):
            out.append({"name": str(e.get("name") or e["on_entity"]), "on_entity": e["on_entity"],
                        "kind": e.get("kind") if e.get("kind") in KINDS else "fuel",
                        "power_entity": e.get("power_entity") or None, "threshold": e.get("threshold")})
    return out




def model_text(hass, options: dict) -> str:
    """The Model paragraph of the first screen: what HeishaMon reports and its support level."""
    from . import model_support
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
            kind = user_input.get("tariff_kind") if user_input.get("tariff_kind") in TARIFF_KINDS else "dynamic"
            self._opts[OPT_TARIFF] = {**tariff_of(self._opts), "kind": kind}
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
        fields[vol.Required("tariff_kind", default=tariff_of(self._opts)["kind"])] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=TARIFF_KINDS, mode=selector.SelectSelectorMode.LIST,
                                          translation_key="tariff_kind"))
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
        t = tariff_of(self._opts)
        if user_input is not None:
            for k in TARIFF_FIELDS[kind]:
                if k in user_input:
                    t[k] = user_input[k]
            self._opts[OPT_TARIFF] = t
            self._queue = self._after_tariff(False) + self._queue
            return await self._next()
        fields = {vol.Required(k, default=t.get(k, TARIFF_DEFAULTS[k])): _tariff_selector(k) for k in TARIFF_FIELDS[kind]}
        return self.async_show_form(step_id=f"tariff_{kind}", data_schema=vol.Schema(fields))

    async def async_step_tariff_fixed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Fixed tariff: one all-in price per kWh (tax included); no price sensor needed."""
        return await self._tariff_step("fixed", user_input)

    async def async_step_tariff_two_rate(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Two-rate time-of-use: peak and off-peak all-in prices, the off-peak hours, weekends off-peak or not."""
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
        """Other heat sources (otherheat.py): stoves, aircos, heaters not on the water loop; observed, never steered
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
    """Configure: the expert settings, the learned values, the HeishaMon setup and the panel."""

    def _entry_options(self) -> dict:
        return dict(self.config_entry.options or {})

    def _coord(self):
        return getattr(self.config_entry, "runtime_data", None)

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["settings", "schedules", "learned", "heishamon", "rules",
                                                                       "panel"])

    async def async_step_schedules(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Power limit schedules (powersched.py): HA schedule helpers, each with a kW limit while it is on."""
        opts = self._entry_options()
        if user_input is not None:
            opts[OPT_SCHEDULES] = parse_links(user_input.get(OPT_SCHEDULES) or [])
            return self.async_create_entry(data=opts)
        return self.async_show_form(step_id="schedules", data_schema=vol.Schema(
            {vol.Optional(OPT_SCHEDULES, default=list(opts.get(OPT_SCHEDULES) or [])): _schedule_selector()}))

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        from homeassistant.data_entry_flow import section
        opts = self._entry_options()
        s = entry_settings(opts)
        errors, placeholders = {}, {"reason": ""}
        if user_input is not None:
            was_alt = bool(s.get("use_alt"))
            for group, keys in OPTION_GROUPS.items():
                _take_settings(keys, user_input.get(group) or {}, s)
            refused = await self._alt_gate(s) if s.get("use_alt") and not was_alt else None
            if refused:
                s["use_alt"] = False                     # the form again, the boost off, the reason shown
                errors["base"] = "use_alt_refused"
                placeholders["reason"] = refused
            else:
                opts[OPT_SETTINGS] = s
                return self.async_create_entry(data=opts)
        fields = {vol.Required(group): section(vol.Schema(_setting_fields(keys, s)), {"collapsed": group != "water"})
                  for group, keys in OPTION_GROUPS.items()}
        return self.async_show_form(step_id="settings", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders=placeholders)

    async def _alt_gate(self, s: dict) -> str | None:
        """The alternative-sensor boost only with HeishaOpt's defrost guard in HeishaMon's rules (defrost_guard.py):
        checked (read-only GET /rules) with the offset and slope just entered; None: allowed."""
        coord = self._coord()
        if coord is None or not hasattr(coord, "async_use_alt_gate"):
            return "HeishaOpt is not running, so HeishaMon's defrost guard cannot be checked; try again once it runs."
        for k in ("alt_offset_k", "alt_slope"):           # the rules carry them: check against the new values
            if k in s:
                coord.settings[k] = s[k]
        return await coord.async_use_alt_gate()

    async def async_step_learned(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A manual override of the learned model values: stored at once (no reload); the next fit (with Apply fit
        automatically on) replaces them again."""
        coord = self._coord()
        if coord is None:
            return self.async_abort(reason="not_loaded")
        if user_input is not None:
            await coord.async_set_learned({k: v for k, v in user_input.items() if k in LEARNED_KEYS})
            return self.async_create_entry(data=self._entry_options())       # options unchanged: no reload
        fields = {vol.Optional(k, **_suggest(coord.settings.get(k))): setting_selector(k) for k in LEARNED_KEYS}
        return self.async_show_form(step_id="learned", data_schema=vol.Schema(fields))

    async def async_step_panel(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        opts = self._entry_options()
        if user_input is not None:
            opts[OPT_HIDE_PANEL] = bool(user_input.get(OPT_HIDE_PANEL))
            return self.async_create_entry(data=opts)
        return self.async_show_form(step_id="panel", data_schema=vol.Schema(
            {vol.Required(OPT_HIDE_PANEL, default=bool(opts.get(OPT_HIDE_PANEL))): selector.BooleanSelector()}))

    async def async_step_heishamon(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        from .hmweb import options_step
        return await options_step(self, user_input)

    # HeishaOpt's rules for HeishaMon (rules_delivery.py): to copy, and an opt-in install with a confirmation
    async def async_step_rules(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        from .rules_delivery import options_rules
        return await options_rules(self, user_input)

    async def async_step_rules_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        from .rules_delivery import options_rules_confirm
        return await options_rules_confirm(self, user_input)

    async def async_step_rules_overwrite(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Other rules on HeishaMon: back them up, then overwrite (after a confirmation)."""
        from .rules_delivery import options_rules_confirm
        return await options_rules_confirm(self, user_input, overwrite=True)

    async def async_step_rules_keep(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_abort(reason="rules_untouched")
