#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ring_daemon.py — Dauerhafter Dienst, der den WS2812-Ring animiert.

Rolle im Gesamtbild:
  - Nutzt die Muster-Engine (ring_engine.render_frame) + PruShmRenderer.
  - Zeigt fortlaufend einen "aktuellen Befehl" an (Default: Regenbogen).
  - Beobachtet zwei Dateien und uebernimmt Aenderungen sofort:
      current_cmd.json  -> aktuelles Muster (Web/MQTT schreibt hier spaeter rein)
      alarms.json       -> Liste von Alarmen (Variante C, auf dem Geraet)
  - Tickt jede Sekunde den Alarm-Scheduler; ein faelliger Alarm ueberlagert
    den aktuellen Befehl fuer seine Dauer und stellt danach das alte Muster
    wieder her.

Laeuft als root (mmap /dev/mem) via systemd. Braucht die v2-PRU-Firmware aktiv.
"""
import json
import os
import time
from datetime import datetime

import ring_engine as re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CMD_FILE = os.path.join(BASE_DIR, "current_cmd.json")
ALARM_FILE = os.path.join(BASE_DIR, "alarms.json")

# Standard nach dem Boot: langsam rotierender Regenbogen (sofort sichtbar,
# loest das "Ring startet nur manuell"-Problem). Wird von current_cmd.json
# ueberschrieben, sobald diese existiert.
DEFAULT_CMD_JSON = '{"pattern":"rainbow","period_ms":4000,"colors":["white"]}'

FPS = 50


def log(msg: str) -> None:
    print(f"[ring_daemon] {msg}", flush=True)


def mtime(path: str) -> float:
    try:
        return os.stat(path).st_mtime
    except FileNotFoundError:
        return 0.0


def read_text(path: str) -> str | None:
    try:
        with open(path, "r") as f:
            return f.read().strip()
    except FileNotFoundError:
        return None


def load_alarms(scheduler: "re.Scheduler") -> None:
    """alarms.json (Liste von Alarm-Objekten) in den Scheduler laden."""
    txt = read_text(ALARM_FILE)
    # Ausloese-Historie ueber das Neuladen retten: sonst gilt nach jedem Schreiben
    # der Datei jeder Alarm wieder als "heute noch nicht gefeuert" und ein gerade
    # laufender Alarm feuert in derselben Minute erneut.
    fired = {aid: a.last_fired_day for aid, a in scheduler.alarms.items()}
    scheduler.alarms.clear()
    if not txt:
        return
    try:
        entries = json.loads(txt)
    except Exception as e:  # defekte Datei soll den Daemon nicht killen
        log(f"alarms.json fehlerhaft: {e}")
        return
    for entry in entries:
        try:
            scheduler.apply(entry)
        except Exception as e:  # ein fauler Eintrag darf die anderen nicht mitnehmen
            log(f"Alarm uebersprungen: {e}")
    for aid, day in fired.items():
        if aid in scheduler.alarms:
            scheduler.alarms[aid].last_fired_day = day


def main() -> None:
    renderer = re.PruShmRenderer()
    scheduler = re.Scheduler()

    # Startzustand laden
    current = re.RingCommand.from_json(read_text(CMD_FILE) or DEFAULT_CMD_JSON)
    cmd_mtime = mtime(CMD_FILE)
    load_alarms(scheduler)
    alarm_mtime = mtime(ALARM_FILE)
    log(f"gestartet. Startmuster: {current.pattern}, Alarme: {len(scheduler.alarms)}")

    # Ueberlagerung fuer Alarme UND zeitbegrenzte Sofort-Befehle:
    #   base_cmd       = dauerhaftes Hintergrundmuster (Befehl OHNE duration_s)
    #   current        = was gerade laeuft (evtl. temporaer)
    #   override_until = >0: current laeuft nur bis dahin, dann zurueck zu base_cmd
    dt = 1.0 / FPS
    t0 = time.monotonic()     # Startzeit des aktuellen Musters (fuer Animation)
    last_sched = 0.0
    if current.duration_s:
        base_cmd = re.RingCommand.from_json(DEFAULT_CMD_JSON)
        override_until = t0 + current.duration_s
    else:
        base_cmd = current
        override_until = 0.0

    while True:
        now = time.monotonic()

        # (1) Befehlsdatei geaendert? -> neues Muster uebernehmen
        m = mtime(CMD_FILE)
        if m != cmd_mtime:
            cmd_mtime = m
            txt = read_text(CMD_FILE)
            if txt:
                try:
                    newcmd = re.RingCommand.from_json(txt)
                    current = newcmd
                    t0 = now
                    if newcmd.duration_s:
                        # zeitbegrenzter Sofort-Befehl -> nach duration zurueck zu base
                        override_until = now + newcmd.duration_s
                    else:
                        # dauerhaftes Muster -> wird das neue Hintergrundmuster
                        base_cmd = newcmd
                        override_until = 0.0
                    log(f"neues Muster: {current.pattern} {[c for c in current.colors]}"
                        + (f" fuer {newcmd.duration_s}s" if newcmd.duration_s else ""))
                except Exception as e:
                    log(f"current_cmd.json fehlerhaft: {e}")

        # (2) Alarmdatei geaendert? -> neu laden
        am = mtime(ALARM_FILE)
        if am != alarm_mtime:
            alarm_mtime = am
            load_alarms(scheduler)
            log(f"Alarme neu geladen: {len(scheduler.alarms)}")

        # (3) Alarm-Scheduler einmal pro Sekunde pruefen
        if now - last_sched >= 1.0:
            last_sched = now
            for a in scheduler.due(datetime.now()):
                current = a.action
                override_until = now + (a.action.duration_s or 60.0)
                t0 = now
                log(f"ALARM {a.id} ausgeloest -> {a.action.pattern}")

        # (4) Ueberlagerung (Alarm ODER zeitbegrenzter Befehl) zu Ende?
        #     -> zurueck zum dauerhaften Hintergrundmuster
        if override_until and now >= override_until:
            current = base_cmd
            override_until = 0.0
            t0 = now
            log(f"Ueberlagerung beendet -> zurueck zu {base_cmd.pattern}")

        # (5) aktuelles Frame anzeigen
        renderer.show(re.render_frame(current, now - t0))
        time.sleep(dt)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
