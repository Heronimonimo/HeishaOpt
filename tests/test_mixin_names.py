"""No two coordinator mixins define the same method name. A clash silently shadows one of them by the MRO
(10 Dec 2026: DefrostGuardMixin._http_get(url) was hidden by ForecastMixin._http_get(), so the defrost guard
could never read HeishaMon's rules)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_coordinator_smoke as T0   # noqa: E402,F401   (its stand-in HA)
import importlib   # noqa: E402
C = importlib.import_module("wpo.coordinator")

owners = {}
for base in C.WpoCoordinator.__mro__[1:]:
    if base is object or not base.__module__.startswith("wpo."):
        continue
    for name, val in vars(base).items():
        if callable(val) and not (name.startswith("__") and name.endswith("__")):
            owners.setdefault(name, []).append(f"{base.__module__}.{base.__name__}")
clash = {k: v for k, v in owners.items() if len(v) > 1}
assert not clash, f"methods defined in more than one coordinator mixin: {clash}"
print("mixin names ok", len(owners))
