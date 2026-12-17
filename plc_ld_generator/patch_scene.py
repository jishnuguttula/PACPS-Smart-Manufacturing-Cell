"""Prepares the Factory I/O scene for the CODESYS Ladder controller (Modbus).

- removes stray TAB characters from tag names
- renames the belt conveyors to C1 Infeed / C2 Sort / C3 Reject / C4 Accept
- clears forced values on every output the PLC drives (removers stay forced ON)
- adds an operator panel copied from the shipped 'Elevator (Advanced)' scene:
  column, switchboard, Start / Stop / Reset / Emergency Stop buttons, three digital displays
(Stack light and siren are added in the Factory I/O editor: no shipped scene contains them.)

Usage: python patch_scene.py <scene.factoryio>    (writes the file in place; keep a backup)
"""
import copy
import sys
import uuid
import xml.etree.ElementTree as ET

ELEVATOR = r"C:\Program Files (x86)\Real Games\Factory IO\Scenes\Elevator (Advanced).factoryio"

RENAME = {
    "\tEmitter Part": "Emitter Part",
    "\tScale Conveyor": "Scale Conveyor",
    "\tScale Weight": "Scale Weight",
    "Belt Conveyor (2m) 1": "C1 Infeed",
    "Belt Conveyor (4m) 1": "C2 Sort",
    "Belt Conveyor (2m) 2": "C3 Reject",
    "Belt Conveyor (2m) 0": "C4 Accept",
}
PLC_OUTPUTS = {"C1 Infeed", "C2 Sort", "C3 Reject", "C4 Accept", "Scale Conveyor",
               "Emitter Emit", "Emitter Part", "Emitter Base",
               "Pop Up Wheel Sorter 0 (+)", "Pop Up Wheel Sorter 0 (Left)",
               "Pop Up Wheel Sorter 0 (Right)"}

# column at (243, 8, 150); offsets copied from the Elevator scene panel (column at 276,8,158)
COL = (243, 8, 150)
PANEL = [  # prefab, (dx, dy, dz), {old tag name: new name}, n-th occurrence
    ("Column", (0, 0, 0), {}, 0),
    ("ElectricSwitchboard", (1, 4, 0), {}, 0),
    ("StartPushButton", (3, 4, -1), {"Start": "Start", "Start light": "Start Light"}, 0),
    ("StopPushButton", (3, 4, 0), {"Stop": "Stop", "Stop light": "Stop Light"}, 0),
    ("ResetPushButton", (3, 4, 1), {"Reset": "Reset", "Reset light": "Reset Light"}, 0),
    ("EmergencyStopButton", (3, 5, 0), {"Emergency stop": "Emergency Stop"}, 0),
    ("DigitalDisplay", (3, 2, -1), {"Display": "Display Accepted"}, 0),
    ("DigitalDisplay", (3, 2, 0), {"Display": "Display Rejected"}, 0),
    ("DigitalDisplay", (3, 2, 1), {"Display": "Display Size"}, 0),
]
IO_KINDS = ("BinaryInput", "BinaryOutput", "IntOutput", "IntInput", "AnalogueInput", "AnalogueOutput",
            "FloatInput", "FloatOutput")


def main(path):
    tree = ET.parse(path)
    root = tree.getroot()
    objs = root.findall("Object")

    for el in root.iter():
        name = el.get("Name")
        if name is None or el.tag not in IO_KINDS:
            continue
        if name in RENAME:
            el.set("Name", RENAME[name])
            print(f"renamed {name!r} -> {RENAME[name]!r}")
        if el.get("Name") in PLC_OUTPUTS and el.get("UseForcedValue") == "True":
            el.set("UseForcedValue", "False")
            print(f"unforced {el.get('Name')!r}")

    existing = {o.find("Proxy").get("PrefabName") for o in objs}
    if "StartPushButton" in existing:
        print("panel already present, not adding it again")
    else:
        # next free address per IO kind
        nxt = {}
        for el in root.iter():
            if el.tag in IO_KINDS and el.get("Address") is not None:
                nxt[el.tag] = max(nxt.get(el.tag, -1), int(el.get("Address")))
        src = {}
        for o in ET.parse(ELEVATOR).getroot().findall("Object"):
            src.setdefault(o.find("Proxy").get("PrefabName"), []).append(o)
        insert_at = list(root).index(objs[-1]) + 1
        for prefab, (dx, dy, dz), names, nth in PANEL:
            o = copy.deepcopy(src[prefab][nth])
            px = o.find("Proxy")
            px.set("Key", str(uuid.uuid4()))
            pos = px.find("Position")
            pos.set("X", str(COL[0] + dx)); pos.set("Y", str(COL[1] + dy)); pos.set("Z", str(COL[2] + dz))
            for el in o.iter():
                if el.tag in IO_KINDS:
                    el.set("Key", str(uuid.uuid4()))
                    el.set("Name", names.get(el.get("Name"), el.get("Name")))
                    nxt[el.tag] = nxt.get(el.tag, -1) + 1
                    el.set("Address", str(nxt[el.tag]))
                    el.set("UseForcedValue", "False")
            root.insert(insert_at, o)
            insert_at += 1
            print(f"added {prefab} at {pos.get('X')},{pos.get('Y')},{pos.get('Z')} "
                  f"{[e.get('Name') for e in o.iter() if e.tag in IO_KINDS]}")

    ET.indent(tree, "  ")
    with open(path, "wb") as f:
        f.write(b"\xef\xbb\xbf")
        tree.write(f, encoding="utf-8", xml_declaration=False)


if __name__ == "__main__":
    main(sys.argv[1])
