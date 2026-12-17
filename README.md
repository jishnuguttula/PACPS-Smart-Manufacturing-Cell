# PACPS Smart Manufacturing Cell – Automated Quality Inspection and Sorting

A PLC-controlled manufacturing cell that weighs, classifies and sorts products, with fault detection and a live operator HMI.
Built as an M.Tech Robotics semester project at Mahindra University.

**Stack:** CODESYS 4 (IEC 61131-3 Ladder Diagram) · CODESYS Control Win V3 soft PLC · Factory I/O 2.5 · Modbus TCP · Python 3 (HMI and test tools)

![Factory I/O scene running under PLC control](docs/images/guide/fio_running.jpg)

## What it does

Boxes are emitted one at a time onto an infeed conveyor, weighed while stationary on a conveyor scale, classified as small, medium or large, and routed by a pop-up wheel sorter:

- **Medium** boxes are accepted and travel straight on to the accept conveyor.
- **Small, large and unknown** boxes are rejected to the reject conveyor.
- **Start, Stop, Reset and Emergency Stop** work from the Factory I/O operator panel or the web HMI.
- **Eleven fault codes** (jams, missing products, unexpected sensor signals, unstable weighing) stop the cell safely; Reset purges the line and returns to IDLE.

## Architecture

![System architecture](docs/diagrams/architecture.png)

The CODESYS soft PLC runs a `ModbusTCP_Server_Device` on port 502. Factory I/O (the 3-D plant) and the web HMI are both Modbus TCP clients. Factory I/O writes sensors to coils 0–7 and the scale reading to holding register 0, and reads actuator commands from discrete inputs and input registers. The full map is in [docs/IO_MAP.md](docs/IO_MAP.md).

## PLC design

- **Ladder Diagram, 246 titled and commented networks**, grouped into numbered sections (inputs, transitions, step bits, outputs), on a 20 ms cyclic task.
- **Step-bit sequencer:** one BOOL step bit per state, transition coils evaluated first, then Set/Reset coils. Faults and E-stop are applied last so they always take priority.
- **Stationary weighing:** the belts stop, five samples are taken 100 ms apart and accepted only if they agree within 0.05 V. This cut measurement spread from up to 1.36 V (moving) to ≤ 0.02 V.
- **Calibrated size bands** from 18 measurements, with dead zones between bands classified as *unknown*.

![State machine](docs/diagrams/state_machine.png)

The Ladder networks are written by a Python generator (`plc_ld_generator/gen_pacps_ld.py`) so that 246 networks stay consistent and changes are repeatable. The output is standard CODESYS Ladder that is built, downloaded and monitored in the IDE. Details: [docs/LD_PROGRAM.md](docs/LD_PROGRAM.md).

## Operator HMI

![Web HMI](docs/images/guide/hmi_live.png)

CODESYS 4 V1.0.0.0 has no visualisation component, so the HMI is a small Python web server (standard library only) that talks Modbus TCP to the PLC. It shows machine state, a live process mimic, counters, the last classification and weight, active faults and alarms, and has Start/Stop/Reset buttons.

## Verification – 13 acceptance criteria

| # | Criterion | Result |
|---|---|---|
| 1 | Ladder project compiles | 0 errors, 0 warnings; downloaded and running |
| 2 | Factory I/O ↔ CODESYS communicate | Modbus TCP 127.0.0.1:502, all 29 tags mapped |
| 3 | Products generated automatically | One at a time, 50+ products across runs |
| 4 | Stable weighing distinguishes 3 sizes | 3.99 / 4.99 / 7.49 V, spread ≤ 0.02 V |
| 5 | Small and large rejected | 5 small + 5 large rejected in the endurance run |
| 6 | Medium accepted | 5 medium accepted in the endurance run |
| 7 | Sorter routes correctly | Straight and right routes verified; Left interlocked |
| 8 | Counters | +5 accepted, +10 rejected for 15 products |
| 9 | Start / Stop / Reset / E-stop | Stop finishes the current product; Reset refused while E-stop pressed |
| 10 | Fault detection and recovery | 11/11 fault-injection tests pass |
| 11 | HMI with live data and controls | Live over Modbus; fault suite driven through the HMI |
| 12 | No unexplained faults, correct tracking | 15-product endurance run: 15/15 correct, 0 faults |
| 13 | Documentation | Setup guide, design notes, test results and diagrams in `docs/` |

Testing ran in stages: an offline Ladder interpreter (`sim_ld.py`, 38 checks), the CODESYS build, live production runs, and live fault injection through the Factory I/O Web API. Full results: [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md).

## Repository layout

| Path | Content |
|---|---|
| `codesys/` | CODESYS 4 workspace (`PACPS_CODESYS_Workspace.fbsws`) and PLC project (`PACPS_PLC.fbsdev`: `PLC_PRG`, `GVL_IO`, `GVL_PAR`, `FB_Ref`, Modbus server device) |
| `factory_io/` | Factory I/O scene with the Modbus TCP client mapping |
| `hmi/` | Web HMI (`pacps_hmi.py`, `index.html`, `mb_watch.py`, `Start_HMI.bat`) |
| `plc_ld_generator/` | Ladder generator, offline LD simulator, live cell and fault-injection tests |
| `docs/` | Design report, how it works, I/O map, Ladder explanation, calibration, test results, setup guide, diagrams |

## Running it

Requires Windows 10/11, CODESYS 4, CODESYS Control Win V3 x64 3.5.22, Factory I/O 2.5 and Python 3.10+.

1. Start the CODESYS Control Win soft PLC.
2. Open `codesys/PACPS_CODESYS_Workspace.fbsws` in CODESYS 4, select your PC's PLC under *Communication Settings*, then Log in → Download → Run.
3. Open `factory_io/PACPS_SmartCell_Scale_v1.factoryio`, connect the Modbus TCP/IP Client driver and press F5.
4. Run `hmi/Start_HMI.bat` and open http://127.0.0.1:8080.
5. Press Reset, then Start.

Step-by-step instructions with screenshots: [docs/SETUP_AND_USER_GUIDE.md](docs/SETUP_AND_USER_GUIDE.md).

## Limitations

- The Emergency Stop is a simulated software function, not a certified safety circuit.
- There is no motor or sorter position feedback, so faults are diagnosed by symptom (where the product flow deviates).
- One product is processed at a time (about 19 s per product).

## Author

**Jishnu Guttula** – M.Tech Robotics, Mahindra University
[LinkedIn](https://www.linkedin.com/in/jishnu-guttula/) · [GitHub](https://github.com/jishnuguttula)
