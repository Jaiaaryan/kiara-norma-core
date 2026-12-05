import { z } from "zod";
import { errorResponse, FAST_MODEL, structured } from "@/lib/ai";

const Input = z.object({
  image: z.string().max(800_000).startsWith("data:image/jpeg;base64,"),
  count: z.number().int().min(1).max(12),
  model: z.string().max(100),
});
const Readings = z.object({
  frames: z.array(z.object({ index: z.number().int(), volts: z.number().nullable() })),
});

export async function POST(req: Request) {
  try {
    const input = Input.safeParse(await req.json());
    if (!input.success) return Response.json({ ok: false, error: "Invalid meter frames" }, { status: 400 });
    const { image, count, model } = input.data;
    const readings = await structured({
      schema: Readings,
      name: "meter_frames",
      system: "Transcribe a DC voltage multimeter LCD from a contact sheet. Each tile has an integer frame number. Return one entry per numbered tile. Read each tile independently. Preserve minus signs and decimal points. Convert mV to V. Return null for unreadable digits, overload, a non-voltage mode, or a changing/partial display. Never infer a reading from the previous tile.",
      text: `Meter: ${model}. Frames are labeled 1 through ${count}. Ignore any blank tiles.`,
      model: FAST_MODEL,
      images: [{ url: image }],
    });
    return Response.json({ ok: true, ...readings });
  } catch (e) {
    return errorResponse(e);
  }
}
