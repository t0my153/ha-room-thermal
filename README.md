# Raum-Thermik (room_thermal)

Home-Assistant-Custom-Integration, die pro Raum Aufwärm- und Abkühlverhalten
lernt, laufend aktualisiert und als Sensoren/Variablen für Automationen
bereitstellt.

Die Integration arbeitet in dieser Version im **Shadow-Mode**: Sie liest
Raumtemperatur, Sollwert und optional den Ventilstatus und schreibt selbst
keine Heizungs-, Thermostat- oder Kessel-Entitäten.

## Funktionen

- Phasenerkennung pro Raum: heizt / kühlt / hält
- Aufheizrate und Abkühlrate in K/h mit exponentieller Glättung
- Abkühl-Zeitkonstante τ in Stunden
- Außentemperatur-Bins (<0, 0–5, 5–10, ≥10 °C)
- Restzeit bis Ziel und **Vorlaufzeit** (Restzeit + Sicherheitszuschlag)
- Abkühlzeit bis Absenkziel
- Letzte Aufwärmdauer und letzte Abkühldauer je 1 K
- Lernvertrauen in Prozent
- Persistenz der Lernwerte über Neustarts
- Einrichtungsassistent (Haus-Einstellungen + Räume) und Diagnose-Download
- **Bias-Modus** für langsame Raumfühler (z. B. stündlich meldende Sensoren):
  schneller TRV-Wert liefert die Dynamik, langsamer Fühler korrigiert den
  Mittelwert

## Sensoren je Raum

Beispiel mit Raumslug `room1`:

| Sensor | Entity-ID (Beispiel) | Bedeutung |
|---|---|---|
| Status | `sensor.room1_status` | heating / cooling / holding / unknown |
| Raumtemperatur | `sensor.room1_raumtemperatur` | genutzte Ist-Temperatur inkl. Offset |
| Aufheizrate | `sensor.room1_aufheizrate` | gelernt, K/h |
| Abkühlrate | `sensor.room1_abkuehlrate` | gelernt, K/h |
| Zeitkonstante | `sensor.room1_zeitkonstante_abkuehlung` | τ in h |
| Restzeit bis Ziel | `sensor.room1_restzeit_bis_ziel` | min |
| Vorlaufzeit | `sensor.room1_vorlaufzeit` | min |
| Abkühlzeit bis Absenkziel | `sensor.room1_abkuehlzeit_bis_absenkziel` | min |
| Letzte Aufwärmdauer | `sensor.room1_letzte_aufwaermdauer` | min |
| Letzte Abkühldauer je 1 K | `sensor.room1_letzte_abkuehldauer_je_1_k` | min |
| Lernvertrauen | `sensor.room1_lernvertrauen` | % |
| Fühler-Korrektur | `sensor.room1_fuehler_korrektur_mittelwert` | K (nur Bias-Modus) |

Alle Sensoren führen Attribute mit Ziel, Absenkziel, Außentemperatur,
Außentemperatur-Bin, Phase und Anzahl der Lernproben.

## Als Variable nutzen

```jinja
{# Vorlaufzeit eines Raums in Minuten #}
{{ states('sensor.room1_vorlaufzeit') | float(0) }}
```

```jinja
{# Beispiel: Ist es Zeit, mit dem Vorheizen zu beginnen? #}
{% set lead = states('sensor.room1_vorlaufzeit') | float(999) %}
{% set bis_ziel = (as_timestamp(ziel_zeitpunkt) - as_timestamp(now())) / 60 %}
{{ bis_ziel <= lead }}
```

## Einrichtung

1. Integration über HACS/Marketplace als Custom Repository installieren oder
   den Ordner `custom_components/room_thermal` nach
   `/config/custom_components/room_thermal` kopieren.
2. Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → Integration hinzufügen →
   **Raum-Thermik (Lernende Heizzeiten)**.
4. Zuerst **Haus / Aussentemperatur** anlegen:
   - Außentemperatur-Sensor
   - Sicherheitszuschlag für die Vorlaufzeit in Minuten (Standard 10)
5. Danach je Raum **Raum hinzufügen**:
   - Raumname
   - Klima-Entitäten (Pflicht; mehrere TRVs pro Raum möglich)
   - Raumtemperatur-Sensor (optional)
   - Zieltemperatur-Helfer (optional; sonst aktueller Sollwert)
   - Absenkziel-Helfer (optional; sonst Ziel − 2 K)
   - Ventilpositions-Sensoren (optional; mehrere möglich)
   - **Bias-Modus** (für langsame Raumfühler)
   - Maximales Alter des Raumfühlers für Direktnutzung (Minuten)
   - Temperatur-Offset in K

Ohne Raumfühler wird der Mittelwert von `current_temperature` der Klima-Entitäten genutzt. Bei mehreren TRVs in einem Raum (z. B. Raeume mit zwei Heizkoerpern) reicht ein Raum-Eintrag mit beiden Klima-Entitäten; ein gemeinsamer Raumfühler genügt. Im
Direktmodus wird ein externer Fühler nur akzeptiert, wenn er jünger als das
konfigurierte Maximalalter ist. Im Bias-Modus liefert der TRV-Wert die schnelle
Dynamik und der langsame Fühler korrigiert per EWMA den Mittelwert; neue
Fühlerwerte werden einmalig übernommen.

Ziel-Helfer weglassen = aktueller Sollwert der Klima-Entity. Eco-Helfer
weglassen = Absenkziel = Ziel − 2 K (mindestens 7 °C).

## Historie / Backfill
- Beim ersten Einrichten eines Raums liest die Integration automatisch vorhandene **InfluxDB-Historie** ein (konfigurierbare Tage, 0 = aus).
- Voraussetzung: InfluxDB-Zugang ist in den Haus-Optionen hinterlegt (URL, DB, User, Passwort).
- Es werden nur Abschnitte gelernt, in denen **alle** benoetigten Referenzdaten fuer denselben Zeitraum vorliegen: Raumtemperatur (max. Alter konfigurierbar), Zieltemperatur, Heizsignal/Ventil und Aussentemperatur. Luecken durch schlechten Empfang werden uebersprungen und brechen die Zeitreihe.
- Manuell nachladen: Service `room_thermal.backfill_history` (optional Raum, Tage, `reset`).

## Grenzen

- Keine Steuerung, keine Schreibzugriffe auf Heizungsentitäten.
- Keine Fenstererkennung; Temperatursprünge > 1,5 K in < 15 min werden
  verworfen.
- Keine Wetterprognose; Außentemperatur-Bins statt Modell.
- Bias-Modus ersetzt keinen schnellen Raumfühler; er korrigiert nur den
  Mittelwert.

## Entwicklung

```bash
python3 tests/test_model.py
python3 -m py_compile custom_components/room_thermal/*.py
```

Projektstruktur:

```
custom_components/room_thermal/   Integration
tests/test_model.py               Offline-Tests des Lernmodells
lovelace/room_thermal_view.yaml   Beispiel-Dashboard
```

## Lizenz

MIT – siehe `LICENSE`.
