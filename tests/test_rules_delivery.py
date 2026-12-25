"""HeishaOpt's rules on HeishaMon (heatpump/rules_delivery.py) against a fake HeishaMon (no network): what is there (empty,
HeishaOpt's own older rules, other rules), the conflict check (other blocks writing steered commands), the install
(backup into the config dir with a timestamp, POST, read-back, a parse failure that keeps the old rules), and the
panel's actions (Settings → Advanced): view, check (nothing written), install only after the confirmation, other rules only
with overwrite (backed up first), only in mode on."""
import asyncio, importlib, os, sys, tempfile, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from parts_stub import flat  # noqa: E402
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
# the fallback with another heating curve: out of date, though the defrost guard matches (#52)
a = RD.analyse(HR.generate(v, user_duty=94, curve=[(0, 28)]).text, HR.generate(v, user_duty=94, curve=[(0, 35)]))
assert a["kind"] == "own" and a["status"] == "outdated" and not a["current"] and a["reason"] == a["curve"] and "28 °C water" in a["curve"], a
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


# ---- the panel's HeishaMon rules (Settings → Advanced)
class Coord:
    def __init__(self, hm, mode="on"):
        flat(self)
        self.settings, self.hm, self.checked = {"mode": mode}, hm, []
        self.rules = types.SimpleNamespace(state={"status": "outdated"}, client=lambda base: self.hm,
                                           check=self._check)

    def steering_live(self):
        return self.settings.get("mode") == "on"

    def guard_rules(self):
        return want, None

    def heishamon_host(self):
        return "http://192.0.2.10", "test"

    async def _check(self, why):
        self.checked.append(why)


hass.async_create_task = lambda c: asyncio.ensure_future(c)
pr = lambda coord, action, overwrite=False: run(RD.panel_rules(hass, coord, action, overwrite=overwrite, sleep=nosleep))
hm = FakeHM(old.text)
co = Coord(hm)
r, err = pr(co, "view")
assert err is None and r["marker"] == want.marker and r["rules"] == want.text and r["state"] == "outdated" and r["mode_on"]
r, err = pr(co, "check")                                                         # read only: nothing sent
assert err is None and r["kind"] == "own" and old.marker in r["what"] and not hm.saved, r
r, err = pr(co, "install")
run(asyncio.sleep(0))
assert err is None and r["ok"] and hm.saved == [want.text] and co.checked == ["after the install"], r
# other rules: refused without overwrite; with it backed up and overwritten
hm = FakeHM(MINE)
co = Coord(hm)
r, err = pr(co, "check")
assert r["kind"] == "other" and "timer=10" in ", ".join(r["foreign"]) and "backs them up" in r["what"], r
r, err = pr(co, "install")
assert r is None and "overwriting" in err and not hm.saved
r, err = pr(co, "install", overwrite=True)
assert r["ok"] and hm.rules == want.text and "heishamon_rules_backup_" in r["result"], r
# not in mode on: refused (the fallback steers); not running: refused; viewing works in any mode
co = Coord(FakeHM(""), mode="shadow")
assert pr(co, "install")[1] == RD.MODE_ON and pr(co, "check")[1] == RD.MODE_ON and pr(co, "view")[1] is None
assert "not running" in pr(None, "view")[1]
# zone 1 on a room thermostat: refused too (the fallback would write a water temperature as the room temperature)
hm = FakeHM(""); co = Coord(hm); co.live = types.SimpleNamespace(zone1="room")
assert pr(co, "install")[1] == RD.ROOM_THERMOSTAT and not hm.saved and pr(co, "view")[1] is None
print("panel ok")

# ---- every text above is one the panel can translate (heishaopt-panel.js MSG_FIXED / MSG_PAT): a changed text here
# would show in English again
import re  # noqa: E402
js = open(os.path.join(HERE, "..", "custom_components", "wp_optimizer", "frontend", "heishaopt-panel.js"), encoding="utf-8").read()
fixed = {x.replace("\\'", "'") for x in re.findall(r"'((?:[^'\\\n]|\\.)*)'", js.split("const MSG_FIXED = [")[1].split("];")[0])}
pats = [re.compile(x) for x in re.findall(r"^    \[/(.*)/, '", js.split("const MSG_PAT = [")[1].split("\n  ];")[0], re.M)]
known = lambda s: s in fixed or any(p.match(s) for p in pats)
shown = [RD.MODE_ON, RD.ROOM_THERMOSTAT, pr(None, "view")[1], pr(Coord(FakeHM(MINE)), "install")[1]]
shown += [RD.what_text(RD.analyse(x, want), want) for x in ("", old.text, MINE)]
for state in ("1", "0", None):
    for back in ("the same as sent", "different from what was sent"):
        shown += [x[2:] for x in RD.result_text({"readback": back, "rules_state": state, "backup": "/config/b.txt", "why": "x"}).split("\n")]
src = open(RD.__file__, encoding="utf-8").read()
shown += ["".join(re.findall(r'"([^"]*)"', x)) for x in re.findall(r'out\["why"\] = (\((?:.|\n)*?"\)|"[^"]*")', src)]
shown += ["".join(re.findall(r'"([^"]*)"', x)) for x in re.findall(r'return None, (\((?:.|\n)*?"\)|"[^"]*")', src)]
missing = [x for x in shown if not known(x)]
assert not missing and len(shown) > 20, missing
print("panel texts translatable")

# ---- the read-only check (after a start, daily): repairs for out of date and conflicts; nothing is written
IR = types.SimpleNamespace(issues={}, IssueSeverity=types.SimpleNamespace(WARNING="warning", ERROR="error"))
IR.async_create_issue = lambda h, d, i, **k: IR.issues.__setitem__(i, k)
IR.async_delete_issue = lambda h, d, i: IR.issues.pop(i, None)
sys.modules["homeassistant.helpers.issue_registry"] = IR
sys.modules["homeassistant.helpers"].issue_registry = IR


def Checker(hm, use_alt=False):
    return RD.RulesCheck(hass, {"use_alt": use_alt, "mode": "on"}, lambda: (want, None),
                         lambda: ("http://192.0.2.10", "test"), client_factory=lambda h, base: hm)

hm = FakeHM(old.text + MINE)
c = Checker(hm)
st = run(c.check("daily check"))
assert set(IR.issues) == {"heishamon_rules_outdated", "heishamon_rules_conflict"}, IR.issues
assert "timer=10" in IR.issues["heishamon_rules_conflict"]["translation_placeholders"]["blocks"]
assert IR.issues["heishamon_rules_outdated"]["translation_placeholders"]["marker"] == want.marker and not hm.saved
c.settings["use_alt"] = True                         # boost on: heatpump/defrost_guard.py raises its own issue
run(c.check("daily check"))
assert "heishamon_rules_outdated" not in IR.issues
hm.rules = want.text
run(c.check("daily check"))
assert not IR.issues and c.state["status"] == "ok"


class Down(FakeHM):
    async def read(self):
        raise OSError("timeout")
c = Checker(Down())
assert run(c.check("daily check"))["status"] == "unreachable" and not IR.issues
print("read-only check ok")

# ---- no safety net: steering without HeishaOpt's rules warns once, at the user's own risk
IR.issues.clear()
timers = []
EV = sys.modules.setdefault("homeassistant.helpers.event", types.ModuleType("homeassistant.helpers.event"))
EV.async_call_later = lambda h, s, f: (timers.append([s, f]), lambda: timers.clear())[1]
hm = FakeHM(MINE.replace("@SetZ1HeatRequestTemperature = 30;", ""))      # rules of the user's own, none of HeishaOpt's
c = Checker(hm)
run(c.check("start-up"))
assert "no_safety_net" not in IR.issues                                   # shadow: nothing to warn about
c.mode_tick(True)
c.mode_tick(True)                                                         # every tick: one timer
assert [x[0] for x in timers] == [RD.NO_NET_DELAY_S] and "no_safety_net" not in IR.issues      # time to install them
run(timers[0][1]())
assert IR.issues["no_safety_net"]["is_fixable"] and "data" not in IR.issues["no_safety_net"]
c.mode_tick(False)
assert "no_safety_net" not in IR.issues                                   # shadow again: gone
timers.clear()
c.mode_tick(True)
c.mode_tick(False)
assert not timers                                                         # off before the delay: not checked
c.mode_tick(True)
c.no_net_ack = True                                                       # confirmed (repairs.py): not raised again
run(c.check("daily check"))
assert "no_safety_net" not in IR.issues and c.no_net_ack
hm.rules = old.text                                                       # HeishaOpt's rules, an older version: a net
run(c.check("daily check"))
assert "no_safety_net" not in IR.issues and not c.no_net_ack
hm.rules = ""                                                             # gone later: warned again
run(c.check("daily check"))
assert "no_safety_net" in IR.issues
c.client = lambda host: Down()                                            # unreachable: not known, so nothing changes
run(c.check("daily check"))
assert "no_safety_net" in IR.issues
print("no safety net ok")
print("rules delivery tests ok")
