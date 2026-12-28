"""The alternative-sensor boost's defrost guard (heatpump/heishamon_rules.py, heatpump/defrost_guard.py): the rules generated for the
J (MDC05J3E5) against the v1 draft of 9 Dec 2026 (tests/data/heishamon_rules_v1.txt, timers 1-5 → 91-95), the
checker (ok, outdated values / Model / version, edited, missing, other rules around it, comments, whitespace, case),
reading the rules from HeishaMon's /rules page (4.3+ editor div, older textarea), HeishaMon's address, and the gate on
the coordinator with a fake HTTP: refused on missing / outdated / unreachable / no address / no deice line, the boost
off when the guard disappears, unreachable only after 3 failed checks in a row, and the switch's refusal."""
import asyncio, importlib, os, re, sys, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as T          # noqa: E402  stand-in HA, the package as "wpo"
HR = importlib.import_module("wpo.heatpump.heishamon_rules")
HC = importlib.import_module("wpo.hardware_config")
ir = sys.modules["homeassistant.helpers.issue_registry"]

SERIES, MODELS = HC.load_series(), HC.load_models()


def cond_of(code):
    m = MODELS[code]
    return HC.deice_condition(HC.resolve(m, SERIES[m["series"]]))


# ---- the generator: the J's values, the v1 draft's semantics
J = cond_of("MDC05J3E5")
assert J["pipe_line_c"] == [[-20, -26], [5, -6]] and J["min_heating_min"] == 35 and J["pipe_below_min"] == 3
assert J["auto_force_after_h"] == 3 and J["auto_force_below_outdoor_c"] == 5
v, why = HR.guard_values("MDC05J3E5", J, -6.0, -0.16)
assert why is None and v["offset"] == -6.0 and v["slope"] == -0.16
r = HR.generate(v, user_duty=94)
assert r.marker == f"heishaopt_r{HR.VERSION}_{r.digest}" and re.fullmatch(r"[0-9a-f]{8}", r.digest)
assert r.text.startswith(f"on {r.marker} then\n") and "@SetForceDefrost = 1;" in r.text
v1 = open(os.path.join(HERE, "data", "heishamon_rules_v1.txt"), encoding="utf-8").read()
v1 = re.sub(r"(timer=|setTimer\()([1-5])\b", lambda m: m.group(1) + str(90 + int(m.group(2))), v1)
gen, _ = HR._blocks(HR.tokens(r.text))
ref, _ = HR._blocks(HR.tokens(v1))
assert gen[0][0] == r.marker and [a[0] for a in gen[1:]] == [b[0] for b in ref]
assert [a[0] for a, b in zip(gen[1:], ref) if a != b] == ["curvetarget"]          # since b33 the curve is in the rules (#52)
print("generator: the J's rules are the v1 draft (timers 91-95) plus the version block and the curve", r.marker)

# the fallback's heating curve (#52): numbers in the rules, never the heat pump's curve values (in direct mode
# Target_High is the water target the fallback itself sends)
CURVE = [(-20.0, 45.3), (-2.0, 37.1), (16.0, 27.0)]
rc = HR.generate(v, 94, curve=CURVE, w_max=42)
assert "@Z1_Heat_Curve" not in r.text + rc.text and "+ -" not in rc.text
assert rc.digest == r.digest and HR.check(rc.text, r).ok                            # the guard is the same: the boost stays on
assert "$line = 45.3;" in rc.text and "$w = min($line, 42);" in rc.text and "$line = 35;" in r.text
got, top = HR._read_curve(dict(HR._blocks(HR.tokens(rc.text))[0])["curvetarget"])
assert top == 42 and all(abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-3 for a, b in zip(got, CURVE)) and len(got) == 3, got
assert HR._read_curve(dict(HR._blocks(HR.tokens(r.text))[0])["curvetarget"]) == ([(0.0, 35.0)], HR.setting_default("flow_max"))
assert [round(HR.curve_water(CURVE, 42, t), 2) for t in (-30, -11, -2, 7, 16, 25)] == [42, 41.2, 37.1, 32.05, 27, 27]
# out of date: the rules from before b33, an edited block, a curve 2 K or more off (not less, not against a guess)
assert HR.curve_fallback(rc.text, rc) is None
assert "in direct mode" in HR.curve_fallback(v1, rc) and "no 'on curveTarget'" in HR.curve_fallback("", rc)
assert HR.curve_fallback(rc.text.replace("$w = round($w);", "$w = round($w) + 5;").replace("min($line, 42)", "$line"), rc) == "block 'on curveTarget': edited"
near = HR.generate(v, 94, curve=[(t, w - 1.5) for t, w in CURVE], w_max=42)
far = HR.generate(v, 94, curve=[(t, w - 2.5) for t, w in CURVE], w_max=42)
assert HR.curve_fallback(near.text, rc) is None and "°C water at" in HR.curve_fallback(far.text, rc)
guess = HR.generate(v, 94, curve=CURVE, w_max=42, curve_known=False)
assert HR.curve_fallback(far.text, guess) is None and "in direct mode" in HR.curve_fallback(v1, guess)
print("generator: the fallback's own curve ok")
# the same values give the same hash; another offset, slope, line or version another one
assert HR.generate(v, user_duty=60).digest == r.digest              # the dead-man values are not in the hash
assert HR.generate({**v, "offset": -5.0}).digest != r.digest
assert HR.generate({**v, "slope": -0.15}).digest != r.digest
# without the pump duty the fallback goes from the heat pump straight to the curve
r0 = HR.generate(v)
assert "#userDuty" not in r0.text and "@SetMaxPumpDuty" not in r0.text and "setTimer(95, 35);" in r0.text
# other Series: L (its own line), M (none: the boost is unavailable), no Model
L = cond_of("WDG09LE5")
vl, _ = HR.guard_values("WDG09LE5", L, -6.0, -0.16)
rl = HR.generate(vl)
assert "#realT <= -18 then" in rl.text and "$line = -27.5;" in rl.text and "@SetForceDefrost" in rl.text
assert "#runMin >= 180" not in rl.text                              # no auto force in the L's manual
assert HR.check(rl.text, rl).ok
assert HR.guard_values("WXG09ME5", cond_of("WXG09ME5"), -6.0, -0.16)[0] is None
_, why = HR.guard_values("WXG09ME5", cond_of("WXG09ME5"), -6.0, -0.16)
assert "not available" in why, why
assert "not known" in HR.guard_values(None, J, -6.0, -0.16)[1]
# three points: linear between each pair, flat beyond the ends
v3, _ = HR.guard_values("X", {"pipe_line_c": [[-20, -26], [0, -10], [5, -6]]}, -6.0, -0.16)
t3 = HR.generate(v3).text
assert "elseif #realT <= 0 then" in t3 and "$line = -26 + 0.8 * (#realT + 20);" in t3 and "$line = -10 + 0.8 * (#realT - 0);" in t3
print("generator: other Series ok")

# ---- the checker
assert HR.check(r.text, r).status == "ok"
# other rules around it, comments, CRLF, other indentation, keyword / topic case, -6.0 for -6, blank lines
mine = "on @Heatpump_State then\n  if @Heatpump_State == 1 then\n    #x = 1; // mine\n  end\nend\n"
messy = r.text.replace("   ", "\t").replace("#altA = -6;", "#altA   =   -6.0 ;").replace("then", "THEN", 3)
messy = messy.replace("@Outside_Temp", "@outside_temp").replace("\n", "\r\n").replace("deice();", "deice(); // the guard")
res = HR.check(mine + "\n\n" + messy + "\n" + mine.replace("Heatpump_State", "DHW_Temp"), r)
assert res.status == "ok", res
# outdated: other offset / slope in HeishaMon
old = HR.generate({**v, "offset": -5.0}, 94)
res = HR.check(old.text, r)
assert res.status == "outdated" and any("offset in the rules -5 K, in HeishaOpt -6 K" in x for x in res.reasons), res
assert any("made for other values" in x for x in res.reasons) and res.marker_found == old.marker
# outdated: another Model's condition (the L's rules on a J)
res = HR.check(HR.generate({**vl, "model": "WDG09LE5"}).text, r)
assert res.status == "outdated" and any("defrost condition differs from MDC05J3E5" in x for x in res.reasons), res
# outdated: an older template version
res = HR.check(r.text.replace(r.marker, f"heishaopt_r0_{r.digest}"), r)
assert res.status == "outdated" and any("rules version r0" in x for x in res.reasons), res
# outdated: edited by hand (the marker still right), a guard block missing, a block twice, no marker
res = HR.check(r.text.replace("#pipeMin >= 3", "#pipeMin >= 5"), r)
assert res.status == "outdated" and any("on deice" in x for x in res.reasons), res
res = HR.check(re.sub(r"on @Defrosting_State then.*?\nend\n", "", r.text, flags=re.S), r)
assert res.status == "outdated" and any("@defrosting_state' is missing" in x for x in res.reasons), res
res = HR.check(r.text + "\non calcReal then\n   #realT = 1;\nend\n", r)
assert res.status == "outdated" and any("2 times" in x for x in res.reasons), res
res = HR.check(r.text.replace(f"on {r.marker} then\n   #hoRules = 1;\nend\n", ""), r)
assert res.status == "outdated" and any("not HeishaOpt's" in x for x in res.reasons), res
res = HR.check(r.text.replace("   setTimer(91, 60);\nend", "end", 1), r)
assert res.status == "outdated" and any("setTimer(91, 60)" in x for x in res.reasons), res
# missing: empty, only other rules, None
for t in ("", mine, None, "   \n"):
    assert HR.check(t, r).status == "missing"
res = HR.check(mine + "\non broken then\n  if 1 == 1 then\n", r)
assert res.status == "missing" and "not closed" in res.reasons[0], res
print("checker ok")

# ---- HeishaMon's /rules page
page43 = ("<html><head></head><body><div style='display:flex;'><div id='line-numbers' class='line-numbers'></div>"
          "<div id='rules' contenteditable='true' spellcheck='false' class='rules-editor'>" + r.text +
          "</div>\n  </div>\n  <div style='margin-top:12px;'><button onclick='validateRules()'>Validate</button></div>"
          "<script>const KEYWORDS = ['on'];</script></body></html>")
assert HR.extract_rules(page43) == r.text and HR.check(HR.extract_rules(page43), r).ok
page32 = '<html><body><form><textarea name="rules" cols="75" rows="15">' + r.text + "</textarea><br /></form></body></html>"
assert HR.extract_rules(page32) == r.text
assert HR.extract_rules("<html><body><div id='rules' contenteditable='true'></div></body></html>") == ""
assert HR.extract_rules(r.text) == r.text                              # plain text passes
for bad in ("<html><body>Not found</body></html>", "<html><div id='rules'>cut off"):
    try:
        HR.extract_rules(bad)
    except HR.RulesFetchError:
        pass
    else:
        raise AssertionError(bad)
# the address: the option, else the device's configuration URL; never a password in what is shown
assert HR.pick_host("192.0.2.10", ["http://192.0.2.99"]) == ("http://192.0.2.10", "the option HeishaMon address")
assert HR.pick_host("", [None, "http://192.0.2.99/"])[0] == "http://192.0.2.99"
assert HR.pick_host(None, []) == (None, "unknown")
assert HR.rules_url("heishamon.local:8080") == "http://heishamon.local:8080/rules"
assert HR.redact("http://admin:secret@192.0.2.10/rules") == "http://192.0.2.10/rules"
print("rules page and address ok")


# ---- the gate on the coordinator (fake HTTP)
class FakeHttp:
    def __init__(self, page=None, exc=None):
        self.page, self.exc, self.urls = page, exc, []

    async def __call__(self, url):
        self.urls.append(url)
        if self.exc:
            raise self.exc
        return self.page


def coord(page=None, exc=None, host="192.0.2.10", model="MDC05J3E5"):
    hass, c = T.setup(T.fc)
    c.entry.options = {**c.entry.options, **({"heishamon_host": host} if host else {})}
    c.settings.update(hp_model=model, alt_offset_k=-6.0, alt_slope=-0.16)   # a boost: its offset filled in
    c.defrost_guard._rules_get = FakeHttp(page, exc)
    c._sources = {**c.sources, "alt_sensor": "switch.alt"}
    hass.states.set("switch.alt", "off")
    return hass, c


def page_of(text):
    return "<html><body><div id='rules' contenteditable='true' spellcheck='false' class='rules-editor'>" + text + "</div></body></html>"


def issues():
    return [i for i in ir.ISSUES if i[1] == "alt_sensor_no_defrost_guard"]


async def normal_sensor():
    """A sensor without an offset is a normal outdoor sensor (#118): no guard, never switched, until an offset is seen."""
    ir.ISSUES.clear()
    for model in ("MDC05J3E5", "UDZ05KE5"):                # also a Model without a known deice line
        hass, c = coord(page_of(mine), model=model)
        c.settings.update(alt_offset_k=0.0, alt_slope=0.0)
        assert await c.defrost_guard.async_use_alt_gate() is None and c.defrost_guard.guard["status"] == "normal"
        c.settings["use_alt"] = True
        hass.states.set("switch.alt", "on")
        await c.defrost_guard.async_guard_periodic("daily check")
        assert c.settings["use_alt"] and not hass.services.calls and not issues() and not c.defrost_guard._rules_get.urls
        r, _ = c.defrost_guard.guard_rules()
        assert not r.has_guard and "setaltexternalsensor" not in r.text.lower() and HR.check(r.text, r).ok
    # its fallback leaves the sensor on; installed rules that switch it off are as good for the other checks
    v, _ = HR.fallback_values("MDC05J3E5", 0.0, 0.0)
    a, b = (HR.generate(v, 94, 48.0, None, 45, mode_normal=4, guard=False, alt_back=x) for x in (True, False))
    assert "@SetAltExternalSensor" in a.text and "@SetAltExternalSensor" not in b.text and a.marker == b.marker
    assert HR.mode_fallback(a.text, b) is None and HR.mode_fallback(b.text, a) is None
    # an offset is seen while it is on: the guard is asked for, and without it the boost and the sensor go off
    hass, c = coord(page_of(mine))
    c.settings.update(alt_offset_k=0.0, alt_slope=0.0, use_alt=True)
    hass.states.set("switch.alt", "on")
    for h in range(5):
        for k in range(60):
            c.alt_offset.sample(3600.0 * (1000 + h) + 60 * k, "on", -4.0, 2.0)
    assert c.live.alt_boost() and c.live.alt_params()[2] == "learned"
    await c.defrost_guard.async_guard_periodic("offset or slope changed")
    assert not c.settings["use_alt"] and issues() and hass.services.calls[-1] == ("switch", "turn_off", {"entity_id": "switch.alt"})
    assert c.defrost_guard.guard_rules()[0].has_guard          # the rules to install hold the guard
    # the old default, stored with the boost off, said nothing about the sensor: dropped once
    K = sys.modules["wpo.const"]
    old = {"settings": {"alt_offset_k": -6.0, "alt_slope": -0.16, "use_alt": False, "min_on": 60}}
    new = K.forget_alt_default(old)
    assert new["settings"] == {"alt_offset_k": 0.0, "alt_slope": 0.0, "use_alt": False, "min_on": 60} and K.forget_alt_default(new) is None
    for keep in ({"use_alt": True}, {"alt_offset_k": -5.0}):
        st = {**old["settings"], **keep}
        assert K.forget_alt_default({"settings": st})["settings"] == st


async def gate():
    # missing: refused, the repair issue with the rules to paste
    ir.ISSUES.clear(); ir.DELETED.clear()
    hass, c = coord(page_of(mine))
    msg = await c.defrost_guard.async_use_alt_gate()
    assert msg and "stays off" in msg and "no defrost guard" in msg and "Paste" in msg, msg
    assert c.defrost_guard.guard["status"] == "missing" and c.defrost_guard._rules_get.urls == ["http://192.0.2.10/rules"]
    ph = issues()[-1][2]["translation_placeholders"]
    assert ph["status"] == "missing" and "on deice then" in ph["rules"] and c.defrost_guard._guard_rules.marker in ph["rules"]
    assert not c.settings["use_alt"]
    # ok: allowed, the issue cleared; the rules HeishaOpt wants come from the coordinator's own values
    want, _ = c.defrost_guard.guard_rules()
    c.defrost_guard._rules_get.page = page_of(mine + "\n" + want.text)
    assert await c.defrost_guard.async_use_alt_gate() is None and c.defrost_guard.guard["status"] == "ok"
    assert ("wp_optimizer", "alt_sensor_no_defrost_guard") in ir.DELETED
    info = c.defrost_guard.guard_info()
    assert info["status"] == "ok" and info["rules_found"] == want.marker and info["heishamon"] == "http://192.0.2.10"
    c.settings["use_alt"] = True                       # (what the switch does once it is allowed)
    assert c.defrost_guard.guard_panel()["rules"] == want.text
    # outdated after an offset change
    c.settings["alt_offset_k"] = -5.0
    msg = await c.defrost_guard.async_use_alt_gate()
    assert c.defrost_guard.guard["status"] == "outdated" and "offset in the rules -6 K, in HeishaOpt -5 K" in msg, msg
    # unreachable, no address, a Model without a deice line
    hass, c = coord(exc=OSError("Connection refused"))
    msg = await c.defrost_guard.async_use_alt_gate()
    assert c.defrost_guard.guard["status"] == "unreachable" and "could not be read" in msg and "192.0.2.10" in msg, msg
    hass, c = coord(exc=asyncio.TimeoutError())
    assert await c.defrost_guard.async_use_alt_gate() and c.defrost_guard.guard["status"] == "unreachable"
    hass, c = coord(page_of(""), host="http://admin:secret@192.0.2.10/")
    await c.defrost_guard.async_guard_check("test")
    assert "secret" not in str(c.defrost_guard.guard_info()) and c.defrost_guard._rules_get.urls == ["http://admin:secret@192.0.2.10/rules"]
    hass, c = coord(page_of(""), host=None)
    msg = await c.defrost_guard.async_use_alt_gate()
    assert c.defrost_guard.guard["status"] == "unknown" and "address" in msg and not c.defrost_guard._rules_get.urls, msg
    hass, c = coord(page_of(""), model="WXG09ME5")
    msg = await c.defrost_guard.async_use_alt_gate()
    assert c.defrost_guard.guard["status"] == "unavailable" and "not known" in msg and not c.defrost_guard._rules_get.urls, msg   # not in the catalogue
    assert issues()[-1][2]["translation_placeholders"]["rules"] == ""
    print("gate: refused on missing / outdated / unreachable / no address / no deice line; allowed with the guard")

    # while on: the guard disappears → the boost off, HeishaMon's alternative sensor back, the repair issue
    hass, c = coord()
    want, _ = c.defrost_guard.guard_rules(guard=True)
    c.defrost_guard._rules_get.page = page_of(want.text)
    c.settings["use_alt"] = True
    hass.states.set("switch.alt", "on")
    await c.defrost_guard.async_guard_periodic("daily check")
    assert c.settings["use_alt"] and not hass.services.calls and c.defrost_guard.guard["status"] == "ok"
    c.defrost_guard._rules_get.page = page_of(mine)
    ir.ISSUES.clear()
    await c.defrost_guard.async_guard_periodic("daily check")
    assert not c.settings["use_alt"] and hass.services.calls[-1] == ("switch", "turn_off", {"entity_id": "switch.alt"})
    assert c.defrost_guard.guard["status"] == "missing" and issues() and c.defrost_guard.guard_info()["boost_switched_off"]["why"].startswith("daily check")
    assert c.heishamon.writes_info()["per_item"].get("alt") == 1
    n = len(hass.services.calls)
    await c.defrost_guard.async_guard_periodic("daily check")                          # off: nothing more
    assert len(hass.services.calls) == n
    # unreachable while on: a warning and a retry; off after 3 failed checks in a row; one success resets the count
    hass, c = coord(exc=OSError("timeout"))
    c.settings["use_alt"] = True
    hass.states.set("switch.alt", "on")
    ir.ISSUES.clear()
    for k in (1, 2):
        await c.defrost_guard.async_guard_periodic("retry")
        assert c.settings["use_alt"] and c.defrost_guard.guard["fails"] == k and not hass.services.calls
        assert issues()[-1][2]["severity"] == "warning"
    want, _ = c.defrost_guard.guard_rules()
    c.defrost_guard._rules_get.exc, c.defrost_guard._rules_get.page = None, page_of(want.text)
    await c.defrost_guard.async_guard_periodic("retry")
    assert c.defrost_guard.guard["fails"] == 0 and c.settings["use_alt"]
    c.defrost_guard._rules_get.exc = OSError("timeout")
    for k in (1, 2, 3):
        await c.defrost_guard.async_guard_periodic("retry")
    assert not c.settings["use_alt"] and hass.services.calls[-1][1] == "turn_off" and "3 times" in c.defrost_guard.guard["boost_off"]["why"]
    assert issues()[-1][2]["severity"] == "error"
    # an alternative sensor that is a binary sensor (read-only): only the setting goes off
    hass, c = coord(page_of(mine))
    c._sources["alt_sensor"] = "binary_sensor.alt"
    hass.states.set("binary_sensor.alt", "on")
    c.settings["use_alt"] = True
    await c.defrost_guard.async_guard_periodic("start-up")
    assert not c.settings["use_alt"] and not hass.services.calls
    # the offset changed while on: checked again shortly (a timer); off: nothing
    hass, c = coord(page_of(mine))
    c.settings["use_alt"] = True
    c.set_setting("alt_offset_k", -5.5)
    assert c.defrost_guard._guard_soon is not None
    c.settings["use_alt"] = False
    c.defrost_guard._guard_soon = None
    c.set_setting("alt_slope", -0.1)
    assert c.defrost_guard._guard_soon is None
    # start(): the start-up and daily checks are scheduled (and cancelled on stop)
    n = len(c._unsubs)
    c.defrost_guard.guard_start()
    assert len(c._unsubs) == n + 3
    print("while on: off when the guard disappears, unreachable only after 3 checks in a row")


asyncio.run(normal_sensor())
asyncio.run(gate())


# ---- the guard is only in the rules with the boost (owner, 25 Dec 2026): without it the fallback alone, for every Model (#126)
async def optional():
    names = lambda t: [n for n, _b in HR._blocks(HR.tokens(t))[0]]
    for model in ("MDC05J3E5", "UDZ05KE5", "WDG07LE5"):
        hass, c = coord(page_of(""), model=model)
        r, why = c.defrost_guard.guard_rules()
        assert r is not None and why is None, (model, why)
        n = names(r.text)
        assert "deice" not in n and "@defrosting_state" not in n and "@setforcedefrost" not in r.text.lower(), n
        assert {"system#boot", "timer=91", "timer=92", "timer=93", "curvetarget", "@z1_heat_request_temp"} <= set(n), n
        assert HR.MARKER.match(n[0]) and HR.check(r.text, r).ok and HR.curve_fallback(r.text, r) is None
        assert c.defrost_guard.guard_panel()["rules"] == r.text
    # a K has no guard: the boost stays refused, and its rules stay the fallback
    hass, c = coord(page_of(""), model="UDZ05KE5")
    assert "not known" in await c.defrost_guard.async_use_alt_gate() and c.defrost_guard.guard["status"] == "unavailable"
    assert "deice" not in names(c.defrost_guard.guard_rules()[0].text)
    # a J: the refused boost asks for the rules with the guard (to paste or install), then it is allowed
    hass, c = coord(model="MDC05J3E5")
    plain, _ = c.defrost_guard.guard_rules()
    c.defrost_guard._rules_get.page = page_of(plain.text)
    msg = await c.defrost_guard.async_use_alt_gate()
    assert c.defrost_guard.guard["status"] == "outdated" and "'on deice' is missing" in msg, msg
    full, _ = c.defrost_guard.guard_rules()
    assert "deice" in names(full.text) and full.marker != plain.marker and c.defrost_guard.guard_panel()["rules"] == full.text
    c.defrost_guard._rules_get.page = page_of(full.text)
    assert await c.defrost_guard.async_use_alt_gate() is None
    # rules from before, with the guard, are as good without the boost: another offset or slope in them too
    want, _ = c.defrost_guard.guard_rules()
    assert not want.has_guard and HR.check(full.text, want).ok, HR.check(full.text, want).text()
    v, _ = HR.guard_values("MDC05J3E5", J, -5.0, -0.1)
    assert HR.check(HR.generate(v, 94).text, want).ok
    # ... but not none, an edited fallback, or an old version
    assert HR.check(mine, want).status == "missing" and "fallback" in HR.check(mine, want).text()
    assert HR.check(plain.text.replace("#quiet = #quiet + 1", "#quiet = #quiet + 2"), want).status == "outdated"
    assert HR.check(plain.text.replace("#quietLimit = 180", "#quietLimit = 999"), want).status == "outdated"
    assert HR.check(plain.text.replace("heishaopt_r%d_" % HR.VERSION, "heishaopt_r%d_" % (HR.VERSION - 1)), want).status == "outdated"
    # the marker does not change with the alternative sensor's line: nothing to install again
    c.settings["alt_offset_k"] = -4.0
    assert c.defrost_guard.guard_rules()[0].marker == want.marker
    # DHW only between runs: its step counts in both
    a = HR.generate(HR.fallback_values("MDC05J3E5", -6.0, -0.16)[0], 94, 48.0, None, 45, mode_normal=4, guard=False)
    b = HR.generate(HR.guard_values("MDC05J3E5", J, -6.0, -0.16)[0], 94, 48.0, None, 45, mode_normal=4)
    assert all(HR.mode_fallback(x.text, y) is None for x in (a, b) for y in (a, b))
    print("the guard only with the boost; the fallback for every Model; rules from before stay good")


asyncio.run(optional())


# ---- the switch: refused with a HomeAssistantError, stays off
def _mod(name, **kw):
    m = sys.modules.get(name) or types.ModuleType(name)
    m.__dict__.update(kw); sys.modules[name] = m; return m


class HomeAssistantError(Exception):
    pass


class _Entity:
    pass


_mod("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
_mod("homeassistant.helpers.device_registry", DeviceInfo=dict)
_mod("homeassistant.helpers.entity", Entity=_Entity)
_mod("homeassistant.helpers.restore_state", RestoreEntity=type("RestoreEntity", (), {}))
_mod("homeassistant.components.switch", SwitchEntity=type("SwitchEntity", (), {}))
_mod("homeassistant.const", EntityCategory=types.SimpleNamespace(CONFIG="config", DIAGNOSTIC="diagnostic"))
SW = importlib.import_module("wpo.switch")


async def switch():
    hass, c = coord(page_of(mine))
    s = SW.WpoSwitch(c, "use_alt", "Use alt", False, "mdi:x")
    s.async_write_ha_state = lambda: None
    try:
        await s.async_turn_on()
    except HomeAssistantError as err:
        assert "stays off" in str(err)
    else:
        raise AssertionError("not refused")
    assert not c.settings["use_alt"] and not s.is_on
    want, _ = c.defrost_guard.guard_rules()
    c.defrost_guard._rules_get.page = page_of(want.text)
    await s.async_turn_on()
    assert c.settings["use_alt"]
    other = SW.WpoSwitch(c, "control_alt", "Steer alt", False, "mdi:x")
    other.async_write_ha_state = lambda: None
    n = len(c.defrost_guard._rules_get.urls)
    await other.async_turn_on()
    assert c.settings["control_alt"] and len(c.defrost_guard._rules_get.urls) == n          # only use_alt is gated


asyncio.run(switch())
print("switch: refused without the guard, on with it")
print("defrost guard tests ok")
