"use client";
// Live camera tiles (sim: rendered twin cameras, real: USB webcams). Click a tile to enlarge.
import { useEffect, useRef, useState } from "react";
import { CAMERA_ROLES, ipCamFrameUrl, previewCanvases, startUsb, usbVideo } from "@/lib/cameras";
import { useBench, useSettings } from "@/lib/store";
import type { CameraRole } from "@/lib/types";

const LABEL: Record<CameraRole, string> = { overview: "Overview", gripper: "Gripper", scope: "Scope", dmm: "DMM" };

function Tile({ role, big, onClick }: { role: CameraRole; big: boolean; onClick: () => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const mode = useBench((s) => s.state?.mode ?? "sim");
  const device = useSettings((s) => s.cameras[role].deviceId);
  const label = useBench((s) => s.scene?.cameras[role]?.label) ?? LABEL[role];
  const [err, setErr] = useState<string | null>(null);
  const ip = useBench((s) => !!s.scene?.cameras[role]?.real?.url);
  // network camera (top cam): real frame over the twin render. sim: twin -> 50 % blend -> real, real: always real
  const [mix, setMix] = useState(0);
  const source = useBench((s) => s.state?.camera_source ?? "twin");
  const realAlpha = ip ? (mode === "real" || source === "real" ? 1 : mix) : 0;
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!realAlpha) return;
    let alive = true;
    let timer = 0;
    const load = () => {
      const im = new Image();
      im.onload = () => {
        if (!alive) return;
        setSrc(im.src);
        setErr(null);
        timer = window.setTimeout(load, 300);
      };
      im.onerror = () => {
        if (!alive) return;
        setErr("top camera offline");
        timer = window.setTimeout(load, 2000);
      };
      im.src = ipCamFrameUrl();
    };
    load();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [realAlpha]);
  const w = big ? 640 : 256,
    h = big ? 360 : 144;

  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    if (mode === "sim") {
      previewCanvases.set(role, cv);
      return () => {
        if (previewCanvases.get(role) === cv) previewCanvases.delete(role);
      };
    }
    if (ip) return; // real network camera: shown by the <img> overlay
    // real: draw the USB stream
    let raf = 0;
    let alive = true;
    setErr(null);
    if (!device) {
      setErr("no USB device - Settings");
      return;
    }
    startUsb(role)
      .then(() => {
        const draw = () => {
          if (!alive) return;
          const v = usbVideo(role);
          if (v && v.readyState >= 2) cv.getContext("2d")!.drawImage(v, 0, 0, cv.width, cv.height);
          raf = requestAnimationFrame(draw);
        };
        draw();
      })
      .catch((e) => setErr((e as Error).message));
    return () => {
      alive = false;
      cancelAnimationFrame(raf);
    };
  }, [role, mode, device, big, ip]);

  return (
    <button onClick={onClick} className="relative block text-left min-w-0" style={big ? { width: 640, flex: "0 0 auto" } : { flex: "1 1 0", maxWidth: 256 }} title={big ? "Click to shrink" : "Click to enlarge"}>
      <canvas ref={ref} width={w} height={h} className="block w-full" style={{ aspectRatio: "16/9", background: "#050505", border: "1px solid var(--line)" }} />
      <span className="absolute left-0 top-0 t-span text-[10px] uppercase tracking-[0.08em]">
        <span className="text-yellow">●</span> {label}
      </span>
      {realAlpha > 0 && src && (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={src} alt="" className="absolute inset-0 w-full pointer-events-none" style={{ aspectRatio: "16/9", opacity: realAlpha }} />
      )}
      {ip && mode === "sim" && source === "twin" && (
        <span
          role="button"
          tabIndex={0}
          className="absolute right-0 top-0 t-span text-[10px] uppercase tracking-[0.08em] hover:text-yellow"
          title="Twin render / 50 % blend with the real top camera / real camera"
          onClick={(e) => {
            e.stopPropagation();
            setMix((m) => (m === 0 ? 0.5 : m === 0.5 ? 1 : 0));
          }}
        >
          {mix === 0 ? "twin" : mix === 1 ? "real" : "blend"}
        </span>
      )}
      {err && <span className="absolute left-2 bottom-2 text-[10px] text-red t-span">{err}</span>}
    </button>
  );
}

export function CameraDock({ left = 216, bottom = 78 }: { left?: number; bottom?: number }) {
  const show = useSettings((s) => s.camPreviews);
  const cams = useSettings((s) => s.cameras);
  const sceneCams = useBench((s) => s.scene?.cameras);
  const [big, setBig] = useState<CameraRole | null>(null);
  // only the cameras this bench has (the hackathon rig has no scope camera)
  const roles = CAMERA_ROLES.filter((r) => cams[r].enabled && (!sceneCams || r in sceneCams));
  return (
    <div className="absolute z-10 flex items-end gap-2" style={{ left, bottom, right: 448 }}>
      <button
        className="glass text-[10px] uppercase tracking-[0.08em] px-2 h-[22px] self-end shrink-0 whitespace-nowrap hover:bg-yellow hover:text-black"
        onClick={() => useSettings.getState().set({ camPreviews: !show })}
      >
        {show ? "Hide cams" : "Cams"}
      </button>
      {show && (
        <div className="flex gap-2 items-end min-w-0 flex-1">
          {roles.map((r) => (
            <Tile key={`${r}-${big === r}`} role={r} big={big === r} onClick={() => setBig(big === r ? null : r)} />
          ))}
        </div>
      )}
    </div>
  );
}
