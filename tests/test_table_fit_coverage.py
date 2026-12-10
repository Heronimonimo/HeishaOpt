"""Every Model with a reference table runs on a fitted model (owner's decision, 10 Dec 2026): the fitted model
(hardware/fitted_model.yaml) covers it, with live data or a table fit (tools/modelbuild/table_fits.py --ship), unless it
is listed with a reason in tools/modelbuild/config/raw_table_only.yaml (a fit that genuinely failed, or hardware the
cycle model cannot describe yet). The list stays honest: a listed Model must not be covered, except an entry
whose reason starts with "live:" (a live-data Series whose fit ships separately)."""
import importlib, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_coordinator_smoke as _T          # noqa: F401  stand-in HA, the package as "wpo"
HC = importlib.import_module("wpo.hardware_config")
TABLES = importlib.import_module("wpo.reference_tables_data").TABLES
CFG = importlib.import_module("wpo.config")
sys.path.insert(0, os.path.join(HERE, ".."))
from tools.modelbuild.tables import SUPPLEMENT  # noqa: E402

with open(os.path.join(HERE, "..", "tools", "modelbuild", "config", "raw_table_only.yaml"), encoding="utf-8") as f:
    RAW = CFG.parse(f.read()).get("models") or {}

fm = HC.FittedModel()
assert fm.ok, fm.problems
models = HC.load_models()
with_table = sorted(set(TABLES) | set(SUPPLEMENT) | {HC.value(m.get("reference_table")) for m in models.values()} - {None})
missing, stale = [], []
for code in with_table:
    covered = fm.for_model(code) is not None
    if not covered and code not in RAW:
        missing.append(code)
    if covered and code in RAW and not RAW[code].startswith("live:"):
        stale.append(code)          # "live: ..." entries wait for the live-data fit and may already be covered
for code, why in RAW.items():
    assert isinstance(why, str) and len(why) > 20, f"{code}: raw_table_only needs a reason"
    assert code in with_table, f"{code}: listed as raw table only but has no table"
assert not missing, f"Models with a table on the raw table without a reason (raw_table_only.yaml): {missing}"
assert not stale, f"listed as raw table only but covered by the fitted model: {stale}"
# a table-fitted Series is listed as one, and its Models' parameters are the table fit's (own entries)
tser = set(fm.doc.get("table_series") or [])
assert tser <= set(fm.doc.get("series") or [])
for code, m in models.items():
    if m.get("series") in tser:
        assert code in (fm.doc.get("per_hardware") or {}), f"{code}: table Series without its table-fit entries"
print(f"{len(with_table) - len(RAW)} of {len(with_table)} Models with a table run on a fitted model; raw table only: "
      f"{sorted(RAW)}")

# the shipping rule (tools/modelbuild/table_fits.decide): beat the raw table on the common held-out points, solve them
from tools.modelbuild import table_fits as TF  # noqa: E402
def _doc(fit, raw, uns=0):
    return {"common_holdout": {"pooled": {"warm": {"n": 8, "n_common": 8, "fit_abs_pct": fit, "raw_abs_pct": raw,
                                                   "start_abs_pct": 9.0, "fit_unsolved": uns}}}}
assert TF.decide(_doc(3.0, 5.0))[0] is True
assert TF.decide(_doc(5.0, 3.0))[0] is False and "raw table better" in TF.decide(_doc(5.0, 3.0))[1]
assert TF.decide(_doc(3.0, 5.0, uns=1))[0] is False
assert TF.decide(_doc(3.0, 5.0), "compressor efficiency at 0.98")[0] is False
assert TF.decide({})[0] is None                       # older results: the old held-out bar decides
print("shipping rule ok")
assert TF.decide({**_doc(3.0, 5.0), "at_bounds": ["compressor_efficiency"]})[0] is False
assert TF.decide({**_doc(3.0, 5.0), "at_bounds": ["coil_ua_kw_per_k"]})[0] is True    # flagged, not refused
# like-for-like results (defrosts in the fit's prediction) are decided on ALL held-out points, not only above 2 °C
_all = {"n": 20, "n_common": 20, "fit_abs_pct": 6.0, "raw_abs_pct": 4.0, "start_abs_pct": 9.0, "fit_unsolved": 0}
_d = _doc(3.0, 5.0)
_d["common_holdout"]["pooled"]["all"] = _all
assert TF.decide(_d)[0] is False and "all temperatures" in TF.decide(_d)[1]
_d["common_holdout"]["pooled"]["all"] = {**_all, "fit_abs_pct": 3.5}
assert TF.decide(_d)[0] is True
