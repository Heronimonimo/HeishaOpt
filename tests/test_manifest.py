"""manifest.json must be valid JSON with the domain and a version: without it Home Assistant skips the integration
(0.26.1 shipped an empty one)."""
import json
import os
import re

p = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer", "manifest.json")
m = json.load(open(p, encoding="utf-8"))
assert m["domain"] == "wp_optimizer" and m["config_flow"] is True, m
assert re.fullmatch(r"20\d\d\.(?:[1-9]|1[0-2])\.\d+(\.dev\d+|b\d+)?", m["version"]), m["version"]   # CalVer like HA (9 Dec 2026)
print("manifest ok", m["version"])
