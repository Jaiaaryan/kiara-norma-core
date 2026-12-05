"use client";
// Simulated cameras: overview (45deg front), gripper (on the follower), scope webcam, optional DMM webcam.
// Renders them offscreen for captures (vision pipeline) and live previews, plus their physical webcam models.
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import {
  CAMERA_ROLES,
  previewCanvases,
  registerVirtual,
  type CamPose,
} from "@/lib/cameras";
import { usePresentation } from "@/lib/presentation";
import { poses } from "@/lib/sim";
import { useBench, useSettings } from "@/lib/store";
import { lookQuat, v3 } from "@/lib/three-utils";
import type { CameraMeta, CameraRole, SceneMeta } from "@/lib/types";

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

// Webcam bodies + stands clutter the view and show up in other cams' renders; hidden.
const SHOW_CAM_MODELS = false;

function Webcam({ small = false }: { small?: boolean }) {
  // camera-local (three): looks down -Z, up +Y
  const s = small ? 0.5 : 1;
  return (
    <group>
      <mesh position={[0, 0, 0.016 * s]} castShadow>
        <boxGeometry args={[0.07 * s, 0.024 * s, 0.026 * s]} />
        <meshStandardMaterial color="#17181a" roughness={0.45} />
      </mesh>
      <mesh position={[0, 0, 0.0015]} rotation={[Math.PI / 2, 0, 0]}>
        <cylinderGeometry args={[0.007 * s, 0.008 * s, 0.003, 24]} />
        <meshStandardMaterial
          color="#0b0c10"
          roughness={0.05}
          metalness={0.4}
        />
      </mesh>
      <mesh position={[0.022 * s, 0.006 * s, 0.0025]}>
        <sphereGeometry args={[0.0012, 8, 6]} />
        <meshStandardMaterial
          color="#00ff66"
          emissive="#00ff66"
          emissiveIntensity={3}
        />
      </mesh>
    </group>
  );
}

function Rod({
  a,
  b,
  clamp = true,
}: {
  a: THREE.Vector3;
  b: THREE.Vector3;
  clamp?: boolean;
}) {
  const mid = a.clone().add(b).multiplyScalar(0.5);
  const dir = b.clone().sub(a);
  const q = new THREE.Quaternion().setFromUnitVectors(
    new THREE.Vector3(0, 1, 0),
    dir.clone().normalize(),
  );
  return (
    <group>
      <mesh position={mid} quaternion={q} castShadow>
        <cylinderGeometry args={[0.004, 0.004, dir.length(), 12]} />
        <meshStandardMaterial color="#2a2b2e" roughness={0.5} metalness={0.4} />
      </mesh>
      {clamp && (
        <mesh position={a} castShadow>
          <boxGeometry args={[0.025, 0.025, 0.018]} />
          <meshStandardMaterial
            color="#202124"
            roughness={0.5}
            metalness={0.3}
          />
        </mesh>
      )}
    </group>
  );
}

/** Mount hardware: overview = clamp on the table front edge + vertical pole + short arm; others hang from the shelf. */
function Mount({ role, c }: { role: CameraRole; c: CameraMeta }) {
  const p = v3(c.pos!);
  if (role === "overview") {
    // floor tripod BEHIND the camera (it looks towards +y), so the camera never sees its own stand
    const base = new THREE.Vector3(p.x, p.y - 0.07, -0.75);
    const top = new THREE.Vector3(p.x, p.y - 0.07, p.z + 0.02);
    return (
      <>
        <Rod a={base} b={top} />
        <Rod
          a={top}
          b={p.clone().add(new THREE.Vector3(0, -0.012, 0.012))}
          clamp={false}
        />
      </>
    );
  }
  return (
    <Rod
      a={new THREE.Vector3(p.x, 0.185, 0.586)}
      b={p.clone().add(new THREE.Vector3(0, 0, 0.012))}
    />
  );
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
  const models = useRef<Partial<Record<CameraRole, THREE.Group>>>({});
  const queue = useRef<Req[]>([]);
  const output = useMemo(() => new OutputPass(), []);
  const lastPreview = useRef(0);
  const rr = useRef(0);
  const gripperBody = useMemo(() => {
    const m = scene.cameras.gripper?.mount;
    if (!m) return -1;
    return scene.bodies.find((b) => b.name === `${m.arm}/${m.body}`)?.id ?? -1;
  }, [scene]);

  // static camera poses (MuJoCo frame; the cameras live inside the rotated root group)
  useEffect(() => {
    for (const r of roles) {
      const c = scene.cameras[r];
      if (!c.pos || !c.look_at) continue;
      const { q } = lookQuat(
        v3(c.look_at).sub(v3(c.pos)),
        v3(c.up ?? [0, 0, 1]),
      );
      cams[r].position.copy(v3(c.pos));
      cams[r].quaternion.copy(q);
      models.current[r]?.position.copy(cams[r].position);
      models.current[r]?.quaternion.copy(q);
    }
  }, [roles, scene, cams]);

  const bodyQ = useMemo(() => new THREE.Quaternion(), []);
  const bodyP = useMemo(() => new THREE.Vector3(), []);
  const updateGripper = () => {
    const c = scene.cameras.gripper;
    if (!c?.mount || gripperBody < 0 || !poses.nbody) return;
    const i = gripperBody;
    bodyP.set(poses.xpos[i * 3], poses.xpos[i * 3 + 1], poses.xpos[i * 3 + 2]);
    bodyQ.set(
      poses.xquat[i * 4 + 1],
      poses.xquat[i * 4 + 2],
      poses.xquat[i * 4 + 3],
      poses.xquat[i * 4],
    );
    const p = v3(c.mount.pos).applyQuaternion(bodyQ).add(bodyP);
    const f = v3(c.mount.look_at).sub(v3(c.mount.pos)).applyQuaternion(bodyQ);
    const up = v3(c.mount.up).applyQuaternion(bodyQ);
    const { q } = lookQuat(f, up);
    cams.gripper.position.copy(p);
    cams.gripper.quaternion.copy(q);
    const mdl = models.current.gripper;
    if (mdl) {
      mdl.position.copy(p);
      mdl.quaternion.copy(q);
    }
  };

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
      pose: (role): CamPose | null => {
        const cam = cams[role];
        if (!cam) return null;
        if (role === "gripper") updateGripper();
        // three camera basis (MuJoCo frame): x = right, y = up, -z = forward
        const m = new THREE.Matrix4().makeRotationFromQuaternion(
          cam.quaternion,
        );
        const r = new THREE.Vector3().setFromMatrixColumn(m, 0);
        const u = new THREE.Vector3().setFromMatrixColumn(m, 1);
        const f = new THREE.Vector3().setFromMatrixColumn(m, 2).negate();
        return {
          pos: [cam.position.x, cam.position.y, cam.position.z],
          rot: [r.x, -u.x, f.x, r.y, -u.y, f.y, r.z, -u.z, f.z],
        };
      },
    });
    return () => registerVirtual(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cams]);

  useFrame(() => {
    updateGripper();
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
      {/* webcam bodies + mounts are not drawn in the twin (SHOW_CAM_MODELS) */}
      {SHOW_CAM_MODELS && (
        <>
          {roles.map((r) => (
            <group
              key={r}
              ref={(el) => {
                if (el) models.current[r] = el;
              }}
            >
              <Webcam small={r === "gripper"} />
            </group>
          ))}
          {roles
            .filter((r) => scene.cameras[r].pos)
            .map((r) => (
              <Mount key={`mount-${r}`} role={r} c={scene.cameras[r]} />
            ))}
        </>
      )}
    </group>
  );
}
