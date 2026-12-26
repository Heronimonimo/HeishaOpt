"""The HeishaMon rules HeishaOpt generates, and the check whether HeishaMon runs them.
 The alternative-sensor boost (HeishaOpt switches HeishaMon's alternative outdoor sensor on, so the unit reads 4-7 K
colder and allows a higher compressor frequency) makes the heat pump judge its defrosts at the lowered reading: they
come late. The safety lives on HeishaMon itself, in its rules engine: the **defrost guard** evaluates the Model's deice
condition from the service manual (the manifest's ``deice``, models/unit_map.py) on the real outdoor temperature behind
the lowered reading ((reading - offset) / (1 + slope)) and forces a defrost (@SetForceDefrost); a dead-man fallback puts
the alternative sensor back and follows HeishaOpt's heating curve (its points are in the rules: in direct mode the heat
pump's own curve values hold the water target, #52) when HeishaOpt falls silent (and, with a tank, sets the Normal tank
target back: *Plan hot water* may have left the Tank floor). HeishaOpt never steers defrosts.

A sensor without an offset is a normal outdoor sensor (models/alt_offset.py): no guard, and the fallback leaves it on.

The guard is only in the rules when the boost is wanted (owner, 25 Dec 2026; generate's ``guard``): without the boost
they hold the fallback alone, so a Model without a known deice line (the K, #126) has its fallback too. Rules with the
guard are as good without the boost: the guard acts only while the alternative sensor is on.

* ``generate``: the rules text (template v1 of 9 Dec 2026) with this Model's deice values and the user's offset and
  slope, headed by a version block ``on heishaopt_r<version>_<hash> then`` (HeishaMon's rules have no comments; an
  uncalled function is the marker). The hash covers the defrost guard only (``GUARD_BLOCKS`` and the guard's lines
  in System#Boot), so a change of the dead-man values does not make the guard "outdated".
* ``check``: given the rules text read from HeishaMon, ``ok`` (the guard as generated now), ``outdated`` (a guard,
  but for other values, another template version, edited or incomplete) or ``missing``. Robust to whitespace, line
  breaks, keyword and topic case, number spelling (-6 / -6.0), ``//`` comments and other rules around it.
* ``extract_rules``: the rules text from HeishaMon's ``GET /rules`` page. HeishaMon has no plain-text endpoint: the
  page sends /rules.txt as it is inside the editor element (4.3+: ``<div id='rules' contenteditable>``, before:
  ``<textarea name="rules">``), unescaped (HeishaMon.ino route 160, webfunctions.cpp showRules).

Pure Python: no Home Assistant imports (heatpump/defrost_guard.py does the fetching and the repairs)."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import html
import re
from urllib.parse import urlsplit, urlunsplit

from ..config import CFG, setting_default

_R = CFG["heishamon_rules"]
VERSION = int(_R["version"])               # the defrost guard's template version (raise on every change of the guard)
T0 = int(_R["timer_first"])                # timers T0 .. T0 + 4 (T0 + 5: the Normal tank target, with a tank)
LOCK_MIN = int(_R["lock_min"])             # min without a next forced defrost
DEADMAN_MIN = int(_R["deadman_min"])       # min without a new water target → the fallback
CURVE_EVERY_MIN = int(_R["curve_every_min"])
STEP_GAP_S = int(_R["step_gap_s"])
MODE_BELOW_C = float(_R["mode_below_c"])   # °C: the operating mode back from DHW only below this
MODE_EVERY_S = int(_R["mode_every_s"])
CURVE_TOL_K = float(_R["curve_tol_k"])     # K: installed rules are out of date when their curve is this far off
TICK_S = _R["tick_s"]                      # the rules count minutes: one tick a minute
OPT_HOST = "heishamon_host"                # options flow: HeishaMon's address (empty: the device registry's URL)
MARKER = re.compile(r"heishaopt_r(\d+)_([0-9a-f]{8})\Z")
# the blocks the defrost guard needs (with the guard's lines in System#Boot): their text makes the hash
GUARD_BLOCKS = ("calcreal", "@defrosting_state", f"timer={T0}", "deice")
GUARD_ONLY = ("deice", "@defrosting_state")    # ... of which only the guard needs these
GUARD_VARS = ("#runMin", "#dfLock", "#pipeMin")  # and its counters in System#Boot
KEYWORDS = {"on", "then", "end", "if", "else", "elseif", "null"}
FUNCTIONS = {"settimer", "isset", "min", "max", "round", "floor", "ceil", "coalesce", "print", "concat", "gpio"}


class RulesFetchError(Exception):
    """HeishaMon's /rules page could not be read or holds no rules editor."""


# ------------------------------------------------------------------------------------------------------ the values
def guard_values(model: str | None, cond: dict | None, offset: float, slope: float) -> tuple[dict | None, str | None]:
    """(values, None) for the generator, or (None, why the guard cannot be made): a Model with a known deice line
    (the manifest's deice) and a usable slope."""
    if not model:
        return None, "the heat pump's Model is not known (HeishaMon's model sensor, or Settings → Heat pump model)"
    line = (cond or {}).get("pipe_line_c")
    if not line:
        return None, (f"the service manual's defrost condition of {model} is not known (its Series has no deice line "
                      "in the manifest), so no defrost guard can be made: the alternative-sensor boost is not "
                      "available for this Model")
    if abs(1.0 + float(slope)) < _R["slope_tol"]:
        return None, f"the alternative sensor's slope {slope:g} K/K cannot be inverted"
    return {"model": model, "offset": float(offset), "slope": float(slope),
            "line": [[float(x), float(y)] for x, y in line],
            "min_heating_min": float(cond.get("min_heating_min") or _R["min_heating_min_default"]),
            "pipe_below_min": float(cond.get("pipe_below_min") or 3),
            "auto_force_after_h": cond.get("auto_force_after_h"),
            "auto_force_below_c": cond.get("auto_force_below_outdoor_c")}, None


def fallback_values(model: str | None, offset: float, slope: float) -> tuple[dict | None, str | None]:
    """(values, None) for the rules without the defrost guard: any known Model (its deice line is not needed)."""
    if not model:
        return None, "the heat pump's Model is not known (HeishaMon's model sensor, or Settings → Heat pump model)"
    if abs(1.0 + float(slope)) < _R["slope_tol"]:
        # (only for a reading of the alternative sensor, which the fallback puts back first)
        slope = 0.0
    return {"model": model, "offset": float(offset), "slope": float(slope)}, None


def _n(x: float, nd: int = 4) -> str:
    """A number as HeishaMon reads it, without trailing zeros (-6.0 → -6, 0.8 → 0.8)."""
    s = f"{round(float(x), nd):.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "", "-") else s


def _minus(x: float) -> str:
    """'#realT - x' written readably: '#realT + 20' for x = -20."""
    return f"#realT + {_n(-x)}" if x < 0 else f"#realT - {_n(x)}"


def _line_lines(pts: list, ind: str) -> list[str]:
    """$line: the pipe temperature below which a defrost is due, linear between the points, flat beyond the ends."""
    if len(pts) == 1:
        return [f"{ind}$line = {_n(pts[0][1])};"]
    out = [f"{ind}if #realT <= {_n(pts[0][0])} then", f"{ind}   $line = {_n(pts[0][1])};",
           f"{ind}elseif #realT >= {_n(pts[-1][0])} then", f"{ind}   $line = {_n(pts[-1][1])};"]
    segs = list(zip(pts, pts[1:]))
    for k, ((x0, y0), (x1, y1)) in enumerate(segs):
        k1 = (y1 - y0) / (x1 - x0)         # falling: subtracted, never '+ -0.5'
        expr = f"{_n(y0)} {'-' if k1 < 0 else '+'} {_n(abs(k1), 6)} * ({_minus(x0)})"
        if k < len(segs) - 1:
            out += [f"{ind}elseif #realT <= {_n(x1)} then", f"{ind}   $line = {expr};"]
        else:
            out += [f"{ind}else", f"{ind}   $line = {expr};"]
    return out + [f"{ind}end"]


# --------------------------------------------------------------------------------------------------- the generator
@dataclass
class Rules:
    text: str                  # the whole rules text to paste into HeishaMon
    marker: str                # heishaopt_r<version>_<hash>
    digest: str                # the hash of the defrost guard (8 hex)
    version: int
    guard: dict = field(default_factory=dict)        # normalized guard block → its text (for the check)
    boot_guard: dict = field(default_factory=dict)   # normalized guard statement in System#Boot → its readable form
    values: dict = field(default_factory=dict)
    has_guard: bool = True     # False: the fallback alone (guard, boot_guard: what the check holds against it)
    # the fallback's first step with and without switching the alternative sensor off: both good
    firsts: tuple = ()
    ticks: tuple = ()          # the minute block with and without the guard: the fallback in it is the same


def generate(v: dict, user_duty: int | None = None, tank_normal: float | None = None,
             curve: list | None = None, w_max: float | None = None, curve_known: bool = True,
             mode_normal: int | None = None, guard: bool = True, alt_back: bool = True) -> Rules:
    """The rules for these guard values (guard_values; guard False: the fallback alone, for fallback_values) and the
    user's pump duty (the dead-man fallback puts it back; None: that step is left out); tank_normal: the Normal tank
    target the fallback sets back (ADR-0012 stage 4, a tank with its Tank target source; None: no tank step, the rules
    as without a tank); curve: the fallback's water per outdoor temperature (heat_curve.rules_points; None: flat at the
    *Fallback water target*), never above w_max (*Max flow temperature*); curve_known False: a guess, not held against
    installed rules (curve_fallback). alt_back: the fallback switches the alternative sensor off (not a normal outdoor
    sensor: that one stays on). mode_normal: the operating mode (4 or 6) the fallback puts back from DHW only
    (dhw_only.py; None: no such step)."""
    pts = [(float(x), float(y)) for x, y in curve] if curve else [(0.0, float(setting_default("fallback_target")))]
    top = float(setting_default("flow_max") if w_max is None else w_max)
    # tick, alternative sensor back, heat pump on, pump duty, curve target, tank, mode
    t = [T0 + k for k in range(7)]
    lock = _n(LOCK_MIN)
    boot_guard = ([f"#altA = {_n(v['offset'])};", f"#altB = {_n(v['slope'])};"]
                  + (["#runMin = 0;", "#dfLock = 0;", "#pipeMin = 0;"] if guard else [])
                  + [f"setTimer({t[0]}, {TICK_S});"])
    boot = (["on System#Boot then"] + ["   " + s for s in boot_guard[:2]]
            + ([f"   #userDuty = {int(user_duty)};"] if user_duty is not None else [])
            + [f"   #quietLimit = {DEADMAN_MIN};", "   #quiet = 0;", "   #fallback = 0;", "   #ruleTarget = -100;"]
            + ["   " + s for s in boot_guard[2:]] + ["end"])
    calc = ["on calcReal then",
            "   if isset(@Outside_Temp) == 1 then",
            "      if @Alt_External_Sensor == 1 then",
            "         #realT = (@Outside_Temp - #altA) / (1 + #altB);",
            "      else",
            "         #realT = @Outside_Temp;",
            "      end",
            "   end",
            "end"]
    target = ["on @Z1_Heat_Request_Temp then",
              "   if @Z1_Heat_Request_Temp != #ruleTarget then",
              "      #quiet = 0;",
              "      #fallback = 0;",
              "   end",
              "end"]
    dfstate = ["on @Defrosting_State then",
               "   if @Defrosting_State == 1 then",
               "      #runMin = 0;",
               "      #pipeMin = 0;",
               "   end",
               "end"]
    tick_a = [f"on timer={t[0]} then",
              f"   setTimer({t[0]}, {TICK_S});",
              "   calcReal();",
              "   #quiet = #quiet + 1;"]
    tick_g = [
            "   if #dfLock > 0 then",
            "      #dfLock = #dfLock - 1;",
            "   end",
            "   if isset(@Compressor_Freq) == 1 then",
            "      if isset(@Defrosting_State) == 1 then",
            "         if @Compressor_Freq > 0 then",
            "            if @Defrosting_State == 0 then",
            "               #runMin = #runMin + 1;",
            "            end",
            "         end",
            "      end",
            "   end",
            "   deice();"]
    tick_b = [
            "   if #quiet >= #quietLimit then",
            "      if #fallback == 0 then",
            "         #fallback = 1;",
            f"         setTimer({t[1]}, 1);",
            "      else",
            f"         if #quiet % {CURVE_EVERY_MIN} == 0 then",
            "            curveTarget();",
            "         end",
            "      end",
            "   end",
            "end"]
    tick = tick_a + (tick_g if guard else []) + tick_b
    ind = " " * 21
    # (unused without the guard)
    gv = v if guard else {"min_heating_min": 0, "pipe_below_min": 0, "line": [[0.0, 0.0]]}
    force = [f"{ind}if #runMin > {_n(gv['min_heating_min'])} then",
             f"{ind}   if #pipeMin >= {_n(gv['pipe_below_min'])} then",
             f"{ind}      #dfLock = {lock};",
             f"{ind}      #pipeMin = 0;",
             f"{ind}      @SetForceDefrost = 1;",
             f"{ind}   end",
             f"{ind}end"]
    auto = []
    if v.get("auto_force_after_h"):
        inner = [f"{ind}      #dfLock = {lock};", f"{ind}      @SetForceDefrost = 1;"]
        if v.get("auto_force_below_c") is not None:
            inner = ([f"{ind}      if #realT < {_n(v['auto_force_below_c'])} then"] + ["   " + s for s in inner]
                     + [f"{ind}      end"])
        auto = ([f"{ind}if #dfLock == 0 then", f"{ind}   if #runMin >= {_n(float(v['auto_force_after_h']) * 60)} then"]
                + inner + [f"{ind}   end", f"{ind}end"])
    deice = (["on deice then",
              "   if isset(#realT) == 1 then",
              "      if isset(@Outside_Pipe_Temp) == 1 then",
              "         if @Alt_External_Sensor == 1 then",
              "            if @Defrosting_State == 0 then",
              "               if @Compressor_Freq > 0 then",
              "                  if #dfLock == 0 then"]
             + _line_lines(gv["line"], ind)
             + [f"{ind}if @Outside_Pipe_Temp < $line then",
                f"{ind}   #pipeMin = #pipeMin + 1;",
                f"{ind}else",
                f"{ind}   #pipeMin = 0;",
                f"{ind}end"]
             + force + auto
             + ["                  end", "               end", "            end", "         end", "      end", "   end",
                "end"])
    alt_off = ["   if @Alt_External_Sensor == 1 then", "      @SetAltExternalSensor = 0;", "   end"]
    first = [[f"on timer={t[1]} then"] + a + [f"   setTimer({t[2]}, {STEP_GAP_S});", "end"] for a in (alt_off, [])]
    fb = [first[0 if alt_back else 1],
          [f"on timer={t[2]} then",
           "   if @Heatpump_State == 0 then",
           "      @SetHeatpump = 1;",
           "   end",
           f"   setTimer({t[3] if user_duty is not None else t[4]}, {STEP_GAP_S});",
           "end"]]
    if user_duty is not None:
        fb.append([f"on timer={t[3]} then",
                   "   if @Max_Pump_Duty != #userDuty then",
                   "      @SetMaxPumpDuty = #userDuty;",
                   "   end",
                   f"   setTimer({t[4]}, {STEP_GAP_S});",
                   "end"])
    more = [f"   setTimer({t[6]}, {2 * STEP_GAP_S});"] if mode_normal is not None else []
    if tank_normal is None:
        fb.append([f"on timer={t[4]} then", "   curveTarget();"] + more + ["end"])
    else:                              # the Normal tank target back (Plan hot water leaves the Tank floor between runs)
        tn = _n(round(float(tank_normal)))
        fb.append([f"on timer={t[4]} then", "   curveTarget();", f"   setTimer({t[5]}, {STEP_GAP_S});"] + more
                  + ["end"])
        fb.append([f"on timer={t[5]} then",
                   f"   if @DHW_Target_Temp != {tn} then",
                   f"      @SetDHWTemp = {tn};",
                   "   end",
                   "end"])
    if mode_normal is not None:        # the user's operating mode back from DHW only (dhw_only.py), in heating weather,
        fb.append([f"on timer={t[6]} then",       # tried again until it is no longer DHW only or HeishaOpt is back
                   "   if #quiet >= #quietLimit then",
                   "      if @Operating_Mode_State == 3 then",
                   "         calcReal();",
                   "         $cold = 1;",
                   "         if isset(#realT) == 1 then",
                   f"            if #realT >= {_n(MODE_BELOW_C)} then",
                   "               $cold = 0;",
                   "            end",
                   "         end",
                   "         if $cold == 1 then",
                   f"            @SetOperationMode = {int(mode_normal)};",
                   "         end",
                   f"         setTimer({t[6]}, {MODE_EVERY_S});",
                   "      end",
                   "   end",
                   "end"])
    # the curve as numbers, never from @Z1_Heat_Curve_*: in direct mode Target_High IS the water target sent here
    curve_block = (["on curveTarget then",
                    "   calcReal();",
                    "   if isset(#realT) == 1 then"]
                   + _line_lines(pts, " " * 6)
                   + [f"      $w = min($line, {_n(top)});",
                      "      $w = round($w);",
                      "      if $w != @Z1_Heat_Request_Temp then",
                      "         #ruleTarget = $w;",
                      "         @SetZ1HeatRequestTemperature = $w;",
                      "      end",
                      "   end",
                      "end"])
    blocks = [boot, calc, target] + ([dfstate, tick, deice] if guard else [tick]) + fb + [curve_block]
    parts = {}
    for b in blocks:
        name, body = _parse_one("\n".join(b))
        if name in GUARD_BLOCKS:
            parts[name] = body
    ticks = tuple(_parse_one("\n".join(tick_a + g + tick_b))[1] for g in (tick_g, []))     # with and without the guard
    firsts = tuple(_parse_one("\n".join(b))[1] for b in first)
    if guard:
        bg = {normalize(s): s for s in boot_guard}
        stamp = [f"v{VERSION}"] + [parts[k] for k in GUARD_BLOCKS] + list(bg)
    # the alternative sensor's line is not held against them: the fallback puts it back
    else:
        bg = {normalize(s): s for s in [f"#quietLimit = {DEADMAN_MIN};", boot_guard[-1]]}
        stamp = [f"v{VERSION} fallback"] + list(parts.values()) + list(bg)
    digest = hashlib.sha256("\n".join(stamp).encode()).hexdigest()[:8]
    marker = f"heishaopt_r{VERSION}_{digest}"
    head = [f"on {marker} then", "   #hoRules = 1;", "end"]
    text = "\n\n".join("\n".join(b) for b in [head] + blocks) + "\n"
    vals = {**v, "curve": pts, "w_max": top, "curve_known": bool(curve) and curve_known}
    if tank_normal is not None:
        vals["tank_normal"] = float(round(float(tank_normal)))
    if mode_normal is not None:
        vals["mode_normal"] = int(mode_normal)
    return Rules(text=text, marker=marker, digest=digest, version=VERSION, guard=parts, boot_guard=bg, values=vals,
                 has_guard=guard, ticks=ticks, firsts=firsts)


TANK_BLOCK = f"timer={T0 + 5}"         # the fallback's Normal tank target step (normalized block name)


def tank_fallback(text: str | None, want: Rules) -> str | None:
    """With a tank step in the wanted rules: None when HeishaMon's rules hold it as generated now, else why not."""
    if "tank_normal" not in want.values:
        return None
    blocks, _ = _blocks(tokens(text or ""))
    have = [b for n, b in blocks if n == TANK_BLOCK]
    wb = [b for n, b in _blocks(tokens(want.text))[0] if n == TANK_BLOCK]
    if not have:
        return "the fallback has no step that sets the Normal tank target back"
    if have[0] != wb[0]:
        return f"the fallback's Normal tank target is not {_n(want.values['tank_normal'])} °C"
    return None


def mode_fallback(text: str | None, want: Rules) -> str | None:
    """None when HeishaMon's rules hold the step that puts the operating mode back from DHW only as generated now (with
    the step that starts it and the water target's), else why not. Without it dhw_only.py never changes the mode."""
    if "mode_normal" not in want.values:
        return "the rules are not made for DHW only"
    have, wb = ({n: b for n, b in _blocks(tokens(tx or ""))[0]} for tx in (text, want.text))
    if f"timer={T0 + 6}" not in have:
        return "the fallback has no step that puts the operating mode back"
    # the whole chain that leads to it: the minute counter, the steps before it and its own
    chain = ["system#boot", f"timer={T0}", f"timer={T0 + 1}", f"timer={T0 + 2}", f"timer={T0 + 4}", f"timer={T0 + 6}",
             "@z1_heat_request_temp"]
    if f"timer={T0 + 3}" in wb:
        chain.append(f"timer={T0 + 3}")
    # the guard's counters and minute lines may be there or not: the fallback is the same
    strip = lambda b: " ".join(re.sub(r"#(userDuty|altA|altB|runMin|dfLock|pipeMin) = [^;]*;", "", b or "").split())
    bad = [n for n in chain if strip(have.get(n)) != strip(wb.get(n))
           and not (n == f"timer={T0}" and have.get(n) in want.ticks)
           and not (n == f"timer={T0 + 1}" and have.get(n) in want.firsts)]
    return f"the fallback's steps are not the current ones ({', '.join('on ' + n for n in bad)})" if bad else None


CURVE_BLOCK = "curvetarget"            # the fallback's water target (normalized block name)
_NUM = r"(-? ?\d+(?:\.\d+)?)"


def curve_water(pts: list, w_max: float, t: float) -> float:
    """The fallback's water target at an outdoor temperature, as the rules work it out (not rounded)."""
    if t <= pts[0][0]:
        w = pts[0][1]
    elif t >= pts[-1][0]:
        w = pts[-1][1]
    else:
        (x0, y0), (x1, y1) = next(s for s in zip(pts, pts[1:]) if t <= s[1][0])
        w = y0 + (y1 - y0) * (t - x0) / (x1 - x0)
    return min(w, w_max)


def _read_curve(body: str) -> tuple[list, float] | None:
    """(points, w_max) from a normalized curveTarget block as generate writes it; None for any other text."""
    num = lambda s: float(s.replace(" ", ""))
    cap = re.search(rf"\$w = min \( \$line , {_NUM} \) ;", body)
    if cap is None:
        return None
    ends = re.search(rf"if #realT <= {_NUM} then \$line = {_NUM} ; elseif #realT >= {_NUM} then \$line = {_NUM} ;",
                     body)
    if ends is None:
        flat = re.search(rf"then \$line = {_NUM} ;", body)
        return None if flat is None else ([(0.0, num(flat.group(1)))], num(cap.group(1)))
    x0, y0, xn, yn = (num(g) for g in ends.groups())
    pts = [(x0, y0)]
    for x, y, sign, k in re.findall(rf"elseif #realT <= {_NUM} then \$line = {_NUM} ([-+]) {_NUM} \*", body):
        pts.append((num(x), num(y) + (-1 if sign == "-" else 1) * num(k) * (num(x) - pts[-1][0])))
    return pts + [(xn, yn)], num(cap.group(1))


def curve_fallback(text: str | None, want: Rules) -> str | None:
    """None when the fallback in HeishaMon's rules follows HeishaOpt's curve (within CURVE_TOL_K; with curve_known off
    any curve of its own is good), else why not. Not part of the guard's hash: the defrost guard is the same."""
    get = lambda tx: [b for n, b in _blocks(tokens(tx or ""))[0] if n == CURVE_BLOCK]
    have, wb = get(text), get(want.text)
    if not have:
        return "the fallback has no water target step (no 'on curveTarget' block)"
    if have[0] == wb[0]:
        return None
    if "@z1_heat_curve_" in have[0]:
        return ("the fallback reads the heat pump's own curve values, but in direct mode one of them is the water "
                "target "
                "itself: after some hours without HeishaOpt the water gets too warm, or too cold in frost")
    got = _read_curve(have[0])
    if got is None:
        return "block 'on curveTarget': edited"
    if not want.values["curve_known"]:
        return None
    pts, top = want.values["curve"], want.values["w_max"]
    off = [(abs(curve_water(*got, t) - curve_water(pts, top, t)), t) for t in range(-20, 21)]
    d, t = max(off)
    if d < CURVE_TOL_K:
        return None
    return (f"the fallback's heating curve gives {curve_water(*got, t):.0f} °C water at {t} °C outdoors, HeishaOpt's "
            f"curve is now {curve_water(pts, top, t):.0f} °C")


# ------------------------------------------------------------------------------------------------ tokens and blocks
_TOKEN = re.compile(r"""
    (?P<str>'[^']*'|"[^"]*")
  | (?P<num>\d+\.\d*|\.\d+|\d+)
  | (?P<name>[@#$%?]?[A-Za-z_][A-Za-z0-9_#.]*)
  | (?P<op>==|!=|>=|<=|&&|\|\||[-+*/%^<>=(),;])
""", re.X)


def _strip_comments(text: str) -> str:
    """Drop // comments (the rules editor marks them; outside quotes) and carriage returns."""
    out = []
    for line in text.replace("\r", "").split("\n"):
        q, cut = None, None
        for i, ch in enumerate(line):
            if q:
                q = None if ch == q else q
            elif ch in "'\"":
                q = ch
            elif line.startswith("//", i):
                cut = i
                break
        out.append(line if cut is None else line[:cut])
    return "\n".join(out)


def tokens(text: str) -> list[str]:
    """The rules' tokens, normalized: keywords, built-in functions and @topics in lower case (HeishaMon matches them
    case-insensitively), numbers in one spelling; other characters are skipped."""
    out, i, s = [], 0, _strip_comments(text)
    while i < len(s):
        if s[i].isspace():
            i += 1
            continue
        m = _TOKEN.match(s, i)
        if not m:
            i += 1
            continue
        tok = m.group(0)
        if m.lastgroup == "num":
            tok = _n(float(tok), 6)
        elif m.lastgroup == "name":
            low = tok.lower()
            if low in KEYWORDS or low in FUNCTIONS or tok[0] == "@" or low == "system#boot" or low.startswith("timer"):
                tok = low
        out.append(tok)
        i = m.end()
    return out


def normalize(text: str) -> str:
    return " ".join(tokens(text))


def _blocks(toks: list[str]) -> tuple[list[tuple[str, str]], str | None]:
    """[(block name, normalized body)] in order, and a parse problem (None: all blocks closed)."""
    out, i = [], 0
    while i < len(toks):
        if toks[i] != "on":
            return out, f"unexpected '{toks[i]}' outside a block"
        j = i + 1
        while j < len(toks) and toks[j] != "then":
            j += 1
        if j >= len(toks):
            return out, "a block without 'then'"
        name = "".join(toks[i + 1:j]).lower()
        depth, k = 1, j + 1
        while k < len(toks) and depth:
            if toks[k] == "if":
                depth += 1
            elif toks[k] == "end":
                depth -= 1
            k += 1
        if depth:
            return out, f"block '{name}' is not closed"
        out.append((name, " ".join(toks[j + 1:k - 1])))
        i = k
    return out, None


def _parse_one(text: str) -> tuple[str, str]:
    b, _ = _blocks(tokens(text))
    return b[0]


# ------------------------------------------------------------------------------------------------------ the checker
@dataclass
class GuardCheck:
    status: str                      # ok | outdated | missing
    reasons: list[str] = field(default_factory=list)
    marker_found: str | None = None
    parse_problem: str | None = None
    what: str = "the defrost guard"

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def text(self) -> str:
        return "; ".join(self.reasons) if self.reasons else f"{self.what} matches"


def _boot_value(stmts: list[str], var: str) -> str | None:
    for s in stmts:
        p = s.split(" ")
        if len(p) >= 3 and p[0] == var and p[1] == "=":
            return " ".join(p[2:]).replace("- ", "-")
    return None


def _check_fallback(names: dict, markers: list[str], problem: str | None, want: Rules) -> GuardCheck:
    """check for rules without the guard: HeishaOpt's fallback runs, from these rules or from older ones with a
    guard."""
    what, found = "the fallback", markers[0] if markers else None
    if not markers:
        why = "HeishaMon's rules hold no fallback of HeishaOpt (no heishaopt_r… version block)"
        return GuardCheck("missing", [why + (f"; the rules could not be read completely: {problem}" if problem
                                             else "")],
                          None, problem, what)
    reasons = []
    if len(markers) > 1:
        reasons.append(f"more than one HeishaOpt version block ({', '.join(markers)})")
    elif int(MARKER.match(found).group(1)) != want.version:
        reasons.append(f"rules version r{MARKER.match(found).group(1)}, this HeishaOpt makes r{want.version}")
    for b, body in want.guard.items():
        have = names.get(b) or []
        if len(have) != 1:
            reasons.append(f"block 'on {b}' is missing" if not have else f"block 'on {b}' is there {len(have)} times")
        elif have[0] not in (want.ticks if b == f"timer={T0}" else (body,)):
            reasons.append(f"block 'on {b}': edited")
    boot = names.get("system#boot") or []
    have = {s.strip() + " ;" for s in (boot[0] if len(boot) == 1 else "").split(";") if s.strip()}
    reasons += ["System#Boot is there more than once"] if len(boot) > 1 else [
        f"System#Boot lacks '{readable}'" for norm, readable in want.boot_guard.items() if norm not in have]
    if problem:
        reasons.append(f"the rules could not be read completely ({problem})")
    return GuardCheck("outdated" if reasons else "ok", reasons, found, problem, what)


def check(text: str | None, want: Rules) -> GuardCheck:
    """Does this rules text (from HeishaMon) hold the defrost guard as generated now (want)? For rules without the guard
    (has_guard False): does HeishaOpt's fallback run there?"""
    blocks, problem = _blocks(tokens(text or ""))
    names: dict[str, list[str]] = {}
    for n, body in blocks:
        names.setdefault(n, []).append(body)
    markers = [n for n in names if MARKER.match(n)]
    if not want.has_guard:
        return _check_fallback(names, markers, problem, want)
    found = markers[0] if markers else None
    if "deice" not in names and not markers:
        why = "HeishaMon's rules hold no defrost guard (no 'on deice' block)"
        return GuardCheck("missing", [why + (f"; the rules could not be read completely: {problem}" if problem
                                             else "")],
                          None, problem)
    reasons: list[str] = []
    if not markers:
        reasons.append("the defrost guard is not HeishaOpt's (no heishaopt_r… version block)")
    elif len(markers) > 1:
        reasons.append(f"more than one HeishaOpt version block ({', '.join(markers)})")
    else:
        m = MARKER.match(found)
        if int(m.group(1)) != want.version:
            reasons.append(f"rules version r{m.group(1)}, this HeishaOpt makes r{want.version}")
        elif m.group(2) != want.digest:
            reasons.append(f"made for other values ({found}, now {want.marker})")
    for b in GUARD_BLOCKS:
        have = names.get(b) or []
        if not have:
            reasons.append(f"block 'on {b}' is missing")
        elif len(have) > 1:
            reasons.append(f"block 'on {b}' is there {len(have)} times")
        elif have[0] != want.guard[b]:
            what = {"deice": f"the defrost condition differs from {want.values.get('model')}'s"}.get(b, "edited")
            reasons.append(f"block 'on {b}': {what}")
    boot = names.get("system#boot") or []
    stmts = [s.strip() for s in (boot[0] if boot else "").split(";") if s.strip()] if len(boot) == 1 else []
    if len(boot) > 1:
        reasons.append("System#Boot is there more than once")
    have = set(s + " ;" for s in stmts)
    labels = {"#altA": ("alternative-sensor offset", "offset", "K"),
              "#altB": ("alternative-sensor slope", "slope", "K/K")}
    for norm, readable in want.boot_guard.items():
        if norm in have:
            continue
        var = norm.split(" ")[0]
        if var in labels:
            got = _boot_value(stmts, var)
            lab, key, unit = labels[var]
            reasons.append(f"{lab} in the rules {got if got is not None else 'not set'}"
                           f"{' ' + unit if got is not None else ''}, in HeishaOpt {_n(want.values.get(key, 0))} "
                           f"{unit}")
        else:
            reasons.append(f"System#Boot lacks '{readable}'")
    if problem:
        reasons.append(f"the rules could not be read completely ({problem})")
    return GuardCheck("outdated" if reasons else "ok", reasons, found, problem)


# --------------------------------------------------------------------------------------------- HeishaMon's /rules
_DIV = re.compile(r"""<div[^>]*\bid\s*=\s*['"]rules['"][^>]*>""", re.I)
_TEXTAREA = re.compile(r"""<textarea[^>]*\bname\s*=\s*['"]rules['"][^>]*>""", re.I)


def extract_rules(page: str) -> str:
    """The rules text from HeishaMon's /rules page (the editor's content); a plain-text answer passes through."""
    if page is None:
        raise RulesFetchError("empty answer")
    for rx, end in ((_DIV, "</div>"), (_TEXTAREA, "</textarea>")):
        m = rx.search(page)
        if m:
            stop = page.find(end, m.end())
            if stop < 0:
                raise RulesFetchError("the /rules page was cut off (no end of the rules editor)")
            return html.unescape(page[m.end():stop])
    if re.search(r"<(html|body|head|!doctype)\b", page[:2000], re.I):
        raise RulesFetchError("the /rules page has no rules editor (not a HeishaMon, or an unknown firmware)")
    return page


def base_url(host: str | None) -> str | None:
    """http://host[:port] from an address or a configuration URL (path dropped); None when empty."""
    h = (host or "").strip()
    if not h:
        return None
    if "://" not in h:
        h = "http://" + h
    p = urlsplit(h)
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    return urlunsplit((p.scheme, p.netloc, "", "", ""))


def rules_url(host: str | None) -> str | None:
    b = base_url(host)
    return b + "/rules" if b else None


def redact(url: str | None) -> str | None:
    """The URL without a user name or password (for logs, repairs and attributes)."""
    if not url:
        return url
    p = urlsplit(url if "://" in url else "http://" + url)
    host = p.hostname or ""
    if p.port:
        host += f":{p.port}"
    return urlunsplit((p.scheme, host, p.path, "", ""))


def pick_host(option: str | None, config_urls: list[str | None]) -> tuple[str | None, str]:
    """(base URL, where it came from): the option *HeishaMon address* first, else the HeishaMon device's
    configuration URL in the device registry (the HeishaMon integration sets http://<ip> from HeishaMon's ip topic)."""
    b = base_url(option)
    if b:
        return b, "the option HeishaMon address"
    for u in config_urls:
        b = base_url(u)
        if b:
            return b, "the HeishaMon device's configuration URL"
    return None, "unknown"
