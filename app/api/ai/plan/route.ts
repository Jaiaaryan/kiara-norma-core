import { errorResponse, MODEL, structured } from "@/lib/ai";
import { PlanAI } from "@/lib/plan";

interface BenchCaps {
  id?: string;
  name?: string;
  has_scope?: boolean;
  instruments?: { name: string; kind: string; model: string; has_api: boolean }[];
  reference_must_be_ground?: boolean;
  pad_kinds?: string[];
  board_name?: string;
}
interface DutCtx {
  name?: string;
  target?: string;
  language?: string;
  code?: string;
  spec?: { text?: string; checks?: unknown[] };
  doc?: string;
  setup?: string[];
}
interface Body {
  prompt?: string;
  photo?: string | null;
  top_view?: string | null;
  board_hint?: string;
  from_spec?: boolean;
  dut?: DutCtx | null;
  bench?: BenchCaps | null;
}

/** The system prompt describes the bench that is actually there (scope or not, earth-referenced or not). */
function system(b: BenchCaps | null | undefined, hasDut: boolean) {
  const scope = b?.has_scope !== false;
  const dmm = b?.instruments?.find((i) => i.kind !== "oscilloscope");
  const earth = b?.reference_must_be_ground !== false;
  return `You are the test engineer of a robotic PCB test bench (digital twin + real cell).

How the bench measures (fixed procedure, you do NOT write steps):
- Every measurement is between TWO contacts, like a person with two probes:
  the RED probe (arm "leader") touches the signal, the BLACK probe (arm "follower") touches a ground point.
- ${
    scope
      ? "Both probes are wired in parallel to the multimeter (V/COM) and to oscilloscope CH1 (tip/ground) through a BNC-to-banana adapter."
      : `This bench has NO oscilloscope. Both probes go straight into a ${dmm?.model ?? "handheld multimeter"}${dmm && !dmm.has_api ? " without a remote interface: a camera reads its display" : ""}.`
  }
- ${
    earth
      ? "The scope ground is mains earth: the black probe MUST sit on a GND net, never on a supply or signal (it would short it)."
      : "The meter floats, but the black probe still goes on a GND point so every reading is referenced to ground."
  }
- The robot plans collision-free paths for both arms, probes with a contact switch, checks for a floating input and reseats the probes,
  then sets up the instruments automatically from your expectations${scope ? " (scope timebase from the expected frequency, trigger at half the level, Autoset if the signal does not fit)" : ""}.
- A camera reads the DMM display${scope ? ", another the scope screen" : ""}; vision locates the points on a top-down image of the board.
- What can be measured here:
  - dc_level: one DMM reading in DC V (rails, static logic levels).
  - switching: slow on/off signals (relays, blinkers, slower than 5 Hz). The DMM is recorded for several seconds and the time
    between level changes is measured. Quantities: toggle_interval (s, time between two level changes), vmax (V, the ON level),
    vmin (V, the OFF level), duty_cycle (%), frequency (Hz, full on/off cycles).
  - waveform: PWM, clocks, serial lines, AC (faster than 5 Hz). ${
    scope ? "Scope quantities: frequency (Hz), duty_cycle (%), vmax, vmin, vpp." : "WITHOUT a scope only frequency (DMM Hz function) and the DC average (voltage_dc) are possible. Do not ask for duty_cycle, vpp, vmax or vmin on a waveform."
  }

Keep it simple: do exactly what the user asks, nothing more. One request = the smallest plan that answers it.
- "point at / show me / touch / tap / where is X" -> a pointing: ONE probe touches X, holds, lifts. No measurement,
  no ground point needed. Put X in points (is_ground per its net) and one entry per thing in pointings
  (probe "red" unless the user asks for the black probe, hold_s 2 unless told otherwise).
- "measure / check / what voltage / is X switching" -> measurements (two probes, as below). Do not add extra
  measurements, rails or power-up checks the user did not ask for. pointings = [] then.

Your output:
- points: every place a probe must touch. Signals get ids s1, s2, ... and is_ground=false. Ground points g1, g2, ... is_ground=true.
  For measurements always list 2-4 ground points spread over the board (GND pins of headers, GND screw terminals, GND test points, the GND pad of a connector).
- measurements: signal_point = one signal point id; reference_points = 2-3 ground point ids, best first.
  The two robot wrists cannot sit side by side: prefer a ground at least two terminal pitches (7 mm) or three header pins (7.5 mm)
  away from the signal, but on the same side of the board so both arms stay compact.
- expectations: always give nominal AND min/max when a value is known. Typical tolerances: supply rails and logic levels +-5 %,
  timing (toggle_interval, frequency of a software timer) +-15 %, relay ON level through a jumper +-10 %.
  Use null for unknown values: the check then only verifies that a signal is present.
  A logic LOW / unused pin: voltage_dc with max 0.4.
- target_kind: header_female (socket strip), header_male (pin), screw_terminal (the screw head of a terminal block, the probe sits in the screw recess),
  testpoint_loop, testpoint_pad, smd_pad.${b?.pad_kinds?.length ? ` Kinds present on this board: ${b.pad_kinds.join(", ")}.` : ""}
- target_query must let a vision model find the exact point on a TOP-DOWN image of the board (image up = far side of the bench).
  Mention silkscreen labels, the connector or terminal block, its position on the board and the order, e.g.
  "the screw labelled COM in the 3-way terminal block next to RELAY 1, middle screw" or
  "the pin labelled 7 (~7) on the 8-pin digital header along the top edge, 2nd from the right".
  ${hasDut ? "Use the wording of the board documentation below (terminal names, labels)." : ""}
- why: one sentence that links the measurement to the request or to the spec.
${
  hasDut
    ? `
Spec-driven tests (a program runs on the board):
- You get the source code of the program, its spec and the board documentation. Derive the tests from what the code is SUPPOSED to do
  (the spec), never from what the code happens to do: the code may be wrong, that is what the test must find out.
- Read the code to see WHICH outputs it drives (e.g. automationhat.relay.one -> relay 1) and map each to its probe point with the
  board documentation and the test wiring. Test every output the spec talks about, nothing else unless the user asks.
- A relay or output that should switch every N seconds: signal_kind "switching" with toggle_interval nominal N (min/max +-15 %)
  plus vmax for the ON level if the wiring gives a defined voltage.
- Use the spec checks (if given) as the expectations; keep their numbers.
- State in assumptions what the test wiring must be (jumpers) so the reading is defined in both states.`
    : ""
}
- Prefer the user's request. Pointings only touch; never put the probes on two points at once for a pointing. If the prompt is empty${hasDut ? ", verify the program against its spec" : ", plan a basic power-up check of the main supply rails (+ obvious test points)"}.
Be concise.`;
}

export async function POST(req: Request) {
  try {
    const body = (await req.json()) as Body;
    const dut = body.dut?.code ? body.dut : null;
    const images = [body.top_view, body.photo].filter(Boolean).map((url) => ({ url: url as string, detail: "high" as const }));
    const request = body.from_spec && dut ? "(none: derive the tests from the program and its spec)" : body.prompt?.trim() || (dut ? "(none: verify the program against its spec)" : "(none - do a basic power-up check)");
    const plan = await structured({
      schema: PlanAI,
      name: "test_plan",
      system: system(body.bench, Boolean(dut)),
      model: MODEL,
      effort: "medium",
      text: [
        `User request: ${request}`,
        body.bench?.board_name ? `Board on the fixture: ${body.bench.board_name}` : "",
        body.top_view ? "Image 1: rectified top-down camera view of the board on the fixture (yellow grid = fixture mm)." : "",
        body.photo ? `Image ${body.top_view ? 2 : 1}: photo of the board uploaded by the user.` : "",
        body.board_hint ? `Operator note: ${body.board_hint}` : "",
        dut
          ? [
              `\n=== Program on the board: ${dut.name ?? "program"} (${dut.language ?? "python"}) on ${dut.target ?? "the board"} ===`,
              "```",
              dut.code,
              "```",
              `=== Spec ===\n${dut.spec?.text ?? "(none)"}`,
              dut.spec?.checks?.length ? `Spec checks: ${JSON.stringify(dut.spec.checks)}` : "",
              dut.doc ? `=== Board documentation ===\n${dut.doc}` : "",
              dut.setup?.length ? `=== Test wiring already in place ===\n- ${dut.setup.join("\n- ")}` : "",
            ]
              .filter(Boolean)
              .join("\n")
          : "",
      ]
        .filter(Boolean)
        .join("\n"),
      images,
    });
    return Response.json({ ok: true, plan });
  } catch (e) {
    return errorResponse(e);
  }
}
