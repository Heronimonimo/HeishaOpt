"""One rounding rule (models/rounding.py, settings.yaml `rounding`): every value shown or stored is rounded by its kind.
Every rnd() names a kind of the table, and no module rounds to its own number of decimals (round(x, n)); the only
round(x, n) left are the optimiser's and the check controller's cache keys (a grid, not a rounding of a value), the
home location (settings.yaml forecast.location_decimals: privacy) and the numbers written into HeishaMon's rules."""
import ast, glob, importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  the package as "wpo"
R = importlib.import_module("wpo.models.rounding")
PKG = os.path.join(HERE, "..", "custom_components", "wp_optimizer")
GRID_KEYS = {("plan/step_physics.py", "key"), ("heatpump/check_control.py", "key")}
OWN_OK = {"models/rounding.py", "history/climate.py", "plan/open_meteo.py", "heatpump/heishamon_rules.py",
          "history/fit_run.py", "number.py"}   # rnd itself; the location; HeishaMon's number format; a setting snapped to its step (2x)
assert R.rnd(None, "power_kw") is None and R.rnd(1.23456, "power_kw") == 1.235 and R.rnd(21.456, "temperature") == 21.46
used, own = set(), []
for p in glob.glob(os.path.join(PKG, "**", "*.py"), recursive=True):
    rel = os.path.relpath(p, PKG).replace(os.sep, "/")
    t = ast.parse(open(p, encoding="utf-8").read())
    keys = {(rel, n.targets[0].id) for n in ast.walk(t) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
            and any(isinstance(c, ast.Call) and getattr(c.func, "id", None) == "round" for c in ast.walk(n.value))}
    grid_lines = {n.lineno for n in ast.walk(t) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                  and (rel, n.targets[0].id) in GRID_KEYS}
    for n in ast.walk(t):
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) in ("rnd", "_r", "_num") and len(n.args) == 2:
            k = n.args[1]
            if isinstance(k, ast.Name) and k.id == "kind":          # a helper passing its kind on
                continue
            assert isinstance(k, ast.Constant), (rel, n.lineno)
            used.add(k.value)
        if (isinstance(n, ast.Call) and getattr(n.func, "id", None) == "round" and len(n.args) == 2
                and n.lineno not in grid_lines and rel not in OWN_OK):
            own.append(f"{rel}:{n.lineno}")
assert used <= set(R.DIGITS), used - set(R.DIGITS)
assert not own, f"round(x, n) outside the rounding table: {own}"
print(f"rounding: {len(used)} kinds in use, every one in the table; no own decimals")
