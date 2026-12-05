"use client";
import * as THREE from "three";
import { mergeVertices, toCreasedNormals } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Quat, Vec3 } from "./types";

/** MuJoCo quat [w,x,y,z] -> three Quaternion */
export const mjQuat = (q: Quat | number[]) => new THREE.Quaternion(q[1], q[2], q[3], q[0]);
export const v3 = (p: Vec3 | number[]) => new THREE.Vector3(p[0], p[1], p[2]);
export const deg = (d: number) => (d * Math.PI) / 180;

/** Rotation about z (MuJoCo frames are z-up; the whole scene lives in a root group rotated -90deg about X). */
export const yawQ = (deg_: number) => new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), deg(deg_));

/** Three primitives are Y-up; this rotates Y onto Z (for cylinders/capsules along z). */
export const Y_TO_Z: [number, number, number] = [Math.PI / 2, 0, 0];

/** Camera orientation for three (looks down -Z, up +Y) from a MuJoCo-frame forward + up. */
export function lookQuat(forward: THREE.Vector3, upHint: THREE.Vector3) {
  const f = forward.clone().normalize();
  const r = new THREE.Vector3().crossVectors(f, upHint).normalize();
  if (r.lengthSq() < 1e-8) r.set(1, 0, 0);
  const u = new THREE.Vector3().crossVectors(r, f).normalize();
  const m = new THREE.Matrix4().makeBasis(r, u, f.clone().negate());
  return { q: new THREE.Quaternion().setFromRotationMatrix(m), r, u, f };
}

const geomCache = new Map<string, THREE.BufferGeometry>();
/** Smooth-shaded copy of an STL geometry (keeps hard edges). */
export function smoothStl(url: string, g: THREE.BufferGeometry) {
  let out = geomCache.get(url);
  if (!out) {
    const base = g.clone();
    base.deleteAttribute("normal");
    out = toCreasedNormals(mergeVertices(base, 1e-4), deg(35));
    out.computeBoundingSphere();
    geomCache.set(url, out);
  }
  return out;
}

export function hexToRgb(hex: string) {
  return new THREE.Color(hex);
}

/** Tiny deterministic PRNG (mulberry32). */
export function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
export const hashStr = (s: string) => [...s].reduce((h, c) => (Math.imul(h, 31) + c.charCodeAt(0)) | 0, 7);

/** Canvas texture helper. */
export function canvasTexture(w: number, h: number, draw: (ctx: CanvasRenderingContext2D) => void, srgb = true) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d")!;
  draw(ctx);
  const t = new THREE.CanvasTexture(c);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}
