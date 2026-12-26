"""Unit maps with at-limit values (models/map_file.py, maps from 2026.12.13-3): above the current limit a column holds
the heat where the electricity reaches the limit, flat, and the limit itself. by_heat must find the Hz in the rising
part only and stop at that crossing (before: a divide by ~0 gave an absurd Hz). Maps without flat parts (2026.12.11-3
and older) must give exactly the same results as before: checked on a synthetic map and on the published 5J map."""
import array, gzip, hashlib, importlib, json, math, os, sys, time, types, urllib.error, urllib.request
PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules.setdefault("wpo", pkg)
MF = importlib.import_module("wpo.models.unit_map")
FF = importlib.import_module("wpo.models.map_file")
import bisect


class OldMapUnit(FF.MapUnit):
    """The lookup before the guard (as shipped with the 2026.12.11-3 maps)."""

    def _crossing(self, cs):
        return None

    def _hz_of(self, base, n, q):
        v, xs = self.v, self.hz
        qs = [v[base + 2 * i] for i in range(n)]
        i = min(n - 2, max(0, bisect.bisect_right(qs, q) - 1))
        return xs[i] + (xs[i + 1] - xs[i]) * (q - qs[i]) / ((qs[i + 1] - qs[i]) or 1e-9)


def unit(cls, cols, ax):
    """A map whose columns depend on air only (cols: air → [(heat, elec) per Hz]); no pump, no electronics added."""
    vals = array.array("f")
    for _rh in ax["rh"]:
        for _l in ax["lpm"]:
            for air in ax["air"]:
                for _r in ax["ret"]:
                    for q, e in cols[air]:
                        vals += array.array("f", [q, e])
    head = {"format": FF.FORMAT, "code": "TEST", "map_version": "t", "order": ["rh", "lpm", "air", "ret", "hz"],
            "axes": ax, "aux_loads": {"electronics_kw": 0.0}}
    return cls(head, vals, {}, lpm=6.0, pump_kw=lambda _l: 0.0)


AX = {"rh": [50, 100], "lpm": [6, 18], "air": [-10, 0, 10], "ret": [20, 40], "hz": [20, 40, 60, 80]}
LIM = 2.0
COLS = {-10: [(2.0, 0.5), (4.0, 1.0), (6.0, 1.5), (8.0, LIM)],      # rising all the way (no flat part)
        0: [(2.0, 0.5), (4.0, 1.0), (5.5, LIM), (5.5, LIM)],         # crosses the limit between 40 and 60 Hz
        10: [(2.2, 0.5), (4.0, LIM), (4.0, LIM), (4.0, LIM)]}        # crosses between 20 and 40 Hz
u, old = unit(FF.MapUnit, COLS, AX), unit(OldMapUnit, COLS, AX)
assert list(u.n[:4]) == [4, 4, 4, 4] and u.r[0] == 4 and u.r[2] == 3 and u.r[4] == 2, (list(u.n), list(u.r))


def bh(m, q, air):
    return m.by_heat(q, air, 35.0, 50, lpm=6.0)


# ---- one flat column (air 0): below, at and slightly above the flat heat; electricity from the map
hz, e = bh(u, 3.0, 0.0)
assert abs(hz - 30.0) < 1e-6 and abs(e - 0.75) < 1e-6, (hz, e)
for q in (5.5, 5.6, 9.0):
    hz, e = bh(u, q, 0.0)
    assert hz == 60.0 and abs(e - LIM) < 1e-6, (q, hz, e)          # the crossing, the limit (not the top Hz 80)
assert bh(old, 5.6, 0.0)[0] > 1e6                                  # before: the divide by ~0
hz, e = bh(u, 1.0, 0.0)
assert hz == 20.0 and abs(e - 0.5) < 1e-6, (hz, e)                   # kept within [bottom Hz, crossing]

# ---- a flat and a rising corner (air −5): the rising one still adds heat above the flat one's crossing
for q in (3.0, 5.0, 6.0, 6.5):
    hz, e = bh(u, q, -5.0)
    assert 20.0 <= hz <= 80.0 and math.isfinite(e), (q, hz, e)
    assert abs(u.heat(hz, -5.0, 35.0, 50, lpm=6.0) - q) < 1e-3, (q, hz)
hz, e = bh(u, 6.0, -5.0)
assert abs(hz - 65.0) < 1e-3 and abs(e - (0.5 * LIM + 0.5 * 1.625)) < 1e-4, (hz, e)

# ---- two flat corners with different crossings (air 5): stops at the higher crossing
hz, e = bh(u, 4.5, 5.0)
assert abs(hz - (40.0 + 0.5 / 0.0375)) < 1e-3, hz
for q in (4.75, 5.0, 20.0):
    hz, e = bh(u, q, 5.0)
    assert hz == 60.0 and abs(e - LIM) < 1e-6, (q, hz, e)

# ---- a map without flat parts: exactly the old results (also below the lowest and above the highest heat)
NOFLAT = {a: list(COLS[-10]) for a in AX["air"]}
NOFLAT[0] = [(1.8, 0.6), (3.9, 1.1), (5.7, 1.7), (7.2, 2.4)]
NOFLAT[10] = [(2.3, 0.4), (4.4, 0.9), (6.6, 1.4), (8.5, 2.1)]
nu, no = unit(FF.MapUnit, NOFLAT, AX), unit(OldMapUnit, NOFLAT, AX)
for air in (-12.0, -10.0, -5.0, 0.0, 3.3, 10.0, 15.0):
    for q in (0.5, 1.9, 3.0, 4.4, 6.0, 7.9, 9.0, 12.0):
        assert bh(nu, q, air) == bh(no, q, air), (air, q)
print("flat at-limit columns ok")

# ---- the published 2026.12.11-3 5J map (no flat parts): every result as before
#      (pinned to the maps branch commit it was published in: stays there when newer maps replace it)
ent = {"code": "MDC05J3E5", "map": {
    "version": "2026.12.11-3", "size": 5412740,
    "url": "https://raw.githubusercontent.com/Heronimonimo/HeishaOpt/ad1a297245fb344023cc5c8aa55594918802be7d/J/"
           "MDC05J3E5-2026.12.11-3.map.gz",
    "sha256": "9580de3f3121d024aef0cb1d6ad799617a5e836226d1bfadc7c2fbe471705066"}}
if True:
    try:
        for wait in (5, 20, 60, None):                     # GitHub's downloads now and then answer 503
            try:
                with urllib.request.urlopen(ent["map"]["url"], timeout=120) as r:
                    data = r.read()
                break
            except urllib.error.URLError:
                if wait is None or not os.environ.get("CI"):
                    raise
                time.sleep(wait)
    except OSError as err:
        if os.environ.get("CI"):
            raise
        print(f"published 5J map: not downloaded ({err}), skipped")
        data = None
    if data is not None:
        raw = gzip.decompress(data)                    # a format-1 map (parse refuses it now): read for the lookup only
        nl = raw.index(b"\n")
        head, vals = json.loads(raw[:nl]), array.array("f", raw[nl + 1:])
        assert MF.verify(data, ent) is None and head["format"] == 1
        mn = FF.MapUnit(head, vals, ent, lpm=12.0, electronics_kw=0.0)  # format 1: the electronics in its values
        mo = OldMapUnit(head, vals, ent, lpm=12.0, electronics_kw=0.0)
        assert all(r == n for r, n in zip(mn.r, mn.n)), "the published map has a flat part"
        k = 0
        for air in (-20.0, -12.5, -7.0, -2.0, 2.0, 7.0, 12.0, 18.0, 25.0):
            for flow in (25.0, 30.0, 35.0, 42.0, 50.0, 55.0):
                for lpm in (8.0, 12.0, 17.0):
                    top = mn.heat(mn.top_hz(), air, flow, lpm=lpm)
                    for f in (0.05, 0.2, 0.4, 0.6, 0.8, 0.95, 1.0, 1.1, 1.3):
                        q = f * top
                        assert mn.by_heat(q, air, flow, lpm=lpm) == mo.by_heat(q, air, flow, lpm=lpm), (air, flow, lpm, q)
                        k += 1
        print(f"published 5J map 2026.12.11-3: {k} by_heat lookups identical to before")
