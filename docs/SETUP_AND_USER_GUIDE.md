# PACPS Smart Manufacturing Cell – Complete Setup, Build and User Guide

## 1. What this document is for
This guide explains, step by step:

- **how the project was built** (what was done, in which order, and why),
- **how to run it in real time** (soft PLC + Factory I/O + HMI) on the original PC,
- **how somebody else can run it** after receiving the project files,
- **how to change it** (Ladder logic, timings, weight bands) and test the change,
- **what to do when something goes wrong** (every problem met during the project and its fix).

It is written for the next batches of students, the supervisor and anyone who receives the files. All
screenshots were taken on the working system on 3 December 2026.

## 2. The system in one page
The cell weighs boxes at standstill, classifies them as small / medium / large and sorts them: **medium is
accepted** (straight to conveyor C4), **small, large and unknown sizes are rejected** (right to conveyor C3).
Faults (jams, missing boxes, unstable weighing, unexpected products) stop the cell with a fault code.

| Part | Software | Role |
|---|---|---|
| Soft PLC | CODESYS Control Win V3 x64 3.5.22.40 | runs the Ladder program every 20 ms; Modbus TCP **server** on port 502 |
| Programming tool | CODESYS 4 V1.0.0.0 | edit, build, download and monitor the PLC project |
| Plant | Factory I/O 2.5.10 (Ultimate Edition) | 3-D cell: conveyors, scale, sorter, sensors, panel; Modbus TCP **client** |
| Operator HMI | Python 3 (standard library only) + web browser | live status, counters, alarms, Start/Stop/Reset at http://127.0.0.1:8080 |
| Generator and tests | Python 3 | generates the Ladder program, offline LD simulator, live test scripts |

![](diagrams/architecture.png)
*Figure 1 – System architecture: CODESYS soft PLC (Modbus server) between Factory I/O and the web HMI (both Modbus clients).*

Sequence of one product: **IDLE → RELEASE** (emit one box) **→ TO_S1 → WEIGH → CENTER** (belts run 1.5 s so the
whole box is on the scale) **→ SETTLE** (belts stopped 0.5 s) **→ SAMPLE** (5 readings, must agree within 0.05 V)
**→ TO_SORTER → ACCEPT or REJECT → RESET_SORTER →** next product (or IDLE after Stop). Fault → **FAULT**,
Emergency Stop → **ESTOP**; Reset → **PURGE** (all belts 20 s) → IDLE.

![](diagrams/state_machine.png)
*Figure 2 – State machine implemented in Ladder Diagram (14 step bits).*

## 3. The project files
| File | Content |
|---|---|
| `PACPS_CODESYS_Workspace.fbsws` | CODESYS 4 workspace – **open this file** in CODESYS 4 |
| `PACPS_PLC.fbsdev` | the PLC project: `PLC_PRG.prg.ld` (Ladder program), `GVL_IO.gvl` (I/O variables), `GVL_PAR.gvl` (all settings), `FB_Ref.fb.ld`, `TaskConfiguration.json` (20 ms task), `ModbusTCP_Server_Device.device.json` (Modbus server), `Communication.settings.json` (which PLC to download to) |
| `PACPS_SmartCell_Scale_v1.factoryio` | the Factory I/O scene, including the Modbus driver mapping |
| `pacps_hmi.py`, `mb_watch.py`, `index.html`, `Start_HMI.bat` | the operator HMI: HMI server, its Modbus client, the HMI page, one-click start |

Keep `PACPS_CODESYS_Workspace.fbsws` and `PACPS_PLC.fbsdev` side by side (the workspace opens the project next
to it), and keep the four HMI files together. The development scripts described in this report
(`gen_pacps_ld.py`, `sim_ld.py`, `cell_test.py`, `fault_tests.py`, `demo_fault.py`, `patch_scene.py`,
`map_modbus.py`) were used to build and test the project; they are not needed to run it.

## 4. How the project was made (step by step)
This is the order in which the work was actually done. Each step lists what was produced and how it was
checked.

### Step 1 – Inspection of the starting point
The existing CODESYS 4 workspace (`PACPS_PLC`, almost empty apart from a reference block), the Factory I/O scene
and the V7 Python controller (47 offline tests) were inspected. Decision: keep the V7 state
machine as the design and port it to IEC 61131-3 **Ladder Diagram**, as required by the brief.

### Step 2 – Ladder design pattern
The controller uses the classic LD sequencing pattern: **one BOOL step bit per state** (`X_IDLE`, `X_RELEASE`, …),
**transition coils** (`T_…`) computed from the step bits at the start of the scan, then **Set/Reset coils** that
move the step bits. Faults and the Emergency Stop are applied last so they always win. Outputs are driven only
from step bits.

### Step 3 – Generator instead of hand-drawing 246 networks
CODESYS 4 stores Ladder as a text file (`PLC_PRG.prg.ld`, JSON inside). A Python generator,
`gen_pacps_ld.py`, writes the whole program, the GVLs, the Modbus device mapping and the task
interval. This keeps 246 networks consistent and makes changes repeatable. Only LD elements verified in this
CODESYS 4 release are used (contacts, coils, Set/Reset, OR branches, TON/TP/R_TRIG, compare, MOVE/ADD/SUB/DIV).
Type-conversion blocks are not implemented in CODESYS 4 V1.0.0.0, so all registers and counters are `WORD`.

### Step 4 – Offline testing before touching the real cell
`sim_ld.py` reads the generated `PLC_PRG.prg.ld`, interprets the Ladder networks exactly as the
PLC does (scan by scan) and connects them to a simple plant model (belts, scale with noise, sensors). It runs
38 checks: production cycle, sorting, counters, Stop/Reset/E-stop, every fault, HMI commands. All must pass
before a download.

### Step 5 – CODESYS project configuration
In the PLC project: a **ModbusTCP_Server_Device** under Ethernet (port 502; 16 coils, 32 discrete inputs,
8 holding registers, 16 input registers, all start addresses 0, writeable holding registers/coils), its I/O
mapping to the raw arrays in `GVL_IO`, and the cyclic task set to **20 ms**.

![](images/guide/codesys_modbus_device.jpg)
*Figure 3 – ModbusTCP_Server_Device, General page (port 502 and area sizes).*

![](images/guide/codesys_io_mapping.jpg)
*Figure 4 – I/O mapping of the four Modbus areas to the GVL_IO arrays.*

### Step 6 – Soft PLC installation
CODESYS Control Win V3 x64 3.5.22.40 was installed (from the CODESYS Store, by the user, with administrator
rights). It runs as a Windows service with a tray icon. On the first login CODESYS asks to create a runtime
user (see Section 9).

### Step 7 – Factory I/O scene and Modbus driver
The scene was completed (scale conveyor with *Scale Weight* analogue sensor, pop-up wheel sorter, exit sensors
S4/S5, removers, operator panel with Start/Stop/Reset/Emergency Stop, stack light, displays) and the
**Modbus TCP/IP Client** driver was configured: host 127.0.0.1, port 502, slave ID 1, Scale 100, 8 digital
inputs (coils 0–7), 16 digital outputs, 1 register input, 8 register outputs. Factory I/O writes only coils
0–7 so that the HMI can use coils 8–10 without the two clients overwriting each other. `patch_scene.py` and
`map_modbus.py` prepared the scene file.

![](images/guide/fio_driver_configuration.jpg)
*Figure 5 – Factory I/O driver configuration (Modbus TCP/IP Client).*

![](images/guide/fio_driver_connected.jpg)
*Figure 6 – Factory I/O tag mapping: sensors → coils / holding register, actuators ← discrete inputs / input registers; green tick = connected.*

### Step 8 – First live runs and fixes
- **No box emitted:** the Part code was written only 100 ms before *Emit* on a 200 ms task. Fixed: Part written
  1 s before a 1 s Emit pulse, task reduced to 20 ms.
- A theory that integer registers were scaled ×100 was tested with the Factory I/O Web API and **disproved**:
  the *Scale* setting applies to Float tags only.

### Step 9 – Moving weighing rejected, stationary weighing introduced
20 products weighed while moving gave peaks that varied by up to 1.36 V – small and medium could not be told
apart reliably. The sequence was changed to **stationary weighing**: CENTER (belts run 1.5 s after load
detection), SETTLE (all belts stop 0.5 s), SAMPLE (5 samples every 100 ms; valid only if max − min ≤ 0.05 V and
every sample shows a load; result = mean). Fault **F11** covers an unstable reading.

### Step 10 – Calibration
18 stationary measurements (6 per size) in Factory I/O: small 3.99–4.00 V, medium 4.99–5.00 V, large 7.49 V.
Bands = measured range widened by 0.25 × gap to the neighbour: small 3.75–4.24 V, medium 4.75–5.62 V, large
6.87–8.11 V. Values between bands are *unknown* and rejected. Details: Appendix D.

### Step 11 – Fault detection and fault-injection tests
Eleven fault codes (line busy, no product, jam on scale, stuck on scale, jam on C2, accept/reject path blocked,
product not removed, unexpected products, unstable weighing). `fault_tests.py` injects each fault through the
Factory I/O Web API (forcing sensors/actuators on or off) and checks the reaction through the HMI. Live testing
found and fixed several diagnosis issues (e.g. a scale-belt jam first reported as F4 → new "stuck on scale" F3;
a C3 failure first seen as F10 → S5 during REJECT now gives F6). Final result **11/11**.

### Step 12 – Operator HMI
CODESYS 4 V1.0.0.0 has no visualisation component, so a web HMI was written: `pacps_hmi.py` is a small
Python web server that talks Modbus to the PLC (reads input registers 5–15, writes coils 8–10 for
Start/Stop/Reset) and serves `index.html`.

![](images/guide/hmi_live.png)
*Figure 7 – Web HMI during production: counters, process mimic, quality data, alarms, actuators, Start/Stop/Reset.*

### Step 13 – Endurance run and documentation
15 products in a row: 15/15 correctly sorted, 0 faults. Report, presentation, diagrams and the demo/viva guide
were produced.

### Step 14 – Comments in the Ladder program (for future batches)
Every one of the 246 networks has a title (what it does) and a comment (how it works, why, what to change). The
first network of each section explains the section, network 1 holds a "how to modify" guide, and every
variable is commented. The generator refuses to write a network without a comment. The logic was compared
with the previous build (identical), rebuilt (0 errors, 0 warnings), downloaded and tested live (small
rejected, medium accepted, large rejected, 0 faults).

![](images/guide/codesys_ld_comments.jpg)
*Figure 8 – Commented Ladder network in CODESYS 4 (section header, network comment, live variable values in the declarations).*

## 5. Software needed on a PC
| Software | Version used | Needed for |
|---|---|---|
| Windows 10/11 64-bit | Windows 11 | everything |
| CODESYS 4 | V1.0.0.0 | opening, building and downloading the PLC project |
| CODESYS Control Win V3 x64 | 3.5.22.40 | the soft PLC (runtime); installs CODESYS Gateway V3 too |
| Factory I/O | 2.5.10, Ultimate Edition (licence needed) | the 3-D plant |
| Python | 3.13 (3.10 or newer is fine) | HMI, generator, tests (standard library only) |
| python-docx, python-pptx | any recent | only to rebuild the report and slides |
| Web browser | Edge or Chrome | the HMI page |

Installing software needs administrator rights; install it yourself and accept the licences yourself.

## 6. Running the cell in real time on this PC (daily start-up, ~3 minutes)
1. **Start the soft PLC.** Tray icon *CODESYS Control Win V3 - x64* → **Start PLC** (Windows asks for
   administrator approval). Alternative: *Services* → *CODESYS Control Win V3 - x64* → Start. The service is set
   to *Manual*, so after every Windows restart it must be started again (set *Startup type* to *Automatic* if
   you prefer). The last downloaded program (boot application) starts by itself.
2. **Open CODESYS 4** → *Open Workspace* → `PACPS_CODESYS_Workspace.fbsws`.
   Select the `.fbsws` file itself – do not go into the hidden `.user` folder.
3. Click **Log in** (the arrow-into-box icon, top right). If CODESYS reports *Device Identity Changed* (the
   address changes after a restart) click **OK** – it is the same PLC on this PC. Enter the PLC user name and
   password (Section 9).
4. If CODESYS asks to download, click **Download**; then press **Run** (▶). The top bar shows **Running**.
   Downloading is only needed after the program changed; otherwise the boot application is already running.

![](images/guide/codesys_build_ok.jpg)
*Figure 9 – CODESYS 4 logged in and Running; build output: 0 errors, 0 warnings, download finished.*

5. **Start Factory I/O** → *Open* → `PACPS_SmartCell_Scale_v1` (the Open Scene page lists the scenes of the
   current folder; click the path shown at the top to choose the folder that holds the scene file). If asked about unsaved
   changes of the empty start scene, click **Discard**.
6. **FILE → Drivers** (or F4). The driver must be *Modbus TCP/IP Client*. Click **CONNECT** – a green tick
   appears next to the driver name. If a red "!" is shown, click it, confirm, then CONNECT.

![](images/guide/fio_file_menu.jpg)
*Figure 10 – Factory I/O FILE menu: Drivers (F4).*

7. Go back to the scene (← arrow) and press **F5** (or the ▶ button) to switch to **Run** mode.
8. **Start the HMI:** double-click `Start_HMI.bat`. It starts the HMI server (a console window) and opens
   http://127.0.0.1:8080 in the browser. The header must show **PLC: connected**. Do **not** open
   `index.html` directly – the page must be served by the HMI server.
9. After a download or when Factory I/O was disconnected the cell is in **EMERGENCY STOP** (the NC Stop and
   E-stop inputs read "open" while disconnected – fail-safe). Make sure the E-stop on the panel is released,
   press **Reset** (HMI or panel) → PURGE for 20 s → **IDLE** (steady yellow light).
10. Press **Start**. Boxes are produced one at a time in the order small → medium → large.

![](images/guide/fio_running.jpg)
*Figure 11 – Factory I/O in Run mode with a box on the conveyor; status bar: Modbus TCP/IP Client connected.*

### Operating the cell
| Control | Where | Effect |
|---|---|---|
| Start | HMI or panel | in IDLE: start continuous production |
| Stop | HMI or panel | finish and count the current box, then IDLE (green light flashes meanwhile) |
| Reset | HMI or panel | in IDLE: clear counters; in FAULT/ESTOP: purge the line, then IDLE |
| Emergency Stop | Factory I/O panel | immediate stop of everything, red light flashes, siren; Reset is refused while pressed. **Simulation only – not a certified safety function.** |

| Light | Meaning |
|---|---|
| Green steady / flashing | producing / finishing after Stop |
| Yellow steady / flashing | IDLE, ready / purging the line |
| Red steady + siren | FAULT – the fault text is on the HMI |
| Red flashing + siren | EMERGENCY STOP |

### Shutting down
Press **Stop** and wait for IDLE → in Factory I/O press F5 (Edit mode) and **DISCONNECT** the driver → close
the HMI console window → CODESYS: *Log out* → optionally *Stop PLC* from the tray icon.

## 7. Giving the project to someone else – first-time setup on a new PC
The project files are self-contained: no file refers to a fixed drive or folder. Only the **PLC device name**
and the **PLC user** belong to the original PC and must be set again.

1. **Copy the project files** (Section 3) to the new PC, keeping the two CODESYS files side by side and the
   four HMI files together.
2. **Install** CODESYS 4, CODESYS Control Win V3 x64, Factory I/O 2.5.10 and Python 3 (Section 5).
3. **Start the soft PLC** (tray icon → Start PLC). If Windows Firewall asks about CODESYS Control or Factory I/O,
   decide yourself; for one PC only *localhost* is used.
4. **Open the workspace** `PACPS_CODESYS_Workspace.fbsws` in CODESYS 4.
5. **Select the new PC's PLC:** open `Communication.settings.json` (in the project tree) → **Configure Device**
   → the *Device Browser* lists the PLCs found through the Local Gateway (localhost:1217) → select the new PC's
   name → **Select**. (On the original PC this shows *JISHNU-OMEN*.)

![](images/guide/codesys_communication.jpg)
*Figure 12 – Communication Settings: the PLC the application is loaded to.*

![](images/guide/codesys_device_browser.jpg)
*Figure 13 – Device Browser: choose the PLC of your own PC, then Select.*

6. **Log in.** On a new runtime CODESYS asks to **create a PLC user** – choose your own user name and password
   and keep them safe. (The user of the original PC is stored inside the runtime of that PC, not in the
   project files, so it does not travel with the folder.)
7. **Download** and **Run**. Check the build output: *0 errors, 0 warnings*.
8. **Factory I/O:** open the scene file `PACPS_SmartCell_Scale_v1.factoryio`, FILE → Drivers, check the configuration (Figure 5:
   127.0.0.1, port 502, slave ID 1) and the tag mapping (Figure 6), CONNECT, back to the scene, F5.
   The mapping is stored in the scene file; if it is ever lost, reload the scene from file (FILE → Open →
   Discard) instead of re-selecting the driver.
9. **HMI:** double-click `Start_HMI.bat` → *PLC: connected*.
10. **Reset → Start** as in Section 6. A quick check: three products must give small *rejected*, medium
    *accepted*, large *rejected* with no fault.

**Optional – Factory I/O on a second PC:** set the driver *Host* to the IP address of the PLC PC and allow
TCP port 502 through that PC's firewall (a network security change – agree it with whoever manages the PC).
The HMI server listens on 127.0.0.1 only, so open the HMI on the PLC PC.

## 8. Changing the program
**With only the project files** (Section 3): edit `GVL_PAR` (times, weight bands, which sizes are accepted)
or the networks of `PLC_PRG` directly in CODESYS 4, then **Build → Log in → Download → Run** and reconnect
Factory I/O (the Modbus server restarts on a download). Write a title and a comment for every new network.

**With the development scripts** the program is generated, so edits made only in the CODESYS editor would be
overwritten by the next generator run. The workflow:

1. Settings only: edit the `GVL_PAR` text in `gen_pacps_ld.py` so the change is kept.
2. Logic: edit `build_program()` in `gen_pacps_ld.py`. Every `p.rung(...)` call has a
   `title=` and `comment=` – write them for new rungs too.
3. Regenerate and test offline (the argument is the location of the `PACPS_PLC.fbsdev` project):

```
python gen_pacps_ld.py PACPS_PLC.fbsdev
python sim_ld.py PACPS_PLC.fbsdev
```

   The second command must end with **38/38 checks passed**. Add a check to `sim_ld.py` for new behaviour.
4. CODESYS reloads the files by itself. **Log in → Download → Run**, then reconnect Factory I/O.
5. Test live (Section 10) and record the result with the test results (Appendix E).

![](images/guide/codesys_gvl_par.jpg)
*Figure 14 – GVL_PAR with live values: timings, weighing settings, calibrated size bands, accepted sizes.*

Where things are in the Ladder program (section numbers appear in the network titles):

| Section | Content |
|---|---|
| 0 | initialisation (first scan → IDLE) |
| 1 | Modbus coils → named inputs (NC buttons inverted, HMI buttons OR-ed) |
| 2 | edge detection, step timer, flasher |
| 3 | step time comparisons, scale presence, sampling, size bands, line status |
| 4 | transitions and fault transitions |
| 5 | run/stop flags, counters, part selection, weighing data, fault code |
| 6 | step bits (Set/Reset) – the sequence itself |
| 7 | state number for the HMI |
| 8 | outputs: conveyors, sorter, emitter, lights, registers |
| 9 | named outputs → Modbus discrete inputs / input registers, HMI registers |

## 9. Accounts and passwords
| Item | Value | Notes |
|---|---|---|
| CODESYS Control Win runtime user | created by you on first login (Section 7, step 6) | asked when logging in to the PLC from CODESYS 4. Stored in the runtime of each PC, not in the project files. |
| CODESYS Store account | the student's own account | only needed to download CODESYS Control Win |
| Windows administrator | owner of the PC | needed to install software and to start the PLC service |
| Factory I/O Web API | no password | http://localhost:7410, used by the test scripts; off by default |
| HMI | no password | http://127.0.0.1:8080, local PC only |

No credentials are stored in this repository.

## 10. Testing tools
These are the development scripts used to verify the project (not needed to run it). They are run with the
PLC running, from the folder that holds them.

| Command | What it does |
|---|---|
| `python sim_ld.py PACPS_PLC.fbsdev` | offline Ladder simulation, 38 checks (no PLC or Factory I/O needed) |
| `python mb_watch.py 60` | read-only Modbus monitor: state, fault, counters, sensors, actuators, live weight for 60 s |
| `python cell_test.py 6` | runs 6 products and reports weight, size and route of each (needs the Web API) |
| `python fault_tests.py` | the 11 fault-injection tests; results in `fault_test_results.json` (needs the Web API) |
| `python demo_fault.py "C2 Sort" off` / `python demo_fault.py clear` | inject / clear one fault for a demonstration (needs the Web API) |

The Factory I/O Web API is switched on in Factory I/O's console with the command `app.web_server = True`
(type it yourself; it stays on until Factory I/O is closed).

## 11. Troubleshooting
| Symptom | Cause | Fix |
|---|---|---|
| HMI page says *PLC not reachable* | `index.html` opened directly from disk, or HMI server not running | use `Start_HMI.bat` / http://127.0.0.1:8080 |
| HMI says *PLC: disconnected*; Factory I/O cannot connect | PLC service stopped (e.g. after a Windows restart) | tray icon → Start PLC (admin); check port 502 |
| CODESYS *Device Identity Changed* | runtime address changed after a restart | OK (same PLC) |
| CODESYS cannot find the device on a new PC | `Communication.settings.json` still names the original PC | Configure Device → choose your PC (Section 7) |
| Open Workspace shows only strange files | you are inside the `.user` folder | go up one level and select `PACPS_CODESYS_Workspace.fbsws` |
| Cell stays in ESTOP | E-stop pressed, or Factory I/O not connected / not in Run mode | release E-stop, connect driver, F5, then Reset |
| Red "!" next to the driver in Factory I/O | driver needs re-initialising | click "!", confirm, CONNECT |
| Factory I/O tags not mapped any more | driver was re-selected in the list | FILE → Open the scene again → Discard |
| HMI buttons do nothing after a PLC restart | stale Modbus connection | the HMI reconnects by itself; refresh the page |
| FAULT 11 | scale reading not stable (box moving / only partly on the scale) | Reset; check the scale belt and that nothing blocks the box |
| Build error *INT_TO_WORD not implemented* | type-conversion blocks are not in CODESYS 4 V1.0.0.0 | use WORD everywhere (as the generator does) |
| Build error *Unexpected coil* | several coils in series | put the coils in parallel (the generator uses ParallelOpen) |

Fault codes (shown on the HMI and in `wFaultCode`):

| Code | Meaning |
|---|---|
| 1 | line not clear before release |
| 2 | no product at S1 (emitter or infeed problem) |
| 3 | product did not reach / did not leave the scale |
| 4 | product did not reach the sorter (jam on C2) |
| 5 | accepted product did not reach S5 |
| 6 | rejected product did not reach S4, or was seen at S5 |
| 7 | exit sensor did not clear (product not removed) |
| 8, 9, 10 | unexpected product at sorter / reject exit / accept exit |
| 11 | scale reading unstable or invalid |

