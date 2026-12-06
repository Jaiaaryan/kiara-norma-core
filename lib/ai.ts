// Server-side only (imported by app/api routes).
// OpenAI helpers for the API routes (Responses API + zod structured outputs).
import OpenAI from "openai";
import { zodTextFormat } from "openai/helpers/zod";
import type { z } from "zod";
import { headers } from "next/headers";

export const MODEL = process.env.OPENAI_MODEL || "gpt-5.5";
export const FAST_MODEL = process.env.OPENAI_FAST_MODEL || "gpt-5.4-mini";

let client: OpenAI | null = null;
export function ai(): OpenAI {
  if (!process.env.OPENAI_API_KEY) throw new AiUnavailable();
  client ??= new OpenAI();
  return client;
}

export class AiUnavailable extends Error {
  constructor() {
    super("OPENAI_API_KEY is not set - add it to .env and restart `npm run dev`");
  }
}

type Img = { url: string; detail?: "low" | "high" | "auto" };

/** One structured call: system + user text + images -> parsed object. */
export async function structured<T extends z.ZodType>(opts: {
  schema: T;
  name: string;
  system: string;
  text: string;
  images?: Img[];
  model?: string;
  effort?: "minimal" | "low" | "medium" | "high";
}): Promise<z.infer<T>> {
  const content: OpenAI.Responses.ResponseInputContent[] = [{ type: "input_text", text: opts.text }];
  for (const im of opts.images ?? []) {
    content.push({ type: "input_image", image_url: im.url, detail: im.detail ?? "high" });
  }
  // Settings -> AI -> "ultra fast": client sends x-ai-ultrafast; priority processing tier + effort capped at low.
  const ultra = await headers().then((h) => h.get("x-ai-ultrafast") === "1").catch(() => false);
  const effort = ultra && (opts.effort === "medium" || opts.effort === "high") ? "low" : (opts.effort ?? "low");
  const parse = (model: string) => ai().responses.parse({
    model,
    instructions: opts.system,
    input: [{ role: "user", content }],
    reasoning: { effort },
    ...(ultra ? { service_tier: "priority" as const } : {}),
    text: { format: zodTextFormat(opts.schema, opts.name) },
  });
  const model = opts.model ?? MODEL;
  const res = await parse(model).catch((error: unknown) => {
    // The optional fast model can be unavailable to a project using the main model.
    if (model === FAST_MODEL && model !== MODEL && error instanceof OpenAI.APIError && error.status === 404) return parse(MODEL);
    throw error;
  });
  if (!res.output_parsed) throw new Error("model returned no parsable output");
  return res.output_parsed as z.infer<T>;
}

export function errorResponse(e: unknown) {
  const msg = e instanceof Error ? e.message : String(e);
  return Response.json({ ok: false, error: msg }, { status: e instanceof AiUnavailable ? 503 : 500 });
}
