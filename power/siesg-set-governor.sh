#!/bin/sh
# siesg-set-governor.sh <governor>
#
# Setzt den cpufreq-Governor fuer alle CPU-Kerne (Default: ondemand).
# Idempotent: laedt das Governor-Modul bei Bedarf nach und verifiziert das
# Ergebnis. Wird vom systemd-Dienst siesg-cpufreq.service beim Boot aufgerufen,
# eignet sich aber auch zum manuellen Umschalten (z.B. 'powersave').
set -eu

GOV="${1:-ondemand}"
CPUFREQ=/sys/devices/system/cpu/cpu0/cpufreq

# 0) Ueberhaupt cpufreq vorhanden?
if [ ! -d "$CPUFREQ" ]; then
    echo "cpufreq nicht verfuegbar (kein $CPUFREQ) - Abbruch." >&2
    exit 1
fi

# 1) Governor-Modul nachladen, falls der Governor noch nicht angeboten wird.
if ! grep -qw "$GOV" "$CPUFREQ/scaling_available_governors" 2>/dev/null; then
    modprobe "cpufreq_${GOV}" 2>/dev/null || true
fi

# 2) Auf allen Kernen setzen (BBB hat 1, aber portabel geschrieben).
rc=1
for f in /sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_governor; do
    [ -w "$f" ] || continue
    if echo "$GOV" > "$f" 2>/dev/null; then
        rc=0
    fi
done

# 3) Ergebnis melden.
CUR=$(cat "$CPUFREQ/scaling_governor" 2>/dev/null || echo '?')
if [ "$rc" -eq 0 ] && [ "$CUR" = "$GOV" ]; then
    echo "cpufreq-Governor aktiv: $CUR"
else
    echo "cpufreq-Governor NICHT gesetzt (angefordert=$GOV, aktiv=$CUR)." >&2
fi
exit "$rc"
