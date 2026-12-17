"""PACPS operator HMI – web page connected to the CODESYS PLC over Modbus TCP.

CODESYS 4 V1.0.0.0 has no visualization component, so the HMI runs as a small local web server
(Python standard library only) that talks to the PLC's ModbusTCP_Server_Device:

  reads   input registers 0..15  (PLC state, fault, counters, last weight, status word ...)
          discrete inputs 0..14  (conveyors, sorter, emitter, stack light, siren)
          coils 0..7             (panel buttons and sensors as written by Factory I/O)
          holding register 0     (live Scale Weight x 100)
  writes  coils 8, 9, 10         (HMI Start / Stop / Reset, momentary 0.5 s pulses)

Run:  python pacps_hmi.py   then open http://127.0.0.1:8080
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plc_ld_generator"))
from mb_watch import Client  # noqa: E402

PLC_HOST, PLC_PORT = "127.0.0.1", 502
HTTP_PORT = 8080

STATES = {0: "IDLE", 1: "RELEASE", 2: "TO S1", 3: "LOAD SCALE", 4: "TO SORTER", 5: "ACCEPT",
          6: "REJECT", 7: "RESET SORTER", 8: "FAULT", 9: "EMERGENCY STOP", 10: "PURGE",
          11: "CENTRE ON SCALE", 12: "SETTLE", 13: "WEIGHING"}
FAULTS = {0: "No fault",
          1: "Line not clear before release (S1/S3/S4/S5 or load on scale)",
          2: "No product at S1 Entry (emitter or infeed problem)",
          3: "Product did not reach or leave the scale (jam on infeed or scale belt)",
          4: "Product did not reach the sorter (jam on C2)",
          5: "Accepted product did not reach S5 (accept path blocked)",
          6: "Rejected product did not reach S4 (reject path blocked)",
          7: "Exit sensor did not clear (product not removed)",
          8: "Unexpected product at sorter (tracking lost)",
          9: "Unexpected product at reject exit",
          10: "Unexpected product at accept exit",
          11: "Scale reading unstable or invalid during weighing (product not fully on the platform?)"}
SIZES = {0: "Unknown / none", 1: "Small", 2: "Medium", 4: "Large"}
DI = ["C1 Infeed", "Scale Conveyor", "C2 Sort", "C3 Reject", "C4 Accept", "Sorter (+)", "Sorter Left",
      "Sorter Right", "Emitter Emit", "Stack Green", "Stack Yellow", "Stack Red", "Start Light",
      "Reset Light", "Siren"]
CMD_COILS = {"start": 8, "stop": 9, "reset": 10}


class Plc:
    def __init__(self):
        self.lock = threading.Lock()
        self.c = None

    def _client(self):
        if self.c is None:
            self.c = Client(PLC_HOST, PLC_PORT)
        return self.c

    def status(self):
        with self.lock:
            try:
                c = self._client()
                ir = c.regs(4, 16)
                di = c.bits(2, 15)
                coils = c.bits(1, 8)
                w = c.regs(3, 1)[0]
            except Exception as e:  # PLC stopped or not reachable
                self.c = None
                return {"connected": False, "error": str(e)}
        sw = ir[13]
        return {
            "connected": True,
            "state": STATES.get(ir[5], str(ir[5])), "stateCode": ir[5],
            "fault": ir[6], "faultText": FAULTS.get(ir[6], "Unknown fault"),
            "lastWeight": ir[7] / 100, "lastRange": ir[14] / 100, "liveWeight": w / 100,
            "accepted": ir[8], "rejected": ir[9], "unknown": ir[10], "total": ir[11],
            "lastSize": SIZES.get(ir[12], str(ir[12])), "currentPart": SIZES.get(ir[15], str(ir[15])),
            "running": bool(sw & 1), "stopRequested": bool(sw & 2), "estopPressed": bool(sw & 4),
            "faultActive": bool(sw & 8), "idle": bool(sw & 16), "inMotion": bool(sw & 32),
            "estopState": bool(sw & 64), "measured": bool(sw & 128),
            "mode": "Automatic (manual mode not implemented)",
            "outputs": {n: v for n, v in zip(DI, di)},
            "sensors": {"S1 Entry": coils[4], "S3 At Sorter": coils[5], "S4 Reject Exit": coils[6],
                        "S5 Accept Exit": coils[7], "Stop healthy (NC)": coils[1],
                        "E-stop healthy (NC)": coils[3]},
        }

    def _write(self, coil, value):
        with self.lock:
            for attempt in (1, 2):          # reconnect once if the PLC was restarted
                try:
                    self._client().write_coil(coil, value)
                    return
                except Exception:
                    self.c = None
                    if attempt == 2:
                        raise

    def command(self, name):
        coil = CMD_COILS[name]
        self._write(coil, True)
        time.sleep(0.5)
        self._write(coil, False)


PLC = Plc()
PAGE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"), encoding="utf-8").read()


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/api/status":
            self._send(200, json.dumps(PLC.status()))
        else:
            self._send(404, "{}")

    def do_POST(self):
        name = self.path.rsplit("/", 1)[-1]
        if self.path.startswith("/api/cmd/") and name in CMD_COILS:
            try:
                PLC.command(name)
                self._send(200, json.dumps({"ok": True, "command": name}))
            except Exception as e:
                self._send(503, json.dumps({"ok": False, "error": str(e)}))
        else:
            self._send(404, "{}")

    def log_message(self, *a):
        pass


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", HTTP_PORT), Handler)
    print(f"PACPS HMI on http://127.0.0.1:{HTTP_PORT}  (PLC {PLC_HOST}:{PLC_PORT})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
