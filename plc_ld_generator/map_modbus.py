"""Writes the Factory I/O 'Modbus TCP/IP Client' tag mapping into the scene file.

Layout must match GVL_IO / ModbusTCP_Server_Device in PACPS_PLC (see gen_pacps_ld.py):
  BitInput n   -> coil n             (sensors, written by Factory I/O)
  NumericInput -> holding register n (Scale Weight, x ScaleFactor 100)
  BitOutput n  -> discrete input n   (actuators, read by Factory I/O)
  NumericOutput-> input register n

Usage: python map_modbus.py <scene.factoryio>   (scene must not be open with unsaved edits)
"""
import sys
import xml.etree.ElementTree as ET

BIT_IN = ["Start", "Stop", "Reset", "Emergency Stop", "S1 Entry", "S3 At Sorter",
          "S4 Reject Exit", "S5 Accept Exit"]
NUM_IN = ["Scale Weight"]
BIT_OUT = ["C1 Infeed", "Scale Conveyor", "C2 Sort", "C3 Reject", "C4 Accept",
           "Pop Up Wheel Sorter 0 (+)", "Pop Up Wheel Sorter 0 (Left)", "Pop Up Wheel Sorter 0 (Right)",
           "Emitter Emit", "Stack Green", "Stack Yellow", "Stack Red", "Start Light", "Reset Light", "Siren"]
NUM_OUT = ["Emitter Part", "Emitter Base", "Display Accepted", "Display Rejected", "Display Size"]


def main(path):
    tree = ET.parse(path)
    root = tree.getroot()
    keys = {}
    for el in root.iter():
        if el.get("Key") and el.get("Name") and el.get("Address") is not None:
            if el.get("Name") in keys:
                raise SystemExit(f"duplicate tag name {el.get('Name')!r}")
            keys[el.get("Name")] = el.get("Key")
    drv = root.find("Drivers/ModbusTCPClient")
    for child in list(drv):
        if child.tag.startswith(("BitInput", "BitOutput", "NumericInput", "NumericOutput")) \
                and child.tag[-1].isdigit():
            drv.remove(child)
    drv.find("Properties").set("ReadCoils", "False")
    drv.find("Properties").set("ReadHoldingRegisters", "False")
    for prefix, names in (("BitInput", BIT_IN), ("NumericInput", NUM_IN),
                          ("BitOutput", BIT_OUT), ("NumericOutput", NUM_OUT)):
        for n, name in enumerate(names):
            ET.SubElement(drv, f"{prefix}{n}", {"PointIOKey": keys[name]})
            print(f"{prefix}{n:<2} <- {name}")
    root.find("Drivers").set("CurrentDriver", "64")   # Modbus TCP/IP Client
    ET.indent(tree, "  ")
    with open(path, "wb") as f:
        f.write(b"\xef\xbb\xbf")
        tree.write(f, encoding="utf-8", xml_declaration=False)


if __name__ == "__main__":
    main(sys.argv[1])
