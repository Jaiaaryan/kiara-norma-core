"""Einmalige Kalibrierung Tisch -> Roboter, durch Antippen bekannter Punkte.

    python calibrate_robot.py            # Punkte antippen und auswerten
    python calibrate_robot.py --refit    # gespeicherte Aufnahmen neu auswerten
    python calibrate_robot.py --robot links   # bei mehreren Robotern (robots.json)

Ablauf: Die Motoren werden kraftlos geschaltet (Arm festhalten!). Dann setzt
man die Werkzeugspitze von Hand nacheinander auf nummerierte Ecken des
Schachbretts; das Bild output/robot_calibration_points.jpg zeigt, welche Ecke
welche Nummer hat. Bei jedem Antippen werden die Gelenkwinkel gelesen.

Daraus ergeben sich
  - Drehung und Verschiebung zwischen Tisch-Millimetern und Roboter-Koordinaten
  - Höhe und Neigung der Tischplatte in Roboter-Koordinaten (ab 5 Aufnahmen;
    die Neigung fängt auch auf, wenn die Winkel des Arms leicht versetzt sind)
  - wahlweise die Lage der Werkzeugspitze am letzten Arm-Glied
  - die Richtung des Werkzeugs (z. B. der Nadel einer Messspitze): Dafür hält
    man die Nadel zu Beginn zweimal genau senkrecht. Ohne diesen Schritt gilt
    die Achse von Motor 7 wie beim Original-Greifer.

Ob die Werkzeugspitze mitbestimmt oder der Wert aus elrobot_kinematics.py
(bzw. --tool) behalten wird, entscheidet eine Gegenprobe: Jeder Punkt wird
einmal weggelassen und aus den übrigen vorhergesagt. Es gewinnt die Variante,
die dabei genauer ist.

Empfohlen: mindestens 6 Aufnahmen an mindestens 4 Punkten, das Werkzeug dabei
mal steil, mal flach halten. Ein Punkt darf mehrfach angetippt werden.

Ergebnis: table_to_robot.json. Voraussetzung: table_calibration.json
(calibrate_table.py) und robot_control.py.
"""

import argparse
import json
import math
import sys
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares

from calibrate_table import DEFAULT_TABLE, load_table, table_homography, to_mm
from camera import PHOTO_SOURCE, FrameSource
from detect_markers import OUTPUT_DIR, save_image
import robots
from elrobot_kinematics import TOOL_OFFSET, Elrobot

DEFAULT_TABLE_TO_ROBOT = Path(__file__).parent / "table_to_robot.json"

# Innere Ecken des Schachbretts in Tisch-mm (Vielfache von 25)
POINTS = {1: (0, 0), 2: (100, 0), 3: (200, 0), 4: (200, 125),
          5: (100, 125), 6: (0, 125), 7: (50, 50), 8: (150, 75)}

MIN_TOUCHES_FOR_TILT = 5   # ab so vielen Aufnahmen: Neigung der Ebene und Gegenprobe
MIN_TOUCHES_FOR_TOOL = 6
MIN_TILT_SPREAD_DEG = 25.0  # so verschieden muss das Werkzeug geneigt gewesen sein
OUTLIER_MIN_RMS_MM = 10.0   # erst ab so schlechter Anpassung nach einem Ausreißer suchen
OUTLIER_FACTOR = 0.5        # ohne ihn muss der Fehler mindestens auf diesen Anteil sinken


def load_table_to_robot(path: Path = DEFAULT_TABLE_TO_ROBOT) -> dict:
    cal = json.loads(Path(path).read_text(encoding="utf-8"))
    cal["translation"] = np.array(cal["translation"], dtype=float)
    cal["tool_offset"] = np.array(cal["tool_offset"], dtype=float)
    cal["tilt"] = np.array(cal.get("tilt", [0.0, 0.0]), dtype=float)
    cal["tool_axis"] = np.array(cal.get("tool_axis", [0.0, 1.0, 0.0]), dtype=float)
    cal["preferred"] = (None if cal.get("preferred") is None
                        else np.array(cal["preferred"], dtype=float))
    return cal


def arm_model(cal: dict, joint_limits: dict | None = None) -> Elrobot:
    """Kinematik mit Werkzeug und Wunschhaltung aus einer geladenen Kalibrierung."""
    return Elrobot(tool_offset=cal["tool_offset"], tool_axis=cal["tool_axis"],
                   preferred=cal["preferred"], joint_limits=joint_limits)


def tool_axis_from(arm: Elrobot, vertical_samples: list) -> np.ndarray:
    """Werkzeugrichtung im letzten Arm-Glied aus Haltungen, in denen das Werkzeug
    genau senkrecht nach unten zeigte."""
    axes = np.array([arm.flange_pose(q)[0].T @ np.array([0.0, 0.0, -1.0])
                     for q in vertical_samples])
    mean = axes.mean(axis=0)
    return mean / np.linalg.norm(mean)


def table_to_robot(cal: dict, x_mm: float, y_mm: float, height_mm: float = 0.0) -> np.ndarray:
    """Tisch-mm (und Höhe über der Tischplatte) -> Roboter-Koordinaten in Metern."""
    c, s = math.cos(cal["theta"]), math.sin(cal["theta"])
    x, y = x_mm / 1000.0, y_mm / 1000.0
    bx, by, bz = cal["translation"]
    tilt_x, tilt_y = cal.get("tilt", (0.0, 0.0))
    return np.array([c * x - s * y + bx, s * x + c * y + by,
                     bz + tilt_x * x + tilt_y * y + height_mm / 1000.0])


def robot_to_table(cal: dict, x: float, y: float) -> np.ndarray:
    """Roboter-Koordinaten (m) -> Tisch-mm."""
    c, s = math.cos(cal["theta"]), math.sin(cal["theta"])
    dx, dy = x - cal["translation"][0], y - cal["translation"][1]
    return np.array([c * dx + s * dy, -s * dx + c * dy]) * 1000.0


def height_above_table(cal: dict, point) -> float:
    """Höhe eines Punkts (Roboter-Koordinaten, m) über der Tischplatte in mm."""
    x_mm, y_mm = robot_to_table(cal, point[0], point[1])
    return float((point[2] - table_to_robot(cal, x_mm, y_mm)[2]) * 1000.0)


def touch_error_mm(arm: Elrobot, cal: dict, touch) -> float:
    """Abstand zwischen der gemessenen Spitze und dem, was cal vorhersagt."""
    point, angles = touch
    R, p = arm.flange_pose(angles)
    tip = p + R @ np.asarray(cal["tool_offset"], dtype=float)
    return float(np.linalg.norm(tip - table_to_robot(cal, point[0], point[1])) * 1000.0)


def fit(arm: Elrobot, touches: list, tool_start, fit_tool: bool, fit_tilt: bool) -> dict:
    """touches: Liste aus (Tischpunkt (x, y) in mm, 7 Gelenkwinkel).

    Gesucht: Drehung theta um z, Verschiebung b, bei fit_tilt die Neigung der
    Tischebene und bei fit_tool die Werkzeugspitze t, sodass für jede Aufnahme
        Flansch + R_Flansch * t  =  Rz(theta) * Tischpunkt + b  (+ Neigung in z)
    """
    table = np.array([p for p, _ in touches], dtype=float) / 1000.0
    flanges = [arm.flange_pose(q) for _, q in touches]
    tool_start = np.asarray(tool_start, dtype=float)

    # Startwert: Drehung und Verschiebung in der Ebene mit dem Start-Werkzeug
    tips = np.array([p + R @ tool_start for R, p in flanges])
    tc, mc = tips[:, :2].mean(axis=0), table.mean(axis=0)
    a, b = table - mc, tips[:, :2] - tc
    theta0 = math.atan2(float(np.sum(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])),
                        float(np.sum(a * b)))
    c, s = math.cos(theta0), math.sin(theta0)
    start = [theta0, tc[0] - (c * mc[0] - s * mc[1]), tc[1] - (s * mc[0] + c * mc[1]),
             float(tips[:, 2].mean())]

    def unpack(params):
        k = 4
        tool = tool_start
        if fit_tool:
            tool, k = params[4:7], 7
        tilt = params[k:k + 2] if fit_tilt else np.zeros(2)
        return params[0], params[1:4], tool, tilt

    def residuals(params):
        theta, (bx, by, bz), tool, tilt = unpack(params)
        c, s = math.cos(theta), math.sin(theta)
        out = []
        for (R, p), (x, y) in zip(flanges, table):
            tip = p + R @ tool
            out.extend([tip[0] - (c * x - s * y + bx), tip[1] - (s * x + c * y + by),
                        tip[2] - (bz + tilt[0] * x + tilt[1] * y)])
        return np.array(out) * 1000.0  # in mm

    solution = None
    for turn in (0.0, math.pi / 2, math.pi, -math.pi / 2):
        c, s = math.cos(theta0 + turn), math.sin(theta0 + turn)
        x0 = np.array([theta0 + turn, tc[0] - (c * mc[0] - s * mc[1]),
                       tc[1] - (s * mc[0] + c * mc[1]), start[3]]
                      + (list(tool_start) if fit_tool else [])
                      + ([0.0, 0.0] if fit_tilt else []))
        candidate = least_squares(residuals, x0, xtol=1e-12, ftol=1e-12)
        if solution is None or candidate.cost < solution.cost:
            solution = candidate
        if not fit_tool:
            break  # mit festem Werkzeug ist der erste Startwert verlässlich
    theta, translation, tool, tilt = unpack(solution.x)
    errors = np.linalg.norm(solution.fun.reshape(-1, 3), axis=1)
    return {
        "theta": float(theta),
        "translation": np.asarray(translation, dtype=float).tolist(),
        "tilt": np.asarray(tilt, dtype=float).tolist(),
        "tool_offset": np.asarray(tool, dtype=float).tolist(),
        "tool_fitted": fit_tool,
        "errors_mm": errors.tolist(),
        "rms_mm": float(np.sqrt(np.mean(errors ** 2))),
        "max_mm": float(errors.max()),
    }


def leave_one_out(arm: Elrobot, touches: list, tool_start, fit_tool: bool,
                  fit_tilt: bool) -> np.ndarray:
    """Gegenprobe: jede Aufnahme weglassen, aus den übrigen kalibrieren und den
    Fehler an der weggelassenen messen (mm)."""
    errors = []
    for i, touch in enumerate(touches):
        rest = touches[:i] + touches[i + 1:]
        errors.append(touch_error_mm(arm, fit(arm, rest, tool_start, fit_tool, fit_tilt), touch))
    return np.array(errors)


def find_outlier(arm: Elrobot, touches: list, tool_start, fit_tool: bool):
    """Nummer der Aufnahme, ohne die alle übrigen deutlich besser zusammenpassen
    (daneben angetippt oder beim Aufnehmen bewegt), sonst None."""
    if len(touches) < MIN_TOUCHES_FOR_TOOL + 2:
        return None
    full = fit(arm, touches, tool_start, fit_tool, fit_tilt=False)["rms_mm"]
    if full < OUTLIER_MIN_RMS_MM:
        return None
    rest = [fit(arm, touches[:i] + touches[i + 1:], tool_start, fit_tool, fit_tilt=False)["rms_mm"]
            for i in range(len(touches))]
    best = int(np.argmin(rest))
    return best if rest[best] < OUTLIER_FACTOR * full else None


def tilt_spread_deg(arm: Elrobot, touches: list) -> float:
    """Größter Drehwinkel zwischen den Stellungen des letzten Arm-Glieds zweier
    Aufnahmen. Nur wenn es deutlich verschieden stand, lässt sich die Lage der
    Werkzeugspitze bestimmen."""
    rotations = [arm.flange_pose(q)[0] for _, q in touches]
    return max((math.degrees(math.acos(float(np.clip((np.trace(u.T @ v) - 1) / 2, -1, 1))))
                for i, u in enumerate(rotations) for v in rotations[i + 1:]), default=0.0)


def point_spread_mm(touches: list) -> float:
    """Wie weit die angetippten Punkte quer zu ihrer Hauptrichtung streuen."""
    pts = np.array(sorted({tuple(p) for p, _ in touches}), dtype=float)
    if len(pts) < 3:
        return 0.0
    return float(np.linalg.svd(pts - pts.mean(axis=0), compute_uv=False)[-1])


def save_points_image(table: dict) -> Path | None:
    """Foto mit den nummerierten Antipp-Punkten; None, wenn es nicht klappt."""
    try:
        src = FrameSource(PHOTO_SOURCE)
        image = src.read()
        src.close()
        H, _ = table_homography(image, table)
    except (RuntimeError, OSError, ValueError) as e:  # TableError ist ein RuntimeError
        print(f"Kein Bild mit Punkten möglich ({e}).")
        return None
    scale = max(1.0, image.shape[1] / 1600)
    pixels = to_mm(np.linalg.inv(H), [POINTS[n] for n in sorted(POINTS)]).astype(int)
    for n, (u, v) in zip(sorted(POINTS), pixels):
        cv2.circle(image, (u, v), int(14 * scale), (0, 0, 255), int(3 * scale))
        cv2.circle(image, (u, v), int(3 * scale), (0, 0, 255), -1)
        for color, thick in (((255, 255, 255), int(7 * scale)), ((0, 0, 255), int(3 * scale))):
            cv2.putText(image, str(n), (u + int(18 * scale), v - int(14 * scale)),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.4 * scale, color, thick, cv2.LINE_AA)
    OUTPUT_DIR.mkdir(exist_ok=True)
    path = OUTPUT_DIR / "robot_calibration_points.jpg"
    save_image(path, image)
    return path


def read_steady_angles(robot) -> np.ndarray:
    """Mittel aus einigen Lesungen; verwackelte Aufnahmen werden abgelehnt."""
    samples = np.array([robot.read_joint_angles() for _ in range(10)])
    if np.ptp(samples, axis=0).max() > math.radians(0.5):
        raise RuntimeError("Arm hat sich beim Lesen bewegt")
    return samples.mean(axis=0)


def collect_vertical(robot) -> list:
    """Haltungen mit genau senkrechtem Werkzeug, um dessen Richtung zu bestimmen."""
    print("\nRichtung des Werkzeugs: Halte die Nadel genau senkrecht nach unten "
          "(Ort egal).\nZweimal aufnehmen, dazwischen den Arm umgreifen. "
          "s = überspringen (Richtung bleibt die Achse von Motor 7).")
    samples = []
    while len(samples) < 2:
        entry = input(f"  Nadel senkrecht, ruhig halten, Enter ({len(samples) + 1}/2) oder s: ")
        if entry.strip().lower() == "s":
            return []
        try:
            samples.append(read_steady_angles(robot))
        except (OSError, RuntimeError) as e:
            print(f"  nicht übernommen: {e}")
    return samples


def collect_touches(robot, arm: Elrobot, tool_axis=None) -> list:
    touches = []
    print("\nPunktnummer eingeben, dann die Spitze aufsetzen. "
          "l = letzte Aufnahme löschen, f = fertig.")
    while True:
        entry = input(f"[{len(touches)} Aufnahmen] Punkt (1-{len(POINTS)}), l oder f: ").strip().lower()
        if entry == "f":
            return touches
        if entry == "l":
            if touches:
                touches.pop()
                print("  letzte Aufnahme gelöscht")
            continue
        if not entry.isdigit() or int(entry) not in POINTS:
            print("  unbekannte Eingabe")
            continue
        number = int(entry)
        input(f"  Spitze auf Punkt {number} setzen, ruhig halten, Enter ...")
        try:
            angles = read_steady_angles(robot)
        except (OSError, RuntimeError) as e:
            print(f"  nicht übernommen: {e}")
            continue
        touches.append((POINTS[number], angles))
        axis = np.array([0.0, 1.0, 0.0]) if tool_axis is None else tool_axis
        down = (arm.flange_pose(angles)[0] @ axis)[2]
        tilt = math.degrees(math.acos(float(np.clip(-down, -1, 1))))
        print(f"  übernommen (Werkzeug {tilt:.0f} Grad gegen die Senkrechte geneigt)")


def touch_by_hand(table: dict, arm: Elrobot, robot_name: str | None,
                  ask_axis: bool = True) -> tuple | None:
    """Liefert (Aufnahmen an den Punkten, Haltungen mit senkrechtem Werkzeug)."""
    import robot_control as robot  # erst hier: öffnet den Anschluss zum Arm
    try:
        if robot_name is not None:
            robot.use_robot(robot_name)
        robot.read_joint_angles()
        input("Die Motoren 1 bis 7 werden kraftlos, der Arm sackt ab.\n"
              "Arm festhalten, dann Enter ...")
        robot.set_torque(False)
    except (OSError, RuntimeError) as e:
        print(f"Abbruch: Roboter nicht erreichbar: {e}")
        return None

    input("Arm so ablegen, dass Schachbrett und Marker frei sind (für das Foto), "
          "dann Enter ...")
    image_path = save_points_image(table)
    if image_path:
        print(f"Bild mit den nummerierten Punkten: {image_path}")
    else:
        print("Punkte in Tisch-mm (Achsen siehe output/table_calibration.jpg): "
              + ", ".join(f"{n}={POINTS[n]}" for n in sorted(POINTS)))
    vertical = collect_vertical(robot) if ask_axis else []
    axis = tool_axis_from(arm, vertical) if vertical else None
    touches = collect_touches(robot, arm, axis)
    print("\nDie Motoren bleiben kraftlos.")
    return touches, vertical


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tool", type=float, nargs=3, metavar=("X", "Y", "Z"),
                    help="Werkzeugspitze am letzten Arm-Glied in Metern festlegen "
                         "(dann wird sie nicht mitbestimmt)")
    ap.add_argument("--tool-axis", type=float, nargs=3, metavar=("X", "Y", "Z"),
                    help="Richtung des Werkzeugs im letzten Arm-Glied festlegen "
                         "(dann entfällt das Aufnehmen mit senkrechter Nadel)")
    ap.add_argument("--refit", action="store_true",
                    help="nicht neu antippen, sondern die gespeicherten Aufnahmen "
                         "neu auswerten")
    ap.add_argument("--robot", help="Name des Roboters aus robots.json")
    ap.add_argument("--out", type=Path, default=None,
                    help="Zieldatei (Standard: table_to_robot.json bzw. "
                         "table_to_robot_<name>.json)")
    args = ap.parse_args()
    try:
        robot_name = robots.resolve(args.robot)
    except ValueError as e:
        print(f"Abbruch: {e}")
        return 1
    if args.out is None:
        args.out = robots.file_for(robot_name, "table_to_robot")
    if robot_name is not None:
        print(f"Roboter: {robot_name}")

    if not DEFAULT_TABLE.exists():
        print("Abbruch: table_calibration.json fehlt; zuerst calibrate_table.py ausführen.")
        return 1
    table = load_table(DEFAULT_TABLE)
    arm = Elrobot(joint_limits=robots.joint_limits(robot_name))

    if args.refit:
        if not args.out.exists():
            print(f"Abbruch: {args.out} mit gespeicherten Aufnahmen fehlt.")
            return 1
        stored = json.loads(args.out.read_text(encoding="utf-8"))
        touches = [(tuple(t["table_mm"]), np.array(t["angles"]))
                   for t in stored["touches"] + stored.get("left_out", [])]
        vertical = [np.array(q) for q in stored.get("vertical_samples", [])]
        table_created = stored.get("table_calibration_created")
    else:
        taken = touch_by_hand(table, arm, robot_name, ask_axis=args.tool_axis is None)
        if taken is None:
            return 1
        touches, vertical = taken
        table_created = table.get("created")
    if args.tool_axis:
        tool_axis = np.array(args.tool_axis) / np.linalg.norm(args.tool_axis)
    elif vertical:
        tool_axis = tool_axis_from(arm, vertical)
    else:
        tool_axis = np.array([0.0, 1.0, 0.0])

    if len(touches) < 3 or point_spread_mm(touches) < 20:
        print("Abbruch: mindestens 3 verschiedene Punkte nötig, die nicht auf einer "
              "Linie liegen.")
        return 1

    tool_start = np.array(args.tool if args.tool else TOOL_OFFSET)
    spread = tilt_spread_deg(arm, touches)
    cross_check = len(touches) >= MIN_TOUCHES_FOR_TILT
    variants = [("Werkzeug wie vorgegeben", False)]
    if args.tool is None and len(touches) >= MIN_TOUCHES_FOR_TOOL and spread >= MIN_TILT_SPREAD_DEG:
        variants.append(("Werkzeug mitbestimmt", True))

    left_out = []
    worst = find_outlier(arm, touches, tool_start, fit_tool=len(variants) > 1)
    if worst is not None:
        left_out = [touches[worst]]
        touches = touches[:worst] + touches[worst + 1:]
        spread = tilt_spread_deg(arm, touches)
        print(f"\nPunkt {left_out[0][0]} passt nicht zu den übrigen (daneben angetippt oder "
              "beim Aufnehmen bewegt) und wird weggelassen.")

    print(f"\n{len(touches)} Aufnahmen, Werkzeugneigung unterschied sich um bis zu "
          f"{spread:.0f} Grad.")
    candidates = []
    for name, fit_tool in variants:
        result = fit(arm, touches, tool_start, fit_tool, fit_tilt=cross_check)
        loo = (leave_one_out(arm, touches, tool_start, fit_tool, fit_tilt=True)
               if cross_check else None)
        candidates.append((name, result, loo))
        line = (f"  {name}: Werkzeug {np.round(np.array(result['tool_offset']) * 1000, 1).tolist()} mm, "
                f"Anpassung im Mittel {result['rms_mm']:.1f} mm")
        if loo is not None:
            line += (f", Gegenprobe im Mittel {np.sqrt(np.mean(loo ** 2)):.1f} mm, "
                     f"maximal {loo.max():.1f} mm")
        print(line)
    name, result, loo = min(candidates, key=lambda c: (np.sqrt(np.mean(c[2] ** 2))
                                                       if c[2] is not None else 0.0))
    print(f"Gewählt: {name}.")
    if len(variants) == 1 and args.tool is None:
        print("  (Werkzeugspitze nicht mitbestimmt: dafür braucht es mindestens "
              f"{MIN_TOUCHES_FOR_TOOL} Aufnahmen mit mindestens {MIN_TILT_SPREAD_DEG:.0f} Grad "
              "Unterschied in der Neigung.)")
    for (point, _), error in zip(touches, result["errors_mm"]):
        print(f"  Punkt {point}: {error:5.1f} mm")

    off_axis = math.degrees(math.acos(float(np.clip(tool_axis[1], -1, 1))))
    print(f"Richtung des Werkzeugs im letzten Arm-Glied: {np.round(tool_axis, 3).tolist()} "
          f"({off_axis:.0f} Grad zur Achse von Motor 7"
          + (")" if (vertical or args.tool_axis) else ", nicht gemessen: Standard)"))
    preferred = None
    try:
        preferred = Elrobot(tool_offset=result["tool_offset"], tool_axis=tool_axis,
                            joint_limits=robots.joint_limits(robot_name)).tune_preferred()
        print(f"Wunschhaltung für dieses Werkzeug: {np.round(np.degrees(preferred)).astype(int).tolist()} Grad")
    except ValueError as e:
        print(f"WARNUNG: {e} Werkzeugmaße und -richtung prüfen.")

    base = robot_to_table({"theta": result["theta"],
                           "translation": np.array(result["translation"])}, 0.0, 0.0)
    tilt_deg = np.degrees(np.arctan(result["tilt"]))
    print(f"Drehachse des Basismotors liegt bei Tisch ({base[0]:.0f}, {base[1]:.0f}) mm. "
          f"Tischplatte am Tisch-Ursprung bei z = {result['translation'][2] * 1000:.0f} mm "
          f"in Roboter-Koordinaten, Neigung {tilt_deg[0]:.1f} / {tilt_deg[1]:.1f} Grad "
          "entlang Tisch-x / Tisch-y.")

    args.out.write_text(json.dumps({
        "created": datetime.now().isoformat(timespec="seconds"),
        "table_calibration_created": table_created,
        "theta": result["theta"],
        "translation": result["translation"],
        "tilt": result["tilt"],
        "tool_offset": result["tool_offset"],
        "tool_fitted": result["tool_fitted"],
        "tool_axis": np.asarray(tool_axis, dtype=float).round(5).tolist(),
        "preferred": None if preferred is None else np.asarray(preferred).round(5).tolist(),
        "vertical_samples": [np.asarray(q).round(5).tolist() for q in vertical],
        "rms_mm": round(result["rms_mm"], 2),
        "max_mm": round(result["max_mm"], 2),
        "cross_check_mean_mm": None if loo is None else round(float(np.sqrt(np.mean(loo ** 2))), 2),
        "cross_check_max_mm": None if loo is None else round(float(loo.max()), 2),
        "touches": [{"table_mm": list(p), "angles": np.asarray(q).round(5).tolist()}
                    for p, q in touches],
        "left_out": [{"table_mm": list(p), "angles": np.asarray(q).round(5).tolist()}
                     for p, q in left_out],
    }, indent=2), encoding="utf-8")
    print(f"Gespeichert: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
