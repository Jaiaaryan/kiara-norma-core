// Wiki: the atomic robot skills (sim/benchsim/skills.py), each with a <= 5 s clip from the twin.
// Clips: public/skills/<name>.webm, made by tools/skill_videos (record.py -> cut.py).

const SKILLS: { id: string; call: string; what: string; how: string[]; used: string }[] = [
  {
    id: "probe",
    call: "probe(arm, x, y, height_mm, away_from)",
    what: "Puts one probe needle on a point with a controlled force. This is the core skill: everything else positions the arms around it.",
    how: [
      "The needle stays inside a cone around straight down (motion.max_tilt_deg, 10° on the hackathon rig). Straight down first; then the IK may pick any axis inside the cone; last, a few fixed directions on the rim that lean away from the arm's own base and, with away_from, away from the other probe.",
      "Solves an approach pose 34 mm above the expected contact (22 mm keep-out for unknown parts + 12 mm clearance). The press depth also allows for the servos giving way under the 0.6 N probe force.",
      "Guarded descent along the needle axis: 80 mm/s through free air, then 20 mm/s over the last 6 mm. In the twin the probe slides in its holder and a switch trips at 0.6 mm; the move stops 0.5 mm later and the force is topped up if the arm relaxes. The real arms have no contact sensor yet: reaching the press depth counts as contact and the meter reading confirms it.",
      "If the other arm blocks every approach and is not holding a contact, it retracts, goes home and the probe is retried once.",
    ],
    used: "Black probe on GND, red probe on the signal. Quick Test \"point at X\" (executor step point_at) is this skill with one probe, a 2 s hold and a retract, no reading. probe_pad(arm, pad_id) is the same skill aimed by the board's ground truth (sim debugging).",
  },
  {
    id: "check_pair",
    call: "check_pair(signal, references)",
    what: "Planning only, no motion. Finds a GND point where both probes fit at the same time, and the order to put them down in.",
    how: [
      "For each GND candidate, plans the black probe onto it with the red arm at home, then the red probe onto the signal around the black arm as it will stand (pressed down at the end of its descent).",
      "If no GND works that way round, tries every candidate again with the red probe first and the black probe around it. One arm can block the other's approach in one order but not in the reverse.",
      "Returns the first GND and order (reference_first or signal_first) where both plans succeed, plus the tilt of each probe and why each rejected candidate failed.",
    ],
    used: "Before every measurement, so the first probe never lands where the second can't follow. The executor follows the order it returns. The clip shows the placement it plans.",
  },
  {
    id: "reseat",
    call: "reseat(arm, dx_mm, dy_mm, lift_mm = 1.5)",
    what: "Scrubs for a better contact without leaving the point.",
    how: [
      "Lifts a little along the probe axis and shifts in the board plane.",
      "Runs the guarded descent again and restores the contact force.",
    ],
    used: "When contact verification finds an open switch or a floating input (DMM drift + 50 Hz hum).",
  },
  {
    id: "retract",
    call: "retract(arm, distance?)",
    what: "Lifts the probe straight back along its own axis until the tip is above the keep-out box.",
    how: ["A straight line, so a tilted needle never drags sideways across a pad.", "Does nothing when the tip is already clear."],
    used: "After each reading (red probe), before the black probe moves, and before an arm yields.",
  },
  {
    id: "move_to",
    call: "move_to(arm, xyz, axis = down, frame)",
    what: "Moves the probe tip to a point with the needle along a given axis (default straight down).",
    how: [
      "IK from the current pose, the same pose with the wrist rolled, and random restarts. Solutions that collide with the bench or the other arm are rejected.",
      "Then a collision-free joint path to the solution, as in home.",
    ],
    used: "Manual moves and the TCP drag handle in the twin.",
  },
  {
    id: "move_relative",
    call: "move_relative(arm, dx, dy, dz, speed = 0.03)",
    what: "Jogs the tip in a straight line and keeps the tool angle.",
    how: [
      "IK chained every 2 mm along the line, collision-checked at every step. Near the board the needle may touch, but nothing else may.",
      "Fails at the reach limit or near a singularity rather than bending the path.",
    ],
    used: "Manual → tool jog.",
  },
  {
    id: "move_joints",
    call: "move_joints(arm, q)",
    what: "Moves to joint angles (clipped to the joint limits).",
    how: ["Same planner as home: RRT-Connect + shortcutting around the bench and the other arm, then ruckig time scaling."],
    used: "Manual → joint jog.",
  },
  {
    id: "home",
    call: "home(arm)",
    what: "Returns the arm to its parking pose (arms[].home in the bench profile).",
    how: [
      "Collision-free joint path planned against the other arm's current pose.",
      "Jerk-limited (ruckig) within motion.vmax, amax and jmax.",
    ],
    used: "After a run, and when an idle arm has to yield to the other.",
  },
];

export const SKILLS_TOPIC = ["skills", "Robot skills"] as const;

export function SkillsWiki() {
  return (
    <section id="skills" className="bench-page-section">
      <h2>Robot skills</h2>
      <p>
        The AI decides <em>what</em> to measure. Every motion is one of these atomic skills, served by the sim/robot server at{" "}
        <code>POST /api/skills/&lt;name&gt;</code>. Each skill plans on a collision model, times the motion (jerk-limited) and executes it.
        It then reports the result: contact, force, tilt, time. A measurement chains them: <code>check_pair</code> → black <code>probe</code> → red{" "}
        <code>probe</code> (red first when <code>check_pair</code> says so) → verify (<code>reseat</code>) → read → <code>retract</code>.
      </p>
      <div className="mt-4 space-y-6">
        {SKILLS.map((s) => (
          <div key={s.id} id={`skill-${s.id}`} className="grid gap-4 border-t border-dashed border-[var(--line-dash)] pt-4 md:grid-cols-[minmax(0,380px)_minmax(0,1fr)]">
            <video
              src={`/skills/${s.id}.webm`}
              poster={`/skills/${s.id}.jpg`}
              autoPlay
              muted
              loop
              playsInline
              preload="metadata"
              className="w-full aspect-video bg-black border border-[var(--line)]"
            />
            <div>
              <h3 className="!mt-0 text-[var(--yellow)]">
                <code>{s.call}</code>
              </h3>
              <p>{s.what}</p>
              <ul className="list-disc pl-5 space-y-1 text-[var(--grey)]">
                {s.how.map((h) => (
                  <li key={h}>{h}</li>
                ))}
              </ul>
              <p className="mt-2">
                <span className="text-[var(--grey)]">Used for: </span>
                {s.used}
              </p>
            </div>
          </div>
        ))}
      </div>
      <h3>Tuning</h3>
      <p>
        <code>motion:</code> in <code>sim/config/&lt;bench&gt;.yaml</code>: <code>descent_fast_speed</code>, <code>descent_slow_zone</code>,{" "}
        <code>descent_speed</code>, <code>retract_speed</code>, <code>keepout_height</code>, <code>approach_clearance</code>, <code>max_tilt_deg</code>.
        Contact force: <code>gripper.compliance</code>.
      </p>
    </section>
  );
}
