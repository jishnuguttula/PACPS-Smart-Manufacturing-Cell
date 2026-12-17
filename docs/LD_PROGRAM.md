# PACPS – Ladder Diagram program explained

CODESYS 4 project `PACPS_PLC.fbsdev` (workspace `PACPS_CODESYS_Workspace.fbsws`), application objects:

| Object | Language | Content |
|---|---|---|
| `PLC_PRG` | LD | the controller – 246 titled networks in 9 sections |
| `GVL_IO` | GVL | raw Modbus arrays + named logical I/O |
| `GVL_PAR` | GVL | timing, weighing and calibration parameters, accept rules, part codes |
| `FB_Ref` | LD | reference block demonstrating each LD element (NO/NC contact, latch, TON, compare, MOVE, R_TRIG) |
| `DefaultTask` | – | cyclic, 20 ms, calls `PLC_PRG` |

`PLC_PRG` is produced by `gen_pacps_ld.py` (a port of the V7 Python controller); the
generated file is ordinary CODESYS 4 Ladder that opens, edits, compiles and monitors in the IDE. Editing the
generator and regenerating keeps 246 networks consistent; hand edits in the IDE are also possible
(but are overwritten the next time the generator runs).

### Comments for future modification (added 2026-12-03)
Every network in `PLC_PRG` and `FB_Ref` has a **title** (what the network does) and a **comment** (how it
works, why, and what to change to modify it). The first network of each section also carries the section
explanation, and network 1 has a "how to modify" guide. Every `PLC_PRG` variable has a declaration comment;
step bits and transition coils are described with the same texts (`STATE_DESC`, `TRANS_DESC` in the
generator). The generator refuses to write a network without a title and comment, so new rungs stay
documented. Workflow for changes: edit `gen_pacps_ld.py` → `python gen_pacps_ld.py PACPS_PLC.fbsdev` →
`python sim_ld.py PACPS_PLC.fbsdev` (38 checks must pass) → Build → Download in CODESYS.
Adding the comments changed no logic: the generated networks and declarations were compared with the previous
build, with comments stripped, and were identical.

## Design pattern: step bits with Set/Reset coils
- One BOOL **step bit** per state (`X_IDLE`, `X_RELEASE` … `X_SAMPLE`).
- **Section 4** computes every transition condition into a coil `T_…` from the step bits *as they were at
  the start of the scan* (e.g. `X_TO_S1 AND S1 → T_AtS1`).
- **Section 6** applies them: `T_x → S(next step), R(current step)`. Fault transitions are applied after
  normal ones, and the E-stop last, so they always win in the same scan.
- Outputs (section 8) are pure functions of the step bits – no output is latched, so leaving a state always
  switches its actuators off.

## Sections
| § | Networks | Purpose |
|---|---|---|
| 0 | Initialisation | first scan → `S X_IDLE` |
| 1 | Input mapping | Modbus coil bits → `GVL_IO.x…`; Stop and E-stop are NC (negated contact); HMI coils 8–10 OR-ed (parallel branch) with the panel buttons; HR0 → `wScaleWeight` (MOVE) |
| 2 | Edges & timers | `R_TRIG` for Start/Stop/Reset/S3/S4/S5; `tonState` = time in current step (restarted by `xStateChanged`); 1 Hz flasher (self-resetting TON + LT compare) |
| 3 | Comparisons | step-time compares (GE/GT against `GVL_PAR` times), load presence (`GT wScaleWeight wPresence`), sampling: sample tick TON, running min/max (LT/GT), SUB range, `LE range tol`; band hits (GE/LE), exactly-one-band size decision, `xDecisionAccept`; line-busy and exit-clear |
| 4 | Transitions + faults | normal transitions; 11 fault codes (13 fault rungs) |
| 5 | Data actions | run/stop flags, counters (ADD), part cycle small→medium→large, stationary sampling (MOVE/ADD/DIV), classification result, exit run-on (TP), latched fault code |
| 6 | Step bits | Set/Reset coils (ParallelOpen with several coils per rung) |
| 7 | State number | `wState` for HMI; `NE wState wStatePrev → xStateChanged` |
| 8 | Outputs | conveyors, sorter with interlocks, emitter, stack light, siren, displays |
| 9 | Output mapping | logical outputs → discrete-input bits; registers → input registers (Factory I/O 0–4, HMI 5–15, status-word bits) |

## States
| # | State | Belts / outputs | Leaves on |
|---|---|---|---|
| 0 | IDLE | none; yellow + start light | Start (panel or HMI) |
| 1 | RELEASE | Part (+Base 0) written; Emit 1 s→2 s | 2 s |
| 2 | TO_S1 | C1 | S1 |
| 3 | WEIGH | C1, scale belt | load > 1.00 V |
| 11 | CENTER | C1, scale belt | 1.5 s |
| 12 | SETTLE | all stopped | 0.5 s |
| 13 | SAMPLE | all stopped, 5 samples / 100 ms | stable valid set |
| 4 | TO_SORTER | scale belt, C2 | S3 → classify |
| 5 | ACCEPT | C2, C4, sorter straight (all OFF) | S5 ↑ → accepted + 1 |
| 6 | REJECT | C2, C3, sorter (+) and Right | S4 ↑ → rejected + 1 |
| 7 | RESET_SORTER | sorter OFF; exit belt run-on 3 s | 1 s, exits clear, run-on done → next product or IDLE (Stop) |
| 8 | FAULT | all OFF, red + siren, Reset light flashing | Reset → PURGE |
| 9 | ESTOP | all OFF, red flashing + siren | E-stop released + Reset → PURGE |
| 10 | PURGE | all belts 20 s, sorter straight, no emission | 20 s → IDLE |

## Fault codes
| Code | Condition (ladder) | Meaning |
|---|---|---|
| 1 | RELEASE, before Emit, any of S1/S3/S4/S5 or a load on the scale | line not clear |
| 2 | TO_S1 > 6 s without S1 | emitter / infeed problem |
| 3 | WEIGH > 12 s without load, **or** load still on the platform 5 s into TO_SORTER | jam on infeed or scale belt |
| 4 | TO_SORTER > 10 s without S3 | jam on C2 |
| 5 | ACCEPT > 8 s without S5 ↑ | accept path blocked |
| 6 | REJECT > 8 s without S4 ↑, **or** S5 ↑ during REJECT | reject path blocked / product stuck on sorter |
| 7 | RESET_SORTER > 9 s with an exit sensor still ON | product not removed |
| 8 | S3 ↑ during RELEASE / TO_S1 | tracking lost |
| 9 | S4 ↑ outside REJECT / RESET_SORTER (and not FAULT/ESTOP/PURGE) | unexpected product at reject exit |
| 10 | S5 ↑ outside ACCEPT / REJECT / RESET_SORTER | unexpected product at accept exit |
| 11 | SAMPLE > 3 s without a stable valid set | unstable / invalid weighing |

## Interlocks and safety-relevant rules
- `Pop Up Wheel Sorter (Left)` is reset every scan (never commanded); `Right` only together with `(+)`.
- E-stop and Stop are wired NC: a broken wire or a disconnected Factory I/O reads as *pressed* → ESTOP.
- Every fault/E-stop removes all motion and emission because outputs are derived only from motion steps.
- Fail-safe classification: unknown, ambiguous or unmeasured → reject (and counted as *unknown*).
- The simulated E-stop is **not** a certified safety function.

## Key parameters (`GVL_PAR`)
`tEmitDelay` 1 s, `tEmitEnd` 2 s, `tEmitToS1` 6 s, `tS1ToOffScale` 12 s, `tCenter` 1.5 s, `tSettle` 0.5 s,
`tSampleInterval` 100 ms, `wSamplesRequired` 5, `wStableTol` 5 (0.05 V), `tStableTimeout` 3 s,
`tScaleClear` 5 s, `tScaleToS3` 10 s, `tS3ToAcceptExit`/`tS3ToRejectExit` 8 s, `tSorterReturn` 1 s,
`tExitRunon` 3 s, `tNotRemoved` 9 s, `tPurge` 20 s, `wPresence` 100, bands see Appendix D,
`xAcceptMedium` TRUE (small/large FALSE), part codes 1/2/4.

## CODESYS 4 V1.0.0.0 notes (verified)
Supported in LD and used: contacts (NO, NC, rising edge), coils (normal, Set, Reset), parallel branches
(closed OR / open multi-coil), FB calls (TON, TP, R_TRIG), comparison boxes, MOVE/ADD/SUB/MUL/DIV with EN.
**Not available:** type-conversion boxes (e.g. INT_TO_WORD → "not implemented") – all registers and counters
are therefore WORD; native visualization – replaced by the web HMI; online change – a full download is
needed, which restarts the Modbus server.
