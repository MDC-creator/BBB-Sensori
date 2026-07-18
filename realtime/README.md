# Echtzeit — Latenz-Charakterisierung und PREEMPT_RT

Der Standard-Linux-Kernel garantiert nicht, *wann* ein wartender Task laeuft: der
Durchschnitt ist gut, die worst-case-Latenz aber unbeschraenkt. Fuer harte
Echtzeit (Regelung, Feldbus, Sicherheitsabschaltung) ist der Maximalwert
entscheidend. Der `PREEMPT_RT`-Patch macht nahezu den gesamten Kernel
preemptierbar (Spinlocks werden schlafende Mutexe, Interrupt-Handler werden
Kernel-Threads) und begrenzt so die worst-case-Latenz nach oben.

## Aktueller Stand

Das Board laeuft produktiv auf `6.18.32-bone35` — einem `PREEMPT`-Kernel (voll
preemptierbar, aber nicht RT). Fuer diese Kernel-Basis existiert **kein
PREEMPT_RT-Branch** (RobertCNelsons `bb-kernel` reicht bis `am33x-rt-v6.12`). Der
RT-Kernel `6.12.93-bone-rt-r63` (RT-Patch rt18) wurde auf demselben Board gebaut,
der Treiber-/PRU-Stack darauf portiert und gemessen — er bleibt hier die
**RT-Referenz**, ist aber bewusst nicht der aktive Kernel (Begruendung unten).

## Charakterisierung auf 6.18 PREEMPT

`cyclictest -m -Sp90 -i200` weckt sich alle 200 us per Timer und misst, wie viel
*spaeter* als geplant er tatsaechlich drankommt. Je 100 000 Samples,
`performance`-Governor; das Mess-Skript stellt die Applikationsdienste per `trap`
garantiert wieder her.

```
Szenario                         Median   p99    p99,9    Max
------------------------------------------------------------------
Leerlauf (Dienste quiesced)        27 us   45 us   58 us   143 us
Produktiv (Ring+Sensoren live)     28 us   52 us   78 us   308 us
Volllast (4x stress-ng)            38 us   86 us  114 us   473 us
```

Kernaussage: Die Masse aller Aufwecklatenzen liegt eng um 28 us; selbst unter
voller CPU-Last sind **99,9 % der Wakeups unter 114 us**. Nur das letzte Promille
laeuft in einen seltenen Tail bis 473 us — genau der Bereich, den PREEMPT_RT
nach oben begrenzt.

## RT-Referenz (6.12-rt, gemessen auf diesem Board)

```
Bedingung                              Max-Latenz
-----------------------------------------------------
Standard-Kernel, unter Last            55.621 us
PREEMPT_RT, unter CPU-Last (--cpu 4)      108 us   (Faktor ~500)
PREEMPT_RT, Leerlauf, performance          44 us
```

Unter Rechenlast — der eigentlichen Echtzeit-Disziplin — begrenzt PREEMPT_RT den
worst-case auf **108 us**, wo der Nicht-RT-Kernel bis 55,6 ms ausreisst.

## Engineering-Entscheidung: kein Kernel-Regress

Der einzige RT-Weg fuer dieses Board fuehrt zurueck auf genau den 6.12-rt-Kernel,
der zuvor bei RT-als-Default einen Boot-Loop und — durch hartes Stromziehen — eine
ext4-Korruption ausloeste. Der frisch wiederhergestellte Produktions-Kernel wird
deshalb **nicht** regressiert. Die RT-Inbetriebnahme bleibt als fallback-sichere
Prozedur dokumentiert:

1. RT-Kernel (`am33x-rt-v6.12`) als `.deb` **daneben** bauen — ueberschreibt nichts.
2. Von **microSD** booten, nie von der eMMC — die Produktion bleibt unberuehrt,
   SD ziehen = sofort zurueck auf 6.18.
3. **Serielle Konsole** (CP2102 @ 115200 8N1 an J1) vor dem Boot anschliessen —
   jeder Haenger ist sichtbar, kein Blind-Reset.
4. `cyclictest` unter gleicher Last messen und gegen die 6.18-Kurven halten.
5. Immer `sudo poweroff` statt Stecker ziehen — die Crash-Ursache wird nicht
   wiederholt.

## Zielkonflikt mit dem Power-Management

Die RT-Leerlaufmessung zeigte zunaechst 48 ms. Ursache war nicht der Scheduler,
sondern der cpufreq-`ondemand`-Governor (siehe `power/`): das Hochtakten aus dem
Leerlauf erzeugt den Ausreisser. Der Standard-RT-Fix ist der `performance`-
Governor (fester Takt, kein Uebergang) — damit sinkt die Leerlauf-Latenz auf
44 us. Echtzeit-Determinismus und Energieeffizienz stehen hier also im Konflikt;
dieses Board ist bewusst auf Determinismus konfiguriert
(`siesg-cpufreq.service` setzt `performance`).

## Dateien

| Datei | Zweck |
|---|---|
| `rt_latency_characterize.sh` | Charakterisierung auf dem laufenden Kernel: 3 Szenarien (produktiv / quiesced / CPU-Last), zeitbegrenzt, Dienste per `trap` garantiert wiederhergestellt, volle Histogramme |
| `cyclictest_bench.sh` | Einfache Leerlauf-/Last-Messung fuer den RT-Kernel-Vergleich |
| `build_module_rt.sh` | Kernel-Modul cross gegen einen RT-Kernel-Baum bauen und `vermagic` pruefen |
