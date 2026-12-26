"""Out of memory while a plan is made (#141): Linux may stop the plan's process, never the one that started it (Home
Assistant). GitHub only (.github/workflows/tests.yml): a process that holds as much memory as Home Assistant, in a
control group of its own, starts a plan with less and less memory left. Needs sudo and systemd.

Usage: python tests/plan_out_of_memory.py"""
import collections
import importlib
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
HOLD_MB = 300                                    # about what a Home Assistant without other integrations holds
SPARE_MB = (14, 20, 60)              # free memory at the start of the plan (at 8 even Python does not start)
TIMES = 2
MB = 1024 * 1024


def one(spare_mb):
    """In the control group: the plan with this much memory left; prints how it ended."""
    import test_coordinator_smoke  # noqa: F401  (stand-in HA, the package as "wpo")
    from unit_fixture import DefaultUnit
    optimizer = importlib.import_module("wpo.plan.optimizer")
    house = importlib.import_module("wpo.models.house_model")
    process = importlib.import_module("wpo.plan.plan_process").PlanProcess()
    process.off = None                                 # the stand-in HA switches it off for the other tests
    p = house.Params(heat_loss=0.2, thermal_mass=20.0, internal_heat_gain=0.5, emitter_u=0.2, emitter_n=1.2,
                     off_drop=0.1, unit=DefaultUnit())
    steps = [optimizer.Step(ts=1_800_000_000.0 + k * 900, dt_h=0.25, price=0.25, t_out=3.0, wind=5.0, irr=0.0,
                            tmin=20.5, target=21.0, tmax=21.5, hmin=20.0, hmax=22.0) for k in range(24)]
    # GitHub starts everything at 500 (stopped sooner); Home Assistant runs at 0 or lower
    subprocess.run(["sudo", "choom", "-n", "0", "-p", str(os.getpid())], check=True, stdout=subprocess.DEVNULL)
    held = bytearray(os.urandom(MB)) * HOLD_MB
    with open("/proc/self/cgroup", encoding="ascii") as f:
        group = "/sys/fs/cgroup" + f.read().strip().split("::")[1]
    with open(os.path.join(group, "memory.stat"), encoding="ascii") as f:
        stat = {k: int(v) for k, v in (line.split() for line in f)}
    used = stat["anon"] + stat["shmem"] + stat["kernel"] - stat["slab_reclaimable"]
    subprocess.run(["sudo", "tee", os.path.join(group, "memory.max")], input=str(used + spare_mb * MB), text=True,
                   check=True, stdout=subprocess.DEVNULL)
    try:
        plan = process.run(p, optimizer.Settings(flow_max=45), steps, 20.8, False, None, False, 0.0, None, False, None)
        print("a plan" if plan.ok else plan.message)
    except RuntimeError as err:
        print(err)
    assert len(held) == HOLD_MB * MB


def main():
    ends = collections.defaultdict(collections.Counter)
    for spare in SPARE_MB:
        for _ in range(TIMES):
            r = subprocess.run(["sudo", "systemd-run", "--scope", "--quiet", f"--uid={os.getuid()}",
                                f"--gid={os.getgid()}", "-p", "MemorySwapMax=0", "-p", "OOMPolicy=continue",
                                sys.executable, "-W", "ignore", os.path.abspath(__file__), str(spare)],
                               capture_output=True, text=True)
            out = r.stdout.strip().splitlines()
            ends[spare][out[-1] if r.returncode == 0 and out else f"STOPPED ({r.returncode}) {r.stderr[-300:]}"] += 1
        print(f"{spare} MB left: {dict(ends[spare])}")
    seen = sum(ends.values(), collections.Counter())
    assert not [k for k in seen if k.startswith("STOPPED")], "the system stopped Home Assistant's stand-in"
    assert set(seen) == {"a plan", "too little free memory for a plan"}, seen
    print("out of memory: only the plan is stopped ok")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        one(int(sys.argv[1]))
    else:
        main()
