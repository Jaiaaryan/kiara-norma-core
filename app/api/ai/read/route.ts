import { errorResponse, FAST_MODEL, structured } from "@/lib/ai";
import { DmmReading, ScopeReading } from "@/lib/plan";

const DMM_SYSTEM = `You read multimeter displays (bench meters and handheld meters such as the Extech EX330) from camera images.
Handheld LCDs show small annunciators: AUTO, DC / AC, a minus sign, and the unit (mV, V) at the right. Mind the decimal point and the unit.
Report exactly what the display shows. Convert the value to base units (mV -> V, kHz -> Hz).
Mode: DCV for DC volts, ACV for AC volts, FREQ for Hz. If the display shows OL / overload set overload=true.
If the display shows a non-voltage unit (A, mA, µA, Ω, F, °C), the meter is in the wrong mode: set readable=false and unit=unknown.
If you cannot read it reliably set readable=false.`;

const SCOPE_SYSTEM = `You read digital oscilloscope screens (GW Instek GDS-1000B style) from camera images.
The bottom bar shows the channel scale (V/div) and the timebase (s/div). A measurement panel (if present) lists
Freq, Duty, Pk-Pk, Mean, Max, Min. Prefer the panel numbers; otherwise estimate from the graticule
(10 horizontal x 8 vertical divisions). Convert to base units (mV -> V, kHz -> Hz, us -> s). Duty in percent.
Classify the waveform. If the screen is not readable set readable=false.`;

export async function POST(req: Request) {
  try {
    const b = (await req.json()) as { instrument: "dmm" | "scope"; image: string; hint?: string; detail?: "low" | "high" };
    const text = `Read the ${b.instrument === "dmm" ? "multimeter" : "oscilloscope"}.${b.hint ? " Context: " + b.hint : ""}`;
    const images = [{ url: b.image, detail: b.detail === "low" ? ("low" as const) : ("high" as const) }];  // low: small top-cam crop, cheaper
    const reading =
      b.instrument === "dmm"
        ? await structured({ schema: DmmReading, name: "dmm_reading", system: DMM_SYSTEM, model: FAST_MODEL, text, images })
        : await structured({ schema: ScopeReading, name: "scope_reading", system: SCOPE_SYSTEM, model: FAST_MODEL, text, images });
    return Response.json({ ok: true, reading });
  } catch (e) {
    return errorResponse(e);
  }
}
