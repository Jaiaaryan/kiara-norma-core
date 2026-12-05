"""Electrical model: two probe contacts -> what the DMM and the scope show.

Signal types (boards/*.json "nets"):
  dc   {v, noise?}
  pwm  {freq, duty, high, low?}
  sine {freq, amp, offset}

A measurement is always between TWO contacts: the red (signal) probe and the black (reference) probe.
Both probes go to the DMM (V/COM) and to scope CH1 (tip/ground) in parallel. If either probe is not on
copper the inputs float: the DMM wanders by tens of mV, the scope shows 50 Hz mains hum - that is how a
bad contact is recognised in the real world too.
The scope keeps its settings (V/div, s/div, position, trigger) until something sets them - an auto setup,
Autoset, or the operator. Off-screen signals clip and the scope then can't measure amplitude.
"""
from __future__ import annotations

import math
import random

DMM_MODES = ["DCV", "ACV", "FREQ"]
MAINS_HZ = 50.0
HUM = {"type": "sine", "freq": MAINS_HZ, "amp": 0.11, "offset": 0.0, "noise": 0.015}   # floating 1 MOhm input


def value_at(sig: dict | None, t: float) -> float:
    if sig is None:
        return 0.0
    k = sig["type"]
    if k == "dc":
        return sig["v"]
    if k == "pwm":
        ph = ((t - sig.get("t0", 0.0)) * sig["freq"]) % 1.0      # t0: time of a rising edge (DUT-driven nets)
        return sig["high"] if ph < sig["duty"] else sig.get("low", 0.0)
    if k == "sine":
        return sig["offset"] + sig["amp"] * math.sin(2 * math.pi * sig["freq"] * t)
    return 0.0


def stats(sig: dict | None) -> dict:
    """Ideal measurements of a signal."""
    if sig is None:
        return {"vavg": 0.0, "vpp": 0.0, "vmax": 0.0, "vmin": 0.0, "freq": None, "duty": None, "vrms_ac": 0.0}
    k = sig["type"]
    nz = sig.get("noise", 0.004)
    if k == "dc":
        v = sig["v"]
        return {"vavg": v, "vpp": 2 * nz, "vmax": v + nz, "vmin": v - nz, "freq": None, "duty": None, "vrms_ac": 0.0}
    if k == "pwm":
        hi, lo, d = sig["high"], sig.get("low", 0.0), sig["duty"]
        return {"vavg": lo + d * (hi - lo), "vpp": hi - lo, "vmax": hi, "vmin": lo, "freq": sig["freq"], "duty": d,
                "vrms_ac": (hi - lo) * math.sqrt(d * (1 - d))}
    if k == "sine":
        a, o = sig["amp"], sig["offset"]
        return {"vavg": o, "vpp": 2 * a + 2 * sig.get("noise", 0), "vmax": o + a, "vmin": o - a, "freq": sig["freq"],
                "duty": None, "vrms_ac": a / math.sqrt(2)}
    return stats(None)


def relative(sig: dict | None, ref: dict | None) -> dict | None:
    """Signal of net `sig` measured against net `ref` (only DC references supported)."""
    if sig is None or ref is None:
        return None
    off = ref["v"] if ref["type"] == "dc" else 0.0
    s = dict(sig)
    if s["type"] == "dc":
        s["v"] = s["v"] - off
    elif s["type"] == "pwm":
        s["high"] = s["high"] - off
        s["low"] = s.get("low", 0.0) - off
    elif s["type"] == "sine":
        s["offset"] = s["offset"] - off
    return s


# ------------------------------------------------------------------------------------------ DMM
class Dmm:
    """DMM with autorange. Open inputs drift (10 MOhm input picks up whatever is around).

    style "bench":  6-digit bench meter, display updates 10x per second.
    style "ex330":  Extech EX330 handheld, 4000 counts, display updates ~3x per second (sample and hold), no remote
                    interface. `value` is what the display shows (rounded to the range resolution).
    """

    def __init__(self, style: str = "bench"):
        self.mode = "DCV"
        self.drift = 0.0
        self.style = style
        self.update_hz = 2.0 if style == "ex330" else 10.0
        self._held: dict | None = None
        self._held_t = -1.0
        self._held_key = None

    def reading(self, sig: dict | None, t: float) -> dict:
        """What the display shows at sim time t (the display only refreshes update_hz times per second)."""
        key = (self.mode, sig is None)
        if self._held is not None and self._held_key[0] == self.mode and 0 <= t - self._held_t < 1.0 / self.update_hz:
            return self._held
        r = self._measure(sig, t)
        if self.style == "ex330":
            r = _ex330(r)
        self._held, self._held_t, self._held_key = r, t, key
        return r

    def _measure(self, sig: dict | None, t: float) -> dict:
        mode = self.mode
        if sig is None:  # open leads
            self.drift = max(-0.09, min(0.09, self.drift * 0.97 + random.gauss(0, 0.012)))
            if mode == "FREQ":
                return {"mode": mode, "value": 0.0, "unit": "Hz", "text": "0.000 Hz", "overload": False, "open": True}
            if mode == "ACV":
                v = abs(0.035 + random.gauss(0, 0.01))
                return {"mode": mode, "value": round(v, 4), "unit": "V", "text": _fmt_v(v) + " AC", "overload": False, "open": True}
            v = self.drift
            return {"mode": mode, "value": round(v, 4), "unit": "V", "text": _fmt_v(v), "overload": False, "open": True}
        self.drift = 0.0
        st = stats(sig)
        if mode == "DCV":
            if sig["type"] in ("pwm", "sine") and sig["freq"] < 5:      # slow blink: the DMM follows the level
                v = value_at(sig, t)
            else:
                v = st["vavg"]
            v += random.gauss(0, sig.get("noise", 0.0006) if sig["type"] == "dc" else sig.get("noise", 0.002))
            return {"mode": mode, "value": round(v, 4), "unit": "V", "text": _fmt_v(v), "overload": abs(v) > 1000, "open": False}
        if mode == "ACV":
            v = st["vrms_ac"] + abs(random.gauss(0, 0.0008))
            return {"mode": mode, "value": round(v, 4), "unit": "V", "text": _fmt_v(v) + " AC", "overload": False, "open": False}
        f = (st["freq"] or 0.0) * (1 + random.gauss(0, 2e-5))
        return {"mode": mode, "value": round(f, 3), "unit": "Hz", "text": _fmt_f(f), "overload": False, "open": False}


def _ex330(r: dict) -> dict:
    """Format a reading like the EX330 LCD: 4000 counts, autorange 400 mV / 4 V / 40 V / 400 V / 600 V."""
    flags = ["AUTO", {"DCV": "DC", "ACV": "AC", "FREQ": "Hz"}[r["mode"]]]
    if r["mode"] == "FREQ":
        f = r["value"]
        text = f"{f:.3f} Hz" if f < 10 else f"{f:.2f} Hz" if f < 100 else f"{f:.1f} Hz" if f < 1000 else f"{f / 1000:.3f} kHz"
        return {**r, "text": text, "flags": flags}
    v = r["value"]
    a = abs(v)
    if a < 0.4:
        v = round(v, 4)
        text = f"{v * 1000:.1f} mV"
    elif a < 4:
        v = round(v, 3)
        text = f"{v:.3f} V"
    elif a < 40:
        v = round(v, 2)
        text = f"{v:.2f} V"
    elif a < 400:
        v = round(v, 1)
        text = f"{v:.1f} V"
    else:
        v = round(v)
        text = f"{v:.0f} V"
    over = a > 600
    return {**r, "value": v, "text": "OL V" if over else text, "overload": over, "flags": flags}


# ------------------------------------------------------------------------------------------ scope
DEFAULT_SCOPE = {"vdiv": 2.0, "pos_div": -2.0, "tdiv": 1e-3, "trig_level": 1.0, "coupling": "DC", "probe": "1X",
                 "preset": "power-on", "measure": ["freq", "duty", "vpp", "vavg", "vmax", "vmin"]}
GRID_V, GRID_T = 4.0, 5.0   # +-4 vertical divs, +-5 horizontal divs


class Scope:
    """CH1 of a GDS-1000B-like scope. Settings persist until setup/autoset/operator change them."""

    def __init__(self):
        self.cfg = dict(DEFAULT_SCOPE)

    # ---- setups (what the auto instrument setup or an operator would dial in)
    def preset(self, kind: str, expect_v: float | None = None, expect_hz: float | None = None) -> dict:
        """kind 'dc': DC level + ripple, 'waveform': PWM/clock/AC. Expectations come from the test plan."""
        v = abs(expect_v) if expect_v else 5.0
        if kind == "dc":
            vdiv = _nice_up(max(v, 0.2) * 1.15 / 6.0)
            self.cfg.update(vdiv=vdiv, pos_div=-3.0, tdiv=10e-3, trig_level=round(v / 2, 3), preset="DC level",
                            measure=["vavg", "vpp", "vmax", "vmin"])
        else:
            vdiv = _nice_up(max(v, 0.2) * 1.15 / 6.0)
            tdiv = _nice_up(3.0 / expect_hz / 10) if expect_hz else 500e-6
            self.cfg.update(vdiv=vdiv, pos_div=-3.0, tdiv=tdiv, trig_level=round(v / 2, 3), preset="Waveform",
                            measure=["freq", "duty", "vpp", "vmax", "vmin", "vavg"])
        return dict(self.cfg)

    def autoset(self, sig: dict | None) -> dict:
        """Front-panel Autoset: fits the signal on screen (timebase for ~2.5 periods when it is periodic)."""
        st = stats(sig)
        span = max(st["vmax"] - min(st["vmin"], 0.0), 0.05)
        vdiv = _nice_up(span * 1.1 / 6.0)
        tdiv = _nice_up((2.5 / st["freq"]) / 10) if st["freq"] and st["freq"] >= 2 else 10e-3
        self.cfg.update(vdiv=vdiv, pos_div=-3.0 if st["vmin"] >= -0.05 else 0.0, tdiv=tdiv,
                        trig_level=round((st["vmax"] + st["vmin"]) / 2, 3), preset="Autoset")
        return dict(self.cfg)

    # ---- what the screen shows
    def view(self, sig: dict | None) -> dict:
        c = self.cfg
        connected = sig is not None
        s = sig if connected else HUM
        st = stats(s)
        top = (GRID_V - c["pos_div"]) * c["vdiv"]       # highest on-screen voltage
        bot = (-GRID_V - c["pos_div"]) * c["vdiv"]
        clipped = st["vmax"] > top or st["vmin"] < bot
        f = st["freq"]
        window = 2 * GRID_T * c["tdiv"]
        periodic = f is not None and window * f >= 1.2
        triggered = periodic and st["vmin"] < c["trig_level"] < st["vmax"]
        meas = {}
        for k in c["measure"]:
            if k in ("freq", "duty"):
                ok = periodic and not (st["vmin"] > top or st["vmax"] < bot)
                meas[k] = st[k] if ok else None
            else:
                meas[k] = None if clipped else st[k]
        meas = {k: (round(v, 5) if isinstance(v, float) else v) for k, v in meas.items()}
        return {"connected": connected, "signal": s, **c, "measure": meas, "clipped": clipped, "triggered": triggered}


def _nice_up(x: float) -> float:
    """Next 1-2-5 step >= x."""
    if x <= 0:
        return 1.0
    e = math.floor(math.log10(x))
    for m in (1, 2, 5, 10):
        if m * 10 ** e >= x * 0.999:
            return round(m * 10 ** e, 12)
    return 10 ** (e + 1)


def _fmt_v(v: float) -> str:
    a = abs(v)
    if a < 1:
        return f"{v * 1000:+.2f} mV"
    if a < 10:
        return f"{v:+.4f} V"
    if a < 100:
        return f"{v:+.3f} V"
    return f"{v:+.2f} V"


def _fmt_f(f: float) -> str:
    if f >= 1e6:
        return f"{f / 1e6:.4f} MHz"
    if f >= 1e3:
        return f"{f / 1e3:.4f} kHz"
    return f"{f:.3f} Hz"
