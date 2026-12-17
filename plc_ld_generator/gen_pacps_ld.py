"""Generates the PACPS V7 Ladder Diagram controller for CODESYS 4 (PACPS_PLC.fbsdev).

The control logic is a port of pacps_cell_v7/controller.py (the V7 Python state
machine) to IEC 61131-3 Ladder Diagram: one BOOL step bit per state, transition
coils evaluated from the step bits at the start of each scan, then Set/Reset
coils that move the step bits. Faults and the E-stop are applied last so they win.

Files written (all inside PACPS_PLC.fbsdev):
  Application.iecapp^/PLC_PRG.prg.ld   the controller (Ladder Diagram)
  Application.iecapp^/GVL_IO.gvl       Modbus raw areas + named logical I/O
  Application.iecapp^/GVL_PAR.gvl      timing, calibration bands, options
  Application.iecapp^/FB_Ref.fb.ld     the existing reference FB, completed so it compiles
  Devices/ModbusTCP_Server_Device.device.json   I/O mapping of the four Modbus areas

Only element shapes verified against CODESYS 4 1.0.0.0 are used: Contact (normal,
negated, rising edge), Coil (normal, Set, Reset), ParallelClosed (OR), ParallelOpen
(several coils), FB blocks (TON, TP, R_TRIG), compare blocks (GT/GE/LT/LE/EQ/NE)
and MOVE/ADD with EN. Type-conversion blocks are not implemented in this CODESYS 4
release, so all registers and counters are WORD.

Usage:  python gen_pacps_ld.py [path\\to\\PACPS_PLC.fbsdev]
"""
import json
import pathlib
import sys
import textwrap

# --------------------------------------------------------------------------- LD model helpers

def _op(expr, neg=False, edge=None, storage=None):
    o = {"$type": "Operand", "Expression": expr}
    m = {}
    if neg:
        m["Negation"] = True
    if edge:
        m["Edge"] = edge
    if storage:
        m["Storage"] = storage
    if m:
        o["Modifier"] = {"$type": "Modifier", **m}
    return o


def C(expr):            # normally open contact
    return {"$type": "Contact", "Operand": _op(expr)}


def N(expr):            # normally closed (negated) contact
    return {"$type": "Contact", "Operand": _op(expr, neg=True)}


def Q(expr):            # coil
    return {"$type": "Coil", "Operand": _op(expr)}


def S(expr):            # set coil
    return {"$type": "Coil", "Operand": _op(expr, storage="Set")}


def R(expr):            # reset coil
    return {"$type": "Coil", "Operand": _op(expr, storage="Reset")}


def _seq(els):
    return {"$type": "Sequence", "Elements": list(els)}


def OR(*branches):      # closed parallel: each branch is an element or a list of elements in series
    return {"$type": "ParallelClosed",
            "Branches": [_seq(b if isinstance(b, list) else [b]) for b in branches]}


def _outs(coils):
    if len(coils) == 1:
        return [coils[0]]
    return [{"$type": "ParallelOpen", "Branches": [_seq([c]) for c in coils]}]


def _in(name=None, expr=None):
    pin = {"$type": "Pin"}
    if name:
        pin["Name"] = name
    if expr is None:
        sq = {"$type": "Sequence"}
    else:
        sq = _seq([{"$type": "InVariable", "Operand": _op(expr)}])
    return {"$type": "Input", "Pin": pin, "Sequence": sq}


def _out(name=None, expr=None):
    pin = {"$type": "Pin"}
    if name:
        pin["Name"] = name
    o = {"$type": "Output", "Pin": pin}
    if expr is not None:
        o["OutVariable"] = {"$type": "OutVariable", "Operand": _op(expr)}
    return o


def FB(fbtype, inst, first_pin, params, main_out, other_outs=()):
    """Function block call; first_pin is wired to the rung, main_out drives what follows."""
    ins = [_in(first_pin)] + [_in(p, e) for p, e in params]
    outs = [_out(main_out)] + [_out(p, e) for p, e in other_outs]
    return {"$type": "Block", "BlockType": fbtype, "Instance": _op(inst), "CallType": 2,
            "Inputs": ins, "Outputs": outs, "En": False, "Eno": False}


def CMP(opname, a, b):
    """Comparison box at the start of a rung: output = a <op> b."""
    return {"$type": "Block", "BlockType": opname,
            "Inputs": [_in(None, a), _in(None, b)],
            "Outputs": [_out()], "En": False, "Eno": False}


def MOVE(src, dst):
    return {"$type": "Block", "BlockType": "MOVE",
            "Inputs": [_in("EN"), _in(None, src)],
            "Outputs": [_out("ENO"), _out(None, dst)], "En": True, "Eno": True}


def _arith(op, a, b, dst):
    return {"$type": "Block", "BlockType": op,
            "Inputs": [_in("EN"), _in(None, a), _in(None, b)],
            "Outputs": [_out("ENO"), _out(None, dst)], "En": True, "Eno": True}


def MUL(a, b, dst):
    return _arith("MUL", a, b, dst)


def SUB(a, b, dst):
    return _arith("SUB", a, b, dst)


def DIV(a, b, dst):
    return _arith("DIV", a, b, dst)


def ADD(a, b, dst):
    return {"$type": "Block", "BlockType": "ADD",
            "Inputs": [_in("EN"), _in(None, a), _in(None, b)],
            "Outputs": [_out("ENO"), _out(None, dst)], "En": True, "Eno": True}


class Program:
    def __init__(self):
        self.nets = []
        self._title = None
        self._comment = None

    def section(self, title, comment):
        """Start a new section: the next network also shows the section title and explanation."""
        self._title, self._comment = title, comment

    def rung(self, cond, *outputs, title, comment):
        """One network.
        cond    : list of elements in series (contacts, OR branches, compare/FB boxes)
        outputs : coils (several -> ParallelOpen) or exactly one MOVE/ADD/SUB/DIV block
        title   : one line shown in the network header in CODESYS - WHAT the network does
        comment : shown under the title - HOW it works / WHY, and what to change to modify it
        Every network must have both (checked in main()), so the program stays self-explaining."""
        els = list(cond)
        blocks = [o for o in outputs if o["$type"] == "Block"]
        coils = [o for o in outputs if o["$type"] != "Block"]
        if blocks:
            assert len(outputs) == 1, "one block per rung"
            els += blocks
        else:
            els += _outs(coils)
        net = {"$type": "Network", "Id": f"pacps{len(self.nets) + 1:03d}"}
        if self._title:   # first network of a section: section header first
            title = f"[{self._title}]  {title}"
            if self._comment:
                comment = f"SECTION: {self._comment}\n----\n{comment}"
        net["Title"] = title
        # the CODESYS 4 LD editor does not wrap comments: break long lines here
        net["Comment"] = "\n".join(textwrap.fill(par, 110) if par else par for par in comment.split("\n"))
        self._title = self._comment = None
        net["Sequence"] = _seq(els)
        self.nets.append(net)

    def json(self):
        return json.dumps({"$type": "LadderDataModel", "Networks": self.nets}, indent=2)


# --------------------------------------------------------------------------- names

IO = "GVL_IO."
P = "GVL_PAR."
TRUE = "TRUE"

STATES = ["IDLE", "RELEASE", "TO_S1", "WEIGH", "TO_SORTER", "ACCEPT", "REJECT",
          "RESET_SORTER", "FAULT", "ESTOP", "PURGE", "CENTER", "SETTLE", "SAMPLE"]
X = {s: "X_" + s for s in STATES}          # step bits
MOTION = ["RELEASE", "TO_S1", "WEIGH", "CENTER", "SETTLE", "SAMPLE", "TO_SORTER", "ACCEPT", "REJECT",
          "RESET_SORTER"]

# Modbus layout (Factory I/O "Modbus TCP/IP Client" driver -> CODESYS ModbusTCP Server Device)
COILS = [  # Factory I/O sensors -> PLC  (coil n = abyMbCoils[n DIV 8].(n MOD 8))
    ("xStart", "Start", False),
    ("xStop", "Stop", True),                 # NC push button: pressed = coil FALSE
    ("xReset", "Reset", False),
    ("xEStop", "Emergency Stop", True),      # NC: pressed (or wire broken) = coil FALSE
    ("xS1Entry", "S1 Entry", False),
    ("xS3AtSorter", "S3 At Sorter", False),
    ("xS4RejectExit", "S4 Reject Exit", False),
    ("xS5AcceptExit", "S5 Accept Exit", False),
]
HOLDING = [("wScaleWeight", "Scale Weight")]  # Factory I/O analog sensor -> PLC
DISCRETE = [  # PLC -> Factory I/O actuators (discrete input n = abyMbDI[n DIV 8].(n MOD 8))
    ("xC1Infeed", "C1 Infeed"),
    ("xScaleConveyor", "Scale Conveyor"),
    ("xC2Sort", "C2 Sort"),
    ("xC3Reject", "C3 Reject"),
    ("xC4Accept", "C4 Accept"),
    ("xSorterPlus", "Pop Up Wheel Sorter 0 (+)"),
    ("xSorterLeft", "Pop Up Wheel Sorter 0 (Left)"),
    ("xSorterRight", "Pop Up Wheel Sorter 0 (Right)"),
    ("xEmitterEmit", "Emitter Emit"),
    ("xStackGreen", "Stack Green"),
    ("xStackYellow", "Stack Yellow"),
    ("xStackRed", "Stack Red"),
    ("xStartLight", "Start Light"),
    ("xResetLight", "Reset Light"),
    ("xSiren", "Siren"),
]
INREGS = [  # PLC -> Factory I/O integer actuators
    ("wEmitterPart", "Emitter Part"),
    ("wEmitterBase", "Emitter Base"),
    ("wDisplayAccepted", "Display Accepted"),
    ("wDisplayRejected", "Display Rejected"),
    ("wDisplaySize", "Display Size"),
]

FAULTS = [  # (transition coil, code, text)
    ("T_F01_LineBusy", 1, "Line not clear before release (S1/S3/S4/S5 ON)"),
    ("T_F02_NoS1", 2, "No product at S1 Entry (emitter or infeed problem)"),
    ("T_F03_ScaleJam", 3, "Product did not reach or leave the scale (jam on infeed or scale belt)"),
    ("T_F03_StuckOnScale", 3, "Product still on the scale platform after tScaleClear (scale belt jam)"),
    ("T_F04_C2Jam", 4, "Product did not reach the sorter (jam on C2)"),
    ("T_F05_AcceptBlocked", 5, "Accepted product did not reach S5 (accept path blocked)"),
    ("T_F06_RejectBlocked", 6, "Rejected product did not reach S4 (reject path blocked)"),
    ("T_F06_RejectWrongWay", 6, "S5 rose during REJECT: product not leaving the sorter towards C3"),
    ("T_F07_NotRemoved", 7, "Exit sensor did not clear (product not removed)"),
    ("T_F08_UnexpS3", 8, "Unexpected product at sorter (tracking lost)"),
    ("T_F09_UnexpS4", 9, "Unexpected product at reject exit"),
    ("T_F10_UnexpS5", 10, "Unexpected product at accept exit"),
    ("T_F11_Unstable", 11, "Scale reading unstable or invalid during stationary weighing"),
]
HMI_COILS = [  # written by the HMI (Factory I/O writes coils 0..7 only): momentary TRUE = pressed
    ("xHmiStart", 8), ("xHmiStop", 9), ("xHmiReset", 10),
]


# --------------------------------------------------------------------------- comment texts
# These texts appear in the CODESYS editor (network comments and variable comments).
# Keep them up to date when you change the logic.

STATE_DESC = {
    "IDLE": "waiting for Start; all belts off, yellow + Start lights on",
    "RELEASE": "part code written to the Emitter, then Emit pulsed: creates ONE box",
    "TO_S1": "C1 carries the new box to sensor S1 Entry",
    "WEIGH": "C1 + scale belt run until the scale feels a load (> wPresence)",
    "TO_SORTER": "scale belt + C2 carry the weighed box to S3 at the sorter",
    "ACCEPT": "sorter straight, C2 + C4 carry the box to S5 (accept exit)",
    "REJECT": "sorter (+) and Right, C2 + C3 carry the box to S4 (reject exit)",
    "RESET_SORTER": "sorter back to straight; exit belt runs on; wait until the exit is clear",
    "FAULT": "fault: all belts stopped, red light + siren, wFaultCode says why. Reset -> PURGE",
    "ESTOP": "emergency stop: everything off. Release E-stop, then Reset -> PURGE",
    "PURGE": "all belts run for tPurge to empty the line, then IDLE",
    "CENTER": "belts keep running tCenter after load detection so the WHOLE box is on the platform",
    "SETTLE": "all belts stopped; wait tSettle for the scale reading to settle",
    "SAMPLE": "belts stopped; take wSamplesRequired readings, mean = stationary weight",
}

TRANS_DESC = {
    "T_IdleStart": "IDLE and Start pressed (E-stop not pressed) -> start production, go to RELEASE",
    "T_IdleResetCounters": "IDLE and Reset pressed -> clear the counters",
    "T_StopRequest": "Stop pressed while a product is moving -> finish this product, then IDLE",
    "T_ReleaseDone": "RELEASE: Emit pulse finished (tEmitEnd) -> TO_S1",
    "T_AtS1": "TO_S1: box reached S1 Entry -> WEIGH",
    "T_LoadDetected": "WEIGH: scale reading above wPresence -> CENTER",
    "T_Centered": "CENTER: tCenter elapsed -> SETTLE (belts stop)",
    "T_Settled": "SETTLE: tSettle elapsed -> SAMPLE",
    "T_Measured": "SAMPLE: complete, stable and valid sample set -> TO_SORTER",
    "T_Resample": "SAMPLE: sample set complete but unstable/invalid -> take a new set",
    "T_AtSorter": "TO_SORTER: box arrived at S3 (sorter)",
    "T_Classify": "one-scan pulse: classify the box now (accept or reject)",
    "T_ToAccept": "classification: size is accepted -> ACCEPT",
    "T_ToReject": "classification: size not accepted or unknown -> REJECT",
    "T_AcceptCounted": "ACCEPT: box reached S5 (rising edge) -> count it, RESET_SORTER",
    "T_RejectCounted": "REJECT: box reached S4 (rising edge) -> count it, RESET_SORTER",
    "T_ResetSorterDone": "RESET_SORTER: sorter returned, exits clear, run-on finished",
    "T_ToIdle": "product finished and Stop requested (or not running) -> IDLE",
    "T_NextProduct": "product finished and still running -> next product (RELEASE)",
    "T_PurgeDone": "PURGE: tPurge elapsed -> IDLE",
    "T_FaultReset": "FAULT and Reset pressed -> PURGE",
    "T_EStopReset": "ESTOP: E-stop released and Reset pressed -> PURGE",
    "T_EnterEStop": "E-stop pressed (or NC wire broken / Factory I/O disconnected) -> ESTOP",
}
for _coil, _code, _text in FAULTS:
    TRANS_DESC[_coil] = f"fault F{_code:02d}: {_text}"

STEP_TIME_CHECKS = [  # (output, compare, GVL_PAR time, meaning)
    ("xEtEmitDelay", "GE", "tEmitDelay", "RELEASE: part code has been on the Emitter long enough -> Emit may start"),
    ("xEtEmitEnd", "GE", "tEmitEnd", "RELEASE: Emit pulse is over -> T_ReleaseDone"),
    ("xToEmitToS1", "GT", "tEmitToS1", "TO_S1 watchdog: box should have reached S1 by now -> fault F02"),
    ("xToOffScale", "GT", "tS1ToOffScale", "WEIGH watchdog: scale should have felt the box by now -> fault F03"),
    ("xToScaleToS3", "GT", "tScaleToS3", "TO_SORTER watchdog: box should have reached S3 -> fault F04"),
    ("xToAccept", "GT", "tS3ToAcceptExit", "ACCEPT watchdog: box should have reached S5 -> fault F05"),
    ("xToReject", "GT", "tS3ToRejectExit", "REJECT watchdog: box should have reached S4 -> fault F06"),
    ("xEtSorterReturn", "GE", "tSorterReturn", "RESET_SORTER: sorter has had time to return to straight"),
    ("xToNotRemoved", "GT", "tNotRemoved", "RESET_SORTER watchdog: exit sensor still ON -> fault F07"),
    ("xEtPurge", "GE", "tPurge", "PURGE has run long enough -> IDLE"),
    ("xEtCenter", "GE", "tCenter", "CENTER done -> stop the belts (SETTLE)"),
    ("xEtSettle", "GE", "tSettle", "SETTLE done -> start sampling"),
    ("xToStable", "GT", "tStableTimeout", "SAMPLE watchdog: no stable sample set -> fault F11"),
    ("xToScaleClear", "GT", "tScaleClear", "TO_SORTER: box should have left the platform -> fault F03 (stuck on scale)"),
]

EDGES = [  # (signal, R_TRIG instance, one-scan output, used for)
    ("xStart", "rtStart", "xStartRE", "Start button: starts production in IDLE"),
    ("xStop", "rtStop", "xStopRE", "Stop button: requests stop after the current product"),
    ("xReset", "rtReset", "xResetRE", "Reset button: clears counters (IDLE) or leaves FAULT/ESTOP"),
    ("xS3AtSorter", "rtS3", "xS3RE", "S3 at sorter: unexpected-arrival check (F08)"),
    ("xS4RejectExit", "rtS4", "xS4RE", "S4 reject exit: counts a rejected box; unexpected arrival = F09"),
    ("xS5AcceptExit", "rtS5", "xS5RE", "S5 accept exit: counts an accepted box; unexpected arrival = F10"),
]

HOW_TO_MODIFY = (
    "HOW TO MODIFY THIS PROGRAM: it is generated by gen_pacps_ld.py. Change the "
    "generator (it holds these same comments), run  python gen_pacps_ld.py PACPS_PLC.fbsdev, then "
    "python sim_ld.py PACPS_PLC.fbsdev (offline tests), then Build and Download in CODESYS. "
    "Edits made by hand in this editor are lost the next time the generator runs. "
    "Times, weight bands and which sizes are accepted are in GVL_PAR (no logic change needed). "
    "Structure: 0 init, 1 inputs, 2 edges/timers, 3 conditions, 4 transitions, 5 data, "
    "6 step bits, 7 state number, 8 outputs, 9 Modbus/HMI output mapping. "
    "Reading order inside one scan matters: transitions (4) are computed from the step bits as they "
    "were at the start of the scan, then section 6 moves the step bits; faults and E-stop come last "
    "so they always win.")


def build_program():
    p = Program()
    io = lambda n: IO + n

    # ---------------------------------------------------------------- 0. init
    p.section("0  Initialisation", HOW_TO_MODIFY)
    p.rung([N("xInitDone")], S(X["IDLE"]), S("xInitDone"),
           title="First scan: start in IDLE",
           comment="xInitDone is FALSE only in the very first scan after a download or cold start, "
                   "so X_IDLE is set once and xInitDone is latched so this never runs again. "
                   "All other step bits start FALSE.")

    # ---------------------------------------------------------------- 1. inputs
    p.section("1  Input mapping (Modbus -> logical inputs)",
              "Factory I/O writes its sensors and buttons to the Modbus server's coils (raw array "
              "GVL_IO.abyMbCoils). These networks copy each coil bit to a named BOOL in GVL_IO so the "
              "rest of the program never uses raw addresses. Stop and Emergency Stop are NC buttons, "
              "so 'pressed' = coil FALSE and the contact is inverted. Coils 8..10 are written by the "
              "web HMI and OR-ed with the panel buttons. To move a signal to another coil, change the "
              "COILS list in the generator AND the mapping in Factory I/O's Modbus driver.")
    bitof = lambda n: f"{io('abyMbCoils')}[{n // 8}].{n % 8}"
    hmi = {"xStart": 8, "xStop": 9, "xReset": 10}   # HMI pushbuttons OR-ed with the panel buttons
    for n, (name, tag, active_low) in enumerate(COILS):
        panel = N(bitof(n)) if active_low else C(bitof(n))
        cond = [OR(panel, C(bitof(hmi[name])))] if name in hmi else [panel]
        text = f"Coil {n} ({bitof(n)}) = Factory I/O tag '{tag}'. "
        if active_low:
            text += ("NC contact: the coil is TRUE while NOT pressed, so a normally-closed contact "
                     "makes the logical signal TRUE = pressed. A broken wire or a lost Modbus "
                     "connection also reads as 'pressed' (fail-safe). ")
        else:
            text += f"TRUE = {'pressed' if name in hmi else 'sensor beam blocked (box present)'}. "
        if name in hmi:
            text += f"Parallel branch: HMI coil {hmi[name]} ({bitof(hmi[name])}) does the same as the panel button."
        p.rung(cond, Q(io(name)),
               title=f"{tag} -> {name}" + (f" (or HMI coil {hmi[name]})" if name in hmi else ""),
               comment=text)
    for n, (name, tag) in enumerate(HOLDING):
        p.rung([C(TRUE)], MOVE(f"{io('awMbHoldReg')}[{n}]", io(name)), title=f"{tag} -> {name}",
               comment=f"Holding register {n} = Factory I/O '{tag}' (0..10 V sent as an integer, "
                       "volts x 100, e.g. 499 = 4.99 V). Copied every scan; all weight limits in "
                       "GVL_PAR use the same units.")

    # ---------------------------------------------------------------- 2. edges, timers
    p.section("2  Edge detection",
              "R_TRIG gives a TRUE for exactly one scan when its input goes FALSE -> TRUE. Buttons "
              "and exit sensors are used through these pulses so that holding a button, or a box "
              "standing on a sensor, acts only once.")
    for sig, inst, out, use in EDGES:
        p.rung([C(io(sig)), FB("R_TRIG", inst, "CLK", [], "Q")], Q(out),
               title=f"Rising edge of {sig} -> {out}",
               comment=f"{out} is TRUE for one scan when {sig} switches on. Used for: {use}.")
    p.section("2  State timer",
              "tState = time spent in the current step. Every timeout and timed action in section 3 "
              "compares tState with a time from GVL_PAR.")
    p.rung([N("xStateChanged")], FB("TON", "tonState", "IN", [("PT", "T#1H")], "Q",
                                    [("ET", "tState")]),
           title="Step timer tState",
           comment="TON runs while the step stays the same. xStateChanged (section 7) is TRUE for one "
                   "scan when the state number changes; the NC contact then drops IN for that scan, "
                   "which resets the timer to 0 for the new step. PT = 1 h is only an upper limit; "
                   "ET (elapsed time) is what is used.")
    p.section("2  Flasher", "Blink signal for the stack lights (1 s period).")
    p.rung([N("xFlashQ"), FB("TON", "tonFlash", "IN", [("PT", "T#1S")], "Q")], Q("xFlashQ"),
           title="Free-running 1 s timer",
           comment="When tonFlash reaches 1 s, xFlashQ goes TRUE; next scan the NC contact xFlashQ "
                   "opens, which resets the timer, and it starts again. Result: tonFlash.ET counts "
                   "0 -> 1 s over and over. Change T#1S to change the blink period.")
    p.rung([CMP("LT", "tonFlash.ET", "T#500MS")], Q("xFlash"),
           title="xFlash: ON for the first half of each second",
           comment="xFlash = elapsed time < 500 ms -> 0.5 s ON / 0.5 s OFF. Used in section 8 for "
                   "flashing lights (fault, E-stop, purge, stopping).")

    # ---------------------------------------------------------------- 3. conditions
    p.section("3  Step time comparisons",
              "Each network compares the step timer tState with one time from GVL_PAR. 'xEt...' = "
              "a planned time has elapsed (normal sequence); 'xTo...' = a watchdog timeout (leads to "
              "a fault). To change a time, edit GVL_PAR - not these networks.")
    for out, opn, par, meaning in STEP_TIME_CHECKS:
        sym = {"GE": ">=", "GT": ">"}[opn]
        p.rung([CMP(opn, "tState", P + par)], Q(out),
               title=f"{out} := tState {sym} {par}", comment=meaning + ".")

    p.section("3  Scale presence",
              "A box starts to load the platform when Scale Weight > wPresence. A non-zero reading does "
              "NOT prove the whole box is on the platform: CENTER keeps the belts running for tCenter "
              "after presence before the stationary measurement.")
    p.rung([CMP("GT", io("wScaleWeight"), P + "wPresence")], Q("xAbovePresence"),
           title="xAbovePresence: something is on the scale",
           comment="Used to detect the box arriving (WEIGH), to check that it left (fault F03 stuck "
                   "on scale) and in xLineBusy.")

    p.section("3  Stationary sampling",
              "In SAMPLE a sample is taken every tSampleInterval: running min, max and sum of "
              "wSamplesRequired readings. Valid = (max - min) <= wStableTol and min > wPresence. "
              "Representative value = mean of the samples (equal to the median within the tolerance). "
              "The sample data itself is updated in section 5 'Stationary weighing'.")
    p.rung([C(X["SAMPLE"]), N("xSampleTickQ"),
            FB("TON", "tonSample", "IN", [("PT", P + "tSampleInterval")], "Q")], Q("xSampleTickQ"),
           title="Sample clock (every tSampleInterval)",
           comment="Same self-resetting timer trick as the flasher: in SAMPLE, xSampleTickQ is TRUE "
                   "for one scan every tSampleInterval (100 ms).")
    p.rung([C("xSampleTickQ"), C(X["SAMPLE"])], Q("xSampleNow"),
           title="xSampleNow: take one sample in this scan",
           comment="One-scan pulse that triggers the min/max/sum/count update in section 5.")
    p.rung([CMP("LT", io("wScaleWeight"), "wSmpMin")], Q("xLtMin"),
           title="xLtMin: reading below the lowest sample so far",
           comment="If TRUE when a sample is taken, wSmpMin is replaced by the reading.")
    p.rung([CMP("GT", io("wScaleWeight"), "wSmpMax")], Q("xGtMax"),
           title="xGtMax: reading above the highest sample so far",
           comment="If TRUE when a sample is taken, wSmpMax is replaced by the reading.")
    p.rung([CMP("GE", "wSmpCount", P + "wSamplesRequired")], Q("xSamplesDone"),
           title="xSamplesDone: enough samples taken",
           comment="wSamplesRequired (GVL_PAR, 5) samples collected; no more samples are added "
                   "until the set is restarted.")
    p.rung([C("TRUE")], SUB("wSmpMax", "wSmpMin", "wSmpRange"),
           title="wSmpRange := wSmpMax - wSmpMin",
           comment="Spread of the current sample set. A small spread means the reading is stable.")
    p.rung([CMP("LE", "wSmpRange", P + "wStableTol")], Q("xRangeOk"),
           title="xRangeOk: spread within wStableTol",
           comment="wStableTol = 5 (0.05 V). A larger spread means the box is moving or only partly "
                   "on the platform.")
    p.rung([CMP("GT", "wSmpMin", P + "wPresence")], Q("xMinPresent"),
           title="xMinPresent: every sample saw a load",
           comment="Even the lowest sample is above wPresence, so the scale was never empty during "
                   "the set.")
    p.rung([C("xRangeOk"), C("xMinPresent")], Q("xSamplesValid"),
           title="xSamplesValid: stable AND loaded",
           comment="Checked when xSamplesDone: valid -> T_Measured, not valid -> T_Resample.")

    p.section("3  Size bands",
              "A stationary measurement inside exactly one calibrated band gives that size. No band "
              "(unknown), more than one band (ambiguous) or no valid measurement -> reject. Band "
              "limits wSmallLo..wLargeHi are in GVL_PAR (Appendix D of the project report explains how "
              "they were found).")
    for size in ("Small", "Medium", "Large"):
        p.rung([CMP("GE", "wPeak", P + f"w{size}Lo")], Q(f"xGe{size}Lo"),
               title=f"xGe{size}Lo := wPeak >= w{size}Lo",
               comment=f"Measured weight is at or above the lower limit of the {size.lower()} band.")
        p.rung([CMP("LE", "wPeak", P + f"w{size}Hi")], Q(f"xLe{size}Hi"),
               title=f"xLe{size}Hi := wPeak <= w{size}Hi",
               comment=f"Measured weight is at or below the upper limit of the {size.lower()} band.")
        p.rung([C(f"xGe{size}Lo"), C(f"xLe{size}Hi")], Q(f"xHit{size}"),
               title=f"xHit{size}: weight inside the {size.lower()} band",
               comment="Both limits satisfied (series contacts = AND).")
    for size, others in (("Small", "medium or large"), ("Medium", "small or large"),
                         ("Large", "small or medium")):
        cond = [C("xOnScale")] + [C(f"xHit{s}") if s == size else N(f"xHit{s}")
                                  for s in ("Small", "Medium", "Large")]
        p.rung(cond, Q(f"xSize{size}"),
               title=f"xSize{size}: product is {size.upper()}",
               comment=f"A valid measurement exists (xOnScale), it is in the {size.lower()} band and "
                       f"NOT in the {others} band (NC contacts) - exactly one band.")
    p.rung([N("xSizeSmall"), N("xSizeMedium"), N("xSizeLarge")], Q("xSizeUnknown"),
           title="xSizeUnknown: no size could be determined",
           comment="No band, two bands, or no valid measurement. Such a box is rejected and counted "
                   "in wUnknown.")
    p.rung([OR([C("xSizeSmall"), C(P + "xAcceptSmall")],
               [C("xSizeMedium"), C(P + "xAcceptMedium")],
               [C("xSizeLarge"), C(P + "xAcceptLarge")])], Q("xDecisionAccept"),
           title="xDecisionAccept: this size is to be accepted",
           comment="Three parallel branches (OR), each = size AND 'accept this size' option from "
                   "GVL_PAR. Now only medium is accepted (xAcceptMedium = TRUE). To accept another "
                   "size, change GVL_PAR - no logic change needed.")

    p.section("3  Line status", "Summary signals used by the transitions, faults and outputs.")
    p.rung([OR(C(io("xS1Entry")), C(io("xS3AtSorter")), C(io("xS4RejectExit")),
               C(io("xS5AcceptExit")), C("xAbovePresence"))], Q("xLineBusy"),
           title="Line busy: any product sensor ON or a load on the scale",
           comment="Before a new box is released the line must be empty; otherwise fault F01.")
    p.rung([N(io("xS4RejectExit")), N(io("xS5AcceptExit"))], Q("xExitClear"),
           title="xExitClear: both exit sensors free",
           comment="The finished box has left the exit sensors (taken by the remover).")
    p.rung([OR(*[C(X[s]) for s in MOTION])], Q("xMotion"),
           title="xMotion: a product is being processed",
           comment="TRUE in any production step (" + ", ".join(MOTION) + "). Drives the green light "
                   "and allows the Stop request.")

    # ---------------------------------------------------------------- 4. transitions
    p.section("4  Transitions",
              "Each network decides ONE possible step change and writes it to a transition coil "
              "T_... . Nothing moves yet: section 6 applies the transitions. All transitions are "
              "evaluated from the step bits as they were at the start of the scan, so the order of "
              "these networks does not matter. Pattern: step bit (where are we?) AND condition (what "
              "happened?).")

    def T(name, cond, how):
        p.rung(cond, Q(name), title=f"{name}: {TRANS_DESC[name]}", comment=how)

    T("T_IdleStart", [C(X["IDLE"]), C("xStartRE"), N(io("xEStop"))],
      "X_IDLE AND Start edge AND NOT E-stop. Also sets xRunning (section 5).")
    T("T_IdleResetCounters", [C(X["IDLE"]), C("xResetRE"), N(io("xEStop"))],
      "X_IDLE AND Reset edge AND NOT E-stop. Counters are cleared in section 5.")
    T("T_StopRequest", [C("xMotion"), C("xStopRE"), C("xRunning")],
      "Producing AND Stop edge AND running. Sets xStopReq; the sequence continues until the "
      "current box is counted, then T_ToIdle.")
    T("T_ReleaseDone", [C(X["RELEASE"]), C("xEtEmitEnd")], "X_RELEASE AND tState >= tEmitEnd.")
    T("T_AtS1", [C(X["TO_S1"]), C(io("xS1Entry"))], "X_TO_S1 AND sensor S1 Entry ON.")
    T("T_LoadDetected", [C(X["WEIGH"]), C("xAbovePresence")],
      "X_WEIGH AND scale reading > wPresence (the box is starting to load the platform).")
    T("T_Centered", [C(X["CENTER"]), C("xEtCenter")], "X_CENTER AND tState >= tCenter.")
    T("T_Settled", [C(X["SETTLE"]), C("xEtSettle")],
      "X_SETTLE AND tState >= tSettle. Also starts a new sample set (section 5).")
    T("T_Measured", [C(X["SAMPLE"]), C("xSamplesDone"), C("xSamplesValid")],
      "X_SAMPLE AND enough samples AND the set is valid. Section 5 then stores the mean in wPeak.")
    T("T_Resample", [C(X["SAMPLE"]), C("xSamplesDone"), N("xSamplesValid")],
      "X_SAMPLE AND enough samples but NOT valid. Stays in SAMPLE and starts a new set; if no "
      "valid set arrives within tStableTimeout -> fault F11.")
    T("T_AtSorter", [C(X["TO_SORTER"]), C(io("xS3AtSorter"))], "X_TO_SORTER AND sensor S3 ON.")
    T("T_Classify", [C("T_AtSorter")],
      "Copy of T_AtSorter, kept as a separate name so the classification networks read clearly.")
    T("T_ToAccept", [C("T_Classify"), C("xDecisionAccept")],
      "Classify AND the size is accepted (section 3 'Size bands').")
    T("T_ToReject", [C("T_Classify"), N("xDecisionAccept")],
      "Classify AND NOT accepted (wrong size or unknown).")
    T("T_AcceptCounted", [C(X["ACCEPT"]), C("xS5RE")], "X_ACCEPT AND rising edge of S5.")
    T("T_RejectCounted", [C(X["REJECT"]), C("xS4RE")], "X_REJECT AND rising edge of S4.")
    T("T_ResetSorterDone", [C(X["RESET_SORTER"]), C("xEtSorterReturn"), C("xExitClear"),
                            N("xRunonActive")],
      "X_RESET_SORTER AND sorter return time elapsed AND both exits clear AND exit run-on finished. "
      "Then T_ToIdle or T_NextProduct decides where to go.")
    T("T_ToIdle", [C("T_ResetSorterDone"), OR(C("xStopReq"), N("xRunning"))],
      "Product done AND (Stop was requested OR not running).")
    T("T_NextProduct", [C("T_ResetSorterDone"), N("xStopReq"), C("xRunning")],
      "Product done AND no Stop request AND running: continuous production.")
    T("T_PurgeDone", [C(X["PURGE"]), C("xEtPurge")], "X_PURGE AND tState >= tPurge.")
    T("T_FaultReset", [C(X["FAULT"]), C("xResetRE")],
      "X_FAULT AND Reset edge. The line is purged before the next Start because the box "
      "position is unknown after a fault.")
    T("T_EStopReset", [C(X["ESTOP"]), N(io("xEStop")), C("xResetRE")],
      "X_ESTOP AND E-stop released AND Reset edge. Reset is refused while E-stop is still pressed.")
    T("T_EnterEStop", [C(io("xEStop")), N(X["ESTOP"])],
      "E-stop active AND not already in ESTOP. Works in every step. NOTE: simulated E-stop only, "
      "not a certified safety function.")

    p.section("4  Fault transitions",
              "Watchdog timeouts and plausibility checks. Diagnosis is by symptom and location (there "
              "is no motor feedback): a timeout says WHERE the box got stuck. Each fault coil makes "
              "xAnyFault TRUE, which moves the sequence to FAULT (section 6) and stores the code in "
              "wFaultCode (section 5). To add a fault: add it to the FAULTS list in the generator, "
              "write its network here, and add a test in sim_ld.py.")
    T("T_F01_LineBusy", [C(X["RELEASE"]), N("xEtEmitDelay"), C("xLineBusy")],
      "In RELEASE, before Emit (tState < tEmitDelay), a sensor or the scale is still busy -> a box "
      "is left on the line; releasing another would mix them up.")
    T("T_F02_NoS1", [C(X["TO_S1"]), N(io("xS1Entry")), C("xToEmitToS1")],
      "In TO_S1, S1 still OFF after tEmitToS1 -> no box was created or C1 is not moving.")
    p.rung([C(X["WEIGH"]), N("xAbovePresence"), C("xToOffScale")], Q("T_F03_ScaleJam"),
           title="F03: no load on the scale within tS1ToOffScale after S1",
           comment="In WEIGH, the scale still reads empty after tS1ToOffScale -> box stuck between S1 "
                   "and the scale (C1 or scale belt).")
    p.rung([C(X["TO_SORTER"]), C("xAbovePresence"), C("xToScaleClear")], Q("T_F03_StuckOnScale"),
           title="F03: product has not left the platform (partial load on a stopped scale belt)",
           comment="In TO_SORTER, the scale still feels a load after tScaleClear -> the scale belt "
                   "is not carrying the box away. Same code F03 because the location is the same.")
    T("T_F04_C2Jam", [C(X["TO_SORTER"]), N(io("xS3AtSorter")), C("xToScaleToS3")],
      "In TO_SORTER, S3 still OFF after tScaleToS3 -> box stuck on C2.")
    T("T_F05_AcceptBlocked", [C(X["ACCEPT"]), N("xS5RE"), C("xToAccept")],
      "In ACCEPT, no S5 edge within tS3ToAcceptExit -> straight path (sorter/C4) blocked.")
    T("T_F06_RejectBlocked", [C(X["REJECT"]), N("xS4RE"), C("xToReject")],
      "In REJECT, no S4 edge within tS3ToRejectExit -> reject path (sorter/C3) blocked.")
    T("T_F07_NotRemoved", [C(X["RESET_SORTER"]), N("T_ResetSorterDone"), C("xToNotRemoved")],
      "In RESET_SORTER, the exit has not become clear within tNotRemoved -> box not taken away.")
    T("T_F08_UnexpS3", [OR(C(X["RELEASE"]), C(X["TO_S1"])), C("xS3RE")],
      "S3 switches on while the current box is still at the start of the line -> a second box "
      "exists, tracking lost.")
    T("T_F09_UnexpS4", [N(X["ESTOP"]), N(X["FAULT"]), N(X["PURGE"]), N(X["REJECT"]),
                        N(X["RESET_SORTER"]), C("xS4RE")],
      "S4 edge in any step where no rejected box is expected (NOT ESTOP/FAULT/PURGE/REJECT/"
      "RESET_SORTER).")
    T("T_F10_UnexpS5", [N(X["ESTOP"]), N(X["FAULT"]), N(X["PURGE"]), N(X["ACCEPT"]), N(X["REJECT"]),
                        N(X["RESET_SORTER"]), C("xS5RE")],
      "S5 edge in any step where no accepted box is expected. REJECT is excluded here because "
      "that case is F06 (next networks).")
    p.rung([C(X["REJECT"]), C("xS5RE")], Q("T_F06_RejectWrongWay"),
           title="F06: S5 beam (overlaps the sorter's far edge) sees the rejected product -> blocked at sorter",
           comment="Found in live testing: when C3 does not move, the rejected box is pushed into "
                   "the S5 beam. So S5 during REJECT means the reject path is blocked (F06).")
    p.rung([C(X["SAMPLE"]), N("T_Measured"), C("xToStable")], Q("T_F11_Unstable"),
           title="F11: no stable, valid set of samples within tStableTimeout",
           comment="In SAMPLE, still no valid set after tStableTimeout -> scale reading noisy or box "
                   "only partly on the platform.")
    p.rung([OR(*[C(f[0]) for f in FAULTS])], Q("xAnyFault"),
           title="xAnyFault: at least one fault transition is active",
           comment="OR of all fault coils above. Section 6 uses it to go to FAULT; section 5 stops "
                   "the run.")

    # ---------------------------------------------------------------- 5. data actions
    p.section("5  Run / stop flags",
              "xRunning = production started with Start; xStopReq = Stop pressed, finish the current "
              "product first.")
    p.rung([C("T_IdleStart")], S("xRunning"), title="Start -> xRunning := TRUE",
           comment="Set coil: stays TRUE until reset below.")
    p.rung([C("T_StopRequest")], S("xStopReq"), title="Stop -> xStopReq := TRUE",
           comment="Remembers the Stop request until the current box is finished.")
    p.rung([OR(C("T_ToIdle"), C("xAnyFault"), C("T_EnterEStop"))], R("xRunning"), R("xStopReq"),
           title="Back to IDLE, fault or E-stop -> clear xRunning and xStopReq",
           comment="Reset coils, placed after the Set networks so the reset wins in the same scan. "
                   "After a fault or E-stop the operator must press Start again.")

    p.section("5  Counters", "Reset in IDLE with the Reset button. Unknown counts products rejected "
              "because their size could not be determined.")
    for cnt in ("wAccepted", "wRejected", "wUnknown"):
        p.rung([C("T_IdleResetCounters")], MOVE("0", cnt), title=f"Reset counter {cnt} := 0",
               comment="Reset pressed in IDLE.")
    p.rung([C("T_AcceptCounted")], ADD("wAccepted", "1", "wAccepted"),
           title="Accepted box counted: wAccepted := wAccepted + 1",
           comment="T_AcceptCounted is a one-scan pulse, so the counter increases by exactly 1.")
    p.rung([C("T_RejectCounted")], ADD("wRejected", "1", "wRejected"),
           title="Rejected box counted: wRejected := wRejected + 1",
           comment="T_RejectCounted is a one-scan pulse, so the counter increases by exactly 1.")
    p.rung([C("T_Classify"), C("xSizeUnknown")], ADD("wUnknown", "1", "wUnknown"),
           title="Unknown size: wUnknown := wUnknown + 1",
           comment="Counted at classification. Such boxes are also counted in wRejected when they "
                   "reach S4.")

    p.section("5  Part selection", "On every entry into RELEASE the next part of the production cycle "
              "small -> medium -> large is chosen (part codes in GVL_PAR). wCycleIdx 0/1/2 = "
              "small/medium/large. To change the mix, change these networks or the part codes.")
    p.rung([OR(C("T_ResetSorterDone"), C("T_PurgeDone"))], MOVE("0", "wCurrentPart"),
           title="Product finished: no part (must run before the next part is chosen)",
           comment="wCurrentPart := 0 so the Emitter cannot create a box by mistake. This network must "
                   "come BEFORE the part-selection networks: with T_NextProduct both happen in the "
                   "same scan and the new part must win.")
    p.rung([OR(C("T_IdleStart"), C("T_NextProduct"))], Q("xEnterRelease"),
           title="xEnterRelease: a new product starts in this scan",
           comment="Both transitions that lead into RELEASE.")
    for idx, size in enumerate(("Small", "Medium", "Large")):
        p.rung([CMP("EQ", "wCycleIdx", str(idx))], Q(f"xCycle{size}"),
               title=f"xCycle{size} := (wCycleIdx = {idx})",
               comment=f"Position {idx} of the cycle is a {size.lower()} part.")
        p.rung([C("xEnterRelease"), C(f"xCycle{size}")], MOVE(P + f"wPart{size}", "wCurrentPart"),
               title=f"Choose {size.lower()} part: wCurrentPart := wPart{size}",
               comment="Part code for the Factory I/O Emitter (sent in section 8 'Registers').")
    p.rung([C("xEnterRelease")], ADD("wCycleIdx", "1", "wCycleIdx"),
           title="Next position in the cycle: wCycleIdx + 1",
           comment="Runs after the part has been chosen in this scan.")
    p.rung([CMP("GE", "wCycleIdx", "3")], Q("xCycleWrap"),
           title="xCycleWrap: end of the 3-part cycle",
           comment="wCycleIdx reached 3.")
    p.rung([C("xCycleWrap")], MOVE("0", "wCycleIdx"),
           title="Wrap around: wCycleIdx := 0",
           comment="Next part is small again.")

    p.section("5  Stationary weighing",
              "wPeak holds the representative stationary measurement of the current product; xOnScale = "
              "a valid measurement exists. A new set of samples starts on entry to SAMPLE and after "
              "every unstable set. (The name wPeak is historical: it is the mean of the samples.)")
    p.rung([C("T_AtS1")], MOVE("0", "wPeak"), title="New box at S1: clear wPeak",
           comment="Forget the previous box's measurement.")
    p.rung([C("T_AtS1")], R("xOnScale"), title="New box at S1: no valid measurement yet",
           comment="xOnScale stays FALSE until T_Measured.")
    p.rung([OR(C("T_Settled"), C("T_Resample"))], Q("xSmpInit"),
           title="xSmpInit: start a new sample set",
           comment="On entry to SAMPLE and after an unstable set.")
    p.rung([C("xSmpInit")], MOVE("0", "wSmpCount"), title="New set: wSmpCount := 0",
           comment="No samples yet.")
    p.rung([C("xSmpInit")], MOVE("0", "wSmpSum"), title="New set: wSmpSum := 0",
           comment="Sum of the readings, used for the mean.")
    p.rung([C("xSmpInit")], MOVE("0", "wSmpMax"), title="New set: wSmpMax := 0",
           comment="Lowest possible value, so the first sample becomes the maximum.")
    p.rung([C("xSmpInit")], MOVE("16#FFFF", "wSmpMin"), title="New set: wSmpMin := 16#FFFF",
           comment="Highest possible WORD value, so the first sample becomes the minimum.")
    p.rung([C("xSampleNow"), N("xSamplesDone"), C("xLtMin")], MOVE(io("wScaleWeight"), "wSmpMin"),
           title="Sample: new minimum",
           comment="Sample tick AND set not yet complete AND reading < wSmpMin.")
    p.rung([C("xSampleNow"), N("xSamplesDone"), C("xGtMax")], MOVE(io("wScaleWeight"), "wSmpMax"),
           title="Sample: new maximum",
           comment="Sample tick AND set not yet complete AND reading > wSmpMax.")
    p.rung([C("xSampleNow"), N("xSamplesDone")], ADD("wSmpSum", io("wScaleWeight"), "wSmpSum"),
           title="Sample: add the reading to wSmpSum",
           comment="5 x max 1000 = 5000, fits in a WORD.")
    p.rung([C("xSampleNow"), N("xSamplesDone")], ADD("wSmpCount", "1", "wSmpCount"),
           title="Sample: wSmpCount + 1",
           comment="When it reaches wSamplesRequired, xSamplesDone becomes TRUE.")
    p.rung([C("T_Measured")], DIV("wSmpSum", "wSmpCount", "wPeak"),
           title="Measurement result: wPeak := mean of the samples",
           comment="wSmpSum / wSmpCount (integer division). This value is classified in section 3 "
                   "'Size bands'.")
    p.rung([C("T_Measured")], S("xOnScale"), title="xOnScale := TRUE (valid measurement)",
           comment="Enables the size bits xSizeSmall/Medium/Large.")
    p.rung([C("T_Measured")], MOVE("wSmpRange", "wLastRange"), title="Store the spread for the HMI",
           comment="wLastRange = max - min of the accepted set (shown on the HMI).")

    p.section("5  Classification result", "Display Size: 1 small, 2 medium, 4 large, 0 unknown.")
    for size in ("Small", "Medium", "Large"):
        p.rung([C("T_Classify"), C(f"xSize{size}")], MOVE(P + f"wPart{size}", "wLastSize"),
               title=f"Classified {size.lower()}: wLastSize := wPart{size}",
               comment="Shown on the Factory I/O size display and on the HMI.")
    p.rung([C("T_Classify"), C("xSizeUnknown")], MOVE("0", "wLastSize"),
           title="Classified unknown: wLastSize := 0", comment="0 = no size.")
    p.rung([C("T_Classify")], MOVE("wPeak", "wLastPeak"), title="Store the classified weight",
           comment="wLastPeak keeps the measurement of the last classified box for the HMI.")

    p.section("5  Exit run-on", "After a count the exit belts run on (tExitRunon) to carry the box "
              "into the remover.")
    p.rung([OR(C("T_AcceptCounted"), C("T_RejectCounted"))], Q("xCountPulse"),
           title="xCountPulse: a box was just counted", comment="Starts the run-on pulse.")
    p.rung([C("xCountPulse"), FB("TP", "tpRunon", "IN", [("PT", P + "tExitRunon")], "Q")],
           Q("xRunonActive"),
           title="Run-on pulse tExitRunon -> xRunonActive",
           comment="TP = pulse timer: Q stays TRUE for exactly PT after the input edge. While "
                   "TRUE, C3 and C4 keep running (section 8).")

    p.section("5  Fault code", "wFaultCode keeps the first-detected cause until Reset (0 = none). "
              "The HMI shows the matching text; Appendix C of the project report lists all codes.")
    for coil, code, text in FAULTS:
        p.rung([C(coil), N(X["FAULT"])], MOVE(str(code), "wFaultCode"), title=f"F{code:02d}: {text}",
               comment=f"{coil} AND not yet in FAULT -> wFaultCode := {code}. The NC contact X_FAULT "
                       "keeps the FIRST fault; later symptoms do not overwrite it.")
    p.rung([C("T_FaultReset")], MOVE("0", "wFaultCode"), title="Reset: wFaultCode := 0",
           comment="Fault acknowledged with Reset.")

    # ---------------------------------------------------------------- 6. step bits
    p.section("6  Sequence (step bits)",
              "This is where the state machine actually moves. Each step has one BOOL step bit "
              "X_<STATE>; exactly one is TRUE. A transition SETS the new step and RESETS the old one. "
              "Normal transitions first, then faults, then E-stop: networks further down win. To add "
              "a step: add it to STATES, write its transition in section 4, add a line to 'moves', "
              "and drive its outputs in section 8.")
    moves = [
        ("T_IdleStart", "RELEASE", ["IDLE"]),
        ("T_ReleaseDone", "TO_S1", ["RELEASE"]),
        ("T_AtS1", "WEIGH", ["TO_S1"]),
        ("T_LoadDetected", "CENTER", ["WEIGH"]),
        ("T_Centered", "SETTLE", ["CENTER"]),
        ("T_Settled", "SAMPLE", ["SETTLE"]),
        ("T_Measured", "TO_SORTER", ["SAMPLE"]),
        ("T_ToAccept", "ACCEPT", ["TO_SORTER"]),
        ("T_ToReject", "REJECT", ["TO_SORTER"]),
        ("T_AcceptCounted", "RESET_SORTER", ["ACCEPT"]),
        ("T_RejectCounted", "RESET_SORTER", ["REJECT"]),
        ("T_ToIdle", "IDLE", ["RESET_SORTER"]),
        ("T_NextProduct", "RELEASE", ["RESET_SORTER"]),
        ("T_PurgeDone", "IDLE", ["PURGE"]),
        ("T_FaultReset", "PURGE", ["FAULT"]),
        ("T_EStopReset", "PURGE", ["ESTOP"]),
    ]
    for t, to, frm in moves:
        p.rung([C(t)], S(X[to]), *[R(X[f]) for f in frm], title=f"{t}: {' / '.join(frm)} -> {to}",
               comment=f"{TRANS_DESC[t]}.\nNew step {to}: {STATE_DESC[to]}.")
    p.rung([C("xAnyFault")], S(X["FAULT"]), *[R(X[s]) for s in STATES if s not in ("FAULT", "ESTOP")],
           title="Any fault -> FAULT",
           comment="Sets X_FAULT and resets every step bit except FAULT and ESTOP (an E-stop "
                   "already active stays active). Comes after the normal transitions, so it wins.")
    p.rung([C("T_EnterEStop")], S(X["ESTOP"]), *[R(X[s]) for s in STATES if s != "ESTOP"],
           title="Emergency stop -> ESTOP (absolute priority)",
           comment="Last network of the sequence: sets X_ESTOP and resets ALL other step bits, "
                   "including FAULT. Nothing after this can start a belt.")

    # ---------------------------------------------------------------- 7. state number
    p.section("7  State number", "wState for HMI/diagnostics: 0 IDLE, 1 RELEASE, 2 TO_S1, 3 WEIGH, "
              "4 TO_SORTER, 5 ACCEPT, 6 REJECT, 7 RESET_SORTER, 8 FAULT, 9 ESTOP, 10 PURGE, "
              "11 CENTER, 12 SETTLE, 13 SAMPLE. The HMI (index.html) uses the same numbers.")
    for n, s in enumerate(STATES):
        p.rung([C(X[s])], MOVE(str(n), "wState"), title=f"X_{s} -> wState := {n}",
               comment=f"{s}: {STATE_DESC[s]}.")
    p.rung([CMP("NE", "wState", "wStatePrev")], Q("xStateChanged"),
           title="xStateChanged: the step changed in this scan",
           comment="Restarts the step timer tState (section 2) and blocks Emit in the first scan of "
                   "RELEASE (section 8).")
    p.rung([C(TRUE)], MOVE("wState", "wStatePrev"), title="Remember the state for the next scan",
           comment="wStatePrev starts at 16#FFFF so the first scan also counts as a change.")

    # ---------------------------------------------------------------- 8. outputs
    p.section("8  Conveyors", "Outputs are driven only from step bits (each output has one network). "
              "IDLE, FAULT and ESTOP: everything off (no step drives a belt there). "
              "SETTLE and SAMPLE: C1, scale belt and C2 stopped for the stationary measurement. "
              "To change when a belt runs, add or remove a step contact in its OR.")
    p.rung([OR(C(X["TO_S1"]), C(X["WEIGH"]), C(X["CENTER"]), C(X["PURGE"]))], Q(io("xC1Infeed")),
           title="C1 Infeed conveyor",
           comment="Runs in TO_S1, WEIGH, CENTER and PURGE. Stopped in RELEASE so the Emitter "
                   "creates only one box.")
    p.rung([OR(C(X["WEIGH"]), C(X["CENTER"]), C(X["TO_SORTER"]), C(X["PURGE"]))],
           Q(io("xScaleConveyor")),
           title="Scale conveyor",
           comment="Runs in WEIGH, CENTER, TO_SORTER and PURGE. Stopped in SETTLE/SAMPLE for "
                   "weighing at standstill.")
    p.rung([OR(C(X["TO_SORTER"]), C(X["ACCEPT"]), C(X["REJECT"]), C(X["PURGE"]))],
           Q(io("xC2Sort")),
           title="C2 Sort conveyor",
           comment="Runs in TO_SORTER, ACCEPT, REJECT and PURGE.")
    p.rung([C("xRunonActive"), N(X["ESTOP"]), N(X["FAULT"]), N(X["IDLE"])], Q("xRunonOut"),
           title="xRunonOut: exit run-on allowed",
           comment="Run-on pulse active, but never in ESTOP, FAULT or IDLE.")
    p.rung([OR(C(X["REJECT"]), C(X["PURGE"]), C("xRunonOut"))], Q(io("xC3Reject")),
           title="C3 Reject conveyor",
           comment="Runs in REJECT, PURGE and during the exit run-on.")
    p.rung([OR(C(X["ACCEPT"]), C(X["PURGE"]), C("xRunonOut"))], Q(io("xC4Accept")),
           title="C4 Accept conveyor",
           comment="Runs in ACCEPT, PURGE and during the exit run-on.")

    p.section("8  Pop-Up Wheel Sorter",
              "Straight = (+), Left, Right all OFF (or (+) only if xStraightUsesPlus). Reject = (+) and "
              "Right together. Interlocks: Left is never ON; Right only together with (+). "
              "No position feedback: the route is checked by S4/S5 (faults F05/F06/F10).")
    p.rung([OR(C(X["REJECT"]), [OR(C(X["ACCEPT"]), C(X["PURGE"])), C(P + "xStraightUsesPlus")])],
           Q(io("xSorterPlus")),
           title="Sorter (+) wheels raised",
           comment="ON in REJECT. In ACCEPT/PURGE only if GVL_PAR.xStraightUsesPlus = TRUE "
                   "(currently FALSE: straight = all off).")
    p.rung([C(X["REJECT"]), C(io("xSorterPlus"))], Q(io("xSorterRight")),
           title="Sorter Right (reject direction)",
           comment="Only in REJECT and only while (+) is ON (interlock).")
    p.rung([C(TRUE)], R(io("xSorterLeft")), title="Interlock: Left never commanded",
           comment="This cell does not use the left direction; the reset coil keeps it OFF.")

    p.section("8  Emitter", "Part (and Base = 0) are written first; Emit rises tEmitDelay later for "
              "tEmitPulse, with C1 stopped. NOT xStateChanged: in the scan that enters RELEASE, tState "
              "still holds the previous step's time and must not trigger an emission.")
    p.rung([C(X["RELEASE"]), N("xStateChanged"), C("xEtEmitDelay"), N("xEtEmitEnd"),
            N("T_F01_LineBusy")], Q(io("xEmitterEmit")),
           title="Emitter Emit (creates one box)",
           comment="X_RELEASE AND not the first scan AND tEmitDelay <= tState < tEmitEnd AND no "
                   "line-busy fault. Emit is ON for (tEmitEnd - tEmitDelay) = 1 s.")

    p.section("8  Indicators", "Stack light: red = fault/E-stop, yellow = idle/purge, green = "
              "producing. Flashing uses xFlash.")
    p.rung([OR([C(X["ESTOP"]), C("xFlash")], C(X["FAULT"]))], Q(io("xStackRed")),
           title="Red light",
           comment="Flashing in ESTOP, steady in FAULT.")
    p.rung([OR([C(X["ESTOP"]), N(io("xEStop")), C("xFlash")], [C(X["FAULT"]), C("xFlash")])],
           Q(io("xResetLight")),
           title="Reset button light",
           comment="Flashes when Reset is possible: in FAULT, or in ESTOP once the E-stop is released.")
    p.rung([OR(C(X["ESTOP"]), C(X["FAULT"]))], Q(io("xSiren")), title="Siren",
           comment="ON in ESTOP and FAULT.")
    p.rung([OR(C(X["IDLE"]), [C(X["PURGE"]), C("xFlash")])], Q(io("xStackYellow")),
           title="Yellow light",
           comment="Steady in IDLE (ready), flashing during PURGE.")
    p.rung([C(X["IDLE"])], Q(io("xStartLight")), title="Start button light",
           comment="ON in IDLE: Start is possible.")
    p.rung([C("xMotion"), OR(N("xStopReq"), C("xFlash"))], Q(io("xStackGreen")),
           title="Green light",
           comment="Steady while producing; flashing after Stop while the last box is finished.")

    p.section("8  Registers", "Integer values for Factory I/O (emitter and panel displays).")
    p.rung([C(TRUE)], MOVE("wCurrentPart", io("wEmitterPart")), title="Emitter Part code",
           comment="1 small, 2 medium, 4 large, 0 none (chosen in section 5 'Part selection').")
    p.rung([C(TRUE)], MOVE("0", io("wEmitterBase")), title="Emitter Base = 0",
           comment="No pallet/base under the box.")
    p.rung([C(TRUE)], MOVE("wAccepted", io("wDisplayAccepted")), title="Display: accepted count",
           comment="Panel display in Factory I/O.")
    p.rung([C(TRUE)], MOVE("wRejected", io("wDisplayRejected")), title="Display: rejected count",
           comment="Panel display in Factory I/O.")
    p.rung([C(TRUE)], MOVE("wLastSize", io("wDisplaySize")), title="Display: last size",
           comment="1 small, 2 medium, 4 large, 0 unknown.")

    # ---------------------------------------------------------------- 9. output mapping
    p.section("9  Output mapping (logical outputs -> Modbus)",
              "Factory I/O reads its actuators from the server's discrete inputs (raw array "
              "GVL_IO.abyMbDI) and input registers (GVL_IO.awMbInReg). To move an actuator, change "
              "the DISCRETE/INREGS lists in the generator AND the Factory I/O driver mapping.")
    for n, (name, tag) in enumerate(DISCRETE):
        p.rung([C(io(name))], Q(f"{io('abyMbDI')}[{n // 8}].{n % 8}"), title=f"{name} -> {tag}",
               comment=f"Discrete input {n} ({io('abyMbDI')}[{n // 8}].{n % 8}) = Factory I/O "
                       f"actuator '{tag}'.")
    p.section("9  Integer actuators",
              "Sent unscaled: Factory I/O's Modbus 'Scale' applies to Float tags only (verified with "
              "the Web API: Emitter Part receives the register value as is).")
    for n, (name, tag) in enumerate(INREGS):
        p.rung([C(TRUE)], MOVE(io(name), f"{io('awMbInReg')}[{n}]"), title=f"{name} -> {tag}",
               comment=f"Input register {n} = Factory I/O '{tag}'.")
    p.section("9  HMI / diagnostics input registers 5..15",
              "Not used by Factory I/O; read by the web HMI (pacps_hmi.py) over Modbus. See HMI_IR "
              "in the generator and Appendix B of the project report. If you add a register here, also read it in the HMI.")
    p.rung([C(TRUE)], ADD("wAccepted", "wRejected", "wTotal"), title="wTotal := accepted + rejected",
           comment="Total boxes finished, for the HMI.")
    for n, var in HMI_IR:
        p.rung([C(TRUE)], MOVE(var, f"{io('awMbInReg')}[{n}]"), title=f"{var} -> input register {n}",
               comment=f"HMI reads {var} from input register {n}.")
    for b, cond in HMI_STATUS_BITS:
        p.rung([C(cond)], Q(f"{io('awMbInReg')}[13].{b}"), title=f"status bit {b} <- {cond}",
               comment=f"Input register 13 is a bit field for the HMI; bit {b} = {cond}.")
    return p


HMI_IR = [(5, "wState"), (6, "wFaultCode"), (7, "wLastPeak"), (8, "wAccepted"), (9, "wRejected"),
          (10, "wUnknown"), (11, "wTotal"), (12, "wLastSize"), (14, "wLastRange"),
          (15, "wCurrentPart")]
HMI_STATUS_BITS = [(0, "xRunning"), (1, "xStopReq"), (2, "GVL_IO.xEStop"), (3, "X_FAULT"),
                   (4, "X_IDLE"), (5, "xMotion"), (6, "X_ESTOP"), (7, "xOnScale")]


# --------------------------------------------------------------------------- declarations

PRG_VARS = """PROGRAM PLC_PRG
(* =====================================================================================
   PACPS Smart Manufacturing Cell - Ladder Diagram controller (CODESYS 4, Factory I/O).
   One box at a time: release -> weigh at standstill -> classify by size -> accept
   (medium, straight to C4) or reject (small/large/unknown, right to C3) -> count.

   HOW TO MODIFY (for future students):
   - This program is GENERATED by gen_pacps_ld.py. Change the generator,
     then run:   python gen_pacps_ld.py PACPS_PLC.fbsdev
                 python sim_ld.py PACPS_PLC.fbsdev        (offline tests, all must pass)
     then Build + Download in CODESYS. Hand edits in this editor are overwritten by the next
     generator run.
   - Times, weight bands and accepted sizes: GVL_PAR (no logic change needed).
   - Signal names and Modbus addresses: GVL_IO and Appendix B of the project report.
   - Every network has a title and a comment explaining what it does; Appendix C of the
     project report describes the design, Appendix E the tests.
   Naming: X_<STATE> = step bit, T_<name> = transition (one scan), x = BOOL, w = WORD,
   t = TIME, ton/tp/rt = timer / pulse / rising-edge instances.
   ===================================================================================== *)
VAR
    xInitDone : BOOL;             (* FALSE only in the first scan after download / cold start *)

    (* ---- step bits: exactly one is TRUE = the current step of the sequence ---- *)
{steps}

    (* ---- edge detection (section 2): one-scan pulses ---- *)
    rtStart : R_TRIG;             (* rising edge of xStart *)
    rtStop : R_TRIG;              (* rising edge of xStop *)
    rtReset : R_TRIG;             (* rising edge of xReset *)
    rtS3 : R_TRIG;                (* rising edge of S3 at sorter *)
    rtS4 : R_TRIG;                (* rising edge of S4 reject exit *)
    rtS5 : R_TRIG;                (* rising edge of S5 accept exit *)
    xStartRE : BOOL;              (* Start pressed (one scan) *)
    xStopRE : BOOL;               (* Stop pressed (one scan) *)
    xResetRE : BOOL;              (* Reset pressed (one scan) *)
    xS3RE : BOOL;                 (* box arrived at S3 (one scan) *)
    xS4RE : BOOL;                 (* box arrived at S4 (one scan) *)
    xS5RE : BOOL;                 (* box arrived at S5 (one scan) *)

    (* ---- timers ---- *)
    tonState : TON;               (* step timer, restarted on every step change *)
    tState : TIME;                (* time spent in the current step *)
    xStateChanged : BOOL;         (* TRUE for one scan when the step changed *)
    tonFlash : TON;               (* free-running 1 s timer for blinking *)
    xFlashQ : BOOL;               (* tonFlash done (restarts it) *)
    xFlash : BOOL;                (* blink signal 0.5 s ON / 0.5 s OFF *)
    tpRunon : TP;                 (* exit belt run-on pulse (tExitRunon) *)
    xRunonActive : BOOL;          (* run-on pulse active *)
    xRunonOut : BOOL;             (* run-on allowed to drive C3/C4 (not in IDLE/FAULT/ESTOP) *)
    xCountPulse : BOOL;           (* a box was counted in this scan (starts the run-on) *)

    (* ---- step time comparisons (section 3): xEt = planned time elapsed, xTo = watchdog timeout ---- *)
    xEtEmitDelay : BOOL;          (* RELEASE: Emit may start *)
    xEtEmitEnd : BOOL;            (* RELEASE: Emit pulse over *)
    xToEmitToS1 : BOOL;           (* timeout: box not at S1 (F02) *)
    xToOffScale : BOOL;           (* timeout: no load on the scale (F03) *)
    xToScaleToS3 : BOOL;          (* timeout: box not at S3 (F04) *)
    xToAccept : BOOL;             (* timeout: box not at S5 (F05) *)
    xToReject : BOOL;             (* timeout: box not at S4 (F06) *)
    xEtSorterReturn : BOOL;       (* sorter had time to return to straight *)
    xToNotRemoved : BOOL;         (* timeout: exit not clear (F07) *)
    xEtPurge : BOOL;              (* PURGE finished *)
    xEtCenter : BOOL;             (* CENTER finished *)
    xEtSettle : BOOL;             (* SETTLE finished *)
    xToStable : BOOL;             (* timeout: no stable sample set (F11) *)
    xToScaleClear : BOOL;         (* timeout: box still on the platform (F03) *)

    (* ---- stationary weighing (sections 3 and 5); weights in volts x 100 ---- *)
    wPeak : WORD;                 (* stationary measurement of the current product (mean of samples) *)
    wLastPeak : WORD;             (* measurement of the last classified product *)
    xOnScale : BOOL;              (* a valid stationary measurement exists for the current product *)
    xAbovePresence : BOOL;        (* scale reading > wPresence: something is on the platform *)
    tonSample : TON;              (* sample clock *)
    xSampleTickQ : BOOL;          (* sample clock done (restarts it) *)
    xSampleNow : BOOL;            (* take one sample in this scan *)
    xSmpInit : BOOL;              (* start a new sample set in this scan *)
    xLtMin : BOOL;                (* reading < wSmpMin *)
    xGtMax : BOOL;                (* reading > wSmpMax *)
    xSamplesDone : BOOL;          (* wSamplesRequired samples taken *)
    xRangeOk : BOOL;              (* spread <= wStableTol *)
    xMinPresent : BOOL;           (* lowest sample still above wPresence *)
    xSamplesValid : BOOL;         (* sample set stable and loaded *)
    wSmpCount : WORD;             (* samples in the current set *)
    wSmpSum : WORD;               (* sum of the samples (for the mean) *)
    wSmpMin : WORD;               (* lowest sample of the set *)
    wSmpMax : WORD;               (* highest sample of the set *)
    wSmpRange : WORD;             (* wSmpMax - wSmpMin *)
    wLastRange : WORD;            (* max - min of the accepted sample set *)
    wTotal : WORD;                (* accepted + rejected *)

    (* ---- size classification (section 3 'Size bands') ---- *)
    xGeSmallLo : BOOL;  xLeSmallHi : BOOL;  xHitSmall : BOOL;      (* wPeak >= lo, <= hi, inside small band *)
    xGeMediumLo : BOOL;  xLeMediumHi : BOOL;  xHitMedium : BOOL;   (* same for the medium band *)
    xGeLargeLo : BOOL;  xLeLargeHi : BOOL;  xHitLarge : BOOL;      (* same for the large band *)
    xSizeSmall : BOOL;            (* valid measurement in the small band only *)
    xSizeMedium : BOOL;           (* valid measurement in the medium band only *)
    xSizeLarge : BOOL;            (* valid measurement in the large band only *)
    xSizeUnknown : BOOL;          (* no band, two bands or no valid measurement *)
    xDecisionAccept : BOOL;       (* size is accepted according to GVL_PAR.xAccept... *)
    wLastSize : WORD;             (* 1 small, 2 medium, 4 large, 0 unknown *)

    (* ---- line status ---- *)
    xLineBusy : BOOL;             (* any product sensor ON or load on the scale *)
    xExitClear : BOOL;            (* S4 and S5 both free *)
    xMotion : BOOL;               (* in a production step (a box is being processed) *)

    (* ---- run control ---- *)
    xRunning : BOOL;              (* production started with Start *)
    xStopReq : BOOL;              (* Stop pressed: finish the current product *)

    (* ---- production cycle small -> medium -> large ---- *)
    xEnterRelease : BOOL;         (* a new product starts in this scan *)
    wCycleIdx : WORD;             (* 0 small, 1 medium, 2 large *)
    xCycleSmall : BOOL;  xCycleMedium : BOOL;  xCycleLarge : BOOL;  (* wCycleIdx = 0 / 1 / 2 *)
    xCycleWrap : BOOL;            (* wCycleIdx reached 3 -> back to 0 *)
    wCurrentPart : WORD;          (* part code being emitted, 0 = none *)

    (* ---- counters ---- *)
    wAccepted : WORD;             (* boxes that reached S5 *)
    wRejected : WORD;             (* boxes that reached S4 *)
    wUnknown : WORD;              (* boxes rejected because their size was unknown *)

    (* ---- diagnostics ---- *)
    wState : WORD;                (* current step number (see section 7), shown on the HMI *)
    wStatePrev : WORD := 16#FFFF; (* step number of the previous scan *)
    wFaultCode : WORD;            (* first fault code 1..11, 0 = none; see section 5 'Fault code' *)
    xAnyFault : BOOL;             (* at least one fault transition active *)

    (* ---- transitions (section 4): TRUE for one scan when the step change happens ---- *)
{trans}
END_VAR
"""

TRANSITIONS = ["T_IdleStart", "T_IdleResetCounters", "T_StopRequest", "T_ReleaseDone", "T_AtS1",
               "T_LoadDetected", "T_Centered", "T_Settled", "T_Measured", "T_Resample",
               "T_AtSorter", "T_Classify", "T_ToAccept", "T_ToReject",
               "T_AcceptCounted", "T_RejectCounted", "T_ResetSorterDone", "T_ToIdle", "T_NextProduct",
               "T_PurgeDone", "T_FaultReset", "T_EStopReset", "T_EnterEStop"] + [f[0] for f in FAULTS]


def _decl(name, typ, text):
    return f"    {name + ' : ' + typ + ';':<30}(* {text} *)"


def prg_source(p):
    steps = "\n".join(_decl(X[s], "BOOL", f"{n:2d} {s}: {STATE_DESC[s]}") for n, s in enumerate(STATES))
    trans = "\n".join(_decl(t, "BOOL", TRANS_DESC[t]) for t in TRANSITIONS)
    head = PRG_VARS.replace("{steps}", steps).replace("{trans}", trans)
    return head + "__BEGIN_IMPLEMENTATION('LD')\n" + p.json() + "\n__END_IMPLEMENTATION\nEND_PROGRAM\n"


def gvl_io():
    lines = ["{attribute 'qualified_only'}", "NAMESPACE GVL_IO", "VAR_GLOBAL",
             "    (* Raw Modbus areas of ModbusTCP_Server_Device (mapped in its I/O Mapping).",
             "       Factory I/O = Modbus TCP/IP Client, 127.0.0.1:502, slave ID 1. *)",
             "    abyMbCoils : ARRAY[0..1] OF BYTE;    (* coils 0..7: sensors (Factory I/O); 8..10: HMI Start/Stop/Reset *)",
             "    awMbHoldReg : ARRAY[0..7] OF WORD;   (* holding registers 0..7: analog sensors *)",
             "    abyMbDI : ARRAY[0..3] OF BYTE;       (* discrete inputs 0..31: actuators, read by Factory I/O *)",
             "    awMbInReg : ARRAY[0..15] OF WORD;    (* input registers 0..4: Factory I/O; 5..15: HMI data *)",
             "", "    (* Logical inputs: TRUE = pressed / detecting (NC buttons already inverted) *)"]
    for n, (name, tag, low) in enumerate(COILS):
        lines.append(f"    {name} : BOOL;    (* coil {n}: {tag}{' (NC)' if low else ''} *)")
    for n, (name, tag) in enumerate(HOLDING):
        lines.append(f"    {name} : WORD;    (* holding register {n}: {tag} *)")
    lines += ["", "    (* Logical outputs *)"]
    for n, (name, tag) in enumerate(DISCRETE):
        lines.append(f"    {name} : BOOL;    (* discrete input {n}: {tag} *)")
    for n, (name, tag) in enumerate(INREGS):
        lines.append(f"    {name} : WORD;    (* input register {n}: {tag} *)")
    lines += ["END_VAR", "END_NAMESPACE", ""]
    return "\n".join(lines)


GVL_PAR = """{attribute 'qualified_only'}
NAMESPACE GVL_PAR
VAR_GLOBAL
    (* ---- Timing (pacps_cell_v7/config.json timing_s) ---- *)
    tEmitDelay : TIME := T#1S;          (* Part/Base written, then Emit: Factory I/O must see Part first *)
    tEmitEnd : TIME := T#2S;            (* tEmitDelay + 1 s Emit pulse (C1 stopped, so one box only) *)
    tEmitToS1 : TIME := T#6S;
    tS1ToOffScale : TIME := T#12S;
    tScaleToS3 : TIME := T#10S;
    tS3ToRejectExit : TIME := T#8S;
    tS3ToAcceptExit : TIME := T#8S;
    tSorterReturn : TIME := T#1S;
    tPurge : TIME := T#20S;             (* longest path C1 -> remover is ~9 m at ~0.5 m/s *)
    tExitRunon : TIME := T#3S;
    tNotRemoved : TIME := T#9S;         (* sorter_return + exit_runon + 5 s *)

    (* ---- Stationary weighing (units: Scale Weight register = volts x 100) ---- *)
    wPresence : WORD := 100;            (* load detection only (> 1.00 V); empty scale reads ~0 *)
    tCenter : TIME := T#1500MS;         (* belts keep running after load detection to centre the box *)
    tSettle : TIME := T#500MS;          (* all belts stopped before sampling *)
    tSampleInterval : TIME := T#100MS;
    wSamplesRequired : WORD := 5;
    wStableTol : WORD := 5;             (* max - min of one sample set, 0.05 V *)
    tStableTimeout : TIME := T#3S;      (* no stable valid set within this time -> fault 11 *)
    tScaleClear : TIME := T#5S;         (* box must have left the platform this long into TO_SORTER *)

    (* ---- Size bands (same units), calibrated 2026-11-30 in Factory I/O from 6 stationary
       measurements per size (report Appendix D): small 3.99-4.00 V, medium 4.99-5.00 V,
       large 7.49 V. Bands = measured range widened by 0.25 x gap to the neighbour; readings in
       the dead zones between bands are 'unknown' and rejected. *)
    wSmallLo : WORD := 375;   wSmallHi : WORD := 424;
    wMediumLo : WORD := 475;  wMediumHi : WORD := 562;
    wLargeLo : WORD := 687;   wLargeHi : WORD := 811;

    (* ---- Sorting ---- *)
    xAcceptSmall : BOOL := FALSE;
    xAcceptMedium : BOOL := TRUE;       (* accept_sizes = [medium] *)
    xAcceptLarge : BOOL := FALSE;
    xStraightUsesPlus : BOOL := FALSE;  (* sorter.straight_uses_plus *)

    (* ---- Emitter part codes (part_codes; Factory I/O Part bitmask 1/2/4) ---- *)
    wPartSmall : WORD := 1;
    wPartMedium : WORD := 2;
    wPartLarge : WORD := 4;
END_VAR
END_NAMESPACE
"""


FB_REF = """FUNCTION_BLOCK FB_Ref
(* Reference block: one example of each basic LD element used in PLC_PRG. *)
VAR_INPUT
    xNO_In : BOOL;
    xNC_In : BOOL;
    xSet : BOOL;
    xReset : BOOL;
    xTimer_In : BOOL;
    rActual : REAL;
    rLimit : REAL;
    iSource : INT;
    xEdge_In : BOOL;
END_VAR

VAR_OUTPUT
    qNO_Out : BOOL;
    qNC_Out : BOOL;
    qLatch : BOOL;
    qTimer_Done : BOOL;
    qAbove : BOOL;
    iDest : INT;
    qEdge_Out : BOOL;
END_VAR

VAR
    tonRef : TON;
    trigRef : R_TRIG;
END_VAR
"""


def fb_ref_source():
    p = Program()
    p.rung([C("xNO_In")], Q("qNO_Out"), title="Normally open contact",
           comment="Output is TRUE while the input is TRUE.")
    p.rung([N("xNC_In")], Q("qNC_Out"), title="Normally closed contact",
           comment="Output is TRUE while the input is FALSE (used for NC buttons and 'NOT' conditions).")
    p.rung([C("xSet")], S("qLatch"), title="Latch: set",
           comment="Set coil: qLatch becomes TRUE and stays TRUE (used for step bits in PLC_PRG).")
    p.rung([C("xReset")], R("qLatch"), title="Latch: reset (wins, evaluated last)",
           comment="Reset coil: qLatch becomes FALSE. Being the later network, reset wins if both are TRUE.")
    p.rung([C("xTimer_In"), FB("TON", "tonRef", "IN", [("PT", "T#2S")], "Q")], Q("qTimer_Done"),
           title="On-delay timer 2 s",
           comment="TON: Q goes TRUE when IN has been TRUE for PT; IN FALSE resets it.")
    p.rung([CMP("GT", "rActual", "rLimit")], Q("qAbove"), title="Comparison",
           comment="Compare box: output TRUE when rActual > rLimit.")
    p.rung([C("TRUE")], MOVE("iSource", "iDest"), title="Move",
           comment="MOVE copies the input to the output whenever EN is TRUE.")
    p.rung([C("xEdge_In"), FB("R_TRIG", "trigRef", "CLK", [], "Q")], Q("qEdge_Out"),
           title="Rising edge",
           comment="R_TRIG: Q is TRUE for one scan when CLK goes FALSE -> TRUE.")
    return FB_REF + "__BEGIN_IMPLEMENTATION('LD')\n" + p.json() + "\n__END_IMPLEMENTATION\nEND_FUNCTION_BLOCK\n"


def update_device(dev_file):
    d = json.loads(dev_file.read_text(encoding="utf-8"))
    ext = d["extensions"]["modbus.tcp.serverdevice"]
    cfg = ext["configuration"]
    cfg.update({"port": 502, "holdingRegisters": 8, "writeableHoldingRegisters": True,
                "inputRegisters": 16, "enableDiscreteBitAreas": True, "coils": 16, "discreteInputs": 32,
                "addressCoils": 0, "addressDiscreteInputs": 0, "addressHoldingRegisters": 0,
                "addressInputRegisters": 0})
    ext["ioMapping"] = {
        "inputMappings": [],
        "outputMappings": [
            {"name": "Input Registers", "mappingTarget": "GVL_IO.awMbInReg"},
            {"name": "Discrete Inputs", "mappingTarget": "GVL_IO.abyMbDI"},
        ],
        "bidirectionalMappings": [
            {"name": "Holding Registers", "mappingTarget": "GVL_IO.awMbHoldReg"},
            {"name": "Coils", "mappingTarget": "GVL_IO.abyMbCoils"},
        ],
    }
    dev_file.write_text(json.dumps(d, indent="\t") + "\n", encoding="utf-8")


def write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")
    print("wrote", path)


def main():
    root = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else \
        pathlib.Path(__file__).resolve().parent.parent / "PACPS_PLC.fbsdev"
    app = root / "Application.iecapp^"
    prog = build_program()
    bare = [n["Id"] for n in prog.nets if not n.get("Title") or not n.get("Comment")]
    assert not bare, f"networks without title/comment: {bare}"   # keep the program self-explaining
    write(app / "GVL_IO.gvl", gvl_io())
    write(app / "GVL_PAR.gvl", GVL_PAR)
    write(app / "FB_Ref.fb.ld", fb_ref_source())
    write(app / "PLC_PRG.prg.ld", prg_source(prog))
    update_device(root / "Devices" / "ModbusTCP_Server_Device.device.json")
    tc_file = app / "TaskConfiguration.json"
    tc = json.loads(tc_file.read_text(encoding="utf-8"))
    tc["taskGroups"][0]["tasks"]["DefaultTask"]["interval"] = 20000   # us: 20 ms scan
    tc_file.write_text(json.dumps(tc, indent="\t") + "\n", encoding="utf-8")
    print("DefaultTask interval set to 20 ms")
    print("updated", root / "Devices" / "ModbusTCP_Server_Device.device.json")
    print(f"{len(prog.nets)} networks in PLC_PRG")


if __name__ == "__main__":
    main()
