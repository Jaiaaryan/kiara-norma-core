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
        <p>Describe which relay (1–3) should toggle and how often, then select <strong>Generate program</strong>. The code is checked on the twin, deployed to the Pi Zero over ssh (real mode) and verified by the robots. The supported interval is 0.75–3 seconds between transitions. A full on/off cycle takes twice that interval.</p>
        <p>Review the Python source and acceptance criteria. <strong>Run &amp; test in twin</strong> loads the program into the simulator. In Real robot mode, <strong>Upload to Pi, run &amp; test</strong> uploads the file and restarts the configured service over SSH. When the button says <strong>Deploy to Pi &amp; test</strong>, follow the operator dialog to copy and run the file.</p>
        <h3>Quick Test</h3>
        <p>Type what the robot should do and press <strong>Run</strong>. Keep it simple: <em>point at GND</em> or <em>show me the 5V pin</em> touches the point with one probe (red unless you say black), holds 2 s and lifts, with no reading. <em>Measure the 3.3 V rail</em> runs the two-probe measurement. The AI plans only what you asked for; <strong>Plan only</strong> lets you review it first.</p>
        <p><strong>Define a measurement by hand</strong> picks a terminal and limits without the AI. <strong>Board, photo and specification</strong> compiles the program's acceptance criteria into a test.</p>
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
          <li>Plug in the servo adapter: <code>./bench.sh start</code> also starts NormaCore Station. On a new machine, run Auto Calibrate once in Station&apos;s web UI. Stop the kiara console first: only one program may command an arm.</li>
          <li>Connect and hold torque in <Link href="/settings#robot">Settings → Real robot</Link>, then teach the arm base poses in <Link href="/settings#armteach">Settings → Arm position</Link>. Snap each probe into the printed holder bolted to the motor-7 horn, needle down. Dry-run with clearance before probing.</li>
          <li>The top camera is the only camera. Set its address in <Link href="/settings#topcam">Settings → Top camera</Link> and calibrate it on the checkerboard. Keep the multimeter display face-up in its view: the AI reads the meter from a crop of the top-camera frame.</li>
          <li>Install Pimoroni’s Python library on the Pi. To deploy over SSH, configure the key-based connection, file path and service restart command in the active bench profile.</li>
          <li>Switch to <strong>Real robot</strong> after calibration. Start at low speed with the E-stop and physical power cutoff in reach. The real probes have no contact sensor yet: reaching the planned press depth counts as contact, and a floating meter reading means a miss.</li>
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
        <p>Select <strong>Present</strong> in the simulator: the pitch opens in a new tab (<code>/present</code>). → or Space goes to the next slide, ← back. It only watches the twin (no bench switch, no arm moves), so the live twin keeps running in the first tab.</p>
        <p>Drag, scroll or right-drag to look around at any time; the slides wait. Press <strong>R</strong> (or Resume) and the camera flies back to the current shot.</p>
        <p>Slides: title, situation, problem, solution, a quick montage of five boards with one test each (it advances by itself, → skips ahead), then “Now: the digital twin”. → on that slide turns the tab into the live twin.</p>
      </section>
    </BenchPage>
  );
}
