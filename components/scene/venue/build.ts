"use client";
// The building as cheap instanced geometry (V frame, see anchor.ts). Textured floors / walls / glass live in Venue.tsx.
// Modelled after the photos of the KIT maker space: event room with tiered seating, double-height hall with mezzanine,
// maker space with the electronics benches by the brick wall. Scale is compressed.
import { rng } from "@/lib/three-utils";
import { ANCHORS, EVENT_STAGE_Z, VESTIBULE_X, VESTIBULE_Y, X_E, X_ER, X_W, Y_BRICK, Y_EDGE, Y_ERN, Y_S, ZC, ZG, ZU, type V3 } from "./anchor";
import { Batch } from "./batch";

const ALU = "#b8bbbe";
const STEEL = "#5a5e63";
const WHITE = "#e8e7e2";
const BLACK = "#1b1c1e";
const BLUE = "#2456b8";
const ORANGE = "#e8641e";
const CONCRETE = "#a19f9a";
const CONCRETE_D = "#8b8984";
const OAK = "#c7a576";
const D = Math.PI / 180;

// ---------------------------------------------------------------------------------------------- furniture
/** Black/blue lab chair. Origin on the floor, backrest at +y. */
function labChair(b: Batch, p: V3, yaw: number) {
  b.at(p, yaw, () => {
    b.contact([0, 0, 0], 0.86, 0.88);
    for (let k = 0; k < 5; k++) {
      const x = Math.cos(k * 72 * D) * 0.3;
      const y = Math.sin(k * 72 * D) * 0.3;
      b.bar("matte", [0, 0, 0.085], [x, y, 0.06], 0.031, BLACK);
      b.rod("matte", [x - 0.017, y, 0.029], [x + 0.017, y, 0.029], 0.028, BLACK);
    }
    b.rod("metal", [0, 0, 0.05], [0, 0, 0.42], 0.025, "#8a8d90");
    b.box("matte", [0, 0, 0.46], [0.46, 0.44, 0.08], "#393b40");
    b.box("matte", [0, 0.21, 0.78], [0.38, 0.07, 0.44], BLACK, [-8, 0, 0]);
    b.box("gloss", [-0.215, 0.2, 0.6], [0.035, 0.1, 0.13], BLUE);
    b.box("gloss", [0.215, 0.2, 0.6], [0.035, 0.1, 0.13], BLUE);
  });
}

/** Shell chair on a black sled frame (event room). Origin on the floor, faces -y. */
function shellChair(b: Batch, p: V3, yaw: number, c: string) {
  b.at(p, yaw, () => {
    b.contact([0, 0, 0], 0.66, 0.64);
    for (const s of [-1, 1]) {
      b.rod("matte", [s * 0.233, -0.23, 0.01], [s * 0.233, 0.21, 0.01], 0.008, BLACK);
      b.rod("matte", [s * 0.233, -0.23, 0.01], [s * 0.183, -0.15, 0.44], 0.008, BLACK);
      b.rod("matte", [s * 0.233, 0.21, 0.01], [s * 0.178, 0.125, 0.45], 0.008, BLACK);
    }
    b.rod("matte", [-0.233, -0.23, 0.01], [0.233, -0.23, 0.01], 0.008, BLACK);
    b.seat(c);
  });
}

/** ELABO-style bench like the twin's. Origin = table top centre, operator on -y. */
function elaboBench(b: Batch, p: V3, yaw: number, o: { fume?: boolean; chairs: number; seed: number }) {
  const r = rng(o.seed);
  b.at(p, yaw, () => {
    b.contact([0, 0, ZU], 1.96, 1.26);
    b.box("matte", [0, 0, -0.015], [1.6, 0.8, 0.03], "#e1e3e3");
    b.box("matte", [0, -0.399, -0.018], [1.6, 0.008, 0.024], BLACK);
    b.box("matte", [0.12, -0.015, 0.002], [1.02, 0.60, 0.004], "#868d91");
    for (const sx of [-1, 1]) {
      for (const sy of [-1, 1]) b.box("metal", [sx * 0.75, sy * 0.35, -0.39], [0.05, 0.05, 0.72], ALU);
      b.box("metal", [sx * 0.78, 0.36, 0.625], [0.045, 0.045, 1.25], ALU);
      b.box("metal", [sx * 0.75, 0, -0.62], [0.04, 0.66, 0.04], ALU);
    }
    b.box("matte", [0, 0.36, 0.47], [1.52, 0.1, 0.22], "#d3d4cf");
    for (const x of [-0.64, -0.54, -0.44, 0.44, 0.54, 0.64]) {
      b.rod("metal", [x, 0.31, 0.47], [x, 0.298, 0.47], 0.027, ALU);
      b.rod("matte", [x, 0.298, 0.47], [x, 0.295, 0.47], 0.021, BLACK);
    }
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
    const sx = -0.22 + r() * 0.3;
    b.box("matte", [sx, 0.2, 0.09], [0.35, 0.16, 0.17], "#d7d7d2");
    b.box("gloss", [sx - 0.05, 0.118, 0.095], [0.206, 0.005, 0.122], "#10151a");
    for (const z of [0.055, 0.087, 0.119, 0.147]) {
      for (const x of [sx + 0.088, sx + 0.13]) b.rod("matte", [x, 0.120, z], [x, 0.111, z], 0.010, "#666b70");
    }
    b.box("matte", [-0.55, 0.12, 0.049], [0.14, 0.135, 0.09], "#232b2e");
    b.box("matte", [-0.619, 0.12, 0.053], [0.008, 0.123, 0.076], "#60adc5");
    b.box("matte", [0.48, -0.15, 0.013], [0.28, 0.20, 0.018], "#b9babc");
    b.box("gloss", [0.48, -0.022, 0.092], [0.28, 0.013, 0.168], "#202629", [-15, 0, 0]);
    b.rod("matte", [0.12, -0.09, 0.011], [0.24, -0.15, 0.011], 0.007, "#b64330");
  });
  const c = Math.cos(yaw * D),
    s = Math.sin(yaw * D);
  for (let i = 0; i < o.chairs; i++) {
    const lx = (i ? 0.45 : -0.35) + (r() - 0.5) * 0.2,
      ly = -0.78 - r() * 0.25;
    labChair(b, [p[0] + c * lx - s * ly, p[1] + s * lx + c * ly, ZU], yaw + 180 + (r() - 0.5) * 70);
  }
}

/** Desk with a monitor. Origin on the floor, user on -y. */
function desk(b: Batch, p: V3, yaw: number, monitors = 1) {
  b.at(p, yaw, () => {
    b.contact([0, 0, 0], 1.88, 1.16);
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

/** First-floor team room, built from the bench-side and wide reference photos. */
function teamRoom(b: Batch) {
  const [x, y] = ANCHORS.teamroom.at;
  b.at([x, y, ZU], 0, () => {
    // Panelled partition with a glazed band above it.
    for (const px of [-1.4, -0.37, 0.66, 1.69]) {
      b.box("matte", [px, 1.02, 1.12], [1.01, 0.12, 2.24], "#d4d0c6");
      b.box("gloss", [px, 1.02, 2.43], [0.98, 0.065, 0.35], "#617984");
      b.box("metal", [px, 0.95, 1.7], [1.02, 0.03, 0.02], ALU);
    }
    b.box("metal", [1.94, 0.945, 1.07], [0.035, 0.035, 0.15], STEEL);

    // The whiteboard and black display stand behind the robot table.
    b.box("metal", [-1.23, 0.68, 1.22], [0.91, 0.065, 1.51], ALU);
    b.box("matte", [-1.23, 0.641, 1.22], [0.86, 0.018, 1.46], "#f2f3ee");
    b.box("matte", [-1.23, 0.601, 0.52], [0.78, 0.09, 0.025], "#f2f3ee");
    for (const px of [-1.54, -0.92]) {
      b.box("metal", [px, 0.68, 0.28], [0.035, 0.035, 0.55], ALU);
      b.box("metal", [px, 0.67, 0.055], [0.045, 0.36, 0.04], ALU);
    }
    b.box("matte", [0.18, 0.84, 0.89], [1.36, 0.18, 1.73], "#dedfdb");
    b.box("matte", [0.18, 0.71, 1.47], [1.60, 0.08, 0.93], "#222429");
    b.box("gloss", [0.18, 0.665, 1.47], [1.54, 0.014, 0.865], "#101114");
    b.box("matte", [0.18, 0.742, 0.87], [0.42, 0.02, 0.10], BLACK);

    // Gathered grey curtains, rail and a second white work surface.
    b.rod("metal", [-1.98, -1.75, 2.5], [-1.98, 0.8, 2.5], 0.017, ALU);
    for (let i = 0; i < 13; i++) {
      b.box("matte", [-1.98 + (i % 2) * 0.03, 0.69 - i * 0.065, 1.27], [0.125, 0.085, 2.44], i % 2 ? "#92918d" : "#aaa8a2");
    }
    b.rod("metal", [-2.0, -2.02, 1.03], [-2.0, -0.10, 1.03], 0.024, ALU);
    desk(b, [1.27, -0.61, 0], 90, 0);
    labChair(b, [1.46, -1.62, 0], 165);
    labChair(b, [-1.03, -0.72, 0], 100);
  });
}

/** Laser cutter (red / grey / black) with its exhaust pipe to the ceiling. Origin on the floor, front on -y. */
function laser(b: Batch, p: V3, yaw: number, zCeil: number) {
  b.at(p, yaw, () => {
    b.contact([0, 0, 0], 1.82, 1.49);
    b.box("matte", [0, 0.02, 0.56], [1.34, 1.02, 0.99], "#303337");
    b.box("matte", [0, -0.512, 0.54], [1.17, 0.03, 0.46], "#a22731");
    b.box("gloss", [0, -0.51, 0.855], [1.18, 0.025, 0.168], "#18252c");
    b.box("gloss", [0, -0.042, 0.98], [1.20, 0.95, 0.039], "#192731", [7, 0, 0]);
    b.box("matte", [0, -0.29, 0.987], [0.22, 0.05, 0.037], BLACK);
    for (const sx of [-1, 1]) {
      b.box("matte", [sx * 0.64, -0.51, 0.55], [0.115, 0.06, 0.99], "#e0ddd4");
      b.box("matte", [sx * 0.64, 0, 1.065], [0.115, 1.05, 0.035], "#e0ddd4");
      for (const y of [-0.45, 0.39]) b.rod("matte", [sx * 0.63 - 0.021, y, 0.055], [sx * 0.63 + 0.021, y, 0.055], 0.052, BLACK);
    }
    b.box("matte", [0.6, -0.262, 1.085], [0.13, 0.31, 0.016], STEEL);
    b.box("matte", [0.635, -0.545, 0.81], [0.054, 0.002, 0.055], "#d6ac32");
    b.rod("gloss", [0.6, -0.16, 1.092], [0.6, -0.16, 1.111], 0.016, "#bc211d");
    b.rod("metal", [0.45, 0.57, 0.81], [0.45, 0.57, zCeil - 0.35], 0.081, ALU);
    b.rod("metal", [0.45, 0.57, 0.81], [0.45, 0.42, 0.70], 0.081, ALU);
    for (let z = 1.0; z < zCeil - 0.45; z += 0.21) b.rod("metal", [0.45, 0.57, z], [0.45, 0.57, z + 0.013], 0.084, "#a2a3a5");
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

/** Hall workbench (oak top, blue door left, open shelf, blue drawers right). Origin on the floor, front on -y. */
function hallBench(b: Batch, p: V3, yaw: number) {
  const G = "#c4c7c9";
  b.at(p, yaw, () => {
    b.contact([0, 0, 0], 1.75, 1.05);
    b.box("matte", [0, 0, 0.845], [1.5, 0.8, 0.035], "#dcc49a");
    b.box("matte", [0, 0, 0.82], [1.5, 0.8, 0.012], "#c9ad7c");
    for (const sx of [-1, 1]) {
      for (const sy of [-1, 1]) b.box("metal", [sx * 0.72, sy * 0.37, 0.41], [0.04, 0.04, 0.81], G);
      b.box("matte", [sx * 0.72, 0, 0.47], [0.012, 0.7, 0.58], "#b5b8ba"); // perforated side panel
      b.box("metal", [sx * 0.72, 0, 0.06], [0.04, 0.72, 0.04], G);
    }
    // left: cabinet with a blue door
    b.box("matte", [-0.45, 0.02, 0.47], [0.5, 0.7, 0.62], G);
    b.box("matte", [-0.45, -0.336, 0.47], [0.47, 0.012, 0.58], "#1f3f99");
    b.box("metal", [-0.45, -0.346, 0.69], [0.2, 0.012, 0.02], ALU);
    // middle: open shelf
    for (const z of [0.17, 0.47]) b.box("matte", [0, 0.02, z], [0.4, 0.68, 0.02], "#e6e6e3");
    b.box("matte", [0, 0.35, 0.47], [0.4, 0.01, 0.62], "#d8d9d7");
    // right: three blue drawers
    b.box("matte", [0.45, 0.02, 0.47], [0.5, 0.7, 0.62], G);
    for (const [i, h] of [0.2, 0.18, 0.18].entries()) {
      const z = 0.27 + i * 0.2;
      b.box("matte", [0.45, -0.336, z], [0.47, 0.012, h], "#1f3f99");
      b.box("metal", [0.45, -0.346, z + 0.05], [0.24, 0.012, 0.018], ALU);
    }
  });
}

/** White PCB line machine (pick and place) with dark tinted doors. Origin on the floor, front on -y. */
function pickPlace(b: Batch, p: V3, yaw: number) {
  b.at(p, yaw, () => {
    b.contact([0, 0, 0], 1.3, 1.15);
    b.box("matte", [0, 0, 0.47], [1.1, 0.95, 0.82], WHITE);
    b.box("matte", [0, -0.478, 0.45], [0.92, 0.01, 0.55], "#c8cacb");
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) {
      b.box("metal", [sx * 0.53, sy * 0.45, 1.18], [0.05, 0.05, 0.6], ALU);
      b.rod("matte", [sx * 0.45, sy * 0.38, 0.0], [sx * 0.45, sy * 0.38, 0.06], 0.03, BLACK);
    }
    b.box("gloss", [0, -0.46, 1.18], [1.02, 0.012, 0.56], "#1c2125");
    for (const sx of [-1, 1]) b.box("gloss", [sx * 0.535, 0, 1.18], [0.012, 0.86, 0.56], "#1c2125");
    b.box("matte", [0, 0, 1.52], [1.12, 0.97, 0.08], WHITE);
    b.box("matte", [0, 0.05, 1.565], [0.5, 0.5, 0.01], "#d6d6d2");
    b.box("matte", [0, 0, 0.93], [1.0, 0.25, 0.04], "#2f7a4b"); // conveyor
    b.box("matte", [0.3, 0, 1.1], [0.25, 0.25, 0.3], "#3b3f44"); // placement head
  });
}

/** Tall enclosed white machine with a viewing window. Origin on the floor, front on -y. */
function enclosedMachine(b: Batch, p: V3, yaw: number) {
  b.at(p, yaw, () => {
    b.contact([0, 0, 0], 1.25, 1.35);
    b.box("matte", [0, 0, 0.9], [1.0, 1.1, 1.72], WHITE);
    b.box("matte", [0, -0.556, 1.62], [1.0, 0.012, 0.1], "#1e3f8f");
    b.box("gloss", [-0.12, -0.556, 1.12], [0.48, 0.012, 0.52], "#1c2328");
    b.box("matte", [-0.12, -0.556, 0.48], [0.62, 0.012, 0.5], "#dcdcd8");
    b.box("metal", [0.25, -0.566, 0.9], [0.02, 0.02, 0.4], ALU);
    b.box("matte", [0.62, -0.25, 1.25], [0.08, 0.32, 0.4], "#d4d4d0"); // side control panel
    b.box("gloss", [0.62, -0.42, 1.27], [0.07, 0.005, 0.28], "#14181b");
  });
}

/** Press brake (white C-frames, blue band on the upper beam). Origin on the floor, front on -y. */
function pressBrake(b: Batch, p: V3, yaw: number) {
  b.at(p, yaw, () => {
    b.contact([0, 0, 0], 1.8, 1.2);
    for (const sx of [-1, 1]) {
      b.box("matte", [sx * 0.68, 0.05, 1.0], [0.16, 0.85, 2.0], WHITE);
      b.box("matte", [sx * 0.68, -0.38, 1.05], [0.17, 0.02, 0.5], "#cfd2d4");
    }
    b.box("matte", [0, 0.05, 1.72], [1.2, 0.7, 0.55], WHITE);
    b.box("matte", [0, -0.31, 1.86], [1.52, 0.02, 0.16], "#1e3f8f");
    b.box("matte", [0, -0.1, 1.18], [1.2, 0.18, 0.5], "#8e9194"); // ram
    b.box("matte", [0, -0.1, 0.9], [1.1, 0.05, 0.06], "#2b2d30"); // punch
    b.box("matte", [0, -0.1, 0.42], [1.2, 0.3, 0.84], "#b7babc"); // bed
    b.box("matte", [0, -0.1, 0.86], [1.1, 0.08, 0.04], "#2b2d30"); // die
    b.box("matte", [0.85, -0.5, 1.3], [0.1, 0.35, 0.3], "#d4d4d0"); // pendant control
    b.box("gloss", [0.85, -0.68, 1.32], [0.09, 0.005, 0.22], "#14181b");
    b.box("matte", [-0.25, -0.62, 0.06], [0.3, 0.25, 0.12], "#e8c21e"); // foot pedal
  });
}

/** Chain hoist: chain loops from z1 down to the hook block at zHook (plus the slack loop to the floor). */
function chainHoist(b: Batch, x: number, y: number, z1: number, zHook: number, zSlack: number) {
  const C = "#b9bdc0";
  b.rod("metal", [x, y, z1], [x, y, zHook + 0.25], 0.009, C);
  b.rod("metal", [x + 0.06, y + 0.02, z1], [x + 0.06, y + 0.02, zSlack], 0.008, C);
  b.rod("metal", [x + 0.13, y + 0.02, z1], [x + 0.13, y + 0.02, zSlack], 0.008, C);
  b.rod("metal", [x + 0.06, y + 0.02, zSlack], [x + 0.13, y + 0.02, zSlack], 0.008, C);
  b.box("matte", [x, y, zHook + 0.12], [0.16, 0.1, 0.24], "#2b5fb8");
  b.rod("matte", [x - 0.05, y, zHook + 0.12], [x + 0.05, y, zHook + 0.12], 0.07, "#3a6cc0");
  b.rod("metal", [x, y, zHook - 0.07], [x, y, zHook], 0.03, "#2b5fb8");
}

/** Industrial pendant with a prismatic glass bell (hall). */
function bellPendant(b: Batch, x: number, y: number, zShade: number) {
  b.rod("matte", [x, y, zShade + 0.3], [x, y, ZC], 0.006, BLACK);
  b.rod("matte", [x, y, zShade + 0.13], [x, y, zShade + 0.3], 0.06, "#1e1f22");
  b.rod("matte", [x, y, zShade + 0.1], [x, y, zShade + 0.14], 0.1, "#2a2b2e");
  b.rod("gloss", [x, y, zShade - 0.14], [x, y, zShade + 0.1], 0.26, "#e4ecee", "cone");
  b.box("glow", [x, y, zShade - 0.1], [0.16, 0.16, 0.04], "#fff3d6");
}

/** Column radiator on a wall facing +y. */
function columnRadiator(b: Batch, x: number, y: number, z: number, w: number) {
  for (let k = -w / 2; k <= w / 2 + 1e-6; k += 0.05) b.rod("metal", [x + k, y, z], [x + k, y, z + 0.55], 0.017, "#c9cbcd");
  for (const dz of [0.04, 0.51]) b.rod("metal", [x - w / 2, y, z + dz], [x + w / 2, y, z + dz], 0.02, "#c9cbcd");
}

/** Glass partition of the rooms under the mezzanine: mullions, base, grey fascia with lights. a -> b along x or y. */
function hallPartition(b: Batch, a: [number, number], c: [number, number]) {
  const zTop = ZU - 0.38;
  const zGlass = ZG + 2.05;
  const L = Math.hypot(c[0] - a[0], c[1] - a[1]);
  const alongX = Math.abs(c[0] - a[0]) > Math.abs(c[1] - a[1]);
  const n = Math.max(1, Math.round(L / 1.2));
  const mid: V3 = [(a[0] + c[0]) / 2, (a[1] + c[1]) / 2, 0];
  const size = (l: number, t: number, h: number): V3 => (alongX ? [l, t, h] : [t, l, h]);
  for (let i = 0; i <= n; i++) {
    const t = i / n;
    b.box("metal", [a[0] + (c[0] - a[0]) * t, a[1] + (c[1] - a[1]) * t, (ZG + zGlass) / 2], size(0.045, 0.07, zGlass - ZG), "#c3c5c7");
  }
  b.box("matte", [mid[0], mid[1], ZG + 0.04], size(L, 0.08, 0.08), "#9a9c9e");
  b.box("metal", [mid[0], mid[1], zGlass], size(L, 0.09, 0.06), "#c3c5c7");
  b.box("matte", [mid[0], mid[1], (zGlass + zTop) / 2], size(L, 0.06, zTop - zGlass), "#c7c9cb");
  for (let i = 0; i < n; i += 2) {
    const t = (i + 0.5) / n;
    const off = alongX ? [0, -0.032] : [-0.032, 0];
    b.box("glow", [a[0] + (c[0] - a[0]) * t + off[0], a[1] + (c[1] - a[1]) * t + off[1], (zGlass + zTop) / 2], size(0.4, 0.01, 0.045), "#ffffff");
  }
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

// ---------------------------------------------------------------------------------------------- shell parts
/** Window wall along x (facing = +1: room is on the +y side). Columns, spandrel band, mullions. */
function facadeX(b: Batch, x0: number, x1: number, y: number, bandOnly?: [number, number]) {
  const H = ZC - ZG;
  for (let x = x0; x <= x1 + 0.01; x += 2.75) b.box("matte", [x, y, ZG + H / 2], [0.36, 0.36, H], CONCRETE);
  b.box("matte", [(x0 + x1) / 2, y, ZC - 0.2], [x1 - x0, 0.32, 0.4], CONCRETE);
  b.box("matte", [(x0 + x1) / 2, y, (ZG + EVENT_STAGE_Z) / 2], [x1 - x0, 0.3, EVENT_STAGE_Z - ZG], CONCRETE);
  if (bandOnly) b.box("matte", [(bandOnly[0] + bandOnly[1]) / 2, y, ZG + 0.75], [bandOnly[1] - bandOnly[0], 0.3, 1.5], CONCRETE);
  for (let x = x0 + 1.375; x < x1; x += 2.75)
    b.box("matte", [x, y, (EVENT_STAGE_Z + ZC - 0.4) / 2], [0.054, 0.08, ZC - 0.4 - EVENT_STAGE_Z], "#b3b6b9");
  b.box("metal", [(x0 + x1) / 2, y, EVENT_STAGE_Z + 0.035], [x1 - x0, 0.075, 0.07], ALU);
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
export const DISPLAYS: V3[] = [[9.55, -9.91, EVENT_STAGE_Z], [13.55, -9.91, EVENT_STAGE_Z]];
export const BANNER: V3 = [X_ER + 0.1, -5.32, ZU];
export const STREET_Z = EVENT_STAGE_Z - 0.06;
export const STREET_FACADES_Y = Y_S - 13.4;
export const DEMO_DECK_X = 2.2;
export const DEMO_DECK_Y = -8.65;
export const VESTIBULE_S = -5.1;
const TIER_EDGE = [-8.0, -6.6, -5.28];
const STAIRS = [[7.2, 8.28], [14.55, 15.63]];

/** Separate strips leave space for the two stair flights recessed into the oak tiers. */
export function eventDeck() {
  const surfaces = [{ x0: X_ER, x1: X_E, y0: Y_S, y1: TIER_EDGE[0], z: EVENT_STAGE_Z }];
  for (const [i, y0] of TIER_EDGE.entries()) {
    const z = EVENT_STAGE_Z + (i + 1) * 0.2;
    const afterSteps = y0 + 0.48;
    surfaces.push({ x0: X_ER, x1: X_E, y0: afterSteps, y1: TIER_EDGE[i + 1] ?? Y_ERN, z });
    const sides = [X_ER, ...STAIRS.flat(), X_E];
    for (let j = 0; j < sides.length - 1; j += 2)
      surfaces.push({ x0: sides[j], x1: sides[j + 1], y0, y1: afterSteps, z });
    for (const [x0, x1] of STAIRS)
      for (let j = 0; j < 2; j++)
        surfaces.push({ x0, x1, y0: y0 + j * 0.24, y1: y0 + (j + 1) * 0.24, z: z - 0.2 + j * 0.1 });
  }
  return surfaces;
}

function eventPartition(b: Batch) {
  const railZ = ZU + 2.28;
  const glassBottom = EVENT_STAGE_Z + 0.40;
  const glassTop = ZC - 0.37;
  const yMid = (Y_S + VESTIBULE_S) / 2;
  b.box("matte", [X_ER, yMid, (glassBottom + EVENT_STAGE_Z) / 2], [0.20, VESTIBULE_S - Y_S, glassBottom - EVENT_STAGE_Z], CONCRETE);
  for (const y of [Y_S + 0.1, -9.00, -7.72, -6.43, VESTIBULE_S])
    b.box("matte", [X_ER, y, (glassTop + glassBottom) / 2], [0.10, 0.07, glassTop - glassBottom], "#a9a7a1");
  for (const z of [glassBottom, railZ, glassTop])
    b.box("matte", [X_ER, yMid, z], [0.11, VESTIBULE_S - Y_S, 0.064], "#a9a7a1");

  // Two glazed doors set open along the sides of the ribbed entrance mat.
  for (const x of [VESTIBULE_X, X_ER]) {
    for (const y of [VESTIBULE_S, Y_ERN])
      b.box("matte", [x, y, ZU + 1.25], [0.09, 0.083, 2.5], "#777771");
    b.box("matte", [x, VESTIBULE_Y, railZ], [0.09, Y_ERN - VESTIBULE_S, 0.08], "#777771");
    const y = x === X_ER ? VESTIBULE_S + 0.072 : Y_ERN - 0.072;
    const xx = x + (x === X_ER ? -0.34 : 0.34);
    for (const z of [ZU + 0.077, ZU + 2.20])
      b.box("matte", [xx, y, z], [0.68, 0.044, 0.065], "#777771");
    for (const dx of [-0.32, 0.32])
      b.box("matte", [xx + dx, y, ZU + 1.14], [0.048, 0.044, 2.12], "#777771");
    b.rod("metal", [2 * xx - x - 0.07, y - 0.05, ZU + 1.02], [2 * xx - x + 0.07, y - 0.05, ZU + 1.02], 0.011, ALU);
  }
  b.box("matte", [X_ER + 0.02, -5.32, ZU + 1.48], [0.18, 0.43, 2.96], CONCRETE);
  b.box("glow", [X_ER + 0.062, VESTIBULE_Y, ZU + 2.58], [0.026, 0.26, 0.1], "#4dc994");
  b.box("matte", [X_ER + 0.31, -5.77, ZU + 0.32], [0.44, 0.63, 0.64], WHITE);
  b.box("matte", [X_ER + 0.31, -5.77, ZU + 0.66], [0.44, 0.63, 0.064], WHITE, [0, -18, 0]);
  for (const [i, c] of [BLACK, "#e5ba34", "#725a93"].entries())
    b.box("matte", [X_ER + 0.38, -5.96 + 0.19 * i, ZU + 0.71], [0.13, 0.13, 0.026], c, [0, -18, 0]);
}

/** Framed orange demo cell and a yellow mesh trolley visible through the event glazing. */
function demoCell(b: Batch) {
  b.at([4.1, -7.68, ZU], 0, () => {
    b.box("matte", [0, 0, 0.09], [1.1, 1.3, 0.18], "#333639");
    for (const x of [-0.51, 0.51]) for (const y of [-0.60, 0.60]) {
      b.box("metal", [x, y, 0.95], [0.065, 0.065, 1.72], ALU);
      b.box("matte", [x, y, 0.22], [0.17, 0.15, 0.16], ORANGE);
    }
    b.box("matte", [0, 0, 1.79], [1.11, 1.3, 0.14], ORANGE);
    b.box("gloss", [0.567, 0.10, 1.72], [0.024, 0.23, 0.133], "#202629");
    b.box("metal", [0.03, 0, 0.58], [0.73, 1.04, 0.075], "#8d9091");
  });
  b.at([3.62, -5.65, ZU], 0, () => {
    for (const y of [-0.34, 0.34]) b.box("matte", [0, y, 0.93], [0.045, 0.045, 1.86], "#daa921");
    for (const z of [0.13, 1.83]) b.box("matte", [0, 0, z], [0.045, 0.72, 0.05], "#daa921");
    b.box("matte", [0, 0, 0.10], [0.65, 0.76, 0.16], "#343537");
    for (let z = 0.19; z < 1.82; z += 0.047) b.rod("metal", [0, -0.34, z], [0, 0.34, z], 0.003, "#484a48");
    for (let y = -0.29; y < 0.33; y += 0.047) b.rod("metal", [0, y, 0.14], [0, y, 1.83], 0.003, "#484a48");
  });
}

function street(b: Batch) {
  const span = X_E - X_W + 36;
  const x = (X_E + X_W) / 2;
  b.box("matte", [x, Y_S - 6.85, STREET_Z - 0.092], [span, 13.3, 0.12], "#636568"); // stops at the facade (was poking into the hall)
  for (const [y, depth] of [[Y_S - 0.99, 2.0], [STREET_FACADES_Y + 0.98, 1.98]]) {
    b.box("matte", [x, y, STREET_Z - 0.033], [span, depth, 0.066], "#b7b6ab");
    for (let px = x - span / 2; px < x + span / 2; px += 0.55)
      b.box("matte", [px, y, STREET_Z + 0.0004], [0.007, depth, 0.001], "#96968e");
    for (const dy of [-0.48, 0.0, 0.48])
      b.box("matte", [x, y + dy, STREET_Z + 0.0004], [span, 0.007, 0.001], "#96968e");
  }
  for (const dy of [5.08, 6.515, 8.29, 9.725]) {
    b.box("matte", [x, Y_S - dy, STREET_Z - 0.03], [span, 0.08, 0.005], "#55595b");
    b.box("metal", [x, Y_S - dy, STREET_Z - 0.025], [span, 0.018, 0.006], "#a3a4a4");
  }
  for (const [i, px] of [-14.7, -9.45, -4.25, 1.07, 6.92, 12.35, 18.52].entries()) {
    const paint = ["#686c72", "#d9d9d6", "#373e44", "#527f9f", "#41464b", "#d8d9d8", "#9d9d98"][i];
    b.at([px, Y_S - 3.25, STREET_Z - 0.028], 0, () => {
      b.car(paint);
      b.box("gloss", [-1.29, 0, 1.30], [0.87, 1.53, 0.047], paint, [0, -2, 0]);
      b.box("gloss", [-0.60, 0, 1.34], [0.55, 1.56, 0.055], paint);
      for (const s of [-1, 1]) {
        b.box("gloss", [1.94, s * 0.76, 0.56], [0.24, 0.115, 0.105], "#e4e6d9");
        b.box("gloss", [-2.05, s * 0.72, 0.59], [0.09, 0.19, 0.077], "#922a25");
        b.box("matte", [-0.39, s * 0.747, 1.011], [0.07, 0.036, 0.47], "#2c3032");
        for (const wx of [-1.25, 1.24]) {
          b.rod("matte", [wx, s * 0.715, 0.30], [wx, s * 0.92, 0.30], 0.3, "#252629");
          b.rod("metal", [wx, s * 0.922, 0.30], [wx, s * 0.937, 0.30], 0.19, ALU);
        }
      }
    });
  }
}

export function buildVenue(): Batch {
  const b = new Batch();
  const r = rng(42);

  // ============================== maker space (upper floor) ==============================
  // Electronics benches line the brick wall. The lab twin's station occupies x = 0.
  const rowA = [-8.75, -6.56, -4.37, -2.18, 2.18, 4.37];
  rowA.forEach((x, i) =>
    elaboBench(b, [x, 0, 0], 0, { fume: i % 2 === 0, chairs: i % 3 === 0 ? 1 : 2, seed: 10 + i }),
  );
  labChair(b, [-0.57, -1.32, ZU], 124);
  b.contact([0, 0, ZU], 2.0, 1.28);
  b.rod("metal", [1.32, 0.39, ZU + 0.022], [1.32, 0.39, ZU + 0.59], 0.137, "#aaa9a1");
  b.rod("matte", [1.32, 0.39, ZU + 0.59], [1.32, 0.39, ZU + 0.61], 0.135, BLACK);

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
  for (const x of [-7.0, -3.2, 0.6]) {
    b.box("metal", [x, -5.38, (ZU + ZC) / 2], [0.13, 0.13, ZC - ZU], ALU);
    b.box("matte", [x, -5.31, ZU + 1.28], [0.10, 0.01, 0.68], "#e9e9e6");
    for (const z of [1.10, 1.34, 1.57])
      b.rod("matte", [x, -5.304, ZU + z], [x, -5.299, ZU + z], 0.025, "#b0b0aa");
    b.box("matte", [x, -5.31, ZU + 0.88], [0.07, 0.02, 0.07], "#e2c21e");
    b.rod("gloss", [x, -5.3, ZU + 0.88], [x, -5.278, ZU + 0.88], 0.022, "#c8251d");
  }

  // Cutter and computer pairs sit at the railing opposite the electronics benches.
  for (const [i, x] of [-8.9, -5.1, -1.3].entries()) {
    laser(b, [x, -5.76, ZU], 180, ZC - ZU);
    desk(b, [x + 1.65, -5.4, ZU], 180, i === 1 ? 2 : 1);
    labChair(b, [x + 1.65, -4.53, ZU], (i - 1) * 18);
  }
  // Tall metal storage and a tool cart close the aisle at the west wall.
  for (const y of [-3.82, -2.91, -2.0]) {
    b.box("matte", [-10.62, y, ZU + 0.97], [0.59, 0.88, 1.91], "#c8cac5");
    b.box("matte", [-10.316, y, ZU + 1.0], [0.027, 0.84, 1.77], "#e1e2dd");
    b.box("metal", [-10.293, y + 0.31, ZU + 1.01], [0.029, 0.042, 0.15], "#737679");
    b.box("matte", [-10.3, y - 0.24, ZU + 1.66], [0.004, 0.16, 0.07], "#d3d0c3");
  }
  b.box("matte", [-10.35, -0.94, ZU + 0.34], [0.56, 0.58, 0.56], "#395265");
  b.box("matte", [-10.35, -0.94, ZU + 0.635], [0.60, 0.62, 0.032], BLACK);
  for (let z = 0.18; z < 0.62; z += 0.108) {
    b.box("matte", [-10.065, -0.94, ZU + z], [0.025, 0.53, 0.09], "#54738a");
    b.box("metal", [-10.041, -0.94, ZU + z + 0.024], [0.025, 0.37, 0.013], ALU);
  }
  demoCell(b);
  teamRoom(b);
  // printer farm on heavy-duty shelving by the wall
  printerRack(b, [10.6, 0.3, ZU], 0);
  printerRack(b, [13.6, 0.3, ZU], 0);

  // mezzanine: slab edge, railing
  b.box("matte", [(X_W + DEMO_DECK_X) / 2, Y_EDGE + 0.12, ZU - 0.19], [DEMO_DECK_X - X_W, 0.24, 0.38], "#b5b6b4");
  b.box("matte", [(DEMO_DECK_X + X_ER) / 2, DEMO_DECK_Y + 0.12, ZU - 0.19], [X_ER - DEMO_DECK_X, 0.24, 0.38], "#b5b6b4");
  b.box("matte", [DEMO_DECK_X + 0.12, (Y_EDGE + DEMO_DECK_Y) / 2, ZU - 0.19], [0.24, Y_EDGE - DEMO_DECK_Y, 0.38], "#b5b6b4");
  railingX(b, X_W + 0.2, DEMO_DECK_X + 0.06, Y_EDGE + 0.06);
  railingX(b, DEMO_DECK_X + 0.06, X_ER - 0.05, DEMO_DECK_Y + 0.06);
  railingY(b, DEMO_DECK_Y + 0.06, Y_EDGE + 0.06, DEMO_DECK_X + 0.06);

  // ============================== facades ==============================
  facadeX(b, X_W, X_E, Y_S, [X_W, X_W + 2.6]);
  facadeY(b, Y_S, Y_BRICK, X_E);

  // ============================== hall / Luftraum (ground floor, double height) ==============================
  // From hall_luftraum*.jpg: oak parquet, concrete window wall with column radiators, glazed rooms under the
  // mezzanine, machines at the west end, two blue workbenches, crane with chain hoists, prismatic bell pendants.
  hallPartition(b, [X_W, Y_EDGE - 0.03], [DEMO_DECK_X, Y_EDGE - 0.03]);
  hallPartition(b, [DEMO_DECK_X - 0.03, Y_EDGE], [DEMO_DECK_X - 0.03, DEMO_DECK_Y]);
  hallPartition(b, [DEMO_DECK_X, DEMO_DECK_Y - 0.03], [X_ER, DEMO_DECK_Y - 0.03]);
  // rooms behind the glass: white lab tables, boxes, ceiling lights
  for (const y of [Y_EDGE + 0.95, Y_EDGE + 2.25])
    for (let x = X_W + 1.3; x < DEMO_DECK_X - 0.8; x += 2.05) {
      desk(b, [x, y, ZG], 0, 0);
      if (r() < 0.6) b.box("matte", [x + (r() - 0.5) * 0.8, y + 0.1, ZG + 0.86], [0.4 + r() * 0.2, 0.3, 0.22], r() < 0.5 ? WHITE : "#d9c9a8");
    }
  for (let x = X_W + 1.4; x < X_ER; x += 2.75)
    for (const y of [Y_EDGE + 0.8, Y_EDGE + 2.2]) b.box("glow", [x, y, ZU - 0.395], [1.1, 0.06, 0.02], "#ffffff");

  // window wall: column radiators, socket strip, junction boxes
  for (const x of [-9.6, -6.6, -3.5, -0.4, 2.7]) columnRadiator(b, x, Y_S + 0.22, ZG + 0.22, 0.85);
  for (let x = X_W + 0.8; x < X_ER - 0.3; x += 0.9) {
    b.box("matte", [x, Y_S + 0.165, ZG + 1.3], [0.08, 0.03, 0.08], "#e9e9e6");
    b.rod("matte", [x, Y_S + 0.17, ZG + 1.3], [x, Y_S + 0.185, ZG + 1.3], 0.022, "#a9aaa5");
  }
  for (const x of [-8.1, -2.0, 1.2]) b.box("matte", [x, Y_S + 0.17, ZG + 1.7], [0.22, 0.05, 0.3], "#dedfdb");
  b.box("matte", [-5.0, Y_S + 0.17, ZG + 1.45], [0.08, 0.03, 0.08], "#c8251d");
  // floor boxes in the parquet
  for (const [x, y] of [[-7.4, -9.2], [-5.9, -9.6], [-3.4, -8.0], [0.3, -9.0], [-9.2, -7.3]] as [number, number][]) {
    b.box("matte", [x, y, ZG + 0.002], [0.3, 0.3, 0.004], "#6f6c66");
    b.box("metal", [x, y, ZG + 0.0045], [0.25, 0.25, 0.002], "#a6a39c");
  }

  // machines at the west end, workbenches in the middle (fronts face east, toward the event room)
  pressBrake(b, [-10.35, -9.1, ZG], 90);
  enclosedMachine(b, [-8.75, -9.6, ZG], 90);
  pickPlace(b, [-7.05, -9.65, ZG], 90);
  enclosedMachine(b, [-10.3, -7.3, ZG], 90);
  hallBench(b, [-4.6, -8.35, ZG], 90);
  hallBench(b, [-2.15, -8.55, ZG], 90);
  hallBench(b, [-2.15 - 0.8, -8.55, ZG], -90);

  // pendants: one row along the windows, one down the middle (staggered heights like the photos)
  for (const x of [-9.4, -6.6, -3.8, -1.0, 1.8]) bellPendant(b, x, -9.7, ZU + 0.45);
  for (const [i, x] of [-10.0, -8.6, -7.2, -5.8, -4.4, -3.0].entries()) bellPendant(b, x, -7.9, ZU + 0.75 + (i % 2) * 0.35);

  // overhead crane: yellow runways, blue bridge + trolley, chain hoists down to the floor
  for (const y of [Y_S + 0.45, Y_EDGE - 0.3]) {
    b.box("matte", [(X_W + DEMO_DECK_X) / 2, y, ZC - 0.6], [DEMO_DECK_X - X_W - 0.3, 0.14, 0.22], "#e3c11f");
    for (let x = X_W + 1.0; x < DEMO_DECK_X; x += 2.75) b.box("metal", [x, y, ZC - 0.44], [0.06, 0.06, 0.12], STEEL);
  }
  b.box("matte", [-4.6, (Y_S + Y_EDGE) / 2, ZC - 0.47], [0.3, Y_EDGE - Y_S - 0.55, 0.26], "#2b5fb8");
  b.box("matte", [-4.6, -9.35, ZC - 0.78], [0.62, 0.5, 0.34], "#2b5fb8");
  b.rod("matte", [-4.95, -9.35, ZC - 0.8], [-5.2, -9.35, ZC - 0.8], 0.13, "#1e1f22");
  chainHoist(b, -4.6, -9.35, ZC - 0.95, ZG + 1.05, ZG + 0.25);
  // free-standing hoists hanging from the runway near the windows
  for (const x of [-6.0, 0.6]) {
    b.box("matte", [x, Y_S + 0.45, ZC - 0.8], [0.25, 0.22, 0.22], "#2b5fb8");
    chainHoist(b, x, Y_S + 0.45, ZC - 0.9, ZG + 0.8 + (x > 0 ? 0.6 : 0), ZG + 0.12);
  }
  b.box("matte", [0.6, Y_S + 0.47, ZG + 1.72], [0.1, 0.08, 0.16], "#e8c21e");

  // wire-frame art on the concrete end wall
  const art: [number, number, number, number][] = [
    [-9.8, 0.3, -9.8, 2.1], [-9.8, 2.1, -8.6, 2.1], [-8.6, 2.1, -8.6, 1.2], [-8.6, 1.2, -9.3, 1.2], [-9.3, 1.2, -9.3, 0.6], [-9.3, 0.6, -7.9, 0.6],
    [-7.9, 0.6, -7.9, 1.9], [-7.9, 1.9, -7.2, 1.9], [-7.2, 1.9, -7.2, 0.3], [-8.6, 0.3, -8.6, 0.6], [-9.8, 0.3, -8.6, 0.3], [-8.25, 1.55, -7.9, 1.55],
  ];
  for (const [y0, z0, y1, z1] of art) b.bar("matte", [X_W + 0.04, y0, z0 - 1.0], [X_W + 0.04, y1, z1 - 1.0], 0.035, "#17181a");

  // ============================== stepped event room ==============================
  for (const { x0, x1, y0, y1, z } of eventDeck()) {
    b.box("matte", [(x0 + x1) / 2, (y0 + y1) / 2, (EVENT_STAGE_Z + z) / 2 - 0.08], [x1 - x0, y1 - y0, z - EVENT_STAGE_Z + 0.158], OAK);
    if (z > EVENT_STAGE_Z && y1 - y0 <= 0.49) {
      for (const inset of [0.03, 0.071])
        b.box("matte", [(x0 + x1) / 2, y0 + inset, z + 0.0003], [x1 - x0 - 0.018, 0.014, 0.001], "#514338");
    }
  }
  const chairCols = ["#abbcb8", "#817d71", "#ded9cb", "#c9beb0", "#9dadae"];
  for (const [y, h] of [[-8.47, 0], [-7.22, 0.2], [-5.84, 0.4], [-4.94, 0.6]]) {
    for (let x = 6.25; x < 16.5; x += 0.56) {
      if (STAIRS.some(([x0, x1]) => x > x0 - 0.23 && x < x1 + 0.23)) continue;
      shellChair(b, [x, y + (r() - 0.5) * 0.05, EVENT_STAGE_Z + h], (r() - 0.5) * 8, chairCols[Math.floor(r() * chairCols.length)]);
    }
  }
  for (const p of DISPLAYS) displayCart(b, p, 180);
  b.at([6.56, -9.39, EVENT_STAGE_Z], 0, () => {
    b.box("matte", [0, 0, 0.44], [0.52, 0.43, 0.88], WHITE);
    b.box("matte", [0, 0, 0.95], [0.69, 0.49, 0.095], WHITE, [7, 0, 0]);
    b.box("gloss", [0.04, 0, 1.02], [0.27, 0.18, 0.016], "#16181b", [7, 0, 0]);
  });
  eventPartition(b);
  street(b);
  for (const x of [5.82, 16.02]) {
    b.box("matte", [x, Y_ERN - 0.031, ZU + 1.11], [1.05, 0.06, 2.22], "#777771");
    b.box("matte", [x, Y_ERN - 0.065, ZU + 1.11], [0.94, 0.015, 2.15], "#9e9e97");
    b.rod("metal", [x + 0.32, Y_ERN - 0.08, ZU + 1.04], [x + 0.42, Y_ERN - 0.08, ZU + 1.04], 0.011, ALU);
  }
  for (let x = 6.62; x < 15.4; x += 1.06) {
    b.box("matte", [x, Y_ERN - 0.007, ZU + 1.65], [0.006, 0.01, 3.3], "#b9b8b0");
    b.box("metal", [x - 0.09, Y_ERN - 0.025, ZU + 1.0], [0.062, 0.043, 0.013], ALU);
  }
  for (let x = 6.2; x < X_E - 1; x += 2.75)
    b.rod("matte", [x - 0.91, Y_S + 0.27, EVENT_STAGE_Z + 0.13], [x + 0.91, Y_S + 0.27, EVENT_STAGE_Z + 0.13], 0.069, "#484a48");
  return b;
}
