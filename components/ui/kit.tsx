"use client";
// Small UI kit in the ka-ignite language (pixel corners, mono, yellow accents).
import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Panel({ children, className = "", style }: { children: ReactNode; className?: string; style?: React.CSSProperties }) {
  return (
    <div className={`glass px-corners ${className}`} style={style}>
      {children}
    </div>
  );
}

export function Title({ children, sub }: { children: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mb-5">
      <h2 className="t-title text-[30px] text-white m-0">{children}</h2>
      {sub && <p className="text-grey mt-2 mb-0 text-[12px]">{sub}</p>}
    </div>
  );
}

export function Section({ label, children, right }: { label: ReactNode; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="mb-6">
      <div className="flex items-center justify-between mb-2">
        <span className="t-label">{label}</span>
        {right}
      </div>
      {children}
    </section>
  );
}

export function Group({ children }: { children: ReactNode }) {
  return <div className="t-group mb-1.5">{children}</div>;
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "cta" | "line" | "ghost" | "danger"; size?: "sm" | "md"; on?: boolean; arrow?: boolean };
export function Btn({ variant = "line", size = "md", on, arrow, className = "", children, ...rest }: BtnProps) {
  return (
    <button className={`btn btn-${variant} ${size === "sm" ? "btn-sm" : ""} px-corners ${on ? "on" : ""} ${className}`} {...rest}>
      {children}
      {arrow && <span className="arrow">→</span>}
    </button>
  );
}

export function Row({ k, v, accent }: { k: ReactNode; v: ReactNode; accent?: boolean }) {
  return (
    <div className="flex justify-between gap-3 py-[3px] border-b border-dashed" style={{ borderColor: "var(--line)" }}>
      <span className="text-grey">{k}</span>
      <span className={`tabular text-right ${accent ? "text-yellow" : ""}`}>{v}</span>
    </div>
  );
}

export function Segmented<T extends string>({ value, options, onChange, size = "sm" }: { value: T; options: { v: T; label: ReactNode }[]; onChange: (v: T) => void; size?: "sm" | "md" }) {
  return (
    <div className="flex gap-1 flex-wrap">
      {options.map((o) => (
        <Btn key={o.v} size={size} on={value === o.v} onClick={() => onChange(o.v)}>
          {o.label}
        </Btn>
      ))}
    </div>
  );
}

export function Status({ s }: { s: "pending" | "running" | "done" | "error" | "skipped" | "pass" | "fail" | "warn" | "not_measured" | "partial" }) {
  const map: Record<string, [string, string]> = {
    pending: ["·", "text-grey"],
    running: ["▶", "text-yellow"],
    done: ["✓", "text-green"],
    pass: ["PASS", "text-green"],
    error: ["✕", "text-red"],
    fail: ["FAIL", "text-red"],
    skipped: ["–", "text-grey"],
    warn: ["WARN", "text-yellow"],
    partial: ["PARTIAL", "text-yellow"],
    not_measured: ["N/A", "text-grey"],
  };
  const [g, c] = map[s] ?? ["?", ""];
  return <span className={`${c} tabular inline-block min-w-[14px] ${s === "running" ? "dot-blink" : ""}`}>{g}</span>;
}

export function Chip({ children, tone = "default" }: { children: ReactNode; tone?: "default" | "yellow" | "green" | "red" | "violet" }) {
  const tones: Record<string, React.CSSProperties> = {
    default: {},
    yellow: { background: "var(--yellow)", color: "var(--black)", borderColor: "var(--yellow)" },
    green: { color: "var(--green)", borderColor: "#8dff8a66" },
    red: { color: "var(--red)", borderColor: "#ff5a4e88" },
    violet: { background: "var(--violet)", borderColor: "#7b4a8f" },
  };
  return (
    <span className="pill" style={tones[tone]}>
      {children}
    </span>
  );
}

export function Slider({ value, min, max, step, onChange, onCommit }: { value: number; min: number; max: number; step: number; onChange: (v: number) => void; onCommit?: (v: number) => void }) {
  const pct = ((value - min) / (max - min)) * 100;
  return (
    <input
      type="range"
      className="slider"
      min={min}
      max={max}
      step={step}
      value={value}
      style={{ ["--pct" as string]: `${pct}%` }}
      onChange={(e) => onChange(+e.target.value)}
      onPointerUp={(e) => onCommit?.(+(e.target as HTMLInputElement).value)}
      onKeyUp={(e) => onCommit?.(+(e.target as HTMLInputElement).value)}
    />
  );
}
