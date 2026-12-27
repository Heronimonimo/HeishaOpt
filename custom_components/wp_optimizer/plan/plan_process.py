"""The plan's calculation in a Python process of its own (#109). In a thread of Home Assistant it shares Python's one
lock with everything else: a busy Home Assistant made a plan up to three times slower, and the plan made Home Assistant
slow. The child is the same Python with the same packages, started for one plan (about 0.3 s on a PC), at a lower
priority; it gets the optimiser's arguments and gives the Plan back (pickle, over its stdin and stdout), and imports
only the plan and the models, never Home Assistant. Nothing is compiled or installed, so it runs wherever Home Assistant
does. Where it does not work (no process may start), the plan is calculated in a thread as before, until Home Assistant
restarts. A child the system killed (too little memory, #141) is no reason for that: in the thread the same plan would
get Home Assistant itself killed. There is no new plan then, and the next one tries a child again; the child asks Linux
to be the first to go when memory runs out."""
from __future__ import annotations

import json
import logging
import os
import pickle
import subprocess
import sys
from dataclasses import replace

from ..config import CFG
from ..models import physics
from ..models.house_model import unit_air
from ..models.map_file import MapUnit
from .optimizer import Plan, optimise

_LOGGER = logging.getLogger(__name__.rsplit(".", 2)[0] + ".coordinator")
THREAD_ENV = "HEISHAOPT_PLAN_IN_THREAD"      # set (the tests): always in the thread
TIMEOUT_S = CFG["plan"]["process_timeout_s"]  # a child that takes longer hangs: stopped, the next plan starts a new one
NICE = CFG["plan"]["process_nice"]            # the child's lower priority: Home Assistant and the add-ons go first
_SECRETS = ("_TOKEN", "_KEY", "_SECRET", "_PASSWORD")      # the environment's names the child does not get
# the child: out of memory it goes first, before Home Assistant (Linux; said before NumPy is loaded, which already
# takes memory); then the package's folder under its own name, without its __init__ (which needs Home Assistant), and
# main()
_BOOT = """\
try:
    with open("/proc/self/oom_score_adj", "w") as f:
        f.write("1000")
except OSError:
    pass
import importlib, json, sys, types
a = json.loads(sys.argv[1])
sys.path[:] = a["path"]
n = a["root"].split(".")
for i in range(len(n)):
    m = types.ModuleType(".".join(n[:i + 1]))
    m.__path__ = [a["dir"]] if i == len(n) - 1 else []
    sys.modules[m.__name__] = m
importlib.import_module(a["root"] + ".plan.plan_process").main()
"""


class Killed(RuntimeError):
    """The system killed the child, usually for lack of memory."""


class PumpAt:
    """The pump's electricity (kW) at the flows a plan looks up, for the child: the real one asks the coordinator. A
    flow not in it is a KeyError (then the plan is calculated in the thread)."""

    def __init__(self, fn, flows) -> None:
        self.kw = {float(f): fn(float(f)) for f in flows}

    def __call__(self, lpm: float) -> float:
        return self.kw[float(lpm)]


class PlanProcess:
    """optimise() in a child process, else here. One plan at a time (the caller holds the coordinator's lock)."""

    def __init__(self) -> None:
        self.off: str | None = "switched off" if os.environ.get(THREAD_ENV) else None   # why no child is started
        self._proc: subprocess.Popen | None = None
        self._stopped = False

    def stop(self) -> None:
        """HeishaOpt unloads: the running child is stopped."""
        self._stopped = True
        proc = self._proc
        if proc is not None:
            proc.kill()

    def run(self, p, s, *args) -> Plan:
        """optimise(p, s, *args), in the executor (it waits for the child without Python's lock)."""
        if self.off is None:
            try:
                return self._child(p, s, args)
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"the plan took more than {TIMEOUT_S / 60:.0f} minutes") from None
            except Exception as err:  # noqa: BLE001 - any failure: the thread still gives a plan
                if self._stopped:
                    return Plan(message="HeishaOpt is stopping")
                if isinstance(err, (Killed, MemoryError)):       # never in the thread (#141)
                    _LOGGER.warning("No new plan: the system stopped its calculation (%s), probably because Home "
                                    "Assistant "
                                    "has too little free memory. The next plan tries again", err)
                    raise RuntimeError("too little free memory for a plan") from None
                self.off = f"{type(err).__name__}: {err}"
                _LOGGER.warning("The plan's own process does not work here (%s): plans are calculated inside Home "
                                "Assistant until it restarts", self.off)
        return optimise(p, s, *args)

    def _child(self, p, s, args) -> Plan:
        root = __name__.rsplit(".", 2)[0]
        boot = {"path": [x for x in sys.path if x], "root": root,
                "dir": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))}
        data = pickle.dumps({"liquid": physics.liquid_k(), "args": (_portable(p, s, *args), s, *args)},
                            pickle.HIGHEST_PROTOCOL)
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith(_SECRETS)}
        env["OPENBLAS_NUM_THREADS"] = "1"
        self._proc = proc = subprocess.Popen([sys.executable, "-c", _BOOT, json.dumps(boot)], stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        try:
            if self._stopped:                          # unloaded while it started
                proc.kill()
            out, err = proc.communicate(data, timeout=TIMEOUT_S)
        except BaseException:
            proc.kill()
            proc.communicate()
            raise
        finally:
            self._proc = None
        # -9: the kernel's out-of-memory killer
        if proc.returncode == -9 or (proc.returncode and b"MemoryError" in err):
            raise Killed(f"exit code {proc.returncode}")
        if proc.returncode != 0:
            raise RuntimeError(f"exit code {proc.returncode} {err.decode(errors='replace').strip()[-400:]}")
        return pickle.loads(out)


def _portable(p, s, steps, *_):
    """The parameters for the child: only the part of the unit map that these steps look up (its 8-15 MB would be there
    twice while the child reads them, and here as long as it runs), the pump's electricity as numbers (PumpAt)."""
    unit = p.unit
    if not steps or not isinstance(unit, MapUnit):
        return p
    lpms = [unit.lpm, *(f for f, _ in s.pump_flows)]
    part = unit.part([st.rh for st in steps], lpms, [unit_air(st) for st in steps])
    part.pump_kw = PumpAt(unit.pump_kw, lpms)
    return replace(p, unit=part)


def main() -> None:
    """The child: arguments from stdin, the Plan to stdout (nothing else may write there)."""
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    try:
        os.nice(NICE)
    except (AttributeError, OSError):                  # not on this system: the normal priority
        pass
    d = pickle.load(sys.stdin.buffer)
    physics.set_liquid(d["liquid"])
    out.write(pickle.dumps(optimise(*d["args"]), pickle.HIGHEST_PROTOCOL))
    out.close()
