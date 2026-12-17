"""Live fault-detection and recovery tests in the real Factory I/O scene.

Faults are injected with the Factory I/O Web API overrides (values-alwayson / values-alwaysoff,
i.e. simulated short / open circuits of real tags). The PLC is observed over Modbus (read-only)
and operated through the HMI server (POST /api/cmd/start|stop|reset), so the HMI controls are
exercised as well. Each test: start from IDLE -> provoke -> expect a specific state / fault code
and all motion outputs OFF -> remove the injection -> Reset -> PURGE -> IDLE with an empty line.

Usage: python fault_tests.py [test-name ...]       results -> ../docs/fault_test_results.json
"""
import json
import pathlib
import sys
import time
import urllib.request

from mb_watch import Client, STATES

FIO = "http://localhost:7410"
HMI = "http://127.0.0.1:8080"
MOTION = ["C1", "Scale", "C2", "C3", "C4", "Srt+", "SrtL", "SrtR", "Emit"]


def http(url, body=None, method="GET"):
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode() or "[]")


def force(name, kind, on):
    """kind 'on' = tag stuck TRUE (short circuit), 'off' = tag stuck FALSE (open circuit)."""
    http(f"{FIO}/api/tag/values-always{kind}/by-name", [{"name": name, "value": on}], "PUT")


def hmi(cmd):
    http(f"{HMI}/api/cmd/{cmd}", {}, "POST")


class Plc:
    def __init__(self):
        self.c = Client()
        self.t0 = time.time()

    def snap(self):
        ir = self.c.regs(4, 16)
        di = self.c.bits(2, 9)
        co = self.c.bits(1, 8)
        return dict(state=STATES[ir[5]] if ir[5] < len(STATES) else str(ir[5]), fault=ir[6], acc=ir[8],
                    rej=ir[9], total=ir[11], motion=[n for n, v in zip(MOTION, di) if v],
                    sensors=co[4:8], weight=self.c.regs(3, 1)[0])

    def wait(self, cond, timeout, step=0.05):
        end = time.time() + timeout
        d = self.snap()
        while time.time() < end:
            d = self.snap()
            if cond(d):
                return d, True
            time.sleep(step)
        return d, False


def recover(plc, log):
    hmi("reset")
    d, ok = plc.wait(lambda d: d["state"] == "PURGE", 5)
    log.append(f"Reset -> {d['state']}")
    d, ok2 = plc.wait(lambda d: d["state"] == "IDLE", 30)
    clear = not any(d["sensors"]) and d["weight"] < 100
    log.append(f"PURGE -> {d['state']}, line clear={clear}")
    return ok and ok2 and clear


def start_and_wait(plc, state, timeout=40):
    hmi("start")
    return plc.wait(lambda d: d["state"] == state, timeout)


def expect_fault(plc, code, timeout):
    d, ok = plc.wait(lambda d: d["state"] in ("FAULT", "ESTOP"), timeout)
    time.sleep(0.3)
    d = plc.snap()
    return d, ok and d["state"] == "FAULT" and d["fault"] == code and not d["motion"]


# ---------------------------------------------------------------------------- tests
def t_missing_product(plc, log):
    """Emitter fails (Emit stuck OFF) -> no product at S1 -> fault 2."""
    force("Emitter Emit", "off", True)
    try:
        d, _ = start_and_wait(plc, "TO_S1")
        d, ok = expect_fault(plc, 2, 12)
        log.append(f"state={d['state']} fault={d['fault']} motion={d['motion']}")
    finally:
        force("Emitter Emit", "off", False)
    return ok and recover(plc, log)


def t_jam_c2(plc, log):
    """C2 motor fails while the product is on C2 (platform already unloaded) -> fault 4."""
    d, _ = start_and_wait(plc, "TO_SORTER")
    plc.wait(lambda d: d["weight"] < 100, 10)      # box has left the scale platform
    force("C2 Sort", "off", True)
    try:
        d, ok = expect_fault(plc, 4, 20)
        log.append(f"state={d['state']} fault={d['fault']} motion={d['motion']}")
    finally:
        force("C2 Sort", "off", False)
    return ok and recover(plc, log)


def t_jam_infeed(plc, log):
    """Scale belt fails before the product arrives. C1 pushes the box only partly onto the
    platform; without motor feedback the PLC sees either a load that never leaves the scale
    (fault 3) or an unstable / partial reading (fault 11). Either is a correct detection."""
    d, _ = start_and_wait(plc, "TO_S1")
    force("Scale Conveyor", "off", True)
    try:
        d, ok3 = expect_fault(plc, 3, 20)
        ok = ok3 or (d["state"] == "FAULT" and d["fault"] == 11 and not d["motion"])
        log.append(f"state={d['state']} fault={d['fault']} motion={d['motion']}")
    finally:
        force("Scale Conveyor", "off", False)
    return ok and recover(plc, log)


def t_unstable_weight(plc, log):
    """Scale belt forced ON while the PLC is sampling (platform disturbed) -> fault 11."""
    d, _ = start_and_wait(plc, "SETTLE")
    force("Scale Conveyor", "on", True)
    try:
        d, ok = expect_fault(plc, 11, 8)
        log.append(f"state={d['state']} fault={d['fault']} motion(PLC commands)={d['motion']}")
    finally:
        force("Scale Conveyor", "on", False)
    return ok and recover(plc, log)


def t_unexpected_s5(plc, log):
    """S5 activates while the cell is idle -> fault 10."""
    force("S5 Accept Exit", "on", True)
    try:
        d, ok = expect_fault(plc, 10, 3)
        log.append(f"state={d['state']} fault={d['fault']} motion={d['motion']}")
    finally:
        force("S5 Accept Exit", "on", False)
    return ok and recover(plc, log)


def t_unexpected_s4(plc, log):
    """S4 activates while a product is being weighed -> fault 9."""
    d, _ = start_and_wait(plc, "SAMPLE")
    force("S4 Reject Exit", "on", True)
    try:
        d, ok = expect_fault(plc, 9, 3)
        log.append(f"state={d['state']} fault={d['fault']} motion={d['motion']}")
    finally:
        force("S4 Reject Exit", "on", False)
    return ok and recover(plc, log)


def t_line_not_clear(plc, log):
    """S1 blocked before release -> fault 1, nothing emitted."""
    force("S1 Entry", "on", True)
    try:
        hmi("start")
        d, ok = expect_fault(plc, 1, 5)
        log.append(f"state={d['state']} fault={d['fault']} motion={d['motion']}")
    finally:
        force("S1 Entry", "on", False)
    return ok and recover(plc, log)


def t_accept_blocked(plc, log):
    """C4 fails on an accepted (medium) product -> fault 5."""
    hmi("start")
    d, _ = plc.wait(lambda d: d["state"] == "ACCEPT", 120)
    force("C4 Accept", "off", True)
    try:
        d, ok = expect_fault(plc, 5, 12)
        log.append(f"state={d['state']} fault={d['fault']} motion={d['motion']}")
    finally:
        force("C4 Accept", "off", False)
    return ok and recover(plc, log)


def t_reject_blocked(plc, log):
    """C3 fails on a rejected product -> fault 6."""
    hmi("start")
    d, _ = plc.wait(lambda d: d["state"] == "REJECT", 120)
    force("C3 Reject", "off", True)
    try:
        d, ok = expect_fault(plc, 6, 12)
        log.append(f"state={d['state']} fault={d['fault']} motion={d['motion']}")
    finally:
        force("C3 Reject", "off", False)
    return ok and recover(plc, log)


def t_estop(plc, log):
    """E-stop pressed mid-cycle -> ESTOP, all motion off; Reset refused while pressed; release+Reset."""
    d, _ = start_and_wait(plc, "TO_SORTER", 40)
    force("Emergency Stop", "off", True)      # NC button pressed = tag FALSE
    d, ok = plc.wait(lambda d: d["state"] == "ESTOP", 3)
    time.sleep(0.3)
    d = plc.snap()
    ok = ok and not d["motion"]
    log.append(f"E-stop: state={d['state']} motion={d['motion']}")
    hmi("reset")
    time.sleep(1)
    d2 = plc.snap()
    ok = ok and d2["state"] == "ESTOP"
    log.append(f"Reset while pressed -> {d2['state']}")
    force("Emergency Stop", "off", False)
    time.sleep(0.5)
    return ok and recover(plc, log)


def t_stop_finishes_product(plc, log):
    """Stop during a cycle finishes the current product, counts it once, then IDLE."""
    before = plc.snap()["total"]
    d, _ = start_and_wait(plc, "CENTER", 40)
    hmi("stop")
    d, ok = plc.wait(lambda d: d["state"] == "IDLE", 60)
    log.append(f"state={d['state']} total {before} -> {d['total']}")
    return ok and d["total"] == before + 1 and d["fault"] == 0


TESTS = {f.__name__[2:]: f for f in (t_stop_finishes_product, t_estop, t_line_not_clear, t_missing_product,
                                    t_jam_infeed, t_jam_c2, t_unstable_weight, t_unexpected_s5,
                                    t_unexpected_s4, t_accept_blocked, t_reject_blocked)}


def main():
    names = sys.argv[1:] or list(TESTS)
    plc = Plc()
    d = plc.snap()
    if d["state"] != "IDLE":
        recover(plc, [])
    out = pathlib.Path(__file__).resolve().parent.parent / "docs" / "fault_test_results.json"
    out.parent.mkdir(exist_ok=True)
    results = json.loads(out.read_text()) if out.exists() else {}
    for n in names:
        log = []
        t0 = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            ok = TESTS[n](plc, log)
        except Exception as e:
            ok, log = False, log + [f"exception: {e}"]
        print(f"{'PASS' if ok else 'FAIL'}  {n:<24} {' | '.join(log)}", flush=True)
        results[n] = {"time": t0, "pass": ok, "doc": TESTS[n].__doc__, "log": log}
        out.write_text(json.dumps(results, indent=2))
        if not ok:
            st = plc.snap()
            if st["state"] != "IDLE":
                recover(plc, [])
    print(f"\n{sum(results[n]['pass'] for n in names)}/{len(names)} passed  -> {out}")


if __name__ == "__main__":
    main()
