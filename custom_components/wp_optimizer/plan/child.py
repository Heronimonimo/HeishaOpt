"""The plan's own process, started by plan_process.py for one plan: the optimiser's arguments from stdin, the Plan to
stdout. Every plan waits for its imports, so nothing else goes into this module."""
from __future__ import annotations

import os
import pickle
import sys

from ..config import CFG
from ..models import house_model, physics
from .optimizer import optimise

NICE = CFG["plan"]["process_nice"]            # the child's lower priority: Home Assistant and the add-ons go first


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
    house_model.set_zone(d["zone"])
    out.write(pickle.dumps(optimise(*d["args"]), pickle.HIGHEST_PROTOCOL))
    out.close()
    sys.stderr.flush()
    os._exit(0)                                        # the system takes all memory back at once: nothing to tidy up
