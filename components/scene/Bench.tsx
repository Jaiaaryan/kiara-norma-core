"use client";
// ELABO-style test bench: table, ESD mat, aluminium superstructure with power panel + E-stop, shelf, lamp,
// soldering station, iron stand, silicone mat. MuJoCo frame (z up, table top at z = 0).
import { RoundedBox } from "./RoundedBox";
import { useMemo } from "react";
import * as THREE from "three";
import { canvasTexture, deg, Y_TO_Z } from "@/lib/three-utils";
import type { SceneMeta } from "@/lib/types";

type V3 = [number, number, number];

function Box({
  p,
  s,
  color = "#cccccc",
  rough = 0.6,
  metal = 0,
  cast = true,
  receive = true,
}: {
  p: V3;
  s: V3;
  color?: string;
  rough?: number;
  metal?: number;
  cast?: boolean;
  receive?: boolean;
}) {
  return (
    <mesh position={p} castShadow={cast} receiveShadow={receive}>
      <boxGeometry args={s} />
      <meshStandardMaterial color={color} roughness={rough} metalness={metal} />
    </mesh>
  );
}

const ALU = { color: "#b8bbbe", rough: 0.32, metal: 0.85 };
const STEEL = { color: "#55595e", rough: 0.45, metal: 0.6 };
const LAMINATE = "#cfd0cb";

function powerPanelTexture() {
  return canvasTexture(2048, 288, (c) => {
    const W = 2048,
      H = 288;
    c.fillStyle = "#d3d4cf";
    c.fillRect(0, 0, W, H);
    // brushed noise
    for (let i = 0; i < 2500; i++) {
      c.fillStyle = `rgba(0,0,0,${Math.random() * 0.035})`;
      c.fillRect(
        Math.random() * W,
        Math.random() * H,
        30 + Math.random() * 90,
        1,
      );
    }
    c.strokeStyle = "#9a9b96";
    c.lineWidth = 3;
    c.strokeRect(6, 6, W - 12, H - 12);
    // sockets (Schuko) left and right
    const sock = (x: number) => {
      c.fillStyle = "#23252a";
      c.beginPath();
      c.arc(x, 150, 62, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = "#3a3d44";
      c.beginPath();
      c.arc(x, 150, 50, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = "#0b0b0c";
      for (const dx of [-20, 20]) {
        c.beginPath();
        c.arc(x + dx, 150, 7, 0, Math.PI * 2);
        c.fill();
      }
      c.fillStyle = "#9aa0a8";
      c.fillRect(x - 5, 92, 10, 12);
      c.fillRect(x - 5, 196, 10, 12);
    };
    [180, 330, 480, 1570, 1720, 1870].forEach(sock);
    // labels
    c.fillStyle = "#2a2b2e";
    c.font = "bold 30px Arial";
    c.fillText("ELABO", 640, 60);
    c.font = "22px Arial";
    c.fillText("230 V ~ 16 A", 640, 92);
    c.fillText("NOT-AUS / E-STOP", 905, 250);
    c.fillText("NETZ", 1200, 250);
    c.fillText("USB 5V", 1370, 250);
    // indicator lamps
    for (const [x, col] of [
      [1230, "#3cff6a"],
      [1290, "#ffb020"],
    ] as const) {
      c.fillStyle = "#1a1a1a";
      c.beginPath();
      c.arc(x, 165, 22, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = col;
      c.beginPath();
      c.arc(x, 165, 15, 0, Math.PI * 2);
      c.fill();
    }
    // usb ports
    for (const x of [1380, 1440]) {
      c.fillStyle = "#121212";
      c.fillRect(x, 150, 40, 18);
      c.fillStyle = "#1e5fbf";
      c.fillRect(x + 6, 156, 28, 6);
    }
  });
}

function siliconeMatTexture() {
  return canvasTexture(1024, 736, (c) => {
    c.fillStyle = "#3f5f73";
    c.fillRect(0, 0, 1024, 736);
    c.strokeStyle = "rgba(255,255,255,0.18)";
    c.lineWidth = 2;
    for (let x = 0; x < 1024; x += 32) {
      c.beginPath();
      c.moveTo(x, 0);
      c.lineTo(x, 736);
      c.stroke();
    }
    for (let y = 0; y < 736; y += 32) {
      c.beginPath();
      c.moveTo(0, y);
      c.lineTo(1024, y);
      c.stroke();
    }
    c.fillStyle = "#355266";
    for (let i = 0; i < 6; i++) {
      c.fillRect(40 + i * 160, 560, 130, 130);
    }
    c.fillStyle = "rgba(255,255,255,0.55)";
    c.font = "26px Arial";
    c.fillText("SILICONE WORK MAT · HEAT RESISTANT 500°C", 40, 50);
  });
}

function stationTexture() {
  return canvasTexture(512, 400, (c) => {
    c.fillStyle = "#1b1c1f";
    c.fillRect(0, 0, 512, 400);
    c.fillStyle = "#0a1a2f";
    c.fillRect(70, 50, 372, 150);
    c.fillStyle = "#79c7ff";
    c.font = "bold 96px monospace";
    c.fillText("350", 120, 160);
    c.font = "40px monospace";
    c.fillText("°C", 330, 120);
    c.fillStyle = "#c9c9c9";
    c.font = "26px Arial";
    c.fillText("SOLDERING STATION", 120, 260);
    c.fillStyle = "#8b8d91";
    for (const x of [140, 256, 372]) {
      c.beginPath();
      c.arc(x, 330, 26, 0, Math.PI * 2);
      c.fill();
    }
  });
}

function SolderingStation({ o }: { o: SceneMeta["obstacles"][number] }) {
  const [w, d, h] = o.size;
  const front = useMemo(stationTexture, []);
  return (
    <group position={[o.pos[0], o.pos[1], 0]} rotation={[0, 0, deg(o.yaw_deg)]}>
      <RoundedBox
        args={[w, d, h]}
        radius={0.008}
        position={[0, 0, h / 2]}
        castShadow
        receiveShadow
      >
        <meshStandardMaterial color="#2a2c30" roughness={0.5} />
      </RoundedBox>
      <mesh
        position={[0, -d / 2 - 0.0006, h / 2]}
        rotation={[Math.PI / 2, 0, 0]}
      >
        <planeGeometry args={[w * 0.92, h * 0.9]} />
        <meshStandardMaterial
          map={front}
          roughness={0.35}
          emissiveMap={front}
          emissive="#ffffff"
          emissiveIntensity={0.25}
        />
      </mesh>
      {/* iron socket: panel ring + plug with the cable */}
      <mesh position={[w * 0.3, -d / 2 - 0.002, h * 0.25]} rotation={[Math.PI / 2, 0, 0]}>
        <cylinderGeometry args={[0.011, 0.011, 0.004, 28]} />
        <meshStandardMaterial color="#9a9da1" metalness={0.9} roughness={0.3} />
      </mesh>
      <mesh position={[w * 0.3, -d / 2 - 0.01, h * 0.25]} rotation={[Math.PI / 2, 0, 0]} castShadow>
        <cylinderGeometry args={[0.0075, 0.0085, 0.016, 24]} />
        <meshStandardMaterial color="#141517" roughness={0.5} />
      </mesh>
    </group>
  );
}

// Iron rest: spiral at the back of the base, axis rising ~40° toward the operator (-y), iron tip-first inside it with
// the grip sticking out over the sponge, like a real stand. Iron axis s runs from the tip point (s = 0) to the cable.
const SPIRAL_BASE: V3 = [0, 0.032, 0.034]; // stand frame (origin on the table, -y = front)
const SPIRAL_TILT = deg(52); // from vertical, leaning to the front
const IRON_S0 = 0.012; // tip point, s along the spiral axis
const IRON_END = IRON_S0 + 0.212; // cable exit
const STATION_JACK = (w: number, d: number, h: number): V3 => [w * 0.3, -d / 2 - 0.016, h * 0.25];

type Obstacle = SceneMeta["obstacles"][number];
const placed = (o: Obstacle) =>
  new THREE.Matrix4().compose(
    new THREE.Vector3(o.pos[0], o.pos[1], 0),
    new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), deg(o.yaw_deg)),
    new THREE.Vector3(1, 1, 1),
  );
const spiralFrame = () =>
  new THREE.Matrix4().compose(
    new THREE.Vector3(...SPIRAL_BASE),
    new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), SPIRAL_TILT),
    new THREE.Vector3(1, 1, 1),
  );

/** Lathe profile (radius, s) -> geometry along +z (lathe axis y turned onto z). */
function lathe(profile: [number, number][], seg = 32) {
  const g = new THREE.LatheGeometry(profile.map(([r, y]) => new THREE.Vector2(r, y)), seg);
  g.rotateX(Math.PI / 2);
  return g;
}

function SolderingIron() {
  const g = useMemo(() => {
    const s = (v: number) => IRON_S0 + v;
    return {
      // tinned chisel tip -> chrome barrel + knurled nut
      tip: lathe([[0, s(0)], [0.0007, s(0.002)], [0.0016, s(0.012)], [0.0024, s(0.024)], [0.0024, s(0.026)], [0, s(0.026)]], 20),
      barrel: lathe([[0, s(0.024)], [0.0032, s(0.024)], [0.0032, s(0.058)], [0.0046, s(0.06)], [0.0046, s(0.072)], [0, s(0.072)]], 24),
      // heat-insulating collar, rubber grip with finger rings, rear body + strain relief
      grip: lathe(
        [
          [0, s(0.072)], [0.0058, s(0.072)], [0.0062, s(0.08)], [0.0082, s(0.086)], [0.0085, s(0.096)],
          [0.0092, s(0.1)], [0.0085, s(0.104)], [0.0088, s(0.112)], [0.0095, s(0.116)], [0.0088, s(0.12)],
          [0.0092, s(0.13)], [0.0098, s(0.15)], [0.0098, s(0.165)], [0.0086, s(0.172)], [0, s(0.172)],
        ],
        32,
      ),
      rear: lathe([[0, s(0.17)], [0.0086, s(0.17)], [0.0078, s(0.186)], [0.0042, s(0.192)], [0.0034, s(0.212)], [0, s(0.212)]], 24),
    };
  }, []);
  return (
    <group>
      <mesh geometry={g.tip} castShadow>
        <meshStandardMaterial color="#9a9c9a" metalness={0.85} roughness={0.38} />
      </mesh>
      <mesh geometry={g.barrel} castShadow>
        <meshStandardMaterial color="#d4d7da" metalness={1} roughness={0.18} />
      </mesh>
      <mesh geometry={g.grip} castShadow>
        <meshStandardMaterial color="#26509a" roughness={0.62} />
      </mesh>
      <mesh geometry={g.rear} castShadow>
        <meshStandardMaterial color="#141517" roughness={0.5} />
      </mesh>
    </group>
  );
}

function IronStand({ o }: { o: Obstacle }) {
  const [w, d] = o.size;
  const spiral = useMemo(() => {
    const pts: THREE.Vector3[] = [];
    for (let i = 0; i <= 200; i++) {
      const t = i / 200;
      const a = t * Math.PI * 2 * 8;
      const r = 0.0105 + t * 0.006;
      pts.push(new THREE.Vector3(Math.cos(a) * r, Math.sin(a) * r, 0.006 + t * 0.08));
    }
    return new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 600, 0.0011, 8);
  }, []);
  const tilt: V3 = [SPIRAL_TILT, 0, 0];
  return (
    <group position={[o.pos[0], o.pos[1], 0]} rotation={[0, 0, deg(o.yaw_deg)]}>
      {/* cast base */}
      <RoundedBox args={[w, d, 0.016]} radius={0.005} smoothness={3} position={[0, 0, 0.008]} castShadow receiveShadow>
        <meshStandardMaterial color="#1a1b1d" roughness={0.45} metalness={0.5} />
      </RoundedBox>
      {/* sponge tray (front) with the damp yellow sponge */}
      <RoundedBox args={[w * 0.8, d * 0.4, 0.008]} radius={0.002} position={[0, -d * 0.24, 0.02]} castShadow>
        <meshStandardMaterial color="#111214" roughness={0.6} />
      </RoundedBox>
      <mesh position={[0, -d * 0.24, 0.0245]} castShadow>
        <boxGeometry args={[w * 0.72, d * 0.34, 0.006]} />
        <meshStandardMaterial color="#d9ae2c" roughness={1} />
      </mesh>
      {/* post + cup carrying the spiral */}
      <mesh position={[0, SPIRAL_BASE[1], 0.016 + (SPIRAL_BASE[2] - 0.016) / 2]} rotation={Y_TO_Z} castShadow>
        <cylinderGeometry args={[0.006, 0.008, SPIRAL_BASE[2] - 0.016, 20]} />
        <meshStandardMaterial color="#1a1b1d" roughness={0.45} metalness={0.5} />
      </mesh>
      <group position={SPIRAL_BASE} rotation={tilt}>
        <mesh position={[0, 0, 0.004]} rotation={Y_TO_Z} castShadow>
          <cylinderGeometry args={[0.0125, 0.01, 0.012, 28]} />
          <meshStandardMaterial color="#1a1b1d" roughness={0.45} metalness={0.5} />
        </mesh>
        <mesh geometry={spiral} castShadow>
          <meshStandardMaterial color="#cfd2d6" metalness={0.95} roughness={0.22} />
        </mesh>
        <SolderingIron />
      </group>
    </group>
  );
}

/** Silicone cable from the iron's strain relief to the station's front socket, lying slack on the bench. */
function IronCable({ obstacles }: { obstacles: Obstacle[] }) {
  const station = obstacles.find((o) => o.kind === "soldering_station");
  const stand = obstacles.find((o) => o.kind === "iron_stand");
  const geo = useMemo(() => {
    if (!station || !stand) return null;
    const ironM = placed(stand).multiply(spiralFrame());
    const end = new THREE.Vector3(0, 0, IRON_END).applyMatrix4(ironM);
    const out = new THREE.Vector3(0, 0, IRON_END + 0.045).applyMatrix4(ironM);
    const [w, d, h] = station.size;
    const sm = placed(station);
    const jack = new THREE.Vector3(...STATION_JACK(w, d, h)).applyMatrix4(sm);
    const jackOut = new THREE.Vector3(w * 0.3, -d / 2 - 0.06, 0.006).applyMatrix4(sm);
    // slack loop on the table in front of both
    const mid = end.clone().lerp(jack, 0.5);
    mid.y = Math.min(end.y, jack.y) - 0.09;
    mid.z = 0.0025;
    const drop = out.clone().setZ(0.0025).add(new THREE.Vector3(0, -0.03, 0));
    const curve = new THREE.CatmullRomCurve3([end, out, drop, mid, jackOut, jack], false, "centripetal");
    return new THREE.TubeGeometry(curve, 160, 0.0022, 10);
  }, [station, stand]);
  if (!geo) return null;
  return (
    <mesh geometry={geo} castShadow>
      <meshStandardMaterial color="#1c1d20" roughness={0.55} />
    </mesh>
  );
}

function SiliconeMat({ o }: { o: SceneMeta["obstacles"][number] }) {
  const tex = useMemo(siliconeMatTexture, []);
  const [w, d, h] = o.size;
  return (
    <mesh
      position={[o.pos[0], o.pos[1], h / 2]}
      rotation={[0, 0, deg(o.yaw_deg)]}
      receiveShadow
      castShadow
    >
      <boxGeometry args={[w, d, h]} />
      <meshStandardMaterial
        attach="material-0"
        color="#3f5f73"
        roughness={0.9}
      />
      <meshStandardMaterial
        attach="material-1"
        color="#3f5f73"
        roughness={0.9}
      />
      <meshStandardMaterial
        attach="material-2"
        color="#3f5f73"
        roughness={0.9}
      />
      <meshStandardMaterial
        attach="material-3"
        color="#3f5f73"
        roughness={0.9}
      />
      <meshStandardMaterial attach="material-4" map={tex} roughness={0.85} />
      <meshStandardMaterial
        attach="material-5"
        color="#3f5f73"
        roughness={0.9}
      />
    </mesh>
  );
}

/** Hackathon rig: plain white table, nothing bolted on. Placeholder visuals for the camera pole + other obstacles. */
function PlainTable({ scene }: { scene: SceneMeta }) {
  const t = scene.table;
  const [W, D] = t.size;
  const H = t.height,
    th = t.thickness;
  return (
    <group>
      <Box
        p={[0, 0, -th / 2]}
        s={[W, D, th]}
        color={t.color ?? "#f2f2ee"}
        rough={0.45}
      />
      {[-1, 1].map((sx) =>
        [-1, 1].map((sy) => (
          <Box
            key={`${sx}${sy}`}
            p={[sx * (W / 2 - 0.06), sy * (D / 2 - 0.06), -(H + th) / 2]}
            s={[0.05, 0.05, H - th]}
            color="#e6e6e2"
            rough={0.5}
          />
        )),
      )}
      <CameraStand scene={scene} />
      {scene.obstacles
        .filter((o) => !o.name.startsWith("camera_pole"))
        .map((o) => (
          <group
            key={o.name}
            position={[o.pos[0], o.pos[1], (o.pos as number[])[2] ?? 0]}
            rotation={[0, 0, (o.yaw_deg * Math.PI) / 180]}
          >
            <Box
              p={[0, 0, o.size[2] / 2]}
              s={o.size as V3}
              color={o.color ?? (o.kind === "camera_pole" ? "#0d0d0e" : "#555")}
              rough={0.4}
            />
          </group>
        ))}
    </group>
  );
}

const STAND_LAYER = 2; // main view only: the offscreen top cam (layer 0) must not see its own phone + boom

/** C-stand (pole clamped to the baseboard edge, boom arm) holding the top-camera smartphone, lens down.
 *  Placed from the camera_pole* obstacles in the bench yaml. */
function CameraStand({ scene }: { scene: SceneMeta }) {
  const find = (n: string) => scene.obstacles.find((o) => o.name === n);
  const pole = find("camera_pole");
  const base = find("camera_pole_base");
  const phone = find("camera_pole_phone");
  const ref = (g: THREE.Group | null) => g?.traverse((c) => c.layers.set(STAND_LAYER));
  if (!pole) return null;
  const [px, py] = pole.pos;
  const H = pole.size[2];
  const r = 0.0125;
  const ph = phone ? [phone.pos[0], phone.pos[1], (phone.pos as number[])[2] ?? 0.6] : [px + 0.3, py, H - 0.05];
  const bz = ph[2] + 0.03; // boom height: just above the phone holder
  const dx = ph[0] - px,
    dy = ph[1] - py;
  const L = Math.hypot(dx, dy);
  const yaw = Math.atan2(dy, dx);
  const black = { color: "#0d0d0e", rough: 0.35, metal: 0.3 };
  return (
    <group ref={ref}>
      {/* clamp on the baseboard edge */}
      {base && <Box p={[px, py, 0.016 + 0.003]} s={[base.size[0], base.size[1], 0.006]} {...black} />}
      <Box p={[px, py - 0.03, -0.02]} s={[0.05, 0.035, 0.07]} {...black} />
      {/* pole + yellow top knob */}
      <mesh position={[px, py, H / 2]} rotation={[Math.PI / 2, 0, 0]} castShadow>
        <cylinderGeometry args={[r, r, H, 20]} />
        <meshStandardMaterial {...{ color: black.color, roughness: black.rough, metalness: black.metal }} />
      </mesh>
      {[0.25, 0.45].map((z) => (
        <mesh key={z} position={[px, py, z]} rotation={[Math.PI / 2, 0, 0]}>
          <cylinderGeometry args={[r * 1.35, r * 1.35, 0.045, 20]} />
          <meshStandardMaterial color="#141415" roughness={0.5} />
        </mesh>
      ))}
      <mesh position={[px, py, H + 0.012]} rotation={[0, 0, Math.PI / 2]} castShadow>
        <cylinderGeometry args={[0.022, 0.022, 0.012, 24]} />
        <meshStandardMaterial color="#f2b705" roughness={0.5} />
      </mesh>
      {/* boom clamp (knuckle) + boom arm */}
      <mesh position={[px, py, bz]} rotation={[Math.PI / 2, 0, 0]} castShadow>
        <cylinderGeometry args={[0.024, 0.024, 0.05, 20]} />
        <meshStandardMaterial color="#141415" roughness={0.5} />
      </mesh>
      <group position={[px, py, bz]} rotation={[0, 0, yaw]}>
        <mesh position={[L / 2, 0, 0]} rotation={[0, 0, Math.PI / 2]} castShadow>
          <cylinderGeometry args={[0.011, 0.011, L, 16]} />
          <meshStandardMaterial {...{ color: black.color, roughness: black.rough, metalness: black.metal }} />
        </mesh>
        <mesh position={[L * 0.72, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
          <cylinderGeometry args={[0.016, 0.016, 0.05, 16]} />
          <meshStandardMaterial color="#141415" roughness={0.5} />
        </mesh>
      </group>
      {/* ball head down to the phone clamp */}
      <mesh position={[ph[0], ph[1], bz - 0.012]} castShadow>
        <sphereGeometry args={[0.012, 16, 12]} />
        <meshStandardMaterial color="#141415" roughness={0.4} metalness={0.4} />
      </mesh>
      {/* smartphone in its clamp, screen up, camera bump looking down at the desk */}
      <group position={[ph[0], ph[1], ph[2] + 0.009]} rotation={[0, 0, phone ? deg(phone.yaw_deg) : 0]}>
        <RoundedBox args={[0.16, 0.075, 0.009]} radius={0.004} smoothness={3} castShadow>
          <meshStandardMaterial color="#1b1c1f" roughness={0.3} metalness={0.5} />
        </RoundedBox>
        <mesh position={[0, 0, 0.0046]}>
          <planeGeometry args={[0.152, 0.068]} />
          <meshStandardMaterial color="#050506" roughness={0.1} metalness={0.2} />
        </mesh>
        <Box p={[0, 0, 0.009]} s={[0.03, 0.085, 0.012]} {...black} />
        <RoundedBox args={[0.035, 0.035, 0.003]} radius={0.001} position={[0.055, 0.008, -0.006]}>
          <meshStandardMaterial color="#2a2b2e" roughness={0.3} metalness={0.6} />
        </RoundedBox>
        <mesh position={[0.055, 0.008, -0.0076]} rotation={[Math.PI / 2, 0, 0]}>
          <cylinderGeometry args={[0.006, 0.006, 0.001, 20]} />
          <meshStandardMaterial color="#000" roughness={0.05} metalness={0.8} />
        </mesh>
      </group>
    </group>
  );
}

export function Bench({ scene }: { scene: SceneMeta }) {
  return scene.superstructure ? (
    <LabBench scene={scene} />
  ) : (
    <PlainTable scene={scene} />
  );
}

function LabBench({ scene }: { scene: SceneMeta }) {
  const t = scene.table;
  const s = scene.superstructure as NonNullable<SceneMeta["superstructure"]>;
  const [W, D] = t.size;
  const H = t.height,
    th = t.thickness;
  const panelTex = useMemo(powerPanelTexture, []);
  const pz0 = s.panel.z[0],
    pz1 = s.panel.z[1];
  const panelW = Math.abs(s.posts_x[0]) * 2 - 0.05;
  const panelFrontY = s.y + 0.01 - s.panel.depth / 2;

  return (
    <group>
      {/* table top + edge band */}
      <Box p={[0, 0, -th / 2]} s={[W, D, th]} color={LAMINATE} rough={0.55} />
      <Box
        p={[0, -D / 2 - 0.0015, -th / 2]}
        s={[W + 0.003, 0.003, th + 0.001]}
        color="#5b5d60"
        rough={0.5}
      />
      {/* ESD mat with ground snap */}
      {t.mat && (
        <>
          <Box
            p={[t.mat.center[0], t.mat.center[1], t.mat.thickness / 2]}
            s={[t.mat.size[0], t.mat.size[1], t.mat.thickness]}
            color="#3c566a"
            rough={0.88}
          />
          <mesh
            position={[
              t.mat.center[0] - t.mat.size[0] / 2 + 0.03,
              t.mat.center[1] - t.mat.size[1] / 2 + 0.03,
              t.mat.thickness + 0.002,
            ]}
            rotation={Y_TO_Z}
          >
            <cylinderGeometry args={[0.006, 0.006, 0.004, 20]} />
            <meshStandardMaterial
              color="#c8cbd0"
              metalness={0.95}
              roughness={0.2}
            />
          </mesh>
        </>
      )}
      {/* legs + frame (C-frame style) */}
      {[-1, 1].map((sx) =>
        [-1, 1].map((sy) => (
          <Box
            key={`${sx}${sy}`}
            p={[sx * (W / 2 - 0.06), sy * (D / 2 - 0.06), -(H + th) / 2]}
            s={[0.06, 0.06, H - th]}
            {...STEEL}
          />
        )),
      )}
      {[-1, 1].map((sx) => (
        <Box
          key={`foot${sx}`}
          p={[sx * (W / 2 - 0.06), 0, -H + 0.025]}
          s={[0.07, D - 0.04, 0.05]}
          {...STEEL}
        />
      ))}
      <Box
        p={[0, D / 2 - 0.06, -th - 0.05]}
        s={[W - 0.12, 0.03, 0.07]}
        {...STEEL}
      />
      <Box
        p={[0, 0, -th - 0.02]}
        s={[W - 0.2, D - 0.2, 0.02]}
        color="#6b6e72"
        rough={0.6}
        cast={false}
      />

      {/* superstructure posts (aluminium profiles) + top crossbar */}
      {s.posts_x.map((x) => (
        <group key={x}>
          <Box p={[x, s.y, s.height / 2]} s={[0.05, 0.08, s.height]} {...ALU} />
          {/* slot grooves */}
          <Box
            p={[x, s.y - 0.0401, s.height / 2]}
            s={[0.008, 0.002, s.height]}
            color="#2d2f31"
            rough={0.6}
            cast={false}
          />
        </group>
      ))}
      <Box
        p={[0, s.y, s.height + 0.025]}
        s={[Math.abs(s.posts_x[0]) * 2 + 0.05, 0.08, 0.05]}
        {...ALU}
      />

      {/* power panel */}
      <group>
        <Box
          p={[0, s.y + 0.01, (pz0 + pz1) / 2]}
          s={[panelW, s.panel.depth, pz1 - pz0]}
          color="#c9cac5"
          rough={0.5}
          metal={0.2}
        />
        <mesh
          position={[0, panelFrontY - 0.0005, (pz0 + pz1) / 2]}
          rotation={[Math.PI / 2, 0, 0]}
          receiveShadow
        >
          <planeGeometry args={[panelW, pz1 - pz0]} />
          <meshStandardMaterial
            map={panelTex}
            roughness={0.45}
            metalness={0.15}
          />
        </mesh>
        {/* E-stop: yellow housing + red mushroom */}
        <group
          position={[
            -0.045 + (950 / 2048 - 0.5) * panelW + 0.045,
            panelFrontY,
            pz0 + (pz1 - pz0) * 0.52,
          ]}
        >
          <mesh position={[0, -0.012, 0]} rotation={[0, 0, 0]} castShadow>
            <boxGeometry args={[0.07, 0.024, 0.07]} />
            <meshStandardMaterial color="#f2c500" roughness={0.45} />
          </mesh>
          <mesh position={[0, -0.03, 0]} castShadow>
            <cylinderGeometry args={[0.016, 0.016, 0.02, 32]} />
            <meshStandardMaterial color="#a81010" roughness={0.35} />
          </mesh>
          <mesh position={[0, -0.042, 0]} castShadow>
            <cylinderGeometry args={[0.022, 0.024, 0.012, 40]} />
            <meshStandardMaterial color="#d21818" roughness={0.28} />
          </mesh>
        </group>
        {/* main switch */}
        <mesh
          position={[
            (1100 / 2048 - 0.5) * panelW,
            panelFrontY - 0.012,
            pz0 + (pz1 - pz0) * 0.45,
          ]}
          castShadow
        >
          <boxGeometry args={[0.03, 0.024, 0.045]} />
          <meshStandardMaterial color="#c21b1b" roughness={0.4} />
        </mesh>
      </group>

      {/* shelf */}
      <Box
        p={[0, s.y - 0.02, s.shelf.z]}
        s={[Math.abs(s.posts_x[0]) * 2 + 0.04, s.shelf.depth, 0.024]}
        color={LAMINATE}
        rough={0.55}
      />
      <Box
        p={[0, s.y - 0.02 - s.shelf.depth / 2 - 0.0015, s.shelf.z]}
        s={[Math.abs(s.posts_x[0]) * 2 + 0.043, 0.003, 0.025]}
        color="#5b5d60"
      />

      {/* bench luminaire under the top crossbar */}
      <group position={[0, s.y - 0.12, s.height - 0.03]}>
        <Box
          p={[0, 0, 0]}
          s={[1.2, 0.12, 0.035]}
          color="#d6d7d3"
          rough={0.4}
          metal={0.3}
          cast={false}
        />
        <mesh position={[0, 0, -0.0181]}>
          <planeGeometry args={[1.14, 0.09]} />
          <meshStandardMaterial
            color="#ffffff"
            emissive="#fff8ee"
            emissiveIntensity={3}
            side={THREE.DoubleSide}
          />
        </mesh>
        <rectAreaLight
          width={1.14}
          height={0.09}
          intensity={9}
          color="#fff8ee"
          position={[0, 0, -0.02]}
        />
        {/* support arms */}
        {[-0.55, 0.55].map((x) => (
          <Box
            key={x}
            p={[x, 0.07, 0.01]}
            s={[0.02, 0.1, 0.012]}
            {...ALU}
            cast={false}
          />
        ))}
      </group>

      <IronCable obstacles={scene.obstacles} />
      {scene.obstacles.map((o) =>
        o.kind === "soldering_station" ? (
          <SolderingStation key={o.name} o={o} />
        ) : o.kind === "iron_stand" ? (
          <IronStand key={o.name} o={o} />
        ) : o.kind === "silicone_mat" ? (
          <SiliconeMat key={o.name} o={o} />
        ) : (
          <Box
            key={o.name}
            p={[o.pos[0], o.pos[1], o.size[2] / 2]}
            s={o.size as V3}
            color="#555"
          />
        ),
      )}
    </group>
  );
}
