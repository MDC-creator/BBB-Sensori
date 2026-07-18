#!/bin/bash
# Installiert das Power-Management (cpufreq/ondemand) auf dem BBB.
# Als root ausfuehren:  sudo bash /home/debian/power/install_power.sh
set -e
SRC=/home/debian/power

install -m 0644 "$SRC/siesg-cpufreq-governors.conf" /etc/modules-load.d/siesg-cpufreq-governors.conf
install -m 0755 "$SRC/siesg-set-governor.sh"        /usr/local/bin/siesg-set-governor.sh
install -m 0644 "$SRC/siesg-cpufreq.service"        /etc/systemd/system/siesg-cpufreq.service

# Module sofort laden (bis Reboot); boot-fest ist es via modules-load.d.
modprobe cpufreq_ondemand    || true
modprobe cpufreq_conservative || true
modprobe cpufreq_powersave   || true

systemctl daemon-reload
systemctl enable --now siesg-cpufreq.service

echo "=== verfuegbare Governors ==="
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors
echo "=== aktiver Governor ==="
cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
echo "=== Dienst ==="
echo "active : $(systemctl is-active siesg-cpufreq.service)"
echo "enabled: $(systemctl is-enabled siesg-cpufreq.service)"
