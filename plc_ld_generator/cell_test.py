"""Live test of the PACPS Ladder controller in Factory I/O.

Presses the panel buttons through the Factory I/O Web API (momentary 'always on' override of
the Start / Stop / Reset sensor tags) and observes the PLC over Modbus (read-only, mb_watch.Client).
Needs: PLC running, Factory I/O in Run mode, Modbus driver connected, app.web_server = True.

Usage: python cell_test.py [products]      (default 3)
"""
import json
import sys
import time
import urllib.request

from mb_watch import Client, STATES

FIO = "http://localhost:7410"


def api(path, body=None, method="GET"):
    req = urllib.request.Request(FIO + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3) as r:
        return json.loads(r.read().decode() or "[]")


NC_BUTTONS = {"Stop", "Emergency Stop"}   # normally closed: pressing them makes the tag FALSE


def press(name, hold=0.6):
    kind = "alwaysoff" if name in NC_BUTTONS else "alwayson"
    api(f"/api/tag/values-{kind}/by-name", [{"name": name, "value": True}], "PUT")
    time.sleep(hold)
    api(f"/api/tag/values-{kind}/by-name", [{"name": name, "value": False}], "PUT")


class Plc:
    def __init__(self):
        self.c = Client()
        self.t0 = time.time()
        self.last = None

    def snap(self):
        ir = self.c.regs(4, 16)
        w = self.c.regs(3, 1)[0]
        st = STATES[ir[5]] if ir[5] < len(STATES) else str(ir[5])
        d = dict(state=st, fault=ir[6], part=ir[0], acc=ir[2], rej=ir[3], size=ir[4], lastpeak=ir[7], w=w,
                 rng=ir[14], unk=ir[10])
        key = (st, ir[6], ir[0], ir[2], ir[3], ir[4], ir[7])
        if key != self.last:
            print(f"{time.time() - self.t0:7.2f}s {st:<12} fault={ir[6]:<2} part={ir[0]} acc={ir[2]} "
                  f"rej={ir[3]} size={ir[4]} lastpeak={ir[7]}", flush=True)
            self.last = key
        return d

    def wait(self, cond, timeout, step=0.05, on_sample=None):
        end = time.time() + timeout
        while time.time() < end:
            d = self.snap()
            if on_sample:
                on_sample(d)
            if cond(d):
                return d
            time.sleep(step)
        return None


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    plc = Plc()
    d = plc.snap()
    if d["state"] in ("ESTOP", "FAULT"):
        print("-> Reset")
        press("Reset")
        if not plc.wait(lambda d: d["state"] == "IDLE", 25):
            sys.exit("did not reach IDLE after Reset")
    elif d["state"] != "IDLE":
        sys.exit(f"cell busy ({d['state']}); stop it first")

    d = plc.snap()
    print("-> Start")
    press("Start")
    peaks = []        # (part code, PLC peak at classification)
    prev = {"state": None}

    def track(d):
        if d["state"] in ("ACCEPT", "REJECT") and prev["state"] not in ("ACCEPT", "REJECT"):
            peaks.append((d["part"], d["lastpeak"], d["state"], d["size"], d["rng"]))
        prev["state"] = d["state"]

    start_count = d["acc"] + d["rej"]
    res = plc.wait(lambda d: d["acc"] + d["rej"] >= start_count + n or d["state"] in ("FAULT", "ESTOP"),
                   40 * n, on_sample=track)
    print("-> Stop")
    press("Stop")
    plc.wait(lambda d: d["state"] in ("IDLE", "FAULT", "ESTOP"), 40)
    end = plc.snap()
    print("\nRESULT:", "OK" if res and res["state"] not in ("FAULT", "ESTOP") else f"stopped in {end['state']}",
          f"accepted={end['acc']} rejected={end['rej']} fault={end['fault']} final={end['state']}")
    names = {1: "small", 2: "medium", 4: "large"}
    by = {}
    for part, pk, st, size, rng in peaks:
        print(f"  emitted {names.get(part, part):<7} weight={pk:<5} ({pk / 100:.2f} V) spread={rng} -> {st} size={size}")
        by.setdefault(names.get(part, part), []).append(pk)
    for k, v in by.items():
        print(f"  {k:<7} n={len(v)} min={min(v)} max={max(v)} spread={max(v) - min(v)}")


if __name__ == "__main__":
    main()
