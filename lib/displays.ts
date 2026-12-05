"use client";
// 2D canvas renderers for the instrument displays (shown on the 3D instruments, read by the vision AI).
import type { DmmState, ScopeState, Signal } from "./types";

export function fmtSI(v: number | null | undefined, unit: string, digits = 3): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "----";
  const a = Math.abs(v);
  if (a < 1e-12) return `0${unit}`;
  const pre: [number, string][] = [
    [1e6, "M"],
    [1e3, "k"],
    [1, ""],
    [1e-3, "m"],
    [1e-6, "u"],
    [1e-9, "n"],
  ];
  for (const [f, p] of pre) {
    if (a >= f * 0.9995 || f === 1e-9) {
      const x = v / f;
      const d = Math.max(0, digits - Math.floor(Math.log10(Math.max(Math.abs(x), 1))) - 1);
      return `${x.toFixed(d)}${p}${unit}`;
    }
  }
  return `${v}${unit}`;
}

function sample(sig: Signal, t: number, vdiv: number): number {
  const n = (Math.random() - 0.5) * vdiv * 0.025;
  switch (sig.type) {
    case "dc":
      return sig.v + n;
    case "pwm": {
      const ph = (((t * sig.freq) % 1) + 1) % 1;
      return (ph < sig.duty ? sig.high : (sig.low ?? 0)) + n;
    }
    case "sine":
      return sig.offset + sig.amp * Math.sin(2 * Math.PI * sig.freq * t) + n;
    case "noise":
      return (Math.random() - 0.5) * 2 * sig.amp;
    default: // "dut" nets never reach the display (the server resolves them to pwm / dc)
      return n;
  }
}

/** GDS-1000B-like screen, 800x480. */
export function drawScope(c: CanvasRenderingContext2D, st: ScopeState | undefined, now: number) {
  const W = 800,
    H = 480;
  const top = 30,
    bot = 450,
    gx0 = 8,
    gx1 = 628; // 10 div x 62 px, 8 div x 52.5 px
  const divX = (gx1 - gx0) / 10,
    divY = (bot - top) / 8;
  c.fillStyle = "#04060a";
  c.fillRect(0, 0, W, H);

  // top bar
  c.fillStyle = "#1b2433";
  c.fillRect(0, 0, W, 26);
  c.font = "bold 15px monospace";
  c.fillStyle = "#4fd1ff";
  c.fillText("GW INSTEK", 8, 18);
  c.fillStyle = "#e8e8e8";
  c.font = "15px monospace";
  c.fillText(`H ${fmtSI(0, "s")}`, 300, 18);
  c.fillStyle = st?.triggered ? "#5cff7a" : "#ffb84a";
  c.fillText(st?.triggered ? "Trig'd" : "Auto", 520, 18);
  if (st?.preset && st.preset !== "power-on") {
    c.fillStyle = "#8aa0bf";
    c.fillText(st.preset, 400, 18);
  }
  c.fillStyle = "#c8c8c8";
  c.fillText("1104B", 720, 18);

  // graticule
  c.strokeStyle = "#2a3140";
  c.lineWidth = 1;
  for (let i = 0; i <= 10; i++) {
    c.beginPath();
    c.setLineDash(i === 0 || i === 10 ? [] : [2, 4]);
    c.moveTo(gx0 + i * divX, top);
    c.lineTo(gx0 + i * divX, bot);
    c.stroke();
  }
  for (let j = 0; j <= 8; j++) {
    c.beginPath();
    c.setLineDash(j === 0 || j === 8 ? [] : [2, 4]);
    c.moveTo(gx0, top + j * divY);
    c.lineTo(gx1, top + j * divY);
    c.stroke();
  }
  c.setLineDash([]);
  c.strokeStyle = "#3b4558";
  const cx = (gx0 + gx1) / 2,
    cy = (top + bot) / 2;
  for (let i = 0; i <= 50; i++) {
    const x = gx0 + (i * (gx1 - gx0)) / 50;
    c.beginPath();
    c.moveTo(x, cy - 3);
    c.lineTo(x, cy + 3);
    c.stroke();
  }
  for (let j = 0; j <= 40; j++) {
    const y = top + (j * (bot - top)) / 40;
    c.beginPath();
    c.moveTo(cx - 3, y);
    c.lineTo(cx + 3, y);
    c.stroke();
  }

  const vdiv = st?.vdiv ?? 1,
    tdiv = st?.tdiv ?? 1e-3,
    pos = st?.pos_div ?? 0;
  const sig: Signal = st?.signal ?? { type: "noise", amp: 0.02 };
  const yOf = (v: number) => cy - (v / vdiv + pos) * divY;
  // ground (0 V) marker
  const gy = Math.max(top + 4, Math.min(bot - 4, yOf(0)));
  c.fillStyle = "#f4e04d";
  c.beginPath();
  c.moveTo(0, gy - 7);
  c.lineTo(9, gy);
  c.lineTo(0, gy + 7);
  c.fill();
  c.fillStyle = "#04060a";
  c.font = "bold 10px monospace";
  c.fillText("1", 1, gy + 4);

  // trace (triggered on the rising edge at t=0 = screen centre)
  c.save();
  c.beginPath();
  c.rect(gx0, top, gx1 - gx0, bot - top);
  c.clip();
  c.strokeStyle = "#f4e04d";
  c.shadowColor = "#f4e04d";
  c.shadowBlur = 6;
  c.lineWidth = 2;
  c.beginPath();
  const N = 620;
  let py = 0;
  // untriggered: every sweep starts at a random phase -> the trace rolls / smears like on the real scope
  const t0 = st?.triggered ? 0 : Math.random() * 10 * tdiv;
  for (let i = 0; i <= N; i++) {
    const x = gx0 + (i / N) * (gx1 - gx0);
    const t = ((i / N) * 10 - 5) * tdiv + t0;
    const v = sample(sig, t, vdiv);
    const y = yOf(v);
    if (i === 0) c.moveTo(x, y);
    else if (sig.type === "pwm" && Math.abs(y - py) > 4) {
      c.lineTo(x, py);
      c.lineTo(x, y);
    } else c.lineTo(x, y);
    py = y;
  }
  c.stroke();
  c.restore();

  // trigger level marker
  const trig = st?.trig_level ?? 0;
  const ty = Math.max(top, Math.min(bot, yOf(trig)));
  c.fillStyle = "#ff9a3c";
  c.beginPath();
  c.moveTo(gx1 + 9, ty - 6);
  c.lineTo(gx1 + 1, ty);
  c.lineTo(gx1 + 9, ty + 6);
  c.fill();

  // measurement panel (right)
  c.fillStyle = "#0d1420";
  c.fillRect(640, 30, 160, 420);
  c.strokeStyle = "#2f3b52";
  c.strokeRect(640.5, 30.5, 159, 419);
  // the scope shows "?" when it can't measure (clipped trace, less than a period on screen)
  const m = (st?.measure ?? {}) as Record<string, number | null | undefined>;
  const NAMES: Record<string, [string, (v: number) => string]> = {
    freq: ["Freq", (v) => fmtSI(v, "Hz", 4)],
    duty: ["Duty", (v) => `${(v * 100).toFixed(1)}%`],
    vpp: ["Pk-Pk", (v) => fmtSI(v, "V", 3)],
    vavg: ["Mean", (v) => fmtSI(v, "V", 3)],
    vmax: ["Max", (v) => fmtSI(v, "V", 3)],
    vmin: ["Min", (v) => fmtSI(v, "V", 3)],
  };
  const keys = Object.keys(m).filter((k) => NAMES[k]).slice(0, 6);
  const rows: [string, string][] = keys.map((k) => [NAMES[k][0], m[k] == null ? "?" : NAMES[k][1](m[k] as number)]);
  c.font = "bold 14px monospace";
  c.fillStyle = "#f4e04d";
  c.fillText("CH1 Measure", 652, 54);
  rows.forEach(([k, v], i) => {
    const y = 92 + i * 62;
    c.fillStyle = "#8aa0bf";
    c.font = "15px monospace";
    c.fillText(k, 652, y);
    c.fillStyle = "#ffffff";
    c.font = "bold 22px monospace";
    c.fillText(v, 652, y + 26);
  });

  // bottom bar
  c.fillStyle = "#1b2433";
  c.fillRect(0, 454, W, 26);
  c.fillStyle = "#f4e04d";
  c.fillRect(6, 457, 120, 20);
  c.fillStyle = "#000";
  c.font = "bold 15px monospace";
  c.fillText(`CH1  ${fmtSI(vdiv, "V", 2)}`, 12, 472);
  c.fillStyle = "#e8e8e8";
  c.font = "15px monospace";
  c.fillText(`H  ${fmtSI(tdiv, "s", 2)}`, 160, 472);
  c.fillText(`f  CH1  ${fmtSI(trig, "V", 3)}`, 330, 472);
  c.fillStyle = "#9aa4b5";
  c.fillText(`${st?.coupling ?? "DC"} ${(st?.probe ?? "1X").toLowerCase()}`, 560, 472);
  if (st?.clipped) {
    c.fillStyle = "#ff5a4e";
    c.fillText("CLIP", 470, 472);
  }
  c.fillText(new Date(now).toTimeString().slice(0, 8), 690, 472);
}

// ------------------------------------------------------------------------- 7-segment DMM LCD
const SEG: Record<string, string> = {
  "0": "abcdef",
  "1": "bc",
  "2": "abdeg",
  "3": "abcdg",
  "4": "bcfg",
  "5": "acdfg",
  "6": "acdefg",
  "7": "abc",
  "8": "abcdefg",
  "9": "abcdfg",
  "-": "g",
  " ": "",
  O: "abcdef",
  L: "def",
};

function seg(c: CanvasRenderingContext2D, ch: string, x: number, y: number, w: number, h: number, on: string, off: string) {
  const t = w * 0.17;
  const sk = w * 0.12; // italic skew
  const segs = SEG[ch] ?? "";
  const X = (px: number, py: number): [number, number] => [x + px + sk * (1 - py / h), y + py];
  const poly = (pts: [number, number][], lit: boolean) => {
    c.fillStyle = lit ? on : off;
    c.beginPath();
    pts.forEach(([px, py], i) => {
      const [a, b] = X(px, py);
      if (i === 0) c.moveTo(a, b);
      else c.lineTo(a, b);
    });
    c.closePath();
    c.fill();
  };
  const hh = h / 2;
  const g = t * 0.25;
  const horiz = (py: number): [number, number][] => [
    [t / 2 + g, py],
    [t + g, py - t / 2],
    [w - t - g, py - t / 2],
    [w - t / 2 - g, py],
    [w - t - g, py + t / 2],
    [t + g, py + t / 2],
  ];
  const vert = (px: number, y0: number, y1: number): [number, number][] => [
    [px, y0 + g],
    [px + t / 2, y0 + t / 2 + g],
    [px + t / 2, y1 - t / 2 - g],
    [px, y1 - g],
    [px - t / 2, y1 - t / 2 - g],
    [px - t / 2, y0 + t / 2 + g],
  ];
  poly(horiz(t / 2), segs.includes("a"));
  poly(vert(w - t / 2, t / 2, hh), segs.includes("b"));
  poly(vert(w - t / 2, hh, h - t / 2), segs.includes("c"));
  poly(horiz(h - t / 2), segs.includes("d"));
  poly(vert(t / 2, hh, h - t / 2), segs.includes("e"));
  poly(vert(t / 2, t / 2, hh), segs.includes("f"));
  poly(horiz(hh), segs.includes("g"));
}

/** Bench DMM LCD, 600x240. */
export function drawDmm(c: CanvasRenderingContext2D, st: DmmState | undefined) {
  const W = 600,
    H = 240;
  const bg = c.createLinearGradient(0, 0, 0, H);
  bg.addColorStop(0, "#b7c2ad");
  bg.addColorStop(1, "#a3af99");
  c.fillStyle = bg;
  c.fillRect(0, 0, W, H);
  const on = "#151a14",
    off = "rgba(20,30,20,0.06)";

  const mode = st?.mode ?? "DCV";
  let num = "-----",
    unit = "V";
  if (st) {
    const parts = st.text.trim().split(/\s+/);
    num = parts[0] ?? "";
    unit = parts[1] ?? "";
    if (st.overload) num = " OL";
  }
  // sign
  const neg = num.startsWith("-");
  num = num.replace(/^[+-]/, "");
  c.fillStyle = on;
  if (neg) c.fillRect(22, 112, 34, 10);

  // digits (max 6 + dp)
  const digits: { ch: string; dp: boolean }[] = [];
  for (const ch of num) {
    if (ch === "." && digits.length) digits[digits.length - 1].dp = true;
    else digits.push({ ch, dp: false });
  }
  while (digits.length < 6) digits.unshift({ ch: " ", dp: false });
  const dw = 64,
    dh = 128,
    x0 = 66,
    y0 = 54;
  digits.slice(-6).forEach((d, i) => {
    const x = x0 + i * (dw + 14);
    seg(c, d.ch, x, y0, dw, dh, on, off);
    if (d.dp) {
      c.fillStyle = on;
      c.fillRect(x + dw + 1, y0 + dh - 12, 11, 12);
    }
  });
  // unit + annunciators
  c.fillStyle = on;
  c.font = "bold 40px Arial";
  c.fillText(unit, 540 - c.measureText(unit).width / 2, 176);
  c.font = "bold 22px Arial";
  c.fillText(mode === "DCV" ? "DC" : mode === "ACV" ? "AC" : "FREQ", 500, 44);
  c.fillText("AUTO", 24, 44);
  c.font = "18px Arial";
  c.fillText("RMT", 140, 44);
  // bar graph
  const frac = st ? Math.min(1, Math.abs(st.value) / (mode === "FREQ" ? 1e6 : 50)) : 0;
  for (let i = 0; i < 42; i++) {
    c.fillStyle = i / 42 < Math.max(frac, 0.02) ? on : off;
    c.fillRect(24 + i * 13, 204, 9, 14);
  }
}
