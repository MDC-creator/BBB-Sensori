/*
 * WS2812 LED-Ring Firmware fuer PRU0
 *
 * Hardware:
 *   P9_27  → WS2812 DIN (direkt, 3.3V-Versorgung des Rings)
 *   P9_27  = PRU0 r30 Bit 5 (Pinmux mode5)
 *   12 LEDs am Ring
 *
 * Hinweis: Frueher P8_45/PRU1 geplant, aber P8_45 ist ein HDMI-Pin
 * den der U-Boot cape-universal sperrt -> auf freien P9_27/PRU0 verschoben.
 *
 * Kommunikation: PRU Shared RAM ab Offset 0x40
 * (die ersten 0x40 Bytes bleiben ungenutzt)
 *
 * Shared RAM Layout (ab 0x00010040):
 *   [0]     CMD:    0x00 = warten, 0x01 = Frame senden
 *   [1..36] Pixel:  12 x 3 Bytes in G-R-B Reihenfolge
 *
 * Linux sieht denselben Bereich bei: 0x4A310040
 *
 * ------------------------------------------------------------------------
 * Rollenverteilung: Diese Firmware erzeugt selbst kein Muster, sondern ist
 * ein reiner "Anzeiger". Linux schreibt 12 Farben in den Shared RAM und
 * setzt CMD_SEND; die PRU sendet sie bit-genau an den Ring. So kann Linux
 * beliebige Farben, Muster, Animationen und Alarme fahren, waehrend das
 * zeitkritische WS2812-Timing vollstaendig in der PRU bleibt.
 * ------------------------------------------------------------------------
 */

#include <stdint.h>
#include <pru_cfg.h>
#include "resource_table_empty.h"
#include "intc_map_empty.h"

volatile register uint32_t __R30;

#define WS2812_PIN  (1u << 5)   /* P9_27 = PRU0 r30 Bit 5 */
#define NUM_LEDS    12

/*
 * PRU Shared RAM: WS2812-Bereich ab Offset 0x40.
 */
#define SHMEM    ((volatile uint8_t *)0x00010040u)
#define CMD_IDLE 0x00u
#define CMD_SEND 0x01u

/*
 * WS2812B Timing bei PRU 200 MHz (1 Zyklus = 5 ns)
 * Toleranz laut Datenblatt: +-150 ns pro Segment.
 *
 * Die __R30-Schreiboperationen kosten je 1 Zyklus (schon abgezogen).
 *
 * Logic-0: HIGH = 375 ns (75 Zyklen)  LOW = 815 ns (163 Zyklen)
 * Logic-1: HIGH = 775 ns (155 Zyklen) LOW = 415 ns  (83 Zyklen)
 * Reset:   LOW  > 50 us = 12000 Zyklen
 */
#define T0H  75u
#define T0L 163u
#define T1H 155u
#define T1L  83u
#define TRST 12000u

/*
 * BIT0/BIT1 als Makros – kein Funktionsaufruf-Overhead,
 * __delay_cycles() ist exakt deterministische Wartezeit.
 */
#define BIT0() do {                   __R30 |=  WS2812_PIN;             __delay_cycles(T0H);              __R30 &= ~WS2812_PIN;             __delay_cycles(T0L);          } while (0)

#define BIT1() do {                   __R30 |=  WS2812_PIN;             __delay_cycles(T1H);              __R30 &= ~WS2812_PIN;             __delay_cycles(T1L);          } while (0)

/*
 * SEND_BYTE: 8 Bits, MSB zuerst, vollstaendig entrollt.
 * Kein Loop → kein Loop-Overhead der das Timing stoert.
 */
#define SEND_BYTE(b) do {                         if ((b) & 0x80u) BIT1(); else BIT0();        if ((b) & 0x40u) BIT1(); else BIT0();        if ((b) & 0x20u) BIT1(); else BIT0();        if ((b) & 0x10u) BIT1(); else BIT0();        if ((b) & 0x08u) BIT1(); else BIT0();        if ((b) & 0x04u) BIT1(); else BIT0();        if ((b) & 0x02u) BIT1(); else BIT0();        if ((b) & 0x01u) BIT1(); else BIT0();    } while (0)

static void send_frame(void)
{
    uint8_t i;

    /* Reset-Puls: DIN LOW > 50 us – alle LEDs nehmen naechstes Frame an */
    __R30 &= ~WS2812_PIN;
    __delay_cycles(TRST);

    /*
     * 12 Pixel senden. Jede LED bekommt 3 Bytes:
     * Reihenfolge im SHMEM: G R B (WS2812 interne Reihenfolge).
     * Linux schreibt ebenfalls G R B in den Shared RAM.
     */
    for (i = 0; i < NUM_LEDS; i++) {
        SEND_BYTE(SHMEM[1u + i * 3u]);       /* G */
        SEND_BYTE(SHMEM[1u + i * 3u + 1u]);  /* R */
        SEND_BYTE(SHMEM[1u + i * 3u + 2u]);  /* B */
    }
}

void main(void)
{
    /* OCP Master-Port einschalten: PRU darf auf Shared RAM zugreifen */
    CT_CFG.SYSCFG_bit.STANDBY_INIT = 0;

    /*
     * Hauptschleife: erzeugt nichts selbst, sondern wartet auf Frames
     * von Linux.
     *
     *   Linux:  schreibt 12 x G-R-B nach SHMEM[1..36], setzt SHMEM[0]=CMD_SEND
     *   PRU:    sieht CMD_SEND -> send_frame() -> setzt SHMEM[0]=CMD_IDLE
     *
     * Der Ring bleibt nach dem Start dunkel, bis Linux das erste Frame
     * schickt (jede WS2812 latcht ihre Farbe selbst; senden nur bei Aenderung).
     */
    while (1) {
        if (SHMEM[0] == CMD_SEND) {
            send_frame();          /* liest SHMEM[1..36] (G-R-B) und sendet */
            SHMEM[0] = CMD_IDLE;   /* Quittung an Linux: Frame gesendet */
        }
    }
}
