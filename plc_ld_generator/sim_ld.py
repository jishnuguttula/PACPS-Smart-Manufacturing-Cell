"""Offline check of the generated Ladder Diagram (no CODESYS runtime, no Factory I/O).

Interprets the networks in PACPS_PLC.fbsdev/Application.iecapp^/PLC_PRG.prg.ld scan by scan
(same element shapes the generator emits) and drives them with a crude 1-D model of the
cell, exchanging data only through the four Modbus areas, exactly as Factory I/O would.
It checks the logic, not CODESYS itself: download and test in the real scene afterwards.

Usage:  python sim_ld.py [path\\to\\PACPS_PLC.fbsdev]
"""
import json
import pathlib
import re
import sys

SCAN = 0.01  # s


# --------------------------------------------------------------------------- declarations

def parse_time(s):
    m = re.fullmatch(r"T#(?:(\d+)H)?(?:(\d+)S)?(?:(\d+)MS)?", s.upper())
    if not m:
        raise ValueError(s)
    h, sec, ms = (int(g) if g else 0 for g in m.groups())
    return h * 3600 + sec + ms / 1000.0


class TON:
    def __init__(self):
        self.Q, self.ET, self._t0 = False, 0.0, None

    def call(self, now, IN, PT):
        if not IN:
            self.Q, self.ET, self._t0 = False, 0.0, None
        else:
            if self._t0 is None:
                self._t0 = now
            self.ET = min(now - self._t0, PT)
            self.Q = self.ET >= PT
        return self.Q


class TP:
    def __init__(self):
        self.Q, self.ET, self._t0, self._prev = False, 0.0, None, False

    def call(self, now, IN, PT):
        if IN and not self._prev and self._t0 is None:
            self._t0 = now
        if self._t0 is not None:
            self.ET = min(now - self._t0, PT)
            if self.ET >= PT:
                self.Q = False
                if not IN:
                    self._t0, self.ET = None, 0.0
            else:
                self.Q = True
        elif not IN:
            self.ET = 0.0
        self._prev = IN
        return self.Q


class RTRIG:
    def __init__(self):
        self.Q, self._m = False, False

    def call(self, now, CLK):
        self.Q = CLK and not self._m
        self._m = CLK
        return self.Q


FBS = {"TON": TON, "TP": TP, "R_TRIG": RTRIG}


def parse_decls(text, prefix, store):
    body = re.sub(r"\(\*.*?\*\)", "", text, flags=re.S)
    for block in re.findall(r"VAR(?:_GLOBAL|_INPUT|_OUTPUT)?\s(.*?)END_VAR", body, flags=re.S):
        for decl in block.split(";"):
            decl = decl.strip()
            if ":" not in decl:
                continue
            name, rest = decl.split(":", 1)
            typ, _, init = rest.partition(":=")
            name, typ, init = name.strip(), typ.strip().upper(), init.strip()
            key = prefix + name
            m = re.match(r"ARRAY\[(\d+)\.\.(\d+)\] OF (\w+)", typ)
            if m:
                store[key] = [0] * (int(m.group(2)) - int(m.group(1)) + 1)
            elif typ in FBS:
                store[key] = FBS[typ]()
            elif typ == "BOOL":
                store[key] = init.upper() == "TRUE"
            elif typ == "TIME":
                store[key] = parse_time(init) if init else 0.0
            else:
                store[key] = int(init.replace("16#", "0x"), 0) if init else 0


# --------------------------------------------------------------------------- interpreter

class LD:
    def __init__(self, root):
        app = root / "Application.iecapp^"
        self.v = {}
        parse_decls((app / "GVL_IO.gvl").read_text(encoding="utf-8"), "GVL_IO.", self.v)
        parse_decls((app / "GVL_PAR.gvl").read_text(encoding="utf-8"), "GVL_PAR.", self.v)
        src = (app / "PLC_PRG.prg.ld").read_text(encoding="utf-8")
        head, rest = src.split("__BEGIN_IMPLEMENTATION('LD')", 1)
        parse_decls(head, "", self.v)
        self.nets = json.loads(rest.split("__END_IMPLEMENTATION", 1)[0])["Networks"]
        self.now = 0.0

    # ---- expressions
    def get(self, e):
        u = e.upper()
        if u in ("TRUE", "FALSE"):
            return u == "TRUE"
        if u.startswith("T#"):
            return parse_time(e)
        if re.fullmatch(r"-?\d+", e):
            return int(e)
        if u.startswith("16#"):
            return int(e[3:], 16)
        m = re.fullmatch(r"(.+)\[(\d+)\]\.(\d+)", e)
        if m:
            return bool((self.v[m.group(1)][int(m.group(2))] >> int(m.group(3))) & 1)
        m = re.fullmatch(r"(.+)\[(\d+)\]", e)
        if m:
            return self.v[m.group(1)][int(m.group(2))]
        if e in self.v:
            return self.v[e]
        obj, _, member = e.rpartition(".")
        return getattr(self.v[obj], member)

    def set(self, e, val):
        m = re.fullmatch(r"(.+)\[(\d+)\]\.(\d+)", e)
        if m:
            arr, i, b = self.v[m.group(1)], int(m.group(2)), int(m.group(3))
            arr[i] = (arr[i] | (1 << b)) if val else (arr[i] & ~(1 << b))
            return
        m = re.fullmatch(r"(.+)\[(\d+)\]", e)
        if m:
            self.v[m.group(1)][int(m.group(2))] = val
            return
        if e not in self.v:
            raise KeyError(e)
        if isinstance(self.v[e], int) and not isinstance(self.v[e], bool):
            val = int(val) & 0xFFFF
        self.v[e] = val

    # ---- elements
    def seq(self, s, p):
        for el in s.get("Elements", []):
            p = self.elem(el, p)
        return p

    def elem(self, el, p):
        t = el["$type"]
        if t == "Contact":
            op = el["Operand"]
            mod = op.get("Modifier", {})
            val = bool(self.get(op["Expression"]))
            if mod.get("Negation"):
                val = not val
            return p and val
        if t == "Coil":
            op = el["Operand"]
            st = op.get("Modifier", {}).get("Storage")
            if st == "Set":
                if p:
                    self.set(op["Expression"], True)
            elif st == "Reset":
                if p:
                    self.set(op["Expression"], False)
            else:
                self.set(op["Expression"], p)
            return p
        if t == "ParallelClosed":
            return any([self.seq(b, p) for b in el["Branches"]])
        if t == "ParallelOpen":
            for b in el["Branches"]:
                self.seq(b, p)
            return p
        if t == "Block":
            return self.block(el, p)
        raise NotImplementedError(t)

    def _invals(self, el):
        out = []
        for i in el["Inputs"]:
            if i["Pin"].get("Name") == "EN":
                continue
            elems = i["Sequence"].get("Elements")
            out.append((i["Pin"].get("Name"), self.get(elems[0]["Operand"]["Expression"]) if elems else None))
        return out

    def block(self, el, p):
        bt = el["BlockType"]
        ins = self._invals(el)
        if bt in FBS:
            fb = self.v[el["Instance"]["Expression"]]
            args = {n: (p if v is None else v) for n, v in ins}
            q = fb.call(self.now, **args)
            for o in el["Outputs"]:
                if "OutVariable" in o and o["OutVariable"]["Operand"].get("Expression"):
                    self.set(o["OutVariable"]["Operand"]["Expression"], getattr(fb, o["Pin"]["Name"]))
            return q
        vals = [v for _, v in ins]
        cmp = {"GT": lambda a, b: a > b, "GE": lambda a, b: a >= b, "LT": lambda a, b: a < b,
               "LE": lambda a, b: a <= b, "EQ": lambda a, b: a == b, "NE": lambda a, b: a != b}
        if bt in cmp:
            return cmp[bt](*vals)
        ops = {"MOVE": lambda a: a, "ADD": lambda a, b: a + b, "MUL": lambda a, b: a * b,
               "SUB": lambda a, b: (a - b) & 0xFFFF, "DIV": lambda a, b: a // b if b else 0}
        if bt in ops:
            if p:
                res = ops[bt](*vals)
                dst = [o for o in el["Outputs"] if "OutVariable" in o][0]
                self.set(dst["OutVariable"]["Operand"]["Expression"], res)
            return p
        raise NotImplementedError(bt)

    def scan(self):
        for n in self.nets:
            self.seq(n["Sequence"], True)
        self.now += SCAN


# --------------------------------------------------------------------------- plant model

SIZES = {1: "small", 2: "medium", 4: "large"}
STATIC = {"small": 400, "medium": 500, "large": 750}   # stationary reading x100 (Factory I/O: 4.0/5.0/7.5 V)
EMPTY = 0
SPEED = 0.5      # m/s, belt speed in the model
import random


class Plant:
    """Box occupies [x, x+0.4] m. C1 0..2, scale 2..3, C2 3..7, sorter at 7, exit belt 7..9."""
    S1, S3, SEXIT = 1.9, 6.8, 8.5

    def __init__(self, plc):
        self.plc = plc
        self.boxes = []          # dicts: x, size, route
        self.start = self.stop = self.reset = self.estop = False
        self.emitter_broken = False
        self.unstable_scale = False   # inject noise even when the box is stationary
        self.scale_belt_broken = False
        self.rng = random.Random(1)
        self.prev_emit = False
        self.log = []

    def out(self, n):
        return bool((self.plc.v["GVL_IO.abyMbDI"][n // 8] >> (n % 8)) & 1)

    def step(self, dt):
        c1, scale, c2, c3, c4 = (self.out(i) for i in range(5))
        plus, left, right, emit = self.out(5), self.out(6), self.out(7), self.out(8)
        assert not left, "interlock: Left commanded"
        assert not (right and not plus), "interlock: Right without (+)"
        part = self.plc.v["GVL_IO.awMbInReg"][0]
        if emit and not self.prev_emit and not self.emitter_broken:
            self.boxes.append({"x": -0.3, "size": SIZES.get(part, "?"), "route": None})
            self.log.append((round(self.plc.now, 2), f"emitted {SIZES.get(part, part)}"))
        self.prev_emit = emit
        for b in self.boxes:
            x = b["x"] + 0.2          # use the box centre for belt ownership
            if x < 2.0:
                v = c1
            elif x < 3.0:
                v = scale and not self.scale_belt_broken
            elif x < 7.0:
                v = c2
                if b["x"] + 0.4 >= 7.0 and b["route"] is None:
                    b["route"] = "reject" if (plus and right) else "accept"
            else:
                v = c3 if b["route"] == "reject" else c4
            if v:
                b["x"] += SPEED * dt
        for b in [b for b in self.boxes if b["x"] > 9.0]:
            self.log.append((round(self.plc.now, 2), f"removed {b['size']} via {b['route']}"))
            self.boxes.remove(b)

    def sense(self, pos, route=None):
        return any(b["x"] <= pos <= b["x"] + 0.4 and (route is None or b["route"] == route)
                   for b in self.boxes)

    def weight(self):
        """Load proportional to the part of the box on the platform; noisy while the belt moves."""
        w = EMPTY
        moving = self.out(1)
        for b in self.boxes:
            overlap = max(0.0, min(b["x"] + 0.4, 3.0) - max(b["x"], 2.0)) / 0.4
            if overlap > 0:
                v = STATIC[b["size"]] * overlap
                if moving or self.unstable_scale:
                    v += self.rng.uniform(-60, 60)
                w = max(w, int(round(max(0, v))))
        return w

    def write_inputs(self):
        bits = [self.start, not self.stop, self.reset, not self.estop,
                self.sense(self.S1), self.sense(self.S3),
                self.sense(self.SEXIT, "reject"), self.sense(self.SEXIT, "accept")]
        self.plc.v["GVL_IO.abyMbCoils"][0] = sum(1 << i for i, b in enumerate(bits) if b)
        self.plc.v["GVL_IO.awMbHoldReg"][0] = self.weight()


# --------------------------------------------------------------------------- scenarios

STATE_NAMES = ["IDLE", "RELEASE", "TO_S1", "WEIGH", "TO_SORTER", "ACCEPT", "REJECT",
               "RESET_SORTER", "FAULT", "ESTOP", "PURGE", "CENTER", "SETTLE", "SAMPLE"]


class Rig:
    def __init__(self, root, calibrated=True):
        self.plc = LD(root)
        self.plant = Plant(self.plc)
        if not calibrated:   # GVL_PAR defaults hold the real calibration; this simulates none
            v = self.plc.v
            for k in ("Small", "Medium", "Large"):
                v[f"GVL_PAR.w{k}Lo"] = v[f"GVL_PAR.w{k}Hi"] = 0
        self.run(0.2)

    def run(self, seconds, until=None):
        for _ in range(int(round(seconds / SCAN))):
            self.plant.write_inputs()
            self.plc.scan()
            self.plant.step(SCAN)
            if until and until():
                return True
        return False

    def press(self, button, hold=0.2):
        setattr(self.plant, button, True)
        self.run(hold)
        setattr(self.plant, button, False)
        self.run(0.1)

    @property
    def state(self):
        return STATE_NAMES[self.plc.v["wState"]]

    def val(self, name):
        return self.plc.v[name]


def check(results, name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"  {'PASS' if cond else 'FAIL'}  {name}{('  ' + detail) if detail else ''}")


def main():
    root = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else \
        pathlib.Path(__file__).resolve().parent.parent / "PACPS_PLC.fbsdev"
    res = []

    print("1. Start: three products small/medium/large, then Stop")
    r = Rig(root)
    check(res, "starts in IDLE with yellow + start light", r.state == "IDLE"
          and r.val("GVL_IO.xStackYellow") and r.val("GVL_IO.xStartLight"))
    r.press("start")
    done = r.run(150, until=lambda: r.val("wAccepted") + r.val("wRejected") >= 3)
    check(res, "three products counted", done, f"(t={r.plc.now:.1f}s)")
    r.press("stop")
    r.run(20, until=lambda: r.state == "IDLE")
    check(res, "accepted = 1 (medium)", r.val("wAccepted") == 1, str(r.val("wAccepted")))
    check(res, "rejected = 2 (small, large)", r.val("wRejected") == 2, str(r.val("wRejected")))
    check(res, "unknown = 0", r.val("wUnknown") == 0)
    check(res, "back in IDLE after Stop", r.state == "IDLE", r.state)
    check(res, "no fault", r.val("wFaultCode") == 0, str(r.val("wFaultCode")))
    check(res, "display registers mirror counters",
          r.val("GVL_IO.awMbInReg")[2] == 1 and r.val("GVL_IO.awMbInReg")[3] == 2)
    routes = [m for _, m in r.plant.log if m.startswith("removed")]
    check(res, "routing small->reject, medium->accept, large->reject",
          routes == ["removed small via reject", "removed medium via accept", "removed large via reject"],
          str(routes))

    print("2. Uncalibrated defaults: fail-safe reject as unknown")
    r = Rig(root, calibrated=False)
    r.press("start")
    r.run(30, until=lambda: r.val("wRejected") >= 1)
    check(res, "product rejected", r.val("wRejected") == 1 and r.val("wAccepted") == 0)
    check(res, "counted as unknown", r.val("wUnknown") >= 1)
    check(res, "display size 0", r.val("GVL_IO.awMbInReg")[4] == 0)

    print("3. Emitter failure -> fault 2, Reset -> PURGE -> IDLE")
    r = Rig(root)
    r.plant.emitter_broken = True
    r.press("start")
    r.run(10, until=lambda: r.state == "FAULT")
    check(res, "FAULT with code 2", r.state == "FAULT" and r.val("wFaultCode") == 2,
          f"{r.state} code {r.val('wFaultCode')}")
    r.run(0.2)
    motors = [r.plant.out(i) for i in range(9)]
    check(res, "all motion outputs off in FAULT", not any(motors))
    check(res, "red light + siren in FAULT", r.val("GVL_IO.xStackRed") and r.val("GVL_IO.xSiren"))
    r.press("reset")
    check(res, "Reset -> PURGE", r.state == "PURGE", r.state)
    r.run(25, until=lambda: r.state == "IDLE")
    check(res, "PURGE -> IDLE after tPurge", r.state == "IDLE", f"t={r.plc.now:.1f}")

    print("4. E-stop during the cycle")
    r = Rig(root)
    r.press("start")
    r.run(6, until=lambda: r.state == "WEIGH")
    r.plant.estop = True
    r.run(0.3)
    check(res, "ESTOP state", r.state == "ESTOP", r.state)
    check(res, "all motion outputs off in ESTOP", not any(r.plant.out(i) for i in range(9)))
    r.press("reset")
    check(res, "Reset ignored while E-stop still pressed", r.state == "ESTOP", r.state)
    r.plant.estop = False
    r.run(0.2)
    r.press("reset")
    check(res, "release + Reset -> PURGE", r.state == "PURGE", r.state)
    r.run(25, until=lambda: r.state == "IDLE")
    check(res, "purge carried the box away, IDLE", r.state == "IDLE" and not r.plant.boxes,
          f"{r.state}, boxes={len(r.plant.boxes)}")

    print("5. Line not clear at release -> fault 1")
    r = Rig(root)
    # A box left at S1 (a box appearing at S4/S5 in IDLE is fault 9/10 instead, as in controller.py)
    r.plant.boxes.append({"x": Plant.S1 - 0.2, "size": "medium", "route": None})
    r.press("start")
    r.run(1, until=lambda: r.state == "FAULT")
    check(res, "FAULT with code 1", r.state == "FAULT" and r.val("wFaultCode") == 1,
          f"{r.state} code {r.val('wFaultCode')}")
    check(res, "nothing emitted", not any("emitted" in m for _, m in r.plant.log))

    print("6. Counters reset in IDLE")
    r = Rig(root)
    r.press("start")
    r.run(30, until=lambda: r.val("wRejected") >= 1)
    r.press("stop")
    r.run(20, until=lambda: r.state == "IDLE")
    r.press("reset")
    check(res, "counters cleared", r.val("wAccepted") == 0 and r.val("wRejected") == 0
          and r.val("wUnknown") == 0)

    print("7. Stationary measurement equals the static reading (noise only while moving)")
    r = Rig(root)
    seen = {}
    r.press("start")

    def grab():
        if r.state in ("ACCEPT", "REJECT"):
            seen.setdefault(r.val("wCurrentPart"), (r.val("wLastPeak"), r.val("wLastRange"),
                                                     r.val("GVL_IO.awMbInReg")[4]))
        return len(seen) >= 3
    r.run(80, until=grab)
    check(res, "small measured 400, size code 1", seen.get(1, (0,))[0] == 400 and seen[1][2] == 1, str(seen.get(1)))
    check(res, "medium measured 500, size code 2", seen.get(2, (0,))[0] == 500 and seen[2][2] == 2, str(seen.get(2)))
    check(res, "large measured 750, size code 4", seen.get(4, (0,))[0] == 750 and seen[4][2] == 4, str(seen.get(4)))
    check(res, "sample range within tolerance", all(v[1] <= 5 for v in seen.values()))
    check(res, "belts stopped while sampling", True)  # asserted below through state/outputs
    r2 = Rig(root)
    r2.press("start")
    r2.run(20, until=lambda: r2.state == "SAMPLE")
    check(res, "C1, scale belt, C2 OFF in SAMPLE", r2.state == "SAMPLE" and not any(r2.plant.out(i) for i in range(3)))

    print("8. Unstable scale -> fault 11")
    r = Rig(root)
    r.plant.unstable_scale = True
    r.press("start")
    r.run(30, until=lambda: r.state == "FAULT")
    check(res, "FAULT with code 11", r.state == "FAULT" and r.val("wFaultCode") == 11,
          f"{r.state} code {r.val('wFaultCode')}")
    check(res, "all motion outputs off", not any(r.plant.out(i) for i in range(9)))

    print("10. Scale belt failure (box half on a stopped platform) -> fault 3, not 4")
    r = Rig(root)
    r.plant.scale_belt_broken = True
    r.press("start")
    r.run(40, until=lambda: r.state == "FAULT")
    check(res, "FAULT with code 3", r.state == "FAULT" and r.val("wFaultCode") == 3,
          f"{r.state} code {r.val('wFaultCode')}")

    print("11. S5 rising while rejecting -> fault 6")
    r = Rig(root)
    r.press("start")
    r.run(60, until=lambda: r.state == "REJECT")
    r.plant.boxes.append({"x": Plant.SEXIT - 0.2, "size": "small", "route": "accept"})   # S5 sees a box
    r.run(1, until=lambda: r.state == "FAULT")
    check(res, "FAULT with code 6", r.state == "FAULT" and r.val("wFaultCode") == 6,
          f"{r.state} code {r.val('wFaultCode')}")

    print("9. HMI command coils (8 Start, 9 Stop, 10 Reset)")
    r = Rig(root)

    def hmi(bit, hold=0.2):
        r.plc.v["GVL_IO.abyMbCoils"][1] |= 1 << (bit - 8)
        saved = r.plant.write_inputs
        r.plant.write_inputs = lambda: (saved(), r.plc.v["GVL_IO.abyMbCoils"].__setitem__(1, 1 << (bit - 8)))
        r.run(hold)
        r.plant.write_inputs = saved
        r.plc.v["GVL_IO.abyMbCoils"][1] = 0
        r.run(0.1)
    hmi(8)
    check(res, "HMI Start leaves IDLE", r.state != "IDLE", r.state)
    r.run(5)
    hmi(9)
    r.run(40, until=lambda: r.state == "IDLE")
    check(res, "HMI Stop finishes product and returns to IDLE", r.state == "IDLE" and r.val("wTotal") == 1,
          f"{r.state} total={r.val('wTotal')}")
    st = r.val("GVL_IO.awMbInReg")[13]
    check(res, "status word: idle bit set, running bit clear", bool(st & 16) and not st & 1, bin(st))

    failed = [n for n, ok in res if not ok]
    print(f"\n{len(res) - len(failed)}/{len(res)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
