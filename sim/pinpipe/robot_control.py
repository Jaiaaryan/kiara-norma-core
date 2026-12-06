"""Steuerung des NormaCore ElRobot (Follower-Arm) direkt über den Servobus.

    import robot_control as robot

    winkel = robot.read_joint_angles()     # 7 Winkel der Motoren 1 bis 7
    robot.move_joints([0.0] * 7)           # langsam in die Nullstellung
    robot.set_torque(False)                # kraftlos: Arm von Hand führbar

    python robot_control.py                # Winkel laufend anzeigen
    python robot_control.py torque off     # kraftlos schalten (oder: on)
    python robot_control.py calibrate      # Anschläge neu von Hand messen
    python robot_control.py scan           # angeschlossene Adapter und ihre Motoren zeigen

Mehrere Roboter: Namen und USB-Seriennummern stehen in robots.json (siehe
robots.py). Dann wählt  --robot NAME  vor dem Befehl den Roboter, im Code
robot.use_robot("NAME"). Jeder Roboter hat seine eigene Datei
robot_calibration_<name>.json.

Winkel in Radiant, Zählweise des URDF (elrobot_follower.urdf): Nullstellung =
Arm senkrecht nach oben, Unterarm waagerecht nach vorn; ein positiver Winkel an
Motor 1 dreht den Arm von oben gesehen nach links.

Umrechnung Servoschritte <-> Winkel wie im norma-core-Repo
(software/station/examples/elrobot-ik-api, src/elrobot_ik/calibration/mapper.py):
Pro Motor wird der Schrittbereich zwischen den beiden mechanischen Anschlägen
linear auf die Gelenkgrenzen des URDF abgebildet, mehr Schritte = größerer
Winkel. Die Schritte an den Anschlägen stehen in robot_calibration.json.

Motor 8 (Greifer) wird weder gelesen noch geschaltet. Ins EEPROM der Servos
wird nichts geschrieben.

Der serielle Anschluss kann nur von einem Programm geöffnet sein: databoticsOS
vorher vom Roboter trennen. Endet ein Programm, bleibt der Arm, wie er ist; ein
haltender Arm hält also weiter, bis set_torque(False) gerufen wird.
"""

import argparse
import json
import math
import re
import struct
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import serial
from serial.tools import list_ports

import robots

# USB-Seriennummer des Adapters am Follower-Arm. Die COM-Nummer wechselt von
# Start zu Start, die Seriennummer nicht. PORT (z. B. "COM16") hat Vorrang.
USB_SERIAL = "5B3E090139"
PORT = None
BAUDRATE = 1_000_000

CALIBRATION_PATH = Path(__file__).parent / "robot_calibration.json"

MOTOR_IDS = (1, 2, 3, 4, 5, 6, 7)
# Gelenkgrenzen in rad aus elrobot_follower.urdf (rev_motor_01 bis rev_motor_07)
FOLLOWER_JOINT_LIMITS = (
    (-1.5509, 1.5509),
    (-1.6122, 1.6122),
    (-1.7610, 1.7610),
    (-1.7533, 1.7533),
    (-2.62, 3.252),
    (-1.3775, 1.7641),
    (-3.2014, 2.7336),
)
# Grenzen des gewählten Roboters; use_robot trägt Abweichungen aus robots.json ein
JOINT_LIMITS = FOLLOWER_JOINT_LIMITS
_robot_option = ""  # " --robot NAME" für Hinweise in Meldungen
_no_stop = ()       # Motoren ohne mechanischen Anschlag (robots.json: no_stop_motors)
_robot_name = None  # Name aus robots.json, None = der eine unbenannte Roboter

TICKS_PER_REV = 4096
TICKS_PER_RAD = TICKS_PER_REV / (2 * math.pi)

DEFAULT_SPEED = 0.35  # rad/s (20 Grad/s) für den Motor mit dem weitesten Weg
MAX_SPEED = 2.0       # rad/s; schneller lehnt move_joints ab
# Rampe beim Anfahren und Bremsen, Einheit des Servos: 100 Schritte/s².
ACCELERATION = 20
JOG_ACCELERATION = 10
JOG_SPEED_TICKS = 200
JOG_TRIM_TICKS = 24
JOG_TRIM_SPEED = 100

# Ein Motor gilt als angekommen, wenn er so nah am Ziel steht (1,3 Grad).
ARRIVAL_TICKS = 15
# Der Arm steht, wenn sich so lange kein Motor um mehr als STILL_TICKS bewegt.
STILL_TICKS = 2
STILL_S = 0.3
# Die Servos regeln ohne I-Anteil und bleiben unter Last ein Stück vor dem Ziel
# stehen. Wie im IK-Beispiel des Repos wird das Ziel dann um den Rest
# verschoben: höchstens MAX_NUDGES Mal, nur bei Resten bis NUDGE_RANGE_TICKS
# (mehr heißt: der Arm ist blockiert), bis der Rest höchstens NUDGE_TICKS ist.
NUDGE_TICKS = 2
NUDGE_RANGE_TICKS = 60
MAX_NUDGES = 6
NUDGE_SPEED = round(DEFAULT_SPEED * TICKS_PER_RAD)  # Schritte/s
# Langsamer fährt kein Motor (Schritte/s, 1,8 Grad/s), auch der mit dem
# kürzesten Weg nicht: Sonst kriecht er, und sein Kriechen sieht aus wie Stehen.
MIN_MOTOR_SPEED = 20
POLL_S = 0.02

# Register des ST3215 (ab 40 im RAM)
ADDR_PID = 21            # 21 P, 22 D, 23 I der Lageregelung
ADDR_TORQUE_ENABLE = 40
ADDR_ACCELERATION = 41   # 41 Beschleunigung, 42 Ziel, 44 Zeit, 46 Geschwindigkeit
ADDR_PRESENT_POSITION = 56
ADDR_STATUS = 65         # Fehlerbits; Bit 5 = Überlast
# Dauerhaft im Motor (EEPROM): Nullpunkt-Verschiebung, Betrag mit Vorzeichen in Bit 11.
# Gemeldete Stellung = Encoder - Verschiebung. Schreiben nur mit geöffneter Sperre.
ADDR_POSITION_OFFSET = 31
ADDR_LOCK = 55           # 0 = EEPROM beschreibbar, 1 = gesperrt
MAX_OFFSET = 2047

# Lageregler der Servos. Ab Werk / von NormaCore Station (P=16 bzw. 32, I=0) bleiben die
# Gelenke unter Last bis zu 25 Schritte (2,2 Grad) vor dem Ziel stehen; mit I-Anteil sind es
# 1 bis 3 Schritte (gemessen am 06.12.2026, beide Arme). Geschrieben wird bei gesperrtem
# EEPROM: gilt bis zum Ausschalten des Netzteils, im Motor bleibt nichts.
GAINS = (32, 32, 8)      # P, D, I
GAINS_SOFT = (32, 32, 0)  # ohne I: nachgiebig wie eine Feder (Andruck auf ein Ziel)

INST_READ = 2
INST_WRITE = 3
ATTEMPTS = 3

_bus = None
_calibration = None
_stop = threading.Event()


def stop() -> None:
    """Bricht eine laufende Fahrt ab (aus einem anderen Thread): Der Arm bleibt
    stehen, wo er gerade ist, und hält. move_joints kehrt dann mit False zurück."""
    _stop.set()


def close() -> None:
    """Schließt den seriellen Anschluss. Am Zustand der Motoren ändert das nichts."""
    global _bus
    if _bus is not None:
        _bus.serial.close()
        _bus = None


def load_arm(name: str | None):
    """Eigene Kopie dieses Moduls für einen Roboter aus robots.json.

    Das Modul selbst spricht immer nur mit einem Arm. Wer zwei Arme gleichzeitig
    offen halten will, holt sich hiermit je Arm eine Kopie mit eigener Verbindung:
        links = robot_control.load_arm("links"); links.read_joint_angles()
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"robot_control_{name}", __file__)
    arm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(arm)
    arm.use_robot(name)
    return arm


class _Bus:
    """Feetech-Servobus: Register lesen und schreiben, jede Antwort geprüft."""

    def __init__(self, port: str):
        self.port = port
        # Der Twin liest die Winkel aus einem anderen Thread, während eine Fahrt
        # läuft: immer nur eine Anfrage gleichzeitig auf dem Bus.
        self.lock = threading.Lock()
        try:
            self.serial = serial.Serial(port, BAUDRATE, timeout=0.05, write_timeout=0.25)
        except serial.SerialException as error:
            if "PermissionError" in str(error) or "Zugriff" in str(error):
                raise IOError(
                    f"Anschluss {port} ist belegt: Läuft databoticsOS oder ein "
                    "anderes Programm am Arm? Dort zuerst trennen.") from error
            # Manche CH343-Treiber nehmen 1 Mbaud erst nach dem Öffnen an
            self.serial = serial.Serial(timeout=0.05, write_timeout=0.25)
            self.serial.port = port
            self.serial.open()
            self.serial.baudrate = BAUDRATE

    def _transfer(self, motor: int, instruction: int, params: bytes, reply_length: int) -> bytes:
        body = bytes([motor, len(params) + 2, instruction]) + params
        packet = b"\xff\xff" + body + bytes([~sum(body) & 0xFF])
        for _ in range(ATTEMPTS):
            with self.lock:
                self.serial.reset_input_buffer()
                self.serial.write(packet)
                reply = self.serial.read(6 + reply_length)
            if (len(reply) == 6 + reply_length and reply[:2] == b"\xff\xff"
                    and reply[2] == motor and reply[3] == reply_length + 2
                    and ~sum(reply[2:-1]) & 0xFF == reply[-1]):
                return reply[5:-1]
        raise IOError(f"Motor {motor} antwortet nicht (Anschluss {self.port}). "
                      "Ist das Netzteil des Arms eingeschaltet?")

    def read(self, motor: int, address: int, length: int) -> bytes:
        return self._transfer(motor, INST_READ, bytes([address, length]), length)

    def write(self, motor: int, address: int, data: bytes) -> None:
        self._transfer(motor, INST_WRITE, bytes([address]) + data, 0)


def use_robot(name: str | None) -> None:
    """Wählt den Roboter aus robots.json, mit dem dieses Modul ab jetzt spricht.

    Schließt eine offene Verbindung zum bisherigen Roboter. None lässt alles,
    wie es ist (ein einzelner, unbenannter Roboter ohne robots.json)."""
    global USB_SERIAL, CALIBRATION_PATH, JOINT_LIMITS, _robot_option, _bus, _calibration, _no_stop
    global _robot_name
    if name is None:
        return
    _robot_name = name
    _no_stop = robots.no_stop_motors(name)
    serial_number = robots.usb_serial(name)
    overrides = robots.joint_limits(name)
    if _bus is not None:
        _bus.serial.close()
        _bus = None
    _calibration = None
    USB_SERIAL = serial_number
    CALIBRATION_PATH = robots.file_for(name, "robot_calibration")
    JOINT_LIMITS = tuple(overrides.get(motor, limits)
                         for motor, limits in zip(MOTOR_IDS, FOLLOWER_JOINT_LIMITS))
    _robot_option = f" --robot {name}"


def _nominal_limits() -> tuple:
    """Gelenkgrenzen laut URDF, mit den in robots.json eingetragenen Abweichungen
    (ohne das, was die Anschlag-Kalibrierung gemessen hat)."""
    overrides = robots.joint_limits(_robot_name, measured=False)
    return tuple(overrides.get(motor, limits)
                 for motor, limits in zip(MOTOR_IDS, FOLLOWER_JOINT_LIMITS))


def scan() -> None:
    """Zeigt alle USB-Seriell-Adapter und welche Motoren daran antworten.
    Liest nur, bewegt nichts."""
    names = {entry["usb_serial"]: name for name, entry in robots.load().items()}
    ports = [p for p in list_ports.comports() if p.serial_number]
    if not ports:
        print("Kein USB-Seriell-Adapter gefunden. USB-Kabel und Netzteil prüfen.")
        return
    for port in ports:
        label = names.get(port.serial_number, "nicht in robots.json")
        try:
            bus = _Bus(port.device)
        except (OSError, serial.SerialException) as error:
            print(f"{port.device}  Seriennummer {port.serial_number}  ({label}): "
                  f"nicht zu öffnen ({error})")
            continue
        answering = []
        for motor in range(1, 10):
            try:
                bus.read(motor, ADDR_PRESENT_POSITION, 2)
                answering.append(motor)
            except IOError:
                pass
        bus.serial.close()
        print(f"{port.device}  Seriennummer {port.serial_number}  ({label}): "
              f"Motoren {answering if answering else 'keine Antwort (Netzteil an?)'}")


def _connection() -> _Bus:
    global _bus
    if _bus is None:
        port = PORT
        if port is None:
            ports = [p.device for p in list_ports.comports() if p.serial_number == USB_SERIAL]
            if len(ports) != 1:
                raise IOError(
                    f"Adapter des Follower-Arms (USB-Seriennummer {USB_SERIAL}) nicht "
                    f"gefunden: {len(ports)} passende Anschlüsse. USB-Kabel prüfen "
                    "oder PORT in robot_control.py setzen.")
            port = ports[0]
        _bus = _Bus(port)
    return _bus


def _ticks_at_limits() -> list:
    """Pro Motor die Schritte an der unteren und der oberen Gelenkgrenze."""
    global _calibration
    if _calibration is None:
        try:
            data = json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise RuntimeError(f"{CALIBRATION_PATH.name} fehlt: zuerst 'python "
                               f"robot_control.py{_robot_option} calibrate' ausführen") from None
        ranges = [tuple(data["ticks_at_limits"][str(motor)]) for motor in MOTOR_IDS]
        for motor, (low, high) in zip(MOTOR_IDS, ranges):
            if not 0 <= low < high < TICKS_PER_REV:
                raise ValueError(f"{CALIBRATION_PATH.name}: Motor {motor} hat den "
                                 f"ungültigen Bereich {low} bis {high}")
        _calibration = ranges
    return _calibration


def _ticks_to_angle(index: int, ticks: float) -> float:
    (lower, upper), (low, high) = JOINT_LIMITS[index], _ticks_at_limits()[index]
    return lower + (ticks - low) * (upper - lower) / (high - low)


def _angle_to_ticks(index: int, angle: float) -> int:
    (lower, upper), (low, high) = JOINT_LIMITS[index], _ticks_at_limits()[index]
    return round(low + (angle - lower) * (high - low) / (upper - lower))


def _read_ticks(for_motion: bool = False) -> dict:
    """Stellung der Motoren 1 bis 7 in Schritten (0 bis 4095).

    Ein eingeschalteter ST3215 zählt weiter, wenn seine Welle über die
    Nahtstelle des Encoders gedreht wird, und meldet dann mehr als 4095 oder
    einen negativen Wert (Bit 15). Zum Lesen wird das zurückgefaltet. Fahren
    darf der Motor so nicht: Ziele liegen immer in 0 bis 4095, er würde eine
    ganze Umdrehung fahren, durch seinen Anschlag."""
    bus = _connection()
    ticks, off_count = {}, []
    for motor in MOTOR_IDS:
        (word,) = struct.unpack("<H", bus.read(motor, ADDR_PRESENT_POSITION, 2))
        if word & 0x8000:
            off_count.append(motor)
            ticks[motor] = -(word & 0x7FFF) % TICKS_PER_REV
        else:
            if word >= TICKS_PER_REV:
                off_count.append(motor)
            ticks[motor] = word % TICKS_PER_REV
    if for_motion and off_count:
        raise RuntimeError(
            f"Motor {off_count} zählt seine Stellung außerhalb einer Umdrehung. "
            "Netzteil des Arms aus- und wieder einschalten, während jedes Gelenk "
            "zwischen seinen Anschlägen steht, dann noch einmal.")
    return ticks


def read_joint_angles() -> list:
    """Aktuelle Winkel der Motoren 1 bis 7 in rad (Zählweise des URDF)."""
    ticks = _read_ticks()
    return [_ticks_to_angle(i, ticks[motor]) for i, motor in enumerate(MOTOR_IDS)]


def set_torque(enabled: bool) -> None:
    """Motoren 1 bis 7 haltend (True) oder kraftlos (False) schalten.

    Kraftlos sackt der Arm ab: vorher festhalten. Beim Einschalten hält der
    Arm die Stellung, in der er gerade steht."""
    bus = _connection()
    if enabled:
        # Vor dem Einschalten bekommt jeder Motor seine jetzige Stellung als
        # Ziel, sonst springt er auf ein altes Ziel aus einem früheren Programm.
        ticks = _read_ticks(for_motion=True)
        speed = round(DEFAULT_SPEED * TICKS_PER_RAD)
        set_gains()
        for motor in MOTOR_IDS:
            bus.write(motor, ADDR_ACCELERATION,
                      struct.pack("<BHHH", ACCELERATION, ticks[motor], 0, speed))
    try:
        for motor in MOTOR_IDS:
            bus.write(motor, ADDR_TORQUE_ENABLE, bytes([int(enabled)]))
            if bus.read(motor, ADDR_TORQUE_ENABLE, 1)[0] != int(enabled):
                raise IOError(f"Motor {motor} hat das Umschalten nicht übernommen")
    except IOError:
        if enabled:  # nie einen halb eingeschalteten Arm zurücklassen
            for motor in MOTOR_IDS:
                try:
                    bus.write(motor, ADDR_TORQUE_ENABLE, bytes([0]))
                except IOError:
                    pass
        raise


def set_gains(gains=None) -> None:
    """P, D, I der Lageregelung aller Motoren setzen (nur im RAM, siehe GAINS)."""
    bus = _connection()
    data = bytes(GAINS if gains is None else gains)
    for motor in MOTOR_IDS:
        bus.write(motor, ADDR_PID, data)


def overloaded() -> list:
    """Motoren, deren Überlastschutz angesprochen hat (Status-Bit 5). Sie halten nur noch
    mit der Schutzkraft, bis clear_overload() sie zurücksetzt."""
    bus = _connection()
    return [motor for motor in MOTOR_IDS if bus.read(motor, ADDR_STATUS, 1)[0] & 0x20]


def clear_overload() -> list:
    """Setzt den Überlastschutz zurück: betroffene Motoren kurz kraftlos, dann haltend an
    der jetzigen Stellung. Liefert die zurückgesetzten Motoren."""
    bus = _connection()
    motors = overloaded()
    for motor in motors:
        bus.write(motor, ADDR_TORQUE_ENABLE, bytes([0]))
    if motors:
        time.sleep(0.4)
        ticks = _read_ticks()
        speed = round(DEFAULT_SPEED * TICKS_PER_RAD)
        for motor in motors:
            bus.write(motor, ADDR_ACCELERATION,
                      struct.pack("<BHHH", ACCELERATION, ticks[motor], 0, speed))
            bus.write(motor, ADDR_TORQUE_ENABLE, bytes([1]))
    return motors


def _torque_is_on() -> bool:
    bus = _connection()
    return all(bus.read(motor, ADDR_TORQUE_ENABLE, 1)[0] == 1 for motor in MOTOR_IDS)


def begin_jog() -> None:
    """Clear the previous stop once, before planning a manual jog."""
    _stop.clear()


def move_joints(angles: list, speed: float | None = None, *, jog: bool = False, can_trim=None) -> bool:
    """Motoren 1 bis 7 auf die Winkel fahren (rad, Zählweise des URDF).

    Kehrt zurück, wenn der Arm am Ziel steht (True), oder nach einem Timeout
    (False), zum Beispiel wenn er blockiert ist. speed: rad/s für den Motor mit
    dem weitesten Weg; die anderen fahren so, dass alle gleichzeitig ankommen.
    Ohne Angabe DEFAULT_SPEED. Ein Winkel außerhalb der Gelenkgrenzen ist ein
    ValueError, es wird dann nichts gefahren. Schaltet die Motoren bei Bedarf
    haltend."""
    angles = [float(angle) for angle in angles]
    if len(angles) != len(MOTOR_IDS):
        raise ValueError(f"{len(MOTOR_IDS)} Winkel erwartet, {len(angles)} bekommen")
    for motor, angle, (lower, upper) in zip(MOTOR_IDS, angles, JOINT_LIMITS):
        if not lower <= angle <= upper:  # trifft auch NaN
            raise ValueError(f"Motor {motor}: {angle:.4f} rad liegt außerhalb der "
                             f"Grenzen {lower} bis {upper}")
    speed = DEFAULT_SPEED if speed is None else float(speed)
    if not 0 < speed <= MAX_SPEED:
        raise ValueError(f"speed muss über 0 und höchstens {MAX_SPEED} rad/s sein")
    goals = {motor: _angle_to_ticks(i, angle)
             for i, (motor, angle) in enumerate(zip(MOTOR_IDS, angles))}

    bus = _connection()
    if not jog:
        _stop.clear()
    if _stop.is_set():
        return False
    start = _read_ticks(for_motion=True)
    if not jog:
        clear_overload()
    if not _torque_is_on():
        if jog:
            raise RuntimeError("Enable arm torque before jogging.")
        set_torque(True)
    speed_ticks = min(speed * TICKS_PER_RAD, JOG_SPEED_TICKS) if jog else speed * TICKS_PER_RAD
    travel = {m: abs(goals[m] - start[m]) for m in MOTOR_IDS}
    largest = max(travel.values())
    duration = largest / speed_ticks
    try:
        if not _write_goals(bus, goals, travel, duration, jog):
            return False
        jog_tolerance = max(NUDGE_TICKS, min(8, largest // 3)) if jog else None
        return _wait_until_there(goals, timeout=1.5 * duration + 3.0,
                                jog_tolerance=jog_tolerance, can_trim=can_trim)
    except OSError:
        if jog:
            try:
                _hold_position(bus, _read_ticks())
            except OSError:
                pass
        raise


def stream_joints(waypoints: list, step_s: float = 0.12) -> bool:
    """Dicht liegende Wegpunkte (rad) ohne Halt nacheinander abfahren: alle step_s ein neues
    Ziel, die Geschwindigkeit jedes Motors so, dass er es in step_s erreicht. So fahren die
    Gelenke gemeinsam die vorgegebene Bahn (z. B. eine gerade Linie der Spitze), statt jedes
    für sich mit eigener Rampe zum Endpunkt. Am letzten Wegpunkt wird wie bei move_joints
    genau angefahren. False: blockiert oder abgebrochen (der Arm hält)."""
    if not waypoints:
        return True
    bus = _connection()
    _stop.clear()
    last = _read_ticks(for_motion=True)
    clear_overload()
    if not _torque_is_on():
        set_torque(True)
    for angles in waypoints[:-1]:
        began = time.monotonic()
        if _stop.is_set():
            _hold_position(bus, _read_ticks(), jog=False)
            return False
        goals = {motor: _angle_to_ticks(i, float(angle))
                 for i, (motor, angle) in enumerate(zip(MOTOR_IDS, angles))}
        for motor, (low, high) in zip(MOTOR_IDS, _ticks_at_limits()):
            if not low <= goals[motor] <= high:
                raise ValueError(f"Motor {motor}: Wegpunkt außerhalb der Grenzen")
        for motor in MOTOR_IDS:
            speed = max(MIN_MOTOR_SPEED, math.ceil(abs(goals[motor] - last[motor]) / step_s))
            bus.write(motor, ADDR_ACCELERATION, struct.pack("<BHHH", 0, goals[motor], 0, speed))
        last = goals
        ticks = _read_ticks()
        if max(abs(goals[m] - ticks[m]) for m in MOTOR_IDS) > 6 * NUDGE_RANGE_TICKS:
            _hold_position(bus, ticks, jog=False)   # weit hinter der Bahn: blockiert
            return False
        time.sleep(max(0.0, step_s - (time.monotonic() - began)))
    return move_joints(waypoints[-1], speed=0.2)


def _write_goals(bus: _Bus, goals: dict, travel: dict, duration: float, jog: bool) -> bool:
    largest = max(travel.values())
    for motor in MOTOR_IDS:
        if jog and _stop.is_set():
            _hold_position(bus, _read_ticks())
            return False
        # Scale the jog ramps with joint travel so the joints follow the checked path together.
        acceleration = ACCELERATION
        if jog and largest:
            acceleration = max(1, round(JOG_ACCELERATION * travel[motor] / largest))
        motor_speed = max(MIN_MOTOR_SPEED, math.ceil(travel[motor] / duration)) if duration else MIN_MOTOR_SPEED
        bus.write(motor, ADDR_ACCELERATION, struct.pack("<BHHH", acceleration, goals[motor], 0, motor_speed))
    return True


def _hold_position(bus: _Bus, ticks: dict, jog: bool = True) -> None:
    acceleration, speed = (JOG_ACCELERATION, JOG_SPEED_TICKS) if jog else (ACCELERATION, NUDGE_SPEED)
    for motor, tick in ticks.items():
        bus.write(motor, ADDR_ACCELERATION, struct.pack("<BHHH", acceleration, tick, 0, speed))


def _wait_until_there(goals: dict, timeout: float, jog_tolerance: int | None = None, can_trim=None) -> bool:
    bus = _connection()
    limits = dict(zip(MOTOR_IDS, _ticks_at_limits()))
    commanded = dict(goals)
    nudges = 0
    ticks = reference = _read_ticks()
    still_since = time.monotonic()
    deadline = still_since + timeout
    while time.monotonic() < deadline:
        time.sleep(POLL_S)
        ticks = _read_ticks()
        if _stop.is_set():
            # Abbruch: Ziel = jetzige Stellung, der Arm bleibt haltend stehen
            _hold_position(bus, ticks, jog=jog_tolerance is not None)
            return False
        now = time.monotonic()
        if max(abs(ticks[m] - reference[m]) for m in goals) > STILL_TICKS:
            reference, still_since = ticks, now  # bewegt sich noch
            continue
        if now - still_since < STILL_S:
            continue
        # Der Arm steht.
        rest = {m: goals[m] - ticks[m] for m in goals}
        worst = max(abs(r) for r in rest.values())
        if jog_tolerance is not None:
            if worst <= jog_tolerance:
                return True
            trimmed = {m: max(limits[m][0], goals[m] - JOG_TRIM_TICKS,
                              min(limits[m][1], goals[m] + JOG_TRIM_TICKS, commanded[m] + rest[m]))
                       for m in goals}
            if (can_trim is None or nudges >= 2 or worst > JOG_TRIM_TICKS or trimmed == commanded
                    or not can_trim([_ticks_to_angle(i, ticks[m]) for i, m in enumerate(MOTOR_IDS)],
                                    [_ticks_to_angle(i, trimmed[m]) for i, m in enumerate(MOTOR_IDS)])):
                _hold_position(bus, ticks)
                return False
            travel = {m: abs(trimmed[m] - ticks[m]) for m in goals}
            if not _write_goals(bus, trimmed, travel, max(travel.values()) / JOG_TRIM_SPEED, jog=True):
                return False
            commanded = trimmed
            nudges += 1
            reference, still_since = ticks, time.monotonic()
            continue
        if worst <= NUDGE_TICKS or (worst <= ARRIVAL_TICKS and nudges == MAX_NUDGES):
            return True
        if nudges < MAX_NUDGES and worst <= NUDGE_RANGE_TICKS:
            for motor, r in rest.items():
                if abs(r) > NUDGE_TICKS:
                    low, high = limits[motor]
                    commanded[motor] = max(low, min(high, commanded[motor] + r))
                    bus.write(motor, ADDR_ACCELERATION, struct.pack(
                        "<BHHH", ACCELERATION, commanded[motor], 0, NUDGE_SPEED))
            nudges += 1
            reference, still_since = ticks, now
    # Timeout. Ein Arm, der am Ziel ist, aber nicht ganz ruhig steht, zählt
    # trotzdem als angekommen.
    if jog_tolerance is not None:
        _hold_position(bus, ticks)
        return False
    if max(abs(goals[m] - ticks[m]) for m in goals) <= ARRIVAL_TICKS:
        return True
    # Blockiert: Ziel = jetzige Stellung. Sonst drückt der I-Anteil weiter, bis der
    # Überlastschutz des Servos anspricht (dann hält der Motor nur noch mit 20 %).
    _hold_position(bus, ticks, jog=False)
    return False


def calibrate() -> None:
    """Anschläge der Motoren 1 bis 7 von Hand messen und speichern."""
    global _calibration
    input("Die Motoren 1 bis 7 werden kraftlos, der Arm sackt ab.\n"
          "Arm festhalten, dann Enter ...")
    set_torque(False)
    first = _read_ticks()
    # Fortlaufend gezählt, damit ein Weg über die Nahtstelle 0/4095 auffällt
    position, low, high = dict(first), dict(first), dict(first)
    stop = threading.Event()

    def record():
        last = dict(first)
        while not stop.is_set():
            try:
                ticks = _read_ticks()
            except IOError:
                continue
            for motor in MOTOR_IDS:
                step = (ticks[motor] - last[motor] + 2048) % TICKS_PER_REV - 2048
                position[motor] += step
                low[motor] = min(low[motor], position[motor])
                high[motor] = max(high[motor], position[motor])
            last = ticks
            time.sleep(POLL_S)

    thread = threading.Thread(target=record, daemon=True)
    thread.start()
    try:
        if _no_stop:
            print(f"Motor {list(_no_stop)} hat keinen Anschlag und wird nicht gemessen: "
                  "nicht nötig, ihn zu drehen.")
        input("Jeden Motor einzeln und langsam an BEIDE mechanischen Anschläge "
              "bewegen.\nReihenfolge egal. Danach Enter ...")
    finally:
        stop.set()
        thread.join()

    _save_stops(low, high, "python robot_control.py calibrate (Anschläge von Hand gemessen)")


def stops_from_table(path: str) -> None:
    """Übernimmt eine schon gemessene Tabelle (Ausgabe von calibrate als Textdatei),
    ohne dass die Anschläge neu abgefahren werden."""
    low, high = {}, {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        found = re.match(r"\s*(\d)\s+(-?\d+)\s+bis\s+(-?\d+)", line)
        if found:
            low[int(found[1])], high[int(found[1])] = int(found[2]), int(found[3])
    missing = [m for m in MOTOR_IDS if m not in low and m not in _no_stop]
    if missing:
        raise ValueError(f"{path}: Zeile für Motor {missing} fehlt")
    input("Die Motoren 1 bis 7 werden kraftlos, der Arm sackt ab.\n"
          "Arm ablegen oder festhalten und ruhig lassen, dann Enter ...")
    set_torque(False)
    now = _read_ticks()
    for motor in MOTOR_IDS:
        low.setdefault(motor, now[motor])
        high.setdefault(motor, now[motor])
        if motor not in _no_stop and not any(
                low[motor] - 30 <= now[motor] + turn <= high[motor] + 30
                for turn in (-TICKS_PER_REV, 0, TICKS_PER_REV)):
            raise ValueError(f"Die Tabelle passt nicht zum Arm: Motor {motor} steht bei "
                             f"{now[motor]}, gemessen waren {low[motor]} bis {high[motor]}. "
                             "Anschläge neu messen (calibrate).")
    _save_stops(low, high, f"python robot_control.py stops {Path(path).name} "
                           "(Tabelle einer früheren Messung von Hand)")


def _read_offset(bus, motor: int) -> int:
    (word,) = struct.unpack("<H", bus.read(motor, ADDR_POSITION_OFFSET, 2))
    return -(word & 0x7FF) if word & 0x800 else word & 0x7FF


def _write_offset(bus, motor: int, offset: int) -> None:
    word = (0x800 | -offset) if offset < 0 else offset
    bus.write(motor, ADDR_LOCK, bytes([0]))
    try:
        bus.write(motor, ADDR_POSITION_OFFSET, struct.pack("<H", word))
    finally:
        bus.write(motor, ADDR_LOCK, bytes([1]))
    if _read_offset(bus, motor) != offset:
        raise IOError(f"Motor {motor} hat die Nullpunkt-Verschiebung nicht übernommen")


def _wrap(value: float) -> int:
    """Auf -2048 bis 2047 Schritte gefaltet."""
    return (round(value) + TICKS_PER_REV // 2) % TICKS_PER_REV - TICKS_PER_REV // 2


def _shift_zero(motor: int, shift: int) -> dict:
    """Verschiebt den Nullpunkt eines Motors, sodass er ab jetzt shift Schritte
    mehr meldet. Steht danach dauerhaft im Motor. Der Motor muss ruhig stehen.
    Liefert die alte und die neue Verschiebung."""
    bus = _connection()
    bus.write(motor, ADDR_TORQUE_ENABLE, bytes([0]))
    old = _read_offset(bus, motor)
    before = _read_ticks()[motor]
    try:
        # gemeldete Stellung = Encoder - Verschiebung; zur Sicherheit auch andersherum
        for sign in (-1, 1):
            new = max(-MAX_OFFSET, min(MAX_OFFSET, _wrap(old + sign * shift)))
            _write_offset(bus, motor, new)
            time.sleep(0.05)
            if abs(_wrap(_read_ticks()[motor] - before - shift)) <= 20:
                return {"before": old, "now": new}
    except IOError:
        _write_offset(bus, motor, old)
        raise
    _write_offset(bus, motor, old)
    raise IOError(f"Motor {motor}: Die Nullpunkt-Verschiebung wirkt nicht wie erwartet "
                  "(bewegt sich der Arm?). Der alte Wert steht wieder im Motor.")


def _save_stops(low: dict, high: dict, source: str) -> None:
    """Gemessene Anschläge (fortlaufend gezählte Schritte) prüfen und speichern.

    Der Maßstab bleibt echt (4096 Schritte je Umdrehung): Die Mitte des gemessenen
    Bereichs liegt auf der Mitte des Gelenkbereichs laut URDF, und als Grenzen gilt,
    was gemessen wurde (höchstens der Bereich des URDF). Liegt ein Bereich über der
    Nahtstelle des Encoders, wird nach Rückfrage der Nullpunkt des Motors verschoben."""
    global _calibration, JOINT_LIMITS
    low, high = dict(low), dict(high)
    nominal_limits = _nominal_limits()
    print("\nMotor  Schritte        gemessen   laut URDF")
    crossing, too_wide = [], []
    for motor, (lower, upper) in zip(MOTOR_IDS, nominal_limits):
        nominal = math.degrees(upper - lower)
        note = ""
        if motor in _no_stop:
            # Kein Anschlag: Bereich des Modells um die Encoder-Mitte
            half = (upper - lower) * TICKS_PER_RAD / 2
            low[motor] = round(TICKS_PER_REV / 2 - half)
            high[motor] = round(TICKS_PER_REV / 2 + half)
            note = "  kein Anschlag: Bereich laut URDF um die Encoder-Mitte"
        elif high[motor] - low[motor] > TICKS_PER_REV - 40:
            note = "  mehr als eine Umdrehung"
            too_wide.append(motor)
        elif low[motor] < 0 or high[motor] >= TICKS_PER_REV:
            note = "  läuft über die Nahtstelle des Encoders"
            crossing.append(motor)
        measured = math.degrees((high[motor] - low[motor]) / TICKS_PER_RAD)
        if not note and abs(measured - nominal) > 6:
            note = "  weicht ab: beide Anschläge erreicht?"
        print(f"  {motor}    {low[motor]:5d} bis {high[motor]:4d}   "
              f"{measured:6.1f}°    {nominal:6.1f}°{note}")
    if too_wide:
        print(f"\nNicht gespeichert: Motor {too_wide} wurde mehr als eine Umdrehung "
              "gedreht. Hat er keinen Anschlag, gehört er in robots.json unter "
              "\"no_stop_motors\".")
        return
    print("\nDie Mitte jedes gemessenen Bereichs wird auf die Mitte des Gelenkbereichs "
          "gelegt. Wurde ein\nAnschlag nicht erreicht, liest der Motor danach um die "
          "halbe fehlende Strecke falsch.")
    if crossing:
        print(f"\nMotor {crossing}: Der Bereich liegt über der Nahtstelle des Encoders, "
              "so kann der Motor nicht fahren.\nAbhilfe: Der Nullpunkt dieser Motoren "
              "wird verschoben. Das steht danach dauerhaft im Motor\n(die bisherigen "
              "Werte kommen in die Kalibrierdatei). Andere Programme, die diesen Arm "
              "kalibriert\nhaben, müssen ihn danach neu kalibrieren. Der Arm muss dabei "
              "ruhig liegen.")
        question = "Nullpunkte verschieben und speichern? j = ja, sonst nichts ändern: "
    else:
        question = "Speichern? j = ja, sonst verwerfen: "
    if input(question).strip().lower() != "j":
        print("Verworfen, nichts geändert.")
        return

    shifted = {}
    try:
        for motor in crossing:
            shift = _wrap(TICKS_PER_REV / 2 - (low[motor] + high[motor]) / 2)
            shifted[str(motor)] = _shift_zero(motor, shift)
            width = high[motor] - low[motor]
            low[motor] = (low[motor] + shift) % TICKS_PER_REV
            high[motor] = low[motor] + width
    except IOError:
        bus = _connection()
        for motor, change in shifted.items():  # nichts halb Verschobenes zurücklassen
            _write_offset(bus, int(motor), change["before"])
        raise

    ticks, limits = {}, {}
    for motor, (lower, upper) in zip(MOTOR_IDS, nominal_limits):
        half = min((high[motor] - low[motor]) / TICKS_PER_RAD, upper - lower) / 2
        middle_ticks, middle = (low[motor] + high[motor]) / 2, (lower + upper) / 2
        ticks[str(motor)] = [round(middle_ticks - half * TICKS_PER_RAD),
                             round(middle_ticks + half * TICKS_PER_RAD)]
        limits[str(motor)] = [round(middle - half, 5), round(middle + half, 5)]
    CALIBRATION_PATH.write_text(json.dumps({
        "created": datetime.now().isoformat(timespec="seconds"),
        "source": source,
        "ticks_at_limits": ticks,
        "joint_limits": limits,
        "servo_zero_shifted": shifted,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    _calibration = None
    JOINT_LIMITS = tuple(tuple(limits[str(motor)]) for motor in MOTOR_IDS)
    print(f"Gespeichert in {CALIBRATION_PATH.name}.")
    if shifted:
        print(f"Nullpunkt verschoben bei Motor {[int(m) for m in shifted]}. Jetzt das "
              "Netzteil dieses Arms einmal aus- und wieder einschalten.")


def _show_angles() -> None:
    read_joint_angles()  # erst prüfen, dass der Arm antwortet
    print("Winkel der Motoren 1 bis 7, Strg+C beendet.")
    try:
        while True:
            angles = read_joint_angles()
            print(" rad " + " ".join(f"{a:+7.3f}" for a in angles)
                  + "  |  Grad " + " ".join(f"{math.degrees(a):+7.1f}" for a in angles))
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="ElRobot-Follower: ohne Befehl "
                                                 "die Winkel laufend anzeigen")
    parser.add_argument("--robot", help="Name des Roboters aus robots.json")
    commands = parser.add_subparsers(dest="command")
    torque = commands.add_parser("torque", help="Motoren haltend oder kraftlos schalten")
    torque.add_argument("state", choices=["on", "off"])
    commands.add_parser("calibrate", help="Anschläge von Hand neu messen")
    stops = commands.add_parser("stops", help="Anschläge aus der gespeicherten Tabelle einer "
                                              "früheren Messung übernehmen")
    stops.add_argument("table", help="Textdatei mit der Tabelle, die calibrate ausgegeben hat")
    commands.add_parser("scan", help="angeschlossene Adapter und ihre Motoren zeigen")
    args = parser.parse_args()
    try:
        if args.command == "scan":
            scan()
            return
        use_robot(robots.resolve(args.robot))
        if args.command == "torque":
            if args.state == "off":
                input("Der Arm sackt ab. Festhalten, dann Enter ...")
            set_torque(args.state == "on")
            print("Motoren 1 bis 7 sind " + ("haltend." if args.state == "on" else "kraftlos."))
        elif args.command == "calibrate":
            calibrate()
        elif args.command == "stops":
            stops_from_table(args.table)
        else:
            _show_angles()
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(f"Fehler: {error}")


if __name__ == "__main__":
    main()
