#!/bin/bash
# Stellt sicher, dass die v2-WS2812-Firmware auf PRU0 (remoteproc1) laeuft.
# Wird als ExecStartPre des Ring-Daemons aufgerufen (laeuft als root).
#
# WICHTIG (Boot-Reihenfolge): Beim Kaltstart wird der PRU-remoteproc-Treiber
# ERST SPAET geladen. Frueher lief dieses Skript, bevor
# /sys/class/remoteproc/remoteproc1 existierte -> las leere Werte, setzte die
# Firmware nie -> PRU blieb offline -> Ring dunkel. Deshalb WARTEN wir jetzt,
# bis das Geraet da ist, und laden dann die Firmware.
RP=/sys/class/remoteproc/remoteproc1
FW=siesg-pru1-ws2812.out

# 1. Warten, bis das remoteproc-Geraet existiert (max ~30 s)
for i in $(seq 1 30); do
    [ -e "$RP/state" ] && break
    sleep 1
done
if [ ! -e "$RP/state" ]; then
    echo "ensure_pru: remoteproc1 nach 30s nicht verfuegbar" >&2
    exit 1
fi

# 2. Laeuft es schon, aber mit FALSCHER Firmware? -> stoppen
cur_state=$(cat "$RP/state" 2>/dev/null)
cur_fw=$(cat "$RP/firmware" 2>/dev/null)
if [ "$cur_state" = "running" ] && [ "$cur_fw" != "$FW" ]; then
    echo stop > "$RP/state"
    sleep 1
fi

# 3. Unsere Firmware setzen und starten, falls nicht schon laufend
if [ "$(cat $RP/state)" != "running" ]; then
    echo "$FW" > "$RP/firmware"
    echo start > "$RP/state"
    sleep 1
fi

echo "PRU0-Zustand: $(cat $RP/state), firmware: $(cat $RP/firmware)"
