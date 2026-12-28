"""The Other heat sources (models/other_heat.py) in the House model fit (models/fit.py): which source's heat is learned,
which is known and which hours are left out; a learned value outside its bounds is held at the bound and the fit asked
again. Pure logic."""
from __future__ import annotations

from .other_heat import GAIN_NORMAL_KW, MAX_KW, MIN_ON_HOURS, ON_FRAC, SCALE_NORMAL, SCALE_RANGE
from .rounding import rnd

LEARNED = ("gain", "scale")
AS_KNOWN = {"gain": "known_gain", "scale": "known"}


class SourcesInFit:
    """The sources of one fit. others: [{id, name, kind, mode, warm}] (history/other_heat_live.fit_sources); their
    on-hours are counted over the heating days' rows. How the fit takes each one (its "col"):

    gain    its heat while on (kW) is learned
    scale   a metered airco: the scale on its COP curve is learned
    known   a metered source: its heat is added to the heat pump's; known_gain: a learned one held at its bound
    skip    too few on-hours to learn: the hours it was on are left out"""

    def __init__(self, rows: list[dict] = (), heating_days: set[int] = frozenset(),
                 others: list[dict] | None = None) -> None:
        self._all = []
        for o in others or ():
            on_h = sum(1 for r in rows if int(r["ts"]) // 86400 in heating_days
                       and ((r.get("other") or {}).get(o["id"]) or (None, None))[0] is not None
                       and (r["other"][o["id"]][0] or 0.0) >= ON_FRAC)
            if o.get("mode") == "measured":
                col = "known" if o.get("kind") == "electric" or on_h < MIN_ON_HOURS else "scale"
            else:
                col = "gain" if on_h >= MIN_ON_HOURS else "skip"
            self._all.append({"id": o["id"], "name": o.get("name", o["id"]), "kind": o.get("kind"),
                              "mode": o.get("mode"), "col": col, "on_hours": on_h, "kw": None, "kw_sd": None,
                              "scale": None, "scale_sd": None, "note": None, "warm": o.get("warm")})

    def __len__(self) -> int:
        return len(self._all)

    def normals(self) -> list[float]:
        """The usual value of each learned source, in the order of row()'s columns: the fit leans towards it."""
        return [GAIN_NORMAL_KW if s["col"] == "gain" else SCALE_NORMAL for s in self._all if s["col"] in LEARNED]

    def row(self, r: dict) -> tuple[float, list[float], bool]:
        """One row: (known heat into the room, kW; the learned sources' columns; leave the row out)."""
        return self._row(r, [s["col"] for s in self._all])

    def heat(self, r: dict) -> tuple[float, bool]:
        """One row with the learned values: (all the sources' heat into the room, kW; leave the row out)."""
        kw, _cols, skip = self._row(r, [AS_KNOWN.get(s["col"], s["col"]) for s in self._all])
        return kw, skip

    def _row(self, r: dict, how: list[str]) -> tuple[float, list[float], bool]:
        known, cols = 0.0, []
        if r.get("other_unknown"):                     # not known whether one was on (history/other_heat_live.py)
            return 0.0, [], True
        for s, col in zip(self._all, how):
            frac, q = (r.get("other") or {}).get(s["id"]) or (None, None)
            on = (frac or 0.0) > 0.0
            if on and (col == "skip" or (col in ("scale", "known") and q is None)):
                return 0.0, [], True
            if col == "gain":
                cols.append(frac or 0.0)
            elif col == "scale":
                cols.append(q or 0.0)
            elif col == "known":
                known += (q or 0.0) * (s["scale"] if s["scale"] is not None else 1.0)
            elif col == "known_gain":
                known += (s["kw"] or 0.0) * (frac or 0.0)
        return known, cols, False

    def settle(self, values: list[float], sds: list[float]) -> bool:
        """Take the fit's values (kW, or the scale on the COP curve; row()'s columns). One outside its bounds is held
        at the bound, as known heat, and True asks for the fit again."""
        again = False
        for s, v, sd in zip([s for s in self._all if s["col"] in LEARNED], values, sds):
            key, unit, (low, high) = (("kw", " kW", (0, MAX_KW)) if s["col"] == "gain" else ("scale", "", SCALE_RANGE))
            if not (v < low or v > high):
                s.update({key: v, f"{key}_sd": sd})
                continue
            at = min(high, max(low, v))
            what = f"fitted {v:.2f} kW" if s["col"] == "gain" else f"fitted scale {v:.2f}"
            s.update({"col": AS_KNOWN[s["col"]], key: float(at), f"{key}_sd": None,
                      "note": f"{what}, outside {low:g}-{high:g}: fixed at {at:g}{unit}"})
            again = True
        return again

    def hours(self, rows: list[dict]) -> dict[int, float | None]:
        """{hour: kW the sources gave the room}, with the learned values; None where it is not known, or the hour is
        left out of the house fit (no heat: a source heating only its own room, a boiler)."""
        out = {}
        for r in rows:
            kw, skip = self.heat(r)
            out[int(r["ts"]) // 3600] = None if skip or r.get("q") is None else kw
        return out

    def report(self) -> tuple[dict, list[str]]:
        """({id: what the fit did with the source}, the lines for the fit message)."""
        out, lines = {}, []
        for s in self._all:
            rep = {"name": s["name"], "kind": s["kind"], "mode": s["mode"], "on_hours": s["on_hours"],
                   "kw": rnd(s["kw"], "power_kw"), "kw_sd": rnd(s["kw_sd"], "power_kw"),
                   "scale": rnd(s["scale"], "ratio"), "scale_sd": rnd(s["scale_sd"], "ratio"),
                   "identified": s["col"] != "skip", "warm": s["warm"], "note": s["note"]}
            need = f"{s['on_hours']} on-hours, need {MIN_ON_HOURS}"
            sd = lambda key: "" if s[key] is None else f" ± {s[key]:.2f}"
            if s["col"] == "skip":
                rep["note"] = f"{need} to learn its heat: the hours it was on are left out of the fit"
                lines.append(f"{s['name']}: not identifiable ({need}), its hours left out")
            elif s["col"] in ("gain", "known_gain") and s["kw"] is not None:
                lines.append(f"{s['name']}: {s['kw']:.2f}{sd('kw_sd')}" + (
                    f" kW while on, learned from {s['on_hours']} on-hours" if not s["warm"] else
                    f" kW when hot ({s['warm']['hot_k']:.0f} K above its usual level), learned from {s['on_hours']} hot "
                    "hours" + (f", cooling time constant {s['warm']['tau_h']:.1f} h" if s["warm"].get("tau_h") else "")))
            elif s["col"] == "known" and s["kind"] == "airco":
                if s["scale"] is None:
                    rep["note"] = f"{need} to refine its COP: the default COP curve is used"
                lines.append(f"{s['name']}: measured, COP × {s['scale'] if s['scale'] is not None else 1.0:.2f}")
            elif s["col"] == "scale" and s["scale"] is not None:
                lines.append(f"{s['name']}: measured, COP × {s['scale']:.2f}{sd('scale_sd')}")
            out[s["id"]] = rep
        return out, lines
