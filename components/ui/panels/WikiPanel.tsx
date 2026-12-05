"use client";
import { useState } from "react";
import { SKILLS } from "@/lib/plan";
import { Title } from "../kit";

const PAGES: { id: string; title: string; body: React.ReactNode }[] = [
  {
    id: "flow",
    title: "How a test runs",
    body: (
      <ol className="dash-list">
        <li>You put the PCB on the fixture (4 ArUco markers) and type what to check.</li>
        <li>
          <b className="text-yellow">locate_pcb</b>: the 45° overview camera finds the markers → camera pose (solvePnP) → top view rectified to the board plane → board outline → the planner&apos;s keep-out box.
        </li>
        <li>
          The AI planner picks <b>probe points</b> (signals s1… and 2-4 ground points g1…) and <b>measurements</b> (signal point, GND candidates, DC level or waveform, expectations). It does
          not write robot steps: the bench procedure below is fixed.
        </li>
        <li>
          <b className="text-yellow">locate_point / refine_point</b>: AI reads each point off a mm-grid crop (coarse → zoom), OpenCV snaps to the pad, parallax correction to the feature height; then
          the follower&apos;s wrist camera re-reads it close up.
        </li>
        <li>
          Per measurement: <b className="text-yellow">setup_instruments</b> (DMM function, scope V/div, s/div, trigger from the expectations) → <b className="text-yellow">place_reference</b> (black probe on
          a GND point both arms can work around; it stays there for the next measurement if possible) → <b className="text-yellow">probe_signal</b> (red probe, leaning away) →{" "}
          <b className="text-yellow">verify_contact</b> → <b className="text-yellow">read_instruments</b> (Autoset if clipped/untriggered) → <b className="text-yellow">lift_signal</b>.
        </li>
        <li>Automatic pass/fail checks (DC from the DMM, frequency/duty/levels from the scope) → plain-language report.</li>
      </ol>
    ),
  },
  {
    id: "measure",
    title: "Two-point measurement",
    body: (
      <ul className="dash-list">
        <li>Like a person with two probes: red (leader arm) on the signal, black (follower arm) on GND. Every reading is red minus black.</li>
        <li>
          The scope ground is mains earth. The black probe must sit on a GND net, otherwise it shorts that net to earth (the sim flags a ground fault and lifts the probe).
        </li>
        <li>
          Contact check, the way a technician does it: both hall switches closed (sprung collet compressed ≥ 0.6 mm, ~0.6 N), then the readings must not float. An open input shows a DMM wandering by
          tens of mV and 50 Hz mains hum on the scope → reseat (lift 1.5 mm, shift 0.25 mm, guarded descent), up to 3×.
        </li>
        <li>Wrists are ~40 mm wide, so the probes lean up to 28° away from each other (beyond ~30° a needle skates on flat copper). GND candidates ≥ 2 pitches from the signal.</li>
        <li>
          Instrument setup is automatic (SCPI or sim). Without SCPI in real mode, or with Settings → Instruments → Ask operator, a dialog tells the operator what to set and waits.
        </li>
      </ul>
    ),
  },
  {
    id: "gripper",
    title: "Probe gripper (3D printed)",
    body: (
      <ul className="dash-list">
        <li>
          Generator: <span className="text-yellow">sim/tools/make_probe_gripper.py</span> → public/models/elrobot/Probe_*.stl (PETG, 0.2 mm, 4 walls).
        </li>
        <li>Probe_Jaw_01/02: stock ElRobot jaw carriage + stiff 12 mm finger with a 90° V-groove. The servo closes both jaws on the Ø16 carrier: self-centring, no slop.</li>
        <li>Probe_Carrier (red) / Probe_Carrier_Cam (black, with the 1/4&quot; wrist-camera bracket): collar bears on the finger tips (axial form fit), key rib stops rotation.</li>
        <li>
          Probe_Slider: split collet clamping a Ø10 needle probe (M3 screw), 4 mm travel on a 0.2 N/mm spring with 0.4 N preload, 3×2 mm magnet + hall switch (operates at 0.6 mm) = contact
          sensor and overload protection.
        </li>
        <li>BOM per arm: needle test probe Ø10 mm handle, compression spring Ø8×20 mm ~0.2 N/mm, 3×2 mm magnet, A3144/DRV5032 hall switch, M3×16 screw + nut.</li>
      </ul>
    ),
  },
  {
    id: "wiring",
    title: "Wiring",
    body: (
      <ul className="dash-list">
        <li>Red and black probe leads → BNC-to-dual-banana adapter on scope CH1 (red = centre, black = shell/earth).</li>
        <li>Stackable banana patch leads from the adapter posts → DMM V and COM. Both instruments see the same two points, no relays.</li>
        <li>Scope 1 MΩ and DMM 10 MΩ in parallel load the circuit with ~0.9 MΩ - fine for rails and logic, not for high-impedance nodes.</li>
      </ul>
    ),
  },
  {
    id: "skills",
    title: "Skills + API",
    body: (
      <ul className="dash-list">
        {SKILLS.map((s) => (
          <li key={s}>
            <span className="text-yellow">{s}</span>
          </li>
        ))}
        <li className="text-grey">
          Robot: POST :8765/api/skills/&lt;home|move_joints|move_to|move_relative|probe|retract|reseat|check_pair|probe_pad&gt; with {"{args}"}
        </li>
        <li className="text-grey">Instruments: POST :8765/api/instruments/setup, /scope/autoset, /dmm/mode · GET /api/instruments/dmm|scope</li>
      </ul>
    ),
  },
  {
    id: "bench",
    title: "The bench",
    body: (
      <ul className="dash-list">
        <li>2× ElRobot 7-DOF arms (Feetech ST3215, position loop ~40 Nm/rad: the arm sags under probe force, the planner presses further by that amount).</li>
        <li>GW Instek GDS-1104B oscilloscope (front panel and keys textured from the bench photo), bench DMM, soldering station, silicone mat.</li>
        <li>Probe leads are MuJoCo capsule chains (ball joints) - they sag, drag and get pulled by the arms.</li>
        <li>Fixture plate 200×160 mm with ArUco DICT_4X4_50 ids 0-3 (BL, BR, TR, TL), 28 mm.</li>
        <li>Coordinates: world = MuJoCo (m, z up, table top z=0). Fixture frame (mm) = centre of the plate, the AI always works in it.</li>
      </ul>
    ),
  },
  {
    id: "real",
    title: "Going real",
    body: (
      <ol className="dash-list">
        <li>
          Print + glue the markers: <span className="text-yellow">:8765/api/aruco/0.png … 3.png</span>: the BLACK square must be exactly 28 mm (the PNG has a white margin), positions as in bench.yaml.
        </li>
        <li>Print and fit the probe grippers (see above), wire the adapter + patch leads.</li>
        <li>Measure the arm bases, instrument positions, camera poses → sim/config/bench.yaml.</li>
        <li>
          Serial ports in bench.yaml, zero ticks in calibration.yaml (docker: uncomment the devices in docker-compose.yml).
        </li>
        <li>Settings → Cameras: assign the USB webcams, enter their vertical FOV.</li>
        <li>Bottom bar → Real, override 10-20 %, hand on the E-stop (Esc).</li>
        <li>Optional: SCPI addresses for scope / DMM (LAN) in bench.yaml - otherwise the operator gets setup dialogs.</li>
      </ol>
    ),
  },
  {
    id: "trouble",
    title: "Troubleshooting",
    body: (
      <ul className="dash-list">
        <li>&quot;need ≥ 2 fixture markers&quot;: the arms block the overview camera → home both arms.</li>
        <li>&quot;no GND point lets both probes reach…&quot;: add GND candidates farther from the signal (or on the other side of the board).</li>
        <li>&quot;no reliable contact&quot;: located point off → check the zoom crop in the log, enable gripper refine.</li>
        <li>Ground fault: the black probe touched a non-GND net → the plan&apos;s GND point is wrong.</li>
        <li>AI errors 503: OPENAI_API_KEY missing in .env (sim still runs with a demo plan from the board netlist).</li>
        <li>Slow rendering: Settings → Display → medium / low.</li>
      </ul>
    ),
  },
];

export function WikiPanel() {
  const [open, setOpen] = useState("flow");
  return (
    <div>
      <Title sub="Hackathon build - see AGENTS.md / README.md in the repo for the dev notes.">Wiki</Title>
      {PAGES.map((p) => (
        <div key={p.id} className="mb-2" style={{ borderTop: "1px dashed var(--line-dash)" }}>
          <button className="w-full text-left py-2.5 flex items-center justify-between hover:text-yellow" onClick={() => setOpen(open === p.id ? "" : p.id)}>
            <span className="uppercase tracking-[0.08em]">{p.title}</span>
            <span className="text-yellow">{open === p.id ? "−" : "+"}</span>
          </button>
          {open === p.id && <div className="pb-4 text-[12px] leading-[1.6] fade-in">{p.body}</div>}
        </div>
      ))}
    </div>
  );
}
