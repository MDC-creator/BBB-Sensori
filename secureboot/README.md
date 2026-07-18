# Secure / Verified Boot — signiertes FIT-Image

Ohne Signaturpruefung bootet das Board jeden Kernel — auch einen manipulierten.
Dieser Baustein etabliert eine Chain of Trust ab dem Bootloader: U-Boot mit
`CONFIG_FIT_SIGNATURE` prueft ein RSA-signiertes FIT-Image gegen einen
oeffentlichen Schluessel in seiner Kontroll-DTB und lehnt veraenderte oder
unsignierte Images ab.

## GP- statt HS-Silizium — was hier moeglich ist

Der AM335x existiert als GP- (General Purpose) und HS-Variante (High Security).
Nur HS besitzt den Krypto-ROM und die Schluessel-eFuses fuer *ROM-verankertes*
Secure Boot. Das Device-Type-Register bestaetigt fuer dieses Board GP:

```
CONTROL_STATUS (0x44E10040), DEVICE_TYPE [10:8] = 0x3 -> GP
```

Auf GP prueft der Boot-ROM keine Signaturen; es gibt keine Secure-Boot-eFuses
(und damit kein irreversibles Bricking-Risiko). Realisierbar ist **Verified
Boot ab U-Boot**: der Root of Trust ist die U-Boot-Binary selbst — Integritaet
der nachfolgenden Stufen, nicht hardware-verankerte Authentizitaet. Diese
Unterscheidung sauber zu benennen ist Teil der Uebung.

## Ablauf

```sh
# im Arbeitsverzeichnis mit zImage, am335x-boneblack.dtb und fit.its:
./build_signed_fit.sh     # RSA-Keys, signiertes fit.itb, Public Key -> uboot-control.dtb
./verify_fit.sh fit.itb   # Integritaet + Manipulationsnachweis
```

`build_signed_fit.sh` erzeugt bei Bedarf ein RSA-2048-Schluesselpaar, bindet
Kernel und DTB gemaess `fit.its` zu einem FIT und signiert es mit
`mkimage -k keys -K uboot-control.dtb -r`. `-r` markiert die Signatur als
erforderlich; `-K` schreibt den Public Key in die Kontroll-DTB, die in U-Boot
eingebaut wird.

## Nachweis

`verify_fit.sh` stellt nach, was U-Boot beim Boot tut: den im FIT gespeicherten,
signierten Kernel-Hash gegen den neu berechneten Hash der Kernel-Daten
vergleichen.

```
gespeicherter (signierter) Hash: 039bff3f...ddea5
neu berechneter Hash (intakt):   039bff3f...ddea5   -> akzeptiert
nach 1-Byte-Manipulation:        9b5046ae...b5f7    -> abgelehnt
```

Die RSA-Signatur ueber die Konfiguration schuetzt den Hash vor Faelschung. Die
vollstaendige RSA-Pruefung fuehrt U-Boot on-device aus (`CONFIG_FIT_SIGNATURE`).

## Scharfschalten auf dem Board

U-Boot mit `CONFIG_FIT_SIGNATURE` bauen, `uboot-control.dtb` als Control-DTB
einbinden, `fit.itb` per `bootm` booten. Zuerst von microSD testen (hat
Boot-Vorrang), damit die eMMC als Rueckfallebene unangetastet bleibt.

## Dateien

| Datei | Zweck |
|---|---|
| `build_signed_fit.sh` | RSA-Keys, signiertes FIT, Public-Key-Kontroll-DTB |
| `verify_fit.sh` | Integritaets- und Manipulationspruefung |
| `fit.its` | FIT-Beschreibung (Kernel + DTB + signierte Konfiguration) |

Schluessel (`keys/`) und Build-Artefakte (`zImage`, `*.itb`, `*.dtb`) werden
nicht versioniert.
