# PACPS – Final I/O and Communication Map

**Link:** Factory I/O 2.5.10 *Modbus TCP/IP Client* → CODESYS Control Win V3 x64 *ModbusTCP_Server_Device*
(port 502, slave ID 1, 127.0.0.1). Factory I/O: Read Digital = Inputs (discrete inputs), Read Register =
Input Registers, Scale = 100 (applies to **Float** tags only; Int registers are transferred unscaled –
verified with the Web API). Factory I/O writes coils 0–7 and holding register 0 only, so coils 8–10 are
free for the HMI.

PLC side: the four Modbus areas are mapped (device *I/O Mapping*) to `GVL_IO.abyMbCoils`,
`GVL_IO.awMbHoldReg`, `GVL_IO.abyMbDI`, `GVL_IO.awMbInReg`. Section 1 / 9 of `PLC_PRG` copy them to and
from named logical signals.

## Sensors → PLC (coils, written by Factory I/O)
| Coil | Factory I/O tag | PLC variable | Logic |
|---|---|---|---|
| 0 | Start | `GVL_IO.xStart` | pressed = TRUE (OR HMI coil 8) |
| 1 | Stop | `GVL_IO.xStop` | **NC**: pressed = coil FALSE (OR HMI coil 9) |
| 2 | Reset | `GVL_IO.xReset` | pressed = TRUE (OR HMI coil 10) |
| 3 | Emergency Stop | `GVL_IO.xEStop` | **NC**: pressed / wire broken = coil FALSE |
| 4 | S1 Entry | `GVL_IO.xS1Entry` | detecting = TRUE |
| 5 | S3 At Sorter | `GVL_IO.xS3AtSorter` | |
| 6 | S4 Reject Exit | `GVL_IO.xS4RejectExit` | |
| 7 | S5 Accept Exit | `GVL_IO.xS5AcceptExit` | beam also reaches the far edge of the sorter |

| Holding reg | Factory I/O tag | PLC variable | Units |
|---|---|---|---|
| 0 | Scale Weight (Float, 0–10 V) | `GVL_IO.wScaleWeight` | V × 100 (4.00 V → 400) |

## HMI → PLC (coils, written by `pacps_hmi.py`, 0.5 s pulses)
| Coil | Function |
|---|---|
| 8 | HMI Start |
| 9 | HMI Stop (finish current product) |
| 10 | HMI Reset |

## PLC → actuators (discrete inputs, read by Factory I/O)
| DI | PLC variable | Factory I/O tag |
|---|---|---|
| 0 | `xC1Infeed` | C1 Infeed |
| 1 | `xScaleConveyor` | Scale Conveyor |
| 2 | `xC2Sort` | C2 Sort |
| 3 | `xC3Reject` | C3 Reject |
| 4 | `xC4Accept` | C4 Accept |
| 5 | `xSorterPlus` | Pop Up Wheel Sorter 0 (+) |
| 6 | `xSorterLeft` | Pop Up Wheel Sorter 0 (Left) – interlocked, never ON |
| 7 | `xSorterRight` | Pop Up Wheel Sorter 0 (Right) – only together with (+) |
| 8 | `xEmitterEmit` | Emitter Emit |
| 9 | `xStackGreen` | Stack Green |
| 10 | `xStackYellow` | Stack Yellow |
| 11 | `xStackRed` | Stack Red |
| 12 | `xStartLight` | Start Light |
| 13 | `xResetLight` | Reset Light |
| 14 | `xSiren` | Siren |

## PLC → Factory I/O / HMI (input registers)
| IR | Content | Reader |
|---|---|---|
| 0 | Emitter Part (bit field 1 small, 2 medium, 4 large) | Factory I/O |
| 1 | Emitter Base (always 0) | Factory I/O |
| 2 | Display Accepted | Factory I/O, HMI |
| 3 | Display Rejected | Factory I/O, HMI |
| 4 | Display Size (1 / 2 / 4, 0 unknown) | Factory I/O, HMI |
| 5 | State number (0 IDLE … 13 SAMPLE, see Appendix C) | HMI |
| 6 | Fault code (0 none, 1–11) | HMI |
| 7 | Last stationary weight (V × 100) | HMI |
| 8 / 9 / 10 / 11 | Accepted / Rejected / Unknown / Total | HMI |
| 12 | Last size code | HMI |
| 13 | Status word: bit0 running, 1 stop requested, 2 E-stop pressed, 3 FAULT, 4 IDLE, 5 in motion, 6 ESTOP state, 7 valid measurement | HMI |
| 14 | Sample spread of the last measurement (max − min, V × 100) | HMI |
| 15 | Part code of the product in process | HMI |

## Not mapped (intentionally)
Conveyor Scale 0 (−) (reverse, unused), Stop Light, Safety Door 0, Remover 0/1 (forced ON in the scene:
they always remove arriving products), FACTORY I/O system tags.
