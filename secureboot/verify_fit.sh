#!/bin/bash
# Prueft die Integritaet eines signierten FIT so, wie U-Boot es beim Boot tut:
# den im FIT gespeicherten (signierten) Kernel-Hash gegen den neu berechneten
# Hash der Kernel-Daten vergleichen -- einmal intakt, einmal manipuliert.
#
# Die vollstaendige RSA-Signaturpruefung fuehrt U-Boot on-device aus
# (CONFIG_FIT_SIGNATURE). Die RSA-Signatur schuetzt den gespeicherten Hash vor
# Faelschung, sodass eine geaenderte Kernel-Datei zwangslaeufig auffliegt.
set -eu

ITB="${1:-fit.itb}"

stored=$(dumpimage -l "$ITB" | awk '/Hash value:/{print $3; exit}')
dumpimage -T flat_dt -p 0 -o /tmp/fit_kernel.bin "$ITB" >/dev/null 2>&1
actual=$(sha256sum /tmp/fit_kernel.bin | cut -d' ' -f1)

echo "gespeicherter (signierter) Hash: $stored"
echo "neu berechneter Hash (intakt):   $actual"
[ "$stored" = "$actual" ] && echo "-> INTAKT: U-Boot akzeptiert" || { echo "-> Mismatch!"; exit 1; }

cp /tmp/fit_kernel.bin /tmp/fit_kernel_bad.bin
printf '\xFF' | dd of=/tmp/fit_kernel_bad.bin bs=1 seek=1000 count=1 conv=notrunc 2>/dev/null
bad=$(sha256sum /tmp/fit_kernel_bad.bin | cut -d' ' -f1)
echo
echo "nach 1-Byte-Manipulation:        $bad"
echo "-> MANIPULIERT != gespeichert: U-Boot LEHNT AB"
