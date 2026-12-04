# Sensori Sensor Gateway (BeagleBone Black)

Ein durchgängiges Embedded-Linux-System auf einem BeagleBone Black (AM335x):
von der Bootloader-Konfiguration über einen eigenen Kernel-Treiber und
PRU-Echtzeit-Firmware bis zu Userspace-Diensten und einer MQTT-Cloud-Anbindung.

Jede Schicht – Bootloader, Device Tree, Kernel-Treiber, PRU-Firmware,
Userspace-Dienste und Cloud-Anbindung – ist Teil dieses Repositorys und einzeln
dokumentiert.

**In Entwicklung:** ein eigener Sensorknoten für dieses Gateway, mit eigener Platine
und eigenem Gehäuse – [MDC](#mdc--eigener-sensorknoten-in-entwicklung).

<p>
  <img src="docs/img/mdc/mdc_hauptplatine_3d.png" width="54%" alt="MDC Hauptplatine, 3D-Ansicht (KiCad)">
  <img src="docs/img/mdc/mdc_gehaeuse_offen.png" width="40%" alt="MDC Gehäuse geöffnet, mit beiden Platinen (CAD)">
</p>

---

## Architektur

![Systemarchitektur des Sensori Sensor Gateway – fünf Schichten von der Hardware bis zur Cloud, mit getrennten Datenflüssen für Telemetrie (nach oben) und Steuerung (nach unten)](docs/img/architecture.svg)

Das System hat zwei gegenläufige Datenflüsse: **Telemetrie** von den Sensoren über
Kernel und Userspace-Dienste bis in die Cloud, **Steuerung** von der Weboberfläche
zurück bis auf die PRU.

Ausführlich: [`docs/architektur.md`](docs/architektur.md) ·
Verkabelung/Pinbelegung: [`docs/hardware.md`](docs/hardware.md)

---

## Live-Demo

Links die BeagleBone-Schaltung, rechts die Vercel-Weboberfläche. Ein Klick in der
Cloud steuert den LED-Ring auf dem Board in Echtzeit; die gemessenen Sensorwerte
laufen umgekehrt live in die Weboberfläche zurück.

[![Demo-Video des Sensor-Gateways](https://img.youtube.com/vi/Ll6o5Ekn3Fo/maxresdefault.jpg)](https://youtu.be/Ll6o5Ekn3Fo)

*Zum Abspielen auf das Vorschaubild klicken oder [Video direkt auf YouTube ansehen](https://youtu.be/Ll6o5Ekn3Fo).*

---

## Datenfluss

Beide Pfade laufen über denselben MQTT-Broker, aber über getrennte Topics und
Rechte.

### 1. Telemetrie: Sensor → Cloud (nach oben)

1. **HC-SR04** — der Kernel-Treiber `siesg_driver.ko` löst einen 10-µs-Trigger aus
   und misst die Echo-Laufzeit per **GPIO-Interrupt** (nicht per Busy-Poll). Das
   Ergebnis in mm liegt in `sysfs`.
2. **AHT20** — der Rust-Sensordienst liest den I²C-Sensor (Bus 2, `0x38`) und
   rechnet Temperatur und Feuchte aus den Rohwerten um.
3. Der Dienst bündelt beide Werte zu JSON und **publiziert alle 2 s** retained auf
   `sensori/sensors`.
4. Die Weboberfläche und der OPC-UA-Server sind auf dieses Topic **abonniert** und
   erhalten jeden neuen Wert sofort per Push — kein Polling.

### 2. Steuerung: Web → Board (nach unten)

1. Die Weboberfläche publiziert ein Kommando auf `sensori/ring/set`
   (Muster, Farben, Dauer) bzw. einen Alarm auf `sensori/ring/schedule`.
2. `ring_mqtt` validiert die Nachricht und schreibt sie **atomar** in eine
   Zustandsdatei.
3. `ring_daemon` berechnet die Animation und legt 12 × G-R-B in den
   **PRU-Shared-RAM**, dann setzt es ein Kommando-Byte.
4. Die **PRU0-Firmware** sendet die Farben mit zyklusgenauem WS2812-Timing an den
   Ring und quittiert über dasselbe Byte.

### So empfängt der OPC-UA-Server seine Daten (IT/OT-Brücke)

Der OPC-UA-Server erzeugt selbst keine Messwerte — er ist ein **Spiegel** für die
Automatisierungswelt (SCADA/Leitsysteme sprechen OPC-UA, nicht MQTT):

```
sensori/sensors (MQTT)  ──►  on_message()  ──►  json.loads()  ──►  Node-Baum
                                                                    Temperature
   Leitsystem / UaExpert  ◄── opc.tcp://…:4840/siesg/  ◄── browse/read   Humidity
                                                                    Distance
```

Er abonniert dasselbe `sensori/sensors`-Topic, parst das JSON im `on_message`-
Callback und schreibt die Werte in vier OPC-UA-Variablen (`Temperature`,
`Humidity`, `Distance`, `Status`). Jeder OPC-UA-Client kann den Baum unter
`opc.tcp://<board>:4840/siesg/` browsen und die Werte lesen. Dieselben Messwerte
stehen so über MQTT und über OPC-UA bereit.

### So aktualisiert sich das Board selbst (OTA, mit Rollback)

Ein systemd-Timer startet den Rust-OTA-Updater täglich:

```
GitLab Release-API  ──►  neue Version?  ──ja──►  Binary + .sha256 laden
                                                        │
                                    SHA-256 prüfen  ◄───┘
                                          │ ok
                        altes Binary → .bak, neues atomar an seinen Platz
                                          │
                               Dienst neu starten  ──►  Health-Check
                                          │                    │
                                     gesund? ──nein──►  .bak zurückrollen + neu starten
                                          │ ja
                                        fertig
```

Der Updater fragt die **GitLab-Release-API** ab, lädt bei neuer Version das Binary
samt `.sha256`, **verifiziert die Prüfsumme**, tauscht atomar per `rename`, startet
den Dienst neu und prüft die Gesundheit. Schlägt der Health-Check fehl, wird die
gesicherte Version **automatisch zurückgerollt**, sodass das Gerät nach einem
fehlgeschlagenen Update wieder mit der vorherigen Version läuft.

---

## Entwurfsentscheidungen

Die Tabelle hält die wichtigsten technischen Entscheidungen fest: Ausgangslage,
Umsetzung und das gemessene Ergebnis. Die Messwerte stammen von diesem Board
(Details in den jeweiligen Unter-READMEs). Die letzte Spalte nennt jeweils den
Stand: produktiv aktiv, gemessene Referenz oder lokal demonstriert.

| Entscheidung | Vorher | Nachher | Ergebnis |
|---|---|---|---|
| **HC-SR04: IRQ + `completion` statt Busy-Poll** | CPU blockiert bis zu ~30 ms pro Messung im Warten aufs Echo | GPIO-IRQ stempelt die Flanke, `completion` weckt den Leser | CPU bleibt während der Echo-Wartezeit frei — messbar: normale Messung ~2,7 ms, Timeout sichtbar bei ~31 ms (`tracing/`) |
| **WS2812 auf der PRU statt CPU-Bit-Banging** | Linux-Scheduler zerstört das ns-genaue Bit-Timing → Flackern | PRU (200 MHz, `__delay_cycles`) sendet zyklusgenau, Linux rechnet nur die Animation | Deterministisches Timing **und** freie CPU; Firmware bleibt minimal und muss für neue Effekte nie geändert werden |
| **PREEMPT_RT gemessen (Referenz)** | Standard-Kernel unter Last: worst-case **55,6 ms** | RT-Kernel auf demselben Board: **108 µs** | ~**500× kleinerer** worst-case unter Last. RT-Kernel wurde gebaut und gemessen; der **Produktivkernel bleibt bewusst 6.18 PREEMPT** (Stabilität, siehe `realtime/`) |
| **Sensordienst in Rust statt Python** | Python + Interpreter + glibc-Abhängigkeiten auf dem Ziel | Ein statisches musl-Binary, typsicheres JSON (`serde`), TLS (`rumqttc`) | Läuft ohne Runtime/glibc, kleinerer Fußabdruck, Fehlerklassen schon zur Compile-Zeit ausgeschlossen (`daemon-rs/`) |
| **OTA mit Rollback statt manuellem Update** | Update = SSH aufs Board, Binary von Hand tauschen, hoffen | Timer prüft GitLab-Release, SHA-256, atomarer Tausch, Health-Check | Sichere Feld-Updates: ein kaputtes Binary rollt **automatisch** zurück, das Gerät bleibt erreichbar (`ota-rs/`) |
| **`ondemand`-Governor statt Dauer-1 GHz** | CPU permanent auf 1 GHz, auch im Leerlauf | Takt folgt der Last (300–1000 MHz) | Gleiche Rechenzeit unter Last (12,68 s vs. 12,61 s), aber Sparpotenzial im Leerlauf — `powersave` zeigt die Spanne (46,36 s) (`power/`) |
| **Verified Boot (GP-Silizium)** | Board bootet jedes Image – auch ein manipuliertes | FIT-Signierung (RSA-2048) + Manipulationsnachweis **lokal demonstriert** | Chain-of-Trust ab U-Boot aufgebaut; On-Board-Erzwingung (`CONFIG_FIT_SIGNATURE`) ist als Prozedur dokumentiert, auf diesem GP-Board aber bewusst nicht scharfgeschaltet – GP kann kein ROM-verankertes Secure Boot (`secureboot/`) |

---

## Qualitätssicherung

Über die reine Funktion hinaus ist das Projekt auf drei Eigenschaften ausgelegt,
die in eingebetteten Systemen über Feldtauglichkeit entscheiden:
**Testbarkeit**, **Sicherheit im Fehlerfall** und **Nachvollziehbarkeit**.

**Testbare Kernlogik.** Sicherheitsrelevante Entscheidungen sind als reine
Funktionen von der Hardware getrennt, damit sie ohne Board prüfbar sind – die
Hardware-Wrapper (Netzwerk, Dateisystem, `systemctl`, I²C) bleiben dünn:

- `ota-rs`: `verify(expected_hash, bytes)` (SHA-256-Integrität, lehnt auch das
  leere Binary ab) und `should_rollback(health)` (Rollback-Entscheidung, vom
  `systemctl`-Aufruf getrennt).
- `daemon-rs`: `aht20_convert` (Sensor-Umrechnung) und `watchdog_expired`
  (Timeout-Entscheidung, uhrsprung-robust).

Geprüft mit dem Bordmittel `#[test]` (`cargo test`) – u. a. korrekte und falsche
Prüfsumme, leere Nutzlast, Rollback bei totem Dienst, Watchdog-Grenzfälle.

**Sicherheit im Fehlerfall (Watchdog).** Der Sensordienst überwacht die
MQTT-Verbindung über den Eventloop: jedes Ereignis – auch der Keep-Alive-Ping –
ist ein Lebenszeichen. Bleibt es länger als `WATCHDOG_TIMEOUT` (90 s, drei
Keep-Alive-Intervalle) aus, wird mit Zeitstempel und Grund protokolliert und in
einen definierten sicheren Zustand zurückgesetzt: ein kontrollierter
Prozess-Neustart durch systemd (`Restart=on-failure`), der TLS-Verbindung und
Client-Zustand frisch aufbaut. Das schützt gegen: eine stumm hängende
TCP-/TLS-Verbindung (Broker weg, NAT-Timeout, WLAN-/Ethernet-Ausfall), gegen
einen im Reconnect festsitzenden Client und dagegen, dass die Cloud-Seite
stumme, veraltete Werte für aktuell hält (ergänzt das Last-Will, das die
Broker-Seite auf `offline` setzt).

**Statische Analyse (cppcheck) als CI-Gate.** Die C-Anteile (Kernel-Treiber,
PRU-Firmware) werden in der CI mit `cppcheck --enable=all --error-exitcode=1`
geprüft; **jede** nicht unterdrückte Meldung lässt den Build fehlschlagen. Die
Ausnahmeliste [`.cppcheck-suppressions`](.cppcheck-suppressions) deckt nur
begründete Fehlalarme für freistehenden Code ab – fehlende Kernel-/PRU-Header
(cppcheck braucht sie laut eigener Ausgabe nicht) und sysfs-/Modul-Callbacks,
die über Structs aufgerufen werden und dadurch ungenutzt wirken. So bleibt das
Gate scharf: eine echte neue Warnung (z. B. Pufferüberlauf, Null-Zugriff) färbt
den Build rot. Diese Prüfung ist in dieser Iteration neu hinzugekommen.

**Continuous Integration.** [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
läuft bei jedem Push und Pull Request:

- **rust** – `cargo fmt --check`, `clippy -D warnings`, `cargo test`,
  `build --release` für beide Crates (`daemon-rs`, `ota-rs`).
- **cppcheck** – die statische Analyse der C-Anteile.

Ein Fehlschlag färbt den Workflow rot; mit aktivierter Branch-Protection
(*require status checks*) blockiert das den Merge. Die bestehende GitLab-CI
prüft dieselbe Rust-Kette weiterhin.

**Nachvollziehbarkeit.** [`TRACEABILITY.md`](TRACEABILITY.md) verknüpft jede
zentrale Anforderung mit Umsetzung, zugehörigem Test und Stand – von der
OTA-Integritätsprüfung über den Watchdog bis zum Verified Boot.

---

## Komponenten nach Schicht

| Schicht | Technik | Datei(en) |
|---|---|---|
| **Bootloader** | U-Boot Overlay-Laden (`uboot_overlay_addrN`, Video/Audio abgeschaltet) | `bootloader/uEnv.txt` |
| **Device Tree** | Eigene Overlays, Pinmux im 3-Tupel-Format `<offset conf mux>`, benannte GPIOs | `devicetree/*.dts` |
| **Kernel-Treiber** | Platform-Driver, `of_match`, sysfs-Attribute, **IRQ + `completion`**, `gpiod`, `atomic_t`, `div_s64` (ARMv7) | `kernel/siesg_driver/` |
| **PRU (Bare-Metal)** | Zyklusgenaues WS2812-Bit-Timing, entrollte Sende-Makros, **Shared-RAM-Protokoll Linux↔PRU** | `pru/ws2812/` |
| **Userspace** | Python-Dienste, Animations-Engine, Alarm-Scheduler, `/dev/mem`-mmap | `daemon/` |
| **Rust** | Sensor-Dienst in Rust: direkter I²C-Zugriff (`i2cdev`), MQTT über TLS (`rumqttc`), typsicheres JSON (`serde`); statischer musl-Build | `daemon-rs/` |
| **OTA-Update** | Selbst-Update aus GitLab-Releases: SHA256-Prüfung, atomarer Tausch, Gesundheitscheck, **automatischer Rollback**, systemd-Timer | `ota-rs/` |
| **OPC-UA (IT/OT)** | OPC-UA-Server als Gateway: spiegelt `sensori/sensors` in einen OPC-UA-Node-Baum (Temperatur/Feuchte/Distanz), browse- und lesbar | `opcua/` |
| **Kernel-Tracing** | Laufzeit des HC-SR04-Treibers im laufenden Kernel messen: eBPF/BCC (kprobe) + ftrace/`function_graph` | `tracing/` |
| **Power-Management** | Dynamisches CPU-Takt-Scaling: cpufreq-Governors laden, `ondemand` per systemd aktivieren, Scaling über Governor-Vergleich belegen | `power/` |
| **Echtzeit (PREEMPT_RT)** | Selbst gebauter RT-Kernel, Modul cross gegen den RT-Baum gebaut (`vermagic`), Latenz per `cyclictest` gemessen (Max 55,6 ms → 108 µs unter Last) | `realtime/` |
| **Verified Boot** | Signiertes FIT-Image (`mkimage`, RSA-2048), Public Key in U-Boot-DTB, Manipulationsnachweis; GP-Silizium via `DEVICE_TYPE`-Register bestimmt | `secureboot/` |
| **Systemintegration** | systemd-Units, Boot-Reihenfolge/Abhängigkeiten, Auto-Start | `daemon/systemd/` |
| **Bus / IO** | I²C (AHT20), GPIO, Ultraschall-Laufzeitmessung | Treiber + Dienste |
| **Konnektivität** | MQTT über TLS, retained Topics, getrennte Lese-/Schreibrechte | `daemon/*_mqtt.py` |

---

## Repository-Aufbau

```
bootloader/     U-Boot-Konfiguration (uEnv.txt)
devicetree/     Device-Tree-Overlays (Pinmux, GPIO, PRU)
kernel/         Kernel-Modul (HC-SR04-Treiber) + Makefile
pru/            PRU-Firmware (WS2812-Ring) + Makefile
daemon/         Userspace-Dienste (Ring, Sensoren, RGB-LED) + systemd-Units
daemon-rs/      Sensor-Dienst in Rust (produktiv; ersetzt daemon/sensor_mqtt.py)
ota-rs/         OTA-Updater in Rust (GitLab-Releases, SHA256, Rollback) + Timer
opcua/          OPC-UA-Server (IT/OT-Bruecke, MQTT -> OPC-UA) + systemd-Unit
tracing/        Kernel-Latenz-Tracing des HC-SR04-Treibers (eBPF/BCC + ftrace)
power/          Dynamisches CPU-Takt-Scaling (cpufreq/ondemand) + Governor-Benchmark
realtime/       PREEMPT_RT-Kernel + Latenzmessung (cyclictest) + Modul-Cross-Build
secureboot/     Verified Boot: signiertes FIT-Image (U-Boot FIT_SIGNATURE)
scripts/        Hilfsskripte (Software-PWM-Test)
docs/           Architektur- und Hardware-Doku
.github/        CI-Workflow (GitHub Actions: Rust-Tests + cppcheck-Gate)
TRACEABILITY.md Anforderung -> Umsetzung -> Test -> Stand
```

---

## Bauen

**Kernel-Modul** (auf dem Board oder mit passenden Kernel-Headers):
```sh
cd kernel/siesg_driver
make                       # erzeugt siesg_driver.ko
```

**PRU-Firmware** (TI PRU C-Compiler `clpru`, PRU Software Support Package):
```sh
cd pru/ws2812
PRU_CGT=/usr/share/ti/cgt-pru make      # erzeugt die .out-Firmware
```

**Device-Tree-Overlay**:
```sh
dtc -@ -I dts -O dtb -o BB-SIESG-00A0.dtbo devicetree/siesg-sensors-00A0.dts
```

**Rust-Dienste** (statischer Cross-Compile für den BeagleBone; läuft ohne
glibc-Abhängigkeit). Erfordert `gcc-arm-linux-gnueabihf` und das musl-Target:
```sh
rustup target add armv7-unknown-linux-musleabihf
cd daemon-rs   # bzw. ota-rs
cargo build --release --target armv7-unknown-linux-musleabihf
```

---

## Laufzeit (systemd-Dienste)

| Dienst | Aufgabe |
|---|---|
| `siesg-ring` | Animations-Daemon + Alarm-Scheduler; treibt den WS2812-Ring über Shared RAM |
| `siesg-ring-mqtt` | Cloud-Brücke: abonniert Ring-Kommandos/Alarme, meldet Alarmliste zurück |
| `siesg-sensor-rs` | Liest AHT20 (Temp/Feuchte) und HC-SR04 (Distanz), publiziert alle 2 s (Rust) |
| `siesg-rgb-mqtt` | Steuert die RGB-Statusanzeige (Temperatur bzw. Fernkommando) |
| `siesg-ota.timer` | Täglicher OTA-Check: aktualisiert `siesg-sensor-rs` aus GitLab-Releases |
| `siesg-opcua` | OPC-UA-Server auf Port 4840: stellt die Sensorwerte als Node-Baum bereit |
| `siesg-cpufreq` | Setzt beim Boot den cpufreq-Governor (auf dem RT-Kernel `performance` für Determinismus, siehe `realtime/`; `power/` zeigt das dynamische `ondemand`-Scaling) |

**MQTT-Topics** — Board → Web: `sensori/sensors`, `sensori/schedule/state`,
`sensori/led/state` (retained). Web → Board: `sensori/ring/set`,
`sensori/ring/schedule`, `sensori/led/set`.

Zugangsdaten liegen ausschließlich auf dem Board unter `/etc/siesg/mqtt.conf`
und sind **nicht** Teil dieses Repositorys.

---

## Hardware

BeagleBone Black · Debian 12 (Bookworm) · Kernel 6.18.32-bone35 (armv7l, PREEMPT) ·
AM335x (Cortex-A8 + 2× PRU).

Sensoren/Aktoren: HC-SR04 (Ultraschall-Distanz), AHT20 (I²C, Temperatur/Feuchte),
WS2812-LED-Ring (12 LEDs), RGB-Status-LED.

---

## Ausblick

Geplante nächste Schritte, noch nicht umgesetzt:

- **Yocto-Image statt Debian** — ein reproduzierbares, schlankes Custom-Linux für
  das Gateway (eigene Distribution, definierter Paketstand, kleineres Root-FS).
- **24-V-LED-Strip (10 m) zusätzlich zum 12-LED-Ring** — längere WS2812-Kette mit
  eigener Stromversorgung und Pegelwandlung; die PRU-Firmware und das
  Shared-RAM-Protokoll skalieren auf mehr LEDs.
- **Erweiterte API für die LED-Steuerung** — mehr Muster, Parameter und Endpunkte
  für die Ansteuerung über die Weboberfläche.
- **MDC als zusätzlicher Sensorknoten** — eigene Hardware, siehe unten.

### MDC – eigener Sensorknoten (in Entwicklung)

MDC ist ein kleines Gerät für den oberen Bildschirmrand: Es misst per
Time-of-Flight-Sensor den Abstand zum Bildschirm und erinnert über eine LED-Leiste,
wenn man zu nah sitzt – ohne Kamera und ohne personenbezogene Daten. Geplant ist die
Anbindung an dieses Gateway: MDC publiziert seine Messwerte per MQTT, das
BeagleBone verteilt sie wie die übrigen Sensorwerte an Weboberfläche und OPC-UA.

```
MDC (ESP32-C3, FreeRTOS)  ──MQTT──►  sensori/mdc/<id>  ──►  Gateway (BBB)  ──►  Web · OPC-UA
```

| | |
|---|---|
| MCU | ESP32-C3 (ESP-IDF / FreeRTOS), USB-C für Versorgung und Flashen |
| Sensorik | VL53L1X (Time-of-Flight), LIS2DE12 (Neigung des Displays) |
| Anzeige | 8 × WS2812B hinter Diffusoren, RGB-Status-LED |
| Hardware | 2 eigene Platinen (KiCad, 2 Lagen, für JLCPCB-Bestückung), 3D-gedrucktes Gehäuse mit Klemmhalterung für Monitore und Laptops |
| Stand | Platinen und Gehäuse entworfen und geprüft (ERC/DRC ohne Fehler), **noch nicht gefertigt** |

<p>
  <img src="docs/img/mdc/mdc_gehaeuse_front.png" width="94%" alt="MDC Gehäuse von vorn: LED-Fenster, ToF-Öffnung, Taster und Status-LED im Deckel (CAD)">
</p>

<p>
  <img src="docs/img/mdc/mdc_deckel_stuetzen.png" width="94%" alt="MDC Deckel: Schraubpfosten der Hauptplatine, Stützsäulen unter Taster, Stecker und Modul, Deckelschrauben und Stützen der Frontplatine (CAD)">
</p>

Die Hauptplatine sitzt auf zwei verschraubten Pfosten; drei Stützsäulen tragen sie dort, wo
Kraft auf sie wirkt (Taster im Deckel, von oben gesteckter Stecker, Modul). Der Deckel ist an
drei Punkten verschraubt.

Schaltplan der Hauptplatine: [`docs/img/mdc/mdc_schaltplan_hauptplatine.svg`](docs/img/mdc/mdc_schaltplan_hauptplatine.svg)

*CAD-Renderings, kein Foto. KiCad- und CAD-Dateien auf Anfrage.
Die MDC-Bilder sind von der MIT-Lizenz ausgenommen (alle Rechte vorbehalten).*

---

## Lizenz

MIT — siehe [`LICENSE`](LICENSE).
