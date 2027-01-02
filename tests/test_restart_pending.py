"""An update that waits for the Home Assistant restart: HACS and the Marketplace write the files, but Home Assistant
keeps the old modules loaded until it restarts. The manifest on disk is then the new version while the running code
(unit_live._VERSION) is the old one: version_state() and the diagnostics say so, and async_setup_entry raises the
repair issue restart_pending until the versions match again (the issue deletes itself after the restart)."""
import importlib, json, os, sys, tempfile, types
sys.path.insert(0, os.path.dirname(__file__))
import ha_stub
ha_stub.install()
PKG = os.path.join(os.path.dirname(__file__), "..", "custom_components", "wp_optimizer")
pkg = types.ModuleType("wpo"); pkg.__path__ = [PKG]; sys.modules["wpo"] = pkg

hconst = sys.modules["homeassistant.const"]
if not hasattr(hconst, "Platform"):
    hconst.Platform = types.SimpleNamespace(NUMBER="number", SELECT="select", TIME="time", SWITCH="switch",
                                            SENSOR="sensor", BUTTON="button")
UL = importlib.import_module("wpo.heatpump.unit_live")
D = importlib.import_module("wpo.diagnostics")
I = importlib.import_module("wpo.__init__")
ir = sys.modules["homeassistant.helpers.issue_registry"]
entry = types.SimpleNamespace(options={})

real_path = UL._manifest_path
# the files on disk are the version that runs: nothing pending
assert UL.version_state() == {"running": UL._VERSION, "on_disk": UL._VERSION, "restart_pending": False}
d = D.diagnostics(None, entry)
assert d["version"] == UL._VERSION and d["version_on_disk"] == UL._VERSION and d["restart_pending"] is False, d

# an update wrote a newer manifest, the old code still runs (_VERSION):
with tempfile.TemporaryDirectory() as td:
    p = os.path.join(td, "manifest.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"version": "2099.1.0"}, f)
    UL._manifest_path = lambda: p
    UL._DISK = None
    assert UL.version_state() == {"running": UL._VERSION, "on_disk": "2099.1.0", "restart_pending": True}
    d = D.diagnostics(None, entry)
    assert d["version"] == UL._VERSION and d["version_on_disk"] == "2099.1.0" and d["restart_pending"] is True, d

    ir.ISSUES.clear(); ir.DELETED.clear()
    I._restart_pending_issue(None)
    assert [i[1] for i in ir.ISSUES] == ["restart_pending"], ir.ISSUES
    kw = ir.ISSUES[0][2]
    assert kw["is_fixable"] is False and kw["is_persistent"] is False and kw["severity"] == "warning", kw
    assert kw["translation_key"] == "restart_pending" and kw["translation_placeholders"] == {
        "running": UL._VERSION, "on_disk": "2099.1.0"}, kw

    # no manifest (unreadable): no false alarm
    UL._manifest_path = lambda: os.path.join(td, "missing.json")
    UL._DISK = None
    assert UL.version_state() == {"running": UL._VERSION, "on_disk": "?", "restart_pending": False}

    # after the restart the versions match: the issue is deleted
    UL._manifest_path = lambda: p
    UL._DISK = None
    UL._VERSION = "2099.1.0"                      # the restarted code read the new manifest at import
    ir.ISSUES.clear(); ir.DELETED.clear()
    I._restart_pending_issue(None)
    assert not ir.ISSUES and ir.DELETED == [("wp_optimizer", "restart_pending")], ir.DELETED
UL._manifest_path = real_path
UL._DISK = None
print("restart pending ok")
