import Link from "next/link";
import { BenchPage } from "../BenchPage";
import { SKILLS_TOPIC, SkillsWiki } from "./SkillsWiki";

const TOPICS = [
  ["workflows", "Bench workflows"],
  ["wiring", "Automation HAT wiring"],
  ["physical-rig", "Connect the physical rig"],
  ["evidence", "Read the evidence"],
  SKILLS_TOPIC,
  ["presentation", "Present and run the demo"],
] as const;

export function WikiPanel() {
  return (
    <BenchPage title="Wiki" description="Operate the PCB Bench Twin, connect the physical rig and interpret the measurements." sections={TOPICS}>
      <section id="workflows" className="bench-page-section">
        <h2>Bench workflows</h2>
        <h3>Vibe</h3>
        <p>Describe how often Relay 1 should toggle, then select <strong>Generate program</strong>. The supported interval is 0.75–3 seconds between transitions. A full on/off cycle takes twice that interval.</p>
        <p>Review the Python source and acceptance criteria. <strong>Run &amp; test in twin</strong> loads the program into the simulator. In Real robot mode, <strong>Upload to Pi, run &amp; test</strong> uploads the file and restarts the configured service over SSH. When the button says <strong>Deploy to Pi &amp; test</strong>, follow the operator dialog to copy and run the file.</p>
        <h3>Quick Test</h3>
        <p>Choose a signal terminal, a measurement and at least one acceptance limit. The bench chooses a ground point and runs the measurement against the currently running program. Use <strong>Plan from a prompt or board specification</strong> to build a multi-step plan and review its expectations before running it.</p>
        <h3>Manual</h3>
        <p>Select an arm to jog its joints or tool. Click a point on the board in the twin to set a probe target. The panel also provides direct instrument controls and camera snapshots.</p>
      </section>

      <section id="wiring" className="bench-page-section">
        <h2>Automation HAT wiring</h2>
        <ol className="list-decimal pl-5 space-y-2">
          <li>With power off, connect HAT 5 V to relay 1 NO and HAT GND to relay 1 NC. Use the labels printed on the board.</li>
          <li>Put the red meter lead in V and the black lead in COM. The red probe touches relay 1 COM. The black probe touches a separate HAT GND screw.</li>
          <li>Set the Extech EX330 to DC voltage and select its fixed 40 V range. Frame the LCD squarely and keep the decimal point and unit in view.</li>
        </ol>
        <p>The low-voltage test should alternate between approximately 0 and 5 V. Use only the Pi’s 5 V supply for this fixture.</p>
        <a href="https://learn.pimoroni.com/article/getting-started-with-automation-hat-and-phat#relays" target="_blank" rel="noreferrer">Pimoroni Automation HAT relay guide ↗</a>
      </section>

      <section id="physical-rig" className="bench-page-section">
        <h2>Connect the physical rig</h2>
        <ol className="list-decimal pl-5 space-y-2">
          <li>In Simulation, select the <strong>Hackathon</strong> bench. Match its arm bases, board height and marker positions to the physical fixture in <code>sim/config/hackathon.yaml</code>.</li>
          <li>Print the <a href="/venue/fixture-markers-80mm.pdf" target="_blank" rel="noreferrer">80 mm marker sheets from the NormaCore bench</a> at actual size. Verify the printed scale and record marker centers in the fixture frame.</li>
          <li>Set the servo ports and joint calibration. Dry-run with clearance before probing. Snap each probe into the printed holder bolted to the motor-7 horn, needle down.</li>
          <li>In <Link href="/settings#cameras">Settings → Cameras</Link>, assign the overview and meter USB feeds. Assign the wrist feed if fitted or disable gripper refinement. Use the overview at 1920 × 1080 when supported and verify its FOV.</li>
          <li>Install Pimoroni’s Python library on the Pi. To deploy over SSH, configure the key-based connection, file path and service restart command in the active bench profile.</li>
          <li>Switch to <strong>Real robot</strong> after calibration. Start at low speed with the E-stop and physical power cutoff in reach.</li>
        </ol>
      </section>

      <section id="evidence" className="bench-page-section">
        <h2>Read the evidence</h2>
        <p>The bench records a timestamped voltage trace and checks the interval between edges, duty cycle and voltage levels. Vibe keeps the source used for the run, so you can match the reading to the deployed version.</p>
        <p>The board’s default Relay 1 spec is a 0.85–1.15 s interval, 40–60% duty cycle, −0.3–0.3 V low and 4.5–5.5 V high. Vibe uses the requested interval with ±15% tolerance and the same duty cycle and voltage limits.</p>
        <p>The EX330 has no remote interface. Physical runs time visible LCD changes with timestamped images. Lost contact, an unreadable display or unexpected voltage levels call for checking the setup first.</p>
      </section>

      <SkillsWiki />

      <section id="presentation" className="bench-page-section">
        <h2>Present and run the demo</h2>
        <p>From the simulator, select <strong>Present</strong> and use ← and → to move between slides. The last slide runs a relay test and timing repair in the lab twin using the simulated meter.</p>
        <p>After the simulation passes, the presentation opens Vibe at the first-floor hackathon rig. Select <strong>Real robot</strong> and confirm, then expand <strong>Relay repair demo</strong> to test and repair the physical bench program.</p>
      </section>
    </BenchPage>
  );
}
