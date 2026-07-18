#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ring_mqtt.py — MQTT-Bruecke: HiveMQ  ->  Ring-Daemon (ueber Dateien).

Rolle: Verbindet die Cloud (HiveMQ, von der Vercel-Seite bedient) mit dem
lokalen Ring-Daemon, OHNE den Daemon zu aendern. Empfangene Befehle/Alarme
werden validiert und in die Dateien geschrieben, die der Daemon ohnehin
beobachtet (current_cmd.json / alarms.json).

Topics:
  sensori/ring/set        (Web->Board)  {pattern,colors,period_ms,duration_s}
  sensori/ring/schedule   (Web->Board)  {id,at,repeat,action}  oder {id,cancel:true}
  sensori/schedule/state  (Board->Web, retained)  Liste aktiver Alarme

Zugangsdaten: /etc/siesg/mqtt.conf (dieselbe Datei wie der C-Daemon) — dadurch
liegen die Secrets nur an EINER Stelle und nie im Code/Repo.

Laeuft als root (liest /etc/siesg/mqtt.conf) via systemd. Braucht Internet.
"""
import json
import os
import ssl
from datetime import datetime

import paho.mqtt.client as mqtt

import ring_engine as re  # nur zur Validierung (RingCommand)

CONF = "/etc/siesg/mqtt.conf"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CMD_FILE = os.path.join(BASE_DIR, "current_cmd.json")
ALARM_FILE = os.path.join(BASE_DIR, "alarms.json")

TOPIC_SET = "sensori/ring/set"
TOPIC_SCHEDULE = "sensori/ring/schedule"
TOPIC_STATE = "sensori/schedule/state"

# In-Memory-Alarme: id -> rohes Alarm-Objekt (so wie es alarms.json braucht)
alarms: dict[str, dict] = {}


def log(m: str) -> None:
    print(f"[ring_mqtt] {m}", flush=True)


def load_conf(path: str) -> dict:
    cfg = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    return cfg


def atomic_write(path: str, text: str) -> None:
    """Erst in temp schreiben, dann umbenennen -> Daemon liest nie halbe Datei."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def load_existing_alarms() -> None:
    try:
        with open(ALARM_FILE) as f:
            for obj in json.load(f):
                if isinstance(obj, dict) and "id" in obj:
                    alarms[str(obj["id"])] = obj
    except Exception:
        pass


def persist_alarms() -> None:
    atomic_write(ALARM_FILE, json.dumps(list(alarms.values())))


def state_payload() -> str:
    out = []
    for o in alarms.values():
        out.append({
            "id": o.get("id"),
            "at": o.get("at"),
            "repeat": o.get("repeat", "once"),
            "pattern": (o.get("action") or {}).get("pattern"),
        })
    return json.dumps(out)


def on_connect(client, userdata, flags, rc):
    if rc == 0:
        log("verbunden mit HiveMQ")
        client.subscribe([(TOPIC_SET, 1), (TOPIC_SCHEDULE, 1)])
        # aktuellen Alarm-Zustand retained veroeffentlichen
        client.publish(TOPIC_STATE, state_payload(), qos=1, retain=True)
    else:
        log(f"Verbindung fehlgeschlagen (rc={rc})")


def on_message(client, userdata, msg):
    payload = msg.payload.decode("utf-8", "replace").strip()

    if msg.topic == TOPIC_SET:
        try:
            re.RingCommand.from_json(payload)          # nur validieren
        except Exception as e:
            log(f"ungueltiger ring/set verworfen: {e}")
            return
        atomic_write(CMD_FILE, payload)                # Daemon uebernimmt sofort
        log(f"Muster gesetzt: {payload[:80]}")

    elif msg.topic == TOPIC_SCHEDULE:
        try:
            d = json.loads(payload)
        except Exception as e:
            log(f"ungueltiges ring/schedule verworfen: {e}")
            return
        aid = str(d.get("id") or f"a{len(alarms) + 1}")
        if d.get("cancel"):
            alarms.pop(aid, None)
            log(f"Alarm {aid} geloescht")
        else:
            try:
                datetime.strptime(str(d["at"]), "%H:%M")   # at-Format pruefen
                re.RingCommand.from_json(d["action"])       # action validieren
            except Exception as e:
                log(f"ungueltiger Alarm verworfen: {e}")
                return
            d["id"] = aid
            alarms[aid] = d
            log(f"Alarm {aid} gesetzt: {d.get('at')} ({d.get('repeat', 'once')})")
        persist_alarms()                                    # Daemon liest neu
        client.publish(TOPIC_STATE, state_payload(), qos=1, retain=True)


def main() -> None:
    cfg = load_conf(CONF)
    host = cfg["host"]
    port = int(cfg.get("port", 8883))
    load_existing_alarms()

    client = mqtt.Client(client_id="siesg-ring-bridge", clean_session=True)
    client.username_pw_set(cfg.get("user"), cfg.get("pass"))
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)   # System-CA-Zertifikate
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    log(f"verbinde mit {host}:{port} ...")
    client.connect(host, port, keepalive=60)
    client.loop_forever()


if __name__ == "__main__":
    main()
