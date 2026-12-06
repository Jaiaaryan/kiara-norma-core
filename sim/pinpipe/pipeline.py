"""Die Pin-Pipeline als Bibliothek, für den Aufruf aus dem Twin (ohne Tastatur).

    pipe = PinPipeline(["links", "rechts"])
    pipe.connect()                                   # beide Arme öffnen, haltend schalten
    found = pipe.locate("Schraubenkopf der Klemme Relay 1 COM", height_mm=25)
    pipe.probe("rechts", found["x_mm"], found["y_mm"], contact_mm=25)
    pipe.retract("rechts")
    pipe.home("rechts")

Kette wie in goto_pin.py: Handyfoto -> Claude sucht das Ziel (find_pin.py) ->
Tisch-Millimeter über die Marker (calibrate_table.py) -> Roboter-Koordinaten
und Werkzeug je Arm (calibrate_robot.py) -> Gelenkwinkel mit der eigenen
Kinematik (elrobot_kinematics.py) -> Fahrt über den Servobus (robot_control.py).

Koordinaten nach außen: Tisch-Millimeter (x, y) und Höhen in mm über der
Tischplatte. Ein Arm fährt immer von oben an und senkt sich in kleinen
Schritten senkrecht ab.

Geprüft wird vor jeder Fahrt: Ziel erreichbar, Spitze kommt unterwegs der
Tischplatte nicht zu nah, und der fahrende Arm bleibt vom anderen Arm weg
(grobe Prüfung über die Gelenkpunkte, ohne die genaue Form der Teile).
Objekte auf dem Tisch kennt die Prüfung nicht.
"""

import math
import threading

import numpy as np

import find_pin
import robot_control
import robots
from calibrate_robot import (arm_model, height_above_table, load_table_to_robot,
                             robot_to_table, table_to_robot)
from calibrate_table import DEFAULT_TABLE, load_table, point_at_height, table_homography, to_mm
from camera import CAMERA_HEIGHT_MM, PHOTO_SOURCE, FrameSource
from goto_pin import (LIMIT_MARGIN, LOW_START_MM, MAX_SIDEWAYS_MM, MAX_STEP_DEG,
                      MIN_PATH_HEIGHT_MM, START_LIFT_MM, tips_between)

DESCENT_STEP_MM = 10.0       # Schrittweite beim senkrechten Absenken (alter Weg, Punkt für Punkt)
LINE_STEP_MM = 2.0           # Wegpunktabstand der geraden Bahn beim Absenken
ARM_GAP_MM = 40.0            # so weit bleiben die Armglieder zweier Arme auseinander
TOOL_GAP_MM = 8.0            # und so weit die beiden Werkzeuge (letztes Stück bis zur Spitze)
DESCENT_SPEED = 0.2          # rad/s beim Absenken und Zurückziehen
JOG_PATH_ERROR_MM = 1.0      # maximale Abweichung von der geraden Werkzeugbahn
JOG_TRIM_RADIUS_MM = 9.0     # Korrekturen bleiben in Zielnähe
CONE_RINGS_DEG = (10.0, 20.0, 30.0)  # Neigungen der Nadel, die probe(cone_deg=...) durchprobiert (je 8 Richtungen)
GOOD_GAP_MM = 60.0           # mehr Abstand zum anderen Arm bringt bei der Wahl der Richtung nichts mehr
TIP_SKIP_MM = 20.0           # die untersten mm der Nadeln zählen bei der Wahl nicht (die Spitzen sind sich nah, gewollt)
TILT_COST_MM = 0.3           # 1 Grad Neigung kostet so viel wie 0,3 mm Abstand (senkrecht bleibt Standard)
SAFETY = True                # False (Twin im Real-Modus): keine Tisch-, Seitwärts- und Arm-Abstandsprüfungen


class PipelineError(RuntimeError):
    pass


def _segment_distance(p1, q1, p2, q2) -> float:
    """Kleinster Abstand zweier Strecken im Raum."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = d1 @ d1, d2 @ d2, d2 @ r
    if a < 1e-12 and e < 1e-12:
        return float(np.linalg.norm(r))
    if a < 1e-12:
        s, t = 0.0, np.clip(f / e, 0, 1)
    else:
        c = d1 @ r
        if e < 1e-12:
            s, t = np.clip(-c / a, 0, 1), 0.0
        else:
            b = d1 @ d2
            denom = a * e - b * b
            s = np.clip((b * f - c * e) / denom, 0, 1) if denom > 1e-12 else 0.0
            t = (b * s + f) / e
            if t < 0:
                s, t = np.clip(-c / a, 0, 1), 0.0
            elif t > 1:
                s, t = np.clip((b - c) / a, 0, 1), 1.0
    return float(np.linalg.norm((p1 + d1 * s) - (p2 + d2 * t)))


class Arm:
    """Ein echter Arm mit Verbindung, Kalibrierung und Kinematik."""

    def __init__(self, name: str):
        self.name = name
        path = robots.file_for(name, "table_to_robot")
        if not path.exists():
            raise PipelineError(f"{path.name} fehlt: zuerst 'python calibrate_robot.py "
                                f"--robot {name}' ausführen")
        self.cal = load_table_to_robot(path)
        self.model = arm_model(self.cal, robots.joint_limits(name))
        self.bus = robot_control.load_arm(name)
        self.home = None    # Haltung beim Verbinden: dorthin geht es zurück
        self.way = []       # gefahrene Wegpunkte seit der Ausgangshaltung (Gelenkwinkel)
        self.down = 0       # so viele der letzten Wegpunkte gehören zum Absenken

    def angles(self) -> np.ndarray:
        return np.array(self.bus.read_joint_angles())

    def skeleton(self, q) -> np.ndarray:
        """Gelenkpunkte und Spitze in Tisch-Koordinaten (mm, Höhe über dem Tisch)."""
        points = self.model.joint_positions(q)
        return np.array([[*robot_to_table(self.cal, p[0], p[1]),
                          height_above_table(self.cal, p)] for p in points])


class PinPipeline:
    def __init__(self, robot_names, source: str = PHOTO_SOURCE):
        self.source = source
        self.lock = threading.Lock()       # immer nur eine Fahrt gleichzeitig
        if not DEFAULT_TABLE.exists():
            raise PipelineError("table_calibration.json fehlt: zuerst calibrate_table.py ausführen")
        self.table = load_table(DEFAULT_TABLE)
        self.on_target = None              # Rückruf (name, Winkel): Ziel der nächsten Teilfahrt (Twin zeigt es an)
        self.arms = {name: Arm(robots.resolve(name)) for name in robot_names}
        for arm in self.arms.values():
            if arm.cal.get("table_calibration_created") != self.table.get("created"):
                raise PipelineError(f"{arm.name}: Die Tisch-Kalibrierung ist neuer als die "
                                    "Roboter-Kalibrierung. calibrate_robot.py wiederholen.")

    # ------------------------------------------------------------ Verbindung
    def connect(self) -> dict:
        """Arme öffnen und dort haltend schalten, wo sie stehen. Liefert die Winkel."""
        # Erst alle Arme lesen (zeigt fehlende Kalibrierung, bevor einer Kraft bekommt)
        angles = {name: arm.angles() for name, arm in self.arms.items()}
        for name, arm in self.arms.items():
            arm.bus.set_torque(True)   # setzt auch die Reglerwerte (robot_control.GAINS)
            q = angles[name]
            lower = np.array([lim[0] for lim in arm.bus.JOINT_LIMITS]) + LIMIT_MARGIN
            upper = np.array([lim[1] for lim in arm.bus.JOINT_LIMITS]) - LIMIT_MARGIN
            arm.home = np.clip(q, lower, upper)
            arm.way, arm.down = [arm.home], 0
            angles[name] = q
        return angles

    def close(self) -> None:
        for arm in self.arms.values():
            arm.bus.close()

    def measured(self) -> dict:
        return {name: arm.angles() for name, arm in self.arms.items()}

    def torque(self, name: str) -> bool:
        return self.arms[name].bus._torque_is_on()

    def set_torque(self, name: str, enabled: bool) -> None:
        arm = self.arms[name]
        arm.bus.set_torque(enabled)
        if enabled:  # von Hand bewegt: die jetzige Haltung ist die neue Ausgangshaltung
            arm.home = arm.angles()
            arm.way, arm.down = [arm.home], 0

    def stop(self) -> None:
        """Laufende Fahrten abbrechen; die Arme bleiben haltend stehen."""
        for arm in self.arms.values():
            arm.bus.stop()

    # ------------------------------------------------------------ Sehen
    def locate(self, description: str, height_mm: float = 0.0, zoom: bool = True) -> dict:
        """Sucht das beschriebene Ziel im Kamerabild. Die Arme müssen dafür aus
        dem Bild sein. Liefert Tisch-Millimeter für ein Ziel in height_mm Höhe."""
        try:
            src = FrameSource(self.source)
            image = src.read()
            src.close()
            found = find_pin.locate(image, description, zoom=zoom)
            H, marker_ids = table_homography(image, self.table)
        except (RuntimeError, OSError) as e:
            raise PipelineError(str(e)) from e
        result = {"found": found["found"], "label": found["label"],
                  "confidence": found["confidence"], "markers": marker_ids,
                  "pixel": found["center"], "x_mm": None, "y_mm": None}
        if found["found"]:
            x, y = point_at_height(H, image.shape, found["center"], height_mm,
                                   CAMERA_HEIGHT_MM, len(marker_ids))
            result["x_mm"], result["y_mm"] = float(x), float(y)
        return result

    # ------------------------------------------------------------ Planen
    def _check_other_arms(self, arm: Arm, a, b, others=None) -> None:
        """Bleibt der Arm auf dem Stück von a nach b von den anderen Armen weg?"""
        if not SAFETY:
            return
        if others is None:
            others = [(o.name, o.skeleton(o.way[-1])) for o in self.arms.values() if o is not arm]
        if not others:
            return
        a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
        for t in np.linspace(0.0, 1.0, 9):
            mine = arm.skeleton(a + (b - a) * t)
            for other_name, theirs in others:
                for i in range(1, len(mine) - 1):          # ab dem Schultergelenk
                    for j in range(1, len(theirs) - 1):
                        tools = i == len(mine) - 2 and j == len(theirs) - 2
                        gap = TOOL_GAP_MM if tools else ARM_GAP_MM
                        d = _segment_distance(mine[i], mine[i + 1], theirs[j], theirs[j + 1])
                        if d < gap:
                            raise PipelineError(
                                f"{arm.name} käme {other_name} auf {d:.0f} mm nahe "
                                f"(erlaubt: {gap:.0f} mm). {other_name} zuerst zurückziehen.")

    def _gap(self, arm: Arm, q, others) -> float:
        """Kleinster Abstand (mm) der Glieder ab dem Schultergelenk zu den anderen Armen, abzüglich
        des verlangten Abstands (Werkzeug zu Werkzeug TOOL_GAP_MM, sonst ARM_GAP_MM)."""
        def trim(sk):   # Nadel ohne die untersten TIP_SKIP_MM
            sk = sk.copy()
            v = sk[-2] - sk[-1]
            n = float(np.linalg.norm(v))
            if n > TIP_SKIP_MM + 1:
                sk[-1] = sk[-1] + v * (TIP_SKIP_MM / n)
            return sk

        mine = trim(arm.skeleton(q))
        others = [(name, trim(theirs)) for name, theirs in others]
        best = math.inf
        for _, theirs in others:
            for i in range(1, len(mine) - 1):
                for j in range(1, len(theirs) - 1):
                    tools = i == len(mine) - 2 and j == len(theirs) - 2
                    d = _segment_distance(mine[i], mine[i + 1], theirs[j], theirs[j + 1])
                    best = min(best, d - (TOOL_GAP_MM if tools else ARM_GAP_MM))
        return best

    def _choose_direction(self, arm: Arm, surface: np.ndarray, hover_mm: float, cone_deg: float):
        """Nadelrichtung (Roboterkoordinaten) im Kegel von cone_deg um senkrecht nach unten, mit der
        der Arm über dem Ziel und am Ziel möglichst weit vom anderen Arm wegbleibt. Senkrecht, solange
        der Abstand reicht. Liefert (Richtung, Neigung in Grad, Abstand in mm oder None)."""
        down = np.array([0.0, 0.0, -1.0])
        others = [(o.name, o.skeleton(o.way[-1])) for o in self.arms.values() if o is not arm]
        if cone_deg <= 0 or not others:
            return down, 0.0, None
        dirs = [(down, 0.0)]
        for t in CONE_RINGS_DEG:
            if t > cone_deg + 1e-6:
                break
            tr = math.radians(t)
            for k in range(8):
                a = k * math.pi / 4
                dirs.append((np.array([math.sin(tr) * math.cos(a), math.sin(tr) * math.sin(a), -math.cos(tr)]), t))
        best = None
        seed = arm.model.ik(surface).angles   # Normalhaltung senkrecht; die geneigten Lösungen starten dort (schnell)
        for d, t in dirs:
            at = arm.model.ik(surface, direction=d, seed=seed)
            if not at.reachable or at.tilt_deg > 5.0:
                continue
            d = arm.model.fk(at.angles)[1]          # die Richtung, die der Arm wirklich schafft
            d = d / np.linalg.norm(d)
            t = math.degrees(math.acos(float(np.clip(-d[2], -1, 1))))
            if t > cone_deg + 1.0:
                continue
            top = arm.model.ik(surface - d * (hover_mm / 1000.0 / math.cos(math.radians(t))), direction=d,
                               seed=at.angles)
            if not top.reachable or top.tilt_deg > 2.0:
                continue
            gap = min(self._gap(arm, at.angles, others), self._gap(arm, top.angles, others))
            score = min(gap, GOOD_GAP_MM) - TILT_COST_MM * t
            if best is None or score > best[0]:
                best = (score, d, t, gap)
            if t == 0.0 and gap >= GOOD_GAP_MM:
                break   # senkrecht ist schon weit genug weg
        if best is None:
            return down, 0.0, None
        return best[1], best[2], best[3]

    def _plan(self, arm: Arm, start, hover: np.ndarray, contact: np.ndarray, direction=(0.0, 0.0, -1.0)) -> dict:
        """Wegpunkte von start über den Punkt über dem Ziel bis zum Ziel (Nadel zeigt in direction)."""
        top = arm.model.ik(hover, direction=direction)
        if not top.reachable:
            raise PipelineError(f"{arm.name}: Punkt über dem Ziel nicht erreichbar "
                                f"(es fehlen {top.position_error * 1000:.0f} mm)")
        # Absenken als gerade Bahn der Spitze in 2-mm-Schritten (Jacobi-Schritte, die Haltung
        # kann nicht umspringen); gefahren wird sie am Stück (robot_control.stream_joints).
        # Nur wenn das an einer Gelenkgrenze endet: wie früher Punkt für Punkt mit ik(seed).
        try:
            line = arm.model.line(top.angles, contact, step_mm=LINE_STEP_MM)
        except ValueError:
            line = None
        descent = [top]
        steps = max(1, math.ceil((hover[2] - contact[2]) * 1000 / DESCENT_STEP_MM))
        for k in range(1, steps + 1):
            if line is not None:
                break
            point = hover + (contact - hover) * (k / steps)
            step = arm.model.ik(point, seed=descent[-1].angles)
            turn = float(np.degrees(np.abs(step.angles - descent[-1].angles).max()))
            if not step.reachable or turn > MAX_STEP_DEG:
                raise PipelineError(f"{arm.name}: Absenken nicht möglich (Schritt {k} von {steps}"
                                    + ("" if step.reachable else ", nicht erreichbar") + ")")
            descent.append(step)

        approach = [np.asarray(start, dtype=float)]
        start_tip, start_axis = arm.model.fk(approach[0])
        if height_above_table(arm.cal, start_tip) < LOW_START_MM:
            raised = arm.model.ik(start_tip + [0.0, 0.0, START_LIFT_MM / 1000.0],
                                  direction=start_axis, seed=approach[0])
            if raised.reachable:
                approach.append(raised.angles)
        approach.append(top.angles)

        checked = approach[1:] if len(approach) == 3 else approach
        tips = np.concatenate([tips_between(arm.model, a, b)
                               for a, b in zip(checked[:-1], checked[1:])])
        lowest = min(height_above_table(arm.cal, tip) for tip in tips)
        if SAFETY and lowest < MIN_PATH_HEIGHT_MM:
            raise PipelineError(f"{arm.name}: Auf der Anfahrt käme die Spitze dem Tisch auf "
                                f"{lowest:.0f} mm nahe. Arm vorher höher zurückziehen.")
        down = [step.angles for step in descent] if line is None else [top.angles] + line
        down_tips = np.concatenate([tips_between(arm.model, a, b)
                                    for a, b in zip(down[:-1], down[1:])])
        axis = (contact - hover) / max(float(np.linalg.norm(contact - hover)), 1e-9)   # Abweichung von der Geraden
        rel = down_tips - contact
        sideways = float(np.linalg.norm(rel - np.outer(rel @ axis, axis), axis=1).max() * 1000)
        if SAFETY and sideways > MAX_SIDEWAYS_MM:
            raise PipelineError(f"{arm.name}: Beim Absenken würde die Spitze {sideways:.0f} mm "
                                "seitlich ausweichen.")
        waypoints = approach[1:] + down[1:]
        for a, b in zip([approach[0]] + waypoints[:-1], waypoints):
            self._check_other_arms(arm, a, b)
        end_axis = arm.model.fk(down[-1])[1]
        tilt = math.degrees(math.acos(float(np.clip(-end_axis[2], -1, 1))))
        return {"approach": approach[1:], "descent": down[1:], "tilt_deg": tilt, "streamed": line is not None,
                "lowest_mm": lowest, "sideways_mm": sideways}

    # ------------------------------------------------------------ Fahren
    def _announce(self, arm: Arm, angles) -> None:
        if self.on_target is not None and len(angles):
            try:
                self.on_target(arm.name, np.asarray(angles, dtype=float))
            except Exception:  # noqa: BLE001 - nur Anzeige
                pass

    def _drive(self, arm: Arm, waypoints, speed) -> None:
        if len(waypoints):
            self._announce(arm, waypoints[-1])
        for angles in waypoints:
            if not arm.bus.move_joints(angles, speed=speed):
                arm.way.append(arm.angles())
                raise PipelineError(f"{arm.name}: nicht angekommen (blockiert oder abgebrochen); "
                                    "der Arm hält seine Stellung")
            arm.way.append(np.asarray(angles, dtype=float))

    def _stream(self, arm: Arm, waypoints) -> None:
        """Dicht liegende Wegpunkte am Stück fahren (gerade Bahn der Spitze)."""
        if not len(waypoints):
            return
        self._announce(arm, waypoints[-1])
        ok = arm.bus.stream_joints([np.asarray(q, dtype=float) for q in waypoints])
        if not ok:
            arm.way.append(arm.angles())
            raise PipelineError(f"{arm.name}: nicht angekommen (blockiert oder abgebrochen); "
                                "der Arm hält seine Stellung")
        arm.way.extend(np.asarray(q, dtype=float) for q in waypoints)

    def probe(self, name: str, x_mm: float, y_mm: float, contact_mm: float,
              hover_mm: float = 20.0, press_mm: float = 0.0, speed=None, cone_deg: float = 0.0,
              keep_direction: bool = False) -> dict:
        """Spitze von oben auf den Punkt (x_mm, y_mm) in contact_mm Höhe setzen.

        Der Arm fährt erst hover_mm darüber und senkt sich dann entlang der Nadel ab,
        press_mm tiefer als die angegebene Höhe (Andruck). Mit cone_deg darf die Nadel
        bis so weit gegen die Senkrechte geneigt sein; gewählt wird die Richtung, mit der
        der Arm am weitesten vom anderen Arm wegbleibt (_choose_direction). keep_direction:
        Richtung wie gerade (Nachsetzen). Es gibt keinen Berührungssensor: "angekommen"
        heißt, die Sollhöhe ist erreicht."""
        arm = self.arms[name]
        with self.lock:
            surface = table_to_robot(arm.cal, x_mm, y_mm, contact_mm)
            if keep_direction:
                d = arm.model.fk(arm.way[-1])[1]
                d = d / np.linalg.norm(d)
                gap = None
            if arm.down:
                self._retract(arm)
            if not keep_direction:
                d, _, gap = self._choose_direction(arm, surface, hover_mm, cone_deg)
            cos_t = max(-float(d[2]), 0.5)
            contact = surface + d * (press_mm / 1000.0 / cos_t)
            hover = surface - d * (hover_mm / 1000.0 / cos_t)
            plan = self._plan(arm, arm.way[-1], hover, contact, direction=d)
            self._drive(arm, plan["approach"], speed)
            if plan["streamed"]:
                self._stream(arm, plan["descent"])
            else:
                self._drive(arm, plan["descent"], DESCENT_SPEED)
            arm.down = len(plan["descent"])
            tip, axis = arm.model.fk(arm.angles())
            tx, ty = robot_to_table(arm.cal, tip[0], tip[1])
            return {"arm": name, "tip_mm": [float(tx), float(ty)],
                    "height_mm": height_above_table(arm.cal, tip),
                    "off_target_mm": float(np.linalg.norm(tip - contact) * 1000),
                    "tilt_deg": float(plan["tilt_deg"]), "lowest_mm": float(plan["lowest_mm"]),
                    "gap_mm": None if gap is None else float(gap)}

    def _retract(self, arm: Arm) -> None:
        """Den Weg des Absenkens rückwärts bis über das Ziel."""
        if not arm.down:
            return
        back = arm.way[-arm.down - 1:-1][::-1]
        down, arm.down = arm.down, 0
        if back:
            self._announce(arm, back[-1])
        if len(back) > 3:   # gerade Bahn des Absenkens: am Stück zurück
            if not arm.bus.stream_joints(back):
                arm.way.append(arm.angles())
                raise PipelineError(f"{arm.name}: Zurückziehen nicht angekommen; "
                                    "der Arm hält seine Stellung")
            del arm.way[-down:]
            return
        for angles in back:
            if not arm.bus.move_joints(angles, speed=DESCENT_SPEED):
                arm.way.append(arm.angles())
                raise PipelineError(f"{arm.name}: Zurückziehen nicht angekommen; "
                                    "der Arm hält seine Stellung")
            arm.way.pop()

    def retract(self, name: str) -> dict:
        arm = self.arms[name]
        with self.lock:
            self._retract(arm)
        return {"arm": name}

    def home(self, name: str, speed=None) -> dict:
        """Auf dem gefahrenen Weg zurück in die Ausgangshaltung."""
        arm = self.arms[name]
        with self.lock:
            self._retract(arm)
            while len(arm.way) > 1:
                target = arm.way[-2]
                self._announce(arm, target)
                self._check_other_arms(arm, arm.way[-1], target)
                if not arm.bus.move_joints(target, speed=speed):
                    arm.way.append(arm.angles())
                    raise PipelineError(f"{arm.name}: Rückfahrt nicht angekommen; "
                                        "der Arm hält seine Stellung")
                arm.way.pop()
        return {"arm": name}

    # ------------------------------------------------------------ Von Hand (Twin: Manual)
    def _limits(self, arm: Arm):
        lower = np.array([lim[0] for lim in arm.bus.JOINT_LIMITS]) + LIMIT_MARGIN
        upper = np.array([lim[1] for lim in arm.bus.JOINT_LIMITS]) - LIMIT_MARGIN
        return lower, upper

    def move_to_angles(self, name: str, target, speed=None, lift_first: bool = False,
                       min_height_mm: float = 2.0) -> dict:
        """Gelenkfahrt zu target (rad, URDF). lift_first: steht die Spitze tief, erst gerade
        anheben (wie bei der Anfahrt). Geprüft: Grenzen, Tischabstand der Spitze, anderer Arm."""
        arm = self.arms[name]
        with self.lock:
            self._retract(arm)
            lower, upper = self._limits(arm)
            target = np.clip(np.asarray(target, dtype=float), lower, upper)
            start = arm.angles()
            path = [start]
            if lift_first:
                tip, axis = arm.model.fk(start)
                if height_above_table(arm.cal, tip) < LOW_START_MM:
                    raised = arm.model.ik(tip + [0.0, 0.0, START_LIFT_MM / 1000.0], direction=axis, seed=start)
                    if raised.reachable:
                        path.append(np.clip(raised.angles, lower, upper))
            path.append(target)
            checked = path[1:] if len(path) == 3 else path
            tips = np.concatenate([tips_between(arm.model, a, b) for a, b in zip(checked[:-1], checked[1:])])
            lowest = min(height_above_table(arm.cal, t) for t in tips)
            ends = [height_above_table(arm.cal, arm.model.fk(q)[0]) for q in (checked[0], target)]
            if SAFETY and lowest < min(min_height_mm, *ends) - 1.0:   # a jog may stay as low as it already is
                raise PipelineError(f"{arm.name}: unterwegs käme die Spitze dem Tisch auf {lowest:.0f} mm nahe")
            for a, b in zip(path[:-1], path[1:]):
                self._check_other_arms(arm, a, b)
            self._drive(arm, path[1:], speed)
            arm.way, arm.down = [target], 0     # neue Ausgangshaltung
            tip, _ = arm.model.fk(arm.angles())
            return {"arm": name, "height_mm": height_above_table(arm.cal, tip)}

    def _plan_jog(self, arm: Arm, q, d, others, step_mm: float, min_height_mm: float) -> list:
        tip, axis = arm.model.fk(q)
        x0, y0 = robot_to_table(arm.cal, tip[0], tip[1])
        h0 = height_above_table(arm.cal, tip)
        if SAFETY and h0 + d[2] < min_height_mm:
            raise PipelineError(f"{arm.name}: die Spitze käme unter {min_height_mm:.0f} mm über den Tisch")
        target = table_to_robot(arm.cal, x0 + d[0], y0 + d[1], h0 + d[2])
        delta = target - tip
        length_squared = float(delta @ delta)
        floor = min(h0, min_height_mm) if SAFETY else -1e9
        if length_squared < 1e-12:
            return []
        lower, upper = self._limits(arm)
        max_segments = max(1, math.ceil(np.linalg.norm(d) / step_mm))
        n = 1
        # A joint move ramps to a stop at its endpoint. Use as few endpoints as the tip path allows.
        while True:
            way, prev = [], q
            for k in range(1, n + 1):
                end = tip + (target - tip) * (k / n)
                r = arm.model.ik(end, direction=axis, seed=prev)
                turn = float(np.degrees(np.abs(r.angles - prev).max()))
                if not r.reachable or turn > MAX_STEP_DEG or np.any(r.angles < lower) or np.any(r.angles > upper):
                    break
                tips = tips_between(arm.model, prev, r.angles)
                progress = ((tips - tip) @ delta) / length_squared
                nearest = tip + np.clip(progress, 0, 1)[:, None] * delta
                if (np.max(np.linalg.norm(tips - nearest, axis=1)) * 1000 > JOG_PATH_ERROR_MM
                        or any(height_above_table(arm.cal, p) < floor - 1e-6 for p in tips)):
                    break
                way.append(r.angles)
                prev = r.angles
            if len(way) == n:
                for a, b in zip([q] + way[:-1], way):
                    self._check_other_arms(arm, a, b, others)
                return way
            if n == max_segments:
                raise PipelineError(f"{arm.name}: dorthin geht es nicht gerade weiter (Schritt {k} von {n})")
            n = min(n * 2, max_segments)

    def jog_tip(self, name: str, dx_mm: float, dy_mm: float, dz_mm: float, speed=None,
                step_mm: float = 5.0, min_height_mm: float = 1.0) -> dict:
        """Spitze gerade um (dx, dy, dz) verschieben (Tisch-mm, z = nach oben), Werkzeugrichtung bleibt."""
        arm = self.arms[name]
        d = np.array([dx_mm, dy_mm, dz_mm], dtype=float)
        if not np.all(np.isfinite(d)):
            raise PipelineError(f"{arm.name}: ungültiger Weg")
        with self.lock:
            if np.any(d):
                arm.bus.begin_jog()
            q = arm.angles()
            if np.any(d):
                others = [(o.name, o.skeleton(o.angles())) for o in self.arms.values() if o is not arm]
                way = self._plan_jog(arm, q, d, others, step_mm, min_height_mm)
                if way:
                    self._announce(arm, way[-1])
                    arm.down = 0
                    try:
                        for angles in way:
                            target_tip, _ = arm.model.fk(angles)

                            def can_trim(start, target):
                                tips = tips_between(arm.model, start, target)
                                if (np.max(np.linalg.norm(tips - target_tip, axis=1)) * 1000 > JOG_TRIM_RADIUS_MM
                                        or (SAFETY and any(height_above_table(arm.cal, p) < min_height_mm for p in tips))):
                                    return False
                                try:
                                    self._check_other_arms(arm, start, target, others)
                                except PipelineError:
                                    return False
                                return True

                            if not arm.bus.move_joints(angles, speed=speed, jog=True, can_trim=can_trim):
                                raise PipelineError(f"{arm.name}: nicht angekommen (blockiert oder abgebrochen); "
                                                    "der Arm hält seine Stellung")
                    finally:
                        q = arm.angles()
                        arm.way = [q]
            tip, _ = arm.model.fk(q)
            tx, ty = robot_to_table(arm.cal, tip[0], tip[1])
            return {"arm": name, "tip_mm": [float(tx), float(ty)], "height_mm": height_above_table(arm.cal, tip)}
