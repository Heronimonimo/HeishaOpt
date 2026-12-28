"""The text of the HeishaMon rules HeishaOpt generates, block by block (heishamon_rules.generate puts them together and
says what they are for). HeishaMon's rules have no comments, so what a block does stands here.

The timers: every timer starts the next step of the fallback, with a pause between two commands."""
from __future__ import annotations

import re
from textwrap import dedent

from ..config import CFG

_R = CFG["heishamon_rules"]
T0 = int(_R["timer_first"])                # the first timer: the minute tick
TICK, SENSOR_BACK, HEAT_PUMP_ON, PUMP_DUTY, WATER, TANK, MODE, FROST = range(T0, T0 + 8)
LOCK_MIN = int(_R["lock_min"])             # min without a next forced defrost
DEADMAN_MIN = int(_R["deadman_min"])       # min without a new water target → the fallback
CURVE_EVERY_MIN = int(_R["curve_every_min"])
STEP_GAP_S = int(_R["step_gap_s"])
MODE_BELOW_C = float(_R["mode_below_c"])   # °C: the operating mode back from DHW only below this
MODE_EVERY_S = int(_R["mode_every_s"])
FROST_START_C, FROST_STOP_C = float(_R["frost_start_c"]), float(_R["frost_stop_c"])
FROST_MIN_MIN, FROST_MAX_MIN = int(_R["frost_min_min"]), int(_R["frost_max_min"])   # min: a round
FROST_WAIT_MIN = int(_R["frost_wait_min"])       # min without a next round after one that did not help
FROST_NO_FLOW = float(_R["frost_no_flow_lpm"])
TICK_S = _R["tick_s"]                      # the rules count minutes: one tick a minute


def number(x: float, digits: int = 4) -> str:
    """A number as HeishaMon reads it, without trailing zeros (-6.0 → -6, 0.8 → 0.8)."""
    s = f"{round(float(x), digits):.{digits}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "", "-") else s


def _block(text: str, **parts: str) -> str:
    """The text without its margin; a line <name> becomes that part, indented as far (an empty part: no line)."""
    lines = []
    for line in dedent(text).strip("\n").split("\n"):
        m = re.fullmatch(r"( *)<(\w+)>", line)
        if m is None:
            lines.append(line)
        elif parts[m[2]]:
            lines += [m[1] + part for part in parts[m[2]].split("\n")]
    return "\n".join(lines)


def _minus(x: float) -> str:
    """'#realT - x' written readably: '#realT + 20' for x = -20."""
    return f"#realT + {number(-x)}" if x < 0 else f"#realT - {number(x)}"


def _line(points: list) -> str:
    """$line at the real outdoor temperature: linear between the points, flat beyond the ends."""
    if len(points) == 1:
        return f"$line = {number(points[0][1])};"
    out = [f"if #realT <= {number(points[0][0])} then", f"   $line = {number(points[0][1])};",
           f"elseif #realT >= {number(points[-1][0])} then", f"   $line = {number(points[-1][1])};"]
    pieces = list(zip(points, points[1:]))
    for k, ((x0, y0), (x1, y1)) in enumerate(pieces):
        slope = (y1 - y0) / (x1 - x0)      # falling: subtracted, never '+ -0.5'
        value = f"{number(y0)} {'-' if slope < 0 else '+'} {number(abs(slope), 6)} * ({_minus(x0)})"
        out += [f"elseif #realT <= {number(x1)} then" if k < len(pieces) - 1 else "else", f"   $line = {value};"]
    return "\n".join(out + ["end"])


# ------------------------------------------------------------------------------------------------------- always there
def boot_line_sensor(offset: float, slope: float) -> list[str]:
    """The alternative sensor's line, as two statements for System#Boot."""
    return [f"#altA = {number(offset)};", f"#altB = {number(slope)};"]


BOOT_COUNTERS = ["#runMin = 0;", "#dfLock = 0;", "#pipeMin = 0;"]     # the defrost guard's
BOOT_TIMER = f"setTimer({TICK}, {TICK_S});"
BOOT_FROST = ["#frostRun = 99;", "#frostWait = 0;", f"setTimer({FROST}, {TICK_S});"]     # the frost valve guard's
BOOT_LIMIT = f"#quietLimit = {DEADMAN_MIN};"


def boot(sensor: list[str], user_duty: int | None, guard: bool, frost: bool = False) -> str:
    return _block("""
        on System#Boot then
           <sensor>
           <duty>
           <limit>
           #quiet = 0;
           #fallback = 0;
           #ruleTarget = -100;
           <counters>
           <timer>
           <frost>
        end""", sensor="\n".join(sensor), duty="" if user_duty is None else f"#userDuty = {int(user_duty)};",
                  limit=BOOT_LIMIT, counters="\n".join(BOOT_COUNTERS) if guard else "", timer=BOOT_TIMER,
                  frost="\n".join(BOOT_FROST) if frost else "")


def real_outdoor() -> str:
    """The outdoor temperature behind the alternative sensor's reading."""
    return _block("""
        on calcReal then
           if isset(@Outside_Temp) == 1 then
              if @Alt_External_Sensor == 1 then
                 #realT = (@Outside_Temp - #altA) / (1 + #altB);
              else
                 #realT = @Outside_Temp;
              end
           end
        end""")


def new_target() -> str:
    """A water target that is not the rules' own: HeishaOpt is there."""
    return _block("""
        on @Z1_Heat_Request_Temp then
           if @Z1_Heat_Request_Temp != #ruleTarget then
              #quiet = 0;
              #fallback = 0;
           end
        end""")


def tick(guard: bool) -> str:
    """Every minute: the guard's counters, and the fallback once HeishaOpt has been quiet for too long."""
    count = _block("""
        if #dfLock > 0 then
           #dfLock = #dfLock - 1;
        end
        if isset(@Compressor_Freq) == 1 then
           if isset(@Defrosting_State) == 1 then
              if @Compressor_Freq > 0 then
                 if @Defrosting_State == 0 then
                    #runMin = #runMin + 1;
                 end
              end
           end
        end
        deice();""")
    return _block(f"""
        on timer={TICK} then
           setTimer({TICK}, {TICK_S});
           calcReal();
           #quiet = #quiet + 1;
           <guard>
           if #quiet >= #quietLimit then
              if #fallback == 0 then
                 #fallback = 1;
                 setTimer({SENSOR_BACK}, 1);
              else
                 if #quiet % {CURVE_EVERY_MIN} == 0 then
                    curveTarget();
                 end
              end
           end
        end""", guard=count if guard else "")


# --------------------------------------------------------------------------------------------------- the defrost guard
def defrosting() -> str:
    """A defrost starts the guard's counters again."""
    return _block("""
        on @Defrosting_State then
           if @Defrosting_State == 1 then
              #runMin = 0;
              #pipeMin = 0;
           end
        end""")


def deice(v: dict) -> str:
    """Force a defrost where the Model's own condition asks for one at the real outdoor temperature."""
    return _block(f"""
        on deice then
           if isset(#realT) == 1 then
              if isset(@Outside_Pipe_Temp) == 1 then
                 if @Alt_External_Sensor == 1 then
                    if @Defrosting_State == 0 then
                       if @Compressor_Freq > 0 then
                          if #dfLock == 0 then
                             <line>
                             if @Outside_Pipe_Temp < $line then
                                #pipeMin = #pipeMin + 1;
                             else
                                #pipeMin = 0;
                             end
                             if #runMin > {number(v['min_heating_min'])} then
                                if #pipeMin >= {number(v['pipe_below_min'])} then
                                   #dfLock = {LOCK_MIN};
                                   #pipeMin = 0;
                                   @SetForceDefrost = 1;
                                end
                             end
                             <long_run>
                          end
                       end
                    end
                 end
              end
           end
        end""", line=_line(v["line"]), long_run=_after_long_run(v) if v.get("auto_force_after_h") else "")


def _after_long_run(v: dict) -> str:
    """The Model's defrost after so many hours of heating (below an outdoor temperature, where it has one)."""
    force = _block(f"""
        #dfLock = {LOCK_MIN};
        @SetForceDefrost = 1;""")
    if v.get("auto_force_below_c") is not None:
        force = _block(f"""
            if #realT < {number(v['auto_force_below_c'])} then
               <force>
            end""", force=force)
    return _block(f"""
        if #dfLock == 0 then
           if #runMin >= {number(float(v['auto_force_after_h']) * 60)} then
              <force>
           end
        end""", force=force)


# ------------------------------------------------------------------------------------------------ the frost valve guard
def frost_tick() -> str:
    """Every minute, on its own timer, whether HeishaOpt is there or not. #frostRun: 0 no round, 1 and up the minutes
    of a round + 1, -1 a round just ended, 99 HeishaMon just started."""
    return _block(f"""
        on timer={FROST} then
           setTimer({FROST}, {TICK_S});
           if #frostWait > 0 then
              #frostWait = #frostWait - 1;
           end
           if #frostRun == 0 then
              frostStart();
           elseif #frostRun == 99 then
              frostBoot();
           elseif #frostRun < 0 then
              frostStopped();
           else
              frostRound();
           end
        end""")


def frost_start() -> str:
    """A pump round when the water in the unit is cold and stands still: compressor off, no flow, the three-way valve on
    the house (a round never cools the tank)."""
    return _block(f"""
        on frostStart then
           if #frostWait == 0 then
              if isset(@Main_Hex_Outlet_Temp) == 1 then
                 if isset(@Pump_Flow) == 1 then
                    if @Main_Hex_Outlet_Temp <= {number(FROST_START_C)} then
                       if @Pump_Flow < {number(FROST_NO_FLOW)} then
                          if @Compressor_Freq == 0 then
                             if @ThreeWay_Valve_State == 0 then
                                #frostRun = 1;
                                @SetPump = 1;
                             end
                          end
                       end
                    end
                 end
              end
           end
        end""")


def frost_round() -> str:
    """The end of a round: the water warm again after the shortest time, or the longest time; then a pause when it did
    not get warm (a lost command, a cold house)."""
    return _block(f"""
        on frostRound then
           #frostRun = #frostRun + 1;
           $stop = 0;
           if #frostRun > {FROST_MIN_MIN} then
              if @Main_Hex_Outlet_Temp >= {number(FROST_STOP_C)} then
                 $stop = 1;
              end
           end
           if #frostRun > {FROST_MAX_MIN} then
              $stop = 1;
           end
           if $stop == 1 then
              if @Main_Hex_Outlet_Temp < {number(FROST_STOP_C)} then
                 #frostWait = {FROST_WAIT_MIN};
              end
              #frostRun = -1;
              @SetPump = 0;
           end
        end""")


def frost_stopped() -> str:
    """A minute after a round: the pump still runs with the compressor off, so the command may be lost: once more."""
    return _block(f"""
        on frostStopped then
           #frostRun = 0;
           if @Pump_Flow >= {number(FROST_NO_FLOW)} then
              if @Compressor_Freq == 0 then
                 @SetPump = 0;
              end
           end
        end""")


def frost_boot() -> str:
    """HeishaMon started, maybe in the middle of a round: the pump runs with the compressor off while the heat pump is
    off or on DHW only with the valve on the house, so it is ended like a round."""
    return _block(f"""
        on frostBoot then
           if isset(@Pump_Flow) == 1 then
              #frostRun = 0;
              if @Pump_Flow >= {number(FROST_NO_FLOW)} then
                 if @Compressor_Freq == 0 then
                    if @ThreeWay_Valve_State == 0 then
                       if @Heatpump_State == 0 then
                          #frostRun = 1;
                       end
                       if @Operating_Mode_State == 3 then
                          #frostRun = 1;
                       end
                    end
                 end
              end
           end
        end""")


# ------------------------------------------------------------------------------------------------- the fallback's steps
def sensor_back(alt_back: bool) -> str:
    """The first step; alt_back: the alternative sensor off."""
    return _block(f"""
        on timer={SENSOR_BACK} then
           <off>
           setTimer({HEAT_PUMP_ON}, {STEP_GAP_S});
        end""", off=_block("""
            if @Alt_External_Sensor == 1 then
               @SetAltExternalSensor = 0;
            end""") if alt_back else "")


def heat_pump_on(user_duty: int | None) -> str:
    return _block(f"""
        on timer={HEAT_PUMP_ON} then
           if @Heatpump_State == 0 then
              @SetHeatpump = 1;
           end
           setTimer({WATER if user_duty is None else PUMP_DUTY}, {STEP_GAP_S});
        end""")


def pump_duty() -> str:
    """The user's pump duty back (#userDuty: System#Boot)."""
    return _block(f"""
        on timer={PUMP_DUTY} then
           if @Max_Pump_Duty != #userDuty then
              @SetMaxPumpDuty = #userDuty;
           end
           setTimer({WATER}, {STEP_GAP_S});
        end""")


def water(tank: bool, mode: bool) -> str:
    """The water target, then the tank and the operating mode where they have a step."""
    return _block(f"""
        on timer={WATER} then
           curveTarget();
           <tank>
           <mode>
        end""", tank=f"setTimer({TANK}, {STEP_GAP_S});" if tank else "",
                  mode=f"setTimer({MODE}, {2 * STEP_GAP_S});" if mode else "")


def tank_target(target: float) -> str:
    """The Normal tank target back (Plan hot water leaves the Tank floor between runs)."""
    return _block(f"""
        on timer={TANK} then
           if @DHW_Target_Temp != {number(target)} then
              @SetDHWTemp = {number(target)};
           end
        end""")


def mode_back(mode: int) -> str:
    """The user's operating mode back from DHW only (dhw_only.py), in heating weather, tried again until it is no longer
    DHW only or HeishaOpt is back."""
    return _block(f"""
        on timer={MODE} then
           if #quiet >= #quietLimit then
              if @Operating_Mode_State == 3 then
                 calcReal();
                 $cold = 1;
                 if isset(#realT) == 1 then
                    if #realT >= {number(MODE_BELOW_C)} then
                       $cold = 0;
                    end
                 end
                 if $cold == 1 then
                    @SetOperationMode = {int(mode)};
                 end
                 setTimer({MODE}, {MODE_EVERY_S});
              end
           end
        end""")


def curve_target(points: list, top: float) -> str:
    """The water target from the curve's points, at most top. The curve as numbers, never from @Z1_Heat_Curve_*: in
    direct mode Target_High IS the water target sent here."""
    return _block(f"""
        on curveTarget then
           calcReal();
           if isset(#realT) == 1 then
              <line>
              $w = min($line, {number(top)});
              $w = round($w);
              if $w != @Z1_Heat_Request_Temp then
                 #ruleTarget = $w;
                 @SetZ1HeatRequestTemperature = $w;
              end
           end
        end""", line=_line(points))
