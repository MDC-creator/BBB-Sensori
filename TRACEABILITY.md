# Anforderungs-Nachverfolgung (Traceability)

Diese Tabelle verknüpft jede sicherheits- bzw. zuverlässigkeitsrelevante
Anforderung mit ihrer Umsetzung im Code, dem zugehörigen automatisierten Test
und dem aktuellen Stand. Sie zeigt, dass die zentralen Zusagen des Systems nicht
nur implementiert, sondern auch überprüfbar sind.

**Status:** ✅ erfüllt (implementiert + automatisch getestet) · 🔷 demonstriert
(umgesetzt, aber bewusst nicht scharfgeschaltet / nur integrativ geprüft) ·
🕓 geplant.

Testnamen beziehen sich auf die `#[cfg(test)]`-Module der jeweiligen Crate
(`cargo test`).

| # | Anforderung | Umsetzung | Test | Status |
|---|---|---|---|---|
| R1 | Ein OTA-Update muss vor dem Einspielen die Integrität des Binaries prüfen. | `ota-rs`: `verify(expected_hash, bytes)` (SHA-256, case-/whitespace-robust) | `verify_akzeptiert_passenden_hash`, `verify_ist_robust_gegen_grossschreibung_und_leerzeichen`, `verify_lehnt_falschen_hash_ab` | ✅ |
| R2 | Ein leeres oder unvollständiges Binary darf nie eingespielt werden. | `ota-rs`: `VerifyError::EmptyPayload` / `EmptyExpected` in `verify` | `verify_lehnt_leeres_binary_ab`, `verify_lehnt_leeren_erwarteten_hash_ab` | ✅ |
| R3 | Kommt der Dienst nach dem Update nicht hoch, muss automatisch zurückgerollt werden. | `ota-rs`: `should_rollback(health)` + Sicherung/`rename`-Rücktausch in `main` | `should_rollback_nur_bei_inaktivem_dienst` (Entscheidung); Rücktausch integrativ auf dem Board geprüft | ✅ |
| R4 | Nur eine tatsächlich neuere Release-Version wird eingespielt. | `ota-rs`: Tag-Vergleich `release.tag_name == current` in `main` | Integrativ (GitLab-Release-Lauf) | 🔷 |
| R5 | Ein Verbindungsverlust zum MQTT-Broker muss erkannt und in einen sicheren Zustand überführt werden. | `daemon-rs`: `watchdog_expired(...)` + kontrollierter Prozess-Neustart (systemd `Restart=on-failure`) | `watchdog_greift_erst_nach_ablauf_der_frist`, `watchdog_vertraegt_rueckwaerts_springende_uhr` | ✅ |
| R6 | Ein Ausfall des Boards muss für die Cloud-Seite sichtbar werden. | `daemon-rs`: MQTT Last Will (`sensori/status` = `offline`, retained) | Integrativ (Broker-seitig auf dem Board geprüft) | 🔷 |
| R7 | Die AHT20-Rohwerte müssen korrekt in °C und % umgerechnet werden. | `daemon-rs`: reine Funktion `aht20_convert(&[u8;7])` | `aht20_convert_halbskala_ergibt_50grad_50prozent`, `aht20_convert_nullwerte_ergeben_minus50grad` | ✅ |
| R8 | Die JSON-Feldnamen der Telemetrie müssen stabil bleiben (Dashboard-Kontrakt). | `daemon-rs`: `#[derive(Serialize)] struct Reading` | `reading_json_hat_die_vom_dashboard_erwarteten_felder` | ✅ |
| R9 | Die C-Anteile (Kernel-Treiber, PRU-Firmware) müssen frei von statisch erkennbaren Fehlern sein. | `cppcheck --enable=all --error-exitcode=1` mit begründeter Ausnahmeliste | CI-Job `cppcheck` (`.github/workflows/ci.yml`, `.cppcheck-suppressions`) | ✅ |
| R10 | Regressionen in den Rust-Diensten müssen automatisch erkannt werden. | `cargo fmt`/`clippy -D warnings`/`cargo test` bei jedem Push und PR | CI-Job `rust` (`.github/workflows/ci.yml`); zusätzlich GitLab-CI | ✅ |
| R11 | Das Board darf nur ein signiertes, unverändertes Kernel-Image booten. | `secureboot/`: signiertes FIT-Image (RSA-2048), Manipulationsnachweis | `secureboot/verify_fit.sh` (lokal); On-Board-Erzwingung dokumentiert, GP-Silizium | 🔷 |
| R12 | Zugangsdaten dürfen nicht im Repository liegen. | `.gitignore` (`mqtt.conf`, `*.pem`, `*.key`, …); Secrets nur auf dem Board unter `/etc/siesg/` | Manuell geprüft (Sicherheits-Scan) | ✅ |

## Ausblick

- 🕓 R4/R6: die integrativ geprüften Pfade zusätzlich als Integrationstests
  automatisieren (Broker-Mock bzw. Release-Fixture).
- 🕓 R11: Verified Boot auf dem Board scharfschalten (U-Boot mit
  `CONFIG_FIT_SIGNATURE`, zuerst über microSD).
