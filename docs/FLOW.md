# KiekeRun: Datenfluss

Stand: 28.12.2026

Claude = Coach, intervals.icu = zentrale Datenablage, Planer und Analyse, KiekeRun = Laufband-Runner und Mat-Workouts (`/mat`),
Garmin fenix 9 Pro = Uhr für draußen. Strava ist von intervals.icu getrennt, es gibt keinen Strava-Import mehr.

## Gesamtübersicht

```
                         +------------------------------+
                         | Claude (claude.ai, Coach)    |
                         | Projekt "Ultrarunning"       |
                         +------+----------------^------+
                                |                |
              1. Workouts planen|                | 9. Ergebnisse lesen (nur lesen)
                (Kalender)      |                |    Connector-URL /mcp/<MCP_TOKEN>
                                v                |
 +--------------------------------------------------------------------------+
 | intervals.icu  (zentrale Ablage, alle Quellen)                           |
 |   Kalender (geplant) | Aktivitäten | Wellness, CTL/ATL | Profil (Gewicht) |
 +---^--------+-----------------------------^-----------^--------+----------+
     |        |                             |           |        |
     |        | 2. Plan auf die Uhr         | 8. FIT +  |        | 6b. GET Plan,
     |        |    (Garmin-Sync)            |    Feed-  |        |     Aktivitäten,
     |        v                             |    back   |        |     Wellness
 +---+----------------+     Aktivität       |           |  +-----v-----------------+
 | Garmin Connect     | --------------------+           |  | Backend: /mcp          |
 +---^--------+-------+                                 |  |  get_activities        |
     |        |                                         |  |  get_activity          |
     |        v                                         |  |  get_wellness          |
     |  +--------------------+                          |  |  get_plan_vs_actual    |
     |  | Garmin fenix 9 Pro |                          |  +------------------------+
     |  | Outdoor, GPS, HR   |                          |
     |  +--------------------+                          |
     +--- Lauf aufgezeichnet                            |
                                                        |
 +------------------------------------------------------+-----------------+
 | Backend (FastAPI, Docker auf Coolify/Hetzner, Port 8000)               |
 |   /          Seite, Basic-Login        /api/planned   Plan lesen/schreiben |
 |   /api/upload FIT bauen, Kalorien      /mcp/<token>  Coach-Connector       |
 |   Schutz: Login, Rate-Limit + Sperre pro IP, MCP_TOKEN in der URL          |
 +---^------------------------------------------------+----------------------+
     | 3. Workout als JSON                            | 7. POST /api/upload
     v                                                |    (Log + Feedback)
 +--------------------------------------------------------------------------+
 | KiekeRun auf dem iPad (index.html)                                       |
 |   1. Plan -> 2. Run -> 3. Summary                                        |
 |   Run: Pace, Puls, Speed, Incline mit Sollwerten | Workout-Feedback       |
 +---+--------------------------------^-------------------------------------+
     | 4. Speed/Incline               | 5. Ist-Werte + Puls
     |    (Bluetooth FTMS)            |    (Bluetooth)
     v                                |
 +----------------+         +---------+-------+
 | Laufband       |         | HR-Gurt         |
 +----------------+         +-----------------+
```

Nummerierung: 1 bis 8 beschreiben den Weg einer Laufband-Einheit, 9 das Zurücklesen durch den Coach.
Outdoor-Einheiten laufen ohne KiekeRun: Kalender, Garmin Connect, Uhr, und die Aktivität zurück nach intervals.icu.
Mat-Einheiten (ME, Core 15, Strength, Mobility, Calves and hips) laufen in KiekeRun auf iPhone oder MacBook, ohne Laufband und Puls, siehe unten.
Der Kasten "Backend: /mcp" zeigt nur die wichtigsten Lese-Tools, die vollständige Liste steht unter "Connector-Tools".

## Ablauf einer Laufband-Einheit

```
 Claude        intervals.icu     Backend          KiekeRun (iPad)     Laufband / HR
   |                |               |                    |                  |
   |-- Workout ---->|               |                    |                  |
   |   planen       |               |                    |                  |
   |                |               |<-- GET /planned ---|  (Button "Today")|
   |                |<-- /events ---|                    |                  |
   |                |--- Events --->|                    |                  |
   |                |               |--- Workout JSON -->|                  |
   |                |               |                    |-- Start -------->|
   |                |               |                    |<- Speed/Incline -|  jede Sekunde
   |                |               |                    |<- Puls ----------|
   |                |               |                    |  (Log mitschreiben)
   |                |               |                    |                  |
   |                |               |                    |  Finish, Summary, Feedback
   |                |               |<-- POST /upload ---|  (Log + RPE, Gefühl,
   |                |<- Profil -----|    + Plan-ID       |   Karbs, Notiz)
   |                |-- Gewicht --->|                    |
   |                |               | Kalorien schätzen, |
   |                |               | Vertikalgeschw.,   |
   |                |               | FIT bauen          |
   |                |<- POST -------|                    |
   |                |   /activities |                    |
   |                |<- PUT --------|                    |
   |                |   /activity   |                    |
   |                |               |--- Ergebnis ------>|
```

## Ablauf einer Mat-Einheit

1. Claude liest mit `get_mat_progress` den Stand (nächstes ME-WO, letzte Core-, Strength-, Mobility- und Waden-Einheit) und plant mit `save_mat_workout`.
   Der Kalendereintrag (WeightTraining) beginnt mit einer Markerzeile, z. B. `KiekeRun: strength rounds=4 vest=8`.
2. KiekeRun zeigt den Eintrag auf der Wochenseite und auf `/mat`. **Start** öffnet den Get-ready-Screen mit Dauer, Equipment und Übungen.
3. Das Backend baut die Schritte aus dem Marker (`tcoach/mat.py`), der Browser führt sie mit Timer, Tönen und Zeichnungen aus.
   Der Stand liegt im Browser, ein unterbrochenes Workout lässt sich fortsetzen.
4. Nach dem Ende gibt es nur eine Notiz, kein RPE und kein Gefühl. `POST /api/mat/upload` legt die Aktivität in intervals.icu an und
   verknüpft sie mit dem geplanten Eintrag. Klappt der Upload nicht, bleibt das Workout auf dem Gerät, bis es hochgeladen oder verworfen wird.

"Core Legs Glutes" im Gym läuft über die Garmin, nicht über `/mat`.

## Ablauf: Coach liest die Ergebnisse

```
 Claude (claude.ai)       Backend /mcp/<MCP_TOKEN>          intervals.icu
   |                              |                              |
   |-- tools/call --------------->|  Token prüfen,               |
   |   get_plan_vs_actual         |  Rate-Limit, Sperre          |
   |                              |-- GET /events -------------->|
   |                              |-- GET /activities ---------->|
   |                              |<-- Plan + Aktivitäten -------|
   |<-- kompakte Übersicht -------|   (Pace, HR, Höhe, Load,     |
   |    pro Tag: Plan vs. Ist     |    RPE, Gefühl, Karbs, Notiz,|
   |                              |    Quelle)                   |
   |-- get_wellness ------------->|-- GET /wellness ------------>|
   |<-- CTL, ATL, Form, HRV, -----|                              |
   |    Ruhepuls, Schlaf          |                              |
   |-- get_activity(id) --------->|-- GET /activity/{id} ------->|
   |<-- Intervalle, HR-Zonen -----|                              |
   |-- get_activity_streams(id) ->|-- GET /activity/{id}/streams>|
   |<-- Puls/Speed/Steigung ------|   (Zeitreihe, je step_s)     |
   |                              |                              |
   |  Auswertung -> nächste Einheit planen (zurück zu Schritt 1)
```

## Datenquellen und Ziele

| Daten | Quelle | Weg | Ziel |
|---|---|---|---|
| Geplantes Workout | Claude | Kalender-Event, Schritte als `Beschreibung 30 min @ 5.5 km/h (10:55 min/km) @ 15% incline`; Dauer und Distanz als eigene Felder | intervals.icu-Kalender (WORKOUT, `external_id` `tcoach-...`) |
| Geplantes Outdoor-Workout | Claude | intervals.icu-Kalender, Garmin-Sync | fenix 9 Pro (Push, Weg angenommen) |
| Nutrition-Plan (Zeit, Karbs, Flüssigkeit, Notiz) | Claude | Abschnitt `Fuel plan` in der Event-Beschreibung (`@ 20:00 · 0.5 Gel-Flask · 55 g carbs · 75 ml · V4-Mix`, Mengen als Anteil einer vollen Flask), Zeiten in Workout-Zeit | KiekeRun: Übersicht vor dem Start, Fuel-Box mit Erinnerung im Run; "Taken" schreibt ins Karbs-Log |
| Soll Speed/Incline | Workout-Blöcke | KiekeRun per Bluetooth FTMS | Laufband, nur im Log |
| Ist Speed, Incline, Distanz | Laufband | Bluetooth FTMS, 1 Hz | FIT |
| Höhenmeter | berechnet (Speed, Incline) | Backend | FIT (Höhe, Steigung) |
| Puls (Laufband) | HR-Gurt | Bluetooth direkt im Browser | FIT |
| Kalorien | berechnet (ACSM) | Backend, Gewicht aus Profil oder `BODY_WEIGHT_KG` | FIT + Beschreibung |
| Vertikalgeschwindigkeit pro Block | berechnet | Backend | Beschreibung |
| RPE, Gefühl, Karbs, Notiz | Tito | Feedback-Popup | `icu_rpe`, `feel`, `carbs_ingested`, `description` |
| Outdoor-Lauf (Ist) | Garmin fenix 9 Pro | Garmin Connect, Sync | intervals.icu-Aktivität |
| Wellness (HRV, Schlaf, Ruhepuls) | Garmin | Garmin Connect, Sync | intervals.icu-Wellness |
| Alle Daten zurück zum Coach | intervals.icu | Backend-Connector `/mcp/<MCP_TOKEN>`, Lese-Tools | Claude |
| Mat-Einheit (Dauer, Notiz) | KiekeRun `/mat` | `POST /api/mat/upload` | intervals.icu-Aktivität (WeightTraining, ohne Datei) |
| Plan vom Coach direkt in den Kalender | Claude | Schreib-Tools des Connectors (nur mit `MCP_ALLOW_WRITE=1`) | intervals.icu-Kalender |

## Connector-Tools

| Art | Tools |
|---|---|
| Lesen | `get_activities`, `get_activity`, `get_activity_streams`, `get_wellness`, `get_zones`, `get_planned_workout`, `get_plan_vs_actual`, `get_season_plan`, `get_mat_progress` |
| Workouts planen | `save_treadmill_workout`, `save_planned_workout`, `save_mat_workout`, `delete_planned_workout` |
| Notizen | `save_note`, `delete_note` |
| Saisonplan | `save_season_phase`, `save_week_targets`, `delete_season_entries` |

## Zugang und Schutz

| Zugang | Schutz |
|---|---|
| KiekeRun-Seite und `/api` | Login-Seite mit Sitzungs-Cookie (60 Tage; `KIEKERUN_USER`, `KIEKERUN_PASSWORD`), HTTP Basic nur noch für Skripte; ohne gesetzte Variablen gesperrt (503) |
| Coach-Connector `/mcp/<MCP_TOKEN>` | geheime URL (mind. 16 Zeichen), falscher Token liefert 404. Standard nur lesen; Schreiben (geplante Workouts, Notizen, Saisonplan; Workouts und Notizen löschen nur eigene; 30 pro Stunde) braucht `MCP_ALLOW_WRITE=1` |
| Beide | Rate-Limit: 10 Fehlversuche in 15 Minuten sperren die Adresse für 15 Minuten (429); Connector auf 60 Anfragen pro Minute begrenzt |
| intervals.icu | API-Key nur in Coolify (`INTERVALS_API_KEY`, `INTERVALS_ATHLETE_ID`), nie im Chat |
| Client-Adresse | aus `X-Forwarded-For`, `TRUSTED_PROXY_HOPS` (Standard 1) |

Mögliche nächste Schritte: OAuth statt geheimer URL für den Connector (Login, Token mit Ablauf, widerrufbar).

Strava: ein direkter Upload aus KiekeRun wurde gebaut und wieder entfernt, weil Strava für API-Apps ein Abo des App-Besitzers
verlangt (403 `Application / Status / Inactive`). Laufband-Einheiten erreichen Strava vorerst nicht.

## Lauf-Archiv

Jeder Laufband-Lauf wird während der Aufzeichnung alle 10 s im Browser und in der Server-Datenbank (SQLite, `KIEKERUN_DB`,
Volume auf `/data`) gesichert. Er bleibt, bis der Upload zu intervals.icu geklappt hat. Die History-Seite
listet die Läufe; ein Tipp öffnet die Summary mit dem normalen Upload-Knopf. Auslöser war der Samstag,
dessen Lauf nach einem Neuladen der Seite weg war.

## Hinweise

- Laufband-Einheiten werden nur über KiekeRun aufgezeichnet, nicht über die Garmin.
- Der Weg des Workout-Pushes zur Garmin (über intervals.icu und Garmin Connect) ist angenommen und liegt außerhalb dieses Repos.
- Die Aktivität bleibt als `VirtualRun` angelegt.
- Schlägt das Update (RPE usw.) fehl, bleibt die Aktivität trotzdem erhalten, der Fehler wird gemeldet.
- Doppelte Uploads erkennt intervals.icu an der `external_id`, es entsteht keine zweite Aktivität.
- Garmin-Läufe sind nicht automatisch mit dem Plan gepaart. Dann zeigt `get_plan_vs_actual` "no paired activity", die Aktivität steht aber am selben Tag.
- Der Connector wurde gegen das echte Konto geprüft: `get_activities` liefert Garmin-Läufe mit Pace, Puls, Höhe und Load.
