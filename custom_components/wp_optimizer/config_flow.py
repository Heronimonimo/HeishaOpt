"""Setup and Reconfigure (step 8, docs/settings-placement.md).

Setup (also Reconfigure, for an existing install: the same questions with its values; entity ids and data are kept):
  1. main: the HeishaMon device, confirm the Model it reports (supported or not), the room sensor, the tariff kind; a
     box for more (Advanced); a Model that is not Steerable (or none reported) gets a warning first (model_check:
     continue anyway, or back); then the tariff: dynamic (price sensor, tax included?, price forecast), fixed (one
     price) or two-rate (two prices, off-peak hours, weekends, holidays);
  2. prices: markup, energy tax and VAT (only when the price excludes them);
  3. sources (Advanced, or when a required source was not found): every source, empty = automatic, and the price
     forecast;
  4. hybrid (its box *I have a second heat source* on the first screen): the second heat source;
  5. heat_meter (its box *I have a heat meter* on the first screen): the meter's flow, outlet and inlet (and heat);
     unticked, nothing about a meter is asked and HeishaMon's readings are used (history/heat_meter.py);
  6. other_heat (Advanced): other heat sources.
Everything else is found automatically (ha/discovery.py). A new install ends with a notification: shadow mode, the
panel, the first plan and the first fit, a link to the First days page.

Every other setting (the advanced settings, the learned values, the Power limit schedules) and the HeishaMon actions
(the HeishaMon setup, HeishaOpt's rules) are on the panel's Settings tab (ha/panel_settings.py).

The values live in the config entry: the sources at the top level of entry.options (as before), the settings in
entry.options["settings"] (ha/settings_migrate.py), the HeishaMon device in entry.options["heishamon_device"]."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import selector

from .const import (DOMAIN, ENTRY_VERSION, NAME, NUM_BY_KEY, OPT_DEVICE, OPT_FIRST, OPT_SETTINGS,
                    REQUIRED_SOURCES, SELECTS, SRC_MODEL, SRC_PRICE, SRC_ROOM, SWITCHES)
from .plan import price_forecast, tariff
from .const import ORDER, SOURCE_KEYS, source_domain as _source_domain
from .ha import panaproxy
from .ha.discovery import automatic, entities_from_hass, heat_pump_devices, resolve
from .heatpump.heishamon_rules import OPT_HOST
from .history import heat_meter
from .history.recorder import room_average
from .ha.settings_migrate import coerce, default, entry_settings
from .models import model_support
from .ha import currency as CUR
from .heatpump.model_bytes import effective_raw
from .models.other_heat import OPT_KEY as OPT_HEAT_SOURCES, clean_sources as _clean_heat_sources


# the setup's settings per step (settings_placement: "setup")
MAIN_SETTINGS = ("hp_model",)
COMFORT_FIRST = ("target_temp", "comfort_style")       # asked at the first setup
COMFORT_STYLES = ("comfort", "balanced", "flexible")   # without "own": that is for the panel
DYNAMIC_SETTINGS = ("price_incl", "price_forecast", "price_zone")   # tariff "dynamic": with the price sensor
PRICE_SETTINGS = ("markup", "energy_tax", "vat")
MARKET_SETTINGS = ("price_source", "price_hourly")     # ... or with EpexPredictor's prices
OWN_SENSOR = "own_price_sensor"     # tariff "dynamic": a price sensor instead of EpexPredictor's prices
SOURCES_SETTINGS = ()

# The tariff (plan/tariff.py): dynamic (a price sensor with today's prices), fixed (one price per kWh) or two-rate time
# of use (peak and off-peak price by the local clock, weekends / holidays). Its settings (settings.yaml place "setup")
# live in entry.options["settings"] like every setup setting; the price sensor is needed only for dynamic. Installs from
# before the tariff are dynamic. The prices are on the basis of *Price already includes tax and VAT*.
TARIFF_FIELDS = {"fixed": ("tariff_price", "price_incl"),
                 "two_rate": (*tariff.KEYS[1:], "price_incl")}


def tariff_kind(options) -> str:
    return tariff.kind(entry_settings(options))


def _tariff_selector(key: str, currency: str | None = None):
    if key in tariff.TIME_KEYS:
        return selector.TimeSelector()
    if key in tariff.SWITCH_KEYS:
        return selector.BooleanSelector()
    return setting_selector(key, currency)


HYBRID_SETTINGS = ("hybrid", "hybrid_source", "hybrid_modulating", "hybrid_parallel", "hybrid_boiler_min_kw",
                   "hybrid_boiler_max_kw", "hybrid_boiler_flow_max", "hybrid_gas_kwh_m3", "hybrid_boiler_eff",
                   "hybrid_cop_7", "hybrid_cop_m7", "hybrid_min_on", "hybrid_min_off")
HYBRID_STEP = HYBRID_SETTINGS[1:]   # the hybrid step: its box ("hybrid") is on the first screen
ADVANCED = "advanced"
HEISHAMON_INTEGRATIONS = ("aquarea", "heishamon")


def _entity_selector(key: str):
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=_source_domain(key)))


TRANSLATED_SELECTS = ("price_zone",)       # their options have names in the translations ("selector")


def currency_sign(hass) -> str:
    """Home Assistant's currency (Settings → System → General) as shown in the price units; € when not set."""
    return CUR.sign(hass)


def setting_selector(key: str, currency: str | None = None):
    """The form field of a setting, from its definition in settings.yaml; a price's € shown as `currency`."""
    if key in NUM_BY_KEY:
        n = NUM_BY_KEY[key]
        # Home Assistant's form field takes a step of at least 0.001 (else the form fails with a bare 400: #14); a
        # finer one (the tax and price parts, 0.0001 €/kWh) becomes "any", which takes every decimal
        step = n.step if n.step >= 1e-3 else "any"
        cfg = {"min": n.min, "max": n.max, "step": step, "mode": selector.NumberSelectorMode.BOX}
        if n.unit:
            cfg["unit_of_measurement"] = n.unit.replace("€", currency) if currency else n.unit
        return selector.NumberSelector(selector.NumberSelectorConfig(**cfg))
    if key in SELECTS:
        return selector.SelectSelector(selector.SelectSelectorConfig(
            options=list(SELECTS[key][1]), mode=selector.SelectSelectorMode.DROPDOWN,
            **({"translation_key": key} if key in TRANSLATED_SELECTS else {})))
    if key in SWITCHES:
        return selector.BooleanSelector()
    raise KeyError(key)


def _setting_fields(keys, values: dict, currency: str | None = None) -> dict:
    return {vol.Required(k, default=values[k]): setting_selector(k, currency) for k in keys}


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
    """*Other heat sources* (models/other_heat.py): heat not on the water loop that HeishaOpt does not steer, observed
    only."""
    return selector.ObjectSelector(selector.ObjectSelectorConfig(
        multiple=True, label_field="name",
        fields={"name": {"label": "Name", "required": True, "selector": {"text": {}}},
                "on_entity": {"label": "On when (best for a stove: a temperature sensor on it; "
                                       "else a switch, binary sensor, climate heating, or a power sensor)",
                              "required": True,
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
                "own_room": {"label": "Heats only its own room (a stove with the doors shut): while it is on, the heat "
                                      "pump keeps heating the rest of the house as without it", "required": False,
                             "selector": {"boolean": {}}}}))




def model_info(hass, options: dict) -> dict:
    """The Model HeishaMon reports (or the one chosen) and whether HeishaOpt supports it (model_support.describe)."""
    merged, _ = resolve(hass, options)
    eid = merged.get(SRC_MODEL)
    st = hass.states.get(eid) if eid else None
    # while HeishaMon's integration does not know the Model: the bytes a running HeishaOpt saw on MQTT (Reconfigure)
    coord = next((getattr(e, "runtime_data", None) for e in hass.config_entries.async_entries(DOMAIN)
                  if getattr(e, "runtime_data", None) is not None), None)
    raw = effective_raw(st.state if st is not None else None,
                        getattr(getattr(coord, "model_bytes", None), "signature", None))
    choice = entry_settings(options).get("hp_model", "auto")
    return model_support.describe(raw, choice)


def model_text(hass, options: dict) -> str:
    """The Model paragraph of the first screen: what HeishaMon reports and whether HeishaOpt supports it."""
    return model_support.summary(model_info(hass, options))


def model_warning(info: dict) -> str:
    """The warning of the model_check step for a Model that is not Steerable (model_support.level)."""
    lvl = model_support.level(info)
    name = f"WH-{info['model']}" if info.get("model") else (f"'{info['raw']}'" if info.get("raw") else "this heat pump")
    links = f"[Supported Models]({model_support.DOCS}) · [How to help]({model_support.FREQUENCY_HELP})"
    if lvl == "supported":
        return (f"**{name} runs in shadow mode only.** HeishaOpt plans for it and shows what it would send, but it "
                f"does not steer it (mode on is not offered) until its minimum and maximum compressor frequency are "
                "verified. "
                "After some cold days the panel's *Share heat pump data* helps verify them. " + links)
    if lvl == "unknown":
        return ("**HeishaMon reports no Model yet.** Is the HeishaMon integration set up and the heat pump connected? "
                "Without a known Model HeishaOpt makes no plan and does not steer. Go back and pick your Model, or "
                "continue: HeishaOpt picks it up as soon as HeishaMon reports it. " + links)
    return (f"**{name} is not supported yet.** HeishaOpt has no fitted model for it, so it makes **no plan** "
            "and **never steers** it; most of the panel stays empty. You can still continue, for example to share your "
            "unit's frequency data from the panel (*Contribute* → *Share heat pump data*) once your history holds "
            "enough running hours: that is how a Model gets supported. " + links)


def welcome_text(level: str) -> str:
    """The notification at the end of a new setup."""
    plan = ("The first plan comes within a few minutes."
            if level in ("steerable", "supported") else
            "Your Model is not supported (yet), so there is no plan; the panel's *Contribute* tab can share its "
            "frequency data.")
    return ("HeishaOpt is set up and runs in **shadow** mode: it plans and shows what it would do, and **sends nothing "
            "to the heat pump**.\n\n"
            f"- Open **HeishaOpt** in the sidebar. {plan}\n"
            "- The House model is fitted on your own history every night; until "
            "the first fit is applied the plan uses default house values, so the first plans are rough.\n"
            "- Leave it in shadow for a few days and check the plans before you switch the Mode to **on**; right after "
            "that, install HeishaOpt's HeishaMon fallback rules (panel → Settings → Advanced → HeishaMon).\n\n"
            f"[First days, going live and going back]({model_support.FIRST_DAYS})")


def device_integrations(hass) -> tuple[str, ...]:
    """The integrations whose devices the first screen offers: HeishaMon's; ESPHome only with a PanaProxy in it."""
    try:
        pana = panaproxy.device_ids(entities_from_hass(hass))
    except Exception:  # noqa: BLE001 - no registry
        pana = []
    return HEISHAMON_INTEGRATIONS + ((panaproxy.PLATFORM,) if pana else ())


def default_device(hass) -> str | None:
    try:
        devs = heat_pump_devices(entities_from_hass(hass))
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
            s["hybrid"] = bool(user_input.get("hybrid"))   # the hybrid step only with the box ticked
            self._put_settings(s)
            self._opts[heat_meter.OPT_HEAT_METER] = bool(user_input.get(heat_meter.OPT_HEAT_METER))
            if not self._opts[heat_meter.OPT_HEAT_METER]:      # unticked: nothing about a meter kept
                for k in heat_meter.METER_SOURCES:
                    self._opts.pop(k, None)
            if not user_input.get(SRC_ROOM) and not resolve(self.hass, self._opts)[0].get(SRC_ROOM):
                errors[SRC_ROOM] = "room_needed"
            else:
                self._advanced = bool(user_input.get(ADVANCED))
                self._queue = [f"tariff_{kind}"]          # then the price parts / sources / hybrid (_after_tariff)
                if self._reconf is None:
                    self._queue.insert(0, "comfort")
                if model_support.level(model_info(self.hass, self._opts)) != "steerable":
                    self._queue.insert(0, "model_check")  # a clear warning first: continue anyway, or back
                return await self._next()
        s = self._settings()
        dev = self._opts.get(OPT_DEVICE) or default_device(self.hass)
        found, _ = resolve(self.hass, self._opts)
        fields: dict = {}
        fields[vol.Optional(OPT_DEVICE, **_suggest(dev))] = selector.DeviceSelector(selector.DeviceSelectorConfig(
            filter=[{"integration": i} for i in device_integrations(self.hass)]))
        fields[vol.Required("hp_model", default=s["hp_model"])] = setting_selector("hp_model")
        fields[vol.Optional(SRC_ROOM, **_suggest(self._opts.get(SRC_ROOM)
                                                 or found.get(SRC_ROOM)))] = _entity_selector(SRC_ROOM)
        fields[vol.Required("tariff", default=tariff_kind(self._opts))] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=list(tariff.KINDS), mode=selector.SelectSelectorMode.LIST,
                                          translation_key="tariff"))
        fields[vol.Optional("hybrid", default=bool(s.get("hybrid")))] = selector.BooleanSelector()
        fields[vol.Optional(heat_meter.OPT_HEAT_METER, default=bool(self._opts.get(heat_meter.OPT_HEAT_METER)))] = \
            selector.BooleanSelector()
        fields[vol.Optional(ADVANCED, default=False)] = selector.BooleanSelector()
        return self.async_show_form(step_id="main", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders={"model": model_text(self.hass, self._opts)})

    async def async_step_model_check(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A Model HeishaOpt does not steer (not Steerable, not supported, or none reported): what that means, then
        continue anyway (shadow, or set up to share frequency data) or back to the first screen."""
        return self.async_show_menu(step_id="model_check", menu_options=["model_continue", "main"],
                                    description_placeholders={"warning": model_warning(model_info(self.hass,
                                                                                                  self._opts))})

    async def async_step_model_continue(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._next()

    def _after_tariff(self, price_parts: bool) -> list[str]:
        adv = getattr(self, "_advanced", False)
        return ((["prices"] if price_parts else [])
                + (["sources"] if adv or missing_sources(self.hass, self._opts) else [])   # or a required one not found
                + (["hybrid"] if self._settings().get("hybrid") else [])                 # its own box
                + (["heat_meter"] if self._opts.get(heat_meter.OPT_HEAT_METER) else [])   # its own box
                + (["other_heat"] if adv else []))

    def _where(self) -> tuple[str | None, str]:
        cfg = self.hass.config
        return getattr(cfg, "country", None), str(getattr(cfg, "time_zone", None) or "")

    def _was_dynamic(self) -> bool:
        return self._reconf is not None and tariff_kind(self._reconf.options) == "dynamic"

    async def async_step_tariff_dynamic(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Dynamic tariff where EpexPredictor has prices: only what makes the bill's price of them. A price sensor on
        request; elsewhere always."""
        s, errors, where = self._settings(), {}, self._where()
        if not price_forecast.available(*where):
            return await self.async_step_tariff_sensor(user_input)
        ask_zone = price_forecast.zone_for(price_forecast.AUTO, *where) is None
        if user_input is not None:
            own = bool(user_input.get(OWN_SENSOR))
            _take_settings((*PRICE_SETTINGS, "price_hourly", *(["price_zone"] if ask_zone else [])), user_input, s)
            if own:
                self._put_settings(s)
                self._parts_asked = True                   # on this form: not again after the sensor
                return await self.async_step_tariff_sensor()
            if not ask_zone:
                s["price_zone"] = price_forecast.AUTO
            if price_forecast.zone_for(s["price_zone"], *where) is None:
                errors["price_zone"] = "choose_zone"       # several zones in this country: it must be chosen
            else:
                self._put_settings({**s, "price_source": "market", "price_incl": False})
                self._queue = self._after_tariff(False) + self._queue
                return await self._next()
        else:
            own = self._was_dynamic() and tariff.needs_sensor(s)       # an existing setup keeps its price sensor
        cur = currency_sign(self.hass)
        fields = _setting_fields(["price_zone"] if ask_zone else [], s)
        fields.update(_setting_fields(PRICE_SETTINGS, s, cur))
        fields.update(_setting_fields(["price_hourly"], s))
        fields[vol.Optional(OWN_SENSOR, default=own)] = selector.BooleanSelector()
        return self.async_show_form(step_id="tariff_dynamic", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders={"currency": cur})

    async def async_step_tariff_sensor(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Dynamic tariff from a price sensor (found automatically): whether it includes tax, the price forecast."""
        s, errors, where = self._settings(), {}, self._where()
        s["price_source"] = "sensor"
        if user_input is not None:
            self._set_source(SRC_PRICE, user_input.get(SRC_PRICE))
            _take_settings(DYNAMIC_SETTINGS, user_input, s)
            if s["price_forecast"] and price_forecast.zone_for(s["price_zone"], *where) is None:
                errors["price_zone"] = "price_zone"        # no zone for the country, or several: it must be chosen
        if user_input is not None and not errors:
            self._put_settings(s)
            # the forecast's prices are without tax, so they need the price parts too (plan/replan.py)
            parts = (not s["price_incl"] or bool(s["price_forecast"])) and not getattr(self, "_parts_asked", False)
            self._queue = self._after_tariff(parts) + self._queue
            return await self._next()
        if user_input is None and not self._was_dynamic():
            s["price_forecast"] = price_forecast.available(*where)      # on by default where there is one
        found, _ = resolve(self.hass, self._opts)
        fields = {vol.Optional(SRC_PRICE, **_suggest(self._opts.get(SRC_PRICE) or found.get(SRC_PRICE))):
                  _entity_selector(SRC_PRICE)}
        fields.update(_setting_fields(DYNAMIC_SETTINGS, s))
        return self.async_show_form(step_id="tariff_sensor", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders={"currency": currency_sign(self.hass)})

    async def _tariff_step(self, kind: str, user_input) -> ConfigFlowResult:
        s = self._settings()
        if user_input is not None:
            _take_settings(TARIFF_FIELDS[kind], user_input, s)
            self._put_settings(s)
            self._queue = self._after_tariff(not s["price_incl"]) + self._queue
            return await self._next()
        defaults = dict(s)
        if self._reconf is None or tariff_kind(self._reconf.options) != kind:
            # a contract price is usually all-in (dynamic keeps settings.yaml's off)
            defaults["price_incl"] = True
        cur = currency_sign(self.hass)
        fields = {vol.Required(k, default=defaults[k]): _tariff_selector(k, cur) for k in TARIFF_FIELDS[kind]}
        return self.async_show_form(step_id=f"tariff_{kind}", data_schema=vol.Schema(fields),
                                    description_placeholders={"currency": cur})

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
        cur = currency_sign(self.hass)
        return self.async_show_form(step_id="prices", data_schema=vol.Schema(_setting_fields(PRICE_SETTINGS, s, cur)),
                                    description_placeholders={"currency": cur})

    async def async_step_sources(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"missing": ""}
        if user_input is not None:
            auto = automatic(self.hass, self._opts)
            for k in SOURCE_KEYS:
                v = user_input.get(k)
                if k not in (SRC_ROOM, SRC_PRICE):         # the form shows the found ones: only another one is a choice
                    self._set_source(k, None if v == auto.get(k) else v)
                elif k in user_input:                      # these two the user confirms by name: always kept
                    self._set_source(k, v)
            s = self._settings()
            _take_settings(SOURCES_SETTINGS, user_input, s)
            self._put_settings(s)
            self._set_source(OPT_HOST, (user_input.get(OPT_HOST) or "").strip() or None)   # HeishaMon's address
            missing = missing_sources(self.hass, self._opts)
            if not missing:
                return await self._next()
            errors["base"] = "missing"
            placeholders["missing"] = ", ".join(missing)
        # what is used: discovery on the HeishaMon device picked on the first screen, with the sources chosen so far
        found, notes = resolve(self.hass, self._opts)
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
            _take_settings(HYBRID_STEP, user_input, s)
            self._put_settings(s)
            self._set_source("boiler_active", user_input.get("boiler_active"))
            return await self._next()
        fields = _setting_fields(HYBRID_STEP, s)
        active = vol.Optional("boiler_active", **_suggest(self._opts.get("boiler_active")))
        fields[active] = _entity_selector("boiler_active")
        return self.async_show_form(step_id="hybrid", data_schema=vol.Schema(fields),
                                    description_placeholders={"docs": model_support.docs_url("hybrid")})

    async def async_step_heat_meter(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The heat meter (history/heat_meter.py): its water flow (l/min, l/h or m³/h), outlet and inlet temperature,
        and its heat power if it gives one. They replace HeishaMon's corrected readings; the heat pump keeps its own."""
        errors: dict[str, str] = {}
        if user_input is not None:
            for k in heat_meter.METER_SOURCES:
                self._set_source(k, user_input.get(k))
            if not all(self._opts.get(k) for k in heat_meter.METER_REQUIRED):
                errors["base"] = "meter_needed"
            else:
                st = self.hass.states.get(self._opts[heat_meter.SRC_M_FLOW])
                unit = st.attributes.get("unit_of_measurement") if st else None
                if st is not None and heat_meter.flow_factor(unit) is None:
                    errors[heat_meter.SRC_M_FLOW] = "meter_flow_unit"
                else:
                    return await self._next()
        fields = {vol.Optional(k, **_suggest(self._opts.get(k))): _entity_selector(k) for k in heat_meter.METER_SOURCES}
        return self.async_show_form(step_id="heat_meter", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders={"docs": model_support.docs_url("setup", "heat-meter")})

    async def async_step_other_heat(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Other heat sources (models/other_heat.py): stoves, aircos, heaters not on the water loop; observed, never
        steered (they describe the installation: setup, settings placement)."""
        if user_input is not None:
            self._opts[OPT_HEAT_SOURCES] = _clean_heat_sources(user_input.get(OPT_HEAT_SOURCES))
            return await self._next()
        return self.async_show_form(step_id="other_heat", data_schema=vol.Schema(
            {vol.Optional(OPT_HEAT_SOURCES,           # cleaned: the form refuses a field it no longer has (threshold)
                          default=_clean_heat_sources(self._opts.get(OPT_HEAT_SOURCES))): _heat_source_selector()}))

    async def async_step_comfort(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The first setup only: later the target and the style are in the panel."""
        if user_input is not None:
            self._opts[OPT_FIRST] = {k: coerce(k, user_input.get(k)) for k in COMFORT_FIRST}
            return await self._next()
        fields = {vol.Required("target_temp", default=await self._usual_room()): setting_selector("target_temp"),
                  vol.Required("comfort_style", default="balanced"): selector.SelectSelector(
                      selector.SelectSelectorConfig(options=list(COMFORT_STYLES), mode=selector.SelectSelectorMode.LIST,
                                                    translation_key="comfort_style"))}
        return self.async_show_form(step_id="comfort", data_schema=vol.Schema(fields))

    async def _usual_room(self) -> float:
        """The room's average of the last days, to half a degree: what the house is used to."""
        eid = self._opts.get(SRC_ROOM) or resolve(self.hass, self._opts)[0].get(SRC_ROOM)
        mean = await room_average(self.hass, eid)
        value = default("target_temp") if mean is None else round(mean * 2) / 2
        return coerce("target_temp", value)

    async def _next(self) -> ConfigFlowResult:
        if self._queue:
            step = self._queue.pop(0)
            return await getattr(self, f"async_step_{step}")()
        return await self._finish()

    async def _finish(self) -> ConfigFlowResult:
        raise NotImplementedError


class WpoConfigFlow(SetupSteps, ConfigFlow, domain=DOMAIN):
    VERSION = ENTRY_VERSION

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
        self._welcome()
        return self.async_create_entry(title=NAME, data={}, options=dict(self._opts))

    def _welcome(self) -> None:
        """A new install: a notification with what happens now (shadow, the panel, the first plan and fit)."""
        try:
            from homeassistant.components import persistent_notification
            persistent_notification.async_create(
                self.hass, welcome_text(model_support.level(model_info(self.hass, self._opts))),
                title="HeishaOpt: set up, in shadow mode", notification_id=f"{DOMAIN}_welcome")
        except Exception:  # noqa: BLE001 - a notice only: never fail the setup for it
            pass
