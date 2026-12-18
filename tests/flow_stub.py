"""Stand-ins for voluptuous and Home Assistant's flow classes (config, options, repairs flows) on top of ha_stub, so
the setup, Reconfigure and Configure flows can be walked step by step without Home Assistant. A form is returned as a
dict like Home Assistant's FlowResult; its schema keeps the fields in order with their defaults and suggested values."""
import sys
import types

import ha_stub


class _Key:
    def __init__(self, schema, default=None, description=None):
        self.schema, self.description = schema, description
        self.default = default

    def __str__(self):
        return self.schema

    def __hash__(self):
        return hash(self.schema)

    def __eq__(self, other):
        return str(self) == str(other)


class Required(_Key):
    pass


class Optional(_Key):
    pass


class Schema:
    def __init__(self, schema):
        self.schema = schema


def _mod(name, **kw):
    m = sys.modules.get(name) or types.ModuleType(name)
    m.__dict__.update(kw)
    sys.modules[name] = m
    return m


class FlowBase:
    hass = None
    context: dict = {}

    def async_show_form(self, step_id, data_schema=None, errors=None, description_placeholders=None):
        return {"type": "form", "step_id": step_id, "data_schema": data_schema, "errors": errors or {},
                "description_placeholders": description_placeholders or {}}

    def async_show_menu(self, step_id, menu_options, description_placeholders=None):
        return {"type": "menu", "step_id": step_id, "menu_options": menu_options,
                "description_placeholders": description_placeholders or {}}

    def async_abort(self, reason, description_placeholders=None):
        return {"type": "abort", "reason": reason, "description_placeholders": description_placeholders or {}}

    def async_create_entry(self, title=None, data=None, options=None):
        return {"type": "create_entry", "title": title, "data": data, "options": options}


class ConfigFlow(FlowBase):
    def __init_subclass__(cls, domain=None, **kw):
        super().__init_subclass__(**kw)

    def _async_current_entries(self):
        return self.hass.config_entries.async_entries("wp_optimizer")


class OptionsFlow(FlowBase):
    config_entry = None


class Entry:
    def __init__(self, options=None, entry_id="entry1"):
        self.options, self.entry_id, self.data, self.runtime_data = dict(options or {}), entry_id, {}, None


class ConfigEntries:
    def __init__(self):
        self.entries, self.updates = [], []

    def async_entries(self, domain=None):
        return list(self.entries)

    def async_get_entry(self, entry_id):
        return next((e for e in self.entries if e.entry_id == entry_id), None)

    def async_update_entry(self, entry, options=None, data=None):
        if options is not None:
            entry.options = dict(options)
            self.updates.append(dict(options))
        return True


def install():
    ha_stub.install()
    _mod("voluptuous", Required=Required, Optional=Optional, Schema=Schema)
    ce = sys.modules["homeassistant.config_entries"]
    ce.ConfigFlow, ce.OptionsFlow, ce.ConfigFlowResult = ConfigFlow, OptionsFlow, dict

    class _Sel:
        def __init__(self, config=None):
            self.config = config

    def _cfg(**kw):
        return kw

    def _num_cfg(**kw):
        # Home Assistant's NumberSelector takes a step of at least 0.001 or "any" (else vol.Invalid, a bare 400 in the
        # flow: #14, 18 Dec 2026)
        st = kw.get("step", 1)
        if st != "any" and not float(st) >= 1e-3:
            raise ValueError(f"NumberSelector step {st!r}: Home Assistant needs >= 0.001 or 'any'")
        return kw
    sel = _mod("homeassistant.helpers.selector", EntitySelector=type("EntitySelector", (_Sel,), {}),
               DeviceSelector=type("DeviceSelector", (_Sel,), {}), NumberSelector=type("NumberSelector", (_Sel,), {}),
               SelectSelector=type("SelectSelector", (_Sel,), {}), BooleanSelector=type("BooleanSelector", (_Sel,), {}),
               TextSelector=type("TextSelector", (_Sel,), {}), TimeSelector=type("TimeSelector", (_Sel,), {}), ObjectSelector=type("ObjectSelector", (_Sel,), {}),
               ObjectSelectorConfig=lambda **k: k,
               EntitySelectorConfig=_cfg, DeviceSelectorConfig=_cfg, NumberSelectorConfig=_num_cfg, SelectSelectorConfig=_cfg,
               NumberSelectorMode=types.SimpleNamespace(BOX="box"),
               SelectSelectorMode=types.SimpleNamespace(DROPDOWN="dropdown", LIST="list"))
    sys.modules["homeassistant.helpers"].selector = sel

    class Section:
        def __init__(self, schema, options=None):
            self.schema, self.options = schema, options or {}
    _mod("homeassistant.data_entry_flow", section=Section)
    rep = _mod("homeassistant.components.repairs", RepairsFlow=type("RepairsFlow", (FlowBase,), {}),
               ConfirmRepairFlow=type("ConfirmRepairFlow", (FlowBase,), {}))
    sys.modules["homeassistant.components"].repairs = rep


def fields(form) -> dict:
    """{field name: (default, suggested value, selector)} of a form; a section's fields as 'section.field'."""
    out = {}
    for k, sel in form["data_schema"].schema.items():
        if hasattr(sel, "schema") and hasattr(sel, "options"):
            for k2, s2 in sel.schema.schema.items():
                out[f"{k}.{k2}"] = (k2.default, ((k2.description or {}).get("suggested_value")), s2)
            continue
        out[str(k)] = (k.default, ((k.description or {}).get("suggested_value")), sel)
    return out
