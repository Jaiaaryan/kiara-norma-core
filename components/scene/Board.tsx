"use client";
// Fixture plate with ArUco markers + procedural photoreal PCB (soldermask/silk/copper texture + 3D parts).
import { useTexture } from "@react-three/drei";
import { RoundedBox } from "./RoundedBox";
import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { setHoverCursor } from "@/lib/cursor";
import { placeBoard, PULL_MM, PUSH_MM } from "@/lib/nudge";
import { poses, SIM_URL } from "@/lib/sim";
import { STEPS, usePresentation } from "@/lib/presentation";
import { useBench } from "@/lib/store";
import { canvasTexture, deg, hashStr, rng, Y_TO_Z } from "@/lib/three-utils";
import type { BoardComponent, BoardMeta, BoardPad, SceneMeta } from "@/lib/types";

const MM = 0.001;
const finishColor = (f: string) => (f === "hasl" ? "#c9ccd1" : "#d8b45a");
/** Components with z0 < 0 (mm, relative to the board top) belong to the stack underneath, e.g. the Pi under a HAT. */
const under = (k: BoardComponent) => ((k.z0 as number) ?? 0) < 0;

// --------------------------------------------------------------------------------------- texture
// One texture per board object (the presentation swaps between the same recorded boards; prewarmBoard builds them
// at load). Drawing it is slow: Chrome rasterises the canvas lazily on upload, which froze board swaps for seconds.
const boardTexCache = new WeakMap<BoardMeta, THREE.Texture>();
export function boardTexture(b: BoardMeta) {
  let t = boardTexCache.get(b);
  if (!t) boardTexCache.set(b, (t = drawBoardTexture(b)));
  return t;
}

function drawBoardTexture(b: BoardMeta) {
  const s = 16; // px per mm
  const [W, H] = b.size;
  const R = rng(hashStr(b.id));
  const cu = finishColor(b.finish);
  return canvasTexture(Math.round(W * s), Math.round(H * s), (c) => {
    const X = (x: number) => x * s;
    const Y = (y: number) => (H - y) * s;
    const mask = new THREE.Color(b.soldermask);
    c.fillStyle = b.soldermask;
    c.fillRect(0, 0, W * s, H * s);
    // subtle mottling: low frequency, so it is drawn at 2 px/mm and scaled up (900 big alpha circles at full
    // resolution were the expensive part of the whole texture)
    const ms = 2;
    const mc = document.createElement("canvas");
    mc.width = Math.ceil(W * ms);
    mc.height = Math.ceil(H * ms);
    const m = mc.getContext("2d")!;
    for (let i = 0; i < 900; i++) {
      m.fillStyle = `rgba(${R() > 0.5 ? "255,255,255" : "0,0,0"},${0.015 + R() * 0.02})`;
      const r = (1 + R() * 6) * ms;
      m.beginPath();
      m.arc(R() * W * ms, R() * H * ms, r, 0, Math.PI * 2);
      m.fill();
    }
    c.imageSmoothingQuality = "high";
    c.drawImage(mc, 0, 0, W * s, H * s);
    // copper traces under the mask (slightly lighter)
    const lighter = mask.clone().offsetHSL(0, 0.04, 0.07).getStyle();
    c.strokeStyle = lighter;
    c.lineCap = "round";
    c.lineJoin = "round";
    const anchors = b.components.filter((k) => k.type !== "mounting_hole" && !under(k)).map((k) => k.pos);
    for (let i = 0; i < 70; i++) {
      const a = anchors[Math.floor(R() * anchors.length)];
      const z = anchors[Math.floor(R() * anchors.length)];
      if (!a || !z) continue;
      c.lineWidth = (0.25 + R() * 0.45) * s;
      c.beginPath();
      const ax = a[0] + (R() - 0.5) * 4,
        ay = a[1] + (R() - 0.5) * 4;
      const zx = z[0] + (R() - 0.5) * 4,
        zy = z[1] + (R() - 0.5) * 4;
      c.moveTo(X(ax), Y(ay));
      const dx = zx - ax,
        dy = zy - ay;
      const diag = Math.min(Math.abs(dx), Math.abs(dy));
      const mx = ax + Math.sign(dx) * diag,
        my = ay + Math.sign(dy) * diag;
      if (R() > 0.5) {
        c.lineTo(X(mx), Y(my));
        c.lineTo(X(zx), Y(zy));
      } else {
        c.lineTo(X(zx - Math.sign(dx) * diag), Y(ay));
        c.lineTo(X(zx), Y(zy));
      }
      c.stroke();
    }
    // vias
    for (let i = 0; i < 60; i++) {
      const x = 3 + R() * (W - 6),
        y = 3 + R() * (H - 6);
      c.fillStyle = lighter;
      c.beginPath();
      c.arc(X(x), Y(y), 0.45 * s, 0, Math.PI * 2);
      c.fill();
      c.fillStyle = "#1a1a1a";
      c.beginPath();
      c.arc(X(x), Y(y), 0.18 * s, 0, Math.PI * 2);
      c.fill();
    }

    const ring = (x: number, y: number, ro: number, ri: number) => {
      c.fillStyle = cu;
      c.beginPath();
      c.arc(X(x), Y(y), ro * s, 0, Math.PI * 2);
      c.fill();
      if (ri > 0) {
        c.fillStyle = "#0c0c0c";
        c.beginPath();
        c.arc(X(x), Y(y), ri * s, 0, Math.PI * 2);
        c.fill();
      }
    };
    const inComp = (k: BoardComponent, fn: () => void) => {
      c.save();
      c.translate(X(k.pos[0]), Y(k.pos[1]));
      c.rotate(-deg(k.rot ?? 0));
      fn();
      c.restore();
    };
    const rectPad = (x: number, y: number, w: number, h: number) => {
      c.fillStyle = cu;
      c.fillRect((x - w / 2) * s, (-y - h / 2) * s, w * s, h * s);
    };

    // footprints
    for (const k of b.components) {
      const [w, l] = k.size ?? [0, 0];
      if (under(k)) continue; // part of the stack below the board (Raspberry Pi under a HAT)
      if (k.type === "mounting_hole") {
        const r = (k.radius as number) ?? 1.6;
        ring(k.pos[0], k.pos[1], r + 1.0, r);
        continue;
      }
      inComp(k, () => {
        c.strokeStyle = b.silk;
        c.lineWidth = 0.15 * s;
        if (k.type === "smd") {
          rectPad(-w / 2, 0, w * 0.4, l * 1.15);
          rectPad(w / 2, 0, w * 0.4, l * 1.15);
        } else if (k.type === "ic") {
          const n = (k.pins as number) ?? 8;
          const style = k.style as string;
          if (style === "dip") {
            const per = n / 2;
            for (let i = 0; i < per; i++) {
              const x = -((per - 1) * 2.54) / 2 + i * 2.54;
              for (const sy of [-1, 1]) {
                c.save();
                c.translate(x * s, (-sy * 3.81) * s);
                c.fillStyle = cu;
                c.beginPath();
                c.arc(0, 0, 0.8 * s, 0, Math.PI * 2);
                c.fill();
                c.fillStyle = "#111";
                c.beginPath();
                c.arc(0, 0, 0.4 * s, 0, Math.PI * 2);
                c.fill();
                c.restore();
              }
            }
          } else if (style !== "qfn" && style !== "lga") {
            const per = Math.max(1, Math.ceil(n / 2));
            const pitch = Math.min(1.27, (w - 0.6) / Math.max(1, per - 1));
            for (let i = 0; i < per; i++) {
              const x = -((per - 1) * pitch) / 2 + i * pitch;
              rectPad(x, -l / 2 - 0.6, pitch * 0.55, 1.2);
              if (style !== "sot223" && style !== "sma") rectPad(x, l / 2 + 0.6, pitch * 0.55, 1.2);
            }
            if (style === "sot223") rectPad(0, l / 2 + 0.9, w * 0.5, 1.6);
          } else {
            const per = Math.max(2, Math.round(n / 4));
            for (let side = 0; side < 4; side++) {
              for (let i = 0; i < per; i++) {
                const t = -w / 2 + ((i + 0.5) * w) / per;
                const [px, py] = [
                  [t, -l / 2],
                  [l / 2, t],
                  [t, l / 2],
                  [-l / 2, t],
                ][side];
                rectPad(px, py, side % 2 ? 0.5 : 0.25, side % 2 ? 0.25 : 0.5);
              }
            }
          }
          c.strokeRect((-w / 2 - 0.4) * s, (-l / 2 - 0.4) * s, (w + 0.8) * s, (l + 0.8) * s);
          c.fillStyle = b.silk;
          c.beginPath();
          c.arc((-w / 2 - 0.9) * s, (l / 2 + 0.9) * s, 0.35 * s, 0, Math.PI * 2);
          c.fill();
        } else if (k.type === "cap_elec") {
          const r = (k.radius as number) ?? w / 2;
          c.beginPath();
          c.arc(0, 0, (r + 0.35) * s, 0, Math.PI * 2);
          c.stroke();
          c.fillStyle = b.silk;
          c.fillRect((-r - 0.3) * s, -r * 0.5 * s, 0.6 * s, r * s);
        } else if (k.type === "led" || k.type === "button" || k.type === "crystal" || k.type === "inductor") {
          c.strokeRect((-w / 2 - 0.3) * s, (-l / 2 - 0.3) * s, (w + 0.6) * s, (l + 0.6) * s);
          if (k.type !== "inductor") {
            rectPad(-w / 2, 0, Math.min(1, w * 0.3), l * 0.9);
            rectPad(w / 2, 0, Math.min(1, w * 0.3), l * 0.9);
          }
        } else if (k.type === "header" || k.type === "terminal_block") {
          c.strokeRect((-w / 2 - 0.25) * s, (-l / 2 - 0.25) * s, (w + 0.5) * s, (l + 0.5) * s);
        } else {
          c.strokeRect((-w / 2 - 0.25) * s, (-l / 2 - 0.25) * s, (w + 0.5) * s, (l + 0.5) * s);
        }
      });
      // reference designator
      if (k.type !== "header" && w > 1.2) {
        c.fillStyle = b.silk;
        c.font = `${1.1 * s}px "Geist Mono", monospace`;
        c.textAlign = "center";
        const [, l2] = k.size;
        c.fillText(k.ref, X(k.pos[0]), Y(k.pos[1] + Math.max(w, l2) / 2 + 0.9));
      }
    }
    // pads from the netlist (header holes, test points)
    for (const p of b.pads) {
      if (p.kind === "screw_terminal") continue; // the screw sits on top of the terminal block
      if (p.kind.startsWith("header")) ring(p.pos[0], p.pos[1], 0.85, 0.5);
      else if (p.kind === "testpoint_loop") {
        ring(p.pos[0] - 1.3, p.pos[1], 0.75, 0.35);
        ring(p.pos[0] + 1.3, p.pos[1], 0.75, 0.35);
      } else ring(p.pos[0], p.pos[1], p.r, 0);
    }
    // silkscreen texts
    c.fillStyle = b.silk;
    c.textAlign = "center";
    c.textBaseline = "middle";
    for (const t of b.silkscreen) {
      c.save();
      c.translate(X(t.pos[0]), Y(t.pos[1]));
      c.rotate(-deg(t.rot ?? 0));
      c.font = `bold ${t.size * s}px "Geist", Arial, sans-serif`;
      c.fillText(t.text, 0, 0);
      c.restore();
    }
    // board outline
    c.strokeStyle = "rgba(255,255,255,0.25)";
    c.lineWidth = 0.2 * s;
    c.strokeRect(0, 0, W * s, H * s);
  });
}

const labelCache = new Map<string, THREE.Texture>();
function labelTexture(text: string, w: number, l: number, body = "#161616", ink = "#cfcfcf") {
  const key = `${text}|${w}|${l}|${body}`;
  let t = labelCache.get(key);
  if (!t) {
    const s = 40;
    t = canvasTexture(Math.max(8, Math.round(w * s)), Math.max(8, Math.round(l * s)), (c) => {
      c.fillStyle = body;
      c.fillRect(0, 0, w * s, l * s);
      c.fillStyle = ink;
      c.textAlign = "center";
      c.textBaseline = "middle";
      const fs = Math.min(l * 0.32, (w * 1.4) / Math.max(4, text.length)) * s;
      c.font = `${fs}px "Geist Mono", monospace`;
      c.fillText(text, (w * s) / 2, (l * s) / 2);
      c.fillStyle = "rgba(255,255,255,0.18)";
      c.beginPath();
      c.arc(0.12 * w * s, 0.8 * l * s, Math.min(w, l) * 0.06 * s, 0, Math.PI * 2);
      c.fill();
    });
    labelCache.set(key, t);
  }
  return t;
}

// --------------------------------------------------------------------------------------- parts
const M = {
  plastic: new THREE.MeshStandardMaterial({ color: "#2a2a2b", roughness: 0.6 }),
  epoxy: new THREE.MeshStandardMaterial({ color: "#1a1a1b", roughness: 0.45 }),
  metal: new THREE.MeshStandardMaterial({ color: "#d3d6da", metalness: 0.95, roughness: 0.22 }),
  gold: new THREE.MeshStandardMaterial({ color: "#e0b85a", metalness: 1, roughness: 0.25 }),
  tin: new THREE.MeshStandardMaterial({ color: "#c5c9ce", metalness: 0.9, roughness: 0.3 }),
  hole: new THREE.MeshStandardMaterial({ color: "#020202", roughness: 1 }),
  ceramic: new THREE.MeshStandardMaterial({ color: "#b39a72", roughness: 0.5 }),
};

function Part({ k, b, pads }: { k: BoardComponent; b: BoardMeta; pads: BoardPad[] }) {
  const [w, l, h] = (k.size ?? [1, 1, 1]).map((v) => v * MM) as [number, number, number];
  const pos: [number, number, number] = [k.pos[0] * MM - (b.size[0] * MM) / 2, k.pos[1] * MM - (b.size[1] * MM) / 2, ((k.z0 as number) ?? 0) * MM];
  const rot: [number, number, number] = [0, 0, deg(k.rot ?? 0)];
  const color = (k.color as string) ?? "#1b1b1b";
  const label = (k.label as string) ?? "";
  // parts tied to an output of the program on the board (relay LEDs): follow the DUT state of the twin
  const channelOn = useBench((st) => {
    const [grp, name] = String(k.channel ?? "").split(".");
    return grp === "relay" ? Boolean(st.state?.dut?.relay?.[name as "one" | "two" | "three"]) : false;
  });

  switch (k.type) {
    case "header": {
      const male = k.gender === "male";
      const bodyH = male ? 2.5 * MM : h;
      return (
        <group>
          <mesh position={[pos[0], pos[1], bodyH / 2]} rotation={rot} material={M.plastic} castShadow receiveShadow>
            <boxGeometry args={[w, l, bodyH]} />
          </mesh>
          {pads.map((p) => {
            const px = p.pos[0] * MM - (b.size[0] * MM) / 2,
              py = p.pos[1] * MM - (b.size[1] * MM) / 2;
            return male ? (
              <mesh key={p.id} position={[px, py, (p.z * MM) / 2]} material={M.gold} castShadow>
                <boxGeometry args={[0.64 * MM, 0.64 * MM, p.z * MM]} />
              </mesh>
            ) : (
              <mesh key={p.id} position={[px, py, h + 0.00002]} material={M.hole}>
                <boxGeometry args={[1.15 * MM, 1.15 * MM, 0.00002]} />
              </mesh>
            );
          })}
        </group>
      );
    }
    case "cap_elec": {
      const r = ((k.radius as number) ?? k.size[0] / 2) * MM;
      const ch = ((k.height as number) ?? k.size[2]) * MM;
      return (
        <group position={pos} rotation={rot}>
          <mesh position={[0, 0, ch / 2]} rotation={Y_TO_Z} castShadow receiveShadow>
            <cylinderGeometry args={[r, r, ch, 32]} />
            <meshStandardMaterial color={color} roughness={0.35} />
          </mesh>
          <mesh position={[-r * 0.98, 0, ch / 2]} rotation={Y_TO_Z}>
            <boxGeometry args={[r * 0.12, ch * 0.92, r * 0.55]} />
            <meshStandardMaterial color="#d9dde3" roughness={0.4} />
          </mesh>
          <mesh position={[0, 0, ch + 0.00001]} material={M.metal}>
            <cylinderGeometry args={[r * 0.88, r * 0.88, 0.00002, 32]} />
          </mesh>
          <mesh position={[0, 0, ch + 0.00003]} rotation={[0, 0, Math.PI / 4]} material={M.hole}>
            <boxGeometry args={[r * 1.4, r * 0.06, 0.00002]} />
          </mesh>
          <mesh position={[0, 0, ch + 0.00003]} rotation={[0, 0, -Math.PI / 4]} material={M.hole}>
            <boxGeometry args={[r * 1.4, r * 0.06, 0.00002]} />
          </mesh>
        </group>
      );
    }
    case "ic":
    case "module": {
      const style = (k.style as string) ?? (k.type === "module" ? "module" : "soic");
      const n = (k.pins as number) ?? 8;
      if (style === "module") {
        return (
          <group position={pos} rotation={rot}>
            <mesh position={[0, 0, 0.4 * MM]} castShadow>
              <boxGeometry args={[w, l, 0.8 * MM]} />
              <meshStandardMaterial color="#1c2a3a" roughness={0.5} />
            </mesh>
            <mesh position={[-w * 0.12, 0, 0.8 * MM + (h - 0.8 * MM) / 2]} material={M.metal} castShadow>
              <boxGeometry args={[w * 0.72, l * 0.9, h - 0.8 * MM]} />
            </mesh>
            <mesh position={[-w * 0.12, 0, h + 0.00001]}>
              <planeGeometry args={[w * 0.66, l * 0.8]} />
              <meshStandardMaterial map={labelTexture(label, k.size[0] * 0.66, k.size[1] * 0.8, "#c9ccd1", "#2a2a2a")} metalness={0.7} roughness={0.3} />
            </mesh>
          </group>
        );
      }
      const bodyZ0 = style === "dip" ? 0.6 * MM : 0.1 * MM;
      const legs: [number, number][] = [];
      if (style === "dip" || style === "soic" || style === "sot23" || style === "sot223" || style === "sma") {
        const per = style === "sot223" ? 3 : style === "sma" ? 1 : Math.ceil(n / 2);
        const pitch = style === "dip" ? 2.54 * MM : Math.min(1.27 * MM, (w - 0.6 * MM) / Math.max(1, per - 1));
        for (let i = 0; i < per; i++) {
          const x = -((per - 1) * pitch) / 2 + i * pitch;
          legs.push([x, -1]);
          if (style !== "sot223" && style !== "sma") legs.push([x, 1]);
        }
      }
      const legLen = style === "dip" ? 1.0 * MM : 0.7 * MM;
      return (
        <group position={pos} rotation={rot}>
          <mesh position={[0, 0, bodyZ0 + (h - bodyZ0) / 2]} material={M.epoxy} castShadow receiveShadow>
            <boxGeometry args={[w, l, h - bodyZ0]} />
          </mesh>
          <mesh position={[0, 0, h + 0.00001]}>
            <planeGeometry args={[w * 0.96, l * 0.96]} />
            <meshStandardMaterial map={labelTexture(label, k.size[0] * 0.96, k.size[1] * 0.96)} roughness={0.5} />
          </mesh>
          {legs.map(([x, side], i) => (
            <mesh key={i} position={[x, side * (l / 2 + legLen / 2), style === "dip" ? 0.9 * MM : 0.25 * MM]} material={M.tin} castShadow>
              <boxGeometry args={[style === "dip" ? 0.5 * MM : 0.4 * MM, legLen, style === "dip" ? 1.8 * MM : 0.25 * MM]} />
            </mesh>
          ))}
          {style === "sot223" && (
            <mesh position={[0, l / 2 + 0.5 * MM, 0.25 * MM]} material={M.tin}>
              <boxGeometry args={[w * 0.5, 1.0 * MM, 0.25 * MM]} />
            </mesh>
          )}
        </group>
      );
    }
    case "usb_b":
    case "usb_c":
      return (
        <group position={pos} rotation={rot}>
          <RoundedBox args={[w, l, h]} radius={k.type === "usb_c" ? Math.min(l, h) * 0.3 : 0.0004} position={[0, 0, h / 2]} material={M.metal} castShadow />
          <mesh position={[-w / 2 - 0.00005, 0, h / 2]} rotation={[0, -Math.PI / 2, 0]} material={M.hole}>
            <planeGeometry args={[l * 0.7, h * 0.65]} />
          </mesh>
        </group>
      );
    case "barrel_jack":
      return (
        <group position={pos} rotation={rot}>
          <mesh position={[0, 0, h / 2]} material={M.plastic} castShadow>
            <boxGeometry args={[w, l, h]} />
          </mesh>
          <mesh position={[-w / 2 - 0.00005, 0, h * 0.55]} rotation={[0, 0, Math.PI / 2]} material={M.hole}>
            <cylinderGeometry args={[h * 0.3, h * 0.3, 0.0001, 24]} />
          </mesh>
        </group>
      );
    case "terminal_block":
      return (
        <group position={pos} rotation={rot}>
          <mesh position={[0, 0, h / 2]} castShadow>
            <boxGeometry args={[w, l, h]} />
            <meshStandardMaterial color={color} roughness={0.5} />
          </mesh>
          {Array.from({ length: (k.pins as number) ?? 2 }).map((_, i, arr) => {
            const x = -w / 2 + ((i + 0.5) * w) / arr.length;
            return (
              <mesh key={i} position={[x, 0, h + 0.0002]} rotation={Y_TO_Z} material={M.tin}>
                <cylinderGeometry args={[1.4 * MM, 1.4 * MM, 0.4 * MM, 20]} />
              </mesh>
            );
          })}
        </group>
      );
    case "inductor":
      return (
        <group position={pos} rotation={rot}>
          <RoundedBox args={[w, l, h]} radius={0.0008} position={[0, 0, h / 2]} castShadow>
            <meshStandardMaterial color="#2b2b2d" roughness={0.75} />
          </RoundedBox>
          <mesh position={[0, 0, h + 0.00001]}>
            <planeGeometry args={[w * 0.7, l * 0.7]} />
            <meshStandardMaterial map={labelTexture(label, k.size[0] * 0.7, k.size[1] * 0.7, "#2b2b2d", "#bdbdbd")} roughness={0.7} />
          </mesh>
        </group>
      );
    case "crystal":
      return (
        <group position={pos} rotation={rot}>
          <RoundedBox args={[w, l, h]} radius={Math.min(l, h) * 0.45} position={[0, 0, h / 2]} material={M.metal} castShadow />
        </group>
      );
    case "button":
      return (
        <group position={pos} rotation={rot}>
          <mesh position={[0, 0, h * 0.3]} material={M.plastic} castShadow>
            <boxGeometry args={[w, l, h * 0.6]} />
          </mesh>
          <mesh position={[0, 0, h * 0.6 + h * 0.2]} rotation={Y_TO_Z} castShadow>
            <cylinderGeometry args={[Math.min(w, l) * 0.3, Math.min(w, l) * 0.3, h * 0.4, 24]} />
            <meshStandardMaterial color="#3b3b3e" roughness={0.6} />
          </mesh>
        </group>
      );
    case "led": {
      const lit = Boolean(k.lit) || channelOn;
      return (
        <group position={pos} rotation={rot}>
          <mesh position={[0, 0, h / 2]}>
            <boxGeometry args={[w * 0.6, l, h]} />
            <meshStandardMaterial
              color={color}
              emissive={color}
              emissiveIntensity={lit ? 6 : 0.05}
              roughness={0.2}
              transparent
              opacity={0.92}
            />
          </mesh>
          {[-1, 1].map((sx) => (
            <mesh key={sx} position={[(sx * w) / 2.6, 0, h / 3]} material={M.tin}>
              <boxGeometry args={[w * 0.18, l, (h * 2) / 3]} />
            </mesh>
          ))}
          {/* no pointLight here: mounting one changes the light count, which recompiles every shader in the scene
              (seconds of freeze on each LED toggle / board swap). The emissive + bloom carry the glow. */}
        </group>
      );
    }
    case "smd":
      return (
        <group position={pos} rotation={rot}>
          <mesh position={[0, 0, h / 2]} castShadow>
            <boxGeometry args={[w * 0.7, l, h]} />
            <meshStandardMaterial color={color} roughness={0.5} />
          </mesh>
          {[-1, 1].map((sx) => (
            <mesh key={sx} position={[(sx * w * 0.42), 0, h / 2]} material={M.tin}>
              <boxGeometry args={[w * 0.16, l * 1.01, h * 1.01]} />
            </mesh>
          ))}
        </group>
      );
    case "testpoint":
      return null; // drawn from pads
    case "relay": // placeholder: cream signal relay with a printed top
      return (
        <group position={pos} rotation={rot}>
          <mesh position={[0, 0, h / 2]} castShadow>
            <boxGeometry args={[w, l, h]} />
            <meshStandardMaterial color={color} roughness={0.45} />
          </mesh>
          <mesh position={[0, 0, h + 0.00005]}>
            <planeGeometry args={[w * 0.8, l * 0.5]} />
            <meshStandardMaterial color="#b9b29c" roughness={0.6} />
          </mesh>
        </group>
      );
    default:
      return h > 0 ? (
        <mesh position={[pos[0], pos[1], pos[2] + h / 2]} rotation={rot} castShadow>
          <boxGeometry args={[w, l, h]} />
          <meshStandardMaterial color={color} roughness={0.5} />
        </mesh>
      ) : null;
  }
}

function TestLoop({ p, b, color }: { p: BoardPad; b: BoardMeta; color: string }) {
  const geo = useMemo(() => {
    const r = 1.3 * MM;
    const top = p.z * MM - 0.3 * MM;
    const pts: THREE.Vector3[] = [];
    pts.push(new THREE.Vector3(-r, 0, 0), new THREE.Vector3(-r, 0, top - r));
    for (let i = 0; i <= 16; i++) {
      const a = Math.PI - (i / 16) * Math.PI;
      pts.push(new THREE.Vector3(Math.cos(a) * r, 0, top - r + Math.sin(a) * r));
    }
    pts.push(new THREE.Vector3(r, 0, top - r), new THREE.Vector3(r, 0, 0));
    return new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts, false, "catmullrom", 0.1), 64, 0.3 * MM, 8);
  }, [p.z]);
  return (
    <mesh geometry={geo} position={[p.pos[0] * MM - (b.size[0] * MM) / 2, p.pos[1] * MM - (b.size[1] * MM) / 2, 0]} castShadow>
      <meshStandardMaterial color={color} metalness={0.6} roughness={0.3} />
    </mesh>
  );
}

function Pcb({ b }: { b: BoardMeta }) {
  const tex = useMemo(() => boardTexture(b), [b]);
  const [W, H] = [b.size[0] * MM, b.size[1] * MM];
  const t = b.thickness * MM;
  const padsByRef = useMemo(() => {
    const m: Record<string, BoardPad[]> = {};
    for (const p of b.pads) (m[p.ref] ??= []).push(p);
    return m;
  }, [b]);
  const tpColor = useMemo(() => {
    const m: Record<string, string> = {};
    for (const k of b.components) if (k.type === "testpoint") m[k.ref] = (k.color as string) ?? "#c9c9c9";
    return m;
  }, [b]);
  const onClick = (e: ThreeEvent<MouseEvent>) => {
    if (useBench.getState().page !== "manual" || e.delta > 4) return;
    if (e.altKey || e.ctrlKey) return; // Alt/Ctrl+click = push / pull the board (handled on the board group)
    e.stopPropagation();
    let fixture: THREE.Object3D | null = e.object;
    while (fixture && !fixture.userData.fixture) fixture = fixture.parent;
    if (!fixture) return;
    const p = fixture.worldToLocal(e.point.clone());
    useBench.setState({ manualTarget: { x_mm: +(p.x * 1000).toFixed(2), y_mm: +(p.y * 1000).toFixed(2) } });
  };
  return (
    <group>
      <mesh
        position={[0, 0, -t / 2]}
        castShadow
        receiveShadow
        onClick={onClick}
        onPointerMove={() => setHoverCursor(useBench.getState().page === "manual" ? "crosshair" : null)}
        onPointerOut={() => setHoverCursor(null)}
      >
        <boxGeometry args={[W, H, t]} />
        <meshStandardMaterial attach="material-0" color="#cbbf93" roughness={0.7} />
        <meshStandardMaterial attach="material-1" color="#cbbf93" roughness={0.7} />
        <meshStandardMaterial attach="material-2" color="#cbbf93" roughness={0.7} />
        <meshStandardMaterial attach="material-3" color="#cbbf93" roughness={0.7} />
        <meshPhysicalMaterial attach="material-4" map={tex} roughness={0.38} clearcoat={0.6} clearcoatRoughness={0.25} />
        <meshStandardMaterial attach="material-5" color={b.soldermask} roughness={0.5} />
      </mesh>
      {b.components.map((k) => (
        <Part key={k.ref} k={k} b={b} pads={padsByRef[k.ref] ?? []} />
      ))}
      {b.pads
        .filter((p) => p.kind === "testpoint_loop")
        .map((p) => (
          <TestLoop key={p.id} p={p} b={b} color={tpColor[p.ref] ?? "#c9c9c9"} />
        ))}
    </group>
  );
}

// /api/aruco/<id>.png = 400 px marker + 66 px white quiet zone each side. The BLACK square must be exactly
// marker_size (that is what the PnP model assumes), so we show the marker plus 0.1 x size of quiet zone.
const ARUCO_PX = 400,
  ARUCO_BORDER = 66,
  SHOW = 1.2; // visible plane = 1.2 x marker size
function Marker({ id, center, size, z, rot = 0 }: { id: number; center: [number, number]; size: number; z: number; rot?: number }) {
  // the pitch (/present) runs without the sim server: markers recorded next to its scene
  const tex = useTexture(usePresentation.getState().active ? `/presentation/aruco/${id}.png` : `${SIM_URL}/api/aruco/${id}.png`);
  useMemo(() => {
    const full = (ARUCO_PX + 2 * ARUCO_BORDER) / ARUCO_PX; // texture width in marker sizes
    const rep = SHOW / full;
    tex.repeat.set(rep, rep);
    tex.offset.set((1 - rep) / 2, (1 - rep) / 2);
    tex.magFilter = THREE.NearestFilter;
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 8;
    tex.needsUpdate = true;
  }, [tex]);
  return (
    <mesh position={[center[0], center[1], z]} rotation={[0, 0, deg(rot)]} receiveShadow>
      <planeGeometry args={[size * SHOW, size * SHOW]} />
      <meshStandardMaterial map={tex} roughness={0.85} />
    </mesh>
  );
}

/** Desk calibration checkerboard (hackathon rig). The square at the (-x, +y) corner is black, as on the real sheet (checked against the top cam). */
function Checker({ c, z }: { c: NonNullable<SceneMeta["fixture"]["checker"]>; z: number }) {
  const [nx, ny] = c.squares;
  const tex = useMemo(() => {
    const px = 64;
    const t = canvasTexture(nx * px, ny * px, (g) => {
      g.fillStyle = "#fbfbf8";
      g.fillRect(0, 0, nx * px, ny * px);
      g.fillStyle = "#151515";
      for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) if ((i + j) % 2 === 0) g.fillRect(i * px, j * px, px, px);
    });
    t.magFilter = THREE.NearestFilter;
    return t;
  }, [nx, ny]);
  return (
    <mesh position={[c.center[0], c.center[1], z]} rotation={[0, 0, deg(c.rot_deg ?? 0)]} receiveShadow>
      <planeGeometry args={[nx * c.square, ny * c.square]} />
      <meshStandardMaterial map={tex} roughness={0.85} />
    </mesh>
  );
}

function BoardStack({ b, standoff }: { b: BoardMeta; standoff: number }) {
  return (
    <>
      <Pcb b={b} />
      {[-1, 1].map((sx) =>
        [-1, 1].map((sy) => (
          <mesh
            key={`${sx}${sy}`}
            position={[sx * ((b.size[0] * MM) / 2 - 0.004), sy * ((b.size[1] * MM) / 2 - 0.004), -(b.thickness + (b.stack_below ?? 0)) * MM - standoff / 2]}
            rotation={Y_TO_Z}
            castShadow
          >
            <cylinderGeometry args={[0.0028, 0.0028, standoff, 6]} />
            <meshStandardMaterial color="#c9a54a" metalness={0.9} roughness={0.3} />
          </mesh>
        )),
      )}
    </>
  );
}

/** Drops its children from 4 cm onto z with a small settle. */
function DropIn({ z, children }: { z: number; children: React.ReactNode }) {
  const g = useRef<THREE.Group>(null);
  const t0 = useRef(0);
  useFrame(() => {
    if (!g.current) return;
    const now = performance.now();
    if (!t0.current) t0.current = now;
    const k = Math.min(1, (now - t0.current) / 420);
    const c = 1.70158; // ease-out-back
    const e = 1 + (c + 1) * Math.pow(k - 1, 3) + c * Math.pow(k - 1, 2);
    g.current.position.z = z + 0.04 * (1 - e);
    g.current.rotation.z = (1 - e) * 0.25;
  });
  return <group ref={g} position={[0, 0, z + 0.04]}>{children}</group>;
}

export function BoardOnFixture({ scene }: { scene: SceneMeta }) {
  const fx = scene.fixture;
  const b = scene.board;
  const montage = usePresentation((s) => s.active && Boolean(STEPS[s.step]?.showcase));
  const fixtureRef = useRef<THREE.Group>(null);
  const boardRef = useRef<THREE.Group>(null);
  const [fw, fd, fh] = fx.size;
  useFrame(() => {
    const g = boardRef.current;
    const id = scene.pcb_body;
    if (!g || id == null || !poses.nbody || id >= poses.nbody) return;
    const x = poses.xpos[id * 3] - fx.pos[0],
      y = poses.xpos[id * 3 + 1] - fx.pos[1];
    const fa = -deg(fx.yaw_deg);
    g.position.set(x * Math.cos(fa) - y * Math.sin(fa), x * Math.sin(fa) + y * Math.cos(fa), b.top_z);
    const yaw = 2 * Math.atan2(poses.xquat[id * 4 + 3], poses.xquat[id * 4]); // pure yaw quaternion (w, x, y, z)
    g.rotation.set(0, 0, yaw + fa);
  });
  // Alt+click the board = push it away from the viewer, Shift+Alt+click = pull it slightly towards the viewer
  // (Ctrl instead of Alt: some Linux desktops grab Alt+click). Direction = view ray flattened onto the fixture plane.
  const onPush = (e: ThreeEvent<MouseEvent>) => {
    const f = fixtureRef.current,
      g = boardRef.current;
    if (!(e.altKey || e.ctrlKey) || e.delta > 4 || !f || !g) return;
    e.stopPropagation();
    e.nativeEvent.preventDefault();
    const d = f.worldToLocal(e.point.clone().add(e.ray.direction)).sub(f.worldToLocal(e.point.clone()));
    d.z = 0;
    if (d.lengthSq() < 1e-12) d.set(0, 1, 0); // looking straight down: push = fixture +Y (away from the operator)
    d.normalize();
    const pull = e.shiftKey;
    const step = (pull ? -PULL_MM : PUSH_MM) / 1000;
    void placeBoard((g.position.x + d.x * step) * 1000, (g.position.y + d.y * step) * 1000, pull ? `pulled ${PULL_MM} mm` : `pushed ${PUSH_MM} mm`);
  };
  // board pose relative to the fixture frame
  const a = -deg(fx.yaw_deg);
  const dx = b.pose.pos[0] - fx.pos[0],
    dy = b.pose.pos[1] - fx.pos[1];
  const lx = dx * Math.cos(a) - dy * Math.sin(a),
    ly = dx * Math.sin(a) + dy * Math.cos(a);
  const plateTex = useMemo(
    () =>
      canvasTexture(1000, 800, (c) => {
        c.fillStyle = "#e9e9e5";
        c.fillRect(0, 0, 1000, 800);
        c.strokeStyle = "rgba(0,0,0,0.28)";
        c.fillStyle = "rgba(0,0,0,0.45)";
        c.font = "14px monospace";
        for (let mm = 0; mm <= 200; mm += 1) {
          const x = mm * 5;
          const len = mm % 10 === 0 ? 22 : mm % 5 === 0 ? 14 : 8;
          c.beginPath();
          c.moveTo(x, 800);
          c.lineTo(x, 800 - len);
          c.stroke();
          if (mm % 20 === 0 && mm > 0 && mm < 200) c.fillText(String(mm - 100), x - 10, 800 - 28);
        }
        for (let mm = 0; mm <= 160; mm += 1) {
          const y = mm * 5;
          const len = mm % 10 === 0 ? 22 : mm % 5 === 0 ? 14 : 8;
          c.beginPath();
          c.moveTo(0, y);
          c.lineTo(len, y);
          c.stroke();
        }
        c.font = "bold 18px monospace";
        c.fillText("PCB FIXTURE · ARUCO 4X4_50 · 0-1-2-3", 300, 30);
      }),
    [],
  );
  return (
    <group ref={fixtureRef} position={[fx.pos[0], fx.pos[1], 0]} rotation={[0, 0, deg(fx.yaw_deg)]} userData={{ fixture: true }}>
      <RoundedBox args={[fw, fd, fh]} radius={0.0015} position={[0, 0, fh / 2]} castShadow receiveShadow>
        <meshStandardMaterial color={fx.style === "baseboard" ? "#efefec" : "#e6e6e2"} roughness={0.7} />
      </RoundedBox>
      {fx.style === "baseboard" ? (
        // white-coated chipboard with taped A4 sheets (placeholder: plain pages under the markers)
        (fx.sheets ?? []).map((sh, i) => (
          <mesh key={i} position={[sh.center[0], sh.center[1], fh + 0.00004]} receiveShadow>
            <planeGeometry args={[sh.size[0], sh.size[1]]} />
            <meshStandardMaterial color="#fbfbf8" roughness={0.9} />
          </mesh>
        ))
      ) : (
        <mesh position={[0, 0, fh + 0.00005]} receiveShadow>
          <planeGeometry args={[fw - 0.002, fd - 0.002]} />
          <meshStandardMaterial map={plateTex} roughness={0.75} />
        </mesh>
      )}
      {fx.checker && <Checker c={fx.checker} z={fh + 0.00008} />}
      {fx.markers.map((m) => (
        <Marker key={m.id} id={m.id} center={m.center} size={m.size} rot={m.rot_deg ?? 0} z={fh + 0.0001} />
      ))}
      {/* board in fixture frame (follows the streamed PCB body: live top-camera tracking moves it) */}
      <group ref={boardRef} position={[lx, ly, b.top_z]} rotation={[0, 0, deg(b.pose.yaw_deg - fx.yaw_deg)]} onClick={onPush}>
        {montage ? (
          // presentation montage: each recorded board drops onto the fixture
          <DropIn key={b.id} z={0}>
            <BoardStack b={b} standoff={fx.standoff} />
          </DropIn>
        ) : (
          <BoardStack b={b} standoff={fx.standoff} />
        )}
      </group>
    </group>
  );
}

// ------------------------------------------------------------------------- other boards on the desk
// Boards the real top camera sees next to the DUT (topcam.py _track_extra): drawn at their measured pose, visual only
// (not in the physics model, no pads). Layout from /api/board/preview/<id>.
const previewCache = new Map<string, Promise<BoardMeta | null>>();
function loadPreview(id: string) {
  let p = previewCache.get(id);
  if (!p) {
    p = fetch(`${SIM_URL}/api/board/preview/${id}`)
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null);
    previewCache.set(id, p);
  }
  return p;
}

function ExtraBoard({ id, fx }: { id: string; fx: SceneMeta["fixture"] }) {
  const b = useBench((s) => s.state?.extra_boards?.find((e) => e.id === id));
  const [meta, setMeta] = useState<BoardMeta | null>(null);
  useEffect(() => {
    let live = true;
    void loadPreview(id).then((m) => live && setMeta(m));
    return () => {
      live = false;
    };
  }, [id]);
  if (!b || !meta) return null;
  const top = fx.size[2] + fx.standoff + ((meta.stack_below ?? 0) + meta.thickness) * MM;
  const full = { ...meta, top_z: top, pose: { pos: [0, 0, top], yaw_deg: 0 } } as BoardMeta;
  return (
    <group position={[b.cx_mm * MM, b.cy_mm * MM, top]} rotation={[0, 0, deg(b.yaw_deg)]}>
      <BoardStack b={full} standoff={fx.standoff} />
    </group>
  );
}

export function ExtraBoards({ scene }: { scene: SceneMeta }) {
  const ids = useBench((s) => (s.state?.extra_boards ?? []).map((e) => e.id).join(","));
  const fx = scene.fixture;
  if (!ids) return null;
  return (
    <group position={[fx.pos[0], fx.pos[1], 0]} rotation={[0, 0, deg(fx.yaw_deg)]}>
      {ids.split(",").map((id) => (
        <ExtraBoard key={id} id={id} fx={fx} />
      ))}
    </group>
  );
}
