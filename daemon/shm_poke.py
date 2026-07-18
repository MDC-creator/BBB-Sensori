#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
shm_poke.py — Minimaltest: schreibt EIN Frame in den PRU-Shared-RAM.

Beweist, dass die v2-Firmware ("dummer Anzeiger") wirklich Frames von Linux
annimmt. Schreibt alle 12 LEDs in einer Farbe (Default: rot) und setzt CMD_SEND.

Achtung: braucht root (mmap auf /dev/mem). Aufruf:
    sudo python3 shm_poke.py [r] [g] [b]
"""
import mmap
import os
import sys
import time

PRU0_SHARED_BASE = 0x4A310000  # PRU-Shared-RAM, wie Linux ihn sieht
WS2812_OFFSET = 0x40           # WS2812-Bereich im PRU-Shared-RAM
NUM_LEDS = 12
PAGESIZE = 4096

CMD_IDLE = 0x00
CMD_SEND = 0x01

# Farbe aus argv (RGB), Default rot
r = int(sys.argv[1]) if len(sys.argv) > 1 else 128
g = int(sys.argv[2]) if len(sys.argv) > 2 else 0
b = int(sys.argv[3]) if len(sys.argv) > 3 else 0

fd = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
mem = mmap.mmap(fd, PAGESIZE, offset=PRU0_SHARED_BASE)

# 12 LEDs in G-R-B (WS2812-Reihenfolge) schreiben
for i in range(NUM_LEDS):
    base = WS2812_OFFSET + 1 + i * 3
    mem[base + 0] = g & 0xFF
    mem[base + 1] = r & 0xFF
    mem[base + 2] = b & 0xFF

# CMD_SEND setzen -> PRU sendet das Frame
mem[WS2812_OFFSET] = CMD_SEND

# Auf Quittung warten (PRU setzt CMD zurueck auf IDLE)
ack = None
for _ in range(200):
    if mem[WS2812_OFFSET] == CMD_IDLE:
        ack = True
        break
    time.sleep(0.001)

print(f"Frame gesendet: RGB=({r},{g},{b})  Quittung={'OK' if ack else 'AUSGEBLIEBEN'}")
mem.close()
os.close(fd)
