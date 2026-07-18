#!/bin/bash
# Latenz-Charakterisierung des laufenden Kernels mit cyclictest.
#
# Misst die Aufweck-Latenz in drei Szenarien (produktiv / quiesced / CPU-Last),
# je 100 000 Samples inklusive vollem Histogramm. Alle Laeufe sind zeitbegrenzt,
# und ein trap-Handler stellt Governor und Applikationsdienste garantiert wieder
# her — auch bei Abbruch. Als root ausfuehren.
set -u

OUT=${1:-/tmp/rt_results}
mkdir -p "$OUT"

SERVICES="siesg-ring siesg-ring-mqtt siesg-sensor-rs siesg-rgb-mqtt siesg-opcua"
GOV=/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
ORIG_GOV=$(cat "$GOV" 2>/dev/null)

cleanup() {
  pkill -9 -f stress-ng 2>/dev/null
  [ -n "${ORIG_GOV:-}" ] && echo "$ORIG_GOV" > "$GOV" 2>/dev/null
  for s in $SERVICES; do systemctl start "$s" 2>/dev/null; done
}
trap cleanup EXIT INT TERM

# Fester Takt fuer reproduzierbare Latenz (siehe Zielkonflikt in der README).
echo performance > "$GOV" 2>/dev/null

# 100k Schleifen a 200 us, Prioritaet 90 (FIFO), mlockall, Histogramm bis 400 us.
CYC="cyclictest -l100000 -m -Sp90 -i200 -h400 -q"

run() { echo "== $1 =="; $CYC > "$OUT/$2" 2>&1; grep -E '^# (Min|Avg|Max)' "$OUT/$2"; }

run "produktiv (alle Dienste laufen)" run_prod.txt

for s in $SERVICES; do systemctl stop "$s" 2>/dev/null; done
sleep 2
run "Leerlauf (quiesced)" run_idle.txt

stress-ng --cpu 4 --timeout 25s >/dev/null 2>&1 &
run "unter CPU-Last (4x stress-ng)" run_load.txt
wait

echo "Histogramme in $OUT/ (run_*.txt). Cleanup via trap."
