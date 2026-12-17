"""Inject or clear a simulated fault in Factory I/O for the live demonstration.

  python demo_fault.py "C2 Sort" off      motor C2 fails (stuck OFF)         -> fault 4 while transporting
  python demo_fault.py "Emitter Emit" off emitter fails                      -> fault 2 on next release
  python demo_fault.py "S5 Accept Exit" on  sensor short circuit while idle  -> fault 10
  python demo_fault.py clear              remove every injection made by this script

Then press Reset on the HMI or panel to recover (PURGE -> IDLE).
Needs the Factory I/O Web API (console: app.web_server = True).
"""
import json
import pathlib
import sys
import urllib.request

FIO = "http://localhost:7410"
STATE = pathlib.Path(__file__).with_name(".demo_faults.json")


def put(kind, name, value):
    req = urllib.request.Request(f"{FIO}/api/tag/values-always{kind}/by-name", method="PUT",
                                 data=json.dumps([{"name": name, "value": value}]).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3) as r:
        r.read()


def main():
    active = json.loads(STATE.read_text()) if STATE.exists() else []
    if len(sys.argv) == 2 and sys.argv[1] == "clear":
        for name, kind in active:
            put(kind, name, False)
            print(f"cleared {name} (always {kind})")
        STATE.unlink(missing_ok=True)
        return
    if len(sys.argv) != 3 or sys.argv[2] not in ("on", "off"):
        sys.exit(__doc__)
    name, kind = sys.argv[1], sys.argv[2]
    put(kind, name, True)
    active.append([name, kind])
    STATE.write_text(json.dumps(active))
    print(f"{name} forced always {kind.upper()} - clear with: python demo_fault.py clear")


if __name__ == "__main__":
    main()
