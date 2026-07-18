# Power-Management — dynamisches CPU-Takt-Scaling

Der BeagleBone (AM335x) unterstuetzt fuenf Betriebspunkte
(300 / 600 / 720 / 800 / 1000 MHz). Ab Werk liefert der Kernel jedoch nur den
fest eingebauten Governor `performance` — die CPU laeuft dauerhaft auf 1 GHz.
Die dynamischen Governors (`ondemand`, `conservative`, `powersave`) liegen als
Module vor, sind aber ungeladen. Diese Konfiguration aktiviert last-abhaengiges
Frequenz-Scaling und macht seine Wirkung messbar.

## Dateien

| Datei | Zweck | Ziel auf dem Board |
|---|---|---|
| `siesg-cpufreq-governors.conf` | laedt die Governor-Module beim Boot | `/etc/modules-load.d/` |
| `siesg-set-governor.sh` | setzt den Governor (idempotent, laedt Modul bei Bedarf nach) | `/usr/local/bin/` |
| `siesg-cpufreq.service` | oneshot-Unit, setzt `ondemand` beim Boot | `/etc/systemd/system/` |
| `cpufreq_bench.sh` | Frequenz-Trace (Leerlauf / Last / Leerlauf) | — |
| `cpufreq_compare.sh` | fester Workload unter jedem Governor gestoppt | — |
| `install_power.sh` | installiert obiges und aktiviert den Dienst | — |

## Warum `ondemand`

Ein Sensor-Gateway ist die meiste Zeit im Leerlauf, braucht bei Ereignissen aber
kurz volle Rechenleistung. `ondemand` springt bei Last sofort auf die
Maximalfrequenz und regelt im Leerlauf ab. Da mit der Frequenz ueber den
Operating Performance Point auch die Kernspannung sinkt, faellt der Verbrauch im
Leerlauf ueberproportional (dynamische Leistung ~ C·V²·f).

## Nachweis (auf dem Board gemessen)

Ein Frequenz-Trace allein ist auf diesem Geraet irrefuehrend: die permanente
Ring-Animation haelt eine Grundlast, sodass `ondemand` kaum abregelt. Der saubere
Beleg ist ein fester Rechen-Workload (20 Mio. Additionen), unter jedem Governor
gestoppt:

```
Governor      Freq(MHz)  Laufzeit
performance   1000       12.61 s
ondemand      1000       12.68 s
powersave      300       46.36 s
```

`powersave` nagelt den Takt auf 300 MHz und ist damit ~3,7× langsamer — nahezu
exakt das Frequenzverhaeltnis 1000/300. `ondemand` erreicht unter Last dieselbe
Zeit wie `performance`: volle Leistung, wenn sie gebraucht wird, Sparpotenzial im
Leerlauf.

## Installation

```sh
sudo bash install_power.sh
```
