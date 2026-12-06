"""Kinematik des NormaCore ElRobot (Follower-Arm), gerechnet aus dem URDF-Modell.

    robot = Elrobot()
    spitze, achse = robot.fk(winkel)             # 7 Gelenkwinkel -> Position der Spitze
    ergebnis = robot.ik([0.18, 0.05, 0.03])      # Position der Spitze -> 7 Gelenkwinkel

Alle Längen in Metern, alle Winkel in Radiant und in der Zählweise des URDF
(Nullstellung: Arm senkrecht nach oben, Unterarm waagerecht nach vorn).

Roboter-Koordinaten wie im IK-Beispiel des norma-core-Repos: Ursprung auf der
Drehachse des Basismotors auf Tischhöhe, x nach vorn (wohin der Arm in
Nullstellung zeigt), y nach links, z nach oben.

Nicht geprüft werden Kollisionen des Arms mit sich selbst oder mit Objekten.
Gegen den Tisch gibt es nur eine einfache Sicherung: Die Gelenke ab dem
Ellbogen bleiben über einer Mindesthöhe.

Das Modell elrobot_follower.urdf stammt aus
github.com/norma-core/norma-core (hardware/elrobot/simulation, Apache 2.0).
"""

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

URDF_PATH = Path(__file__).parent / "elrobot_follower.urdf"
ARM_JOINTS = [f"rev_motor_0{i}" for i in range(1, 8)]
TOOL_LINK = "Gripper_Base_v1_1"

# Werkzeugspitze im Koordinatensystem des letzten Arm-Glieds. Dessen Ursprung
# liegt auf der Drehachse von Motor 7 an dessen Abtriebsflansch; y zeigt entlang
# dieser Achse nach vorn zur Spitze, in Nullstellung x nach rechts und z nach oben.
# Der Wert hier gilt für den ORIGINAL-Greifer (Mitte der geschlossenen Backen).
# Für einen eigenen Endeffektor: Elrobot(tool_offset=(x, y, z)) oder hier ändern.
TOOL_OFFSET = (0.0018, 0.104, 0.0003)

# Im URDF verläuft die Drehachse des Basismotors durch (0, 0.042489, z)
BASE_YAW_AXIS_URDF_Y = 0.042489

# Haltung mit Werkzeug nach unten (aus dem IK-Beispiel des Repos); Startwert
# und "Wunschhaltung", zu der die Lösung hingezogen wird.
READY_DOWN = np.array([0.0, 0.48, -0.12, -0.05, 0.0, 1.26, 0.0])

LIMIT_MARGIN = 0.10        # rad Abstand zu den Gelenkgrenzen (an einem Anschlag spricht mit I-Anteil der Überlastschutz an)
POSITION_TOLERANCE = 5e-4  # m; darüber gilt ein Ziel als nicht erreicht
W_POSITION = 1000.0        # 1 mm Positionsfehler zählt 1
W_REGULAR = 0.02           # schwacher Zug zur Wunschhaltung
W_REGULAR_SEED = 0.3       # stärkerer Zug zu vorgegebenen Winkeln (seed)
# Die beiden Drehgelenke um die Armachse (Motor 5 und 7) werden in der
# Normalhaltung stark bei null gehalten. Ohne das verdreht die Rechnung das
# Handgelenk um bis zu 100 Grad, um etwa 1 Grad Kippung zu sparen.
ROLL_WEIGHTS = np.array([1.0, 1.0, 1.0, 1.0, 50.0, 1.0, 200.0])
W_CLEARANCE = 2000.0
# Gewicht der Werkzeugrichtung, von streng nach locker: Die Position hat
# Vorrang, das Werkzeug kippt nur so weit wie nötig.
DIRECTION_WEIGHTS = (30.0, 3.0, 0.3, 0.03)


def _rot_axis(axis: np.ndarray, angle: float) -> np.ndarray:
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    C = 1.0 - c
    return np.array([
        [c + x * x * C, x * y * C - z * s, x * z * C + y * s],
        [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
        [z * x * C - y * s, z * y * C + x * s, c + z * z * C],
    ])


def _origin_transform(element) -> np.ndarray:
    T = np.eye(4)
    if element is None:
        return T
    xyz = [float(v) for v in element.get("xyz", "0 0 0").split()]
    roll, pitch, yaw = (float(v) for v in element.get("rpy", "0 0 0").split())
    Rx = _rot_axis(np.array([1.0, 0, 0]), roll)
    Ry = _rot_axis(np.array([0, 1.0, 0]), pitch)
    Rz = _rot_axis(np.array([0, 0, 1.0]), yaw)
    T[:3, :3] = Rz @ Ry @ Rx
    T[:3, 3] = xyz
    return T


@dataclass
class IKResult:
    angles: np.ndarray        # 7 Gelenkwinkel in rad, URDF-Zählweise
    reachable: bool           # Position getroffen, Arm über dem Tisch
    position_error: float     # m
    tilt_deg: float           # Abweichung des Werkzeugs von der Wunschrichtung
    clearance: float          # m, niedrigstes Gelenk ab dem Ellbogen über dem Tisch

    @property
    def angles_deg(self) -> np.ndarray:
        return np.degrees(self.angles)


class Elrobot:
    def __init__(self, urdf_path: Path = URDF_PATH, tool_offset=TOOL_OFFSET,
                 joint_limits: dict | None = None, tool_axis=(0.0, 1.0, 0.0),
                 preferred=None):
        """joint_limits: abweichende Grenzen einzelner Gelenke, Motornummer ->
        (unten, oben) in rad, z. B. für einen Leader-Arm (siehe robots.py).

        tool_axis: Richtung, in die das Werkzeug zeigt (etwa die Nadel einer
        Messspitze), im Koordinatensystem des letzten Arm-Glieds. Standard ist
        die Achse von Motor 7 wie beim Original-Greifer.
        preferred: Wunschhaltung (7 Winkel) für dieses Werkzeug, siehe
        tune_preferred(); ohne Angabe die des Original-Greifers."""
        self.tool_offset = np.asarray(tool_offset, dtype=float)
        self.tool_axis = np.asarray(tool_axis, dtype=float)
        self.tool_axis = self.tool_axis / np.linalg.norm(self.tool_axis)
        self.preferred = (READY_DOWN.copy() if preferred is None
                          else np.asarray(preferred, dtype=float))
        # Bei seitlich sitzender Spitze steht die Basis nicht genau zum Ziel
        self.preferred_yaw_offset = 0.0 if preferred is None else float(self.preferred[0])
        joints = {j.find("child").get("link"): j
                  for j in ET.parse(urdf_path).getroot().findall("joint")}
        chain = []
        link = TOOL_LINK
        while link in joints:  # von der Spitze zur Basis laufen
            chain.append(joints[link])
            link = joints[link].find("parent").get("link")
        chain.reverse()

        # Pro Armgelenk: feste Verschiebung bis zum Gelenk, Drehachse, Grenzen
        self._fixed, self._axes, lower, upper, names = [], [], [], [], []
        pending = np.eye(4)
        for joint in chain:
            pending = pending @ _origin_transform(joint.find("origin"))
            if joint.get("type") == "fixed":
                continue
            axis = np.array([float(v) for v in joint.find("axis").get("xyz").split()])
            limit = joint.find("limit")
            self._fixed.append(pending)
            self._axes.append(axis / np.linalg.norm(axis))
            lower.append(float(limit.get("lower")))
            upper.append(float(limit.get("upper")))
            names.append(joint.get("name"))
            pending = np.eye(4)
        if names != ARM_JOINTS:
            raise ValueError(f"Unerwartete Gelenkkette im URDF: {names}")
        self.lower, self.upper = np.array(lower), np.array(upper)
        for motor, (low, high) in (joint_limits or {}).items():
            self.lower[motor - 1], self.upper[motor - 1] = low, high

        # URDF -> Roboter-Koordinaten: zur Basisachse schieben, -90 Grad um z
        self._T_world_urdf = np.eye(4)
        R = _rot_axis(np.array([0, 0, 1.0]), -math.pi / 2)
        self._T_world_urdf[:3, :3] = R
        self._T_world_urdf[:3, 3] = R @ np.array([0.0, -BASE_YAW_AXIS_URDF_Y, 0.0])

    def _chain(self, q):
        """Pose des letzten Arm-Glieds und die Positionen der 7 Gelenke."""
        T = self._T_world_urdf
        origins = []
        for T_fixed, axis, angle in zip(self._fixed, self._axes, q):
            T = T @ T_fixed
            origins.append(T[:3, 3])
            T = T.copy()
            T[:3, :3] = T[:3, :3] @ _rot_axis(axis, angle)
        return T, origins

    def flange_pose(self, q):
        """Drehmatrix und Position des letzten Arm-Glieds (Anschraubpunkt des
        Werkzeugs an Motor 7), unabhängig vom eingestellten Werkzeug."""
        T, _ = self._chain(q)
        return T[:3, :3].copy(), T[:3, 3].copy()

    def fk(self, q):
        """Position der Werkzeugspitze und Richtung des Werkzeugs (Einheitsvektor)."""
        T, _ = self._chain(q)
        return T[:3, :3] @ self.tool_offset + T[:3, 3], T[:3, :3] @ self.tool_axis

    def joint_positions(self, q) -> np.ndarray:
        """Positionen der 7 Gelenke und der Spitze (8 x 3), z. B. zum Zeichnen."""
        T, origins = self._chain(q)
        return np.array([*origins, T[:3, :3] @ self.tool_offset + T[:3, 3]])

    def tune_preferred(self, sample=(0.20, 0.0, 0.05)) -> np.ndarray:
        """Bestimmt die Wunschhaltung für das eingestellte Werkzeug und merkt sie sich.

        Für einen typischen Arbeitspunkt werden viele Startwerte durchprobiert;
        es gewinnt die Lösung mit senkrechtem Werkzeug, deren Gelenke am
        weitesten von ihren Grenzen entfernt sind und die am wenigsten verdreht
        ist. Dauert einige Sekunden; das Ergebnis lässt sich als preferred an
        den Konstruktor geben."""
        sample = np.asarray(sample, dtype=float)
        azimuth = math.atan2(sample[1], sample[0])
        lo, hi = self.lower + LIMIT_MARGIN, self.upper - LIMIT_MARGIN
        rng = np.random.default_rng(1)
        seeds = [np.clip(READY_DOWN, lo, hi)] + [rng.uniform(lo * 0.8, hi * 0.8) for _ in range(30)]
        best, best_score = None, -math.inf
        for seed in seeds:
            result = self.ik(sample, seed=seed)
            if not result.reachable or result.tilt_deg > 2.0:
                continue
            q = result.angles
            margin = float(np.min(np.minimum(q - self.lower, self.upper - q)))
            score = margin - 0.3 * abs(q[0] - azimuth) - 0.05 * (abs(q[4]) + abs(q[6]))
            if score > best_score:
                best, best_score = q, score
        if best is None:
            raise ValueError("Mit diesem Werkzeug ist der Probepunkt nicht senkrecht erreichbar.")
        self.preferred = best.copy()
        self.preferred_yaw_offset = float(best[0] - azimuth)
        self.preferred[0] = self.preferred_yaw_offset
        return self.preferred.copy()

    def line(self, q_start, target, step_mm: float = 2.0, axis_weight: float = 0.05,
             max_error_mm: float = 0.3) -> list:
        """Gelenkwinkel für eine gerade Bahn der Spitze von der Haltung q_start nach target,
        ein Wegpunkt je step_mm; die Werkzeugrichtung bleibt wie am Start.

        Gerechnet in kleinen Schritten über die Jacobi-Matrix (gedämpfte kleinste Quadrate):
        Jeder Wegpunkt liegt dicht am vorigen, die Haltung kann also nicht umspringen, wie es
        bei ik(seed=...) an den Gelenkgrenzen vorkommt. Geht es nicht weiter (Grenze,
        Reichweite), ist das ein ValueError; gefahren ist dann noch nichts."""
        q = np.asarray(q_start, dtype=float).copy()
        target = np.asarray(target, dtype=float)
        lo, hi = self.lower + 0.06, self.upper - 0.06
        tip0, axis0 = self.fk(q)
        steps = max(1, math.ceil(np.linalg.norm(target - tip0) * 1000.0 / step_mm))

        def error(q, goal):
            tip, axis = self.fk(q)
            return np.concatenate([goal - tip, (axis0 - axis) * axis_weight])

        way = []
        for k in range(1, steps + 1):
            goal = tip0 + (target - tip0) * (k / steps)
            for round_ in range(12):
                if round_ == 6:
                    # an einer Grenze: die Werkzeugrichtung darf nachgeben, die Position nicht
                    axis_weight = axis_weight * 0.1
                e = error(q, goal)
                if np.linalg.norm(e[:3]) < 2e-5:
                    break
                J = np.empty((6, 7))
                for j in range(7):
                    dq = np.zeros(7)
                    dq[j] = 1e-5
                    J[:, j] = -(error(q + dq, goal) - e) / 1e-5
                J[:, (q <= lo) | (q >= hi)] *= 0.05   # an einer Grenze: die anderen Gelenke übernehmen
                step = J.T @ np.linalg.solve(J @ J.T + 1e-8 * np.eye(6), e)
                biggest = np.abs(step).max()
                if biggest > 0.05:
                    step *= 0.05 / biggest
                q = np.clip(q + step, lo, hi)
            miss = float(np.linalg.norm(error(q, goal)[:3])) * 1000.0
            if miss > max_error_mm:
                raise ValueError(f"gerade Bahn endet nach {k - 1} von {steps} Schritten "
                                 f"(Gelenkgrenze oder Reichweite, es fehlen {miss:.1f} mm)")
            way.append(q.copy())
        return way

    def ik(self, target, direction=(0.0, 0.0, -1.0), seed=None,
           min_clearance: float = 0.04) -> IKResult:
        """Gelenkwinkel, mit denen die Spitze bei target steht.

        Das Werkzeug soll in direction zeigen (Standard: senkrecht nach unten).
        Geht das nicht, kippt es so wenig wie möglich; tilt_deg sagt, wie weit.

        Ohne seed kommt die "Normalhaltung" für diesen Punkt heraus, unabhängig
        davon, wo der Arm gerade steht. Mit seed (7 Gelenkwinkel) bleibt die
        Lösung so nah wie möglich an diesen Winkeln; so entwickelt man einen
        Weg Punkt für Punkt, ohne dass der Arm zwischendurch umschwenkt.
        """
        target = np.asarray(target, dtype=float)
        direction = np.asarray(direction, dtype=float)
        direction = direction / np.linalg.norm(direction)
        lo, hi = self.lower + LIMIT_MARGIN, self.upper - LIMIT_MARGIN

        # Wunschhaltung: Werkzeug unten, Basis zum Ziel gedreht
        preferred = self.preferred.copy()
        preferred[0] = math.atan2(target[1], target[0]) + self.preferred_yaw_offset
        preferred = np.clip(preferred, lo, hi)

        if seed is None:
            reference, w_regular = preferred, W_REGULAR * ROLL_WEIGHTS
        else:
            reference = np.clip(np.asarray(seed, dtype=float)[:7], lo, hi)
            w_regular = W_REGULAR_SEED

        def residuals(q, w_direction):
            T, origins = self._chain(q)
            tip = T[:3, :3] @ self.tool_offset + T[:3, 3]
            too_low = [max(0.0, min_clearance - p[2]) for p in origins[2:]]
            return np.concatenate([
                (tip - target) * W_POSITION,
                (T[:3, :3] @ self.tool_axis - direction) * w_direction,
                (q - reference) * w_regular,
                np.array(too_low) * W_CLEARANCE,
            ])

        def evaluate(q) -> IKResult:
            T, origins = self._chain(q)
            tip = T[:3, :3] @ self.tool_offset + T[:3, 3]
            error = float(np.linalg.norm(tip - target))
            tilt = math.degrees(math.acos(float(np.clip(
                (T[:3, :3] @ self.tool_axis) @ direction, -1, 1))))
            clearance = float(min(p[2] for p in origins[2:]))
            ok = error <= POSITION_TOLERANCE and clearance >= min_clearance - 1e-3
            return IKResult(np.array(q), ok, error, tilt, clearance)

        starts = [reference] if seed is not None else []
        starts.append(preferred)
        home = np.zeros(7)
        home[0] = preferred[0]
        starts.append(np.clip(home, lo, hi))
        rng = np.random.default_rng(0)  # fest, damit gleiche Ziele gleiche Lösungen geben
        starts += [rng.uniform(lo * 0.6, hi * 0.6) for _ in range(3)]

        results = []
        for start in starts:
            q = start
            for w_direction in DIRECTION_WEIGHTS:
                q = least_squares(residuals, q, bounds=(lo, hi), args=(w_direction,),
                                  xtol=1e-10, ftol=1e-10).x
                result = evaluate(q)
                if result.reachable:
                    break
            results.append(result)
            if result.reachable and (seed is not None or result.tilt_deg < 1.0):
                break  # mit seed zählt die Nähe, sonst: besser wird es nicht

        reachable = [r for r in results if r.reachable]
        if reachable:
            # Wenig Kippung, aber nicht um den Preis einer verdrehten Haltung:
            # 5 Grad Abstand eines Gelenks von der Wunschhaltung zählen wie 1 Grad Kippung.
            return min(reachable, key=lambda r: r.tilt_deg + 0.2 * float(
                np.degrees(np.abs(r.angles - reference).max())))
        return min(results, key=lambda r: r.position_error)
