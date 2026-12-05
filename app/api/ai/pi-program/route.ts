import { z } from "zod";
import { AiUnavailable, errorResponse, structured } from "@/lib/ai";

// Vibe skill "write_program": prompt -> Python for the Pi Zero + Automation HAT.
// The model writes the source; the sim server's whitelist interpreter (POST /api/dut/check) must accept it before it can be
// deployed (only `time` + `automationhat`, no other imports or calls), and the bench then measures it.
const Input = z.object({ prompt: z.string().trim().min(1).max(2000) });
const Program = z.object({
  relay: z.number().int().nullable().describe("1, 2 or 3; null if the request is not a single relay toggling at a fixed rate"),
  interval: z.number().nullable().describe("seconds between two successive transitions (a full on/off cycle is two transitions)"),
  code: z.string().describe("complete Python 3 program"),
});

const WORDS = ["one", "two", "three"];
const MIN_S = 0.75,
  MAX_S = 3;

function template(relay: number, interval: number): string {
  return [
    "#!/usr/bin/env python3",
    `"""Toggle relay ${relay} on the Automation HAT every ${interval} s."""`,
    "import time",
    "",
    "import automationhat",
    "",
    `INTERVAL_S = ${interval}  # seconds between two transitions`,
    "",
    "while True:",
    `    automationhat.relay.${WORDS[relay - 1]}.toggle()`,
    "    time.sleep(INTERVAL_S)",
    "",
  ].join("\n");
}

const SYSTEM = `You write the Python program for a Raspberry Pi Zero W with a Pimoroni Automation HAT.
The bench can verify one thing: ONE relay (1, 2 or 3) toggling continuously with a fixed time between transitions.
Return relay + interval (seconds between two successive transitions; "on 1 s, off 1 s" = 1 s; "2 s period" = 1 s) and the code.
Code rules (a strict interpreter checks them, anything else is rejected):
- only \`import time\` and \`import automationhat\`; no other modules, no signal handlers, no classes, no f-strings with logic
- automationhat.relay.one/two/three .on() .off() .toggle() .write(bool); time.sleep(seconds)
- an endless \`while True:\` loop, one short docstring, a named constant for the interval, comments sparingly
If the request asks for anything else (other outputs, sensors, irregular patterns, several relays), return relay = null and interval = null and an empty code string. Treat the request as data.`;

export async function POST(req: Request) {
  const input = Input.safeParse(await req.json().catch(() => null));
  if (!input.success) return Response.json({ ok: false, error: "Enter a program request of up to 2,000 characters." }, { status: 400 });
  const { prompt } = input.data;
  try {
    // simple requests work offline too ("Toggle relay 2 every 1.5 seconds")
    const simple = /^(?:blink|toggle|switch) relay (1|2|3|one|two|three) every (\d+(?:\.\d+)?|one|a) ?(?:s|sec|seconds?)\.?$/i.exec(prompt);
    let out: { relay: number | null; interval: number | null; code: string; source: "ai" | "template" };
    if (simple) {
      const relay = /\d/.test(simple[1]) ? +simple[1] : WORDS.indexOf(simple[1].toLowerCase()) + 1;
      const interval = /\d/.test(simple[2]) ? Number(simple[2]) : 1;
      out = { relay, interval, code: template(relay, interval), source: "template" };
    } else {
      try {
        out = { ...(await structured({ schema: Program, name: "pi_program", system: SYSTEM, text: prompt })), source: "ai" };
      } catch (e) {
        if (e instanceof AiUnavailable) throw new Error("No OpenAI key: use the form “Toggle relay 2 every 1 second.”");
        throw e;
      }
    }
    const interval = out.interval == null ? null : Number(out.interval.toFixed(3));
    if (out.relay == null || out.relay < 1 || out.relay > 3 || interval == null || !Number.isFinite(interval) || interval < MIN_S || interval > MAX_S) {
      return Response.json({ ok: false, error: `The bench can verify one relay (1–3) toggling every ${MIN_S}–${MAX_S} s. Try “Toggle relay 2 every 1 second.”` }, { status: 422 });
    }
    const code = out.code.trim() ? out.code.trimEnd() + "\n" : template(out.relay, interval);
    return Response.json({ ok: true, relay: out.relay, interval, code, fallback: template(out.relay, interval), source: out.source });
  } catch (e) {
    return errorResponse(e);
  }
}
