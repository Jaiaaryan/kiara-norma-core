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


def load_table_to_robot(path: Path = DEFAULT_TABLE_TO_ROBOT) -> dict:
    cal = json.loads(Path(path).read_text(encoding="utf-8"))
    cal["translation"] = np.array(cal["translation"], dtype=float)
    cal["tool_offset"] = np.array(cal["tool_offset"], dtype=float)
    cal["tilt"] = np.array(cal.get("tilt", [0.0, 0.0]), dtype=float)
    return cal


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

    x0 = np.array(start + (list(tool_start) if fit_tool else [])
                  + ([0.0, 0.0] if fit_tilt else []))
    solution = least_squares(residuals, x0, xtol=1e-12, ftol=1e-12)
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


def tilt_spread_deg(arm: Elrobot, touches: list) -> float:
    """Größter Winkel zwischen den Werkzeugrichtungen zweier Aufnahmen."""
    axes = [arm.flange_pose(q)[0][:, 1] for _, q in touches]
    return max((math.degrees(math.acos(float(np.clip(u @ v, -1, 1))))
                for i, u in enumerate(axes) for v in axes[i + 1:]), default=0.0)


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


def collect_touches(robot, arm: Elrobot) -> list:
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
        tilt = math.degrees(math.acos(float(np.clip(-arm.flange_pose(angles)[0][2, 1], -1, 1))))
        print(f"  übernommen (Werkzeug {tilt:.0f} Grad gegen die Senkrechte geneigt)")


def touch_by_hand(table: dict, arm: Elrobot, robot_name: str | None) -> list | None:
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
    touches = collect_touches(robot, arm)
    print("\nDie Motoren bleiben kraftlos.")
    return touches


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tool", type=float, nargs=3, metavar=("X", "Y", "Z"),
                    help="Werkzeugspitze am letzten Arm-Glied in Metern festlegen "
                         "(dann wird sie nicht mitbestimmt)")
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
        touches = [(tuple(t["table_mm"]), np.array(t["angles"])) for t in stored["touches"]]
        table_created = stored.get("table_calibration_created")
    else:
        touches = touch_by_hand(table, arm, robot_name)
        if touches is None:
            return 1
        table_created = table.get("created")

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
        "rms_mm": round(result["rms_mm"], 2),
        "max_mm": round(result["max_mm"], 2),
        "cross_check_mean_mm": None if loo is None else round(float(np.sqrt(np.mean(loo ** 2))), 2),
        "cross_check_max_mm": None if loo is None else round(float(loo.max()), 2),
        "touches": [{"table_mm": list(p), "angles": np.asarray(q).round(5).tolist()}
                    for p, q in touches],
    }, indent=2), encoding="utf-8")
    print(f"Gespeichert: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
