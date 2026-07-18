# Architektur

## Überblick

Das Gateway ist streng in Schichten aufgebaut. Jede Schicht hat eine klar
umrissene Aufgabe und eine definierte Schnittstelle zur nächsten – so lässt
sich jede Ebene einzeln testen und begründen.

## Datenfluss

### Sensorwerte (Board → Cloud)
1. **HC-SR04**: Der Kernel-Treiber löst einen 10-µs-Triggerimpuls aus und misst
   die Echo-Pulsdauer per GPIO-Interrupt. Das Ergebnis (mm) liegt in sysfs.
2. **AHT20**: Der Dienst `sensor_mqtt` liest den I²C-Sensor (Bus 2, Adresse
   0x38) und rechnet Temperatur und Feuchte aus den Rohwerten um.
3. `sensor_mqtt` bündelt beide Werte und publiziert sie alle 2 s retained auf
   `sensori/sensors`.

### LED-Ring (Cloud → Board)
1. Die Weboberfläche publiziert ein Kommando auf `sensori/ring/set`
   (Muster, Farben, Dauer) bzw. einen Alarm auf `sensori/ring/schedule`.
2. `ring_mqtt` validiert die Nachricht und schreibt sie atomar in eine
   Zustandsdatei (`current_cmd.json` bzw. `alarms.json`).
3. `ring_daemon` berechnet daraus die Animation, schreibt 12 × G-R-B in den
   PRU-Shared-RAM und setzt das Kommando-Byte.
4. Die **PRU0-Firmware** sendet die Farben mit zyklusgenauem WS2812-Timing an
   den Ring und quittiert über dasselbe Kommando-Byte.

## Zentrale Designentscheidungen

### PRU als Echtzeit-Ausgeber, Linux als Rechenknecht
Das WS2812-Protokoll verlangt Bit-Timing im Bereich weniger hundert Nanosekunden
mit engen Toleranzen. Unter einem nicht-echtzeitfähigen Linux würde der
Scheduler dieses Timing zerstören. Deshalb übernimmt die PRU (200 MHz,
deterministische `__delay_cycles`) ausschließlich das Senden, während die
gesamte Animations- und Alarmlogik im gut wartbaren Python-Daemon liegt. Die
Firmware bleibt dadurch minimal und muss bei neuen Effekten nie geändert werden.

### Shared-RAM-Protokoll Linux ↔ PRU
Kommunikation läuft über den PRU-Shared-RAM (Linux-Sicht `0x4A310000`):
Offset 0 ist ein Kommando-/Quittungsbyte, ab Offset 0x40 liegen 12 × 3 Bytes
Farbdaten. Ein einfacher Handshake (Linux setzt `CMD_SEND`, die PRU antwortet
mit `CMD_IDLE`) genügt, weil pro Frame nur ein Erzeuger und ein Verbraucher
existieren.

### Interrupt statt busy-poll beim HC-SR04
Die Echo-Laufzeit wird über einen GPIO-IRQ auf beide Flanken gemessen. Der
IRQ-Handler stempelt die Zeit und übergibt das Ergebnis via `struct completion`
an den lesenden Thread. Das hält die CPU frei, während der Sensor bis zu 30 ms
auf sein Echo wartet.

### Boot-Reihenfolge
Der Kernel-Treiber muss vor dem Ring-Daemon binden, weil erst das Binden den
Pinmux des PRU-Ausgangs setzt (`pinctrl_bind_pins()` läuft vor `probe()`).
Die systemd-Units bilden diese Abhängigkeit über `Wants=`/`After=` ab; die
PRU-Firmware wird per `ExecStartPre` geladen, sobald das remoteproc-Interface
verfügbar ist.
