#!/bin/sh
# cpufreq_bench.sh
#
# Beweist dynamisches Frequenz-Scaling: liest die Ist-Frequenz (scaling_cur_freq)
# in drei Phasen - Leerlauf, CPU-Last, wieder Leerlauf. Mit einem dynamischen
# Governor (ondemand) faellt die Frequenz im Leerlauf und springt unter Last hoch.
#
# Aufruf:  ./cpufreq_bench.sh
set -u

CPUFREQ=/sys/devices/system/cpu/cpu0/cpufreq
FREQ="$CPUFREQ/scaling_cur_freq"

# Eine Reihe von Frequenz-Stichproben in MHz ausgeben ($1 = Anzahl, alle 0,2 s).
sample() {
    n="$1"; i=0
    while [ "$i" -lt "$n" ]; do
        awk '{printf "%d ", $1/1000}' "$FREQ" 2>/dev/null
        sleep 0.2
        i=$((i + 1))
    done
    echo
}

echo "=== cpufreq-Benchmark auf $(uname -n) ==="
echo "Governor : $(cat "$CPUFREQ/scaling_governor" 2>/dev/null)"
echo "Freqs    : $(awk '{for(i=1;i<=NF;i++)printf "%d ",$i/1000; print ""}' "$CPUFREQ/scaling_available_frequencies" 2>/dev/null)MHz"
echo

echo "--- Phase 1: Leerlauf (2 s) ---"
sample 10

echo "--- Phase 2: CPU-Last (5 s Busy-Loop) ---"
timeout 5 sh -c 'while : ; do : ; done' &   # ein Kern-fressender Endlos-Loop
LOAD=$!
sample 20
wait "$LOAD" 2>/dev/null

echo "--- Phase 3: Leerlauf nach Last (2 s Beruhigung, dann 2 s messen) ---"
sleep 2
sample 10

echo
echo "Erwartung mit ondemand: Phase 1/3 niedrig (~300 MHz), Phase 2 hoch (~1000 MHz)."
