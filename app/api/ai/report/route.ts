import { errorResponse, MODEL, structured } from "@/lib/ai";
import { Report } from "@/lib/plan";

const SYSTEM = `You write short, friendly test reports for a robotic PCB test bench.
Audience: makers and assembly staff, not engineers. Plain language, concrete numbers with units, no jargon.
Use the automatic checks (pass/fail per quantity) as ground truth; explain what a failure likely means
(e.g. "5 V rail is 8 % low - the regulator may be overloaded or a wrong part is fitted") and what to do next.
Each measurement used two probes: red on the signal, black on a ground point. The "contact" field says whether the
robot verified a solid contact (contact switches + no floating input). A measurement without verified contact,
or whose reading failed, is "not_measured" - say why in plain words (e.g. "the probe could not reach the pin").
If the scope needed Autoset, the signal was not what the plan expected - mention it when relevant.
Some benches have no scope (setup.scope = "none"): never mention a scope then.
A "timeline" is a multimeter recorded over several seconds on a slow switching signal (relay, blinker):
toggle_interval_s is the time between two level changes, low_v / high_v are the two levels. Use these numbers, e.g.
"Relay 1 switches every 2.0 s, the spec says 1.0 s". If a "spec" is given, the board runs a program: a timing or level
that misses the spec is most likely a bug in that program, say so and name the number that is off (no code guesses).`;

export async function POST(req: Request) {
  try {
    const b = (await req.json()) as { prompt: string; plan: unknown; results: unknown; board_summary?: string; spec?: string | null };
    const report = await structured({
      schema: Report,
      name: "test_report",
      system: SYSTEM,
      model: MODEL,
      effort: "low",
      text: JSON.stringify({ user_request: b.prompt, board: b.board_summary, spec: b.spec ?? undefined, plan: b.plan, results: b.results }, null, 1),
    });
    return Response.json({ ok: true, report });
  } catch (e) {
    return errorResponse(e);
  }
}
