"use client";
// Oscilloscope (GW Instek GDS-1104B: photo-textured front + live screen) and a procedural bench DMM (live LCD).
import { useTexture } from "@react-three/drei";
import { RoundedBox } from "./RoundedBox";
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { drawDmm, drawScope } from "@/lib/displays";
import { useBench } from "@/lib/store";
import { canvasTexture, deg } from "@/lib/three-utils";
import type { InstrumentMeta, SceneMeta } from "@/lib/types";

/** Instrument frame: yaw about z at pos, tilted back by its front feet (pivot = back-bottom edge). */
function InstrumentFrame({ m, children }: { m: InstrumentMeta; children: React.ReactNode }) {
  const d = m.size[1];
  return (
    <group position={[m.pos[0], m.pos[1], m.pos[2] ?? 0]} rotation={[0, 0, deg(m.yaw_deg)]}>
      <group position={[0, d / 2, 0]} rotation={[-deg(m.tilt_deg), 0, 0]}>
        <group position={[0, -d / 2, 0]}>{children}</group>
      </group>
      {/* flip-out front feet */}
      {(m.kind === "handheld_dmm" ? [] : [-1, 1]).map((s) => (
        <mesh key={s} position={[s * (m.size[0] / 2 - 0.03), -d / 2 + 0.012, (d * Math.sin(deg(m.tilt_deg))) / 2]} castShadow>
          <boxGeometry args={[0.012, 0.01, d * Math.sin(deg(m.tilt_deg))]} />
          <meshStandardMaterial color="#2a2a2a" roughness={0.7} />
        </mesh>
      ))}
    </group>
  );
}

function useLiveCanvas(w: number, h: number, draw: (c: CanvasRenderingContext2D, now: number) => void, hz: number) {
  const { tex, ctx } = useMemo(() => {
    const cv = document.createElement("canvas");
    cv.width = w;
    cv.height = h;
    const t = new THREE.CanvasTexture(cv);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 8;
    return { tex: t, ctx: cv.getContext("2d")! };
  }, [w, h]);
  const last = useRef(0);
  useFrame(() => {
    const now = performance.now();
    if (now - last.current < 1000 / hz) return;
    last.current = now;
    draw(ctx, Date.now());
    tex.needsUpdate = true;
  });
  return tex;
}

// Front-panel controls of the GDS-1104B in panel pixels (1536 x 832 = 384 x 208 mm, 0.25 mm/px) of the rectified
// scope_front.jpg (tools/make_scope_texture.py; the image itself is 2048 wide, crops use these normalised).
// Each one is a real 3D part whose face shows its own crop of the photo, so labels and shading stay exact.
const TEX_W = 1536,
  TEX_H = 832;
type Key = [u: number, v: number, w: number, h: number];
const KNOBS_BIG: [number, number, number][] = [
  [980, 97, 36], // VARIABLE
  [1406, 246, 42], // horizontal SCALE
  [970, 621, 44], // CH1..CH4 vertical SCALE
  [1108, 622, 45],
  [1243, 623, 45],
  [1376, 623, 45],
];
const KNOBS_SMALL: [number, number, number][] = [
  [1243, 248, 26], // horizontal POSITION
  [974, 379, 26], // vertical POSITION CH1..CH4
  [1110, 379, 26],
  [1248, 382, 26],
  [1378, 382, 26],
  [1494, 382, 26], // trigger LEVEL
];
const ROUND_KEYS: [number, number, number][] = [
  [1173, 402, 20], // MATH
  [1172, 463, 19], // REF
  [1171, 519, 19], // BUS
  [104, 735, 40], // POWER
];
const KEYS: Key[] = [
  [1089, 68, 67, 40], [1192, 68, 65, 40], [1295, 70, 65, 40], [1397, 70, 67, 40], // Measure Cursor APP Acquire
  [1089, 126, 68, 40], [1192, 127, 66, 40], [1293, 128, 68, 40], [1396, 129, 66, 40], // Display Help Save Utility
  [1501, 71, 81, 42], [1499, 130, 78, 39], [1497, 188, 74, 39], [1493, 246, 73, 40], // Autoset Run Single Default
  [978, 219, 60, 38], [1111, 217, 64, 38], [1109, 270, 65, 38], [1308, 219, 64, 38], [1303, 273, 59, 37],
  [1050, 243, 44, 36], [1164, 243, 44, 36],
  [971, 487, 67, 43], [1107, 489, 67, 43], [1241, 491, 67, 43], [1374, 491, 67, 43], // CH1..CH4
  [1483, 490, 61, 43], [1480, 555, 61, 44], [1478, 619, 62, 45], // trigger Menu 50% Force
  [878, 82, 35, 36], [876, 168, 43, 48], [875, 238, 44, 49], [874, 310, 44, 51], [873, 382, 45, 52], [872, 452, 45, 53],
  [870, 549, 33, 38], [867, 618, 35, 38],
  [121, 626, 73, 36], [222, 626, 73, 36], [327, 626, 73, 36], [431, 626, 73, 36], [534, 626, 73, 36], [637, 626, 73, 36], [738, 626, 73, 36], // bottom soft keys
];

/** Crop of the front photo for one control (shares the image source, so no extra upload). */
function useCrop(tex: THREE.Texture, u: number, v: number, w: number, h: number) {
  return useMemo(() => {
    const t = tex.clone();
    t.repeat.set(w / TEX_W, h / TEX_H);
    t.offset.set((u - w / 2) / TEX_W, 1 - (v + h / 2) / TEX_H);
    t.needsUpdate = true;
    return t;
  }, [tex, u, v, w, h]);
}

const px = (u: number, v: number): [number, number] => [(u - TEX_W / 2) * 0.00025, (TEX_H - v) * 0.00025];

function Knob({ tex, u, v, r, depth, y0 }: { tex: THREE.Texture; u: number; v: number; r: number; depth: number; y0: number }) {
  const map = useCrop(tex, u, v, 2 * r, 2 * r);
  const [x, z] = px(u, v);
  const R = r * 0.00025;
  return (
    <group position={[x, y0 - depth / 2, z]}>
      {/* knurled skirt + cap (cylinder axis = y = out of the panel) */}
      <mesh castShadow>
        <cylinderGeometry args={[R * 0.96, R, depth, 36, 1, true]} />
        <meshStandardMaterial color="#a4a7aa" roughness={0.55} side={THREE.DoubleSide} />
      </mesh>
      <mesh position={[0, -depth / 2 - 0.0001, 0]} rotation={[Math.PI / 2, 0, 0]}>
        <circleGeometry args={[R * 0.96, 36]} />
        <meshStandardMaterial map={map} roughness={0.5} />
      </mesh>
    </group>
  );
}

function KeyCap({ tex, k, depth, y0 }: { tex: THREE.Texture; k: Key; depth: number; y0: number }) {
  const [u, v, w, h] = k;
  const map = useCrop(tex, u, v, w * 0.92, h * 0.86);
  const [x, z] = px(u, v);
  const W = w * 0.00025 * 0.92,
    H = h * 0.00025 * 0.86;
  return (
    <group position={[x, y0 - depth / 2, z]}>
      <RoundedBox args={[W, depth, H]} radius={Math.min(depth * 0.45, Math.min(W, H) * 0.3)} smoothness={3} castShadow>
        <meshStandardMaterial color="#3b3e42" roughness={0.6} />
      </RoundedBox>
      <mesh position={[0, -depth / 2 - 0.0002, 0]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[W * 0.9, H * 0.86]} />
        <meshStandardMaterial map={map} roughness={0.45} />
      </mesh>
    </group>
  );
}

function RoundKey({ tex, u, v, r, depth, y0 }: { tex: THREE.Texture; u: number; v: number; r: number; depth: number; y0: number }) {
  const map = useCrop(tex, u, v, 2 * r, 2 * r);
  const [x, z] = px(u, v);
  const R = r * 0.00025;
  return (
    <group position={[x, y0 - depth / 2, z]}>
      <mesh castShadow>
        <cylinderGeometry args={[R, R, depth, 28]} />
        <meshStandardMaterial color="#cfd0cc" roughness={0.5} />
      </mesh>
      <mesh position={[0, -depth / 2 - 0.0001, 0]} rotation={[Math.PI / 2, 0, 0]}>
        <circleGeometry args={[R * 0.97, 28]} />
        <meshStandardMaterial map={map} roughness={0.45} />
      </mesh>
    </group>
  );
}

/** Rear housing: front w0 x h0 at y=0, back w1 x h1 at y=len (+y = into the bench), flat bottom at z=0. */
function frustum(w0: number, h0: number, w1: number, h1: number, len: number) {
  const g = new THREE.BufferGeometry();
  const f = [
    [-w0 / 2, 0, 0], [w0 / 2, 0, 0], [w0 / 2, 0, h0], [-w0 / 2, 0, h0],
    [-w1 / 2, len, 0], [w1 / 2, len, 0], [w1 / 2, len, h1], [-w1 / 2, len, h1],
  ];
  const quads = [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7], [4, 5, 6, 7]];
  const pos: number[] = [];
  for (const [a, b, c, d] of quads) for (const i of [a, c, b, a, d, c]) pos.push(...f[i]);
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  g.computeVertexNormals();
  return g;
}

function Scope({ m }: { m: InstrumentMeta }) {
  const [w, d, h] = m.size;
  const front = useTexture(m.front_texture ?? "/textures/scope_front.jpg");
  front.colorSpace = THREE.SRGBColorSpace;
  front.anisotropy = 16;
  const screen = useLiveCanvas(800, 480, (c, now) => drawScope(c, useBench.getState().state?.instruments.scope, now), 12);
  const [sx, sz] = m.screen.center;
  const [sw, sh] = m.screen.size;
  const yf = -d / 2; // front face
  const bezel = 0.032; // light front frame depth
  const len = d - bezel;
  const top = 0.046, // the rear housing drops this much in height ...
    side = 0.029; // ... and narrows this much per side toward the back
  const rear = useMemo(() => frustum(w - 0.012, h - 0.01, w - 0.012 - 2 * side, h - 0.01 - top, len), [w, h, len]);
  const vents = useMemo(() => Array.from({ length: 14 }, (_, i) => -0.13 + i * 0.02), []);
  return (
    <InstrumentFrame m={m}>
      {/* light front frame */}
      <RoundedBox args={[w, bezel, h]} radius={0.006} position={[0, yf + bezel / 2, h / 2]} castShadow receiveShadow>
        <meshStandardMaterial color="#cfcfc6" roughness={0.6} envMapIntensity={0.7} />
      </RoundedBox>
      {/* tapered dark rear housing with vent slots */}
      <mesh geometry={rear} position={[0, yf + bezel, 0.004]} castShadow receiveShadow>
        <meshStandardMaterial color="#55595e" roughness={0.65} side={THREE.DoubleSide} />
      </mesh>
      {vents.map((x) => (
        <mesh key={x} position={[x, yf + bezel + 0.05, h - 0.006 - (top * 0.05) / len + 0.0007]} rotation={[-Math.atan2(top, len), 0, 0]}>
          <boxGeometry args={[0.006, 0.05, 0.0012]} />
          <meshStandardMaterial color="#1b1c1e" roughness={0.9} />
        </mesh>
      ))}
      {[-1, 1].map((sd) =>
        vents.slice(3, 9).map((v) => (
          <mesh key={`${sd}${v}`} position={[sd * (w / 2 - 0.006 - (side * 0.055) / len + 0.0007), yf + bezel + 0.055, h * 0.45 + v * 0.45]} rotation={[0, 0, sd * Math.atan2(side, len)]}>
            <boxGeometry args={[0.0012, 0.05, 0.004]} />
            <meshStandardMaterial color="#1b1c1e" roughness={0.9} />
          </mesh>
        )),
      )}
      {/* photo front panel */}
      <mesh position={[0, yf - 0.0007, h / 2]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[w, h]} />
        <meshStandardMaterial map={front} color="#e4e4e4" roughness={0.62} envMapIntensity={0.7} />
      </mesh>
      {/* live screen behind a slightly reflective cover glass */}
      <mesh position={[sx, yf - 0.0012, sz]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[sw, sh]} />
        <meshStandardMaterial color="#000" emissive="#ffffff" emissiveMap={screen} emissiveIntensity={1.05} roughness={0.12} metalness={0} />
      </mesh>
      <mesh position={[sx, yf - 0.0022, sz]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[sw * 1.04, sh * 1.06]} />
        <meshPhysicalMaterial color="#0b0d10" transparent opacity={0.08} roughness={0.05} clearcoat={1} />
      </mesh>
      {/* knobs and keys */}
      {KNOBS_BIG.map(([u, v, r]) => (
        <Knob key={`K${u}${v}`} tex={front} u={u} v={v} r={r} depth={0.019} y0={yf - 0.0007} />
      ))}
      {KNOBS_SMALL.map(([u, v, r]) => (
        <Knob key={`k${u}${v}`} tex={front} u={u} v={v} r={r} depth={0.015} y0={yf - 0.0007} />
      ))}
      {ROUND_KEYS.map(([u, v, r]) => (
        <RoundKey key={`r${u}${v}`} tex={front} u={u} v={v} r={r} depth={r > 30 ? 0.009 : 0.004} y0={yf - 0.0007} />
      ))}
      {KEYS.map((k) => (
        <KeyCap key={`b${k[0]}${k[1]}`} tex={front} k={k} depth={0.0045} y0={yf - 0.0007} />
      ))}
      {/* BNC inputs: body, bayonet studs, insulator, centre pin */}
      {Object.entries(m.jacks).map(([name, [jx, jz]]) => (
        <group key={name} position={[jx, yf - 0.007, jz]}>
          <mesh castShadow>
            <cylinderGeometry args={[0.0048, 0.0052, 0.013, 24]} />
            <meshStandardMaterial color="#c9ccd0" metalness={0.95} roughness={0.22} />
          </mesh>
          <mesh position={[0, 0.0055, 0]}>
            <cylinderGeometry args={[0.0075, 0.0075, 0.002, 6]} />
            <meshStandardMaterial color="#b8bbbe" metalness={0.9} roughness={0.3} />
          </mesh>
          {[-1, 1].map((sd) => (
            <mesh key={sd} position={[sd * 0.0053, -0.002, 0]} rotation={[0, 0, Math.PI / 2]}>
              <cylinderGeometry args={[0.0007, 0.0007, 0.0016, 8]} />
              <meshStandardMaterial color="#c9ccd0" metalness={0.95} roughness={0.22} />
            </mesh>
          ))}
          <mesh position={[0, -0.0066, 0]}>
            <cylinderGeometry args={[0.0034, 0.0034, 0.0004, 16]} />
            <meshStandardMaterial color="#e9e4d4" roughness={0.6} />
          </mesh>
          <mesh position={[0, -0.0068, 0]}>
            <cylinderGeometry args={[0.0006, 0.0006, 0.0006, 8]} />
            <meshStandardMaterial color="#d9c27a" metalness={0.9} roughness={0.3} />
          </mesh>
        </group>
      ))}
      {/* carry handle on the rear housing */}
      {[-1, 1].map((sd) => (
        <mesh key={sd} position={[sd * 0.1, yf + bezel + 0.035, h - 0.006 - (top * 0.035) / len]} castShadow>
          <boxGeometry args={[0.012, 0.022, 0.014]} />
          <meshStandardMaterial color="#2d2f32" roughness={0.6} />
        </mesh>
      ))}
      <mesh position={[0, yf + bezel + 0.035, h + 0.004 - (top * 0.035) / len]} castShadow>
        <boxGeometry args={[0.212, 0.024, 0.007]} />
        <meshStandardMaterial color="#2d2f32" roughness={0.6} />
      </mesh>
      {/* rear rubber feet */}
      {[-1, 1].map((sd) => (
        <mesh key={sd} position={[sd * (w / 2 - 0.05), d / 2 - 0.02, 0.006]}>
          <cylinderGeometry args={[0.008, 0.008, 0.008, 16]} />
          <meshStandardMaterial color="#151515" roughness={0.9} />
        </mesh>
      ))}
    </InstrumentFrame>
  );
}

function dmmFrontTexture(m: InstrumentMeta) {
  const [w, , h] = m.size;
  const ppm = 3000; // px per metre
  return canvasTexture(Math.round(w * ppm), Math.round(h * ppm), (c) => {
    const W = w * ppm,
      H = h * ppm;
    const X = (x: number) => (x + w / 2) * ppm;
    const Y = (z: number) => H - z * ppm;
    c.fillStyle = "#2d3034";
    c.fillRect(0, 0, W, H);
    const g = c.createLinearGradient(0, 0, 0, H);
    g.addColorStop(0, "rgba(255,255,255,0.06)");
    g.addColorStop(1, "rgba(0,0,0,0.15)");
    c.fillStyle = g;
    c.fillRect(0, 0, W, H);
    // display bezel
    const [sx, sz] = m.screen.center;
    const [sw, sh] = m.screen.size;
    c.fillStyle = "#111214";
    c.fillRect(X(sx - sw / 2) - 12, Y(sz + sh / 2) - 12, sw * ppm + 24, sh * ppm + 24);
    // brand
    c.fillStyle = "#e8e8e8";
    c.font = "bold 22px Arial";
    c.fillText("BENCH DMM", X(-w / 2) + 24, 34);
    c.fillStyle = "#9aa0a8";
    c.font = "16px Arial";
    c.fillText("5½ DIGIT · TRUE RMS", X(-w / 2) + 160, 34);
    // function buttons (two rows under the display)
    const labels = ["DCV", "ACV", "DCI", "ACI", "Ω", "FREQ", "CONT", "DIODE"];
    labels.forEach((l, i) => {
      const bx = X(sx - sw / 2) + (i % 4) * ((sw * ppm) / 4) + 6;
      const by = Y(sz - sh / 2) + 22 + Math.floor(i / 4) * 44;
      c.fillStyle = "#4a4e55";
      c.fillRect(bx, by, (sw * ppm) / 4 - 12, 32);
      c.fillStyle = "#e6e6e6";
      c.font = "15px Arial";
      c.fillText(l, bx + 10, by + 22);
    });
    // jack labels
    c.fillStyle = "#e6e6e6";
    c.font = "bold 16px Arial";
    for (const [name, [jx, jz]] of Object.entries(m.jacks)) {
      c.fillText(name === "V" ? "VΩ" : name, X(jx) - 60, Y(jz) + 6);
    }
    c.fillStyle = "#c33";
    c.fillText("CAT II 600V", X(m.jacks.V?.[0] ?? 0) - 50, Y(0.08));
    // power button
    c.fillStyle = "#1c1d20";
    c.fillRect(X(-w / 2) + 20, Y(0.022), 46, 30);
    c.fillStyle = "#8aa";
    c.font = "12px Arial";
    c.fillText("POWER", X(-w / 2) + 20, Y(0.026));
  });
}

function Dmm({ m }: { m: InstrumentMeta }) {
  const [w, d, h] = m.size;
  const front = useMemo(() => dmmFrontTexture(m), [m]);
  const lcd = useLiveCanvas(600, 240, (c) => drawDmm(c, useBench.getState().state?.instruments.dmm), 6);
  const [sx, sz] = m.screen.center;
  const [sw, sh] = m.screen.size;
  return (
    <InstrumentFrame m={m}>
      <RoundedBox args={[w, d, h]} radius={0.008} position={[0, 0, h / 2]} castShadow receiveShadow>
        <meshStandardMaterial color="#3a3d42" roughness={0.55} />
      </RoundedBox>
      <mesh position={[0, -d / 2 - 0.0007, h / 2]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[w - 0.004, h - 0.004]} />
        <meshStandardMaterial map={front} roughness={0.6} />
      </mesh>
      <mesh position={[sx, -d / 2 - 0.0012, sz]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[sw, sh]} />
        <meshStandardMaterial map={lcd} roughness={0.25} emissive="#ffffff" emissiveMap={lcd} emissiveIntensity={0.12} />
      </mesh>
      {/* banana jacks */}
      {Object.entries(m.jacks).map(([name, [jx, jz]]) => (
        <group key={name} position={[jx, -d / 2 - 0.004, jz]}>
          <mesh castShadow>
            <cylinderGeometry args={[0.0055, 0.0055, 0.008, 24]} />
            <meshStandardMaterial color={name === "COM" ? "#151515" : "#b81c1c"} roughness={0.4} />
          </mesh>
          <mesh position={[0, -0.0041, 0]}>
            <cylinderGeometry args={[0.0022, 0.0022, 0.0004, 16]} />
            <meshStandardMaterial color="#c9a54a" metalness={0.9} roughness={0.3} />
          </mesh>
        </group>
      ))}
      {/* power button */}
      <mesh position={[-w / 2 + 0.014, -d / 2 - 0.003, 0.017]} castShadow>
        <boxGeometry args={[0.014, 0.006, 0.01]} />
        <meshStandardMaterial color="#1c1d20" roughness={0.5} />
      </mesh>
    </InstrumentFrame>
  );
}

/** Placeholder Extech EX330: orange holster, dark body, live LCD, two jacks. (Photoreal version: second pass.) */
function HandheldDmm({ m }: { m: InstrumentMeta }) {
  const [w, d, h] = m.size;
  const lcd = useLiveCanvas(600, 240, (c) => drawDmm(c, useBench.getState().state?.instruments.dmm), 6);
  const [sx, sz] = m.screen.center;
  const [sw, sh] = m.screen.size;
  return (
    <InstrumentFrame m={m}>
      <RoundedBox args={[w, d, h]} radius={0.009} position={[0, 0, h / 2]} castShadow receiveShadow>
        <meshStandardMaterial color="#e2571c" roughness={0.6} />
      </RoundedBox>
      <mesh position={[0, -d / 2 - 0.0006, h / 2]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[w - 0.012, h - 0.014]} />
        <meshStandardMaterial color="#1f3b2c" roughness={0.6} />
      </mesh>
      <mesh position={[sx, -d / 2 - 0.0012, sz]} rotation={[Math.PI / 2, 0, 0]}>
        <planeGeometry args={[sw, sh]} />
        <meshStandardMaterial map={lcd} roughness={0.25} emissive="#ffffff" emissiveMap={lcd} emissiveIntensity={0.1} />
      </mesh>
      {/* rotary dial */}
      <mesh position={[0, -d / 2 - 0.004, h * 0.4]}>
        <cylinderGeometry args={[w * 0.27, w * 0.27, 0.008, 28]} />
        <meshStandardMaterial color="#17191a" roughness={0.5} />
      </mesh>
      {Object.entries(m.jacks).map(([name, [jx, jz]]) => (
        <mesh key={name} position={[jx, -d / 2 - 0.002, jz]}>
          <cylinderGeometry args={[0.005, 0.005, 0.005, 20]} />
          <meshStandardMaterial color={name === "COM" ? "#151515" : "#b81c1c"} roughness={0.4} />
        </mesh>
      ))}
      {/* kickstand */}
      <mesh position={[0, d / 2 + 0.025, h * 0.3]} rotation={[-0.75, 0, 0]} castShadow>
        <boxGeometry args={[w * 0.5, 0.004, h * 0.62]} />
        <meshStandardMaterial color="#c94a14" roughness={0.6} />
      </mesh>
    </InstrumentFrame>
  );
}

export function Instruments({ scene }: { scene: SceneMeta }) {
  return (
    <group>
      {Object.entries(scene.instruments).map(([name, m]) =>
        m.kind === "oscilloscope" ? <Scope key={name} m={m} /> : m.kind === "handheld_dmm" ? <HandheldDmm key={name} m={m} /> : <Dmm key={name} m={m} />,
      )}
    </group>
  );
}
