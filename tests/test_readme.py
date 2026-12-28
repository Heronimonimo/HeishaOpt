"""README.md's "Works with" tiers name exactly the shipped catalogue's Models (models/catalogue.json, the source of
docs/supported-models.md): *Steers* the Steerable ones, *Plans, doesn't steer yet* the other Supported ones (or "none
yet"), grouped as WH-<prefix><sizes><suffix> (WH-MDC05/07/09J3E5)."""
import json, os, re
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
man = json.load(open(os.path.join(ROOT, "custom_components", "wp_optimizer", "models", "catalogue.json"), encoding="utf-8"))


def grouped(entries) -> set:
    groups: dict = {}
    for e in entries:
        m = re.fullmatch(r"([A-Z]+)(\d\d)(\w+)", e["code"])
        groups.setdefault((m.group(1), m.group(3)), []).append(m.group(2))
    return {f"WH-{a}{'/'.join(sorted(s))}{b}" for (a, b), s in groups.items()}


lines = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read().splitlines()
tier = lambda head: next(ln for ln in lines if ln.startswith(f"- **{head}:**"))
codes = lambda ln: set(re.findall(r"WH-[A-Z]+[\d/]+\w+", ln))
steer = grouped(e for e in man["models"] if e.get("state") == "steerable")
plan = grouped(e for e in man["models"] if e.get("state") != "steerable")
assert codes(tier("Steers")) == steer, f"README 'Steers' {sorted(codes(tier('Steers')))} != the catalogue {sorted(steer)}"
mid = tier("Plans, doesn't steer yet")
assert codes(mid) == plan and (plan or "none yet" in mid), f"README middle tier != the catalogue {sorted(plan)}"
print("readme works-with ok:", ", ".join(sorted(steer)), "| plans only:", ", ".join(sorted(plan)) or "none")
