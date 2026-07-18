#!/usr/bin/env python3
"""eBPF-Latenzmessung des HC-SR04-Kernel-Treibers (BCC).

Haengt per kprobe/kretprobe an die Treiber-Funktion distance_show und misst,
wie lange eine Ultraschall-Distanzmessung im Kernel dauert (Trigger senden +
auf das Echo warten). Ergebnis als Latenz-Histogramm.

Braucht root und die Kernel-Header (BCC kompiliert das eBPF-Programm zur
Laufzeit dagegen). Der Treiber siesg_driver muss geladen sein.

Hinweis: Auf dem 32-Bit-ARM-Board (armv7) scheitert die BCC-Kompilierung an
einem LLVM-Problem (`register ... asm("sp")` in asm/percpu.h). Diese eBPF-
Variante laeuft auf Kerneln mit BTF bzw. auf x86_64/arm64; auf dem BeagleBone
wird stattdessen distance_latency_ftrace.sh verwendet (gleiche Messung).
"""
import time

from bcc import BPF

SYSFS = "/sys/devices/platform/siesg-sensors/distance"
SAMPLES = 40

# Das eBPF-Programm laeuft im Kernel: Einsprungszeit merken, beim Ruecksprung
# die Differenz in ein log2-Histogramm (in Mikrosekunden) eintragen.
BPF_PROGRAM = r"""
BPF_HASH(start, u32, u64);
BPF_HISTOGRAM(latency_us);

int on_entry(struct pt_regs *ctx) {
    u32 tid = bpf_get_current_pid_tgid();
    u64 ts = bpf_ktime_get_ns();
    start.update(&tid, &ts);
    return 0;
}

int on_return(struct pt_regs *ctx) {
    u32 tid = bpf_get_current_pid_tgid();
    u64 *tsp = start.lookup(&tid);
    if (tsp == 0)
        return 0;
    u64 delta_us = (bpf_ktime_get_ns() - *tsp) / 1000;
    latency_us.increment(bpf_log2l(delta_us));
    start.delete(&tid);
    return 0;
}
"""


def main():
    bpf = BPF(text=BPF_PROGRAM)
    bpf.attach_kprobe(event="distance_show", fn_name="on_entry")
    bpf.attach_kretprobe(event="distance_show", fn_name="on_return")
    print(f"eBPF geladen. Loese {SAMPLES} Messungen aus ...", flush=True)

    for _ in range(SAMPLES):
        try:
            with open(SYSFS) as f:
                f.read()
        except OSError:
            pass
        time.sleep(0.1)

    print("\nLatenz von distance_show (HC-SR04-Messung im Kernel):")
    bpf["latency_us"].print_log2_hist("us")


if __name__ == "__main__":
    main()
