"use client";
// ELABO-style test bench: table, ESD mat, aluminium superstructure with power panel + E-stop, shelf, lamp,
// soldering station, iron stand, silicone mat. MuJoCo frame (z up, table top at z = 0).
import { RoundedBox } from "@react-three/drei";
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
      {/* iron connector + cable stub */}
      <mesh
        position={[w * 0.3, -d / 2 - 0.01, h * 0.25]}
        rotation={[Math.PI / 2, 0, 0]}
        castShadow
      >
        <cylinderGeometry args={[0.008, 0.008, 0.02, 20]} />
        <meshStandardMaterial
          color="#bfc2c6"
          metalness={0.9}
          roughness={0.25}
        />
      </mesh>
    </group>
  );
}

function IronStand({ o }: { o: SceneMeta["obstacles"][number] }) {
  const [w, d, h] = o.size;
  const spiral = useMemo(() => {
    const pts: THREE.Vector3[] = [];
    for (let i = 0; i <= 160; i++) {
      const t = i / 160;
      const a = t * Math.PI * 2 * 9;
      const r = 0.012 + t * 0.012;
      pts.push(new THREE.Vector3(Math.cos(a) * r, Math.sin(a) * r, t * 0.085));
    }
    return new THREE.TubeGeometry(
      new THREE.CatmullRomCurve3(pts),
      400,
      0.0012,
      6,
    );
  }, []);
  return (
    <group position={[o.pos[0], o.pos[1], 0]} rotation={[0, 0, deg(o.yaw_deg)]}>
      <RoundedBox
        args={[w, d, 0.018]}
        radius={0.004}
        position={[0, 0, 0.009]}
        castShadow
        receiveShadow
      >
        <meshStandardMaterial color="#1d1e20" roughness={0.4} metalness={0.4} />
      </RoundedBox>
      {/* sponge tray */}
      <mesh position={[0, -d * 0.25, 0.022]} castShadow>
        <boxGeometry args={[w * 0.7, d * 0.35, 0.01]} />
        <meshStandardMaterial color="#e8c13a" roughness={0.95} />
      </mesh>
      {/* tilted spiral holder with iron */}
      <group position={[0, d * 0.18, 0.018]} rotation={[deg(-50), 0, 0]}>
        <mesh geometry={spiral} castShadow>
          <meshStandardMaterial
            color="#c9ccd0"
            metalness={0.9}
            roughness={0.25}
          />
        </mesh>
        <mesh position={[0, 0, 0.09]} rotation={Y_TO_Z} castShadow>
          <cylinderGeometry args={[0.011, 0.009, 0.1, 24]} />
          <meshStandardMaterial color="#2f5fa8" roughness={0.55} />
        </mesh>
        <mesh position={[0, 0, 0.02]} rotation={Y_TO_Z} castShadow>
          <cylinderGeometry args={[0.0035, 0.0012, 0.08, 16]} />
          <meshStandardMaterial
            color="#9ea3a8"
            metalness={0.95}
            roughness={0.2}
          />
        </mesh>
      </group>
    </group>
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
      {/* camera pole + base hidden in the twin (still a collision obstacle in the sim) */}
      {scene.obstacles
        .filter((o) => !o.name.startsWith("camera_pole"))
        .map((o) => (
          <group
            key={o.name}
            position={[o.pos[0], o.pos[1], 0]}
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
