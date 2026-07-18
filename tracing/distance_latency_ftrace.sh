#!/bin/bash
# Misst die Laufzeit der Treiber-Funktion distance_show (HC-SR04-Messung) mit
# ftrace/function_graph – dem kernel-eigenen Tracer, ohne den Kernel neu zu
# bauen. Auf diesem 32-Bit-ARM-Board scheitert eBPF/BCC an einem LLVM-Problem
# (register asm("sp") in asm/percpu.h); ftrace ist hier der funktionierende Weg.
#
# Braucht root. Der Treiber siesg_driver muss geladen sein.
set -e
T=/sys/kernel/debug/tracing
SYSFS=/sys/devices/platform/siesg-sensors/distance
SAMPLES=10

echo 0 > "$T/tracing_on"
echo function_graph > "$T/current_tracer"
echo 1 > "$T/max_graph_depth"          # nur distance_show selbst, nicht die Unterfunktionen
echo distance_show > "$T/set_graph_function"
: > "$T/trace"
echo 1 > "$T/tracing_on"

for _ in $(seq 1 "$SAMPLES"); do cat "$SYSFS" >/dev/null; sleep 0.2; done

echo 0 > "$T/tracing_on"
echo "Laufzeit je distance_show-Aufruf (HC-SR04-Messung im Kernel):"
grep "distance_show" "$T/trace" | grep " us" | head -"$SAMPLES"

# Aufraeumen
echo nop > "$T/current_tracer"
echo > "$T/set_graph_function"
echo 0 > "$T/max_graph_depth"
