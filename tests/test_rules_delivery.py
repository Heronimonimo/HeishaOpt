"""HeishaOpt's rules on HeishaMon (heatpump/rules_delivery.py) against a fake HeishaMon (no network): what is there (empty,
HeishaOpt's own older rules, other rules), the conflict check (other blocks writing steered commands), the install
(backup into the config dir with a timestamp, POST, read-back, a parse failure that keeps the old rules), and the
Configure steps: only after the opt-in tick and a confirmation, other rules: back up and overwrite or do nothing."""
import asyncio, importlib, os, sys, tempfile, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import flow_stub
flow_stub.install()
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
if "wpo" not in sys.modules:
    pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
HR = importlib.import_module("wpo.heatpump.heishamon_rules")
RD = importlib.import_module("wpo.heatpump.rules_delivery")
asyncio.set_event_loop(asyncio.new_event_loop())
run = lambda c: asyncio.get_event_loop().run_until_complete(c)

COND = {"pipe_line_c": [[-20, -26], [5, -6]], "min_heating_min": 35, "pipe_below_min": 3}
v, why = HR.guard_values("MDC05J3E5", COND, -6.0, -0.16)
assert why is None, why
want = HR.generate(v, user_duty=94)
old = HR.generate({**v, "offset": -5.0}, user_duty=94)            # HeishaOpt's rules for other values (older)
assert old.marker != want.marker
MINE = "on timer=10 then\n   @SetZ1HeatRequestTemperature = 30;\n   @SetDHWTemp = 50;\nend\n\non @Outside_Temp then\n   #x = 1;\nend\n"

# ---- what is there
a = RD.analyse("", want)
assert a["kind"] == "empty" and not a["conflicts"] and a["status"] == "missing"
a = RD.analyse(old.text, want)
assert a["kind"] == "own" and a["markers"] == [old.marker] and a["status"] == "outdated" and not a["conflicts"]
a = RD.analyse(want.text, want)
assert a["kind"] == "own" and a["current"] and a["status"] == "ok"
a = RD.analyse(old.text + "\n" + MINE, want)
assert a["kind"] == "other" and a["foreign"] == ["timer=10", "@outside_temp"], a["foreign"]
assert a["conflicts"] == [{"block": "timer=10", "writes": ["water target"]}], a["conflicts"]   # SetDHWTemp: not steered
a = RD.analyse(MINE, want)                                          # no version block: nothing there is HeishaOpt's
assert a["kind"] == "other" and a["status"] == "missing"
assert "`on timer=10`: writes water target" in RD.conflict_text(a["conflicts"])
print("analyse ok")


# ---- a fake HeishaMon: /saverules keeps the old rules when the new ones do not parse (HeishaMon.ino case -4)
class FakeHM:
    def __init__(self, rules="", parses=True):
        self.rules, self.parses, self.saved = rules, parses, []

    async def read(self):
        return self.rules

    async def save(self, text):
        self.saved.append(text)
        if self.parses:
            self.rules = text

    async def topic_base(self):
        return None


class Hass:
    def __init__(self, d):
        self.config = types.SimpleNamespace(path=lambda *p: os.path.join(d, *p))

    async def async_add_executor_job(self, f, *a):
        return f(*a)


async def nosleep(_s):
    return None

tmp = tempfile.mkdtemp()
hass = Hass(tmp)
hm = FakeHM(old.text + MINE)
res = run(RD.install(hass, hm, want.text, hm.rules, want, sleep=nosleep))
assert res["ok"] and hm.saved == [want.text] and res["readback"] == "the same as sent", res
assert os.path.basename(res["backup"]).startswith("heishamon_rules_backup_") and res["backup"].startswith(tmp)
assert open(res["backup"], encoding="utf-8").read() == old.text + MINE           # the backup is what was there
hm = FakeHM("", parses=True)
res = run(RD.install(hass, hm, want.text, "", want, sleep=nosleep))
assert res["ok"] and res["backup"] is None                                         # nothing there: no backup
hm = FakeHM(old.text, parses=False)
res = run(RD.install(hass, hm, want.text, old.text, want, sleep=nosleep))
assert not res["ok"] and "kept other rules" in res["why"] and "different" in res["readback"], res
assert "Problem:" in RD.result_text(res)
print("install ok")


# ---- Configure → HeishaMon rules
class Coord:
    def __init__(self, hm, mode="on"):
        self.settings, self.hm, self.checked = {"mode": mode}, hm, []
        self.rules_state = {"status": "outdated"}

    def steering_live(self):
        return self.settings.get("mode") == "on"

    def guard_rules(self):
        return want, None

    def heishamon_host(self):
        return "http://192.0.2.10", "test"

    def rules_client(self, base):
        return self.hm

    async def async_rules_check(self, why):
        self.checked.append(why)


CF = importlib.import_module("wpo.config_flow")


def options(coord):
    of = CF.WpoOptionsFlow()
    of.hass = hass
    hass.async_create_task = lambda c: asyncio.ensure_future(c)
    of.config_entry = types.SimpleNamespace(options={"room": "sensor.r"}, runtime_data=coord)
    of._rules_sleep = nosleep
    return of

hm = FakeHM(old.text)
of = options(Coord(hm))
r = run(of.async_step_rules())
assert r["step_id"] == "rules" and want.marker in r["description_placeholders"]["rules"] and not hm.saved
r = run(of.async_step_rules({"install": False}))                                  # only copied: nothing sent
assert r["type"] == "create_entry" and not hm.saved
r = run(of.async_step_rules({"install": True}))
assert r["step_id"] == "rules_confirm" and old.marker in r["description_placeholders"]["what"], r
r = run(of.async_step_rules_confirm({"confirm": False}))
assert r["type"] == "abort" and r["reason"] == "rules_untouched" and not hm.saved
of = options(Coord(hm))
run(of.async_step_rules({"install": True}))
r = run(of.async_step_rules_confirm({"confirm": True}))
run(asyncio.sleep(0))
assert r["reason"] == "rules_installed" and hm.saved == [want.text] and of._coord().checked == ["after the install"], r
# other rules: back up and overwrite, or do nothing
hm = FakeHM(MINE)
of = options(Coord(hm))
r = run(of.async_step_rules({"install": True}))
assert r["type"] == "menu" and r["menu_options"] == ["rules_overwrite", "rules_keep"] and "timer=10" in r["description_placeholders"]["blocks"]
assert run(of.async_step_rules_keep())["reason"] == "rules_untouched" and not hm.saved
r = run(of.async_step_rules_overwrite())
assert r["step_id"] == "rules_overwrite" and "backed up" in r["description_placeholders"]["what"]
r = run(of.async_step_rules_overwrite({"confirm": True}))
assert r["reason"] == "rules_installed" and hm.rules == want.text and "heishamon_rules_backup_" in r["description_placeholders"]["result"]
# not in mode on: refused (the fallback steers)
of = options(Coord(FakeHM(""), mode="shadow"))
r = run(of.async_step_rules({"install": True}))
assert r["errors"] == {"base": "rules_mode_on"}
print("configure ok")

# ---- the read-only check (after a start, daily): repairs for out of date and conflicts; nothing is written
IR = types.SimpleNamespace(issues={}, IssueSeverity=types.SimpleNamespace(WARNING="warning", ERROR="error"))
IR.async_create_issue = lambda h, d, i, **k: IR.issues.__setitem__(i, k)
IR.async_delete_issue = lambda h, d, i: IR.issues.pop(i, None)
sys.modules["homeassistant.helpers.issue_registry"] = IR
sys.modules["homeassistant.helpers"].issue_registry = IR


class Checker(RD.RulesCheckMixin):
    def __init__(self, hm, use_alt=False):
        self.hass, self.settings, self.hm = hass, {"use_alt": use_alt, "mode": "on"}, hm
        self._rules_client_factory = lambda h, base: self.hm

    def guard_rules(self):
        return want, None

    def heishamon_host(self):
        return "http://192.0.2.10", "test"

hm = FakeHM(old.text + MINE)
c = Checker(hm)
st = run(c.async_rules_check("daily check"))
assert set(IR.issues) == {"heishamon_rules_outdated", "heishamon_rules_conflict"}, IR.issues
assert "timer=10" in IR.issues["heishamon_rules_conflict"]["translation_placeholders"]["blocks"]
assert IR.issues["heishamon_rules_outdated"]["translation_placeholders"]["marker"] == want.marker and not hm.saved
c.settings["use_alt"] = True                         # boost on: heatpump/defrost_guard.py raises its own issue
run(c.async_rules_check("daily check"))
assert "heishamon_rules_outdated" not in IR.issues
hm.rules = want.text
run(c.async_rules_check("daily check"))
assert not IR.issues and c.rules_state["status"] == "ok"


class Down(FakeHM):
    async def read(self):
        raise OSError("timeout")
c = Checker(Down())
assert run(c.async_rules_check("daily check"))["status"] == "unreachable" and not IR.issues
print("read-only check ok")
print("rules delivery tests ok")
