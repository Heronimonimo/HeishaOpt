"""The integration's English messages the panel shows, in the panel's languages: the patterns of heishaopt-panel.js (MSG_PAT)
and its fixed texts catch messages as they really come (diagnostics of 24-25 Dec 2026), with nothing left in English.
Run: python tests/test_panel_messages.py"""
import json
import os
import re

FE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer", "frontend")
JS = open(os.path.join(FE, "heishaopt-panel.js"), encoding="utf-8").read()
body = JS[JS.index("const MSG_PAT = ["):JS.index("const msgT = (m) =>")]
unq = lambda t: re.sub(r"\\(.)", r"\1", t)
PATS = [(re.compile(m[1]), unq(m[2])) for m in re.finditer(r"^\s*\[/(.+)/, '((?:[^'\\]|\\.)*)'\]", body, re.M)]
assert len(PATS) > 80, len(PATS)


def msg(m, d):
    for rx, tpl in PATS:
        x = rx.search(m)
        if x:
            assert tpl in d, tpl
            return re.sub(r"@(\d)", lambda k: msg(x[int(k[1])], d), d[tpl])
    return d.get(m, m)


STEER = ["planned off", "minimum load: just below outlet", "start: outlet + boost", "start: outlet + boost (kept within 1 K)",
         "min off time: 13 min more off: planned off", "min on time: 4 min more at minimum load: minimum load: just below outlet",
         "start ramp: at the outlet's hold (lowering to minimum: -3.50 K until the next check (finding the check clock): 25)",
         "rising to 24 Hz: +1.50 K at the check (expect +1 Hz)", "holding 24 Hz", "lowering to minimum: next check in 47 s",
         "lowering to minimum: next check in 12 s (aim kept)", "holding minimum: the heat pump goes no lower than 20 Hz now",
         "planned flow 31.5 (early for 08:00)", "holding 24 Hz (no target fits); pulled back to -1.50 K (the outlet fell fast)",
         "stepping down to planned flow 30", "power limit 800 W: below the minimum load's 900 W, off: planned off"]
LOG = ["heartbeat: unchanged for 120 min (the HeishaMon fallback rules wait for 180 min)", "switch off (planned off)", "switch on",
       "changed by someone else to 28.0: paused for 60 min", "shows 33.0, an earlier value of ours (not someone else: not paused)",
       "set to 35 by the fallback rules (not paused)", "set again: the heat pump did not get it", "backup heater blocked", "no valid plan: fallback target",
       "Heater on outdoor temp (try 3: not taken by the heat pump, the next try in 24 h)"]
DAYS = ["only 0 % of the day measured", "model and meter disagree (measured ÷ modelled electricity 1.79)", "no price for 13:00",
        "too little heating outside hot water to check the model", "the second heat source ran (not compared)"]
FIT = ["water and house fitted together: store 0.33 kWh/K, resistance 0.60 K/kW, emitters U 0.081 at n 1.50, delay 0.6 h",
       "water loop on 8 days of 5-minute statistics", "heating water 0.24 kWh/K from 114.1 h of heating (water error 1.58 → 0.42 K)",
       "emitters U 0.26443 at n 1.2 (fitted, ± 0.05 (leave one day out); else the last certain fit)",
       "emitters U 0.14474 at n 1.2 (1.2 until fitted; fitted n 1.3 not used: ± 0.13 > 0.1; else the start value)",
       "heat measured with house heat power (605 h), before that HeishaMon × 1.026 (ratio from 550 h with both)",
       "water temperatures corrected by +2.13 K in 9600 h (sensor offset)", "flow, water and heat from the heat meter in 3894 h",
       "flow corrected for the flow sensor's zero in 2153 h (now 0.79 l/min)", "weather from Open-Meteo's history in 2259 of 9600 h",
       "drop after the heat stops 0.00 K from 41 off blocks in 7.0 d of 5-minute data (error 0.1 → 0.1 K)",
       "air at the unit: too few hours, the values in use are kept", "tank model: 11 Tank runs in 11 days",
       "start profile: 0 clean starts in the 5-minute data (need 3)"]
ENGLISH = re.compile(r"\b(the|until|outlet|below|stepping|holding|rising|lowering|planned|fitted|hours|measured|unchanged)\b")
for lang in ("nl", "de", "fr", "pl", "da"):
    d = json.load(open(os.path.join(FE, "i18n", lang + ".json"), encoding="utf-8"))
    for m in STEER + LOG + DAYS + FIT:
        t = msg(m, d)
        assert t != m and not ENGLISH.search(t) and "@" not in t, (lang, m, t)
assert "fitT(f().message)" in JS and "msgT(d.reason)" in JS and "msgT(p.attr('water_target').reason" in JS
print("panel messages ok")
