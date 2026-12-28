"""Read-only MCP server (Streamable HTTP, stateless JSON) that lets the coach read intervals.icu.

Read tools:  get_activities, get_activity, get_activity_streams, get_wellness, get_plan_vs_actual.
Write tools (only when MCP_ALLOW_WRITE=1): save_treadmill_workout, save_planned_workout,
save_note, delete_planned_workout, delete_note, save_season_phase, save_week_targets,
delete_season_entries. They only touch planned WORKOUT entries, NOTE markers and the season plan
(PLAN phases, TARGET weeks, recovery-week notes); they cannot change activities, wellness data or races.
Workouts and notes are deleted only when this app created them; season-plan entries may be deleted
whoever created them (the intervals.icu plan generator writes them), but only from today on.

Auth is a secret in the URL path (env MCP_TOKEN), because claude.ai's custom connectors take a URL
and cannot send our Basic-Auth login. Anyone with the URL can read your training data (and plan
workouts if writing is on), so treat it like a password and rotate MCP_TOKEN if it leaks.
"""
from __future__ import annotations

import json
import math
import re
import struct
from datetime import timedelta
from typing import Callable

from server.ratelimit import RateLimiter
from tcoach.coach_data import (ACTIVITY_FIELDS, RECOVERY_WORDS, SEASON_CATEGORIES, STREAM_TYPES, parse_day, plan_vs_actual, resolve_range, summarize_activity,
                               summarize_activity_detail, summarize_season, summarize_streams, summarize_wellness, summarize_workout_doc, summarize_zones)
from tcoach.fit_sensors import device_infos, hr_source
from tcoach.intervals_client import IntervalsClient, IntervalsError, slug
from tcoach.intervals_text import to_intervals_text
from tcoach.machine import has_errors, validate
from tcoach import mat as matmod
from tcoach.models import Workout

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_LIMIT = 200

_RANGE = {
    "oldest": {"type": "string", "description": "First day, YYYY-MM-DD (default: 14 days before newest)"},
    "newest": {"type": "string", "description": "Last day, YYYY-MM-DD (default: today)"},
}
TOOLS = [
    {"name": "get_activities",
     "description": "Completed activities from intervals.icu (all sources: KiekeRun treadmill uploads, Garmin, anything else), "
                    "newest first. Distance, duration, pace, HR, elevation, load, RPE, feel, carbs, notes, source device.",
     "inputSchema": {"type": "object", "properties": {**_RANGE, "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT,
                     "description": "Max activities (default 60)"}}}},
    {"name": "get_activity",
     "description": "One activity in detail incl. intervals/laps and HR zone times. Use the id from get_activities. "
                    "hr_source says where the heart rate came from: chest (external strap/sensor, reliable), wrist (watch's "
                    "optical sensor: treat HR, drift and zones with caution) or unknown.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "get_activity_streams",
     "description": "Heart rate over time (plus speed km/h and grade %) of one activity, averaged per step_s seconds, as rows "
                    "[t_s, hr, speed_kmh, grade_pct]. Use it to see drift, recovery between blocks or HR per treadmill block "
                    "instead of only the block average from get_activity. Optional window start_s..end_s (seconds from start) "
                    "to zoom into one block. Up to 600 rows; the step is raised automatically for long activities.",
     "inputSchema": {"type": "object", "required": ["id"], "properties": {
         "id": {"type": "string"},
         "step_s": {"type": "integer", "minimum": 5, "maximum": 600, "description": "Seconds per row (default 30)"},
         "start_s": {"type": "integer", "minimum": 0}, "end_s": {"type": "integer", "minimum": 1}}}},
    {"name": "get_wellness",
     "description": "Daily fitness and wellness: CTL, ATL, form (TSB), ramp rate, HRV, resting HR, sleep, readiness, weight, steps.",
     "inputSchema": {"type": "object", "properties": _RANGE}},
    {"name": "get_zones",
     "description": "Training zones as set in intervals.icu per sport: HR zones (upper limits in bpm, last = max HR), LTHR, "
                    "threshold pace, pace and power zones. Use these instead of guessing when writing zone-based workouts.",
     "inputSchema": {"type": "object", "properties": {"sport": {"type": "string", "description": "e.g. Run, Ride (default: all)"}}}},
    {"name": "get_planned_workout",
     "description": "One planned calendar workout as intervals.icu understood it: description plus the structured steps with their "
                    "targets (hr / pace / power / %). Use it after saving to check that a step carries an HR or pace target and "
                    "not power, because that is what the Garmin receives. event_id from get_plan_vs_actual or a save result.",
     "inputSchema": {"type": "object", "properties": {"event_id": {"type": "integer"}}, "required": ["event_id"]}},
    {"name": "get_season_plan",
     "description": "Annual training plan (Saisonplanung) from the intervals.icu calendar: season start, phases (PLAN), weekly "
                    "targets (TARGET: load / hours / km when set), recovery weeks, races (RACE_A/B/C), with week number, phase and "
                    "weeks to the A race per week. Default window: 60 days back to 330 days ahead.",
     "inputSchema": {"type": "object", "properties": _RANGE}},
    {"name": "get_plan_vs_actual",
     "description": "Per day: planned calendar entries (workouts, races, notes) next to the activities actually done. "
                    "Planned workouts get status done / open / no paired activity.",
     "inputSchema": {"type": "object", "properties": _RANGE}},
    {"name": "get_mat_progress",
     "description": "Progress of the mat workouts in KiekeRun: for 'me' (Muscular Endurance, WO 1-14, one block of 8-14 weekly "
                    "sessions), 'core15', 'strength', 'mobility' and 'calves' the last done session (from activities) and the already planned ones (from the calendar), "
                    "plus next_wo for ME. Use it before planning a week so the progression continues (WO + 1 per weekly session; "
                    "after a missed week go back two WOs; recovery weeks: Core with 2 rounds).",
     "inputSchema": {"type": "object", "properties": {}}},
]


READ_ONLY = {"readOnlyHint": True}
for _t in TOOLS:
    _t["annotations"] = READ_ONLY

WORKOUT_TYPES = ("Run", "TrailRun", "VirtualRun", "Walk", "Hike", "Ride", "VirtualRide", "Swim", "WeightTraining",
                 "Workout", "Yoga", "Other")
OWN_PREFIXES = ("tcoach-", "coach-", "mat-")  # delete_planned_workout only touches entries created here (mat- = save_mat_workout)
OWN_NOTE_PREFIX = "coach-note-"  # delete_note only touches notes created here
MAX_AHEAD_DAYS = 400
WRITE_RATE = RateLimiter(limit=30, window_s=3600)  # all writes together, per hour

_DATE = {"type": "string", "description": "Day of the workout, YYYY-MM-DD (yesterday up to 400 days ahead)"}
WRITE_TOOLS = [
    {"name": "save_mat_workout",
     "description": "Plan a KiekeRun mat workout (no treadmill) in the intervals.icu calendar as a WeightTraining entry. "
                    "kind 'me' = Muscular Endurance with wo 1-14 (the progression: load, rests and exercises per WO are built in; "
                    "optional sets 4-8), kind 'core15' = Core 15 (rounds 2-4, default 3; hard=true for 45 s/5 s) or kind "
                    "'strength' = Uphill Athlete Stage 3 at home with a weight vest (rounds 3-5, default 4; vest = kg, default 8, "
                    "0 = none): step-up, push-up, step-down, push-up, lunge per round, then without the vest 3 circuit rounds of single-leg RDL, one-arm row (both with a loaded backpack), Nordic curl and calf raise, or "
                    "'mobility' = the mobility library with m 1-5 (M1 Hips, M2 Calves/ankles/feet, M3 Hamstrings/glutes/back, "
                    "M4 Quads and downhill recovery, M5 Full-body reset; about 18-21 min with ball, roller and band), or "
                    "'calves' = Calves and hips, the short calf / Achilles and hip stability block after an easy run, planned twice a week "
                    "(rounds 1-3, default 2, about 13 min, no weight; the strength workout already counts as one of the two). "
                    "KiekeRun runs it with timers from the marker line it writes into the description. "
                    "Saving the same name on the same day updates it in place. Use get_mat_progress first to pick the next WO.",
     "inputSchema": {"type": "object", "required": ["date", "kind"], "properties": {
         "date": _DATE, "kind": {"type": "string", "enum": ["me", "core15", "strength", "mobility", "calves"]},
         "wo": {"type": "integer", "minimum": 1, "maximum": 14}, "sets": {"type": "integer", "minimum": 4, "maximum": 8},
         "rounds": {"type": "integer", "minimum": 1, "maximum": 5}, "hard": {"type": "boolean"},
         "vest": {"type": "integer", "minimum": 0, "maximum": 20, "description": "strength only: weight vest in kg"},
         "m": {"type": "integer", "minimum": 1, "maximum": 5, "description": "mobility only: M1-M5"},
         "notes": {"type": "string", "maxLength": 1000}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}},
    {"name": "save_treadmill_workout",
     "description": "Plan a treadmill workout for KiekeRun in the intervals.icu calendar. Blocks have speed (km/h) and incline (%) "
                    "and are checked against the treadmill limits. Saving the same name on the same day updates it in place. "
                    "KiekeRun loads it with the 'Today's workout' button. The block label is only the description "
                    "(e.g. 'Steady Vertical'): time, km/h, min/km and incline are written into the calendar text automatically as "
                    "'<label> 30 min @ 5.5 km/h (10:55 min/km) @ 15% incline', so do not put them in the label. "
                    "Zone info belongs in notes. A fueling plan goes into 'fuel' (shown in KiekeRun as an overview and as reminders "
                    "during the run, times are workout time). Amounts are fractions of one FULL flask per Tito's nutrition principles: "
                    "kind 'gel' (1 flask = 110 g powder, 150 ml) or 'drink' (1 flask = 37.5 g powder, 500 ml); carbs_g and fluid_ml are "
                    "derived. 'note' is free text for the sugar mix version (e.g. 'V4-Mix', 'V3-Mix'). "
                    "[{at:'20:00', kind:'gel', flask:1, note:'V4-Mix'}] or repeating "
                    "[{every:'20:00', from?:'10:00', until?:'2:00:00', kind:'drink', flask:0.5, note:'V3-Mix'}]. "
                    "kind/flask are optional; without them give carbs_g / fluid_ml directly.",
     "inputSchema": {"type": "object", "required": ["date", "workout"], "properties": {
         "date": _DATE,
         "workout": {"type": "object", "required": ["name", "blocks"], "description":
                     "{name, notes?, blocks:[{label, duration:'mm:ss' or 'h:mm:ss', speed:km/h, incline:%} or "
                     "{repeat:N, label?, blocks:[...]}], fuel?:[{at|every, kind?:'gel'|'drink', flask?:0-4, carbs_g?, fluid_ml?, note?}]}", "properties": {
                         "name": {"type": "string"}, "notes": {"type": "string"}, "blocks": {"type": "array"},
                         "fuel": {"type": "array", "maxItems": 60}}}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}},
    {"name": "save_planned_workout",
     "description": "Plan any other workout (outdoor run, strength, mobility, rest-day note as a workout) in the intervals.icu calendar. "
                    "Description is intervals.icu workout text: one step per line starting with '- ' (e.g. '- 15m Z2 Pace' or '- 15m Z2 HR'), "
                    "ALWAYS name the target type after a zone (Pace or HR): a bare '- 15m Z2' is exported to the Garmin as a POWER target "
                    "and makes the watch alarm about watts all run long. "
                    "free text above it is shown as notes. Saving the same name on the same day updates it in place.",
     "inputSchema": {"type": "object", "required": ["date", "name"], "properties": {
         "date": _DATE, "name": {"type": "string", "maxLength": 120},
         "type": {"type": "string", "enum": list(WORKOUT_TYPES), "description": "Default Run"},
         "description": {"type": "string", "maxLength": 5000},
         "duration_min": {"type": "number", "minimum": 1, "maximum": 1440},
         "load": {"type": "number", "minimum": 0, "maximum": 1000, "description": "Planned training load"},
         "carbs_per_h": {"type": "number", "minimum": 0, "maximum": 200, "description": "Planned carbs in g per hour"}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}},
    {"name": "save_note",
     "description": "Add a plain NOTE to the intervals.icu calendar: title + description, no duration, no load, "
                    "no compliance math. Use this for rest days, reminders, race-week markers or anything that is "
                    "not a workout. Saving the same name on the same day updates it in place.",
     "inputSchema": {"type": "object", "required": ["date", "name"], "properties": {
         "date": _DATE, "name": {"type": "string", "maxLength": 120},
         "description": {"type": "string", "maxLength": 5000}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}},
    {"name": "delete_planned_workout",
     "description": "Delete a planned workout that was created through this connector or KiekeRun (not races, notes or other calendar "
                    "entries) and that is today or later. Use event_id from get_plan_vs_actual or a save result.",
     "inputSchema": {"type": "object", "required": ["event_id"], "properties": {"event_id": {"type": "integer"}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True}},
    {"name": "delete_note",
     "description": "Delete a calendar NOTE that was created through this connector (save_note) and that is today or later. "
                    "Use event_id from get_plan_vs_actual or a save result.",
     "inputSchema": {"type": "object", "required": ["event_id"], "properties": {"event_id": {"type": "integer"}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True}},
    {"name": "save_season_phase",
     "description": "Create or update one phase of the season plan (intervals.icu PLAN entry, shown as a band over the calendar). "
                    "start and end are the first and last day of the phase (inclusive; end is usually a Sunday). The description "
                    "should start with the phase name and a colon, e.g. 'Build 1: Z3 5-10 %, ME', because get_season_plan reads "
                    "the phase name from the text before the colon. Pass event_id to change an existing phase (also one made "
                    "by the intervals.icu plan generator); without it a new phase is created, or the one this connector "
                    "created with the same name on the same start day is updated.",
     "inputSchema": {"type": "object", "required": ["start", "end", "description"], "properties": {
         "start": _DATE, "end": _DATE, "name": {"type": "string", "maxLength": 120, "description": "Default: the season name, e.g. UTMB"},
         "description": {"type": "string", "maxLength": 2000}, "event_id": {"type": "integer"}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}},
    {"name": "save_week_targets",
     "description": "Set the weekly targets of the season plan (intervals.icu TARGET entries) for up to 60 weeks in one call. "
                    "Each week: week_start (a Monday), and any of hours, load, km. recovery: true adds an 'Erholungswoche' "
                    "note in that week (how get_season_plan and intervals.icu mark recovery weeks), recovery: false removes "
                    "recovery notes in that week. An existing TARGET on that Monday is updated (whoever created it), "
                    "otherwise one is created.",
     "inputSchema": {"type": "object", "required": ["weeks"], "properties": {
         "type": {"type": "string", "enum": list(WORKOUT_TYPES), "description": "Sport of the targets, default Run"},
         "weeks": {"type": "array", "minItems": 1, "maxItems": 60, "items": {"type": "object", "required": ["week_start"], "properties": {
             "week_start": _DATE, "hours": {"type": "number", "minimum": 0, "maximum": 60},
             "load": {"type": "number", "minimum": 0, "maximum": 3000}, "km": {"type": "number", "minimum": 0, "maximum": 1000},
             "recovery": {"type": "boolean"}}}}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}},
    {"name": "delete_season_entries",
     "description": "Delete season-plan entries by event_id (up to 100 per call): PLAN phases, TARGET weeks and recovery-week "
                    "notes ('Erholungswoche' etc.), also ones made by the intervals.icu plan generator. Only entries starting "
                    "today or later; races, workouts, the season start and other notes are refused. Use event_ids from "
                    "get_season_plan.",
     "inputSchema": {"type": "object", "required": ["event_ids"], "properties": {
         "event_ids": {"type": "array", "minItems": 1, "maxItems": 100, "items": {"type": "integer"}}}},
     "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True}},
]
WRITE_NAMES = {t["name"] for t in WRITE_TOOLS}


def tools_for(allow_write: bool) -> list[dict]:
    return TOOLS + WRITE_TOOLS if allow_write else TOOLS


class ToolError(Exception):
    pass


ZONE_STEP = re.compile(r"^\s*-.*\bZ[1-7]\b", re.I)
TARGET_TYPE = re.compile(r"\b(pace|hr|lthr|power|w|watts?)\b|%", re.I)
_LABEL_TAIL = re.compile(r"\s+\d+(?::\d{2})?\s*(?:min|s)\s*@\s*\d+(?:[.,]\d+)?\s*km/h\b.*$", re.I)


def clean_labels(node):
    """The server writes '<label> <time> @ <speed> km/h (<pace> min/km) @ <incline>% incline' itself. If the
    caller already put that into the label, keep only the description so the numbers are not written twice."""
    if isinstance(node, dict):
        out = {k: clean_labels(v) if k == "blocks" else v for k, v in node.items()}
        if isinstance(out.get("label"), str):
            out["label"] = _LABEL_TAIL.sub("", out["label"]).strip() or out["label"]
        return out
    if isinstance(node, list):
        return [clean_labels(x) for x in node]
    return node


def _text(obj) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(obj, ensure_ascii=False, separators=(",", ":"))}]}


def _check_date(v, today: str) -> str:
    d, t = parse_day(v, "date"), parse_day(today, "today")
    if d < t - timedelta(days=1) or d > t + timedelta(days=MAX_AHEAD_DAYS):
        raise ValueError("date must be between yesterday and 400 days ahead")
    return d.isoformat()


def _day(e: dict) -> str:
    return (e.get("start_date_local") or "")[:10]


def _is_recovery_note(e: dict) -> bool:
    return any(w in (e.get("name") or "").lower() for w in RECOVERY_WORDS)


def _season_name(cl: IntervalsClient, day: str) -> str:
    """Name of the season (SEASON_START) the phase belongs to, so new phases look like the generator's."""
    t = parse_day(day, "day")
    evs = cl.list_events((t - timedelta(days=400)).isoformat(), day, category=None)
    starts = [e for e in evs if e.get("category") == "SEASON_START"]
    return (max(starts, key=_day).get("name") if starts else None) or "Season"


def _write(name: str, args: dict, cl: IntervalsClient, today: str) -> dict:
    wait = WRITE_RATE.hit("all")
    if wait:
        raise ToolError(f"too many calendar changes, try again in {wait} s")
    if name == "save_treadmill_workout":
        day = _check_date(args.get("date"), today)
        raw = args.get("workout")
        if not isinstance(raw, dict):
            raise ValueError("workout must be an object")
        w = Workout.from_dict(clean_labels(raw))
        issues = validate(w)
        if has_errors(issues):
            raise ValueError("; ".join(str(i) for i in issues))
        ev = cl.push_planned([(w, day)])[0]
        return _text({"saved": True, "event_id": ev.get("id"), "date": day, "name": w.name,
                      "duration_min": round(w.duration_s / 60.0, 1), "description": to_intervals_text(w)})
    if name == "save_mat_workout":
        day = _check_date(args.get("date"), today)
        kind = args.get("kind")
        kw = {k: args.get(k) for k in ("wo", "sets", "rounds", "vest", "m") if args.get(k) is not None}
        if args.get("hard"):
            kw["hard"] = True
        if kind == "me" and "wo" not in kw:
            raise ValueError("wo (1-14) is required for kind me")
        if kind == "mobility" and "m" not in kw:
            raise ValueError("m (1-5) is required for kind mobility")
        w = matmod.build(kind, **kw)
        notes = args.get("notes") or ""
        if not isinstance(notes, str) or len(notes) > 1000:
            raise ValueError("notes must be text of at most 1000 characters")
        desc = matmod.marker(kind, **kw) + "\n" + matmod.overview(w) + (("\n\n" + notes) if notes else "")
        ev = {"category": "WORKOUT", "start_date_local": f"{day}T00:00:00", "type": "WeightTraining", "name": w["name"],
              "description": desc, "moving_time": round(w["duration_s"]), "external_id": f"mat-{day}-{slug(w['name'])}"}
        res = cl.upsert_event(ev)
        return _text({"saved": True, "updated_existing": bool(res.get("_updated")), "event_id": res.get("id"),
                      "date": day, "name": w["name"], "duration_min": round(w["duration_s"] / 60)})
    if name == "save_planned_workout":
        day = _check_date(args.get("date"), today)
        title = str(args.get("name") or "").strip()
        if not title or len(title) > 120:
            raise ValueError("name is required (max 120 characters)")
        typ = args.get("type", "Run")
        if typ not in WORKOUT_TYPES:
            raise ValueError("type must be one of: " + ", ".join(WORKOUT_TYPES))
        desc = args.get("description") or ""
        if not isinstance(desc, str) or len(desc) > 5000:
            raise ValueError("description must be text of at most 5000 characters")
        ev = {"category": "WORKOUT", "start_date_local": f"{day}T00:00:00", "type": typ, "name": title,
              "description": desc, "external_id": f"coach-{day}-{slug(title)}"}
        for key, field, lo, hi, mult in (("duration_min", "moving_time", 1, 1440, 60), ("load", "icu_training_load", 0, 1000, 1),
                                         ("carbs_per_h", "carbs_per_hour", 0, 200, 1)):
            if args.get(key) is not None:
                v = args[key]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
                    raise ValueError(f"{key} must be a number {lo}-{hi}")
                ev[field] = round(v * mult) if mult != 1 else v
        res = cl.upsert_event(ev)
        out = {"saved": True, "updated_existing": bool(res.get("_updated")), "event_id": res.get("id"),
               "date": day, "name": title}
        bare = [ln.strip() for ln in desc.splitlines() if ZONE_STEP.search(ln) and not TARGET_TYPE.search(ln)]
        if bare:
            out["warning"] = ("these steps have a zone but no target type; intervals.icu sends them to Garmin as power targets "
                              "(watt alarms). Add 'Pace' or 'HR' and save again: " + " | ".join(bare[:5]))
        return _text(out)
    if name == "save_note":
        day = _check_date(args.get("date"), today)
        title = str(args.get("name") or "").strip()
        if not title or len(title) > 120:
            raise ValueError("name is required (max 120 characters)")
        desc = args.get("description") or ""
        if not isinstance(desc, str) or len(desc) > 5000:
            raise ValueError("description must be text of at most 5000 characters")
        ev = {"category": "NOTE", "start_date_local": f"{day}T00:00:00", "name": title,
              "description": desc, "external_id": f"coach-note-{day}-{slug(title)}"}
        res = cl.upsert_event(ev)
        return _text({"saved": True, "updated_existing": bool(res.get("_updated")), "event_id": res.get("id"),
                      "date": day, "name": title})
    if name == "delete_planned_workout":
        eid = args.get("event_id")
        if isinstance(eid, bool) or not isinstance(eid, int) or eid <= 0:
            raise ValueError("event_id must be a positive integer")
        ev = cl.get_event(eid)
        ext = str(ev.get("external_id") or "")
        if ev.get("category") != "WORKOUT" or not ext.startswith(OWN_PREFIXES):
            raise ValueError("only workouts created through this connector or KiekeRun can be deleted")
        if (ev.get("start_date_local") or "")[:10] < today:
            raise ValueError("past workouts are not deleted")
        cl.delete_event(eid)
        return _text({"deleted": True, "event_id": eid, "name": ev.get("name"), "date": (ev.get("start_date_local") or "")[:10]})
    if name == "delete_note":
        eid = args.get("event_id")
        if isinstance(eid, bool) or not isinstance(eid, int) or eid <= 0:
            raise ValueError("event_id must be a positive integer")
        ev = cl.get_event(eid)
        ext = str(ev.get("external_id") or "")
        if ev.get("category") != "NOTE" or not ext.startswith(OWN_NOTE_PREFIX):
            raise ValueError("only notes created through this connector can be deleted")
        if (ev.get("start_date_local") or "")[:10] < today:
            raise ValueError("past notes are not deleted")
        cl.delete_event(eid)
        return _text({"deleted": True, "event_id": eid, "name": ev.get("name"), "date": (ev.get("start_date_local") or "")[:10]})
    if name == "save_season_phase":
        start, end = _check_date(args.get("start"), today), _check_date(args.get("end"), today)
        if end < start:
            raise ValueError("end must not be before start")
        desc = args.get("description")
        if not isinstance(desc, str) or not desc.strip() or len(desc) > 2000:
            raise ValueError("description is required (max 2000 characters)")
        title = str(args.get("name") or "").strip() or _season_name(cl, start)
        if len(title) > 120:
            raise ValueError("name must be at most 120 characters")
        # intervals.icu stores a phase's end as the day after its last day (the next phase's start)
        end_excl = (parse_day(end, "end") + timedelta(days=1)).isoformat()
        ev = {"category": "PLAN", "start_date_local": f"{start}T00:00:00", "end_date_local": f"{end_excl}T00:00:00",
              "name": title, "description": desc.strip()}
        eid = args.get("event_id")
        if eid is not None:
            if isinstance(eid, bool) or not isinstance(eid, int) or eid <= 0:
                raise ValueError("event_id must be a positive integer")
            old = cl.get_event(eid)
            if old.get("category") != "PLAN":
                raise ValueError("event is not a season phase (PLAN)")
            res = cl._call("PUT", f"/events/{eid}", json=ev) | {"_updated": True}
        else:
            ev["external_id"] = f"coach-plan-{start}-{slug(desc.split(':')[0])}"
            res = cl.upsert_event(ev)
        return _text({"saved": True, "updated_existing": bool(res.get("_updated")), "event_id": res.get("id"),
                      "start": start, "end": end, "description": desc.strip()})
    if name == "save_week_targets":
        weeks = args.get("weeks")
        if not isinstance(weeks, list) or not 1 <= len(weeks) <= 60:
            raise ValueError("weeks must be a list of 1-60 weeks")
        typ = args.get("type", "Run")
        if typ not in WORKOUT_TYPES:
            raise ValueError("type must be one of: " + ", ".join(WORKOUT_TYPES))
        clean = []
        for w in weeks:
            if not isinstance(w, dict):
                raise ValueError("each week must be an object")
            day = _check_date(w.get("week_start"), today)
            if parse_day(day, "week_start").weekday() != 0:
                raise ValueError(f"week_start {day} is not a Monday")
            fields = {}
            for key, field, hi, mult in (("hours", "time_target", 60, 3600), ("load", "load_target", 3000, 1), ("km", "distance_target", 1000, 1000)):
                v = w.get(key)
                if v is None:
                    continue
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= hi:
                    raise ValueError(f"{key} must be a number 0-{hi}")
                fields[field] = round(v * mult)
            rec = w.get("recovery")
            if rec is not None and not isinstance(rec, bool):
                raise ValueError("recovery must be true or false")
            if not fields and rec is None:
                raise ValueError(f"week {day}: give hours, load, km or recovery")
            clean.append((day, fields, rec))
        first, last = clean[0][0], max(c[0] for c in clean)
        last_end = (parse_day(last, "d") + timedelta(days=6)).isoformat()
        existing = cl.list_events(min(c[0] for c in clean), last_end, category=None)
        out = []
        for day, fields, rec in clean:
            wk_end = (parse_day(day, "d") + timedelta(days=6)).isoformat()
            row = {"week_start": day}
            if fields:
                ev = {"category": "TARGET", "type": typ, "name": "Weekly", "start_date_local": f"{day}T00:00:00",
                      "end_date_local": f"{(parse_day(day, 'd') + timedelta(days=1)).isoformat()}T00:00:00", **fields}
                old = next((e for e in existing if e.get("category") == "TARGET" and _day(e) == day
                            and e.get("type", typ) == typ), None)
                if old:
                    res = cl._call("PUT", f"/events/{old['id']}", json=ev)
                    row["updated_existing"] = True
                else:
                    res = cl._call("POST", "/events", json={**ev, "external_id": f"coach-target-{day}-{slug(typ)}"})
                row["event_id"] = (res or {}).get("id")
                row.update({k: w for k, w in (("hours", fields.get("time_target", 0) / 3600 if "time_target" in fields else None),
                                               ("load", fields.get("load_target")), ("km", fields.get("distance_target", 0) / 1000
                                                                                     if "distance_target" in fields else None)) if w is not None})
            if rec is not None:
                notes = [e for e in existing if e.get("category") == "NOTE" and day <= _day(e) <= wk_end and _is_recovery_note(e)]
                if rec and not notes:
                    cl._call("POST", "/events", json={"category": "NOTE", "start_date_local": f"{day}T00:00:00",
                                                      "name": "Erholungswoche", "description": "",
                                                      "external_id": f"coach-note-{day}-erholungswoche"})
                if not rec:
                    for n in notes:
                        if _day(n) >= today:
                            cl.delete_event(n["id"])
                row["recovery"] = rec
            out.append(row)
        return _text({"saved": len(out), "weeks": out})
    if name == "delete_season_entries":
        ids = args.get("event_ids")
        if not isinstance(ids, list) or not 1 <= len(ids) <= 100:
            raise ValueError("event_ids must be a list of 1-100 ids")
        done, refused = [], []
        for eid in ids:
            if isinstance(eid, bool) or not isinstance(eid, int) or eid <= 0:
                refused.append({"event_id": eid, "reason": "not a positive integer"})
                continue
            try:
                ev = cl.get_event(eid)
            except IntervalsError:
                refused.append({"event_id": eid, "reason": "not found"})
                continue
            cat = ev.get("category")
            if not (cat in ("PLAN", "TARGET") or (cat == "NOTE" and _is_recovery_note(ev))):
                refused.append({"event_id": eid, "reason": f"{cat} entries are not season-plan entries"})
                continue
            if _day(ev) < today:
                refused.append({"event_id": eid, "reason": "starts before today"})
                continue
            cl.delete_event(eid)
            done.append({"event_id": eid, "category": cat, "date": _day(ev)})
        return _text({"deleted": done, "refused": refused})
    raise ToolError(f"unknown tool: {name}")


_HR_SOURCE_CACHE: dict[str, dict] = {}


def activity_hr_source(cl: IntervalsClient, aid: str, device: str | None = None) -> dict:
    """chest / wrist / unknown from the device_info of the original FIT. KiekeRun treadmill runs always use the strap."""
    if aid in _HR_SOURCE_CACHE:
        return _HR_SOURCE_CACHE[aid]
    if device is None:
        a = cl.get_activity(aid, intervals=False)
        device = a.get("device_name") or a.get("source")
    if device == "KiekeRun":
        res = {"hr_source": "chest", "hr_sensors": [{"name": "KiekeRun (Brustgurt)"}]}
    else:
        try:
            res = hr_source(device_infos(cl.get_activity_file(aid)))
        except (IntervalsError, ValueError, IndexError, struct.error) as exc:
            return {"hr_source": "unknown", "hr_source_note": f"original file not readable: {str(exc)[:80]}"}
    if len(_HR_SOURCE_CACHE) > 500:
        _HR_SOURCE_CACHE.clear()
    _HR_SOURCE_CACHE[aid] = res
    return res


def call_tool(name: str, args: dict, cl: IntervalsClient, today: str, allow_write: bool = False) -> dict:
    try:
        if name in WRITE_NAMES:
            if not allow_write:
                raise ToolError("writing is disabled on this server (set MCP_ALLOW_WRITE=1)")
            return _write(name, args, cl, today)
        if name == "get_mat_progress":
            return _text(matmod.progress(cl, today))
        if name == "get_activities":
            oldest, newest = resolve_range(args, today)
            limit = args.get("limit", 60)
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
                raise ValueError(f"limit must be 1-{MAX_LIMIT}")
            acts = cl.list_activities(oldest, newest, limit=limit, fields=ACTIVITY_FIELDS)
            return _text({"oldest": oldest, "newest": newest, "count": len(acts), "activities": [summarize_activity(a) for a in acts]})
        if name == "get_activity":
            aid = str(args.get("id") or "").strip()
            if not aid or "/" in aid or len(aid) > 40:
                raise ValueError("id is required")
            a = cl.get_activity(aid)
            return _text(summarize_activity_detail(a) | activity_hr_source(cl, aid, a.get("device_name") or a.get("source") or ""))
        if name == "get_activity_streams":
            aid = str(args.get("id") or "").strip()
            if not aid or "/" in aid or len(aid) > 40:
                raise ValueError("id is required")
            ints = {}
            for k, dflt, lo in (("step_s", 30, 5), ("start_s", 0, 0), ("end_s", None, 1)):
                v = args.get(k, dflt)
                if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < lo or v > 86400):
                    raise ValueError(f"{k} must be a whole number of seconds >= {lo}")
                ints[k] = v
            out = summarize_streams(cl.get_streams(aid, STREAM_TYPES), ints["step_s"], ints["start_s"], ints["end_s"])
            if "error" in out:
                raise ValueError(out["error"])
            return _text({"activity_id": aid, **out})
        if name == "get_wellness":
            oldest, newest = resolve_range(args, today)
            rows = [summarize_wellness(w) for w in cl.list_wellness(oldest, newest)]
            return _text({"oldest": oldest, "newest": newest, "days": rows})
        if name == "get_zones":
            sport = args.get("sport")
            if sport is not None and not isinstance(sport, str):
                raise ValueError("sport must be text")
            return _text(summarize_zones(cl.athlete(), sport))
        if name == "get_planned_workout":
            eid = args.get("event_id")
            if isinstance(eid, bool) or not isinstance(eid, int) or eid <= 0:
                raise ValueError("event_id must be a positive integer")
            ev = cl.get_event(eid)
            if ev.get("category") != "WORKOUT":
                raise ValueError("event is not a planned workout")
            return _text(summarize_workout_doc(ev))
        if name == "get_season_plan":
            t = parse_day(today, "today")
            a = dict(args)
            if not a.get("oldest") and not a.get("newest"):
                a["oldest"], a["newest"] = (t - timedelta(days=60)).isoformat(), (t + timedelta(days=330)).isoformat()
            elif not a.get("newest"):
                a["newest"] = (parse_day(a["oldest"], "oldest") + timedelta(days=MAX_RANGE_DAYS)).isoformat()
            elif not a.get("oldest"):
                a["oldest"] = (parse_day(a["newest"], "newest") - timedelta(days=MAX_RANGE_DAYS)).isoformat()
            oldest, newest = resolve_range(a, today)
            events = [e for e in cl.list_events(oldest, newest, category=None) if e.get("category") in SEASON_CATEGORIES]
            return _text({"oldest": oldest, "newest": newest, **summarize_season(events, today)})
        if name == "get_plan_vs_actual":
            oldest, newest = resolve_range(args, today)
            events = cl.list_events(oldest, newest, category=None)
            acts = cl.list_activities(oldest, newest, fields=ACTIVITY_FIELDS)
            return _text({"oldest": oldest, "newest": newest, "days": plan_vs_actual(events, acts, today)})
    except (ValueError, KeyError, TypeError) as exc:
        raise ToolError(str(exc))
    except IntervalsError as exc:
        raise ToolError(f"intervals.icu error: {exc}")
    raise ToolError(f"unknown tool: {name}")


def _ok(id_, result):
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _err(id_, code, message):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def handle(msg, get_client: Callable[[], IntervalsClient], today: Callable[[], str], allow_write: bool = False):
    """One JSON-RPC message -> response dict, or None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _err(None, -32600, "invalid request")
    method, id_ = msg.get("method"), msg.get("id")
    if id_ is None:  # notification (initialized, cancelled, ...): nothing to answer
        return None
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if method == "initialize":
        want = params.get("protocolVersion")
        return _ok(id_, {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                         "capabilities": {"tools": {}},
                         "serverInfo": {"name": "kiekerun-coach", "version": "1.0"},
                         "instructions": "Tito's intervals.icu data: activities from all sources, wellness/fitness, planned "
                                         "workouts. Dates are local, YYYY-MM-DD."
                                         + (" Calendar writes are enabled for planned workouts and notes." if allow_write else " Read-only.")})
    if method == "ping":
        return _ok(id_, {})
    if method == "tools/list":
        return _ok(id_, {"tools": tools_for(allow_write)})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        if name not in {t["name"] for t in tools_for(True)}:
            return _err(id_, -32602, f"unknown tool: {name}")
        try:
            return _ok(id_, call_tool(name, args, get_client(), today(), allow_write))
        except ToolError as exc:
            return _ok(id_, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
    return _err(id_, -32601, f"method not found: {method}")
