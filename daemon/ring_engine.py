#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ring_engine.py  —  Animations- und Alarm-Engine fuer den WS2812 12-LED-Ring.

WARUM DIESES MODUL EXISTIERT
----------------------------
Die aktuelle PRU-Firmware (ws2812_pru1.c) erzeugt ihren Regenbogen SELBST und
liest nichts von Linux. Um beliebige Farben/Muster/Alarme per Chat steuern zu
koennen, drehen wir die Rollen um (Design: "dummer Anzeiger + Linux rechnet"):

    +-------------------+        Shared-RAM         +---------------------+
    |  Linux (dieses    |  ---- 12 x (G,R,B) ---->   |  PRU0 (Firmware)    |
    |  Modul rechnet     |     Frame-Puffer          |  liest Puffer, sendet|
    |  die Animation)   |                            |  ihn an den Ring     |
    +-------------------+                            +---------------------+

Dieses Modul ist BEWUSST hardware-unabhaengig: Es berechnet nur die 12 Farben
pro Bild ("Frame"). WOHIN das Bild geht, entscheidet ein austauschbarer
"Renderer" (Backend):
  - TerminalRenderer  -> malt den Ring als farbige Bloecke ins Terminal (Test)
  - PruShmRenderer    -> schreibt den Frame in den PRU-Shared-RAM (spaeter, BBB)

So kann die komplette Logik OHNE BeagleBone getestet werden. Auf dem BBB wird
nur der Renderer ausgetauscht, die Animations-/Alarm-Logik bleibt identisch.

Protokoll (identisch zur Vercel-Seite):
  Muster:  {"pattern":"rotate","colors":["red","yellow"],"period_ms":200,"duration_s":60}
  Alarm:   {"id":"a1","at":"10:00","repeat":"daily",
            "action":{"pattern":"blink","colors":["red"],"period_ms":500,"duration_s":60}}
"""

from __future__ import annotations
import json
import math
import random
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime

NUM_LEDS = 12

# Standard-Helligkeitsdeckel: Der Ring haengt an 3,3 V, deshalb dimmen wir
# wie die Firmware auf ~128/255, um die Versorgung zu schonen.
DEFAULT_MAX_BRIGHTNESS = 128


# ---------------------------------------------------------------------------
# 1) Farben  —  Name/Stimmung -> (r, g, b)
# ---------------------------------------------------------------------------
# Die "echte" Sprache->Farbe-Uebersetzung macht das LLM (Groq) auf der
# Vercel-Seite. Diese Tabelle ist (a) die strenge Whitelist zur Validierung und
# (b) ein lokaler Fallback zum Testen ohne Cloud (analog zum Sensori-Mock).
COLORS = {
    "off":     (0, 0, 0),
    "red":     (255, 0, 0),
    "green":   (0, 255, 0),
    "blue":    (0, 0, 255),
    "yellow":  (255, 255, 0),
    "cyan":    (0, 255, 255),
    "magenta": (255, 0, 255),
    "white":   (255, 255, 255),
    "orange":  (255, 90, 0),
    "purple":  (140, 0, 255),
    "pink":    (255, 60, 120),
}

# Stimmungs-/Beschreibungs-Woerter (DE/EN) -> Farbnamen. Nur fuer den lokalen
# Test-Parser; im Echtbetrieb liefert das LLM bereits konkrete Farben.
MOOD_WORDS = {
    "alarm": "red", "gefahr": "red", "heiss": "red", "hot": "red",
    "beruhigend": "blue", "ruhig": "blue", "calm": "blue", "kalt": "blue", "cold": "blue",
    "natur": "green", "ok": "green", "normal": "green",
    "sonnenuntergang": "orange", "sunset": "orange", "warm": "orange",
    "party": "magenta", "disco": "magenta",
}


def resolve_color(name: str) -> tuple[int, int, int]:
    """Farbname -> RGB. Unbekannt -> ValueError (strenge Whitelist)."""
    key = name.strip().lower()
    if key in COLORS:
        return COLORS[key]
    if key in MOOD_WORDS:
        return COLORS[MOOD_WORDS[key]]
    raise ValueError(f"Unbekannte Farbe: {name!r}")


def scale(rgb: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    """Helligkeit skalieren (factor 0.0..1.0)."""
    return tuple(max(0, min(255, int(c * factor))) for c in rgb)


def hsv_to_rgb(h: float, s: float, v: float) -> tuple[int, int, int]:
    """Farbkreis-Helfer fuer das Regenbogen-Muster. h,s,v in 0..1."""
    i = int(h * 6.0)
    f = h * 6.0 - i
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    r, g, b = [(v, t, p), (q, v, p), (p, v, t),
               (p, q, v), (t, p, v), (v, p, q)][i % 6]
    return (int(r * 255), int(g * 255), int(b * 255))


# ---------------------------------------------------------------------------
# 2) Befehl (aus JSON geparst + validiert)
# ---------------------------------------------------------------------------
VALID_PATTERNS = {"solid", "blink", "rotate", "pulse", "rainbow", "wipe", "sparkle"}


@dataclass
class RingCommand:
    pattern: str = "solid"
    colors: list[tuple[int, int, int]] = field(default_factory=lambda: [COLORS["off"]])
    period_ms: int = 1000          # charakteristische Dauer (siehe Muster unten)
    duration_s: float | None = None  # None = dauerhaft bis zum naechsten Befehl
    brightness: int = DEFAULT_MAX_BRIGHTNESS  # Deckel 0..255

    @staticmethod
    def from_json(payload: str | dict) -> "RingCommand":
        d = json.loads(payload) if isinstance(payload, str) else dict(payload)

        # Rueckwaertskompatibel: altes {"color":"red"} == solid einer Farbe
        if "color" in d and "colors" not in d:
            d = {"pattern": "solid", "colors": [d["color"]]}

        pattern = str(d.get("pattern", "solid")).lower()
        if pattern not in VALID_PATTERNS:
            raise ValueError(f"Ungueltiges Muster: {pattern!r}")

        raw_colors = d.get("colors") or ["off"]
        if not isinstance(raw_colors, list) or not (1 <= len(raw_colors) <= 8):
            raise ValueError("colors muss eine Liste mit 1..8 Eintraegen sein")
        colors = [resolve_color(c) for c in raw_colors]

        # Zahlen in sichere Grenzen zwingen ("clampen")
        period_ms = int(d.get("period_ms", 1000))
        period_ms = max(50, min(5000, period_ms))

        duration_s = d.get("duration_s")
        if duration_s is not None:
            duration_s = max(1.0, min(3600.0, float(duration_s)))

        brightness = int(d.get("brightness", DEFAULT_MAX_BRIGHTNESS))
        brightness = max(0, min(255, brightness))

        return RingCommand(pattern, colors, period_ms, duration_s, brightness)


# ---------------------------------------------------------------------------
# 3) Animations-Engine  —  Befehl + verstrichene Zeit -> 12 Farben (ein Frame)
# ---------------------------------------------------------------------------
# Bedeutung von period_ms je Muster:
#   rotate  = Zeit fuer EINE volle Umdrehung
#   blink   = Zeit fuer EINEN An+Aus-Zyklus
#   pulse   = Zeit fuer EINEN Atemzug (dunkel->hell->dunkel)
#   rainbow = Zeit fuer eine volle Farbkreis-Umdrehung
#   wipe    = Zeit, bis der Ring einmal voll aufgefuellt ist
#   sparkle = Zeit zwischen zwei Funkel-Bildern
def render_frame(cmd: RingCommand, t: float) -> list[tuple[int, int, int]]:
    """Berechnet die 12 LED-Farben zum Zeitpunkt t (Sekunden seit Befehlsstart)."""
    n = NUM_LEDS
    b = cmd.brightness / 255.0
    period = cmd.period_ms / 1000.0
    cols = cmd.colors

    if cmd.pattern == "solid":
        # Eine Farbe -> ganzer Ring; mehrere -> gleichmaessige Segmente.
        frame = [cols[i * len(cols) // n] for i in range(n)]

    elif cmd.pattern == "blink":
        on = (int(t / (period / 2)) % 2) == 0
        c = cols[0] if on else COLORS["off"]
        frame = [c] * n

    elif cmd.pattern == "rotate":
        # Farben als Segmente um den Ring legen und drehen.
        offset = (t / period) * n
        frame = []
        for i in range(n):
            idx = int((i + offset) % n) * len(cols) // n
            frame.append(cols[idx % len(cols)])

    elif cmd.pattern == "pulse":
        # Sinus-Atmung: Helligkeit 0..1..0
        level = 0.5 * (1 - math.cos(2 * math.pi * (t / period)))
        frame = [scale(cols[0], level) for _ in range(n)]

    elif cmd.pattern == "rainbow":
        offset = (t / period)
        frame = [hsv_to_rgb((i / n + offset) % 1.0, 1.0, 1.0) for i in range(n)]

    elif cmd.pattern == "wipe":
        lit = int((t / period) * n) % (n + 1)
        frame = [cols[0] if i < lit else COLORS["off"] for i in range(n)]

    elif cmd.pattern == "sparkle":
        step = int(t / period)
        rnd = random.Random(step)  # pro Schritt reproduzierbar
        frame = [COLORS["off"]] * n
        for _ in range(max(1, n // 3)):
            frame[rnd.randrange(n)] = rnd.choice(cols)

    else:  # sollte durch Validierung nie passieren
        frame = [COLORS["off"]] * n

    # Globalen Helligkeitsdeckel anwenden (3,3-V-Schonung).
    return [scale(c, b) for c in frame]


# ---------------------------------------------------------------------------
# 4) Alarm-Scheduler  (Variante C: Zeitplan lebt auf dem Geraet)
# ---------------------------------------------------------------------------
@dataclass
class Alarm:
    id: str
    at: str            # "HH:MM"
    repeat: str        # "once" | "daily"
    action: RingCommand
    last_fired_day: str | None = None  # Datum, an dem zuletzt ausgeloest


class Scheduler:
    """Speichert Alarme und meldet, wenn einer faellig ist. Kein Cloud noetig."""

    def __init__(self) -> None:
        self.alarms: dict[str, Alarm] = {}

    def apply(self, payload: str | dict) -> str:
        d = json.loads(payload) if isinstance(payload, str) else dict(payload)
        aid = str(d.get("id") or f"a{len(self.alarms) + 1}")
        if d.get("cancel"):
            self.alarms.pop(aid, None)
            return f"Alarm {aid} geloescht"
        # Validiert UND normalisiert: strptime akzeptiert auch "9:30", die Uhr in
        # due() liefert aber immer "09:30". Ohne das Zurueckschreiben via strftime
        # vergleicht due() "9:30" gegen "09:30" -> der Alarm feuert nie.
        at = datetime.strptime(str(d["at"]), "%H:%M").strftime("%H:%M")
        repeat = d.get("repeat", "once")
        action = RingCommand.from_json(d["action"])
        self.alarms[aid] = Alarm(aid, at, repeat, action)
        return f"Alarm {aid} gesetzt: {at} ({repeat}) -> {d['action'].get('pattern')}"

    def due(self, now: datetime) -> list[Alarm]:
        """Gibt die jetzt faelligen Alarme zurueck und markiert sie als ausgeloest."""
        hhmm = now.strftime("%H:%M")
        today = now.strftime("%Y-%m-%d")
        fired = []
        for a in list(self.alarms.values()):
            if a.at == hhmm and a.last_fired_day != today:
                a.last_fired_day = today
                fired.append(a)
                if a.repeat == "once":
                    self.alarms.pop(a.id, None)
        return fired

    def state(self) -> str:
        """Kompakte Liste fuer das Topic sensori/schedule/state (retained)."""
        return json.dumps([
            {"id": a.id, "at": a.at, "repeat": a.repeat, "pattern": a.action.pattern}
            for a in self.alarms.values()
        ])


# ---------------------------------------------------------------------------
# 5) Renderer (Backends)  —  wohin geht der Frame?
# ---------------------------------------------------------------------------
class TerminalRenderer:
    """Malt den Ring als 12 farbige Bloecke ins Terminal (24-Bit-ANSI)."""

    def show(self, frame: list[tuple[int, int, int]]) -> None:
        cells = "".join(f"\x1b[48;2;{r};{g};{b}m  \x1b[0m" for (r, g, b) in frame)
        sys.stdout.write("\r  " + cells)
        sys.stdout.flush()


class PruShmRenderer:
    """
    Schreibt jeden Frame in den PRU-Shared-RAM auf dem BeagleBone (nur BBB!).

    Layout (siehe ws2812_pru1.c v2):
      Linux-Adresse 0x4A310040:  [0]=CMD, [1..36]=12 x G-R-B
    Ablauf pro Frame: 12 Farben (als G-R-B) schreiben, CMD_SEND setzen, auf die
    Quittung der PRU (CMD zurueck auf IDLE) warten.

    Braucht root (mmap auf /dev/mem) und eine laufende v2-Firmware auf PRU0.
    WS2812 erwartet G-R-B, deshalb (r,g,b) -> (g,r,b) beim Schreiben.
    """
    PRU0_SHARED_BASE = 0x4A310000
    WS2812_OFFSET = 0x40
    PAGESIZE = 4096
    CMD_IDLE = 0x00
    CMD_SEND = 0x01

    def __init__(self) -> None:
        import mmap
        import os
        self._os = os
        self._fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
        self._mem = mmap.mmap(self._fd, self.PAGESIZE, offset=self.PRU0_SHARED_BASE)

    def show(self, frame: list[tuple[int, int, int]]) -> None:
        m = self._mem
        off = self.WS2812_OFFSET
        for i, (r, g, b) in enumerate(frame):
            base = off + 1 + i * 3
            m[base + 0] = g & 0xFF   # G
            m[base + 1] = r & 0xFF   # R
            m[base + 2] = b & 0xFF   # B
        m[off] = self.CMD_SEND
        # Auf Quittung warten (PRU setzt CMD zurueck auf IDLE)
        for _ in range(200):
            if m[off] == self.CMD_IDLE:
                break
            time.sleep(0.0005)

    def close(self) -> None:
        self._mem.close()
        self._os.close(self._fd)


# ---------------------------------------------------------------------------
# 6) Lauf-Schleife
# ---------------------------------------------------------------------------
def run(cmd: RingCommand, renderer, fps: int = 50, max_frames: int | None = None):
    """Spielt einen Befehl ab. duration_s begrenzt die Laufzeit (None=unendlich)."""
    dt = 1.0 / fps
    t = 0.0
    frames = 0
    while True:
        renderer.show(render_frame(cmd, t))
        if cmd.duration_s is not None and t >= cmd.duration_s:
            break
        frames += 1
        if max_frames is not None and frames >= max_frames:
            break
        t += dt
        time.sleep(dt)


# ---------------------------------------------------------------------------
# 7) Kleiner lokaler Selbsttest / Demo (ohne Hardware)
# ---------------------------------------------------------------------------
def _demo() -> None:
    r = TerminalRenderer()

    demos = [
        ("rotate rot+gelb (0,2 s/Umdrehung)",
         '{"pattern":"rotate","colors":["red","yellow"],"period_ms":200}'),
        ("blink rot",
         '{"pattern":"blink","colors":["red"],"period_ms":400}'),
        ("pulse blau (atmen)",
         '{"pattern":"pulse","colors":["blue"],"period_ms":1500}'),
        ("rainbow",
         '{"pattern":"rainbow","period_ms":2000,"colors":["white"]}'),
        ("wipe gruen",
         '{"pattern":"wipe","colors":["green"],"period_ms":1200}'),
        ("sparkle bunt",
         '{"pattern":"sparkle","colors":["red","green","blue","yellow"],"period_ms":150}'),
        ("altes Format {\"color\":\"magenta\"}",
         '{"color":"magenta"}'),
    ]

    for title, payload in demos:
        cmd = RingCommand.from_json(payload)
        print(f"\n>>> {title}")
        # ~1,2 s pro Demo, damit man die Bewegung sieht, dann weiter
        run(cmd, r, fps=25, max_frames=30)
    print()

    # Alarm-Demo: Alarm auf "jetzt" setzen und zeigen, dass er faellig wird.
    print("\n>>> Alarm-Scheduler (Variante C)")
    sch = Scheduler()
    now = datetime.now()
    payload = json.dumps({
        "id": "a1", "at": now.strftime("%H:%M"), "repeat": "once",
        "action": {"pattern": "blink", "colors": ["red"],
                   "period_ms": 500, "duration_s": 60},
    })
    print("apply:", sch.apply(payload))
    print("state:", sch.state())
    due = sch.due(now)
    print(f"faellig um {now.strftime('%H:%M')}: {[a.id for a in due]}")
    if due:
        print("-> wuerde ausloesen:", due[0].action.pattern, due[0].action.colors)
    print("state nach 'once'-Ausloesung:", sch.state())


if __name__ == "__main__":
    # Zwei Modi:
    #   (a) ohne Argumente        -> Terminal-Demo (ohne Hardware)
    #   (b) --ring '<json>' [sek] -> auf dem echten Ring abspielen (nur BBB, root)
    if len(sys.argv) > 1 and sys.argv[1] == "--ring":
        payload = sys.argv[2]
        seconds = float(sys.argv[3]) if len(sys.argv) > 3 else None
        cmd = RingCommand.from_json(payload)
        if seconds is not None:
            cmd.duration_s = seconds
        renderer = PruShmRenderer()
        try:
            run(cmd, renderer, fps=50)
        finally:
            renderer.close()
    else:
        _demo()
