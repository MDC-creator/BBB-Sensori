// SPDX-License-Identifier: GPL-2.0
/*
 * SIESG Sensor-Gateway - Plattformtreiber (BeagleBone Black, AM335x)
 *
 * Bindet an den Device-Tree-Knoten "siesg,sensor-gateway" und erfuellt
 * zwei Aufgaben:
 *
 *   1. Anwenden des pinctrl-0-Mux beim Binden. Der Kernel ruft
 *      pinctrl_bind_pins() automatisch vor probe() auf; allein das Binden
 *      dieses Treibers setzt damit den im Overlay definierten Pin-Mux,
 *      u. a. den PRU-Ausgang (P9_27) fuer den WS2812-Ring.
 *
 *   2. Interrupt-gesteuerte Distanzmessung mit einem HC-SR04-Ultraschall-
 *      sensor. Die Echo-Pulsdauer wird nicht per busy-poll, sondern ueber
 *      einen GPIO-IRQ auf beide Flanken gemessen. Der zwischen IRQ-Handler
 *      und lesendem Thread geteilte Zustand (Startzeit, Messfenster,
 *      Ergebnis) wird von einem Spinlock geschuetzt; eine struct completion
 *      signalisiert das fertige Ergebnis, und eine Mutex serialisiert
 *      aufeinanderfolgende Messungen. Die Distanz wird ueber sysfs in mm
 *      bereitgestellt.
 */
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/of.h>
#include <linux/gpio/consumer.h>
#include <linux/interrupt.h>
#include <linux/ktime.h>
#include <linux/completion.h>
#include <linux/delay.h>
#include <linux/mutex.h>
#include <linux/spinlock.h>
#include <linux/math64.h>	/* div_s64(): ARMv7 kann 64-Bit nicht direkt dividieren */
#include <linux/sysfs.h>

#define DRIVER_NAME	"siesg-sensor-gateway"

/* Ergebnis-Sentinel: kein/ungueltiges Echo (Sensor fehlt oder ausser Reichweite) */
#define DIST_INVALID	(-1)

struct siesg_dev {
	struct gpio_desc	*trig;
	struct gpio_desc	*echo;
	int			 echo_irq;

	/* Von @slock geschuetzt: geteilt zwischen IRQ-Handler und Leser. */
	spinlock_t		 slock;
	ktime_t			 echo_start;		/* Zeitstempel der steigenden Flanke */
	bool			 measuring;		/* true nur zwischen Trigger und Ergebnis */
	int			 distance_mm;		/* Ergebnis in mm, -1 = ungueltig */

	struct completion	 done;			/* Signal IRQ-Handler -> Leser */
	struct mutex		 lock;			/* serialisiert Messungen */
};

/*
 * IRQ-Handler auf beide ECHO-Flanken:
 *   steigend  -> Beginn des Echo-Pulses, Startzeit merken.
 *   fallend   -> Ende des Pulses, Dauer in Distanz umrechnen und Leser wecken.
 *
 * Schall = 343 m/s; Hin- und Rueckweg -> /2. In mm: mm = us * 10 / 58.
 * div_s64() statt '/': eine direkte 64-Bit-Division erzeugt auf ARMv7 ein
 * ungeloestes __aeabi_ldivmod-Symbol und verhindert das Laden des Moduls.
 *
 * @slock wird auch im Prozesskontext (siesg_measure) gehalten, dort mit
 * spin_lock_irqsave. Im Hardirq genuegt das schlichte spin_lock, weil dieser
 * Kontext nicht seinerseits unterbrochen wird. Flanken ausserhalb des
 * Messfensters (Stoerimpuls, verspaetetes Echo einer abgelaufenen Messung)
 * werden verworfen, damit sie keine folgende Messung faelschlich abschliessen.
 */
static irqreturn_t siesg_echo_irq(int irq, void *dev_id)
{
	struct siesg_dev *dev = dev_id;
	ktime_t now = ktime_get();
	bool wake = false;

	spin_lock(&dev->slock);

	if (!dev->measuring) {
		spin_unlock(&dev->slock);
		return IRQ_HANDLED;
	}

	if (gpiod_get_value(dev->echo)) {
		dev->echo_start = now;
	} else {
		s64 us = ktime_to_us(ktime_sub(now, dev->echo_start));

		dev->distance_mm = (int)div_s64(us * 10, 58);
		dev->measuring = false;
		wake = true;
	}

	spin_unlock(&dev->slock);

	if (wake)
		complete(&dev->done);
	return IRQ_HANDLED;
}

/* Loest eine einzelne Messung aus und wartet auf das IRQ-Ergebnis. */
static int siesg_measure(struct siesg_dev *dev)
{
	unsigned long flags;
	int mm;

	if (mutex_lock_interruptible(&dev->lock))
		return -ERESTARTSYS;

	reinit_completion(&dev->done);

	/* Messfenster oeffnen: ab jetzt akzeptiert der IRQ-Handler Flanken. */
	spin_lock_irqsave(&dev->slock, flags);
	dev->distance_mm = DIST_INVALID;
	dev->measuring = true;
	spin_unlock_irqrestore(&dev->slock, flags);

	/* 10-us-Triggerimpuls (Mindestdauer laut HC-SR04-Datenblatt) */
	gpiod_set_value(dev->trig, 1);
	udelay(10);
	gpiod_set_value(dev->trig, 0);

	/* max. 30 ms warten (4 m Reichweite entsprechen ~23 ms Echo) */
	wait_for_completion_timeout(&dev->done, msecs_to_jiffies(30));

	/*
	 * Messfenster schliessen und Ergebnis unter demselben Lock auslesen.
	 * So kann weder ein verspaetetes Echo den naechsten Durchlauf stoeren
	 * noch eine gleichzeitige Messung den Rueckgabewert veraendern.
	 */
	spin_lock_irqsave(&dev->slock, flags);
	dev->measuring = false;
	mm = dev->distance_mm;
	spin_unlock_irqrestore(&dev->slock, flags);

	mutex_unlock(&dev->lock);
	return mm;
}

static ssize_t distance_show(struct device *d,
			     struct device_attribute *attr, char *buf)
{
	struct siesg_dev *dev = dev_get_drvdata(d);

	return sysfs_emit(buf, "%d\n", siesg_measure(dev));
}
static DEVICE_ATTR_RO(distance);

static struct attribute *siesg_attrs[] = {
	&dev_attr_distance.attr,
	NULL,
};
ATTRIBUTE_GROUPS(siesg);

static int siesg_probe(struct platform_device *pdev)
{
	struct siesg_dev *dev;
	int ret;

	dev = devm_kzalloc(&pdev->dev, sizeof(*dev), GFP_KERNEL);
	if (!dev)
		return -ENOMEM;

	dev->trig = devm_gpiod_get(&pdev->dev, "hcsr04-trig", GPIOD_OUT_LOW);
	if (IS_ERR(dev->trig))
		return dev_err_probe(&pdev->dev, PTR_ERR(dev->trig),
				     "hcsr04-trig GPIO nicht verfuegbar\n");

	dev->echo = devm_gpiod_get(&pdev->dev, "hcsr04-echo", GPIOD_IN);
	if (IS_ERR(dev->echo))
		return dev_err_probe(&pdev->dev, PTR_ERR(dev->echo),
				     "hcsr04-echo GPIO nicht verfuegbar\n");

	spin_lock_init(&dev->slock);
	mutex_init(&dev->lock);
	init_completion(&dev->done);
	dev->distance_mm = DIST_INVALID;
	dev->measuring = false;

	dev->echo_irq = gpiod_to_irq(dev->echo);
	if (dev->echo_irq < 0)
		return dev_err_probe(&pdev->dev, dev->echo_irq,
				     "kein IRQ fuer ECHO-GPIO\n");

	ret = devm_request_irq(&pdev->dev, dev->echo_irq, siesg_echo_irq,
			       IRQF_TRIGGER_RISING | IRQF_TRIGGER_FALLING,
			       "siesg-echo", dev);
	if (ret)
		return dev_err_probe(&pdev->dev, ret,
				     "ECHO-IRQ %d nicht anforderbar\n",
				     dev->echo_irq);

	platform_set_drvdata(pdev, dev);
	dev_info(&pdev->dev, "siesg Sensor-Gateway geladen (HC-SR04, ECHO-IRQ %d)\n",
		 dev->echo_irq);
	return 0;
}

static const struct of_device_id siesg_of_match[] = {
	{ .compatible = "siesg,sensor-gateway" },
	{ },
};
MODULE_DEVICE_TABLE(of, siesg_of_match);

static struct platform_driver siesg_driver = {
	.probe	= siesg_probe,
	.driver	= {
		.name		= DRIVER_NAME,
		.of_match_table	= siesg_of_match,
		.dev_groups	= siesg_groups,
	},
};
module_platform_driver(siesg_driver);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("SIESG Sensor-Gateway: HC-SR04-Distanz (IRQ) und pinctrl-Bindung");
MODULE_AUTHOR("Dhia Chapati");
