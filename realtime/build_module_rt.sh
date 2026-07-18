#!/bin/bash
# Baut das Kernel-Modul cross gegen einen PREEMPT_RT-Kernel-Baum.
#
# Ein Modul laedt nur gegen exakt den Kernel, gegen den es kompiliert wurde
# (vermagic: Version + Preempt-Modell + ABI). Weil auf dem BeagleBone die
# RT-Header fehlen, wird auf dem Host gegen den Build-Baum gebaut, der den
# RT-Kernel erzeugt hat, und das fertige .ko aufs Board kopiert.
#
# Aufruf:  KDIR=/pfad/zum/rt-kernel-baum ./build_module_rt.sh
set -eu

KDIR="${KDIR:?KDIR auf den RT-Kernel-Baum setzen (enthaelt .config und Module.symvers)}"
CROSS="${CROSS_COMPILE:-arm-linux-gnueabihf-}"
MODDIR="$(cd "$(dirname "$0")/../kernel/siesg_driver" && pwd)"

make -C "$MODDIR" KDIR="$KDIR" ARCH=arm CROSS_COMPILE="$CROSS"

KO="$MODDIR/siesg_driver.ko"
echo
echo "Gebaut: $KO"
modinfo "$KO" | grep -E "vermagic"
echo
echo "vermagic muss zum laufenden RT-Kernel passen. Gegenprobe auf dem Board:"
echo "  modinfo \$(find /lib/modules/\$(uname -r)/kernel -name '*.ko*' | head -1) | grep vermagic"
