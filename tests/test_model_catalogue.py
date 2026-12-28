"""The Model catalogue (models/catalogue.py, models/catalogue.json): a Model in it is supported; which HeishaMon string is
which Model."""
import importlib, os, sys, types
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
CAT = importlib.import_module("wpo.models.catalogue")

entry = {"code": "TEST", "model": "WH-TEST", "series": "T",
         "heishamon": [{"bytes": "AA BB CC DD EE FF 00 11 22 33", "label": "WH-TEST 5 1ph HP", "kw": 5},
                       {"bytes": "AA BB CC DD EE FF 00 11 22 34", "label": "WH-TEST 5 1ph HP (new version)", "kw": 5}],
         "aliases": ["MXTEST9"]}
man = {"format": 4, "models": [entry]}
assert CAT.entry_for("TEST", man) is entry and CAT.entry_for("OTHER", man) is None and CAT.codes(man) == ["TEST"]
# two HeishaMon entries are one Model; unknown = not supported
for raw in ("AA BB CC DD EE FF 00 11 22 34", "WH-TEST 5 1ph HP", "WH-TEST 5 1ph HP (new version)", "WH-TEST 5",
            "IDU: x ODU: WH-TEST", "WH-MXTEST9 9 3ph"):
    assert CAT.identify(raw, man) is entry, raw
for raw in ("AA BB CC DD EE FF 00 11 22 99", "WH-OTHER 5 1ph HP", "", None):
    assert CAT.identify(raw, man) is None, raw
# the shipped one: heat pumps HeishaMon did not list at first: a K All-in-One 5 kW (issue #17), an L All-in-One 9 kW with
# byte 8 0D (Tweakers 18 Dec 2026) and a split L 7 kW revised model (heishamon/HeishaMon PR #1162)
for raw, code in (("E2 D5 0D 99 94 02 D6 0F 66 95", "UDZ05KE5"), ("E2 D5 0C 29 99 83 92 0D 29 98", "WDG09LE5"),
                  ("E2 D5 0B 34 99 83 92 0D 28 98", "WDG07LE5")):
    assert (CAT.identify(raw) or {}).get("code") == code, raw
print("catalogue ok")
