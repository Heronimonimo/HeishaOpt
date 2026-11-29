"""Forced defrosts (force-defrost switch) must not count as natural defrosts in the rate model."""
import importlib, math, os, random, sys, types

PKG = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg
D = importlib.import_module("wpo.defrost")
random.seed(4)
TRUE = 1.0                                                  # natural defrosts per running hour at 0..2 °C, 3 kW

def run(mark_forced: bool):
    tr = D.DefrostTracker()
    ts, frost, left, n, forced_now = 0.0, 0.0, 0, 0, False
    for minute in range(60 * 24 * 20):
        if left:
            left -= 1
            tr.sample(ts, True, -4.0, 0.9, True, 1.0, forced_now and mark_forced)
            if not left:
                frost, forced_now = 0.0, False
        else:
            frost += TRUE / 60
            n_minutes_since = minute % 1000
            force = frost >= 0.5 and random.random() < 0.02          # forced early, before natural
            if frost >= 1.0 or force:
                left, forced_now = 6, force
            tr.sample(ts, False, 3.0, 0.85, True, 1.0, force and mark_forced)
        ts += 60
    m = D.fit_defrost(tr.events, tr.exposure)
    return m, sum(1 for e in tr.events if e.get("forced"))

m_ok, nf = run(True)
m_bad, _ = run(False)
r_ok, r_bad = D.rate_per_h(m_ok, 1.0, 3.0), D.rate_per_h(m_bad, 1.0, 3.0)
print(f"forced marked: {nf} forced of {m_ok['events'] + m_ok['forced']} → natural rate {r_ok:.2f}/h "
      f"(true 1.00)")
print(f"forced not marked: rate {r_bad:.2f}/h (counts forced defrosts as natural)")
assert nf > 20 and m_ok["forced"] == nf and abs(r_ok - 1.0) < 0.05 and r_bad > 1.05
print("forced defrost tests ok")
