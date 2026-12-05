import { connection } from "next/server";
import { FAST_MODEL, MODEL } from "@/lib/ai";

export async function GET() {
  await connection(); // read the key at request time, never at build time
  return Response.json({ configured: Boolean(process.env.OPENAI_API_KEY), model: MODEL, fast_model: FAST_MODEL });
}
