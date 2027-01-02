# kiekerun

Treadmill workout runner (Web Bluetooth / FTMS) plus a small backend that bridges it to intervals.icu.

- `index.html` – the runner page (workout preview, treadmill + heart-rate strap, summary)
- `server/app.py` – FastAPI backend: serves the page and the `/api` routes
- `tcoach/` – toolkit: workout model, intervals.icu client, FIT writer with elevation
- `tests/`, `examples/` – `python -m pytest`

## Coolify setup
Build pack **Dockerfile**, port **8000**. Environment variables:

| Variable | Meaning |
|---|---|
| `INTERVALS_API_KEY` | intervals.icu -> Settings -> Developer Settings |
| `INTERVALS_ATHLETE_ID` | e.g. `i123456` |
| `KIEKERUN_USER`, `KIEKERUN_PASSWORD` | login for page and API (the API stays disabled without them) |
| `TZ_NAME` | optional, default `Europe/Berlin` (what "today" means) |
| `OPENROUTER_API_KEY`, `OPENROUTER_AUDIO_MODEL` | optional: server-side speech-to-text for the feedback note (Speak button records, converts to 16 kHz WAV, `POST /api/transcribe`; same setup as kieke.app). Without them the browser's own speech recognition is used if it has one |
| `BODY_WEIGHT_KG` | optional fallback for the calorie estimate; normally the weight comes from the intervals.icu profile |
| `MCP_TOKEN` | optional, at least 16 random characters. Enables the read-only coach connector at `/mcp/<MCP_TOKEN>` |
| `TRUSTED_PROXY_HOPS` | optional, default `1`: reverse proxies in front of the app (Coolify's Traefik = 1; Cloudflare in front of it = 2). Decides which `X-Forwarded-For` entry counts as the client address |
| `RATE_FAILS`, `RATE_WINDOW_S`, `RATE_LOCKOUT_S` | optional, default 10 / 900 / 900: after 10 wrong logins or wrong connector tokens within 15 min an address is locked out for 15 min |
| `MCP_RATE_PER_MIN` | optional, default `60`: valid connector requests per address per minute |
| `KIEKERUN_DB` | optional, default `/data/kiekerun.db`: the run archive (SQLite). Add a Coolify persistent storage with destination path `/data`, otherwise the archive is lost on every deploy (the plan screen warns about it) |
| `MCP_ALLOW_WRITE` | optional, `1` lets the connector plan and delete calendar workouts. Default off: read-only, write tools are not even listed |

## API (HTTP Basic login)
| Route | Purpose |
|---|---|
| `GET /api/health` | connection test: reaches intervals.icu with the configured key |
| `GET /api/planned?date=YYYY-MM-DD` | planned workouts of a day as kiekerun JSON (default today) |
| `POST /api/planned` `{workout, date}` | create/update a planned workout (matched by `external_id`) |
| `GET /api/week?date=YYYY-MM-DD` | the week around a day: planned workouts with status, plus activities that were not planned |
| `POST /api/planned/<id>/move` `{date}` | put an open planned workout on another day (today to 60 days ahead) |
| `GET /api/zones` | Run HR zones from intervals.icu (5 upper limits in bpm) for the zone chip on the run screen |
| `POST /api/upload` `{log, paired_event_id?}` | runner log -> FIT (elevation, HR, calorie estimate) -> intervals.icu activity; then RPE, feel, carbs and a description (note + vertical speed per block) are set on it |

| `GET /api/runs` | archived runs (newest first) plus `enabled` / `persistent` |
| `POST /api/runs` `{log, status}` | autosave / final save of a run (`recording` or `finished`) from the page |
| `GET /api/runs/<id>`, `DELETE /api/runs/<id>` | one archived run with its full log / remove it |

Endpoints were checked against https://intervals.icu/api/v1/docs.

## Run archive
**Pages:** *Week* (start page) · *Run* (load a treadmill workout, free run, examples, JSON) · *Mat* · *History* (runs recorded with this app).

**Week:** Monday to Sunday from intervals.icu with done / open per day (`GET /api/week`). Today's mat and treadmill sessions have **Start** (it opens the "Get ready"
screen or the run preview; the belt only moves after *Start workout*). Outdoor runs are done on the watch; tap one for its description, or to run it on the treadmill
instead. Open sessions can be **moved** to today or one of the next days, with Undo (`POST /api/planned/<event id>/move`; only the date changes in intervals.icu).

**Run screen (heart rate first):** heart rate with the zone named in the block label (`Z2 …`), its curve over the target zones with the incline profile behind it and the speed
as a line with km/h values (only the speed profile for flat workouts; no values on phones), time left in the block, speed and incline. **Hold to finish** (1.2 s) ends a run; while paused one tap on *Finish* is enough.

**Heart rate guard (suggestion only):** if at least 80 % of the last 60 s are above the target zone of the block, the run screen offers "Slow to … km/h" (about 4 % slower,
7 % if more than 4 bpm over) and "Not now". It never changes the belt without a tap and never goes faster. No suggestion in the first 2 min or the last minute of a block, in
blocks under 3 min, while heart rate is already falling, or in tests (block name contains "test" / "TT"). It asks again after 3 min, after "Not now" after 5 min. The lower
speed counts for the current block. Switch: bell icon → Heart rate.

**Summary:** values and one chart (heart rate over the target zones, incline bars and speed line, planned vs actual) on the left, the feedback card over the full height on the right, without scrolling on a tablet or laptop. RPE, feel, note and carbs are on the page itself; the upload button says what is still missing.

**Free run:** the Run page has a "Free run" button. No plan is loaded; the treadmill starts at 3.0 km/h / 0 % and you steer with the big speed and incline buttons (speed 1-22 km/h, incline -6..40 %). The run screen shows average speed and average HR instead of remaining time; the run is recorded, saved and uploaded like any other.

A treadmill run is no longer lost with the tab. While it is recorded the page saves it every 10 s, in the browser (`localStorage`, last 6 runs) and in the server database; the finished run stays there until `/api/upload` succeeded, which marks it uploaded. The History page lists them (Interrupted / Not uploaded / Uploaded); a tap opens the summary with the normal upload button, also from another device if the server database is on. Status only moves forward (recording, finished, uploaded), a late autosave never overwrites a finished run. The archive is not a backup: keep uploading to intervals.icu.

**Continue an interrupted run:** if the page reloads or the tab dies mid-run (the last save is also written when the page is hidden), the week page offers **Continue run** for up to 12 h. It opens paused at the saved second, with the same workout, fuel status and planned-workout link; Resume starts the belt again. It stays one run with one id, so there is one upload.

**Auto-pause:** the timer stops by itself when the belt reports speed 0 for 3 s (stepped off, safety key, console stop) or when the treadmill connection is lost and the reconnect attempts give up. The pause starts at the moment the belt stopped or the connection dropped, not when it was noticed; heart rate and events recorded after that are dropped. If the connection comes back and the belt stands still, the run pauses instead of starting the belt under nobody. Resume (tap) starts the belt again; for 15 s after a start the belt check is off while it speeds up.

**Recorded speed = belt speed:** once a second the page logs the speed and incline the treadmill reports whenever they differ from the last logged value (≥ 0.15 km/h or ≥ 0.5 %), so ramps, console changes and slow incline changes are in the FIT, not only the commanded block values.

## Coach connector (read-only MCP)

Lets Claude (the coach) read everything in intervals.icu: KiekeRun uploads, Garmin runs, wellness, plan.
Set `MCP_TOKEN` in Coolify (for example the output of `openssl rand -hex 24`), redeploy, then add a custom
connector in claude.ai (Settings > Connectors) with the URL `https://<your-domain>/mcp/<MCP_TOKEN>`.

The URL is the secret (claude.ai connectors cannot send the Basic login), so treat it like a password and
change `MCP_TOKEN` if it leaks. Without `MCP_TOKEN` the route answers 404.

| Tool | Returns |
|---|---|
| `get_activities(oldest?, newest?, limit?)` | activities of all sources, newest first: distance, duration, pace, HR, elevation, load, RPE, feel, carbs, notes, source device |
| `get_activity(id)` | one activity with intervals/laps and HR zone times |
| `get_activity_streams(id, step_s?, start_s?, end_s?)` | heart rate over time (plus speed km/h, grade %) as rows `[t_s, hr, speed_kmh, grade_pct]`, averaged per `step_s` seconds (default 30, max 600 rows); `start_s`/`end_s` zoom into one block |
| `get_wellness(oldest?, newest?)` | CTL, ATL, form (TSB), ramp rate, HRV, resting HR, sleep, readiness, weight |
| `get_plan_vs_actual(oldest?, newest?)` | per day: planned entries next to done activities; planned workouts marked done / open / no paired activity |

Dates are `YYYY-MM-DD`, default is the last 14 days, maximum range 400 days. These tools only read.

### Writing (optional, `MCP_ALLOW_WRITE=1`)

| Tool | Does |
|---|---|
| `save_treadmill_workout(date, workout)` | plans a KiekeRun workout (blocks with speed/incline, checked against the treadmill limits); same name on the same day updates it |
| `save_planned_workout(date, name, type?, description?, duration_min?, load?, carbs_per_h?)` | plans any other workout; `description` is intervals.icu workout text (`- 15m Z2 Pace`); same name on the same day updates it |
| `delete_planned_workout(event_id)` | deletes a planned workout, only one created here or by KiekeRun (`coach-` / `tcoach-` external id), only today or later |
| `save_season_phase(start, end, description, name?, event_id?)` | creates or updates a season phase (`PLAN`); `end` is the last day, stored as the day after like the intervals.icu generator does |
| `save_week_targets(weeks[], type?)` | sets weekly targets (`TARGET`: hours / load / km) for up to 60 Mondays per call and marks recovery weeks with an `Erholungswoche` note |
| `delete_season_entries(event_ids[])` | deletes `PLAN`, `TARGET` and recovery-week notes, also generator-made ones, only today or later |

The write tools only touch planned `WORKOUT` entries, notes and the season plan. They cannot change activities, wellness data or races. Dates must be between yesterday and 400 days ahead, and all writes together are capped at 30 per hour.
Because the URL is the only secret, anyone who has it can plan workouts once writing is on: keep `MCP_TOKEN` private.
Your intervals.icu API key needs no extra scope setting; it already allows calendar writes (the same call KiekeRun uses).

### Rate limiting

Wrong Basic-Auth logins and wrong connector tokens count per client address (shared counter). Too many
and the address gets `429` with `Retry-After`, even with the right password, until the lockout ends. A
request without credentials (the browser's first try) is not counted. State is in memory, so a restart
clears it. If the client address looks wrong (every visitor appears as the same IP), check
`TRUSTED_PROXY_HOPS`; too low trusts a spoofable header, too high falls back to the proxy's own address.

## Workout text in intervals.icu

KiekeRun writes each block as one line:

    - <description> <time> @ <X.X> km/h (<MM:SS> min/km) @ <X>% incline
    - Steady Vertical 30 min @ 5.5 km/h (10:55 min/km) @ 15% incline

Repeat groups are a line `Main set 4x` followed by their steps. Speed always uses a decimal point and the
pace is calculated from it. intervals.icu does not read this line as a structured step (no step graph, no
automatic load), so duration and distance are set as separate fields on the calendar entry. KiekeRun reads
this format back, and the older `- Label incline 6pct 8m 5:43/km Pace` format as well.

## Workout-Feedback (log extension)
The page adds `feedback` and `blocks` to the runner log:
`feedback: {rpe 1-10, feel 1-5, note, carbs: [[seconds, grams], ...]}`, `blocks: [{label, t0, dur}]`.
intervals.icu fields: `icu_rpe`, `feel` (1 Strong ... 5 Weak, verify once in the UI), `carbs_ingested`, `description`, `calories`.
Calories are estimated with the ACSM walking/running equations from speed, incline and body weight
(`tcoach/calories.py`); vertical speed per block is computed from speed and incline, not measured by the treadmill.

## Bluetooth reliability

- The treadmill reconnects automatically (5 tries, growing delay) when the link drops during a run; control is requested again and the current speed and incline are re-sent. Pressing the connect button yourself disconnects for good.
- A missing answer to a speed or incline command is retried once (only if no newer value was sent meanwhile).
- Every treadmill and strap event (connection lost, reconnected, no answer, write failed) is stored with the run time in `log.conn`, shown as "Bluetooth events" on the summary and appended to the intervals.icu activity description.
- The screen wake lock is requested again when the page becomes visible.

## Outdoor workouts on the treadmill

"Today's workout" also loads workouts that were planned for outdoors (intervals.icu text with HR targets), e.g.

    - Warm-up 10m Z1 HR
    - Easy 60m Z2 HR
    - Tempo 20m 85-92% LTHR

Zones come from intervals.icu (Run zones and LTHR). The treadmill speed for a target HR is derived from your own recent runs
(last 42 days, up to 10 runs): HR and speed of flat seconds after a 5 min warm-up are smoothed and fitted with a line, and the speed is read
at the middle of the target band (incline 1 %). It needs about 5 min of usable data and a spread of >= 8 bpm, otherwise the
workout is listed with a warning instead of guessing. The fit is cached for 30 min. A workout JSON may carry `"where": "treadmill" | "outdoor" | "both"`;
converted workouts are tagged `outdoor`. Outdoor runs themselves need nothing from KiekeRun: the Garmin records them and intervals.icu imports them.

## Workout targets

A workout may set `"target_distance_km": 8.5` and `"target_elevation_m": 400`. Without them the targets are derived from the blocks
(speed x duration, elevation from speed and incline). The plan preview, the "target" lines under Distance and Elevation gain on the run screen
and "Planned distance / elevation" on the summary use them. Free runs have no targets.

## Nutrition plan

A workout may carry a `fuel` list (times are workout time, pauses do not count):

```json
"fuel": [
  {"at": "20:00", "kind": "gel", "flask": 0.5, "note": "V4-Mix"},
  {"every": "20:00", "from": "10:00", "until": "2:00:00", "kind": "drink", "flask": 1, "note": "V3-Mix"}
]
```

`kind` is `gel` or `drink`, `flask` is the fraction of one FULL flask (default 1). Reference amounts come from the nutrition
principles: 1 gel flask = 110 g powder / 150 ml, 1 drink flask = 37.5 g powder / 500 ml (powder ~ carbs, so 1 gel flask ~ 110 g
carbs). `carbs_g` and `fluid_ml` are derived from that, or can be set explicitly (explicit carbs win). `note` is free text,
e.g. the sugar-mix version. Without `kind`, give `carbs_g` / `fluid_ml` directly. Calendar text:
`@ 20:00 · 0.5 Gel-Flask · 55 g carbs · 75 ml · V4-Mix`.

`save_treadmill_workout` accepts it and writes a `Fuel plan` section (`@ 20:00 · 30 g carbs · 150 ml · Gel`) into the
event description; "Today's workout" reads it back. KiekeRun shows the plan on the Plan screen and a "Next fuel" box in the
Run top row (countdown, beep/voice when due, repeated every minute). Tap the box (from 30 s before) to mark it
taken; entries with carbs are logged into the feedback carb log. A fuel point is marked missed when the next one is due.

## AeT drift test

Example workout "AeT drift test" (10 min warm-up, 30 min constant 5.5 km/h @ 16%, 5 min cool-down). Standardised: chest strap,
rested, water only, same fan and room, no speed/incline changes in the test block, repeat about every 4 weeks.
For every constant-load block of 20+ minutes (speed spread <= 0.3 km/h, incline spread <= 1 pt, HR present in >= 80 % of each half)
the activity description gets a line `HR 140 -> 147 · drift +4.8%` (decoupling of speed/HR, first vs second half).
Reading: under ~3 % threshold at or above this HR, ~3-5 % at it, over ~6 % below it. The average HR at the same load over
repeated tests is the efficiency trend.

## LT time trial

Example workout "LT time trial" (15 min warm-up, 30 min even max effort at a fixed 10% incline split into "TT first 10 min"
and "TT last 20 min", 10 min cool-down). Start at 10 km/h and adjust speed by feel; the incline stays fixed so tests compare.
Run it rested, at least 72 h after the drift test. When the "TT last 20 min" block was run for at least 15 min with HR, the
activity description gets a line `LT HR estimate 168 bpm` (average HR of that block). Together with the drift-test AeT this
gives the Ten Percent Test: (LT - AeT) / LT.


## Mat workouts (Muscular Endurance, Core)

`/mat` (button "Mat workouts" on the Plan screen) runs strength sessions without the treadmill, on iPhone or MacBook.
Everything runs on timers (big countdown, rep counter, sound, wake lock); one row of buttons in the order of the workout: **Back**, **Pause**, **Next**. The card above shows "Next up" (the next exercise, also when a rest comes first) and **Remaining time** of the whole workout. While a workout is paused, **Resume** is the highlighted button, **Next** is disabled so nothing is skipped by accident, and **Finish early and log** appears.
ME has no warm-up step (done by hand); Core starts with its own 2 min warm-up.

* **ME** (Muscular Endurance, WO 1-14): exercises, load, rests and sets follow the progression table in `tcoach/mat.py`
  (from the training principles doc). Time per set of 10 is doubled compared with the book (20 s; goblet squat 30 s).
  Box step-up and front lunge: right side, switch pause, left side. Goblet squat and kettlebell swing join from WO 4.
* **Core** (marker and connector still call it `core15`, so old calendar entries keep working): 2 min warm-up (4 x 30 s, 5 s in between, 10 s before the first exercise), 3 rounds of 6 exercises (dead bug, side plank right and left, windshield wiper, plank with shoulder taps, kayaker), about 17 min, 40 s work / 10 s change (hard: 45/5, 2-4 rounds).
* **Strength** (Stage 3 at home): warm-up (5 s between exercises and sides), 3-5 rounds of step-up, push-up, step-down, push-up and lunge with the vest (3 min rest between rounds),
  then without it a circuit of 3 rounds: single-leg RDL and one-arm row with a loaded backpack, Nordic curl, single-leg calf raise with a straight knee, in round 2 with a bent knee (15 s between exercises, 45 s between rounds). About 47 min with 4 rounds.
* **Planning:** the planner writes a calendar entry (WeightTraining) whose description starts with the marker line
  `KiekeRun: me wo=5 sets=6` or `KiekeRun: core15 rounds=3`. MCP tools: `save_mat_workout` (write) and `get_mat_progress`
  (read: last done and already planned WO, next ME WO). `GET /api/planned` returns such entries as `where: "mat"`, so the page
  offers "Planned today" and pairs the finished session with the planned entry.
* **Start screen:** every workout (ME, Core, Strength, Mobility) first shows a "Get ready" screen with duration, equipment, warm-up and exercise list and a **Start workout** button, then a 10 s "Next: first exercise" countdown.
* **Finished but not uploaded:** a finished workout (with its note) stays in the browser (`localStorage`, `mat_pending`) until intervals.icu has it. The start page
  lists it under "Not uploaded yet" with **Upload** / **Discard**. A retry is safe: the server looks for the same `external_id` first and does not create it twice.
* **From the treadmill page:** "Today's workout" also lists mat sessions and opens `/mat?pick=<name>` with that session preselected (directly, if it is the only entry of the day).
* **Layout:** on tablets, laptops and a phone on its side the picture and timer are left and the controls right, without scrolling; upright phones keep one column.
* **Rests show the next exercise:** during a rest and the 10 s get-ready countdown the picture is that of the next exercise.
* **Installable (PWA):** the app has a web app manifest, icons (`server/pwa/`) and a service worker (`/sw.js`). On the iPhone use Share → *Add to Home Screen*;
  it then opens full screen without the browser bar. The service worker keeps exercise graphics and fonts (stale-while-revalidate) and the last `/mat` page,
  and the graphics of a workout are preloaded at its start, so a short network drop does not blank the pictures. The plan and the upload still need the network
  (no caching of API calls). Manifest, service worker and icons are public on purpose; bump `C` in `sw.js` to invalidate the cache.
* **Resume:** the running workout is checkpointed in the browser (`localStorage`) every ~2 s and on each step change. After a reload or a killed tab the start page offers **Resume** (opens paused, at the same step and second) or **Discard**; checkpoints older than 6 h are ignored. **Finish early and log** (only while paused) ends a workout and goes to the note / upload screen with the real duration.
* **Done:** note only (RPE and Feel are for runs); the upload creates a file-less WeightTraining activity in intervals.icu
  (`POST /api/mat/upload`) with the marker, so the progression continues from what you actually did.
* **Exercise graphics (optional):** put `<exercise-key>.png|jpg|webp|svg|gif` into `$KIEKERUN_IMG_DIR` (default `/data/img`),
  e.g. `dead-bug.png`, `box-step-up.png`, `side-plank-right.png`. Missing images are simply not shown.
  Every exercise of every mat workout (ME, Core, Strength, Mobility) ships with a stick-figure SVG in `./img`, generated by
  `python tools/make_mobility_img.py` (body ink, equipment and arrows teal, English tags only, no vest marking - the vest state is in the cue).
  Every head has a face (`FACES`: where it looks), and a rough orange line marks the area that is stretched, massaged or working (`ZONES`); the Get ready screen explains the colour.
  A test fails if any work or warm-up step has no graphic;
  your own file of the same name in `$KIEKERUN_IMG_DIR` takes precedence.

### Skipping ahead in a workout
Pause, then tap the chart to jump to that point, or use **+1 min / +5 min / Next block**. Only forward; the skipped stretch counts no distance or ascent, and it is logged as a gap (`gaps: [[from_s, to_s]]`): the upload leaves it out of the FIT instead of showing it as standing still, and the FIT clock has no hole. Press Resume: the belt gets the speed and incline of the block you landed in.

### Mobility M1-M5
The mobility library of the training-principles doc runs on `/mat` as kind **Mobility** (M1 Hips, M2 Calves/ankles/feet, M3 Hamstrings/glutes/back,
M4 Quads and downhill recovery, M5 Full-body reset). One-sided exercises run right, then left (5 s to switch); every exercise gets a 10 s
"Next up" with equipment and cue (5 s inside the M5 flow). Calendar marker: `KiekeRun: mobility m=3`; the MCP tool `save_mat_workout`
takes `kind: "mobility"` and `m: 1-5`. Sessions take 18-21 min including the changes.

### Login
Browsers get a real login form at `/login` (username and password fields that Safari, iCloud Keychain and other password managers can save)
and then a signed session cookie (`kr_session`, 60 days, renewed whenever a page is opened, HttpOnly, SameSite=Lax, Secure behind HTTPS).
The cookie is derived from `KIEKERUN_USER`/`KIEKERUN_PASSWORD`, so changing the password in Coolify signs every device out.
`/logout` clears it. HTTP Basic still works for scripts (`curl -u user:pass`), failed logins count towards the same per-IP lockout,
and the MCP connector path (`/mcp/<token>`) is unchanged.

