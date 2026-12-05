import { errorResponse, FAST_MODEL, MODEL, structured } from "@/lib/ai";
import { LocateResult } from "@/lib/plan";

const SYSTEM = `You localise contact points on PCBs for a probing robot.
You get a top-down, rectified image of a board region with a labelled millimetre grid (fixture coordinates):
- vertical lines are labelled with x (mm) along the TOP edge, x grows to the right
- horizontal lines are labelled with y (mm) along the LEFT edge, y grows UPWARDS
Find the requested contact point and return its centre in those mm coordinates (interpolate between grid lines,
0.1 mm precision). For a socket header return the centre of the socket hole, for a pin the pin centre, for a test
point loop the top of the loop, for a pad the pad centre. If a magenta cross is drawn it is the previous estimate:
correct it. If the target is not visible return found=false.`;

export async function POST(req: Request) {
  try {
    const b = (await req.json()) as {
      query: string;
      kind_hint?: string;
      image: string;
      extent: { x0: number; y0: number; x1: number; y1: number };
      pass: number;
      context?: string;
    };
    const res = await structured({
      schema: LocateResult,
      name: "locate",
      system: SYSTEM,
      model: b.pass >= 2 ? MODEL : FAST_MODEL,
      effort: b.pass >= 2 ? "medium" : "low",
      text: [
        `Target: ${b.query}`,
        b.kind_hint ? `Expected kind: ${b.kind_hint}` : "",
        `Image covers x ${b.extent.x0.toFixed(1)}..${b.extent.x1.toFixed(1)} mm, y ${b.extent.y0.toFixed(1)}..${b.extent.y1.toFixed(1)} mm.`,
        b.pass >= 2 ? "This is a zoomed refinement pass: be precise to the feature centre." : "Coarse pass on the whole board.",
        b.context ?? "",
      ]
        .filter(Boolean)
        .join("\n"),
      images: [{ url: b.image, detail: "high" }],
    });
    return Response.json({ ok: true, result: res });
  } catch (e) {
    return errorResponse(e);
  }
}
