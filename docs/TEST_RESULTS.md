# PACPS – Test Results (honest record)

Evidence levels: **OFF** offline LD interpreter (`sim_ld.py`, runs the exact
`PLC_PRG.prg.ld` networks against a 1-D plant model) · **BUILD** CODESYS 4 compile · **RT+FIO** CODESYS
Control Win V3 x64 runtime with the real Factory I/O scene over Modbus TCP · **HMI** operated through the
web HMI.

## 1. Build
| Date | Version | Result |
|---|---|---|
| 2026-11-30 | V8 final (246 LD networks in PLC_PRG, GVL_IO, GVL_PAR, FB_Ref) | BUILD: 0 errors, 0 warnings; downloaded and running |

## 2. Offline LD tests (final: 38/38 pass)
Normal cycle S/M/L with Stop · uncalibrated fail-safe · emitter failure (F2) + Reset/PURGE · E-stop
during cycle, Reset refused while pressed · line not clear (F1) · counter reset · stationary values
exactly 400/500/750 with spread ≤ 5 · belts OFF while sampling · unstable scale (F11) · scale belt
failure (F3) · S5 during REJECT (F6) · HMI Start/Stop coils and status word.

Bugs the offline tests found and that were fixed before live testing: double emission on entry to
RELEASE (stale step timer), part code cleared after being chosen (rung order), PURGE too short (12 s → 20 s).

## 3. Live system tests (RT+FIO)
### 3.1 Production runs
| Run | Products | Result |
|---|---|---|
| Moving-peak weighing (historical) | 20 | last 15 without faults; all rejected (no bands) – peaks not repeatable |
| Stationary, uncalibrated | 3 + 15 | 18/18 weighed, 0 faults, spreads ≤ 0.02 V |
| Calibrated | 6 | 2 accepted (medium), 4 rejected (small, large), 0 faults |
| **Endurance, final build** | **15** | **5 accepted, 10 rejected, 15/15 correct, counters +15, 0 faults** |

### 3.2 Fault and recovery suite (`fault_tests.py`)
Faults are injected with Factory I/O Web API overrides (simulated open/short circuits of real tags);
Start / Stop / Reset are issued **through the HMI**. Pass = expected state/fault code, all motion outputs
OFF, and Reset → PURGE → IDLE with an empty line.

| Test | Injection | Expected | Final build result |
|---|---|---|---|
| Stop mid-cycle | HMI Stop during CENTER | product finished and counted once, IDLE | ✅ |
| E-stop | E-stop NC opened during TO_SORTER | ESTOP, motion OFF, Reset refused while pressed | ✅ |
| Line not clear | S1 stuck ON, Start | F1, nothing emitted | ✅ |
| Missing product | Emitter Emit stuck OFF | F2 | ✅ |
| Scale-belt jam | Scale Conveyor stuck OFF | F3 or F11 (see note 1) | ✅ (F11 and F3 observed in two runs) |
| C2 jam | C2 stuck OFF with product on C2 | F4 | ✅ (2/2) |
| Unstable weight | Scale belt stuck ON during SETTLE/SAMPLE | F11 | ✅ |
| Unexpected S5 | S5 stuck ON while IDLE | F10 | ✅ |
| Unexpected S4 | S4 stuck ON while weighing | F9 | ✅ |
| Accept path blocked | C4 stuck OFF on a medium product | F5 | ✅ (2/2) |
| Reject path blocked | C3 stuck OFF on a rejected product | F6 | ✅ (2/2 after fix 2) |

### 3.3 Failures found during live testing and how they were resolved
| # | Observation | Cause | Resolution |
|---|---|---|---|
| L1 | No product ever emitted (fault 2) | Part written only 100 ms before Emit, 200 ms task: emitter saw Part = 0 | Part 1 s before a 1 s Emit pulse; 20 ms task. A ×100 scaling theory was tested and **disproved** via the Web API |
| L2 | Fault 10 in an early run | leftover test piece on the sorter (test debris) | scene reset; noted that PURGE cannot clear items resting on an idle sorter |
| L3 | Stop ignored by test script | script pressed the NC Stop button the wrong way | script fixed (press NC = open) |
| L4 | Scale-belt jam reported as F4 (C2) | box half on a stopped platform gave a stable partial reading | new check: product still on platform 5 s into TO_SORTER → F3 |
| L5 | C3 failure reported as F10 | with C3 stopped the sorter pushes the box into the S5 beam (S5 overlaps the sorter edge) | S5 rising during REJECT → F6 |
| L6 | Scale-belt jam gave F11 in one run, F3 in another; C2 jam injected while the box straddled scale/C2 gave F3 | no motor feedback: diagnosis is by symptom/location | tests corrected (C2 injected when the box is on C2; scale jam accepts F3 or F11); fault texts state the symptom |

Note 1: without motor feedback the PLC cannot distinguish *why* the platform load is wrong, only *that* it
is; both F3 and F11 stop the cell safely and point to the scale.

## 4. HMI
Status API polled during all live tests; Start/Stop/Reset commands in the fault suite were sent through the
HMI (`POST /api/cmd/...` → coils 8–10). Page checked in a browser: connection, state, counters, fault text,
alarms, process mimic. A stale socket after a PLC restart was fixed with reconnect-and-retry.

## 5. Not verified / limitations
Automatic/manual mode switching is **not implemented** (automatic only); the simulated E-stop is not a
certified safety function; PURGE does not clear an object lying on an idle sorter (sorter straight = all
outputs OFF by design); Factory I/O must be re-connected after every PLC download (no online change).
