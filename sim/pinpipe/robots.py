"""Verzeichnis der Roboter: welcher Name zu welchem USB-Adapter gehört.

Steht in robots.json, zum Beispiel:

    {
      "links":  {"usb_serial": "5B3E090139"},
      "rechts": {"usb_serial": "5B3D049434",
                 "joint_limits": {"7": [-3.08669, 2.05521]}}
    }

Die Seriennummern zeigt  python robot_control.py scan  an. joint_limits ist nur
nötig, wenn ein Arm vom Follower-Modell abweicht: "rechts" ist ein Leader-Arm,
dessen Motor 7 laut elrobot_leader.urdf einen kleineren Drehbereich hat. Die
übrige Geometrie der Gelenke 1 bis 7 ist bei Leader und Follower gleich.

Jeder Roboter hat eigene Kalibrierdateien mit seinem Namen am Ende:
robot_calibration_<name>.json (Servo-Anschläge) und
table_to_robot_<name>.json (Lage auf dem Tisch, Werkzeugspitze).

Ohne robots.json gibt es genau einen, unbenannten Roboter mit den Dateien
robot_calibration.json und table_to_robot.json (Stand vor der Umstellung).
"""

import json
from pathlib import Path

FOLDER = Path(__file__).parent
ROBOTS_PATH = FOLDER / "robots.json"


def load() -> dict:
    """Name -> Eintrag aus robots.json; leer, wenn die Datei fehlt."""
    if not ROBOTS_PATH.exists():
        return {}
    robots = json.loads(ROBOTS_PATH.read_text(encoding="utf-8"))
    for name, entry in robots.items():
        if not isinstance(entry, dict) or not entry.get("usb_serial"):
            raise ValueError(f"{ROBOTS_PATH.name}: Roboter '{name}' braucht eine usb_serial")
    return robots


def resolve(name: str | None) -> str | None:
    """Prüft die Wahl des Roboters und liefert seinen Namen.

    Ohne robots.json: None (der eine, unbenannte Roboter). Mit robots.json
    muss der Name eingetragen sein; ohne Angabe wird der einzige Eintrag
    genommen, bei mehreren ist das ein Fehler."""
    robots = load()
    if not robots:
        if name is not None:
            raise ValueError(f"Roboter '{name}' ist unbekannt: {ROBOTS_PATH.name} fehlt.")
        return None
    if name is None:
        if len(robots) > 1:
            raise ValueError("Mehrere Roboter eingetragen, bitte einen wählen: --robot "
                             + " oder --robot ".join(sorted(robots)))
        return next(iter(robots))
    if name not in robots:
        raise ValueError(f"Roboter '{name}' ist unbekannt. Eingetragen: "
                         + ", ".join(sorted(robots)))
    return name


def usb_serial(name: str) -> str:
    return load()[name]["usb_serial"]


def joint_limits(name: str | None, measured: bool = True) -> dict:
    """Abweichende Gelenkgrenzen eines Roboters: Motornummer -> (unten, oben) in rad.

    Zuerst das, was die Anschlag-Kalibrierung gemessen hat (robot_calibration_<name>.json,
    "joint_limits"; mit measured=False ausgelassen), darüber die Einträge aus robots.json,
    z. B.  "joint_limits": {"7": [-3.08669, 2.05521]}. Für alle übrigen Motoren gelten
    die Grenzen des Follower-Modells."""
    if name is None:
        return {}
    found = {}
    path = file_for(name, "robot_calibration")
    if measured and path.exists():
        found.update(json.loads(path.read_text(encoding="utf-8")).get("joint_limits", {}))
    found.update(load()[name].get("joint_limits", {}))
    return {int(motor): (float(low), float(high)) for motor, (low, high) in found.items()}


def no_stop_motors(name: str | None) -> tuple:
    """Motoren ohne mechanischen Anschlag (z. B. Motor 7 mit dem Tastspitzen-Halter).

    In robots.json als  "no_stop_motors": [7]. Für sie misst die Anschlag-
    Kalibrierung nichts: Sie bekommen den Bereich des Follower-Modells im echten
    Maßstab um die Mitte des Encoders."""
    if name is None:
        return ()
    return tuple(int(motor) for motor in load()[name].get("no_stop_motors", []))


def file_for(name: str | None, stem: str) -> Path:
    """Kalibrierdatei eines Roboters, z. B. file_for("links", "table_to_robot")."""
    return FOLDER / (f"{stem}.json" if name is None else f"{stem}_{name}.json")
