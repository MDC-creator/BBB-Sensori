# Hardware & Verkabelung

Board: **BeagleBone Black**, Debian 12 (Bookworm), Kernel 6.12.77-bone51,
SoC AM335x (ARM Cortex-A8 + 2× PRU).

> Header-Pin ↔ gpiochip/Linie wird auf diesem Board über das `gpioinfo`-Label
> ermittelt, nicht über die nominellen GPIO-Nummern der Datenblatt-Tabellen –
> die stimmen hier wegen abgeschaltetem Video (HDMI) nicht mit der Linux-
> Enumeration überein.

## HC-SR04 (Ultraschall-Distanz)

| Signal | Header | GPIO | Richtung |
|---|---|---|---|
| TRIG | P8_16 | gpiochip0, Linie 14 | Ausgang |
| ECHO | P8_15 | gpiochip0, Linie 15 | Eingang (IRQ) |
| VCC | 5 V | – | – |
| GND | GND | – | – |

Der Treiber fordert die Pins über die benannten `hcsr04-trig-gpios` /
`hcsr04-echo-gpios` aus dem Device-Tree-Overlay an.

## WS2812-LED-Ring (12 LEDs)

| Signal | Header | Bemerkung |
|---|---|---|
| DIN | P9_27 | PRU0 `r30` Bit 5 (Pinmux mode5) |
| VCC | P9_03 (3,3 V) | bei 5-V-Versorgung ist ein Pegelwandler (74AHCT125) nötig |
| GND | P9_01 | – |

Der Ausgang liegt bewusst auf einem PRU0-Pin: die PRU1-`r30`-Ausgänge des
Boards liegen auf HDMI/eMMC-Pins, die U-Boot beim Boot fest belegt.

## AHT20 (I²C, Temperatur & Feuchte)

| Signal | Header | Bemerkung |
|---|---|---|
| SDA | P9_20 | I²C-Bus 2 |
| SCL | P9_19 | I²C-Bus 2 |
| VCC | P9_03 (3,3 V) | – |
| GND | P9_01 | – |

Adresse `0x38` auf Bus 2 (`i2cdetect -y -r 2`).

## RGB-Status-LED (einfache 3-Pin-LED, aktiv-HIGH)

| Farbe | Header | GPIO |
|---|---|---|
| Rot | P8_46 | gpiochip1, Linie 7 |
| Grün | P8_45 | gpiochip1, Linie 6 |
| Blau | P8_44 | gpiochip1, Linie 9 |

Diese lcd_data-Pins sind zwar mit dem Onboard-HDMI-Encoder verdrahtet, auf
diesem Board ist die Video-Ausgabe aber im Bootloader abgeschaltet
(`disable_uboot_overlay_video=1`), sodass sie frei als GPIO nutzbar sind.
