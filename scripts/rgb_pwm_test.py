#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rgb_pwm_test.py — Zeigt beliebige Farben (orange, rosa, ...) auf der RGB-LED
per SOFTWARE-PWM.

Warum: gpioset kann nur an/aus -> nur 8 Mischfarben. Fuer Zwischentoene muss
jeder Kanal unterschiedlich hell sein = PWM. Hier per Software: die 3 GPIOs
werden sehr schnell mit unterschiedlichem Tastverhaeltnis (duty) geschaltet,
das Auge sieht eine gemischte Helligkeit.

Pins (P8, gpiochip1): Rot=P8_46=Linie 7, Gruen=P8_45=Linie 6, Blau=P8_44=Linie 9.
Aktiv-HIGH. Braucht root. Aufruf: sudo python3 rgb_pwm_test.py
"""
import time
import gpiod

CHIP = "gpiochip1"
R_LINE, G_LINE, B_LINE = 7, 6, 9   # Rot, Gruen, Blau
PWM_FREQ = 180                     # Hz (flimmerfrei fuers Auge)

# Farbpalette (Name, R, G, B) 0..255
PALETTE = [
    ("Rot",         255,   0,   0),
    ("Orange",      255,  70,   0),
    ("Gelb",        255, 180,   0),
    ("Gruen",         0, 255,   0),
    ("Tuerkis",       0, 200, 140),
    ("Cyan",          0, 255, 255),
    ("Blau",          0,   0, 255),
    ("Violett",     140,   0, 255),
    ("Magenta",     255,   0, 255),
    ("Rosa",        255,  60, 120),
    ("Warmweiss",   255, 140,  60),
    ("Weiss",       255, 255, 255),
]
SECONDS_PER_COLOR = 4


def main():
    chip = gpiod.Chip(CHIP)
    lines = chip.get_lines([R_LINE, G_LINE, B_LINE])
    lines.request(consumer="rgb-pwm", type=gpiod.LINE_REQ_DIR_OUT,
                  default_vals=[0, 0, 0])
    period = 1.0 / PWM_FREQ
    try:
        for name, r, g, b in PALETTE:
            print(f">>> {name}  (R={r} G={g} B={b})", flush=True)
            dr, dg, db = r / 255.0, g / 255.0, b / 255.0
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < SECONDS_PER_COLOR:
                phase = ((time.perf_counter() - t0) % period) / period
                lines.set_values([
                    1 if phase < dr else 0,
                    1 if phase < dg else 0,
                    1 if phase < db else 0,
                ])
        lines.set_values([0, 0, 0])
    finally:
        lines.release()
    print(">>> fertig, LED aus", flush=True)


if __name__ == "__main__":
    main()
