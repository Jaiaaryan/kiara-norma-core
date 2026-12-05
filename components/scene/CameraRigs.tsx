"use client";
// Simulated top camera (the bench's only camera). Rendered offscreen for captures (vision pipeline) and the live preview.
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import {
  CAMERA_ROLES,
  previewCanvases,
  registerVirtual,
} from "@/lib/cameras";
import { usePresentation } from "@/lib/presentation";
import { useBench, useSettings } from "@/lib/store";
import { lookQuat, v3 } from "@/lib/three-utils";
import type { CameraRole, SceneMeta } from "@/lib/types";

interface Req {
  role: CameraRole;
  w: number;
  h: number;
  resolve: (s: string) => void;
  reject: (e: Error) => void;
}

type Targets = {
  hdr: THREE.WebGLRenderTarget;
  ldr: THREE.WebGLRenderTarget;
  buf: Uint8Array;
  img: ImageData;
  canvas: HTMLCanvasElement;
};
const targetCache = new Map<string, Targets>();
function targets(w: number, h: number): Targets {
  const k = `${w}x${h}`;
  let t = targetCache.get(k);
  if (!t) {
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    t = {
      hdr: new THREE.WebGLRenderTarget(w, h, {
        type: THREE.HalfFloatType,
        samples: 4,
      }),
      ldr: new THREE.WebGLRenderTarget(w, h, { type: THREE.UnsignedByteType }),
      buf: new Uint8Array(w * h * 4),
      img: new ImageData(w, h),
      canvas,
    };
    targetCache.set(k, t);
  }
  return t;
}

export function CameraRigs({ scene }: { scene: SceneMeta }) {
  const { gl, scene: world } = useThree();
  const roles = useMemo(
    () => CAMERA_ROLES.filter((r) => scene.cameras[r]),
    [scene],
  );
  const cams = useMemo(() => {
    const m = {} as Record<CameraRole, THREE.PerspectiveCamera>;
    for (const r of roles) {
      const c = scene.cameras[r];
      const cam = new THREE.PerspectiveCamera(
        c.fovy_deg,
        c.resolution[0] / c.resolution[1],
        0.008,
        12,
      );
      cam.layers.set(0);
      m[r] = cam;
    }
    return m;
  }, [roles, scene]);
  const queue = useRef<Req[]>([]);
  const output = useMemo(() => new OutputPass(), []);
  const lastPreview = useRef(0);
  const rr = useRef(0);
  // static camera poses (MuJoCo frame; the cameras live inside the rotated root group)
  useEffect(() => {
    for (const r of roles) {
      const c = scene.cameras[r];
      const { q } = lookQuat(
        v3(c.look_at).sub(v3(c.pos)),
        v3(c.up ?? [0, 0, 1]),
      );
      cams[r].position.copy(v3(c.pos));
      cams[r].quaternion.copy(q);
    }
  }, [roles, scene, cams]);

  const render = (role: CameraRole, w: number, h: number) => {
    const cam = cams[role];
    cam.aspect = w / h;
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld(true);
    const t = targets(w, h);
    const prevTarget = gl.getRenderTarget();
    gl.setRenderTarget(t.hdr);
    gl.clear();
    gl.render(world, cam);
    const prevTM = gl.toneMapping;
    gl.toneMapping = THREE.AgXToneMapping;
    output.render(gl, t.ldr, t.hdr, 0, false);
    gl.toneMapping = prevTM;
    gl.setRenderTarget(prevTarget);
    gl.readRenderTargetPixels(t.ldr, 0, 0, w, h, t.buf);
    // flip vertically into ImageData
    const row = w * 4;
    for (let y = 0; y < h; y++)
      t.img.data.set(t.buf.subarray((h - 1 - y) * row, (h - y) * row), y * row);
    return t;
  };

  useEffect(() => {
    registerVirtual({
      capture: (role, w, h) =>
        new Promise<string>((resolve, reject) => {
          if (!cams[role])
            return reject(new Error(`camera ${role} not in scene`));
          queue.current.push({ role, w, h, resolve, reject });
        }),
    });
    return () => registerVirtual(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cams]);

  useFrame(() => {
    // one capture per frame
    const req = queue.current.shift();
    if (req) {
      try {
        const t = render(req.role, req.w, req.h);
        t.canvas.getContext("2d")!.putImageData(t.img, 0, 0);
        req.resolve(t.canvas.toDataURL("image/jpeg", 0.92));
      } catch (e) {
        req.reject(e as Error);
      }
      return;
    }
    // Preview reads back GPU pixels. Keep capture requests full resolution and limit preview work.
    const st = useBench.getState();
    if (
      usePresentation.getState().active ||
      !useSettings.getState().camPreviews ||
      st.state?.mode === "real"
    )
      return;
    const now = performance.now();
    if (now - lastPreview.current < 140) return;
    const active = roles.filter(
      (r) =>
        previewCanvases.has(r) && useSettings.getState().cameras[r].enabled,
    );
    if (!active.length) return;
    lastPreview.current = now;
    const role = active[rr.current++ % active.length];
    const cv = previewCanvases.get(role)!;
    const t = render(role, cv.width, cv.height);
    cv.getContext("2d")!.putImageData(t.img, 0, 0);
  });

  return (
    <group>
      {roles.map((r) => (
        <primitive key={`cam-${r}`} object={cams[r]} />
      ))}
    </group>
  );
}
