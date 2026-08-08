//! Sensor-Publisher: liest AHT20 (Temperatur, Feuchte) und HC-SR04 (Distanz)
//! und schickt sie alle zwei Sekunden als retained JSON an den MQTT-Broker.
//!
//! Rust-Portierung des gleichnamigen Python-Dienstes. Der AHT20 wird hier
//! direkt über den I2C-Bus angesprochen; die Distanz kommt aus dem sysfs des
//! eigenen Kernel-Treibers.

use std::error::Error;
use std::fs;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use i2cdev::core::I2CDevice;
use i2cdev::linux::LinuxI2CDevice;
use rumqttc::{Client, LastWill, MqttOptions, QoS};
use serde::Serialize;

const CONF_PATH: &str = "/etc/siesg/mqtt.conf";
const TOPIC: &str = "sensori/sensors";
const STATUS_TOPIC: &str = "sensori/status";
const CLIENT_ID: &str = "siesg-sensor-pub";

const I2C_DEV: &str = "/dev/i2c-2";
const AHT20_ADDR: u16 = 0x38;
const DISTANCE_SYSFS: &str = "/sys/devices/platform/siesg-sensors/distance";
const CPU_TEMP_SYSFS: &str = "/sys/class/thermal/thermal_zone0/temp";

const INTERVAL: Duration = Duration::from_secs(2);

/// Software-Watchdog: bleibt die MQTT-Verbindung länger als diese Spanne ohne
/// Lebenszeichen (kein Ereignis aus dem Eventloop, auch kein Keep-Alive-Ping),
/// gilt sie als tot. Drei Keep-Alive-Intervalle (3 × 30 s) Toleranz.
const WATCHDOG_TIMEOUT: Duration = Duration::from_secs(90);

/// Nutzlast auf `sensori/sensors`, Feldnamen wie vom Dashboard erwartet.
/// Nicht verfügbare Werte werden als `null` gesendet (daher `Option`).
#[derive(Serialize)]
struct Reading {
    temp: Option<f64>,
    humidity: Option<f64>,
    distance: Option<f64>,
    cpu_temp: Option<f64>,
    status: &'static str,
    ts: u128,
}

/// Broker-Zugangsdaten aus der `key=value`-Konfiguration.
struct Config {
    host: String,
    port: u16,
    user: String,
    pass: String,
}

impl Config {
    fn load(path: &str) -> Result<Self, Box<dyn Error>> {
        let mut host = None;
        let mut port = 8883u16;
        let mut user = String::new();
        let mut pass = String::new();

        for line in fs::read_to_string(path)?.lines() {
            let line = line.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let Some((key, value)) = line.split_once('=') else {
                continue;
            };
            match key.trim() {
                "host" => host = Some(value.trim().to_owned()),
                "port" => port = value.trim().parse()?,
                "user" => user = value.trim().to_owned(),
                "pass" => pass = value.trim().to_owned(),
                _ => {}
            }
        }

        Ok(Config {
            host: host.ok_or("host fehlt in der Konfiguration")?,
            port,
            user,
            pass,
        })
    }
}

/// Auf eine Nachkommastelle runden – gleiche Auflösung wie die Python-Fassung.
fn round1(value: f64) -> f64 {
    (value * 10.0).round() / 10.0
}

/// Millisekunden seit der Epoche.
fn now_ms() -> u128 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis()
}

/// Reine Watchdog-Entscheidung: Ist seit dem letzten Lebenszeichen mehr Zeit
/// vergangen als die erlaubte Spanne? `saturating_sub` fängt eine rückwärts
/// springende Uhr ab (Ergebnis 0 ⇒ nicht abgelaufen). Ohne Hardware, daher
/// unter `#[test]` prüfbar.
fn watchdog_expired(last_ok_ms: u64, now_ms: u64, timeout: Duration) -> bool {
    now_ms.saturating_sub(last_ok_ms) >= timeout.as_millis() as u64
}

/// AHT20 auslösen und Roh-Bytes lesen. Rückgabe `(temp_C, humidity_%)`.
///
/// Ablauf laut Datenblatt: Messbefehl `0xAC 0x33 0x00` schreiben, ~80 ms auf
/// die Wandlung warten, dann 7 Bytes lesen (Status + 5 Datenbytes + CRC).
/// Feuchte und Temperatur teilen sich das mittlere Byte je zur Hälfte.
fn read_aht20(dev: &mut LinuxI2CDevice) -> Result<(f64, f64), Box<dyn Error>> {
    dev.write(&[0xAC, 0x33, 0x00])?;
    thread::sleep(Duration::from_millis(80));

    let mut buf = [0u8; 7];
    dev.read(&mut buf)?;
    Ok(aht20_convert(&buf))
}

/// Wandelt die 7 Roh-Bytes des AHT20 in `(temp_C, humidity_%)` um.
///
/// Feuchte belegt 20 Bit (`buf[1]`, `buf[2]`, oberes Nibble `buf[3]`),
/// Temperatur die folgenden 20 Bit (unteres Nibble `buf[3]`, `buf[4]`,
/// `buf[5]`); jeweils normiert auf 2^20 und mit den Datenblatt-Faktoren
/// skaliert. Reine Funktion ohne Hardware – daher unter `#[test]` prüfbar.
fn aht20_convert(buf: &[u8; 7]) -> (f64, f64) {
    let humidity_raw =
        (u32::from(buf[1]) << 12) | (u32::from(buf[2]) << 4) | (u32::from(buf[3]) >> 4);
    let temp_raw = (u32::from(buf[3] & 0x0F) << 16) | (u32::from(buf[4]) << 8) | u32::from(buf[5]);

    let humidity = f64::from(humidity_raw) / 1_048_576.0 * 100.0;
    let temp = f64::from(temp_raw) / 1_048_576.0 * 200.0 - 50.0;
    (round1(temp), round1(humidity))
}

/// HC-SR04-Distanz in cm aus dem Kernel-Treiber. Der Treiber liefert Millimeter,
/// `-1` steht für einen Timeout (kein Echo). Drei Messungen werden gemittelt,
/// weil der Sensor um ein bis zwei Zentimeter rauscht.
fn read_distance() -> Option<f64> {
    let mut sum = 0i64;
    let mut count = 0i64;
    for _ in 0..3 {
        let mm: i64 = fs::read_to_string(DISTANCE_SYSFS)
            .ok()?
            .trim()
            .parse()
            .ok()?;
        if mm >= 0 {
            sum += mm;
            count += 1;
        }
        thread::sleep(Duration::from_millis(60));
    }
    if count == 0 {
        return None;
    }
    Some(round1(sum as f64 / count as f64 / 10.0))
}

/// CPU-Temperatur in °C, sofern das Board eine thermal_zone besitzt.
fn read_cpu_temp() -> Option<f64> {
    let milli: f64 = fs::read_to_string(CPU_TEMP_SYSFS)
        .ok()?
        .trim()
        .parse()
        .ok()?;
    Some(round1(milli / 1000.0))
}

fn main() -> Result<(), Box<dyn Error>> {
    let config = Config::load(CONF_PATH)?;

    // mqtts:// wählt automatisch TLS; Zugangsdaten liegen im Userinfo-Teil.
    let url = format!(
        "mqtts://{}:{}@{}:{}?client_id={}",
        config.user, config.pass, config.host, config.port, CLIENT_ID
    );
    let mut options = MqttOptions::parse_url(url)?;
    // Kürzeres Keep-Alive: der Broker erkennt einen Ausfall des Boards nach
    // etwa dem 1,5-fachen (~45 s) und veröffentlicht dann das Testament.
    options.set_keep_alive(Duration::from_secs(30));
    // Testament (Last Will): Bricht die Verbindung unerwartet ab, setzt der
    // Broker sensori/status automatisch auf "offline" (retained).
    options.set_last_will(LastWill::new(
        STATUS_TOPIC,
        "offline".as_bytes(),
        QoS::AtLeastOnce,
        true,
    ));

    let (client, mut connection) = Client::new(options, 10);

    // Zeitstempel (ms) des letzten MQTT-Lebenszeichens, geteilt mit dem
    // Verbindungs-Thread. Jedes erfolgreiche Eventloop-Ereignis – auch der
    // Keep-Alive-Ping – frischt ihn auf; der Watchdog im Hauptthread liest ihn.
    let last_mqtt_ok = Arc::new(AtomicU64::new(now_ms() as u64));

    // Der Verbindungs-Eventloop muss laufend abgepumpt werden, sonst blockiert
    // publish(). Wir treiben ihn in einem eigenen Thread: jedes Ok ist ein
    // Lebenszeichen, bei Fehlern bleibt der Zeitstempel stehen und der Watchdog
    // greift.
    let last_ok_writer = Arc::clone(&last_mqtt_ok);
    thread::spawn(move || {
        for event in connection.iter() {
            match event {
                Ok(_) => last_ok_writer.store(now_ms() as u64, Ordering::Relaxed),
                Err(err) => {
                    eprintln!("[sensor-mqtt] MQTT-Verbindung: {err}");
                    thread::sleep(Duration::from_secs(1));
                }
            }
        }
    });

    // Nach dem Verbinden sofort "online" melden (retained), damit auch neu
    // ladende Web-Clients den aktuellen Status kennen.
    if let Err(err) = client.publish(STATUS_TOPIC, QoS::AtLeastOnce, true, "online".as_bytes()) {
        eprintln!("[sensor-mqtt] Status 'online' konnte nicht gesendet werden: {err}");
    }

    let mut aht20 = LinuxI2CDevice::new(I2C_DEV, AHT20_ADDR)?;
    println!(
        "[sensor-mqtt] v{} verbunden, publiziere alle {}s auf {TOPIC}",
        env!("CARGO_PKG_VERSION"),
        INTERVAL.as_secs()
    );

    loop {
        // Watchdog: Ist die MQTT-Verbindung zu lange ohne Lebenszeichen, wird in
        // den sicheren Zustand zurückgesetzt = kontrollierter Prozess-Neustart
        // durch systemd (Restart=on-failure). Der Neustart baut TLS-Verbindung
        // und Client-Zustand frisch auf, statt mit einer hängenden Verbindung
        // stille, veraltete Daten weiterzuführen.
        let now = now_ms() as u64;
        if watchdog_expired(last_mqtt_ok.load(Ordering::Relaxed), now, WATCHDOG_TIMEOUT) {
            let stumm_s = now.saturating_sub(last_mqtt_ok.load(Ordering::Relaxed)) / 1000;
            eprintln!(
                "[watchdog] MQTT seit {stumm_s}s ohne Lebenszeichen (Timeout {}s) – \
                 Reset in sicheren Zustand via Prozess-Neustart. ts={now}",
                WATCHDOG_TIMEOUT.as_secs()
            );
            std::process::exit(1);
        }

        let (temp, humidity) = match read_aht20(&mut aht20) {
            Ok((t, h)) => (Some(t), Some(h)),
            Err(err) => {
                eprintln!("[sensor-mqtt] AHT20-Lesefehler: {err}");
                (None, None)
            }
        };

        let reading = Reading {
            temp,
            humidity,
            distance: read_distance(),
            cpu_temp: read_cpu_temp(),
            status: if temp.is_some() { "ok" } else { "error" },
            ts: now_ms(),
        };

        let payload = serde_json::to_vec(&reading)?;
        if let Err(err) = client.publish(TOPIC, QoS::AtMostOnce, true, payload) {
            eprintln!("[sensor-mqtt] Publish fehlgeschlagen: {err}");
        }

        thread::sleep(INTERVAL);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round1_rundet_auf_eine_nachkommastelle() {
        assert_eq!(round1(24.567), 24.6);
        assert_eq!(round1(2.44), 2.4);
        assert_eq!(round1(-0.05), -0.1);
        assert_eq!(round1(50.0), 50.0);
    }

    #[test]
    fn aht20_convert_halbskala_ergibt_50grad_50prozent() {
        // Feuchte-Rohwert = Temperatur-Rohwert = 0x80000 (halbe Skala, 2^19).
        // Erwartet: 200 * 0,5 - 50 = 50,0 °C und 100 * 0,5 = 50,0 %.
        let buf = [0x00, 0x80, 0x00, 0x08, 0x00, 0x00, 0x00];
        let (temp, humidity) = aht20_convert(&buf);
        assert_eq!(temp, 50.0);
        assert_eq!(humidity, 50.0);
    }

    #[test]
    fn aht20_convert_nullwerte_ergeben_minus50grad() {
        // Alle Rohbits 0: Temperatur am unteren Anschlag (-50 °C), Feuchte 0 %.
        let buf = [0u8; 7];
        let (temp, humidity) = aht20_convert(&buf);
        assert_eq!(temp, -50.0);
        assert_eq!(humidity, 0.0);
    }

    #[test]
    fn watchdog_greift_erst_nach_ablauf_der_frist() {
        let timeout = Duration::from_secs(90);
        // Frisches Lebenszeichen bei t=1000 ms.
        let last_ok = 1_000u64;
        // Kurz davor: nicht abgelaufen.
        assert!(!watchdog_expired(last_ok, 1_000 + 89_999, timeout));
        // Genau auf der Grenze: abgelaufen.
        assert!(watchdog_expired(last_ok, 1_000 + 90_000, timeout));
        // Deutlich darüber: abgelaufen.
        assert!(watchdog_expired(last_ok, 1_000 + 200_000, timeout));
    }

    #[test]
    fn watchdog_vertraegt_rueckwaerts_springende_uhr() {
        // now < last_ok (z. B. NTP-Korrektur): saturating_sub -> 0, nicht abgelaufen.
        assert!(!watchdog_expired(5_000, 4_000, Duration::from_secs(90)));
    }

    #[test]
    fn reading_json_hat_die_vom_dashboard_erwarteten_felder() {
        let reading = Reading {
            temp: Some(21.5),
            humidity: Some(48.0),
            distance: None,
            cpu_temp: Some(42.1),
            status: "ok",
            ts: 1_700_000_000_000,
        };
        let json = serde_json::to_string(&reading).unwrap();
        // Feldnamen müssen exakt stimmen, sonst zeigt die Weboberfläche nichts an.
        assert!(json.contains("\"temp\":21.5"));
        assert!(json.contains("\"humidity\":48.0"));
        assert!(json.contains("\"distance\":null"));
        assert!(json.contains("\"status\":\"ok\""));
    }
}
