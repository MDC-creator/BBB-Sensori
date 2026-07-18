#!/bin/bash
# Baut ein signiertes FIT-Kernel-Image (U-Boot Verified Boot) und legt den
# oeffentlichen Schluessel in eine U-Boot-Kontroll-DTB.
#
# Voraussetzungen: mkimage (u-boot-tools), openssl, dtc.
# Eingaben (im Arbeitsverzeichnis): zImage, am335x-boneblack.dtb, fit.its
# Ergebnis: keys/dev.{key,crt}, fit.itb (signiert), uboot-control.dtb (mit Key)
#
# Der private Schluessel wird bei Bedarf erzeugt und darf NICHT ins Repo.
set -eu

KEYDIR="keys"
HINT="dev"
ITS="fit.its"
ITB="fit.itb"
CTRL_DTB="uboot-control.dtb"

# 1) Signaturschluessel erzeugen, falls noch nicht vorhanden (RSA-2048).
mkdir -p "$KEYDIR"
if [ ! -f "$KEYDIR/$HINT.key" ]; then
	openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$KEYDIR/$HINT.key"
	openssl req -batch -new -x509 -key "$KEYDIR/$HINT.key" -out "$KEYDIR/$HINT.crt" \
		-subj "/CN=SIESG Verified Boot Development Key"
fi

# 2) Leere Kontroll-DTB anlegen, in die mkimage den Public Key schreibt.
printf '/dts-v1/;\n/ { };\n' | dtc -I dts -O dtb -o "$CTRL_DTB" - 2>/dev/null

# 3) FIT signieren (-k Keydir, -K Public Key in Kontroll-DTB, -r = Signatur erforderlich).
mkimage -f "$ITS" -k "$KEYDIR" -K "$CTRL_DTB" -r "$ITB"

echo
echo "Signiertes FIT: $ITB"
echo "Public Key in:  $CTRL_DTB  (Node /signature/key-$HINT, required)"
echo "Diese Kontroll-DTB wird in U-Boot eingebaut (CONFIG_FIT_SIGNATURE)."
