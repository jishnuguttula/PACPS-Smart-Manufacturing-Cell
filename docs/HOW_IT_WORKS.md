# How the system works inside – a beginner's pin-to-pin guide

This appendix is written for a reader who has **never used CODESYS, Factory I/O or Modbus**. It explains what
runs where, how the programs talk to each other, and follows every signal from the 3-D plant to the PLC and
back – address by address, variable by variable, network by network. After reading it you should be able to
point at any sensor or conveyor in Factory I/O and say exactly which Modbus address, which PLC variable and
which Ladder network handle it.

## A.1 Basic ideas in five minutes

### What a PLC does
A **PLC** (Programmable Logic Controller) is the computer that controls a machine. It repeats the same
**scan cycle** forever:

1. **Read inputs** – copy the state of every sensor and button into memory.
2. **Execute the program** – run the control program once from the first to the last line (here: 246 Ladder
   networks, top to bottom).
3. **Write outputs** – copy the results to the motors, lights and valves.

In this project one scan takes place every **20 ms** (50 times per second). Because the program always
works on a stable copy of the inputs, every network in one scan sees the same sensor values.

### The software pieces
| Piece | What it is | Comparable real-world item |
|---|---|---|
| **CODESYS Control Win V3 x64** | a *soft PLC*: a Windows service that runs the PLC program in real time | the PLC hardware in the control cabinet |
| **CODESYS 4** | the programming tool (IDE): write, build, download and monitor the program | the engineer's laptop with the PLC software |
| **CODESYS Gateway V3** | a small service that lets CODESYS 4 talk to the PLC runtime (TCP port 1217) | the programming cable |
| **Factory I/O** | a 3-D simulation of the machine: conveyors, scale, sorter, sensors, buttons, lights | the real machine with its sensors and motors |
| **Modbus TCP** | the communication protocol between the plant and the PLC (TCP port 502) | the fieldbus cable and I/O modules |
| **pacps_hmi.py + browser** | the operator screen (HMI) | the touch panel on the machine |

Important: **CODESYS 4 is not needed while the cell runs.** Once the program has been downloaded it is stored
in the runtime as a *boot application* and runs by itself, even after the PLC service restarts.

### Factory I/O in three sentences
Every object in a Factory I/O scene that senses or moves has one or more **tags** – named values such as
*S1 Entry* (a sensor, Bool), *Scale Weight* (an analogue sensor, Float 0–10 V) or *C1 Infeed* (a conveyor
motor, Bool). A **driver** connects these tags to a PLC; here the driver is *Modbus TCP/IP Client*. Factory
I/O only moves things in **Run** mode (F5); in **Edit** mode the scene is stopped.

### Modbus TCP in one page
Modbus is a simple request/response protocol. One side, the **server** (here: the PLC), owns four tables of
data; the other side, the **client** (here: Factory I/O and the HMI), asks to read or write them. The server
never sends anything on its own.

| Modbus table | Element | Who may write it | Function codes (read / write) | Used here for |
|---|---|---|---|---|
| **Coils** | 1 bit | client | FC 1 / FC 5, FC 15 | sensors and buttons → PLC |
| **Discrete inputs** | 1 bit | server only | FC 2 / – | PLC → motors, sorter, lights |
| **Holding registers** | 16-bit word | client | FC 3 / FC 6, FC 16 | analogue sensor (Scale Weight) → PLC |
| **Input registers** | 16-bit word | server only | FC 4 / – | PLC → emitter, displays, HMI data |

Addresses start at **0**. All traffic goes over TCP to port **502** of 127.0.0.1 (this PC) with **unit
(slave) ID 1**. Example – the HMI asks for 16 input registers starting at address 0 (bytes in hexadecimal):

```
request : 00 01  00 00  00 06  01  04  00 00  00 10
          trans  proto  length unit FC  start  count=16
response: 00 01  00 00  00 23  01  04  20  <32 data bytes = 16 registers, high byte first>
```

**Watch out for the names.** Factory I/O names its driver points from the PLC's point of view:
*Digital Inputs* in Factory I/O are inputs **of the PLC** (= sensors), but they are stored in the Modbus
**coils**; *Digital Outputs* are PLC outputs (= actuators), stored in the Modbus **discrete inputs**. This is
why the driver configuration says *Read Digital: Inputs* and *Read Register: Input Registers* (Figure G.3).

### Reading Ladder Diagram
A Ladder network is drawn like an electrical circuit between a left "power rail" and the outputs on the
right. Power flows from left to right when the contacts are closed.

| Symbol | Name | Meaning |
|---|---|---|
| `--[ ]--` (two vertical bars in CODESYS) | normally open contact | closed (passes power) when the variable is TRUE |
| `--[/]--` (two vertical bars with a slash) | normally closed contact | closed when the variable is FALSE (logical NOT) |
| contacts in series | AND | all must be closed |
| contacts in parallel branches | OR | one closed branch is enough |
| `--( )` | coil | variable := result of the network (TRUE or FALSE every scan) |
| `--(S)` / `--(R)` | set / reset coil | variable becomes TRUE / FALSE and **keeps** that value |
| box | function or function block | e.g. timer, edge detector, comparison, MOVE, ADD |

Function blocks used in this program and their **pins** (inputs on the left, outputs on the right):

| Block | Input pins | Output pins | Behaviour |
|---|---|---|---|
| **TON** (on-delay timer) | IN (BOOL), PT (TIME) | Q (BOOL), ET (TIME) | Q becomes TRUE when IN has been TRUE for PT; ET = elapsed time; IN = FALSE resets it |
| **TP** (pulse timer) | IN, PT | Q, ET | a rising edge on IN gives Q = TRUE for exactly PT |
| **R_TRIG** (rising edge) | CLK (BOOL) | Q (BOOL) | Q is TRUE for **one scan** when CLK goes FALSE → TRUE |
| **GT, GE, LT, LE, EQ, NE** | two values | BOOL | comparison: >, ≥, <, ≤, =, ≠ |
| **MOVE** | EN, value | ENO, destination | when EN is TRUE, copy the value to the destination |
| **ADD, SUB, DIV** | EN, two values | ENO, result | arithmetic when EN is TRUE |

Example (network 17, the step timer): the contact `xStateChanged` is normally closed, so the timer's **IN**
pin is TRUE as long as the step does not change. **PT** is wired to `T#1H` (an upper limit only). The
**ET** pin is wired to the variable `tState`, which therefore always holds "time spent in the current step".
When the step changes, `xStateChanged` is TRUE for one scan, IN drops to FALSE and the timer restarts at 0.

## A.2 What runs where

![](diagrams/signal_path.png)
*Figure A.1 – Complete signal path. Blue = plant → PLC, orange = PLC → plant, green = control logic, purple = tools and HMI.*

| Process | Started by | Listens on | Talks to |
|---|---|---|---|
| CODESYSControlService (soft PLC) | Windows service / tray icon *Start PLC* | TCP 502 (Modbus server) | Factory I/O, HMI server; Gateway |
| CODESYS Gateway V3 | Windows service | TCP 1217 | CODESYS 4 ↔ soft PLC |
| CODESYS 4 | user (only to change, download or monitor) | – | Gateway |
| Factory IO.exe | user | (Web API 7410, only for tests) | soft PLC as Modbus client |
| python pacps_hmi.py | `Start_HMI.bat` | TCP 8080 (HTTP) | soft PLC as Modbus client; browser |
| Web browser | user | – | HMI server (HTTP) |

## A.3 Inside the PLC: from Modbus table to Ladder variable
The Modbus server is a *device* in the CODESYS project (`ModbusTCP_Server_Device`, Figure G.1 shows its
settings). Its four tables are **mapped** – linked memory-to-memory – to four arrays in the global variable
list `GVL_IO`. The mapping is refreshed with the 20 ms task: client writes (coils, holding registers) are
copied into the PLC at the start of the cycle, and the PLC's output arrays (discrete inputs, input registers)
are copied into the server tables at the end of the cycle.

![](images/guide/codesys_io_mapping_bits.jpg)
*Figure A.2 – CODESYS I/O mapping: the Coils table is mapped to GVL_IO.abyMbCoils; each byte is split into Bit0–Bit7 (= coils 0–7 for Coils[0]). The arrow symbols show the direction: ⇄ read/write by the client, → written by the PLC only.*

| Modbus table (size) | Mapped CODESYS array | Direction | Bit / word rule |
|---|---|---|---|
| Coils (16) | `GVL_IO.abyMbCoils : ARRAY[0..1] OF BYTE` | client → PLC | coil *n* = `abyMbCoils[n DIV 8].(n MOD 8)`, e.g. coil 4 = `abyMbCoils[0].4`, coil 9 = `abyMbCoils[1].1` |
| Holding registers (8) | `GVL_IO.awMbHoldReg : ARRAY[0..7] OF WORD` | client → PLC | register *n* = `awMbHoldReg[n]` |
| Discrete inputs (32) | `GVL_IO.abyMbDI : ARRAY[0..3] OF BYTE` | PLC → client | DI *n* = `abyMbDI[n DIV 8].(n MOD 8)` |
| Input registers (16) | `GVL_IO.awMbInReg : ARRAY[0..15] OF WORD` | PLC → client | register *n* = `awMbInReg[n]` |

The Ladder program never uses these raw arrays in its logic. **Section 1** (networks 2–10) copies each raw
bit or word into a variable with a meaningful name (`GVL_IO.xS1Entry`, `GVL_IO.wScaleWeight` …), and
**section 9** (networks 208–246) copies the named outputs back into the raw arrays. So if a sensor is moved
to a different Modbus address, only one network changes.

![](images/guide/codesys_gvl_io.jpg)
*Figure A.3 – GVL_IO in CODESYS with live values: the four raw arrays and the named inputs and outputs, each commented with its Modbus address.*

## A.4 Complete pin-to-pin tables
Read each row from left to right: it is the complete path of one signal. "Used in networks" lists where the
named variable is read in PLC_PRG (network numbers are shown at the left of each network in CODESYS).

<!-- PIN_TABLES -->

Signals in Factory I/O that are deliberately **not** connected: Conveyor Scale (−) (reverse), Stop Light,
Safety Door, Remover 0/1 (forced ON in the scene so they always remove arriving boxes), and the
*FACTORY I/O* system tags.

## A.5 Worked examples – following a signal step by step

![](diagrams/signal_chain.png)
*Figure A.4 – One signal pin to pin: sensor S1 → PLC → conveyors → scale weight back to the PLC.*

### Example 1 – the operator presses Start on the Factory I/O panel
1. **Factory I/O:** the push button tag *Start* becomes TRUE.
2. **Modbus:** the driver writes **coil 0 = 1** to 127.0.0.1:502.
3. **I/O mapping:** at the start of the next 20 ms cycle `GVL_IO.abyMbCoils[0].0` = TRUE.
4. **Network 2:** contact `abyMbCoils[0].0` (OR HMI coil 8) → coil `GVL_IO.xStart` = TRUE.
5. **Network 11:** `xStart` → R_TRIG `rtStart` (pin CLK) → pin Q → `xStartRE` = TRUE **for one scan only**.
6. **Network 61:** `X_IDLE` AND `xStartRE` AND NOT `GVL_IO.xEStop` → transition coil `T_IdleStart` = TRUE.
7. **Network 98:** `T_IdleStart` → Set `xRunning`.
8. **Networks 108 and 110/112/114:** `xEnterRelease` → MOVE the next part code (small = 1) into `wCurrentPart`.
9. **Network 153:** `T_IdleStart` → Set `X_RELEASE`, Reset `X_IDLE` – the sequence is now in RELEASE.
10. **Network 172:** `X_RELEASE` → MOVE 1 → `wState`; **network 229** copies `wState` to `awMbInReg[5]`.
11. **Modbus:** input register 5 = 1; the HMI reads it (FC 4) within 300 ms and shows *RELEASE*.

### Example 2 – the PLC creates one box
1. **Network 203:** MOVE `wCurrentPart` → `GVL_IO.wEmitterPart`; **network 223:** → `awMbInReg[0]` → **input
   register 0 = 1** → Factory I/O tag *Emitter Part* = 1 (small box).
2. **Network 20:** after `tState` ≥ `tEmitDelay` (1 s) `xEtEmitDelay` = TRUE.
3. **Network 196:** `X_RELEASE` AND NOT `xStateChanged` AND `xEtEmitDelay` AND NOT `xEtEmitEnd` →
   `GVL_IO.xEmitterEmit` = TRUE for 1 s.
4. **Network 216:** `xEmitterEmit` → `abyMbDI[1].0` → **discrete input 8 = 1** → Factory I/O reads it (FC 2)
   → tag *Emitter Emit* = TRUE → one box appears on C1. C1 is stopped during RELEASE so only one box is made.
5. **Network 64 / 154:** after `tEmitEnd` (2 s) `T_ReleaseDone` → step TO_S1 → **network 187** switches
   `xC1Infeed` ON → **network 208** → DI 0 → conveyor *C1 Infeed* runs.

### Example 3 – the box reaches S1 and is weighed (Figure A.4)
1. Box breaks the beam of *S1 Entry* → **coil 4** → `abyMbCoils[0].4` → **network 6** → `GVL_IO.xS1Entry`.
2. **Network 65:** `X_TO_S1` AND `xS1Entry` → `T_AtS1`; **network 155:** Set `X_WEIGH`, Reset `X_TO_S1`.
3. **Network 188:** `X_WEIGH` → `xScaleConveyor` → **network 209** → DI 1 → the scale belt runs.
4. Box on the platform: tag *Scale Weight* = 4.99 V; the driver multiplies Float tags by **Scale = 100** and
   writes **holding register 0 = 499**.
5. **Network 10:** `awMbHoldReg[0]` → MOVE → `GVL_IO.wScaleWeight` = 499.
6. **Network 34:** compare GT(`wScaleWeight`, `wPresence` = 100) → `xAbovePresence`; **networks 66/156:**
   `T_LoadDetected` → CENTER; after 1.5 s → SETTLE (all belts off: networks 187–189 have no SETTLE contact);
   after 0.5 s → SAMPLE.
7. **Networks 121–124** start a new sample set on entry to SAMPLE; **networks 35–36** give a sample tick
   every 100 ms; **networks 125–128** update minimum, maximum, sum and count; after 5 samples
   **network 69** `T_Measured` and **network 129** divide sum by count → `wPeak` = 499 (the mean).

### Example 4 – classification and sorting of a medium box
1. **Networks 47–49:** `wPeak` ≥ 475 AND ≤ 562 → `xHitMedium`; **network 54:** exactly one band →
   `xSizeMedium`; **network 57:** `xSizeMedium` AND `GVL_PAR.xAcceptMedium` → `xDecisionAccept`.
2. Box reaches S3 → **coil 5** → `xS3AtSorter` → **network 71** `T_AtSorter` → **network 72** `T_Classify` →
   **network 73** `T_ToAccept` → **network 160** Set `X_ACCEPT`.
3. **Networks 189 and 192:** `X_ACCEPT` → `xC2Sort`, `xC4Accept` ON → DI 2, DI 4. **Network 193:** sorter
   (+) stays OFF (straight). Factory I/O carries the box straight over the sorter onto C4.
4. Box at S5 → **coil 7** → `xS5AcceptExit` → **network 16** R_TRIG → `xS5RE` → **network 75**
   `T_AcceptCounted` → **network 104** `wAccepted` + 1 → **networks 205/225** input register 2 (panel
   display) and **network 232** input register 8 (HMI).
5. A small or large box takes the same path but `T_ToReject` → REJECT: **networks 193/194** switch sorter
   (+) and Right ON (DI 5, DI 7), C3 runs (DI 3), the box leaves to the right and S4 (**coil 6**) counts it.

### Example 5 – the HMI Start button
1. Browser: click **START** → `POST /api/cmd/start` to http://127.0.0.1:8080.
2. `pacps_hmi.py` sends Modbus **FC 5 "write single coil", coil 8 = ON**, waits 0.5 s, then coil 8 = OFF.
3. **I/O mapping:** `abyMbCoils[1].0` = TRUE for 0.5 s (25 PLC scans).
4. **Network 2:** the parallel branch `abyMbCoils[1].0` makes `GVL_IO.xStart` TRUE – from here on exactly
   as Example 1. Because Factory I/O only writes coils 0–7 and the HMI only coils 8–10, the two clients
   never overwrite each other.
5. Meanwhile the page polls `GET /api/status` every 300 ms; the server answers with JSON built from
   IR 0–15 (FC 4), DI 0–14 (FC 2), coils 0–7 (FC 1) and HR 0 (FC 3).

### Example 6 – Emergency Stop (fail-safe wiring)
1. The E-stop is a **normally closed (NC)** button: when it is **not** pressed Factory I/O writes coil 3 = 1.
2. Pressed → **coil 3 = 0** → **network 5** has a normally closed contact on `abyMbCoils[0].3`, so
   `GVL_IO.xEStop` = TRUE.
3. **Network 83:** `xEStop` AND NOT `X_ESTOP` → `T_EnterEStop`; **network 170** (the last network of the
   sequence) Sets `X_ESTOP` and Resets **all** other step bits – every output network loses its step contact,
   so all conveyors stop; **networks 197/199** switch the red light (flashing) and siren on.
4. If Factory I/O is disconnected or stopped, coil 3 is no longer written as 1 and also reads 0 → the PLC
   also goes to ESTOP. A broken wire or lost connection therefore stops the machine (fail-safe). *This is a
   simulation and not a certified safety function.*

## A.6 Timing
| Link | Update rate | Notes |
|---|---|---|
| PLC scan (DefaultTask) | 20 ms | `TaskConfiguration.json`; all 246 networks every scan |
| Modbus table ↔ GVL_IO | every PLC scan | done by the I/O mapping |
| Factory I/O ↔ PLC | Factory I/O driver cycle | not configurable in this driver; observed fast enough for 0.5 m/s belts |
| HMI page ↔ HMI server | 300 ms | `setInterval(poll, 300)` in `index.html` |
| HMI command pulse | 0.5 s | long enough to be seen in at least one scan |
| CODESYS 4 monitoring | on demand | only while logged in |

## A.7 What happens on a download or a disconnect
- **Download:** CODESYS stops the application, replaces it and restarts the Modbus server. Factory I/O loses
  its connection and must be reconnected (FILE → Drivers → CONNECT). Until then the NC inputs read 0 and the
  cell is in ESTOP – press Reset after reconnecting.
- **PLC service stopped:** port 502 is closed; Factory I/O shows a driver error and the HMI shows
  *PLC: disconnected*. Start the PLC; the boot application starts automatically.
- **HMI server closed:** the cell keeps running; only the web page stops updating.
- **CODESYS 4 closed:** no effect on the running cell.
