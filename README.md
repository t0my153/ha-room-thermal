# Raum-Thermik (room_thermal)

Home-Assistant-Custom-Integration, die pro Raum Aufwärm- und Abkühlverhalten
lernt, laufend aktualisiert und als Sensoren/Variablen für Automationen
bereitstellt.

Standardmäßig arbeitet die Integration im **Shadow-Mode**: Sie liest
Raumtemperatur, Sollwert und optional den Ventilstatus und schreibt keine
Heizungsentitäten. Ab v0.6.0 kann die TRV-Steuerung pro Raum über den Switch
**Steuerung** eingeschaltet werden (siehe Abschnitt „Steuerung (v0.6.0)“).
Ab v1.0.0 ist die Integration als **Vollübernahme** freigegeben: OG-Raum-Sollwerte,
Kessel und Pumpe kommen aus room_thermal, die aktiven Schalter bleiben ab Werk
aus und werden operativ eingeschaltet (siehe Abschnitt „Vollübernahme (v1.0.0)“).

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
- **Zeitplan und Vorheizen** (ab v0.6.0): Komfortfenster Werktag/Wochenende,
  automatischer Vorlauf auf Basis der gelernten Aufheizrate
- **Optionale TRV-Steuerung** (ab v0.6.0, Standard aus): schreibt Sollwerte
  über ein konfigurierbares Skript; Kessel/Hausbedarf bleiben außen vor
- **Kindersicherung** (ab v0.7.1): schaltet die Child-Lock-Schalter der
  konfigurierten TRVs beim Setup ein und reagiert ereignisgesteuert, wenn ein
  Child Lock auf `off` wechselt – ohne Timer oder Polling
- **Custom-UI-Karte** (ab v0.8.0): eigenes Thermostat-Widget ohne natives
  Home-Assistant-Thermostat (IST, SOLL, Ventil %, ±1 °C, Boost-Restzeit)
- **Anlagenmodell read-only** (ab v0.10.0): berechnet erwarteten Kesselmodus/
  -sollwert und Pumpenzustand aus Raum-Heizbedarf, Warmwasser und Vorlauf und
  vergleicht sie nur lesend mit dem Ist-Zustand
- **Anlagenregelung opt-in** (ab v0.11.0): Haus-Schalter `Anlage Steuerung`
  (Standard aus) schreibt Kessel und Pumpe nach dem Anlagenmodell; pausiert
  dabei die beiden Legacy-Automationen und stellt sie beim Ausschalten wieder
  her. Zusatzschalter `Anlage manuell` pausiert die Regelung ohne
  Automations-Rückgabe. Safety, Frostschutz und Mindestzeiten bleiben aktiv.
- **Vollübernahme** (ab v1.0.0): OG-Raum-Sollwerte und Kessel/Pumpe kommen aus
  room_thermal; Legacy-Automationen werden bei aktivem Schalter pausiert und
  bleiben Rollback; EG bleibt passiv; Warmwasser und Heizkurve werden nie
  geschrieben. Die aktive Steuerung bleibt standardmäßig aus und wird operativ
  eingeschaltet.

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

## Custom-UI-Karte (v0.8.0)

`custom_components/room_thermal/frontend/room_thermal_card.js` ist eine eigenständige Lovelace-Card ohne
externe Abhängigkeiten. Sie ersetzt die nativen `thermostat`-Karten im
Dashboard. Anzeige: IST, SOLL, Ventilstellung in %, Boost-Restzeit (wenn
aktiv) und Buttons für ±1 °C.

Die Integration registriert die Karte beim Start selbst als
**JavaScript-Modul**-Ressource (`/room_thermal/room_thermal_card.js?v=1.3.3`)
und hängt sie automatisch an das Frontend an. Eine manuelle Kopie nach
`/local` oder eine Inline-Ressource im Dashboard ist nicht mehr nötig.

Kartenbeispiel:

```yaml
- type: custom:room-thermal-card
  entity: climate.bad_thermik
  name: Bad
  valve_entities:
    - sensor.heizkorper_badezimmer_position
```

`valve_entities` ist optional (eine Entity oder Liste); fehlt sie, liest die
Karte `valve_position` aus den Attributen der Klima-Entity. Ist beides nicht
vorhanden, zeigt sie „–“. Ohne `step` beträgt der Schritt 1 °C. Die Boost-
Restzeit erscheint zusätzlich im Raumblock; die Anzeige oben bleibt bestehen.

## Haus-Karte (v1.1.1)

Dieselbe Datei `custom_components/room_thermal/frontend/room_thermal_card.js` enthält zusätzlich die Card
`custom:room-thermal-house-card` (keine neue Ressource nötig). Sie zeigt den
aktuellen `haus_modus`, den aus dem Kalender gewünschten Modus inklusive
Quelle und Fallback, `calendar_ok`, einen blockierten Grund, pausierte
Automationen sowie Erwachsenen-/Kinder-Abwesenheit aus den `persons`-Attributen
des Abwesenheits-Sensors. Die nächsten 7 Tage erscheinen als Liste aus
`next_events` (Tag, Person/Notiz, lokalisierte Start-/Endzeit; aktive Einträge
hervorgehoben, leer als „keine Einträge“).

Der Schalter für die Kalender-Steuerung ruft ausschließlich
`switch.turn_on`/`switch.turn_off` auf. Beim Einschalten erscheint eine
Sicherheitsabfrage mit dem Hinweis, dass Raum-Thermik dann `input_select.haus_modus`
schreibt und die alte Zeitplan-Automation pausiert; Heizungs-Sollwerte werden
nicht verändert. Fehlende Entities oder Attribute werden abgefangen.

Kartenbeispiel (alle Entities optional, Defaults in Klammern):

```yaml
- type: custom:room-thermal-house-card
  name: Haus
  absence_entity: binary_sensor.raum_thermik_abwesenheit
  calendar_switch: switch.raum_thermik_kalender_steuerung
  house_mode_entity: input_select.haus_modus
```

## Kindersicherung (v0.7.1)

Für jede konfigurierte Klima-Entity wird über die Geräte-Registry der
zugehörige Child-Lock-Schalter (`switch.*_child_lock`, `Child lock`,
`Kindersicherung`) gesucht. Der Guard läuft einmal beim Setup und danach nur
bei State-Change-Events, die ein Child Lock auf `off` melden. Es gibt keinen
zusätzlichen Update-Timer und keinen Polling-Loop. Schlägt die Suche fehl,
bleibt das Setup unberührt.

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
   - Anlagenmodell (optional, Standardwerte passen zur bestehenden Anlage):
     Kessel-Klima-Entität, Vorlauf-Sensor, Warmwasser-Sensor, Pumpenschalter,
     Hydraulik-Sensor, Kessel-Sollwerte bei Bedarf/ohne Bedarf,
     Warmwasser-Schwelle sowie Ein/Aus-Schwellen der Pumpe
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
   - Komfortzeiten Werktag/Wochenende (HH:MM, Standard 00:00–24:00)
   - Vorheizen aktiv (Standard an)
   - Schreibskript (Standard `script.heizung_sollwert_setzen`)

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

## Steuerung (v0.6.0)

Die Integration kann pro Raum die OG-TRVs selbst steuern. Der Schreibweg ist
bewusst schmal: pro Entity wird bei Bedarf `climate.set_hvac_mode: heat`
(blockierend) und danach das konfigurierte Skript (Standard
`script.heizung_sollwert_setzen` mit `entity` und `target`) aufgerufen.
Kessel, Hausbedarf, EG/vTherm und der Haus-Modus bleiben bei den bestehenden
Automationen.

- **Schalter „Steuerung“** je Raum (Default aus). Ohne eingeschalteten Switch
  verhält sich die Integration wie v0.5.1 (Shadow-Mode).
- **Zielbildung**: Boost > manueller Komfort/Eco-Override > Urlaub (7 °C) >
  Komfortfenster bei `input_select.haus_modus = zuhause` > sonst Eco.
- **Zeitplan**: Komfortfenster Werktag und Wochenende (HH:MM, `24:00` als
  Ende erlaubt, Start == Ende = ganzer Tag; Fenster über Mitternacht werden
  unterstützt).
- **Vorheizen**: außerhalb des Fensters, wenn das Lernvertrauen ≥ 50 % ist und
  die Restzeit bis zum nächsten Fensterstart innerhalb der berechneten
  Vorlaufzeit liegt (`preheat_lead` aus Aufheizrate, Diff zum Komfortziel,
  Sicherheitszuschlag, gedeckelt durch `max_lead_min`). Dann gilt bereits das
  Komfortziel.
- **Health-Gate**: Bei Health `red` wird nicht geschrieben; gelb erlaubt
  Schreiben. `control_blocked` nennt den Grund (z. B. `health_red`,
  `write_script_missing`).
- **Schreibregeln**: nur bei `off`, fehlendem Sollwert oder Abweichung
  > 0,3 K; pro Entity mindestens 60 s Abstand; Ziel auf 7–25 °C begrenzt;
  Fehler werden in `control_last_message` protokolliert.
- **Service `room_thermal.set_schedule`**: setzt `weekday_start/end`,
  `weekend_start/end`, `preheat_enabled` und `write_script` in den
  Entry-Optionen; der Eintrag lädt danach neu.
- **Attribute** der Klima-Entität: `control_active`, `shadow_mode`,
  `control_target`, `comfort_window_active`, `preheat_active`,
  `next_comfort_start_min`.

## Anlagenmodell (v0.10.0)

Rein lesendes Modell ohne Service-Aufrufe und ohne Schreibzugriff auf
Heizungs-Entitäten:

- Erwarteter Kessel: bei Raum-Heizbedarf `auto` mit Bedarfs-Sollwert (21 °C);
  ohne Bedarf `auto` mit Leerlauf-Sollwert (15 °C), außer Warmwasser ist
  mindestens auf der Schwelle (48 °C) → `off`.
- Erwartete Pumpe: aus, wenn Hydraulik geschlossen; sonst ein oberhalb der
  Einschaltschwelle (29,9 °C), aus unterhalb der Ausschaltschwelle (29,0 °C);
  im Totband bleibt der Ist-Zustand (Hold) erhalten.
- Sensor `sensor.raum_thermik_anlagenmodell`: `ok` oder `abweichung` mit
  Attributen für Bedarf, Räume mit Heizbedarf/Boost, erwartete und tatsächliche
  Kessel-/Pumpenwerte, Hydraulik, Vorlauf, Warmwasser und Schwelle.
- Binary Sensor `binary_sensor.raum_thermik_anlagenabweichung` meldet
  Abweichungen; Aktualisierung ereignisgesteuert bei Zustandsänderungen der
  Anlagen-Entitäten und Heizbedarfs-Ereignissen, zusätzlich 5-min-Fallback.

## Anlagenregelung (v0.11.0, opt-in)

Die aktive Regelung ist standardmäßig aus. Solange der Haus-Schalter
`switch.raum_thermik_anlage_steuerung` aus ist, bleibt das Anlagenmodell rein
lesend und die bestehenden Kessel-/Pumpen-Automationen bleiben unverändert die
einzigen Schreiber.

- Beim Einschalten werden die beiden Legacy-Automationen nur pausiert, wenn
  sie tatsächlich `on` waren; diese Liste wird persistiert und beim
  Ausschalten oder Entladen des Eintrags wiederhergestellt.
- `switch.raum_thermik_anlage_manuell` pausiert die aktive Regelung, ohne die
  Legacy-Automationen zurückzuholen (manueller Betrieb, ein Schreiber).
- Kessel: Bedarf → `auto`/21 °C, Leerlauf → `auto`/15 °C, Warmwasser erreicht
  → `off`; Pumpe: Hydraulik geschlossen → `off`, Vorlauf über/unter der
  Hysterese → `on`/`off`, Totband oder fehlender Vorlauf → Hold.
- Safety: keine Schreibzugriffe bei ausgeschalteter Steuerung oder manuellem
  Override; fehlende Kessel-/Pumpen-/Hydraulikdaten blockieren die jeweilige
  Entität; fehlendes Warmwasser oder Außentemperatur und Frost (< 0 °C)
  verhindern ein Ausschalten des Kessels (konservativer Leerlauf).
- Schreibtempo: mindestens 5 min pro Entität, Pumpen-Mindestlaufzeiten
  (Ein 15 min / Aus 5 min; Hydraulik-`off` umgeht die Mindest-Ein-Zeit).
  Warmwasser und Heizkurve werden nie geschrieben.
- Attribute an Schalter und `Anlagenmodell`: `control_enabled`,
  `manual_override`, `legacy_automations_paused`, `paused_automations`,
  `control_blocked`, `control_last_write`, `control_last_target`,
  `control_last_message`, `control_last_action` sowie Status/Grund je Entität.

## Vollübernahme (v1.0.0)

v1.0.0 ist der Freigabestand der Vollübernahme. Die Bausteine sind dieselben
wie in v0.11.0 (Raum-Steuerung ab v0.6.0, Anlagenregelung ab v0.11.0); v1.0.0
ändert daran keine Technik, sondern legt den Betriebsmodus fest:

- **OG-Raum-Sollwerte** schreibt room_thermal über die Raum-Schalter
  „Steuerung“.
- **Kessel und Pumpe** schreibt die aktive Anlagenregelung über den
  Haus-Schalter `switch.raum_thermik_anlage_steuerung`.
- **Legacy-Automationen** werden bei aktivem Anlagenschalter pausiert und
  bleiben als Rollback erhalten; ist der Schalter aus, gilt wieder der Altpfad.
- **EG bleibt passiv**: kein Kesselbedarf aus dem EG.
- **Warmwasser und Heizkurve werden nie geschrieben**, nur gelesen/angezeigt.
- **Die aktive Steuerung bleibt standardmäßig aus** und wird operativ
  eingeschaltet; ohne eingeschaltete Schalter verhält sich die Integration wie
  im Shadow-Mode.

## Kalender und Präsenz (v1.1.0, opt-in)

v1.1.0 ergänzt die Kalender-/Präsenzsteuerung. Der neue Schalter
`switch.raum_thermik_kalender_steuerung` („Kalender Steuerung“) ist
**standardmäßig aus**. Solange er aus ist, bleibt der bisherige Pfad
unverändert und `automation.heizung_zeitplan_haus_modus` bleibt aktiv.

Bei aktivem Schalter:

- **Einzeleinträge** im Heizung-Kalender: `Arbeit <Person>`,
  `Schule <Person>`, `Betreuung <Person>`, `Ferien` und `Urlaub`.
- **Fallback ohne passende Einträge:** 22:30–05:30 `nacht`; Mo–Mi
  07:30–15:30 `abwesend`; sonst `zuhause`.
- **Hausmodus:** `Urlaub > nacht > aktive Arbeitseinträge der Erwachsenen >
  Fallback`. `house_absent` gilt nur, wenn alle Erwachsenen abwesend sind;
  Kinder werden separat über ihre Räume geführt.
- **Ferien:** aktive `Ferien`-Einträge oder die Hessen-Liste unterdrücken nur
  `Schule`; `Betreuung` bleibt auch in Ferien aktiv.
- **Schreiber:** room_thermal wird alleiniger Schreiber von
  `input_select.haus_modus`; die alte Zeitplan-Automation wird pausiert und
  beim Ausschalten wiederhergestellt. `input_boolean.heizung_zeitplan_ubersteuern`
  blockiert automatische Schreibzugriffe weiterhin.
- **Raumziele:** bei aktivem Schalter gilt die Präzedenz
  Boost > Override > Urlaub > Raum-Person abwesend > Nacht > Abwesend >
  Komfortfenster > Eco; die Helfer `Abwesenheitstemperatur` und
  `Nachttemperatur` werden genutzt. Bei ausgeschaltetem Schalter bleibt der
  bisherige Pfad unverändert.
- **Planungshorizont:** eine Woche; der Binary Sensor
  `binary_sensor.raum_thermik_abwesenheit` liefert `next_events` und den
  aktiven Fallback.

## Gas-Tracker (v1.2.0)

v1.2.0 ergänzt einen **read-only Gas-Tracker**: ausschließlich Gas, **kein
Pumpenstrom**, keine Schreibzugriffe auf Heizung, Kessel, Ventile oder
Heizungshelfer, keine Automationen und kein Switch. Der neue Sensor
`sensor.raum_thermik_gas_tracker` (Haus-Eintrag) hat als State den heutigen
Gasverbrauch in m³ (oder `unknown`, wenn keine Daten vorliegen).

**Datenquellen (Haus-Optionen):**

- `gas_heating_entity` (Default `sensor.e3_vitodens_200_04202_heizung_gasverbrauch_heute`)
- `gas_ww_entity` (Default `sensor.e3_vitodens_200_04202_ww_gasverbrauch_heute`)
- Außentemperatur aus `outdoor_sensor`
- InfluxDB (`influx_url`, `influx_db`, `influx_user`, `influx_password`), read-only per InfluxQL

**Tageswerte und Formeln:**

- Tageswert je Zähler = Maximum des „heute“-Zählers je lokalem Tag
  (Europe/Berlin); Heizung + Warmwasser werden summiert. Heute ist immer
  unvollständig (`partial_today`).
- Ein Tag ist **vollständig**, wenn beide Zähler Daten haben, mindestens 10
  Stichproben je Zähler vorliegen, der erste Wert vor 02:00 und der letzte nach
  22:00 lokal liegt und der Tag in der Vergangenheit liegt.
- Wetter: Tagesmittel der Außentemperatur (gewichtet nach Stichproben),
  Gradtage Basis 15 °C: `HDD15 = max(0, 15 − T_mean)`. Die normierte Kennzahl
  `weather_normalized_m3_per_degree_day` = Summe m³ / Summe HDD15 der letzten
  7 vollständigen Tage (Fallback: alle vollständigen Tage) und nur mit
  Wetterdaten.
- Baseline: Standardzeitraum **23.11.2026 bis 17.12.2026 (exklusiv)** aus
  vollständigen Influx-Tagen. Fehlt die Influx-Baseline, wird sichtbar der
  Dokumentwert verwendet: `244.3 m³ / 25 Tage = 9.77 m³/Tag`
  (`baseline_source=fallback_document`, `baseline_fallback=true`). Der
  Dokumentwert nennt 25 Tage; der halboffene Zeitraum umfasst 24 Kalendertage –
  der Fallback übernimmt den dokumentierten Wert unverändert.
- Datenbasis-Gate nach v1.0: Es zählen nur volle Tage **nach** dem
  Aktivierungstag 29.12.2026 (also ab 30.12.2026), die vollständig und
  vergleichbar (inkl. Wetter) sind. Erst ab **28** solchen Tagen ist
  `data_basis_ok=true`; vorher bleibt der Sensor bei `false` und die Meldung
  sagt klar, dass keine Aussage zu Einsparungen möglich ist. Es werden keine
  Sparclaims berechnet oder behauptet.
- Kosten nur mit Preis > 0: `gas_kwh_per_m3` (Default 10.0) ergibt kWh aus m³;
  `gas_price_eur_per_kwh` (Default 0.0) ist aus => `cost_configured=false` und
  `cost_eur=null`. m³, kWh und € werden getrennt ausgewiesen.

**Attribute:** `today_m3`, `yesterday_m3`, `last_7_days_m3`, `avg_7d_m3`,
`baseline_avg_m3`, `baseline_source`, `baseline_period`, `degree_days_today`,
`baseline_degree_days_avg`, `weather_normalized_m3_per_degree_day`,
`data_days_post_v1`, `data_days_required`, `data_basis_ok`, `missing_days`,
`uncertainty` (Level + Gründe), `today_kwh`, `cost_eur`, `cost_configured`,
`gas_price_eur_per_kwh`, `gas_kwh_per_m3`, `kwh_factor`, `last_update`,
`message`.

**Unsicherheit und Lücken:** Fehlende oder unvollständige Tage seit dem Gate
stehen in `missing_days`; `uncertainty` nennt Level (`low`/`medium`/`high`) und
Gründe (z. B. `baseline_fallback_document`, `data_basis_incomplete`,
`missing_days`, `today_partial`, `weather_today_missing`,
`influx_not_configured`, `influx_error_heating`). Teilwerte bleiben sichtbar,
der Sensor stürzt bei Influx-Fehlern nicht ab. Der Coordinator aktualisiert
alle 15 Minuten.

## Spar-Simulator (v1.3.0)

v1.3.0 ergänzt einen **read-only Was-wäre-wenn-Simulator** für Gas-Einsparpotenzial.
**Read-only / keine Automatik:** keine Schreibzugriffe auf Heizung, Kessel,
Ventile, Heizungshelfer, Automationen oder Switches, kein LLM, keine
Sparbehauptung ohne Datenbasis. Der Sensor
`sensor.raum_thermik_spar_simulator` (Haus-Eintrag) hat als State die
Modellquelle: `model`, `fallback_document` oder `unavailable`.

**Modell (nur aus Historien-Tagen):**

```
Gas [m³/Tag] = intercept + slope · T_außen_Tagesmittel
```

- Grundlage sind die vorhandenen Tagesrecords aus Influx (Heizung + Warmwasser,
  Außentemperatur-Tagesmittel), vollständige Tage mit Gas und Wetter.
- Mindestens **10** solche Tage sind nötig; sonst kein Modell
  (`model_available=false`) bzw. sichtbarer Fallback.
- **Fallback nur wenn das Modell nicht möglich ist:**
  `fallback_document` mit den Dokumentwerten aus `docs/analyse_daten.md`
  (`Gas = 10.83 − 0.564 · T_außen`, `0.606 m³/HDD18`). Ohne Datenbasis (keine
  vollständigen Tage) bleibt der Simulator `unavailable` und liefert keine
  Schätzung.
- **Backtest:** MAE und R² auf den Trainings-/Historien-Tagen (In-Sample, keine
  Prognoseüberhöhung). Im Fallback wird nur der dokumentierte r² = 0,80
  ausgewiesen, kein MAE.
- **Szenarien** als Temperatur-äquivalente Absenkung: Komfort −0,5 K,
  Komfort −1,0 K, Nacht −1,0 K, Abwesenheit −1,0 K.
- **Annahme (Näherung, keine Garantie):** 1 K niedrigeres mittleres
  Raumtemperaturniveau entspricht etwa +1 K Außentemperatur im Regressionsmodell.
  Das ist eine Näherung, kein Sparversprechen.
- **Ergebnis je Szenario:** `delta_m3_per_day` als Bandbreite (Punktwert plus
  Unsicherheit aus Residual-/Slope-Streuung mit 1σ bzw. sichtbarer
  Dokument-Fallback 0,564–0,606 m³/K), `delta_kwh_per_day`,
  `delta_eur_per_day` nur wenn `gas_price_eur_per_kwh > 0` konfiguriert ist
  (sonst `null`), `percent_of_baseline`, `basis` (`model`/`fallback_document`),
  `confidence`, `data_days`, `disclaimer`. Positive Werte = mögliche
  Einsparung; negative Einsparungen werden auf 0 begrenzt.
- **Nicht quantifizierbar:** Vorheizen, Ventil- und Pumpenverhalten werden nur
  als `non_quantifiable` markiert, nichts wird geschätzt.
- **Grenzen:** lineares Modell, kurze Historie, Warmwasser/Verhalten/Lüften in
  den Tageswerten enthalten; keine Raumzuordnung, keine Zeitplanwirkung. Das
  Datenbasis-Gate (28 vergleichbare Tage seit v1.0) wird als `data_basis_ok`
  mitgeführt und die Meldung sagt klar, wenn es noch nicht erfüllt ist.
- **Attribute des Sensors:** `model`, `backtest`, `scenarios`,
  `disclaimers`, `data_days`, `data_basis_ok`, dazu `assumptions`,
  `non_quantifiable`, `confidence`, `message`, `cost_configured`.
  Fehler im Simulator werden im Coordinator isoliert; der Gas-Tracker bricht
  dadurch nicht ab.

## Spar-Karte (v1.3.1)

`custom_components/room_thermal/frontend/room_thermal_card.js` enthält zusätzlich die rein lesende Karte
`custom:room-thermal-savings-card` (keine neue Ressource nötig). Sie zeigt:

- **Gas-Tracker:** Zustand heute (m³), gestern, 7 Tage, Tagesmittel, Baseline
  (mit Quelle) und Datenbasis (x/28 Tage). Solange `data_basis_ok` nicht
  `true` ist, erscheint der Hinweis „Keine Sparaussage“.
- **Spar-Simulator:** State (`model`, `fallback_document`, `unavailable`),
  Trainingszeitraum, R², MAE, Modell-Slope in m³/K und die Szenarien mit
  Bandbreite `low–high` m³/Tag, kWh/Tag, optional Euro/Tag (nur wenn ein
  Gaspreis konfiguriert ist) und Prozent vom Mittel. `fallback_document` wird
  sichtbar als Dokument-Fallback ohne Modellschätzung markiert,
  `unavailable` erscheint als „keine Schätzung“.
- Die Disclaimer aus dem Simulator-Attribut `disclaimers` stehen immer
  sichtbar unter der Karte; fehlende Entities oder Attribute werden abgefangen
  und als „–“ dargestellt.

Die Karte hat **keine Buttons**, ruft **keine Services** auf und enthält keine
Schreibpfade; sie nutzt shadow DOM, Signaturvergleich und Escaping.

Kartenbeispiel (alle Entities optional, Defaults in Klammern):

```yaml
- type: custom:room-thermal-savings-card
  name: Gas & Sparen
  gas_entity: sensor.raum_thermik_gas_tracker
  simulator_entity: sensor.raum_thermik_spar_simulator
```

## Spar-Missionen (v1.3.2)

`custom_components/room_thermal/frontend/room_thermal_card.js` enthält zusätzlich die rein lesende,
verspielte Übersichtskarte `custom:room-thermal-ideas-card` (keine neue
Ressource nötig). Sie zeigt oben eine echte **Datenbasis-Missionsleiste** aus
dem Gas-Tracker (`x/28 Tage`, Fortschrittsbalken). Solange weniger als 28
Tage vorliegen oder `data_basis_ok` nicht `true` ist, steht dort sichtbar
„Keine Sparaussage“; eine fehlende Entity wird sauber abgefangen.

Darunter stehen kompakte Missions-Kacheln mit Emoji und Status:

- **Raum-Zeitfenster** (früher/später aufheizen/absenken) – „nächster Schritt / geplant“
- **Auslauf-Absenkung** – „braucht Abkühlraten“
- **Just-in-time-Aufheizen** – „braucht Aufwärmraten“
- **Raumpräsenz/Homeoffice** – „Kalender vorhanden“
- **Boost-Check** – „manuell“
- **Fenster-offen-Pause** – „Sensor nötig“

Die Karte ist ausdrücklich als „Ideen/Planung, keine aktive Automatik“
gekennzeichnet. Sie hat **keine Buttons**, ruft **keine Services** auf, enthält
keine Heizungsschreibpfade und nutzt shadow DOM, Signaturvergleich, Escaping
sowie ein responsives Grid.

Kartenbeispiel (alle Angaben optional, Defaults in Klammern):

```yaml
- type: custom:room-thermal-ideas-card
  title: Spar-Missionen
  gas_entity: sensor.raum_thermik_gas_tracker
```

Die Spar-Karte (`custom:room-thermal-savings-card`) zeigt die Datenbasis
zusätzlich als Fortschrittsbalken und die Szenarien mit proportionalem
Balken zu `percent_of_baseline` samt Bandbreite.

## Grenzen

- Ohne aktivierten Switch nur Shadow-Mode; die Integration ersetzt weder
  Kesselregelung noch Hausbedarf.
- Keine Fenstererkennung; Temperatursprünge > 1,5 K in < 15 min werden
  verworfen.
- Keine Wetterprognose; Außentemperatur-Bins statt Modell.
- Bias-Modus ersetzt keinen schnellen Raumfühler; er korrigiert nur den
  Mittelwert.

## Entwicklung

```bash
for t in tests/test_*.py; do python3 "$t"; done
python3 -m py_compile custom_components/room_thermal/*.py
```

Projektstruktur:

```
custom_components/room_thermal/   Integration
  frontend/room_thermal_card.js   Custom-Cards (von der Integration ausgeliefert)
tests/test_model.py               Offline-Tests des Lernmodells
tests/test_control.py             Offline-Tests für Zeitplan/Vorheizen
tests/test_plant_model.py         Offline-Tests für das Anlagenmodell
tests/test_plant_control.py       Offline-Tests für die aktive Anlagenregelung
tests/test_presence.py            Offline-Tests für Präsenz/Tags
tests/test_shadow_presence.py     Offline-Tests für Schatten-Präsenz
tests/test_calendar_adapter.py    Offline-Tests für den Kalenderadapter
tests/test_hessen_holidays.py     Offline-Tests für die Ferienliste
tests/test_child_lock.py          Offline-Tests für die Kindersicherung
tests/test_savings.py             Offline-Tests für den Gas-Tracker
tests/test_simulator.py           Offline-Tests für den Spar-Simulator
lovelace/room_thermal_view.yaml   Beispiel-Dashboard
```

## Lizenz

MIT – siehe `LICENSE`.
