#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sensor_mqtt.py — Liest die Sensoren und publisht sie an die Website (HiveMQ).

Topic sensori/sensors (retained), Format passend zum Sensori-Dashboard:
  { "temp": <C>, "humidity": <%>, "distance": <cm|null>,
    "cpu_temp": <C|null>, "status": "ok"|"error", "ts": <ms> }

Quellen:
  - AHT20 (I2C Bus 2, 0x38) -> Temperatur + Feuchte  (via i2ctransfer)
  - HC-SR04 -> Distanz  (NOCH NICHT: Sensor liefert derzeit keinen Wert -> null)
  - CPU-Temp -> auf diesem Board nicht vorhanden -> null

Zugangsdaten: /etc/siesg/mqtt.conf (dieselbe wie die anderen Dienste).
Laeuft als root via systemd. Braucht Internet.
"""
import json
import ssl
import subprocess
import time

import paho.mqtt.client as mqtt

CONF = "/etc/siesg/mqtt.conf"
TOPIC = "sensori/sensors"
I2CTRANSFER = "/usr/sbin/i2ctransfer"
I2C_BUS = "2"
AHT_ADDR = "0x38"
INTERVAL = 2.0


def log(m):
    print(f"[sensor_mqtt] {m}", flush=True)


def load_conf(path):
    cfg = {}
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    return cfg


def read_aht20():
    """AHT20 -> (temp_C, humidity_%) oder (None, None)."""
    try:
        subprocess.run([I2CTRANSFER, "-y", I2C_BUS, "w3@" + AHT_ADDR,
                        "0xac", "0x33", "0x00"], check=True, capture_output=True)
        time.sleep(0.08)  # AHT20 Messdauer ~80 ms
        out = subprocess.check_output([I2CTRANSFER, "-y", I2C_BUS, "r7@" + AHT_ADDR])
        b = [int(x, 16) for x in out.split()]
        if len(b) < 6:
            return None, None
        # Feuchte = obere 20 Bit (b[1], b[2], obere 4 Bit von b[3])
        h_raw = ((b[1] << 12) | (b[2] << 4) | (b[3] >> 4))
        humidity = h_raw / 1048576.0 * 100.0
        # Temperatur = untere 20 Bit (untere 4 Bit von b[3], b[4], b[5])
        t_raw = (((b[3] & 0x0F) << 16) | (b[4] << 8) | b[5])
        temp = t_raw / 1048576.0 * 200.0 - 50.0
        return round(temp, 1), round(humidity, 1)
    except Exception as e:
        log(f"AHT20-Lesefehler: {e}")
        return None, None


def read_cpu_temp():
    """CPU-Temperatur in C oder None (auf diesem Board i.d.R. nicht vorhanden)."""
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return round(int(f.read().strip()) / 1000.0, 1)
    except Exception:
        return None


DISTANCE_SYSFS = "/sys/devices/platform/siesg-sensors/distance"


def read_distance():
    """HC-SR04-Distanz in cm (aus dem Kernel-Treiber) oder None.

    Der Treiber gibt Millimeter aus; -1 = Timeout (kein Echo). Wir wandeln in
    cm und mitteln 3 Messungen (der Sensor rauscht ~1-2 cm).
    """
    vals = []
    for _ in range(3):
        try:
            with open(DISTANCE_SYSFS) as f:
                mm = int(f.read().strip())
            if mm >= 0:
                vals.append(mm)
        except Exception:
            return None
        time.sleep(0.06)
    if not vals:
        return None
    return round(sum(vals) / len(vals) / 10.0, 1)   # mm -> cm, gemittelt


def main():
    cfg = load_conf(CONF)
    client = mqtt.Client(client_id="siesg-sensor-pub", clean_session=True)
    client.username_pw_set(cfg.get("user"), cfg.get("pass"))
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect(cfg["host"], int(cfg.get("port", 8883)), keepalive=60)
    client.loop_start()
    log(f"verbunden, publiziere alle {INTERVAL:.0f}s auf {TOPIC}")

    while True:
        temp, humidity = read_aht20()
        payload = {
            "temp": temp,
            "humidity": humidity,
            "distance": read_distance(),
            "cpu_temp": read_cpu_temp(),
            "status": "ok" if temp is not None else "error",
            "ts": int(time.time() * 1000),
        }
        client.publish(TOPIC, json.dumps(payload), qos=0, retain=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
