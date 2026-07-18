#!/usr/bin/env python3
"""OPC-UA-Server als IT/OT-Bruecke.

Abonniert das interne MQTT-Topic sensori/sensors (das der Sensor-Dienst
publiziert) und stellt die Werte als OPC-UA-Nodes bereit. Ein OPC-UA-Client
(Leitsystem, UaExpert, asyncua-Client) kann den Node-Baum browsen und die
Messwerte live lesen.

Endpoint: opc.tcp://0.0.0.0:4840/siesg/
Zugangsdaten des MQTT-Brokers: /etc/siesg/mqtt.conf (wie die uebrigen Dienste).
"""
import json
import ssl

import paho.mqtt.client as mqtt
from asyncua.sync import Server

CONF = "/etc/siesg/mqtt.conf"
TOPIC = "sensori/sensors"
ENDPOINT = "opc.tcp://0.0.0.0:4840/siesg/"
URI = "http://siesg.sensori/opcua"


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


def build_server():
    """OPC-UA-Server mit dem Node-Baum aufsetzen."""
    server = Server()
    server.set_endpoint(ENDPOINT)
    server.set_server_name("SIESG Sensor Gateway")
    idx = server.register_namespace(URI)

    gateway = server.nodes.objects.add_object(idx, "SensorGateway")
    nodes = {
        "temp": gateway.add_variable(idx, "Temperature", 0.0),
        "humidity": gateway.add_variable(idx, "Humidity", 0.0),
        "distance": gateway.add_variable(idx, "Distance", 0.0),
        "status": gateway.add_variable(idx, "Status", "startet"),
    }
    return server, nodes


def main():
    cfg = load_conf(CONF)
    server, nodes = build_server()

    def on_message(_client, _userdata, msg):
        try:
            data = json.loads(msg.payload)
        except json.JSONDecodeError:
            return
        for key in ("temp", "humidity", "distance"):
            value = data.get(key)
            if value is not None:
                nodes[key].write_value(float(value))
        if data.get("status") is not None:
            nodes["status"].write_value(str(data["status"]))

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id="siesg-opcua")
    client.username_pw_set(cfg.get("user"), cfg.get("pass"))
    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.on_message = on_message
    client.connect(cfg["host"], int(cfg.get("port", 8883)), keepalive=60)
    client.subscribe(TOPIC, qos=0)
    client.loop_start()

    server.start()
    print(f"[opcua] Server laeuft auf {ENDPOINT}", flush=True)
    try:
        # Der Server laeuft im Hintergrund-Thread; hier nur wach bleiben.
        import threading

        threading.Event().wait()
    finally:
        client.loop_stop()
        server.stop()


if __name__ == "__main__":
    main()
