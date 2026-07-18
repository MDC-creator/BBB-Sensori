#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rgb_mqtt.py — RGB-LED per MQTT steuern (Website) + Temperatur als Default.

Rolle: Ersetzt den alten (toten) C-Daemon fuer die RGB-LED. Abonniert
sensori/led/set und setzt die LED-Farbe. Ohne aktiven Befehl zeigt die LED
die Temperatur (wie der bisherige rgb_temp-Dienst).

WICHTIG - Pins: Die LED haengt physisch an den P8-Pins (gpiochip1):
    Rot   = Linie 7  (P8_46)
    Gruen = Linie 6  (P8_45)
    Blau  = Linie 9  (P8_44)  -- Blau ist bei Wackelkontakt dimm (Vf ~ 3,3V)
Aktiv-HIGH, reine An/Aus-Ansteuerung (die 8 Grundfarben, wie das Website-Format).

Protokoll:
  sensori/led/set  (Web->Board):
     {"color":"red|green|blue|yellow|cyan|magenta|white|off|auto"}
     "auto" = zurueck zum Temperatur-Modus.
  sensori/led/state (Board->Web, retained): {"color":"<aktuell>"}

Zugangsdaten: /etc/siesg/mqtt.conf. Laeuft als root via systemd.
"""
import json
import ssl
import subprocess
import threading
import time

import gpiod
from gpiod.line import Direction, Value
import paho.mqtt.client as mqtt

CONF = "/etc/siesg/mqtt.conf"
TOPIC_SET = "sensori/led/set"
TOPIC_STATE = "sensori/led/state"

CHIP = "gpiochip1"
R_LINE, G_LINE, B_LINE = 7, 6, 9   # P8_46 / P8_45 / P8_44
I2CTRANSFER = "/usr/sbin/i2ctransfer"
I2C_BUS = "2"
AHT_ADDR = "0x38"

# 8 Grundfarben als (r,g,b) an/aus
COLORS = {
    "off":     (0, 0, 0),
    "red":     (1, 0, 0),
    "green":   (0, 1, 0),
    "blue":    (0, 0, 1),
    "yellow":  (1, 1, 0),
    "cyan":    (0, 1, 1),
    "magenta": (1, 0, 1),
    "white":   (1, 1, 1),
}

state = {"mode": "temp", "color": "off"}   # mode: "temp" | "manual"
state_lock = threading.Lock()


def log(m):
    print(f"[rgb_mqtt] {m}", flush=True)


def load_conf(path):
    cfg = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    return cfg


def read_temp():
    """AHT20 -> Temperatur in C oder None."""
    try:
        subprocess.run([I2CTRANSFER, "-y", I2C_BUS, "w3@" + AHT_ADDR,
                        "0xac", "0x33", "0x00"], check=True, capture_output=True)
        time.sleep(0.08)
        out = subprocess.check_output([I2CTRANSFER, "-y", I2C_BUS, "r7@" + AHT_ADDR])
        b = [int(x, 16) for x in out.split()]
        t_raw = (((b[3] & 0x0F) << 16) | (b[4] << 8) | b[5])
        return t_raw / 1048576.0 * 200.0 - 50.0
    except Exception:
        return None


def temp_color(t):
    if t is None:
        return "off"
    if t >= 35.0:
        return "red"
    if t >= 20.0:
        return "green"
    return "blue"


class Led:
    def __init__(self):
        out = gpiod.LineSettings(direction=Direction.OUTPUT,
                                 output_value=Value.INACTIVE)
        self.req = gpiod.request_lines(
            "/dev/" + CHIP,
            consumer="rgb_mqtt",
            config={R_LINE: out, G_LINE: out, B_LINE: out},
        )

    def set(self, name):
        rv, gv, bv = COLORS.get(name, (0, 0, 0))
        self.req.set_values({
            R_LINE: Value.ACTIVE if rv else Value.INACTIVE,
            G_LINE: Value.ACTIVE if gv else Value.INACTIVE,
            B_LINE: Value.ACTIVE if bv else Value.INACTIVE,
        })


def display_loop(led, client):
    """Zeigt fortlaufend die aktuelle Farbe; im Temp-Modus alle 2s aktualisiert."""
    last_published = None
    while True:
        with state_lock:
            mode = state["mode"]
            manual = state["color"]
        if mode == "temp":
            shown = temp_color(read_temp())
        else:
            shown = manual
        led.set(shown)
        if shown != last_published:
            client.publish(TOPIC_STATE, json.dumps({"color": shown}),
                           qos=1, retain=True)
            last_published = shown
            log(f"LED = {shown} ({mode})")
        time.sleep(2.0)


def on_connect(client, userdata, flags, rc):
    if rc == 0:
        log("verbunden mit HiveMQ")
        client.subscribe(TOPIC_SET, qos=1)
    else:
        log(f"Verbindung fehlgeschlagen rc={rc}")


def on_message(client, userdata, msg):
    try:
        d = json.loads(msg.payload.decode("utf-8", "replace"))
        color = str(d.get("color", "")).strip().lower()
    except Exception as e:
        log(f"ungueltige Nachricht: {e}")
        return
    if color == "auto":
        with state_lock:
            state["mode"] = "temp"
        log("Modus -> Temperatur (auto)")
    elif color in COLORS:
        with state_lock:
            state["mode"] = "manual"
            state["color"] = color
        log(f"Befehl: {color}")
    else:
        log(f"unbekannte Farbe verworfen: {color!r}")


def main():
    cfg = load_conf(CONF)
    led = Led()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id="siesg-rgb-bridge", clean_session=True)
    client.username_pw_set(cfg.get("user"), cfg.get("pass"))
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect(cfg["host"], int(cfg.get("port", 8883)), keepalive=60)
    client.loop_start()
    display_loop(led, client)


if __name__ == "__main__":
    main()
