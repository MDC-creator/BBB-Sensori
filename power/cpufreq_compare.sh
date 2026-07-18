#!/bin/bash
# cpufreq_compare.sh   (als root ausfuehren - schaltet den Governor um)
#
# Sauberer Scaling-Beweis: statt die Ist-Frequenz im Leerlauf zu beobachten
# (die durch die Dauer-Grundlast des Boards verwischt), wird ein FESTER
# Rechen-Workload unter jedem Governor gestoppt. Ergebnis zeigt direkt, dass
# die Frequenz die Rechenzeit bestimmt und dass powersave/performance den Takt
# wirklich festnageln.
set -u

CPUFREQ=/sys/devices/system/cpu/cpu0/cpufreq
SETTER=/usr/local/bin/siesg-set-governor.sh

# Fester CPU-Workload: 20 Mio. Integer-Additionen (rein rechengebunden).
workload() { awk 'BEGIN{s=0; for(i=0;i<20000000;i++) s+=i; print s}' >/dev/null; }

echo "=== Governor-Vergleich (fester Workload: 20M Additionen) ==="
printf "%-13s %-9s %s\n" "Governor" "Freq(MHz)" "Laufzeit"
for gov in performance ondemand powersave; do
    "$SETTER" "$gov" >/dev/null 2>&1
    sleep 1
    start=$(date +%s.%N)
    workload &
    WPID=$!
    # Frequenz WAEHREND der Rechnung samplen (Snapshot ~0,3 s nach Start)
    sleep 0.3
    f=$(awk '{printf "%d", $1/1000}' "$CPUFREQ/scaling_cur_freq")
    wait "$WPID"
    end=$(date +%s.%N)
    dur=$(awk -v a="$start" -v b="$end" 'BEGIN{printf "%.2f s", b-a}')
    printf "%-13s %-9s %s\n" "$gov" "$f" "$dur"
done

# Am Ende wieder auf ondemand (produktiver Default).
"$SETTER" ondemand >/dev/null 2>&1
echo "Governor zurueckgesetzt auf: $(cat "$CPUFREQ/scaling_governor")"
