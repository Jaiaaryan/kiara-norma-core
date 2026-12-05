"""Beschreibung -> Kamerabild -> Position -> Roboter fährt über das Ziel.

    python goto_pin.py "der Schraubenkopf der Klemme für OUTPUT 2" --zoom
    python goto_pin.py "..." --zoom --dry-run        # nur planen, nichts fahren
    python goto_pin.py "..." --zoom --height 25 --hover 10
    python goto_pin.py "..." --zoom --robot links    # bei mehreren Robotern (robots.json)

Ablauf:
  1. Foto vom Handy. Der Arm muss dafür zurückgezogen sein: Ziel und
     mindestens zwei Marker müssen sichtbar sein.
  2. Claude sucht das Ziel im Bild (find_pin.py), daraus werden
     Tisch-Millimeter (calibrate_table.py) und Roboter-Koordinaten
     (calibrate_robot.py).
  3. Der Weg wird berechnet und angezeigt: erst über das Ziel, dann in
     kleinen Schritten senkrecht hinunter bis zur Schwebehöhe.
  4. Nach Enter fährt der Arm.
  5. Am Ziel lässt sich die Spitze per Taste in 3-mm-Schritten senken und
     heben: Pfeil runter oder r = runter, Pfeil hoch oder h = hoch.
     Enter fährt auf demselben Weg zurück in die Ausgangshaltung.

Höhen in Millimetern über der Tischplatte: --height ist die Höhe des Ziels
(Standard: PIN_HEIGHT_MM unten), --hover der Abstand, den die Spitze darüber
stehen bleibt (Standard: 60).

Ein Ziel über der Tischplatte erscheint im Bild nach außen verschoben. Das
wird mit --height und der Kamerahöhe (CAMERA_HEIGHT_MM in camera.py)
zurückgerechnet.

Geprüft wird vor der Fahrt nur, dass die Spitze unterwegs nicht zu nah an die
Tischplatte kommt. Kollisionen mit Objekten auf dem Tisch oder des Arms mit
sich selbst werden nicht erkannt. Beim Fahren dabeibleiben.
"""

import argparse
import math
import sys

import numpy as np

import find_pin
import robots
from calibrate_robot import arm_model, height_above_table, load_table_to_robot, table_to_robot
from calibrate_table import (DEFAULT_TABLE, load_table, point_at_height,
                             table_homography, to_mm)
from camera import CAMERA_HEIGHT_MM, PHOTO_SOURCE, FrameSource
from elrobot_kinematics import Elrobot

# Oberkante der Schraubenköpfe der Platine über der Tischplatte, mit dem Lineal
# gemessen. Für andere Ziele: --height.
PIN_HEIGHT_MM = 25.0

LIFTS_MM = (20.0, 40.0, 60.0)  # Zwischenpunkte über dem Ziel
MAX_STEP_DEG = 25.0            # mehr darf sich kein Gelenk zwischen zwei Zwischenpunkten drehen
MAX_SIDEWAYS_MM = 15.0         # so weit darf die Spitze beim Absenken seitlich ausweichen
MIN_PATH_HEIGHT_MM = 15.0      # tiefer darf die Spitze auf der Anfahrt nicht kommen
LOW_START_MM = 60.0            # steht die Spitze tiefer, wird sie zuerst gerade angehoben
START_LIFT_MM = 80.0
LIMIT_MARGIN = 0.02            # rad; so weit bleibt die Rückfahrt von den Grenzen weg
JOG_STEP_MM = 3.0              # Schritt pro Tastendruck am Ziel
JOG_MAX_TURN_DEG = 10.0        # mehr darf sich kein Gelenk bei einem Schritt drehen
JOG_BELOW_TARGET_MM = 10.0     # so weit unter die angenommene Zielhöhe geht es höchstens
JOG_MIN_HEIGHT_MM = 5.0        # und nie näher an die Tischplatte


def plan_descent(arm: Elrobot, target: np.ndarray) -> list:
    """IK-Ergebnisse von oben nach unten; das letzte ist das Ziel. Leer, wenn
    das Ziel nicht erreichbar ist.

    Die Punkte darüber werden aus der Zielhaltung entwickelt, damit der Arm
    beim Absenken nicht umschwenkt."""
    goal = arm.ik(target)
    if not goal.reachable:
        return []
    path = [goal]
    for lift in LIFTS_MM:
        step = arm.ik(target + [0.0, 0.0, lift / 1000.0], seed=path[0].angles)
        turn = np.degrees(np.abs(step.angles - path[0].angles).max())
        if not step.reachable or turn > MAX_STEP_DEG:
            break
        path.insert(0, step)
    return path


def read_key() -> str:
    """Wartet auf eine Taste und liefert 'down', 'up', 'enter' oder ''."""
    if sys.platform == "win32" and sys.stdin.isatty():
        import msvcrt
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):  # Sondertaste, der eigentliche Code folgt
            return {"P": "down", "H": "up"}.get(msvcrt.getwch(), "")
        if key == "\x03":
            raise KeyboardInterrupt
        if key in ("\r", "\n"):
            return "enter"
        return {"r": "down", "h": "up"}.get(key.lower(), "")
    entry = input("r = runter, h = hoch, Enter = zurück: ").strip().lower()
    return {"r": "down", "h": "up", "": "enter"}.get(entry, "")


def jog_height(arm: Elrobot, robot, cal: dict, angles, target: np.ndarray,
               hover_mm: float, floor_mm: float, speed) -> bool:
    """Spitze am Ziel per Taste in kleinen Schritten senken und heben.

    Endet mit Enter (True). False, wenn der Arm nach einem Schritt nicht mehr
    dorthin zurückkommt, wo er vorher stand."""
    angles = np.asarray(angles, dtype=float)
    offset = 0.0
    print(f"Tasten: Pfeil runter / r = {JOG_STEP_MM:.0f} mm runter, Pfeil hoch / h = "
          f"{JOG_STEP_MM:.0f} mm hoch, Enter = zurück in die Ausgangshaltung")
    while True:
        key = read_key()
        if key == "enter":
            return True
        if key not in ("down", "up"):
            continue
        new_offset = offset + (JOG_STEP_MM if key == "up" else -JOG_STEP_MM)
        new_target = target + [0.0, 0.0, new_offset / 1000.0]
        height = height_above_table(cal, new_target)
        if height < floor_mm:
            print(f"  Untergrenze: tiefer als {floor_mm:.0f} mm über dem Tisch geht es nicht.")
            continue
        step = arm.ik(new_target, seed=angles)
        turn = float(np.degrees(np.abs(step.angles - angles).max()))
        if not step.reachable or turn > JOG_MAX_TURN_DEG:
            print("  Dieser Schritt ist nicht erreichbar.")
            continue
        if not robot.move_joints(step.angles, speed=speed):
            print("  NICHT angekommen (aufgesetzt oder blockiert?). Fahre den Schritt zurück.")
            if not robot.move_joints(angles, speed=speed):
                print("  Auch zurück nicht angekommen; der Arm hält seine Stellung.")
                return False
            continue
        angles, offset = step.angles, new_offset
        print(f"  Spitze {hover_mm + offset:.0f} mm über dem angenommenen Ziel "
              f"({height:.0f} mm über dem Tisch)")


def tips_between(arm: Elrobot, a, b, samples: int = 40) -> np.ndarray:
    """Positionen der Spitze, wenn alle Gelenke gleichmäßig von a nach b fahren."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    return np.array([arm.fk(a + (b - a) * t)[0] for t in np.linspace(0.0, 1.0, samples)])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("query", help="Beschreibung des Ziels")
    ap.add_argument("--zoom", action="store_true",
                    help="für kleine Ziele (zwei Claude-Anfragen, siehe find_pin.py)")
    ap.add_argument("--source", default=PHOTO_SOURCE,
                    help="Bildquelle (Standard: Handy-Einzelfoto)")
    ap.add_argument("--height", type=float, default=PIN_HEIGHT_MM,
                    help=f"Höhe des Ziels über der Tischplatte in mm (Standard: {PIN_HEIGHT_MM:.0f})")
    ap.add_argument("--hover", type=float, default=60.0,
                    help="Abstand der Spitze über dem Ziel in mm (Standard: 60)")
    ap.add_argument("--max-tilt", type=float, default=50.0,
                    help="so weit darf das Werkzeug höchstens kippen, in Grad")
    ap.add_argument("--speed", type=float, default=None,
                    help="rad/s für den Motor mit dem weitesten Weg (Standard der Steuerung)")
    ap.add_argument("--allow-low", action="store_true",
                    help="auch bei confidence=low fahren")
    ap.add_argument("--dry-run", action="store_true", help="nur planen, nicht fahren")
    ap.add_argument("--robot", help="Name des Roboters aus robots.json")
    args = ap.parse_args()
    if args.hover < 0 or args.height < 0:
        print("Abbruch: --height und --hover dürfen nicht negativ sein.")
        return 1
    try:
        robot_name = robots.resolve(args.robot)
    except ValueError as e:
        print(f"Abbruch: {e}")
        return 1
    table_to_robot_path = robots.file_for(robot_name, "table_to_robot")
    if robot_name is not None:
        print(f"Roboter: {robot_name}")

    for path, script in ((DEFAULT_TABLE, "calibrate_table.py"),
                         (table_to_robot_path, "calibrate_robot.py")):
        if not path.exists():
            print(f"Abbruch: {path.name} fehlt; zuerst {script} ausführen.")
            return 1
    table = load_table(DEFAULT_TABLE)
    cal = load_table_to_robot(table_to_robot_path)
    if cal.get("table_calibration_created") != table.get("created"):
        print("Abbruch: Die Tisch-Kalibrierung wurde nach der Roboter-Kalibrierung "
              "neu gemacht. calibrate_robot.py noch einmal ausführen.")
        return 1

    # 1 und 2: Foto, Ziel suchen, in Tisch-Millimeter umrechnen
    try:
        src = FrameSource(args.source)
        image = src.read()
        src.close()
        found = find_pin.locate(image, args.query, zoom=args.zoom)
    except (RuntimeError, OSError) as e:
        print(f"Abbruch: {e}")
        return 1
    if not found["found"]:
        print(f"Nicht gefunden: {found['label']}")
        return 2
    print(f"Gefunden ({found['confidence']}): {found['label']}")
    if found["confidence"] == "low" and not args.allow_low:
        print("Abbruch: Claude ist sich nicht sicher (confidence=low). "
              "Mit --allow-low trotzdem fahren.")
        return 2
    try:
        H, marker_ids = table_homography(image, table)
    except RuntimeError as e:
        print(f"Abbruch: {e}")
        return 1
    plane = to_mm(H, [found["center"]])[0]
    x_mm, y_mm = point_at_height(H, image.shape, found["center"], args.height,
                                 CAMERA_HEIGHT_MM, len(marker_ids))
    target = table_to_robot(cal, x_mm, y_mm, args.height + args.hover)
    print(f"Ziel: Pixel ({found['center'][0]:.0f}, {found['center'][1]:.0f}) -> "
          f"Tisch ({x_mm:.1f}, {y_mm:.1f}) mm über Marker {marker_ids} "
          f"(für {args.height:.0f} mm Höhe um {math.hypot(x_mm - plane[0], y_mm - plane[1]):.1f} mm "
          "korrigiert) -> "
          f"Roboter ({target[0] * 1000:.0f}, {target[1] * 1000:.0f}, {target[2] * 1000:.0f}) mm, "
          f"{math.hypot(target[0], target[1]) * 100:.0f} cm von der Basisachse")
    print(f"      Spitze hält {args.hover:.0f} mm über dem Ziel "
          f"({args.height + args.hover:.0f} mm über dem Tisch).")

    # 3: Weg planen
    import robot_control as robot  # erst hier: öffnet den Anschluss zum Arm
    arm = arm_model(cal, robots.joint_limits(robot_name))  # Werkzeug und Wunschhaltung aus der Kalibrierung
    try:
        if robot_name is not None:
            robot.use_robot(robot_name)
        start = np.array(robot.read_joint_angles())
    except (OSError, RuntimeError) as e:
        print(f"Abbruch: Roboter nicht erreichbar: {e}")
        return 1
    lower = np.array([lim[0] for lim in robot.JOINT_LIMITS]) + LIMIT_MARGIN
    upper = np.array([lim[1] for lim in robot.JOINT_LIMITS]) - LIMIT_MARGIN
    home = np.clip(start, lower, upper)  # ein abgelegter Arm kann knapp außerhalb stehen

    descent = plan_descent(arm, target)
    if not descent:
        miss = arm.ik(target)
        print(f"Abbruch: Ziel nicht erreichbar (es fehlen {miss.position_error * 1000:.0f} mm).")
        return 3
    goal = descent[-1]
    if goal.tilt_deg > args.max_tilt:
        print(f"Abbruch: Das Werkzeug müsste {goal.tilt_deg:.0f} Grad kippen "
              f"(erlaubt: {args.max_tilt:.0f}).")
        return 3

    # Anfahrt: tief stehende Spitze erst gerade anheben, dann zum obersten Punkt
    approach = [home]
    start_tip, start_axis = arm.fk(home)
    if height_above_table(cal, start_tip) < LOW_START_MM:
        raised = arm.ik(start_tip + [0.0, 0.0, START_LIFT_MM / 1000.0],
                        direction=start_axis, seed=home)
        if raised.reachable:
            approach.append(raised.angles)
    approach.append(descent[0].angles)

    way_in = approach + [step.angles for step in descent[1:]]
    # Geprüft wird die Strecke nach dem Anheben; das Anheben selbst beginnt
    # zwangsläufig dort, wo der Arm gerade liegt.
    checked = approach[1:] if len(approach) == 3 else approach
    approach_tips = np.concatenate([tips_between(arm, a, b)
                                    for a, b in zip(checked[:-1], checked[1:])])
    lowest = min(height_above_table(cal, tip) for tip in approach_tips)
    descent_tips = (np.concatenate([tips_between(arm, a.angles, b.angles)
                                    for a, b in zip(descent[:-1], descent[1:])])
                    if len(descent) > 1 else np.array([target]))
    sideways = float(np.linalg.norm(descent_tips[:, :2] - target[:2], axis=1).max() * 1000.0)

    top_tip, _ = arm.fk(descent[0].angles)
    print("Plan:")
    print(f"  Start: Spitze {height_above_table(cal, start_tip):.0f} mm über dem Tisch"
          + (", wird zuerst gerade angehoben" if len(approach) == 3 else ""))
    print(f"  Anfahrt bis {height_above_table(cal, top_tip):.0f} mm über dem Tisch über dem Ziel; "
          f"tiefster Punkt unterwegs: {lowest:.0f} mm über dem Tisch")
    print(f"  Absenken in {len(descent) - 1} Schritten, Spitze weicht dabei höchstens "
          f"{sideways:.0f} mm seitlich aus")
    print(f"  Am Ziel: Werkzeug {goal.tilt_deg:.0f} Grad geneigt, "
          f"Winkel {np.round(goal.angles_deg).astype(int).tolist()} Grad")
    if len(descent) == 1:
        print("  Achtung: Kein Punkt über dem Ziel erreichbar, der Arm fährt direkt hin.")
    if lowest < MIN_PATH_HEIGHT_MM:
        print(f"Abbruch: Auf der Anfahrt käme die Spitze dem Tisch auf {lowest:.0f} mm nahe. "
              "Arm vorher höher zurückziehen (von Hand anheben, dann "
              "'python robot_control.py torque on').")
        return 3
    if sideways > MAX_SIDEWAYS_MM:
        print(f"Abbruch: Beim Absenken würde die Spitze {sideways:.0f} mm seitlich ausweichen.")
        return 3
    if args.dry_run:
        print("Nur geplant, nichts gefahren (--dry-run).")
        return 0

    # 4: fahren
    def drive(name: str, waypoints) -> bool:
        print(f"Fahre: {name} ...")
        for angles in waypoints:
            if not robot.move_joints(angles, speed=args.speed):
                print("  NICHT angekommen (Timeout, Arm blockiert?). Es wird nicht "
                      "weitergefahren; der Arm hält seine Stellung.")
                return False
        return True

    if input("Enter = fahren, n = abbrechen: ").strip().lower() == "n":
        print("Abgebrochen, nichts gefahren.")
        return 0
    try:
        if not drive("zum Ziel", way_in[1:]):
            return 4
        tip, _ = arm.fk(robot.read_joint_angles())
        print(f"Angekommen. Laut Gelenkwinkeln steht die Spitze "
              f"{np.linalg.norm(tip - target) * 1000:.1f} mm neben dem Sollpunkt.")
        floor = max(JOG_MIN_HEIGHT_MM, args.height - JOG_BELOW_TARGET_MM)
        if not jog_height(arm, robot, cal, goal.angles, target, args.hover, floor, args.speed):
            return 4
        # Erst zurück auf die Schwebehöhe, dann denselben Weg rückwärts
        if not drive("zurück", [goal.angles] + way_in[-2::-1]):
            return 4
    except (OSError, RuntimeError, ValueError) as e:
        print(f"Abbruch während der Fahrt: {e}")
        return 4
    except KeyboardInterrupt:
        print("\nAbgebrochen (Strg+C). Der Arm hält seine Stellung.")
        return 4
    print("Fertig. Der Arm hält seine Stellung (kraftlos: python robot_control.py torque off).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
