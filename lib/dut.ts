"use client";
// Device under test: the program running on the board (sim: interpreted by the sim server, real: on the Pi).
// The sim server owns it (GET /api/dut, POST /api/dut/deploy, POST /api/dut/reset). Older servers have no DUT: null.
import type { Expectation } from "./plan";
import { simGet, simPost } from "./sim";
import { useBench } from "./store";

export interface DutCheck {
  net: string;
  label: string;
  quantity: Expectation["quantity"];
  nominal: number | null;
  min: number | null;
  max: number | null;
  unit: string;
}

export interface DutInfo {
  name: string;
  version: number;
  language: string;
  code: string;
  original: string;
  target: string;
  spec: { text: string; checks: DutCheck[] };
  doc: string;
  setup: string[];
  deployed: "sim" | "ssh" | "operator" | null;
  sshConfigured: boolean;
  analysis?: unknown; // sim truth of the interpreted program: twin visuals only, never used to judge
}

export interface DeployResult {
  ok: boolean;
  version?: number;
  deployed?: "sim" | "ssh" | "operator";
  needs_operator?: boolean;
  operator_text?: string;
  error?: string | null;
}

/** Fetch the DUT and keep it in the store. null when the server has no DUT (plain boards, older server). */
export async function getDut(): Promise<DutInfo | null> {
  let dut: DutInfo | null = null;
  try {
    const d = await simGet<Partial<DutInfo> & { ok?: boolean; ssh_configured?: boolean }>("/api/dut");
    if (d && d.ok !== false && typeof d.code === "string")
      dut = {
        name: d.name ?? "program.py",
        version: d.version ?? 1,
        language: d.language ?? "python",
        code: d.code,
        original: d.original ?? d.code,
        target: d.target ?? "",
        spec: { text: d.spec?.text ?? "", checks: d.spec?.checks ?? [] },
        doc: d.doc ?? "",
        setup: d.setup ?? [],
        deployed: d.deployed ?? null,
        sshConfigured: d.ssh_configured === true,
        analysis: d.analysis,
      };
  } catch {
    dut = null;
  }
  useBench.setState({ dut });
  return dut;
}

export async function deployDut(code: string, name?: string, operatorConfirmed = false): Promise<DeployResult> {
  try {
    const r = await simPost<DeployResult>("/api/dut/deploy", { code, name, operator_confirmed: operatorConfirmed });
    void getDut();
    return r;
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) };
  }
}

/** Put the original (buggy) program back. */
export async function resetDut(operatorConfirmed = false): Promise<DeployResult> {
  try {
    const r = await simPost<DeployResult>("/api/dut/reset", { operator_confirmed: operatorConfirmed });
    void getDut();
    return r;
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) };
  }
}
