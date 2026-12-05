"""Optional instrument APIs (SCPI over raw TCP sockets). Used in real mode when configured in bench.yaml.

GW Instek GDS-1000B: LAN socket server (port configurable on the scope, often 3000), SCPI commands like
  :MEASure:SOURce1 CH1 ; :MEASure:FREQuency? ; :MEASure:PK2PK? ; :MEASure:MEAN? ; :MEASure:PDUTy?
Bench DMMs (Keysight/Rigol/Siglent): port 5025, MEAS:VOLT:DC? / MEAS:VOLT:AC? / MEAS:FREQ?
Vision reading of the displays stays the default path - this is a cross-check / fallback.
"""
from __future__ import annotations

import socket


class Scpi:
    def __init__(self, address: str, timeout: float = 3.0):
        host, port = address.rsplit(":", 1)
        self.host, self.port, self.timeout = host, int(port), timeout

    def query(self, cmd: str) -> str:
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
            s.sendall((cmd.strip() + "\n").encode())
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            return buf.decode(errors="replace").strip()


def _num(s: str) -> float | None:
    try:
        return float(s.split(",")[0])
    except (ValueError, IndexError):
        return None


def read_dmm(address: str, mode: str) -> dict:
    cmd = {"DCV": "MEAS:VOLT:DC?", "ACV": "MEAS:VOLT:AC?", "FREQ": "MEAS:FREQ?"}[mode]
    v = _num(Scpi(address).query(cmd))
    return {"mode": mode, "value": v, "unit": "Hz" if mode == "FREQ" else "V", "source": "scpi"}


def read_scope(address: str, channel: int = 1) -> dict:
    s = Scpi(address)
    s.query(f":MEASure:SOURce1 CH{channel};*OPC?")
    out = {}
    for key, cmd in [("freq", ":MEASure:FREQuency?"), ("vpp", ":MEASure:PK2PK?"), ("vavg", ":MEASure:MEAN?"),
                     ("vmax", ":MEASure:MAXimum?"), ("vmin", ":MEASure:MINimum?"), ("duty", ":MEASure:PDUTy?")]:
        out[key] = _num(s.query(cmd))
    if out.get("duty") is not None and out["duty"] > 1:
        out["duty"] /= 100
    return {"measure": out, "source": "scpi"}


# ------------------------------------------------------------------------------------------ setup (real mode)
# Command names follow the GDS-1000B programming manual; double-check against your firmware revision.
def setup_scope(address: str, cfg: dict, channel: int = 1):
    s = Scpi(address)
    ch = f":CHANnel{channel}"
    for cmd in [f"{ch}:DISPlay ON", f"{ch}:COUPling DC", f"{ch}:PROBe:RATio 1", f"{ch}:SCALe {cfg['vdiv']:g}",
                f"{ch}:POSition {cfg['pos_div'] * cfg['vdiv']:g}", f":TIMebase:SCALe {cfg['tdiv']:g}",
                f":TRIGger:SOURce CH{channel}", ":TRIGger:MODe AUTO", f":TRIGger:LEVel {cfg['trig_level']:g}"]:
        s.query(cmd + ";*OPC?")


def autoset_scope(address: str):
    Scpi(address, timeout=8.0).query(":AUTOSet;*OPC?")


def setup_dmm(address: str, mode: str):
    cmd = {"DCV": "CONF:VOLT:DC AUTO", "ACV": "CONF:VOLT:AC AUTO", "FREQ": "CONF:FREQ"}[mode]
    Scpi(address).query(cmd + ";*OPC?")
