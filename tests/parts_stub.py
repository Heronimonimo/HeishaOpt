"""For tests that call a coordinator part's methods on a stand-in object: flat(stub) makes the stub its own coordinator
and every part (stub.coord, stub.planner, stub.live, ... are the stub itself), so a part's self.coord.<part>.x and
self.x both reach the stub's attributes."""
PARTS = ("forecast", "planner", "local_fit", "live", "hot_water", "heater", "test_mode", "pump", "unit_live", "heishamon", "heat_curve", "defrost_guard",
         "frequency_report")


def flat(o):
    o.coord = o
    for p in PARTS:
        setattr(o, p, o)
    return o
