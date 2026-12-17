"""Read-only Modbus monitor for the PACPS PLC (never writes; Factory I/O owns the coils).

Usage: python mb_watch.py [seconds] [interval]
Prints state, fault, counters, inputs/outputs and the live Scale Weight; tracks peaks per product.
"""
import socket
import struct
import sys
import time

STATES = ["IDLE", "RELEASE", "TO_S1", "WEIGH", "TO_SORTER", "ACCEPT", "REJECT",
          "RESET_SORTER", "FAULT", "ESTOP", "PURGE", "CENTER", "SETTLE", "SAMPLE"]
COILS = ["Start", "Stop(NC)", "Reset", "EStop(NC)", "S1", "S3", "S4", "S5"]
DI = ["C1", "Scale", "C2", "C3", "C4", "Srt+", "SrtL", "SrtR", "Emit", "Grn", "Yel", "Red",
      "StartL", "ResetL", "Siren"]


class Client:
    def __init__(self, host="127.0.0.1", port=502):
        self.s = socket.create_connection((host, port), timeout=3)
        self.tid = 0

    def _req(self, fc, addr, n):
        self.tid = (self.tid + 1) & 0xFFFF
        self.s.sendall(struct.pack(">HHHBBHH", self.tid, 0, 6, 1, fc, addr, n))
        hdr = self.s.recv(9)
        if hdr[7] & 0x80:
            raise IOError(f"modbus exception {hdr[8]}")
        data = b""
        while len(data) < hdr[8]:
            data += self.s.recv(hdr[8] - len(data))
        return data

    def write_coil(self, addr, value):
        """FC5 write single coil (used only by the HMI for its own command coils 8..10)."""
        self.tid = (self.tid + 1) & 0xFFFF
        self.s.sendall(struct.pack(">HHHBBHH", self.tid, 0, 6, 1, 5, addr, 0xFF00 if value else 0))
        r = self.s.recv(12)
        if r[7] & 0x80:
            raise IOError(f"modbus exception {r[8]}")

    def bits(self, fc, n):
        d = self._req(fc, 0, n)
        return [bool(d[i // 8] >> (i % 8) & 1) for i in range(n)]

    def regs(self, fc, n):
        d = self._req(fc, 0, n)
        return list(struct.unpack(f">{n}H", d))


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 0
    every = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
    c = Client()
    t0 = time.time()
    last = None
    peaks = []
    while True:
        coils = c.bits(1, 8)
        di = c.bits(2, 15)
        hr = c.regs(3, 1)
        ir = c.regs(4, 8)
        st = STATES[ir[5]] if ir[5] < len(STATES) else str(ir[5])
        line = (f"{time.time() - t0:6.1f}s {st:<12} fault={ir[6]:<2} part={ir[0]} acc={ir[2]} rej={ir[3]} "
                f"size={ir[4]} lastpeak={ir[7]:<5} weight={hr[0]:<5} "
                f"in[{' '.join(n for n, v in zip(COILS, coils) if v)}] "
                f"out[{' '.join(n for n, v in zip(DI, di) if v)}]")
        if line[8:] != last:
            print(line, flush=True)
            last = line[8:]
            if peaks[-1:] != [ir[7]]:
                peaks.append(ir[7])
        if time.time() - t0 >= secs:
            break
        time.sleep(every)


if __name__ == "__main__":
    main()
