"""The coordinator is composed of parts (part.py), not mixins: every part is a Part bound to the coordinator and its
settings, no part method has a coordinator method's name (a reader would look in the wrong place), and the coordinator
has no base classes."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T   # noqa: E402
import importlib   # noqa: E402
C = importlib.import_module("wpo.coordinator"); PT = importlib.import_module("wpo.part")
from parts_stub import PARTS   # noqa: E402

assert C.WpoCoordinator.__bases__ == (object,), C.WpoCoordinator.__bases__
hass, c = T.setup(T.fc)
coord_methods = {n for n, v in vars(C.WpoCoordinator).items() if callable(v)}
for name in PARTS:
    part = getattr(c, name)
    assert isinstance(part, PT.Part) and part.coord is c and part.settings is c.settings, name
    own = {n for n, v in vars(type(part)).items() if callable(v) and not n.startswith("__")}
    assert not own & coord_methods, (name, own & coord_methods)
print("parts wiring ok", len(PARTS))
