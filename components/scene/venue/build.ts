"use client";
// The building as cheap instanced geometry (V frame, see anchor.ts). Textured floors / walls / glass live in Venue.tsx.
// Modelled after the photos of the KIT maker space: event room with tiered seating, double-height hall with mezzanine,
// maker space with the electronics benches by the brick wall. Scale is compressed.
import { rng } from "@/lib/three-utils";
import { X_E, X_ER, X_W, Y_BRICK, Y_EDGE, Y_ERN, Y_S, ZC, ZCE, ZG, ZU, type V3 } from "./anchor";
import { Batch } from "./batch";

const ALU = "#b8bbbe";
const STEEL = "#5a5e63";
const WHITE = "#e8e7e2";
const BLACK = "#1b1c1e";
const BLUE = "#2456b8";
const ORANGE = "#e8641e";
const CONCRETE = "#a19f9a";
const CONCRETE_D = "#8b8984";
const OAK = "#c9a770";
const D = Math.PI / 180;

// ---------------------------------------------------------------------------------------------- furniture
/** Black/blue lab chair. Origin on the floor, backrest at +y. */
function labChair(b: Batch, p: V3, yaw: number) {
  b.at(p, yaw, () => {
    for (let k = 0; k < 5; k++) b.bar("matte", [0, 0, 0.06], [Math.cos(k * 72 * D) * 0.3, Math.sin(k * 72 * D) * 0.3, 0.04], 0.035, BLACK);
    b.rod("metal", [0, 0, 0.05], [0, 0, 0.42], 0.025, "#8a8d90");
    b.box("matte", [0, 0, 0.46], [0.46, 0.44, 0.08], BLACK);
    b.box("matte", [0, 0.21, 0.78], [0.42, 0.07, 0.46], BLACK, [-8, 0, 0]);
    b.box("gloss", [-0.215, 0.2, 0.6], [0.035, 0.1, 0.13], BLUE);
    b.box("gloss", [0.215, 0.2, 0.6], [0.035, 0.1, 0.13], BLUE);
  });
}

/** Shell chair on a black sled frame (event room). Origin on the floor, faces -y. */
function shellChair(b: Batch, p: V3, yaw: number, c: string) {
  b.at(p, yaw, () => {
    for (const s of [-1, 1]) {
      b.box("matte", [s * 0.21, 0, 0.012], [0.016, 0.44, 0.016], BLACK);
      b.bar("matte", [s * 0.21, -0.21, 0.01], [s * 0.2, -0.17, 0.44], 0.016, BLACK);
      b.bar("matte", [s * 0.21, 0.21, 0.01], [s * 0.2, 0.16, 0.44], 0.016, BLACK);
    }
    b.box("gloss", [0, -0.01, 0.45], [0.43, 0.4, 0.03], c);
    b.box("gloss", [0, 0.2, 0.66], [0.43, 0.03, 0.42], c, [-10, 0, 0]);
  });
}

/** Small ElRobot-like arm (ghost of the twin on the neighbouring benches). Origin = base on the table, leans towards side*x. */
function ghostArm(b: Batch, p: V3, side: number, probe: string) {
  b.at(p, 0, () => {
    const J: V3[] = [
      [0, 0, 0],
      [0, 0, 0.1],
      [-side * 0.03, 0.03, 0.24],
      [side * 0.1, -0.01, 0.3],
      [side * 0.16, -0.03, 0.18],
    ];
    b.box("matte", [0, 0, 0.035], [0.08, 0.08, 0.07], "#ecebe6");
    for (let i = 1; i < J.length - 1; i++) b.bar("matte", J[i], J[i + 1], 0.042, "#ecebe6");
    b.bar("matte", J[0], J[1], 0.05, "#ecebe6");
    for (let i = 1; i < J.length; i++) b.box("matte", J[i], [0.05, 0.05, 0.05], "#26282b", [0, 0, 30]);
    b.rod("gloss", J[4], [side * 0.185, -0.04, 0.03], 0.006, probe);
  });
}

/** ELABO-style bench like the twin's. Origin = table top centre, operator on -y. */
function elaboBench(b: Batch, p: V3, yaw: number, o: { fume?: boolean; scope?: boolean; robots?: boolean; chairs?: number; seed: number }) {
  const r = rng(o.seed);
  b.at(p, yaw, () => {
    b.box("matte", [0, 0, -0.015], [1.6, 0.8, 0.03], "#cfd0cb");
    b.box("matte", [0, -0.05, 0.002], [1.2, 0.6, 0.004], "#5f7d9a");
    for (const sx of [-1, 1]) {
      for (const sy of [-1, 1]) b.box("metal", [sx * 0.75, sy * 0.35, -0.39], [0.05, 0.05, 0.72], ALU);
      b.box("metal", [sx * 0.78, 0.36, 0.625], [0.045, 0.045, 1.25], ALU);
      b.box("metal", [sx * 0.75, 0, -0.62], [0.04, 0.66, 0.04], ALU);
    }
    b.box("matte", [0, 0.36, 0.47], [1.52, 0.1, 0.22], "#d3d4cf");
    for (const x of [-0.6, -0.48, -0.36, 0.42, 0.54, 0.66]) b.box("matte", [x, 0.308, 0.47], [0.075, 0.006, 0.075], "#24262b");
    b.box("matte", [-0.12, 0.306, 0.47], [0.09, 0.008, 0.09], "#e2c21e");
    b.rod("gloss", [-0.12, 0.31, 0.47], [-0.12, 0.285, 0.47], 0.028, "#c8251d");
    b.box("matte", [0.12, 0.306, 0.5], [0.16, 0.006, 0.05], "#31343a");
    b.box("matte", [0, 0.36, 0.61], [1.56, 0.32, 0.025], WHITE);
    b.box("metal", [0, 0.36, 1.24], [1.6, 0.045, 0.045], ALU);
    if (o.fume) {
      const fx = 0.2 + r() * 0.3;
      b.box("matte", [fx, 0.38, 0.79], [0.3, 0.26, 0.33], "#e4e4e0");
      for (const s of [-1, 1]) {
        b.rod("matte", [fx + s * 0.07, 0.36, 0.95], [fx + s * 0.07, 0.36, 1.08], 0.045, "#2a2b2e");
        b.rod("matte", [fx + s * 0.07, 0.36, 1.08], [fx + s * 0.3, 0.32, 1.0], 0.04, "#7c7f84");
        b.rod("matte", [fx + s * 0.3, 0.32, 1.0], [fx + s * 0.36, 0.3, 0.66], 0.04, "#7c7f84");
      }
    }
    if (o.scope) {
      const sx = -0.15 + r() * 0.5;
      b.box("matte", [sx, 0.2, 0.09], [0.33, 0.13, 0.17], "#d7d7d2");
      b.box("gloss", [sx - 0.05, 0.133, 0.095], [0.19, 0.004, 0.12], "#10151a");
    }
    b.box("gloss", [-0.55, 0.18, 0.05], [0.11, 0.13, 0.1], "#3f95b5");
    if (o.robots) {
      b.box("matte", [0, -0.09, 0.006], [0.2, 0.16, 0.006], "#f1f1ee");
      b.box("gloss", [0, -0.09, 0.014], [0.07, 0.055, 0.004], "#1d6b45");
      ghostArm(b, [-0.2, -0.07, 0], 1, "#d02a22");
      ghostArm(b, [0.2, -0.07, 0], -1, "#18191b");
    }
  });
  const n = o.chairs ?? 0;
  const c = Math.cos(yaw * D),
    s = Math.sin(yaw * D);
  for (let i = 0; i < n; i++) {
    const lx = (i ? 0.45 : -0.35) + (r() - 0.5) * 0.2,
      ly = -0.78 - r() * 0.25;
    labChair(b, [p[0] + c * lx - s * ly, p[1] + s * lx + c * ly, ZU], yaw + 180 + (r() - 0.5) * 70);
  }
}

/** Desk with a monitor. Origin on the floor, user on -y. */
function desk(b: Batch, p: V3, yaw: number, monitors = 1) {
  b.at(p, yaw, () => {
    b.box("matte", [0, 0, 0.73], [1.6, 0.8, 0.03], "#e6e6e2");
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) b.box("matte", [sx * 0.74, sy * 0.34, 0.36], [0.05, 0.05, 0.72], "#77797c");
    for (let i = 0; i < monitors; i++) {
      const x = monitors === 1 ? 0 : -0.32 + i * 0.64;
      b.box("gloss", [x, 0.2, 1.06], [0.56, 0.03, 0.34], "#0f1012");
      b.box("matte", [x, 0.22, 0.85], [0.05, 0.03, 0.2], BLACK);
      b.box("matte", [x, 0.2, 0.75], [0.22, 0.16, 0.012], BLACK);
      b.box("matte", [x, -0.08, 0.752], [0.42, 0.13, 0.015], "#1c1c1e");
    }
  });
}

/** Laser cutter (red / grey / black) with its exhaust pipe to the ceiling. Origin on the floor, front on -y. */
function laser(b: Batch, p: V3, yaw: number, zCeil: number) {
  b.at(p, yaw, () => {
    b.box("matte", [0, 0, 0.5], [1.35, 0.85, 0.82], "#3b3d41");
    b.box("matte", [0, -0.43, 0.6], [1.35, 0.012, 0.3], "#b3232b");
    b.box("matte", [0, 0, 0.93], [1.35, 0.85, 0.06], "#d5d6d2");
    b.box("gloss", [-0.1, -0.03, 0.965], [1.0, 0.62, 0.012], "#161b20");
    b.box("matte", [0.56, -0.2, 0.97], [0.18, 0.3, 0.02], "#2a2b2e");
    for (const sx of [-1, 1]) b.box("matte", [sx * 0.6, 0, 0.045], [0.08, 0.7, 0.09], BLACK);
    const h = zCeil - 0.5;
    b.rod("metal", [0.45, 0.5, 0.6], [0.45, 0.5, h], 0.075, "#b9bcbf");
    b.rod("metal", [0.45, 0.5, 0.6], [0.45, 0.38, 0.5], 0.075, "#b9bcbf");
    for (let z = 0.8; z < h; z += 0.35) b.rod("metal", [0.45, 0.5, z], [0.45, 0.5, z + 0.03], 0.083, "#9a9da0");
    b.box("matte", [0.45, 0.5, 1.75], [0.1, 0.2, 0.12], ORANGE);
  });
}

/** Heavy-duty shelving with a 3D-printer farm. Origin on the floor, front on -y. */
function printerRack(b: Batch, p: V3, yaw: number) {
  b.at(p, yaw, () => {
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) b.box("matte", [sx * 1.36, sy * 0.4, 1.1], [0.07, 0.06, 2.2], "#1f4fa0");
    for (const z of [0.42, 1.14, 1.86]) {
      for (const sy of [-1, 1]) b.box("matte", [0, sy * 0.4, z], [2.72, 0.05, 0.1], ORANGE);
      b.box("matte", [0, 0, z + 0.06], [2.7, 0.8, 0.025], "#cdb78d");
    }
    for (const z of [0.5, 1.22])
      for (let i = 0; i < 4; i++) {
        const x = -0.99 + i * 0.66;
        b.box("matte", [x, 0, z + 0.27], [0.52, 0.52, 0.54], "#17181a");
        b.box("gloss", [x, -0.262, z + 0.3], [0.4, 0.004, 0.36], "#23282d");
        b.box("glow", [x, -0.255, z + 0.47], [0.34, 0.004, 0.012], "#5b6166");
        b.box("matte", [x - 0.2, -0.262, z + 0.05], [0.08, 0.006, 0.05], ORANGE);
      }
    for (let i = 0; i < 3; i++) b.rod("matte", [-0.8 + i * 0.8, 0, 2.0], [-0.8 + i * 0.8, 0.07, 2.0], 0.1, ["#e9e9e4", "#f0b21a", "#1c1c1e"][i]);
  });
}

/** Low workbench with blue drawer units and a wooden top (hall). */
function hallBench(b: Batch, p: V3, yaw: number) {
  b.at(p, yaw, () => {
    b.box("matte", [0, 0, 0.83], [1.5, 1.5, 0.05], "#d6bd8c");
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) b.box("matte", [sx * 0.7, sy * 0.7, 0.4], [0.05, 0.05, 0.8], "#aeb1b4");
    for (const sx of [-1, 1]) {
      b.box("matte", [sx * 0.45, -0.45, 0.47], [0.5, 0.55, 0.62], "#c9cbcc");
      for (let k = 0; k < 3; k++) b.box("matte", [sx * 0.45, -0.73, 0.27 + k * 0.2], [0.46, 0.012, 0.17], BLUE);
    }
    b.box("matte", [0, 0, 0.12], [1.4, 1.4, 0.02], "#aeb1b4");
  });
}

/** Display on a white mobile cart. Origin on the floor, screen faces -y. */
function displayCart(b: Batch, p: V3, yaw: number) {
  b.at(p, yaw, () => {
    b.box("matte", [0, 0.05, 0.42], [0.95, 0.55, 0.8], "#eeeeea");
    b.box("matte", [0, 0.05, 0.02], [1.15, 0.7, 0.04], "#dededa");
    b.box("matte", [0, 0.12, 1.05], [0.3, 0.1, 0.5], "#eeeeea");
    b.box("gloss", [0, 0.05, 1.62], [1.7, 0.06, 0.98], "#0c0c0d");
  });
}

function pendant(b: Batch, x: number, y: number, zShade: number) {
  b.rod("matte", [x, y, zShade + 0.2], [x, y, ZC], 0.006, BLACK);
  b.rod("matte", [x, y, zShade + 0.12], [x, y, zShade + 0.3], 0.07, "#2c2d30");
  b.cone("gloss", [x, y, zShade], 0.2, 0.24, "#c5d0d4");
  b.box("glow", [x, y, zShade - 0.07], [0.12, 0.12, 0.05], "#fff3d6");
}

// ---------------------------------------------------------------------------------------------- shell parts
/** Window wall along x (facing = +1: room is on the +y side). Columns, spandrel band, mullions. */
function facadeX(b: Batch, x0: number, x1: number, y: number, bandOnly?: [number, number]) {
  const H = ZC - ZG;
  for (let x = x0; x <= x1 + 0.01; x += 2.75) b.box("matte", [x, y, ZG + H / 2], [0.36, 0.36, H], CONCRETE);
  b.box("matte", [(x0 + x1) / 2, y, ZU - 0.25], [x1 - x0, 0.32, 0.75], CONCRETE);
  b.box("matte", [(x0 + x1) / 2, y, ZC - 0.2], [x1 - x0, 0.32, 0.4], CONCRETE);
  b.box("matte", [(x0 + x1) / 2, y, ZG + 0.12], [x1 - x0, 0.3, 0.24], CONCRETE_D);
  if (bandOnly) b.box("matte", [(bandOnly[0] + bandOnly[1]) / 2, y, ZG + 0.75], [bandOnly[1] - bandOnly[0], 0.3, 1.5], CONCRETE);
  for (let x = x0 + 1.375; x < x1; x += 2.75) {
    b.box("metal", [x, y, (ZG + ZU - 0.6) / 2], [0.05, 0.08, ZU - 0.6 - ZG], "#d9dadb");
    b.box("metal", [x, y, (ZU + 0.1 + ZC - 0.4) / 2], [0.05, 0.08, ZC - 0.5 - ZU], "#d9dadb");
  }
  for (const z of [ZG + 2.3, ZU + 0.95]) b.box("metal", [(x0 + x1) / 2, y, z], [x1 - x0, 0.07, 0.05], "#d9dadb");
}
function facadeY(b: Batch, y0: number, y1: number, x: number) {
  const H = ZC - ZG;
  for (let y = y0; y <= y1 + 0.01; y += 2.8375) b.box("matte", [x, y, ZG + H / 2], [0.36, 0.36, H], CONCRETE);
  b.box("matte", [x, (y0 + y1) / 2, ZU - 0.25], [0.32, y1 - y0, 0.75], CONCRETE);
  b.box("matte", [x, (y0 + y1) / 2, ZC - 0.2], [0.32, y1 - y0, 0.4], CONCRETE);
  for (let y = y0 + 1.42; y < y1; y += 2.8375) {
    b.box("metal", [x, y, (ZG + ZU - 0.6) / 2], [0.08, 0.05, ZU - 0.6 - ZG], "#d9dadb");
    b.box("metal", [x, y, (ZU + 0.1 + ZC - 0.4) / 2], [0.08, 0.05, ZC - 0.5 - ZU], "#d9dadb");
  }
  for (const z of [ZG + 2.3, ZU + 0.95]) b.box("metal", [x, (y0 + y1) / 2, z], [0.07, y1 - y0, 0.05], "#d9dadb");
}

function railingX(b: Batch, x0: number, x1: number, y: number) {
  for (let x = x0; x <= x1 + 0.01; x += (x1 - x0) / Math.round((x1 - x0) / 1.4)) b.box("metal", [x, y, ZU + 0.55], [0.04, 0.04, 1.1], "#c3c6c8");
  b.rod("metal", [x0, y, ZU + 1.1], [x1, y, ZU + 1.1], 0.024, "#c3c6c8");
  b.rod("metal", [x0, y, ZU + 0.08], [x1, y, ZU + 0.08], 0.012, "#c3c6c8");
}
function railingY(b: Batch, y0: number, y1: number, x: number) {
  for (let y = y0; y <= y1 + 0.01; y += (y1 - y0) / Math.round((y1 - y0) / 1.4)) b.box("metal", [x, y, ZU + 0.55], [0.04, 0.04, 1.1], "#c3c6c8");
  b.rod("metal", [x, y0, ZU + 1.1], [x, y1, ZU + 1.1], 0.024, "#c3c6c8");
  b.rod("metal", [x, y0, ZU + 0.08], [x, y1, ZU + 0.08], 0.012, "#c3c6c8");
}

// ---------------------------------------------------------------------------------------------- positions shared with Venue.tsx
export const BRICK_WINDOWS = [-9.9, -6.6, -3.3, 0, 3.3, 6.6, 9.9, 13.2]; // window centres on the brick wall (x)
export const WIN = { w: 2.7, z0: ZU + 1.08, z1: ZU + 2.45 };
export const DISPLAYS: { p: V3; variant: "title" | "track" }[] = [
  { p: [8.2, -9.95, ZG], variant: "title" },
  { p: [12.4, -9.95, ZG], variant: "track" },
];
export const BANNER: V3 = [10.35, -10.0, ZG];
export const TIERS = [
  { y0: -6.6, y1: -4.3, h: 0.36 },
  { y0: -4.3, y1: Y_ERN, h: 0.72 },
];
export const TIER_X: [number, number] = [6.2, 15.8];
export const ER_OPEN_Y = -6.6; // event room opens to the hall for y < this

export function buildVenue(): Batch {
  const b = new Batch();
  const r = rng(42);

  // ============================== maker space (upper floor) ==============================
  // bench row by the brick wall (the twin's own bench stands at x = 0) + a second row across the aisle
  const rowA = [-8.8, -6.6, -4.4, -2.2, 2.2, 4.4, 6.6];
  rowA.forEach((x, i) =>
    elaboBench(b, [x, 0, 0], 0, { fume: i % 2 === 0, scope: true, robots: Math.abs(x) < 5, chairs: Math.abs(x) < 2.5 ? 1 : 2, seed: 10 + i }),
  );
  [-7.7, -5.5, -3.3, 3.3, 5.5].forEach((x, i) =>
    elaboBench(b, [x, -3.4, 0], 180, { fume: i % 2 === 1, scope: i !== 2, robots: Math.abs(x) < 4, chairs: 2, seed: 30 + i }),
  );

  // brick wall: dark-framed windows, radiators
  for (const x of BRICK_WINDOWS) {
    const { w, z0, z1 } = WIN;
    const y = Y_BRICK - 0.03;
    b.box("matte", [x, y, z0], [w + 0.14, 0.09, 0.07], "#2a2c30");
    b.box("matte", [x, y, z1], [w + 0.14, 0.09, 0.07], "#2a2c30");
    for (const sx of [-1, 1]) b.box("matte", [x + (sx * w) / 2, y, (z0 + z1) / 2], [0.07, 0.09, z1 - z0], "#2a2c30");
    b.box("matte", [x - w * 0.22, y, (z0 + z1) / 2], [0.05, 0.07, z1 - z0], "#2a2c30");
    b.box("matte", [x + w * 0.22, y, (z0 + z1) / 2], [0.05, 0.07, z1 - z0], "#2a2c30");
    if (Math.abs(x) > 1) {
      b.box("metal", [x, Y_BRICK - 0.07, ZU + 0.28], [2.2, 0.08, 0.16], "#b4b6b8");
      for (let k = -1.05; k <= 1.06; k += 0.07) b.box("metal", [x + k, Y_BRICK - 0.07, ZU + 0.28], [0.012, 0.11, 0.2], "#a4a6a8");
    }
  }
  b.box("matte", [(X_W + X_E) / 2, Y_BRICK - 0.012, ZU + 0.045], [X_E - X_W, 0.02, 0.09], "#d8d5cd");
  // fire extinguisher by the wall
  b.rod("gloss", [1.75, Y_BRICK - 0.1, ZU + 0.45], [1.75, Y_BRICK - 0.1, ZU + 0.95], 0.07, "#c7231c");
  b.rod("matte", [1.75, Y_BRICK - 0.1, ZU + 0.95], [1.75, Y_BRICK - 0.1, ZU + 1.03], 0.03, BLACK);

  // ceiling: concrete beams + linear LED lights
  for (let x = X_W + 0.7; x < X_E; x += 1.375) b.box("matte", [x, (Y_S + Y_BRICK) / 2, ZC - 0.19], [0.22, Y_BRICK - Y_S, 0.38], CONCRETE_D);
  for (const y of [-0.95, -3.1, -5.3, -7.7, -9.5])
    for (let x = X_W + 1.39; x < X_E - 0.5; x += 2.75) {
      b.box("glow", [x, y, ZC - 0.44], [1.15, 0.05, 0.03], "#fffaf0");
      b.box("matte", [x, y, ZC - 0.415], [1.2, 0.07, 0.03], "#d9d9d6");
    }

  // overhead: spiral duct + cable tray along the bench row, as in the photos
  const dy = 0.25,
    dz = 2.02;
  b.rod("metal", [X_W + 0.2, dy, dz], [X_E - 0.2, dy, dz], 0.2, "#b3b6b9");
  for (let x = X_W + 0.5; x < X_E - 0.3; x += 0.55) b.rod("metal", [x, dy, dz], [x + 0.03, dy, dz], 0.208, "#9c9fa2");
  for (let x = X_W + 2; x < X_E; x += 4.125) b.rod("metal", [x, dy, dz + 0.2], [x, dy, ZC], 0.012, STEEL);
  const ty = -0.42,
    tz = 2.2;
  for (const s of [-1, 1]) b.box("metal", [(X_W + X_E) / 2, ty + s * 0.16, tz], [X_E - X_W - 0.4, 0.012, 0.07], "#aeb1b4");
  for (let x = X_W + 0.4; x < X_E - 0.3; x += 0.33) b.box("metal", [x, ty, tz - 0.03], [0.02, 0.32, 0.012], "#aeb1b4");
  b.box("matte", [(X_W + X_E) / 2, ty - 0.05, tz], [X_E - X_W - 0.6, 0.05, 0.03], "#e2762a");
  b.box("matte", [(X_W + X_E) / 2, ty + 0.06, tz], [X_E - X_W - 0.6, 0.07, 0.025], "#2b2c2f");

  // aluminium columns with sockets / E-stop
  for (const x of [-6.9, -1.4, 4.1, 9.6, 15.1]) {
    b.box("metal", [x, -4.9, (ZU + ZC) / 2], [0.14, 0.14, ZC - ZU], ALU);
    b.box("matte", [x, -4.975, ZU + 1.25], [0.09, 0.01, 0.3], "#e9e9e6");
    b.box("matte", [x, -4.98, ZU + 1.55], [0.07, 0.02, 0.07], "#e2c21e");
    b.rod("gloss", [x, -4.985, ZU + 1.55], [x, -5.0, ZU + 1.55], 0.022, "#c8251d");
  }

  // laser cutters + desks along the mezzanine edge (gap around x = 0..2 for the camera flight)
  laser(b, [-8.3, -5.75, ZU], 180, ZC - ZU);
  desk(b, [-6.4, -5.7, ZU], 180, 2);
  laser(b, [-3.9, -5.75, ZU], 180, ZC - ZU);
  labChair(b, [-6.4, -4.9, ZU], 20);
  desk(b, [3.6, -5.7, ZU], 180, 1);
  labChair(b, [3.5, -4.9, ZU], -15);
  // over the event room: window-side work places
  laser(b, [7.4, -9.5, ZU], 180, ZC - ZU);
  desk(b, [9.6, -9.5, ZU], 180, 2);
  desk(b, [11.5, -9.5, ZU], 180, 1);
  laser(b, [14.2, -9.5, ZU], 180, ZC - ZU);
  labChair(b, [9.7, -8.7, ZU], 10);
  labChair(b, [11.4, -8.6, ZU], -30);
  desk(b, [8.2, -5.6, ZU], 0, 2);
  desk(b, [8.2, -4.75, ZU], 180, 2);
  desk(b, [12.2, -5.6, ZU], 0, 1);
  desk(b, [12.2, -4.75, ZU], 180, 2);
  labChair(b, [8.1, -6.4, ZU], 170);
  labChair(b, [12.3, -3.95, ZU], 5);
  // printer farm on heavy-duty shelving by the wall
  printerRack(b, [10.6, 0.3, ZU], 0);
  printerRack(b, [13.6, 0.3, ZU], 0);

  // mezzanine: slab edge, railing
  b.box("matte", [(X_W + X_ER) / 2, Y_EDGE + 0.12, ZU - 0.19], [X_ER - X_W, 0.24, 0.38], "#b5b6b4");
  b.box("matte", [X_ER - 0.12, (Y_S + Y_EDGE) / 2, ZU - 0.19], [0.24, Y_EDGE - Y_S, 0.38], "#b5b6b4");
  railingX(b, X_W + 0.2, X_ER - 0.05, Y_EDGE + 0.06);
  railingY(b, Y_S + 0.25, Y_EDGE + 0.06, X_ER - 0.06);

  // ============================== facades ==============================
  facadeX(b, X_W, X_E, Y_S, [X_W, X_W + 2.6]);
  facadeY(b, Y_S, Y_BRICK, X_E);

  // ============================== hall / Luftraum (ground floor, double height) ==============================
  // glass partition below the mezzanine
  for (let x = X_W + 1.375; x < X_ER; x += 1.375) b.box("metal", [x, Y_EDGE - 0.02, (ZG + ZU - 0.38) / 2], [0.05, 0.06, ZU - 0.38 - ZG], "#c9cbcd");
  b.box("metal", [(X_W + X_ER) / 2, Y_EDGE - 0.02, ZG + 2.25], [X_ER - X_W, 0.06, 0.05], "#c9cbcd");
  b.box("matte", [(X_W + X_ER) / 2, Y_EDGE - 0.02, ZG + 0.06], [X_ER - X_W, 0.08, 0.12], "#8d9093");
  hallBench(b, [-8.4, -8.3, ZG], 90);
  hallBench(b, [-6.2, -8.3, ZG], 90);
  hallBench(b, [-3.2, -9.2, ZG], 0);
  b.box("matte", [-9.6, -7.4, ZG + 0.9], [1.6, 1.1, 1.8], "#e6e6e2"); // machines
  b.box("gloss", [-9.6, -7.96, ZG + 1.15], [1.1, 0.01, 0.7], "#1b232b");
  b.box("matte", [-1.2, -7.3, ZG + 0.8], [1.3, 1.0, 1.6], "#dcdcd8");
  b.box("matte", [-1.2, -7.81, ZG + 0.5], [1.3, 0.01, 0.5], "#27407a");
  for (const x of [-9.6, -6.85, -4.1, -1.35, 1.4, 4.15]) {
    b.box("metal", [x - 1.375, Y_S + 0.22, ZG + 0.55], [1.5, 0.08, 0.5], "#b4b6b8"); // radiators under the windows
  }
  for (const x of [-9, -6, -3, 0, 3]) pendant(b, x, -9.75, ZU + 0.75);
  // overhead crane
  for (const y of [Y_S + 0.5, Y_EDGE - 0.35]) b.box("metal", [(X_W + X_ER) / 2, y, ZC - 0.75], [X_ER - X_W - 0.4, 0.18, 0.3], "#77797c");
  b.box("matte", [-5, (Y_S + Y_EDGE) / 2, ZC - 0.55], [0.32, Y_EDGE - Y_S - 0.5, 0.38], "#2b6fb8");
  b.box("matte", [-5, -8.7, ZC - 0.95], [0.5, 0.6, 0.42], "#2b6fb8");
  b.box("matte", [-5, -8.7, ZC - 1.0], [0.52, 0.2, 0.12], "#e8c21e");
  for (const dx of [-0.08, 0.08]) b.rod("metal", [-5 + dx, -8.7, ZC - 1.2], [-5 + dx, -8.7, ZG + 1.5], 0.012, "#aaadb0");
  b.box("matte", [-5, -8.7, ZG + 1.4], [0.12, 0.08, 0.22], "#e8c21e");
  // wire-frame art on the concrete end wall
  const art: [number, number, number, number][] = [
    [-9.8, 0.3, -9.8, 2.1], [-9.8, 2.1, -8.6, 2.1], [-8.6, 2.1, -8.6, 1.2], [-8.6, 1.2, -9.3, 1.2], [-9.3, 1.2, -9.3, 0.6], [-9.3, 0.6, -7.9, 0.6],
    [-7.9, 0.6, -7.9, 1.9], [-7.9, 1.9, -7.2, 1.9], [-7.2, 1.9, -7.2, 0.3], [-8.6, 0.3, -8.6, 0.6], [-9.8, 0.3, -8.6, 0.3], [-8.25, 1.55, -7.9, 1.55],
  ];
  for (const [y0, z0, y1, z1] of art) b.bar("matte", [X_W + 0.04, y0, z0], [X_W + 0.04, y1, z1], 0.035, "#17181a");

  // ============================== event room (ground floor) ==============================
  for (const t of TIERS) {
    b.box("matte", [(TIER_X[0] + TIER_X[1]) / 2, (t.y0 + t.y1) / 2, ZG + t.h / 2 - 0.012], [TIER_X[1] - TIER_X[0], t.y1 - t.y0, t.h - 0.02], OAK);
    b.box("matte", [11, t.y0 - 0.16, ZG + t.h - 0.27], [1.4, 0.32, 0.18], OAK); // intermediate step
    b.box("matte", [(TIER_X[0] + TIER_X[1]) / 2, t.y0 - 0.004, ZG + t.h - 0.03], [TIER_X[1] - TIER_X[0], 0.01, 0.03], "#3a3a3a");
  }
  const chairCols = ["#aac6d0", "#7f858a", "#ecebe6", "#aac6d0", "#c9d6da"];
  const rows: [number, number][] = [
    [-7.15, 0],
    [-6.0, 0.36],
    [-5.0, 0.36],
    [-3.75, 0.72],
    [-2.85, 0.72],
  ];
  for (const [y, h] of rows)
    for (let x = 6.75; x <= 15.3; x += 0.62) {
      if (Math.abs(x - 11) < 0.55) continue;
      if (h === 0 && x < 10.3) continue; // front row makes room for the hackathon rig (anchor "eventroom")
      shellChair(b, [x, y + (r() - 0.5) * 0.06, ZG + h], (r() - 0.5) * 10, chairCols[Math.floor(r() * chairCols.length)]);
    }
  for (const d of DISPLAYS) displayCart(b, d.p, 180);
  // lectern
  b.box("matte", [14.7, -9.0, ZG + 0.52], [0.62, 0.5, 1.04], "#f0f0ec");
  b.box("matte", [14.7, -8.98, ZG + 1.07], [0.7, 0.56, 0.05], "#f6f6f2", [8, 0, 0]);
  b.box("gloss", [14.6, -8.95, ZG + 1.16], [0.26, 0.02, 0.17], "#15171a", [-25, 0, 0]);
  // roll-up banner foot
  b.box("metal", [BANNER[0], BANNER[1], ZG + 0.03], [0.9, 0.18, 0.05], "#9b9da0");
  // ceiling beams + LED lines
  for (let x = X_ER + 0.75; x < X_E; x += 1.5) b.box("matte", [x, (Y_S + Y_ERN) / 2, ZCE - 0.16], [0.22, Y_ERN - Y_S, 0.32], CONCRETE_D);
  for (const y of [-3.2, -5.2, -7.2, -9.2])
    for (let x = X_ER + 1.5; x < X_E - 0.5; x += 1.5) b.box("glow", [x, y, ZCE - 0.03], [1.05, 0.05, 0.025], "#fffaf0");
  // header above the opening to the hall + wall end
  b.box("matte", [X_ER, (Y_S + ER_OPEN_Y) / 2, ZCE - 0.25], [0.3, ER_OPEN_Y - Y_S, 0.5], CONCRETE);
  b.box("matte", [X_ER, ER_OPEN_Y + 0.15, (ZG + ZCE) / 2], [0.32, 0.3, ZCE - ZG], CONCRETE);
  // north wall: panel seams + doors
  for (let x = X_ER + 1.2; x < X_E; x += 1.2) b.box("matte", [x, Y_ERN - 0.006, (ZG + ZCE) / 2], [0.012, 0.01, ZCE - ZG], "#bdbcb7");
  for (const x of [6.0, 16.2]) b.box("matte", [x, Y_ERN - 0.012, ZG + 1.1], [1.0, 0.02, 2.2], "#55585c");
  b.box("glow", [16.2, Y_ERN - 0.03, ZG + 2.35], [0.3, 0.02, 0.14], "#2fd06a");
  // radiators at the glass
  for (let x = X_ER + 0.5; x < X_E - 2.5; x += 2.75) b.box("metal", [x + 1.375, Y_S + 0.22, ZG + 0.2], [1.8, 0.1, 0.16], "#3a3c3f");
  return b;
}
