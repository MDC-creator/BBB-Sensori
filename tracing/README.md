# Kernel-Latenz-Tracing des HC-SR04-Treibers

Zwei Wege, die Laufzeit der Treiber-Funktion `distance_show` **im laufenden
Kernel** zu messen — ohne den Kernel neu zu bauen.

## `distance_latency_bcc.py` — eBPF (BCC)

Echtes eBPF: haengt per kprobe/kretprobe an `distance_show` und baut ein
Latenz-Histogramm. BCC kompiliert das eBPF-Programm zur Laufzeit gegen die
Kernel-Header.

Läuft auf Kerneln mit BTF bzw. auf x86_64/arm64. **Auf dem BeagleBone (armv7)
scheitert die Kompilierung** an einem bekannten LLVM-Problem: die ARM-Header
enthalten `register unsigned long current_stack_pointer asm ("sp")`
(`asm/percpu.h`), das der BPF-Target-Compiler ablehnt. Das betrifft jedes
BCC-Programm auf 32-Bit-ARM.

## `distance_latency_ftrace.sh` — ftrace (funktioniert auf dem Board)

Nutzt den kernel-eigenen Tracer (`function_graph`) über
`/sys/kernel/debug/tracing`. Keine Kompilierung, immer verfuegbar. Misst dieselbe
Groesse: die Dauer jedes `distance_show`-Aufrufs.

### Beispiel-Ergebnis (auf dem BeagleBone)

```
 0) # 2694.000 us |  distance_show [siesg_driver]();
 0) # 2685.125 us |  distance_show [siesg_driver]();
 0) * 32596.00 us |  distance_show [siesg_driver]();   <- Timeout (kein Echo)
 0) # 2686.292 us |  distance_show [siesg_driver]();
 0) * 30983.62 us |  distance_show [siesg_driver]();   <- Timeout
```

Interpretation: Eine normale Messung dauert **~2,7 ms** (Trigger + Echo-Laufzeit).
Die mit `*` markierten Ausreisser (~31 ms) sind **Timeouts** — kein Echo, der
Treiber wartet die volle Busy-Poll-Grenze (~30 ms) ab. Das Tracing macht das
reale Treiberverhalten sichtbar.
