"""The HeishaOpt sidebar panel: a web component served by the integration itself (frontend/), so it works on every
Home Assistant install type without pasting a dashboard or installing HACS cards.

* one sidebar entry "HeishaOpt" with its own icon (heishaopt:logo from frontend/heishaopt-icons.js, else
  mdi:heat-pump), visible to every user (admin not required); hidden with the
  option *Hide the HeishaOpt panel* (Settings → Devices & services → HeishaOpt → Configure);
* static files under PANEL_STATIC (the panel's JS, the vendored uPlot chart library and its licence);
* websocket command ``wp_optimizer/panel_data``: the sources in use (configured or found), this entry's entity ids by
  key, the large attributes the panel draws (plan, fit results, water loop model, frequency limits, …) and the local
  air shift's parameters (the forecast of the air at the outdoor unit). The panel shows the integration's own
  corrected values where it has them (corrected water temperatures and flow, the heat powers, the air at the
  outdoor unit), the raw readings as optional series; and the Energy flows card's hours (``energy_flow``,
  ha/energy_flow.py). The
  panel reads everything else from the ``hass`` object it gets (states, history, statistics).

Home Assistant imports stay inside the functions so the module can be tested with the stubs in tests/ha_stub.py."""
from __future__ import annotations

import logging
import os

from ..const import DOMAIN, NAME
from .model_report import heat_pump_report
from . import currency as CUR

_LOGGER = logging.getLogger(__name__)

PANEL_URL_PATH = "heishaopt"                 # /heishaopt in the browser
PANEL_COMPONENT = "heishaopt-panel"          # the custom element's tag
PANEL_ICON = "heishaopt:logo"                # the wave-H badge: frontend/heishaopt-icons.js
PANEL_ICON_FALLBACK = "mdi:heat-pump"        # when the icon set could not be loaded
PANEL_ICONS_JS = "heishaopt-icons.js"
PANEL_STATIC = "/wp_optimizer_panel"         # static files: frontend/
PANEL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")
PANEL_JS = "heishaopt-panel.js"
OPT_HIDE_PANEL = "hide_panel"                # options flow: True hides the sidebar entry
WS_PANEL_DATA = f"{DOMAIN}/panel_data"
_DATA_KEY = f"{DOMAIN}_panel"                # hass.data: {"static": bool, "ws": bool, "registered": bool}

# the entities whose (large) attributes the panel draws, by key: the attributes are taken from the state machine
# as they are, so the panel and the entities never disagree
PANEL_ATTR_KEYS = ("plan_heat", "fit_status", "water_target", "water_loop_model", "model", "comfort_target",
                   "plan_cost", "steering", "health", "activity", "unit_map",
                   "corrected_flow_rate", "second_heat_source", "heat_curve",
                   "heat_pump_error", "power_limit_hz", "pump", "alt_sensor", "other_heat")


def _version() -> str:
    """The integration's version (read once at import: no blocking open in the event loop)."""
    from ..heatpump.unit_live import _integration_version
    v = _integration_version()
    return "0" if v == "?" else str(v)


def asset_tag(folder: str = None) -> str:
    """The frontend files' cache-buster: a short hash of their contents (the integration's version stays the same
    across dev builds, so a browser would keep the old panel, icons and logo). Blocking file reads: executor."""
    import hashlib
    folder = folder or PANEL_DIR
    h = hashlib.sha1()
    i18n = os.path.join(folder, "i18n")                 # the panel's translations (i18n/<lang>.json)
    files = [(name, os.path.join(folder, name)) for name in sorted(os.listdir(folder))]
    if os.path.isdir(i18n):
        files += [("i18n/" + name, os.path.join(i18n, name)) for name in sorted(os.listdir(i18n))]
    for name, path in files:
        if os.path.isfile(path) and name.endswith((".js", ".svg", ".json")):
            h.update(name.encode())
            with open(path, "rb") as f:
                h.update(f.read())
    return h.hexdigest()[:10]


def _tag(hass) -> str:
    return hass.data.setdefault(_DATA_KEY, {}).get("tag") or _version()


def panel_hidden(entry) -> bool:
    return bool((getattr(entry, "options", None) or {}).get(OPT_HIDE_PANEL))


def panel_config(entry, tag: str | None = None) -> dict:
    """The config the panel element gets (panel.config): small, the rest comes from the websocket command.
    asset: the frontend files' cache-buster (asset_tag)."""
    return {"entry_id": entry.entry_id, "version": _version(), "static": PANEL_STATIC, "asset": tag or _version()}


async def _register_static(hass) -> None:
    data = hass.data.setdefault(_DATA_KEY, {})
    if data.get("static"):                    # static paths cannot be registered twice in one HA run
        return
    from homeassistant.components.http import StaticPathConfig
    try:
        # the setup's labels (translations/en.json): read here, not in the loop
        from . import panel_settings as PS
        await hass.async_add_executor_job(PS.source_labels)
        data["tag"] = await hass.async_add_executor_job(asset_tag)
    except OSError as err:
        _LOGGER.debug("HeishaOpt frontend hash not computed: %s", err)
    await hass.http.async_register_static_paths([StaticPathConfig(PANEL_STATIC, PANEL_DIR, False)])
    data["static"] = True


def _register_icons(hass) -> bool:
    """Load the icon set on every frontend page (once per HA run). False: not loaded, use the fallback icon."""
    data = hass.data.setdefault(_DATA_KEY, {})
    if data.get("icons"):
        return True
    try:
        from homeassistant.components import frontend
        frontend.add_extra_js_url(hass, f"{PANEL_STATIC}/{PANEL_ICONS_JS}?v={_tag(hass)}")
    except Exception as err:  # noqa: BLE001 - the panel works with the fallback icon
        _LOGGER.debug("HeishaOpt icon set not loaded: %s", err)
        return False
    data["icons"] = True
    return True


def _register_ws(hass) -> None:
    data = hass.data.setdefault(_DATA_KEY, {})
    if data.get("ws"):
        return
    from homeassistant.components import websocket_api
    websocket_api.async_register_command(hass, ws_panel_data)
    try:                                       # the Settings tab's editors (voluptuous: not in the plain tests)
        handlers = _make_set_ws()
    except ImportError:
        handlers = []
    for handler in handlers:
        websocket_api.async_register_command(hass, handler)
    try:                                       # Diagnostics for an issue (ha/diagnostics_export.py)
        websocket_api.async_register_command(hass, _make_diag_ws())
    except ImportError:
        pass
    try:                                       # the past weather of the sun, wind and humidity graphs
        websocket_api.async_register_command(hass, _make_weather_ws())
    except ImportError:
        pass
    data["ws"] = True


async def async_setup_panel(hass, entry) -> bool:
    """Register the static files, the websocket command and (unless hidden) the sidebar panel. False: not shown.
    A failure here never stops the integration: the entities work without the panel."""
    try:
        _register_ws(hass)
        if panel_hidden(entry):
            async_remove_panel(hass)
            return False
        await _register_static(hass)
        icon = PANEL_ICON if _register_icons(hass) else PANEL_ICON_FALLBACK
        from homeassistant.components import panel_custom
        async_remove_panel(hass)              # a reload: register again with the new config
        await panel_custom.async_register_panel(
            hass, webcomponent_name=PANEL_COMPONENT, frontend_url_path=PANEL_URL_PATH,
            module_url=f"{PANEL_STATIC}/{PANEL_JS}?v={_tag(hass)}", sidebar_title=NAME, sidebar_icon=icon,
            require_admin=False, config=panel_config(entry, _tag(hass)), embed_iframe=False)
        hass.data.setdefault(_DATA_KEY, {})["registered"] = True
        return True
    except Exception as err:  # noqa: BLE001 - the panel is optional
        _LOGGER.warning("HeishaOpt panel not registered: %s", err)
        return False


def async_remove_panel(hass) -> None:
    data = hass.data.setdefault(_DATA_KEY, {})
    if not data.get("registered"):
        return
    from homeassistant.components import frontend
    try:
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
    except Exception:  # noqa: BLE001 - already gone
        pass
    data["registered"] = False


def entity_ids(hass, entry) -> dict[str, str]:
    """This entry's entity ids by key (the unique id is '<entry id>_<key>'); renamed entities keep working."""
    from homeassistant.helpers import entity_registry as er
    reg, out, pre = er.async_get(hass), {}, f"{entry.entry_id}_"
    try:
        items = er.async_entries_for_config_entry(reg, entry.entry_id)
    except Exception:  # noqa: BLE001
        items = []
    for e in items:
        uid = getattr(e, "unique_id", "") or ""
        if uid.startswith(pre):
            out[uid[len(pre):]] = e.entity_id
    return out


def panel_data(hass, entry) -> dict:
    """What the panel needs beyond hass.states: sources, entity ids, and the attributes of PANEL_ATTR_KEYS."""
    from . import reload_soon
    coord = getattr(entry, "runtime_data", None)
    sources = dict(getattr(coord, "sources", None) or {}) if coord is not None else {}
    ents = entity_ids(hass, entry)
    attrs = {}
    for key in PANEL_ATTR_KEYS:
        eid = ents.get(key) or f"sensor.wpo_{key}"
        st = hass.states.get(eid)
        if st is not None:
            attrs[key] = {"entity_id": eid, "state": st.state, "attributes": dict(st.attributes)}
    settings, learned = {}, {}
    if coord is not None:
        from ..const import LEARNED_KEYS, OPTION_KEYS, SETUP_KEYS
        from .panel_settings import highest_target
        from .settings_migrate import entry_settings
        # the values the Settings tab edits
        for k in ("mode", "target_temp", *SETUP_KEYS, *OPTION_KEYS, *LEARNED_KEYS):
            try:
                v = coord.settings.get(k)
                settings[k] = v if isinstance(v, (int, float, str, bool)) or v is None else str(v)
            except Exception:  # noqa: BLE001
                pass
        if reload_soon.pending(coord):               # changed, the reload still to come: show what was saved
            settings.update({k: v for k, v in entry_settings(entry.options).items() if k in OPTION_KEYS})
            for k in ("tank_target_normal", "tank_target_max"):     # as in use: the Model's own maximum
                settings[k] = min(settings[k], highest_target(coord))
        settings[OPT_HIDE_PANEL] = bool((entry.options or {}).get(OPT_HIDE_PANEL))
        for k in LEARNED_KEYS:                       # the learned values (no entities since step 8)
            v = coord.settings.get(k)
            if isinstance(v, (int, float)):
                learned[k.removeprefix("p_")] = v
    air = None
    if coord is not None:
        try:                                  # the air at the outdoor unit = Open-Meteo + this shift (model.local_air):
            # the panel adds it to the forecast, as the sensor does to Open-Meteo now
            from ..models.house_model import WIND_REF
            p = coord.local_fit.params()
            air = {"offset": p.air_offset, "sun": p.air_sun, "wind": p.air_wind, "wind_ref": WIND_REF}
        except Exception:  # noqa: BLE001 - the panel shows Open-Meteo's forecast then
            air = None
    tariff_info = None
    if coord is not None:
        # fixed / two-rate: the panel prices every hour from this (no price sensor)
        try:
            import time as _t
            from ..plan import tariff
            from ..plan.inputs import effective_price
            from homeassistant.util import dt as dt_util
            st = coord.settings
            hol = getattr(coord.planner, "_holiday", None)
            now = _t.time()
            tariff_info = tariff.panel_info(st, lambda v: effective_price(v, st), dt_util.get_default_time_zone(),
                                            hol[1] if hol else None, now - 400 * 86400, now + 3 * 86400)
        except Exception:  # noqa: BLE001 - the panel reads the price sensor then
            tariff_info = None
    price_now = None
    if coord is not None:
        try:                                  # the all-in price now and how it is built (Settings → Costs and tariff)
            price_now = price_now_info(coord)
        except Exception:  # noqa: BLE001 - the panel works without it
            price_now = None
    saving = None
    try:
        from ..history.saving import tracker
        t = tracker(hass, entry)
        saving = t.panel() if t is not None else None
    except Exception:  # noqa: BLE001 - the panel works without it
        saving = None
    report = support = None
    if coord is not None:
        # the prefilled Heat pump report (opened only when the user clicks) and the steering gate: steering needs a
        # Steerable Model (heatpump/frequency_report.py)
        try:
            r = heat_pump_report(coord)
            support = r.pop("support")
            report = r
        except Exception:  # noqa: BLE001 - the panel works without it
            report = support = None
        try:                                  # every state: a Steerable Model's report checks its verified limits
            hass.async_create_task(coord.frequency_report.async_frequency_report())   # refreshed at most daily
        except Exception:  # noqa: BLE001 - the panel works without it
            pass
    guard = None
    if coord is not None:
        # the defrost guard's status and the rules to paste (heatpump/defrost_guard.py)
        try:
            guard = coord.defrost_guard.guard_panel()
        except Exception:  # noqa: BLE001 - the panel works without it
            guard = None
    tank = None
    if coord is not None:
        try:                                  # the tank model and the tank now (ADR-0012); None without a tank
            tank = coord.local_fit.tank_info()
        except Exception:  # noqa: BLE001 - the panel works without it
            tank = None
    elec = hot_water = None
    if coord is not None:
        # the electricity sensor at 0 W while the compressor runs (heatpump/elec_check.py)
        try:
            import time as _t
            elec = coord.elec_check.summary(_t.time())
        except Exception:  # noqa: BLE001 - the panel works without it
            elec = None
        try:                                  # a tank only when HeishaMon's DHW installed (TOP100) says Installed
            hot_water = coord.pump.tank_installed()
        except Exception:  # noqa: BLE001
            hot_water = None
    return {"version": _version(), "entry_id": entry.entry_id, "sources": sources, "entities": ents,
            "report": report,
            # the steering gate and the request for frequency data (the box at the top; heatpump/frequency_report.py)
            "support": support,
            "attributes": attrs, "settings": settings, "learned": learned,
            "reload_pending": reload_soon.pending(coord),   # a change is saved, the reload follows (ha/reload_soon.py)
            # the Settings tab's editors (ha/panel_settings.py): the controls per setting and the entry's own choices
            "setting_meta": _meta(coord), "options": _options(entry),
            # the tariff (tariff.panel_info): kind, all-in prices, off-peak windows, weekend and holidays
            "tariff": tariff_info, "price_now": price_now,
            # the local air shift's parameters (model.local_air), for the forecast of the air at the outdoor unit
            "air": air,
            # the measured saving per day against the plain-thermostat baseline (history/saving.py; None: not running)
            "saving": saving,
            # the alternative-sensor boost's defrost guard on HeishaMon: status, last check, the rules to paste
            "defrost_guard": guard,
            # the hot-water tank: its learned model (What it learned) and temperature now; None without a tank
            "tank": tank,
            # hot water on this heat pump: HeishaMon's DHW installed (True, False, None: unknown); False hides it all
            "hot_water": hot_water,
            "currency": CUR.info(hass),
            # the electricity sensor against the compressor (heatpump/elec_check.py): {running_min, zero_min, share,
            # flagged}
            "elec_check": elec,
            # the heating liquid (history/liquid.py): {kind water|glycol, from heishamon|setting|default, glycol_pct,
            # factor, since}
            "liquid": coord.liquid.info() if getattr(coord, "liquid", None) else None,
            # banners at the top ({id, level, text, icon}): the first days' notice (first_days_notice)
            "notices": notices(coord)}


FIRST_DAYS_S = 3 * 86400                     # the first days' notice shows at least this long after the first start


def price_now_info(coord, now: float | None = None) -> dict | None:
    """The all-in price per kWh now and its parts (plan/inputs.price_breakdown): the base from the price sensor (a
    dynamic tariff: its price list at now) or the tariff setting (fixed, two-rate)."""
    import time as _t
    from homeassistant.util import dt as dt_util
    from ..const import SRC_PRICE
    from ..plan import tariff
    from ..plan.inputs import parse_prices, price_at, price_breakdown
    from .price_source import price_attributes
    st, now = coord.settings, (_t.time() if now is None else now)
    tz = dt_util.get_default_time_zone()
    if tariff.is_dynamic(st):
        eid = (coord.sources or {}).get(SRC_PRICE)
        pst = coord.hass.states.get(eid) if eid else None
        prices = parse_prices(price_attributes(coord.hass, pst), tz, dt_util.now()) if pst else []
        return price_breakdown(price_at(prices, now), f"from {eid}" if eid else "no price sensor", st)
    hol = getattr(coord.planner, "_holiday", None)
    label = "fixed tariff setting" if tariff.kind(st) == "fixed" else "two-rate tariff setting"
    return price_breakdown(tariff.raw_price_at(now, st, tz, hol[1] if hol else None), "from the " + label, st)


def first_days_notice(coord, now: float | None = None) -> dict | None:
    """A calm notice while HeishaOpt is new on this install: until the first applied Local fit and FIRST_DAYS_S after
    the first start (coordinator.first_start; None or 0: an install from before the notice, no notice)."""
    import time as _t
    now = _t.time() if now is None else now
    start = getattr(coord, "first_start", None)
    applied = getattr(coord.local_fit, "fit_applied_at", None)
    if not start or (applied is not None and now - start >= FIRST_DAYS_S):
        return None
    from ..models.model_support import FIRST_DAYS
    fit = ("the first fit of your house is applied" if applied is not None else
           "until the first fit is applied the plan uses default house values")
    mode = (coord.settings or {}).get("mode")
    tip = ("Keep the mode in shadow for a few days and check that the plans look sensible." if mode != "on" else
           "Mode is on: watch the room and the Steering log closely these first days.")
    return {"id": "first_days", "level": "info", "icon": "mdi:school-outline",
            "text": "**Learning your house.** HeishaOpt is new here: " + fit + ". It fits the House model on your own "
                    "history every night; *Learn now* and *Use the "
                    "learned values* (Settings → Learned values) do it at once. " + tip +
                    " [First days, going live and going back](" + FIRST_DAYS + ")"}


def notices(coord) -> list[dict]:
    """The panel's banners from the backend (the panel adds its own: heat-pump error, sensor health, support)."""
    out = []
    if coord is not None:
        try:
            n = first_days_notice(coord)
            if n:
                out.append(n)
        except Exception:  # noqa: BLE001 - the panel works without it
            pass
    return out


def _meta(coord) -> dict:
    from .panel_settings import setting_meta
    return setting_meta(coord)


def _options(entry) -> dict:
    from .panel_settings import options_view
    return options_view(entry)


def _entry(hass):
    for e in hass.config_entries.async_entries(DOMAIN):
        if getattr(e, "runtime_data", None) is not None:
            return e
    return None


def _ws_decorators():
    import voluptuous as vol
    from homeassistant.components import websocket_api
    return websocket_api.websocket_command({vol.Required("type"): WS_PANEL_DATA}), websocket_api.async_response


def _make_ws():
    try:
        cmd, asyncr = _ws_decorators()
    except Exception:  # noqa: BLE001 - no HA (tests import the plain function)
        return _ws_panel_data

    @cmd
    @asyncr
    async def handler(hass, connection, msg):
        await _ws_panel_data(hass, connection, msg)
    return handler


async def _ws_panel_data(hass, connection, msg) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", f"{NAME} is not loaded")
        return
    data = panel_data(hass, entry)
    try:                                       # the Energy flows card (ha/energy_flow.py): reads the recorder, so here
        from .energy_flow import async_energy_flow
        data["energy_flow"] = await async_energy_flow(hass, entry, data.get("entities"))
    except Exception as err:  # noqa: BLE001 - the panel works without it
        _LOGGER.debug("HeishaOpt energy flow not computed: %s", err)
        data["energy_flow"] = None
    connection.send_result(msg["id"], data)


ws_panel_data = _make_ws()

# the Settings tab's editors and HeishaMon actions (ha/panel_settings.py): admin only; {"ok": true} (an action: its
# result) or an error with the reason. Setup values are not written here (Reconfigure).
WS_SET_SETTING, WS_SET_LIST, WS_HEISHAMON = f"{DOMAIN}/set_setting", f"{DOMAIN}/set_list", f"{DOMAIN}/heishamon"


async def ws_set(hass, connection, msg) -> None:
    """One change from the Settings tab: an advanced or learned value setting, the schedules, a HeishaMon action."""
    from . import panel_settings as PS
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", f"{NAME} is not loaded")
        return
    t, res = msg["type"], {"ok": True}
    if t == WS_SET_SETTING:
        err = await PS.set_setting(hass, entry, msg["key"], msg.get("value"))
    elif t == WS_HEISHAMON:
        res, err = await PS.heishamon(hass, entry, msg["action"], bool(msg.get("overwrite")))
    else:
        err = PS.set_list(hass, entry, msg["key"], msg.get("items"))
    if err:
        connection.send_error(msg["id"], "invalid", err)
    else:
        connection.send_result(msg["id"], res)


def _make_set_ws() -> list:
    import voluptuous as vol
    from homeassistant.components import websocket_api
    admin = getattr(websocket_api, "require_admin", lambda f: f)   # admin only (a stand-in without it in the tests)
    out = []
    from .panel_settings import HEISHAMON_ACTIONS
    for t, extra in ((WS_SET_SETTING, {vol.Required("key"): str, vol.Optional("value"): object}),
                     (WS_SET_LIST, {vol.Required("key"): str, vol.Required("items"): list}),
                     (WS_HEISHAMON, {vol.Required("action"): vol.In(HEISHAMON_ACTIONS),
                                     vol.Optional("overwrite"): bool})):
        @websocket_api.websocket_command({vol.Required("type"): t, **extra})
        @admin
        @websocket_api.async_response
        async def handler(hass, connection, msg):
            await ws_set(hass, connection, msg)
        out.append(handler)
    return out


# Diagnostics for an issue (ha/diagnostics_export.py): admin only; the file's content, packed and downloaded by the
# panel
WS_DIAG = f"{DOMAIN}/diagnostics_export"


async def ws_diag(hass, connection, msg) -> None:
    from .diagnostics_export import async_build
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", f"{NAME} is not loaded")
        return
    try:
        connection.send_result(msg["id"], await async_build(hass, entry))
    except Exception as err:  # noqa: BLE001 - said in the panel
        _LOGGER.warning("Diagnostics for an issue failed: %s", err)
        connection.send_error(msg["id"], "failed", str(err))


# The past weather for the sun, wind and humidity graphs (owner, 20 Dec 2026: their measured series had been empty since
# the inputs became Open-Meteo only): the local Open-Meteo history (history/weather_history.py), the hours in [t0, t1]
WS_WEATHER_PAST = f"{DOMAIN}/weather_past"
WEATHER_PAST_MAX_S = 400 * 86400              # at most this span per call (the history keeps 400 days)


def weather_past(coord, t0: float, t1: float) -> list:
    """[[hour ts, wind km/h, sun W/m², humidity %], ...] of the stored Open-Meteo hours from t0 to t1, oldest first. The
    sun is stored as the mean of the hour before its stamp; here each row has the sun of the hour that starts at its ts
    (the running hour: the last known)."""
    rows = getattr(getattr(coord, "wx_hist", None), "rows", None) or {}
    t0 = max(float(t0), float(t1) - WEATHER_PAST_MAX_S)
    out = []
    for ts, r in sorted(rows.items()):
        r = (list(r) + [None] * 4)[:4]             # [temp, wind, irr, rh]; an older store may lack the last ones
        nxt = rows.get(ts + 3600)
        sun = r[2] if nxt is None else (list(nxt) + [None] * 4)[2]
        if t0 <= ts <= t1 and any(v is not None for v in (r[1], sun, r[3])):
            out.append([ts, r[1], sun, r[3]])
    return out


async def ws_weather_past(hass, connection, msg) -> None:
    entry = _entry(hass)
    coord = getattr(entry, "runtime_data", None) if entry is not None else None
    if coord is None:
        connection.send_error(msg["id"], "not_loaded", f"{NAME} is not loaded")
        return
    connection.send_result(msg["id"], {"rows": weather_past(coord, msg["start"], msg["end"])})


def _make_weather_ws():
    import voluptuous as vol
    from homeassistant.components import websocket_api

    @websocket_api.websocket_command({vol.Required("type"): WS_WEATHER_PAST, vol.Required("start"): vol.Coerce(float),
                                      vol.Required("end"): vol.Coerce(float)})
    @websocket_api.async_response
    async def handler(hass, connection, msg):
        await ws_weather_past(hass, connection, msg)
    return handler


def _make_diag_ws():
    import voluptuous as vol
    from homeassistant.components import websocket_api
    admin = getattr(websocket_api, "require_admin", lambda f: f)

    @websocket_api.websocket_command({vol.Required("type"): WS_DIAG})
    @admin
    @websocket_api.async_response
    async def handler(hass, connection, msg):
        await ws_diag(hass, connection, msg)
    return handler
