"use client";
// Camera hub: one API for the 4 camera roles. Sim mode renders virtual three.js cameras of the twin;
// real mode grabs frames from USB webcams (getUserMedia, device per role from Settings).
import { useBench, useSettings } from "./store";
import type { CameraRole } from "./types";

export const CAMERA_ROLES: CameraRole[] = ["overview", "gripper", "scope", "dmm"];

export interface CamPose {
  pos: [number, number, number]; // world (MuJoCo) metres
  rot: number[]; // 3x3 row-major, columns = camera right / down / forward in world
}

export interface VirtualCamApi {
  capture: (role: CameraRole, w: number, h: number) => Promise<string>;
  pose: (role: CameraRole) => CamPose | null;
}

let virtualApi: VirtualCamApi | null = null;
export const registerVirtual = (api: VirtualCamApi | null) => {
  virtualApi = api;
};

/** DOM canvases that show live previews (filled by the virtual renderer in sim, by video draw in real mode). */
export const previewCanvases = new Map<CameraRole, HTMLCanvasElement>();

// ------------------------------------------------------------------------------------------ USB
const usb = new Map<CameraRole, { stream: MediaStream; video: HTMLVideoElement; deviceId: string }>();

export async function listVideoDevices(): Promise<MediaDeviceInfo[]> {
  if (!navigator.mediaDevices?.enumerateDevices) return [];
  let devs = await navigator.mediaDevices.enumerateDevices();
  // labels are empty until the user granted camera access once
  if (devs.some((d) => d.kind === "videoinput" && !d.label)) {
    try {
      const s = await navigator.mediaDevices.getUserMedia({ video: true });
      s.getTracks().forEach((t) => t.stop());
      devs = await navigator.mediaDevices.enumerateDevices();
    } catch {
      /* denied - ids still work */
    }
  }
  return devs.filter((d) => d.kind === "videoinput");
}

export async function startUsb(role: CameraRole): Promise<HTMLVideoElement | null> {
  const cfg = useSettings.getState().cameras[role];
  if (!cfg.deviceId) return null;
  const cur = usb.get(role);
  if (cur && cur.deviceId === cfg.deviceId && cur.stream.active) return cur.video;
  stopUsb(role);
  const stream = await navigator.mediaDevices.getUserMedia({
    video: { deviceId: { exact: cfg.deviceId }, width: { ideal: cfg.width }, height: { ideal: cfg.height } },
  });
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.srcObject = stream;
  await video.play();
  usb.set(role, { stream, video, deviceId: cfg.deviceId });
  return video;
}

export function stopUsb(role: CameraRole) {
  const cur = usb.get(role);
  if (!cur) return;
  cur.stream.getTracks().forEach((t) => t.stop());
  usb.delete(role);
}
export const stopAllUsb = () => CAMERA_ROLES.forEach(stopUsb);
export const usbVideo = (role: CameraRole) => usb.get(role)?.video ?? null;

function grabVideo(video: HTMLVideoElement): string {
  const c = document.createElement("canvas");
  c.width = video.videoWidth;
  c.height = video.videoHeight;
  c.getContext("2d")!.drawImage(video, 0, 0);
  return c.toDataURL("image/jpeg", 0.92);
}

// ------------------------------------------------------------------------------------------ API
export function cameraFovy(role: CameraRole): number {
  const mode = useBench.getState().state?.mode ?? "sim";
  if (mode === "real") return useSettings.getState().cameras[role].fovy;
  return useBench.getState().scene?.cameras[role]?.fovy_deg ?? useSettings.getState().cameras[role].fovy;
}

/** Grab one frame from a camera role -> JPEG data URL (+ fovy actually used). */
export async function captureCamera(role: CameraRole): Promise<{ image: string; fovy: number; pose: CamPose | null }> {
  const { state, scene } = useBench.getState();
  const mode = state?.mode ?? "sim";
  let image: string;
  if (mode === "real") {
    const video = (await startUsb(role)) ?? null;
    if (!video) throw new Error(`no USB camera assigned to "${role}" (Settings > Cameras)`);
    image = grabVideo(video);
  } else {
    if (!virtualApi) throw new Error("3D scene not ready");
    const res = scene?.cameras[role]?.resolution ?? [1280, 720];
    image = await virtualApi.capture(role, res[0], res[1]);
  }
  useBench.setState((s) => ({ lastCapture: { ...s.lastCapture, [role]: image } }));
  return { image, fovy: cameraFovy(role), pose: virtualApi?.pose(role) ?? null };
}

export const cameraPose = (role: CameraRole) => virtualApi?.pose(role) ?? null;
