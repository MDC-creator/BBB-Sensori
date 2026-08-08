//! OTA-Updater für den Rust-Sensor-Dienst.
//!
//! Prüft das jüngste GitLab-Release, lädt bei einer neuen Version das Binary
//! samt SHA256-Summe, verifiziert es, tauscht es atomar aus und startet den
//! Dienst neu. Kommt der Dienst nicht sauber hoch, wird die alte Version
//! zurückgerollt. Läuft als root über einen systemd-Timer.

use std::error::Error;
use std::fmt;
use std::fs;
use std::io::Read;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::Command;
use std::thread;
use std::time::Duration;

use serde::Deserialize;
use sha2::{Digest, Sha256};

const CONF_PATH: &str = "/etc/siesg/gitlab.conf";
const TARGET: &str = "/usr/local/bin/sensor-mqtt";
const VERSION_FILE: &str = "/var/lib/siesg/sensor-mqtt.version";
const SERVICE: &str = "siesg-sensor-rs";

/// Name der Asset-Links im GitLab-Release.
const ASSET_BIN: &str = "sensor-mqtt";
const ASSET_SHA: &str = "sensor-mqtt.sha256";

/// Zugangsdaten und Ziel aus `key=value`-Konfiguration.
struct Config {
    api: String,
    project: String,
    token: String,
}

impl Config {
    fn load(path: &str) -> Result<Self, Box<dyn Error>> {
        let mut api = String::from("https://gitlab.com");
        let mut project = String::new();
        let mut token = String::new();

        for line in fs::read_to_string(path)?.lines() {
            let line = line.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let Some((key, value)) = line.split_once('=') else {
                continue;
            };
            match key.trim() {
                "api" => api = value.trim().trim_end_matches('/').to_owned(),
                "project" => project = value.trim().to_owned(),
                "token" => token = value.trim().to_owned(),
                _ => {}
            }
        }

        if project.is_empty() || token.is_empty() {
            return Err("project oder token fehlt in der Konfiguration".into());
        }
        Ok(Config {
            api,
            project,
            token,
        })
    }
}

/// Ausschnitt der GitLab-Release-Antwort, den wir brauchen.
#[derive(Deserialize)]
struct Release {
    tag_name: String,
    assets: Assets,
}

#[derive(Deserialize)]
struct Assets {
    links: Vec<AssetLink>,
}

#[derive(Deserialize)]
struct AssetLink {
    name: String,
    url: String,
    direct_asset_url: Option<String>,
}

impl Assets {
    /// URL des Assets mit diesem Namen (bevorzugt die direkte Asset-URL).
    fn url_of(&self, name: &str) -> Option<&str> {
        self.links
            .iter()
            .find(|l| l.name == name)
            .map(|l| l.direct_asset_url.as_deref().unwrap_or(&l.url))
    }
}

fn log(msg: &str) {
    println!("[ota-update] {msg}");
}

/// HTTP-GET mit Token-Header, Antwort als Bytes.
fn fetch(url: &str, token: &str) -> Result<Vec<u8>, Box<dyn Error>> {
    let resp = ureq::get(url).set("PRIVATE-TOKEN", token).call()?;
    let mut buf = Vec::new();
    resp.into_reader().read_to_end(&mut buf)?;
    Ok(buf)
}

/// Erwarteten Hash aus einer `sha256sum`-Datei lesen.
///
/// Format ist `"<hex>  <dateiname>"`; uns interessiert nur das erste Feld,
/// normalisiert auf Kleinbuchstaben. `None`, wenn die Datei leer ist.
fn parse_expected_sha(text: &str) -> Option<String> {
    text.split_whitespace().next().map(|s| s.to_lowercase())
}

/// SHA256 als Hex-String.
fn sha256_hex(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    hasher
        .finalize()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

/// Fehlerfälle der Integritätsprüfung eines heruntergeladenen Binaries.
#[derive(Debug, PartialEq, Eq)]
enum VerifyError {
    /// Die SHA256-Datei enthielt keinen Hash.
    EmptyExpected,
    /// Es wurden keine Daten geliefert – ein leeres Binary ist nie ein
    /// gültiges Update und wird abgelehnt, auch wenn die Summe rechnerisch passt.
    EmptyPayload,
    /// Erwartete und berechnete Summe weichen ab.
    Mismatch { expected: String, actual: String },
}

impl fmt::Display for VerifyError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            VerifyError::EmptyExpected => write!(f, "SHA256-Datei enthält keinen Hash"),
            VerifyError::EmptyPayload => write!(f, "heruntergeladenes Binary ist leer"),
            VerifyError::Mismatch { expected, actual } => {
                write!(
                    f,
                    "SHA256 stimmt nicht (erwartet {expected}, berechnet {actual})"
                )
            }
        }
    }
}

impl Error for VerifyError {}

/// Prüft die Integrität der geladenen Bytes gegen den erwarteten Hash.
///
/// Reine Entscheidung ohne Hardware, Dateisystem oder Netzwerk: gleiche Eingabe
/// ergibt immer dieselbe Ausgabe, daher unter `#[test]` prüfbar. Der Vergleich
/// ist gegenüber Groß-/Kleinschreibung und umgebenden Leerzeichen robust.
fn verify(expected_hash: &str, actual_bytes: &[u8]) -> Result<(), VerifyError> {
    let expected = expected_hash.trim().to_lowercase();
    if expected.is_empty() {
        return Err(VerifyError::EmptyExpected);
    }
    if actual_bytes.is_empty() {
        return Err(VerifyError::EmptyPayload);
    }
    let actual = sha256_hex(actual_bytes);
    if actual != expected {
        return Err(VerifyError::Mismatch { expected, actual });
    }
    Ok(())
}

/// Ergebnis des Gesundheits-Checks, nachdem der Dienst neu gestartet wurde.
#[derive(Debug, PartialEq, Eq, Clone, Copy)]
enum Health {
    /// Dienst läuft nach dem Neustart.
    Active,
    /// Dienst kommt nicht sauber hoch.
    Inactive,
}

/// Entscheidet allein anhand des Gesundheits-Checks, ob auf die gesicherte
/// Version zurückgerollt wird. Reine Funktion – vom `systemctl`-Aufruf getrennt,
/// damit die Entscheidung ohne laufenden Dienst testbar bleibt.
fn should_rollback(health: Health) -> bool {
    health == Health::Inactive
}

/// Momentan installierte Version (Tag), oder "keine".
fn current_version() -> String {
    fs::read_to_string(VERSION_FILE)
        .map(|s| s.trim().to_owned())
        .unwrap_or_else(|_| "keine".to_owned())
}

/// systemctl-Aktion ausführen.
fn systemctl(action: &str) -> Result<(), Box<dyn Error>> {
    let status = Command::new("systemctl")
        .arg(action)
        .arg(SERVICE)
        .status()?;
    if !status.success() {
        return Err(format!("systemctl {action} {SERVICE} fehlgeschlagen").into());
    }
    Ok(())
}

fn service_is_active() -> bool {
    Command::new("systemctl")
        .arg("is-active")
        .arg("--quiet")
        .arg(SERVICE)
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

fn main() -> Result<(), Box<dyn Error>> {
    let cfg = Config::load(CONF_PATH)?;

    // 1. Jüngstes Release abfragen. Die Liste ist nach Datum absteigend
    //    sortiert – wir nehmen das erste Element. (Der permalink/latest-Endpunkt
    //    antwortet mit einer Weiterleitung, bei der der Token-Header verloren
    //    gehen könnte; die Liste liefert das JSON direkt.)
    let url = format!(
        "{}/api/v4/projects/{}/releases?per_page=1",
        cfg.api, cfg.project
    );
    let body = fetch(&url, &cfg.token)?;
    let release: Release = serde_json::from_slice::<Vec<Release>>(&body)?
        .into_iter()
        .next()
        .ok_or("kein Release im Projekt gefunden")?;

    let current = current_version();
    log(&format!(
        "installiert: {current} · verfügbar: {}",
        release.tag_name
    ));
    if release.tag_name == current {
        log("bereits aktuell, nichts zu tun");
        return Ok(());
    }

    // 2. Asset-URLs suchen.
    let bin_url = release
        .assets
        .url_of(ASSET_BIN)
        .ok_or("Binary-Asset im Release nicht gefunden")?
        .to_owned();
    let sha_url = release
        .assets
        .url_of(ASSET_SHA)
        .ok_or("SHA256-Asset im Release nicht gefunden")?
        .to_owned();

    // 3. Herunterladen und Prüfsumme vergleichen.
    log("lade neues Binary …");
    let new_bin = fetch(&bin_url, &cfg.token)?;
    let sha_text = String::from_utf8(fetch(&sha_url, &cfg.token)?)?;
    let expected = parse_expected_sha(&sha_text).unwrap_or_default();
    verify(&expected, &new_bin)?;
    log("SHA256 verifiziert");

    // 4. Atomarer Tausch: erst in temporäre Datei im Zielverzeichnis schreiben,
    //    ausführbar machen, dann umbenennen. Vorher die alte Version sichern.
    let tmp = format!("{TARGET}.new");
    let backup = format!("{TARGET}.bak");
    fs::write(&tmp, &new_bin)?;
    fs::set_permissions(&tmp, fs::Permissions::from_mode(0o755))?;
    if Path::new(TARGET).exists() {
        fs::rename(TARGET, &backup)?;
    }
    fs::rename(&tmp, TARGET)?;
    log("neues Binary installiert, starte Dienst neu …");

    // 5. Dienst neu starten und Gesundheit prüfen.
    systemctl("restart")?;
    thread::sleep(Duration::from_secs(5));
    let health = if service_is_active() {
        Health::Active
    } else {
        Health::Inactive
    };

    // 6. Rollback auf die gesicherte Version, falls der Dienst nicht hochkam.
    if should_rollback(health) {
        log("Dienst kommt nicht hoch – Rollback");
        if Path::new(&backup).exists() {
            fs::rename(&backup, TARGET)?;
            systemctl("restart")?;
        }
        return Err("Update fehlgeschlagen, alte Version wiederhergestellt".into());
    }

    // Erfolg: Version festhalten, Backup aufräumen.
    if let Some(dir) = Path::new(VERSION_FILE).parent() {
        fs::create_dir_all(dir)?;
    }
    fs::write(VERSION_FILE, &release.tag_name)?;
    let _ = fs::remove_file(&backup);
    log(&format!("Update auf {} erfolgreich", release.tag_name));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha256_hex_stimmt_mit_bekannten_vektoren() {
        // NIST-Testvektoren.
        assert_eq!(
            sha256_hex(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
        assert_eq!(
            sha256_hex(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }

    #[test]
    fn parse_expected_sha_nimmt_nur_das_erste_feld_klein() {
        // sha256sum-Zeile mit Großbuchstaben und Dateinamen dahinter.
        let line = "ABC123  sensor-mqtt\n";
        assert_eq!(parse_expected_sha(line).as_deref(), Some("abc123"));
    }

    #[test]
    fn parse_expected_sha_leere_datei_ist_none() {
        assert_eq!(parse_expected_sha("   \n"), None);
    }

    #[test]
    fn verify_akzeptiert_passenden_hash() {
        // Korrekter SHA256 von b"abc".
        let hash = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
        assert_eq!(verify(hash, b"abc"), Ok(()));
    }

    #[test]
    fn verify_ist_robust_gegen_grossschreibung_und_leerzeichen() {
        // Gleicher Hash in Großbuchstaben, mit umgebenden Leerzeichen/Zeilenumbruch.
        let hash = "  BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD\n";
        assert_eq!(verify(hash, b"abc"), Ok(()));
    }

    #[test]
    fn verify_lehnt_falschen_hash_ab() {
        let expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
        match verify(expected, b"abcd") {
            Err(VerifyError::Mismatch {
                expected: e,
                actual,
            }) => {
                assert_eq!(e, expected);
                assert_ne!(actual, expected);
            }
            other => panic!("erwartet Mismatch, war {other:?}"),
        }
    }

    #[test]
    fn verify_lehnt_leeren_erwarteten_hash_ab() {
        // Leere SHA256-Datei -> parse liefert "" -> EmptyExpected.
        assert_eq!(verify("", b"abc"), Err(VerifyError::EmptyExpected));
        assert_eq!(verify("   \n", b"abc"), Err(VerifyError::EmptyExpected));
    }

    #[test]
    fn verify_lehnt_leeres_binary_ab() {
        // Der SHA256 des leeren Strings ist bekannt; trotz rechnerisch passender
        // Summe muss ein leeres Binary als ungültiges Update abgelehnt werden.
        let empty_hash = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";
        assert_eq!(verify(empty_hash, b""), Err(VerifyError::EmptyPayload));
    }

    #[test]
    fn should_rollback_nur_bei_inaktivem_dienst() {
        assert!(should_rollback(Health::Inactive));
        assert!(!should_rollback(Health::Active));
    }

    #[test]
    fn url_of_bevorzugt_die_direkte_asset_url() {
        let assets = Assets {
            links: vec![
                AssetLink {
                    name: "sensor-mqtt".to_owned(),
                    url: "https://gitlab.com/api/link".to_owned(),
                    direct_asset_url: Some("https://gitlab.com/direct/bin".to_owned()),
                },
                AssetLink {
                    name: "sensor-mqtt.sha256".to_owned(),
                    url: "https://gitlab.com/api/sha".to_owned(),
                    direct_asset_url: None,
                },
            ],
        };
        // direct_asset_url gewinnt, wenn vorhanden …
        assert_eq!(
            assets.url_of("sensor-mqtt"),
            Some("https://gitlab.com/direct/bin")
        );
        // … sonst Rückfall auf url.
        assert_eq!(
            assets.url_of("sensor-mqtt.sha256"),
            Some("https://gitlab.com/api/sha")
        );
        // Unbekanntes Asset -> None.
        assert_eq!(assets.url_of("fehlt"), None);
    }
}
