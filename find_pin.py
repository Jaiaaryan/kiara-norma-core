"""Findet ein in natürlicher Sprache beschriebenes Objekt ("Pin") im Kamerabild.

Das Bild und die Beschreibung gehen über die Claude-Code-Kommandozeile
(`claude -p`) an Claude. Das läuft über die Anmeldung des Claude-Abos, ohne
API-Schlüssel. Einmalig vorher anmelden:  claude auth login

Claude antwortet nur mit Text, nicht mit einem Bild: zurück kommt der Rahmen
um das Objekt. Daraus entstehen hier
  - die Pixelregion als JSON (Standardausgabe und output/pin_result.json)
  - output/pin_marked.png, in dem die Region reingrün (0, 255, 0) gefüllt ist

Gibt es eine Tisch-Kalibrierung (calibrate_table.py), steht im Ergebnis
zusätzlich center_mm: die Fundstelle in Tisch-Millimetern. Der Wert gilt für
die Tischebene; liegt das Ziel höher, ist er zum Bildrand hin verschoben.

Aufruf:
    python find_pin.py "der Schokoriegel"
    python find_pin.py "der Marker vorne rechts" --source bild.jpeg
    python find_pin.py "der Schraubenkopf der Klemme für ADC 1" --zoom

Ohne --source kommt das Bild von der Handy-Kamera (siehe camera.py).

--zoom ist für kleine Ziele wie einzelne Klemmen: Claude sucht erst den
Bereich, auf dem das Ziel sitzt (z. B. die ganze Platine), und dann das Ziel
in einem Ausschnitt in voller Auflösung. Das sind zwei Anfragen. Ohne --source
nimmt --zoom das hochaufgelöste Einzelfoto statt des Livebilds; die
Pixelkoordinaten gelten dann für dieses Foto (siehe image_size im Ergebnis).
"""

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from calibrate_table import (DEFAULT_TABLE, TableError, load_table,
                             table_homography, to_mm)
from camera import DEFAULT_SOURCE, PHOTO_SOURCE, FrameSource
from detect_markers import OUTPUT_DIR, save_image

GREEN_BGR = (0, 255, 0)
# Kantenlänge des quadratischen Bilds, das an Claude geht. Die Koordinaten der
# Antwort laufen ebenfalls von 0 bis CANVAS. Damit ist es egal, ob Claude in
# Pixeln oder normiert zählt: beides ergibt dieselben Zahlen. (Bei anderer
# Bildgröße hat Claude gelegentlich unbemerkt in Pixeln geantwortet.)
# Nicht verkleinern: mit 1000 lag ein Marker reproduzierbar 6 mm daneben,
# mit 1568 alle unter 1 mm.
CANVAS = 1568
ZOOM_PADDING = 0.08  # Rand um den gefundenen Bereich, Anteil seiner Größe

COORDINATES = f"""Das Bild ist {CANVAS}×{CANVAS} Pixel groß. Das Kamerabild liegt oben links darin; ein grauer Rand rechts oder unten gehört nicht dazu. Koordinaten sind Pixel dieses Bildes: x läuft von 0 (linker Rand) bis {CANVAS} (rechter Rand), y von 0 (oberer Rand) bis {CANVAS} (unterer Rand)."""

SYSTEM_PROMPT = f"""Du lokalisierst ein Objekt in einem Kamerabild. Das Ergebnis steuert einen Roboterarm, deshalb zählt die genaue Position.

Gib den engsten achsenparallelen Rahmen um das gesuchte Objekt zurück. {COORDINATES}

Passen mehrere Objekte zur Beschreibung, nimm das, das am besten passt, und sag in label, welches du gewählt hast. Ist das Objekt nicht im Bild zu sehen, setze found auf false und alle Koordinaten auf 0; rate keine Position."""

# Erster Durchgang bei --zoom: nicht das Ziel, sondern seine Umgebung finden
REGION_PROMPT = f"""Du bekommst ein Kamerabild und die Beschreibung eines kleinen Objekts. Das Objekt ist im Gesamtbild zu klein, um es sicher zu treffen; deshalb wird gleich ein Ausschnitt vergrößert.

Gib NICHT das Objekt selbst zurück, sondern den Rahmen um das Bauteil oder den Bereich, auf dem es sitzt (zum Beispiel die ganze Platine). Der Ausschnitt muss alles enthalten, was man zum eindeutigen Erkennen braucht: Beschriftungen und die Nachbarn, falls abgezählt werden muss.

{COORDINATES} Ist der Bereich nicht im Bild zu sehen, setze found auf false und alle Koordinaten auf 0."""

# Zusatz für den zweiten Durchgang bei --zoom
ZOOM_NOTE = """

Das Bild ist ein vergrößerter Ausschnitt aus einem größeren Kamerabild. \
Ortsangaben in der Beschreibung, die sich auf das ganze Kamerabild beziehen, \
gelten im Ausschnitt nicht mehr."""

SCHEMA = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "label": {"type": "string",
                  "description": "kurz, was genau markiert wurde"},
        **{name: {"type": "integer", "minimum": 0, "maximum": CANVAS}
           for name in ("x_min", "y_min", "x_max", "y_max")},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    },
    "required": ["found", "label", "x_min", "y_min", "x_max", "y_max",
                 "confidence"],
    "additionalProperties": False,
}


class ClaudeError(RuntimeError):
    pass


def find_claude_exe() -> str:
    found = shutil.which("claude")
    if not found:
        raise ClaudeError("Claude Code (claude) ist nicht installiert oder "
                          "nicht im PATH.")
    # Die npm-Installation legt nur ein .cmd-Startskript in den PATH. Über das
    # Skript gingen Argumente mit Anführungszeichen und Zeilenumbrüchen kaputt,
    # deshalb die eigentliche Programmdatei direkt starten.
    exe = (Path(found).parent
           / "node_modules/@anthropic-ai/claude-code/bin/claude.exe")
    return str(exe) if exe.exists() else found


def child_env() -> dict:
    env = dict(os.environ)
    if "CLAUDECODE" in env:
        # Aus einer laufenden Claude-Code-Sitzung gestartet: deren Variablen
        # schalten im Kindprozess die Abo-Anmeldung ab.
        for name in list(env):
            if name.startswith("CLAUDE") or name == "ANTHROPIC_BASE_URL":
                del env[name]
    return env


def to_canvas(image: np.ndarray) -> np.ndarray:
    """Legt das Bild oben links auf ein graues Quadrat CANVAS x CANVAS; die
    längere Kante füllt das Quadrat, das Seitenverhältnis bleibt."""
    height, width = image.shape[:2]
    scale = CANVAS / max(height, width)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    resized = cv2.resize(image, size, interpolation=cv2.INTER_AREA
                         if scale < 1 else cv2.INTER_CUBIC)
    canvas = np.full((CANVAS, CANVAS, 3), 128, np.uint8)
    canvas[:size[1], :size[0]] = resized
    return canvas


def ask_claude(image: np.ndarray, query: str, model: str,
               system_prompt: str = SYSTEM_PROMPT) -> dict:
    """Schickt Bild und Beschreibung an Claude, liefert die Antwort nach SCHEMA."""
    ok, jpeg = cv2.imencode(".jpg", to_canvas(image),
                            [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise ClaudeError("Bild konnte nicht kodiert werden")
    message = {"type": "user", "message": {"role": "user", "content": [
        {"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg",
            "data": base64.standard_b64encode(jpeg.tobytes()).decode()}},
        {"type": "text", "text": f"Gesuchtes Objekt: {query}"},
    ]}}
    cmd = [
        find_claude_exe(), "-p",
        "--input-format", "stream-json", "--output-format", "stream-json",
        "--verbose",
        # Keine Werkzeuge, keine Konnektoren, keine gespeicherte Sitzung:
        # schneller Start und ein einzelner Antwortschritt.
        "--tools", "", "--strict-mcp-config", "--no-session-persistence",
        "--disable-slash-commands",
        "--model", model,
        "--system-prompt", system_prompt,
        "--json-schema", json.dumps(SCHEMA),
    ]
    try:
        proc = subprocess.run(cmd, input=json.dumps(message) + "\n",
                              capture_output=True, text=True, encoding="utf-8",
                              timeout=180, env=child_env())
    except subprocess.TimeoutExpired:
        raise ClaudeError("Claude hat nach 180 s nicht geantwortet") from None

    result = None
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            result = event
    if result is None:
        raise ClaudeError("Keine Antwort von claude: "
                          + (proc.stderr.strip() or proc.stdout.strip())[:400])
    if result.get("is_error"):
        text = str(result.get("result", ""))
        if "authenticate" in text.lower() or "login" in text.lower():
            text += "  ->  einmalig im Terminal ausführen: claude auth login"
        raise ClaudeError(text)

    answer = result.get("structured_output")
    if answer is None:
        # Falls die Antwort nur als Text kommt: JSON daraus lesen
        text = str(result.get("result", ""))
        try:
            answer = json.loads(text[text.index("{"):text.rindex("}") + 1])
        except ValueError:
            raise ClaudeError(f"Antwort nicht lesbar: {text[:300]}") from None
    return answer


def box_px(answer: dict, width: int, height: int) -> tuple:
    """Rahmen einer Antwort in Pixeln des Bilds (width x height), das als
    Quadrat verschickt wurde."""
    factor = max(width, height) / CANVAS
    xs = sorted(float(np.clip(answer[k] * factor, 0, width))
                for k in ("x_min", "x_max"))
    ys = sorted(float(np.clip(answer[k] * factor, 0, height))
                for k in ("y_min", "y_max"))
    return xs[0], ys[0], xs[1], ys[1]


def locate(image: np.ndarray, query: str, model: str = "opus",
           zoom: bool = False) -> dict:
    """Pixelregion des beschriebenen Objekts im Bild.

    zoom=True: erst den Bereich finden, auf dem das Objekt sitzt, dann das
    Objekt in einem Ausschnitt in voller Auflösung (zwei Anfragen).
    """
    height, width = image.shape[:2]
    result = {"query": query, "found": False, "label": "", "confidence": "low",
              "image_size": [width, height], "box": None, "center": None}
    target, off_x, off_y = image, 0, 0
    system_prompt = SYSTEM_PROMPT

    if zoom:
        region = ask_claude(image, query, model, REGION_PROMPT)
        if not region["found"]:
            result.update(label=region["label"], confidence=region["confidence"])
            return result
        rx0, ry0, rx1, ry1 = box_px(region, width, height)
        pad_x, pad_y = ZOOM_PADDING * (rx1 - rx0), ZOOM_PADDING * (ry1 - ry0)
        off_x, off_y = int(max(0, rx0 - pad_x)), int(max(0, ry0 - pad_y))
        end_x = int(min(width, np.ceil(rx1 + pad_x)))
        end_y = int(min(height, np.ceil(ry1 + pad_y)))
        if end_x - off_x < 2 or end_y - off_y < 2:
            raise ClaudeError(f"Claude hat einen leeren Bereich geliefert: {region}")
        target = image[off_y:end_y, off_x:end_x]
        result["region"] = [off_x, off_y, end_x, end_y]
        system_prompt = SYSTEM_PROMPT + ZOOM_NOTE

    answer = ask_claude(target, query, model, system_prompt)
    result.update(found=bool(answer["found"]), label=answer["label"],
                  confidence=answer["confidence"])
    if not result["found"]:
        return result

    bx0, by0, bx1, by1 = box_px(answer, target.shape[1], target.shape[0])
    x0, y0 = int(off_x + bx0), int(off_y + by0)
    x1 = min(width, int(np.ceil(off_x + bx1)))
    y1 = min(height, int(np.ceil(off_y + by1)))
    if x1 <= x0 or y1 <= y0:
        raise ClaudeError(f"Claude hat einen leeren Rahmen geliefert: {answer}")
    # box: [x_min, y_min, x_max, y_max], die max-Werte liegen außerhalb
    result["box"] = [x0, y0, x1, y1]
    result["center"] = [round(off_x + (bx0 + bx1) / 2, 1),
                        round(off_y + (by0 + by1) / 2, 1)]
    return result


def add_table_mm(result: dict, image: np.ndarray) -> None:
    """Ergänzt center_mm (Tisch-Millimeter), wenn eine Tisch-Kalibrierung da ist."""
    if not DEFAULT_TABLE.exists():
        return
    try:
        H, marker_ids = table_homography(image, load_table(DEFAULT_TABLE))
    except TableError as e:
        result["center_mm"] = None
        result["table_error"] = str(e)
        return
    x, y = to_mm(H, [result["center"]])[0]
    result["center_mm"] = [round(float(x), 1), round(float(y), 1)]
    result["table_markers"] = marker_ids


def mark_green(image: np.ndarray, box: list[int]) -> np.ndarray:
    out = image.copy()
    x0, y0, x1, y1 = box
    out[y0:y1, x0:x1] = GREEN_BGR
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("query", help='Beschreibung, z. B. "der rote Pin links"')
    ap.add_argument("--source",
                    help="Kamera-Index, Bilddatei oder Bild-URL (Standard: "
                         "Handy-Livebild, mit --zoom das Handy-Einzelfoto)")
    ap.add_argument("--zoom", action="store_true",
                    help="für kleine Ziele: erst den Bereich suchen, dann das "
                         "Ziel im Ausschnitt in voller Auflösung (zwei Anfragen)")
    ap.add_argument("--model", default="opus",
                    help="Claude-Modell (Standard: opus)")
    args = ap.parse_args()

    source = args.source or (PHOTO_SOURCE if args.zoom else DEFAULT_SOURCE)
    try:
        src = FrameSource(source)
        frame = src.read()
        src.close()
        result = locate(frame, args.query, args.model, zoom=args.zoom)
        if result["found"]:
            add_table_mm(result, frame)
    except (RuntimeError, OSError) as e:  # Claude-Fehler oder Kamera nicht erreichbar
        print(f"Fehler: {e}", file=sys.stderr)
        result = {"query": args.query, "found": False, "error": str(e),
                  "box": None, "center": None}
    result["source"] = source

    # Die Ergebnisdateien immer neu schreiben, auch im Fehlerfall: sonst läse
    # das Folgeprogramm das Ziel vom letzten Lauf.
    OUTPUT_DIR.mkdir(exist_ok=True)
    marked_path = OUTPUT_DIR / "pin_marked.png"
    if result["found"]:
        # PNG, damit das Grün exakt bleibt (JPEG würde es verschmieren)
        save_image(marked_path, mark_green(frame, result["box"]))
        result["marked_image"] = str(marked_path)
    elif marked_path.exists():
        marked_path.unlink()  # kein veraltetes Bild vom letzten Lauf liegen lassen
    text = json.dumps(result, ensure_ascii=False, indent=2)
    (OUTPUT_DIR / "pin_result.json").write_text(text, encoding="utf-8")
    print(text)
    if "error" in result:
        return 1
    return 0 if result["found"] else 2


if __name__ == "__main__":
    sys.exit(main())
