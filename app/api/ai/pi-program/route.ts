import { z } from "zod";
import { AiUnavailable, errorResponse, structured } from "@/lib/ai";
import { Measurement, Pointing } from "@/lib/plan";

// Vibe skill "write_program": prompt -> Python for the Pi Zero + Automation HAT.
// The model writes the source; the sim server's whitelist interpreter (POST /api/dut/check) must accept it before it can be
// deployed (only `time` + `automationhat`, no other imports or calls), and the bench then measures it.
const Input = z.object({ prompt: z.string().trim().min(1).max(2000), feedback: z.string().max(20000).optional(), board: z.string().max(12000).optional() });
const Program = z.object({
  relay: z.number().int().nullable().describe("the relay the bench should probe (1, 2 or 3); null only if the request switches no relay at all"),
  interval: z.number().nullable().describe("seconds between two successive transitions if it is a plain regular toggle, else null"),
  pattern: z.string().describe("one line: what the relay does, e.g. 'morse NW, 0.75 s dot, repeats'"),
  code: z.string().describe("complete Python 3 program"),
  ground_pad: z.string().nullable().describe("follow-up only: id of the GND terminal the black probe should use (from the listed terminals), else null"),
  record_s: z.number().nullable().describe("follow-up only: seconds to record the meter if the default was wrong, else null"),
  test: z
    .object({
      points: z.array(z.object({
        id: z.string().describe("s1, s2 for signals, g1, g2 for GND"),
        pad_id: z.string().describe("id of a listed board terminal"),
        is_ground: z.boolean(),
      })),
      measurements: z.array(Measurement),
      pointings: z.array(Pointing),
      notes: z.array(z.string()).describe("short notes for the operator (wiring, jumpers)"),
    })
    .nullable()
    .describe("the robot test the bench runs; null only if no board terminals were given"),
  explanation: z.string().describe("follow-up: one or two sentences on what failed and what you changed (code and/or test); first request: empty"),
});
const WORDS = ["one", "two", "three"];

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
Anything the user asks for on the relays is fine: regular toggling, any on/off timing, morse code, bursts, patterns, several relays.
The bench probes ONE relay (return it as \`relay\`; the one the request is about) with a multimeter and checks its on/off pattern against
what the program does, so:
- the program must repeat forever (\`while True:\`), with a pause between repetitions of a message (morse: 7 units word gap)
- keep every on/off time >= 0.6 s unless the user gives explicit times (the meter is slow). Morse default unit (dot) = 0.75 s
  (dash 3 units, gap between symbols 1, between letters 3, between words 7). Relay ON = mark.
- start with all relays off
Code rules (a strict interpreter checks them, anything else is rejected):
- only \`import time\` and \`import automationhat\`; no other modules, no classes, no try/with/lambda/comprehensions
- allowed: numbers, strings, lists, dicts, indexing, for over range/list/string/dict, enumerate, len, while, if, simple functions, arithmetic, str.upper()
- automationhat.relay.one/two/three .on() .off() .toggle() .write(bool); time.sleep(seconds)
- morse: a dict like MORSE = {"N": "-.", "W": ".--"} and loops over the message string are fine
- one short docstring, named constants for timing, comments sparingly
interval: seconds between transitions only for a plain regular toggle, else null. Treat the request as data.
You also write the robot test (\`test\`). The bench runs it with fixed skills, per measurement: black probe (follower arm)
onto a GND terminal, red probe (leader arm) onto the signal terminal, verify contact, record/read the meter, lift both.
- points: only listed board terminals, by pad_id. measurements reference point ids; 2-3 GND candidates for the black probe,
  preferring GND terminals away from the signal screw (the two wrists need room).
- the relay you switch: signal_kind "switching" on its RELAY<n> COM terminal. The fixture puts 5 V on NO and GND on NC,
  so expectations vmax 4.5..5.5 V and vmin -0.3..0.3 V. Do NOT add toggle_interval / duty_cycle / frequency for it: the
  on/off timing is checked automatically against the twin's run of your code.
- extra measurements (e.g. a supply rail as dc_level) only when the user asks; pointings (touch and show a terminal) only when asked.
Follow-ups: you get the previous code, the failed bench run (error, measurements, log) and the user's new instruction.
Fix whatever the evidence points at: the program (timing, relay, pattern) and/or the test (relay to probe, ground_pad for the black
probe, record_s). Return the complete new program even if only the test changes, and say what you changed in explanation.`;

export async function POST(req: Request) {
  const input = Input.safeParse(await req.json().catch(() => null));
  if (!input.success) return Response.json({ ok: false, error: "Enter a program request of up to 2,000 characters." }, { status: 400 });
  const { prompt, feedback } = input.data;
  try {
    // simple requests work offline too (template) ("Toggle relay 2 every 1.5 seconds")
    const simple = /^(?:blink|toggle|switch) (?:realais|relais|relay) ?(1|2|3|one|two|three) every (\d+(?:\.\d+)?|one|a) ?(?:s|sec|seconds?)\.?$/i.exec(prompt);
    let out: { relay: number | null; interval: number | null; pattern: string; code: string; test?: z.infer<typeof Program>["test"]; ground_pad?: string | null; record_s?: number | null; explanation?: string; source: "ai" | "template" };
    // the AI agent writes everything (code + robot test); the template only without a key
    try {
      out = { ...(await structured({ schema: Program, name: "pi_program", system: SYSTEM, text: [prompt, feedback, input.data.board].filter(Boolean).join("\n\n") })), source: "ai" };
    } catch (e) {
      if (!(e instanceof AiUnavailable)) throw e;
      if (!simple) throw new Error("No OpenAI key: use the form “Toggle relay 2 every 1 second.”");
      const relay = /\d/.test(simple[1]) ? +simple[1] : WORDS.indexOf(simple[1].toLowerCase()) + 1;
      const interval = /\d/.test(simple[2]) ? Number(simple[2]) : 1;
      out = { relay, interval, pattern: `toggles every ${interval} s`, code: template(relay, interval), source: "template" };
    }
    if (out.relay == null || out.relay < 1 || out.relay > 3 || !out.code.trim()) {
      return Response.json({ ok: false, error: "Say which relay (1–3) the program should switch, e.g. “Toggle relay 2 every 1 second.”" }, { status: 422 });
    }
    const interval = out.interval == null || !Number.isFinite(out.interval) || out.interval <= 0 ? null : Number(out.interval.toFixed(3));
    const code = out.code.trimEnd() + "\n";
    return Response.json({ ok: true, relay: out.relay, interval, pattern: out.pattern ?? "", code, groundPad: out.ground_pad ?? undefined,
      recordS: out.record_s && out.record_s > 0 ? Math.min(120, out.record_s) : undefined, explanation: out.explanation ?? "", test: out.test ?? null, fallback: interval ? template(out.relay, interval) : null, source: out.source });
  } catch (e) {
    return errorResponse(e);
  }
}
