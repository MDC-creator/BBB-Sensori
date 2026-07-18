#!/bin/bash
# Latenzmessung mit cyclictest auf ruhig gestelltem System.
#
# Die dauerhafte Ring-Animation haelt auf dem Single-Core-AM335x eine Grundlast,
# die jede Leerlaufmessung verfaelscht. Deshalb werden die Applikationsdienste
# fuer die Dauer der Messung gestoppt und per EXIT-Trap zuverlaessig wieder
# gestartet -- auch bei Abbruch.
#
# Aufruf:  sudo ./cyclictest_bench.sh
set -eu

SVCS="siesg-ring siesg-ring-mqtt siesg-rgb-mqtt siesg-sensor-rs siesg-opcua"
LOOPS=100000            # a 200 us  -> ~20 s pro Lauf
CYC="cyclictest -l${LOOPS} -m -Sp90 -i200 -h400 -q"

restore() { systemctl start $SVCS 2>/dev/null || true; }
trap restore EXIT

echo "Kernel: $(uname -r)   Governor: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)"
systemctl stop $SVCS
sleep 4

echo "== Leerlauf =="
$CYC | grep -E "^# (Min|Avg|Max)"

echo "== unter CPU-Last (stress-ng --cpu 4) =="
stress-ng --cpu 4 --timeout 30s >/dev/null 2>&1 &
sleep 3
$CYC | grep -E "^# (Min|Avg|Max)"
wait
