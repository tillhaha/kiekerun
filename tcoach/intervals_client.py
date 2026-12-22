"""Thin intervals.icu API client (planned workouts + activity upload).

Auth: HTTP Basic with username 'API_KEY' and your API key as password
(intervals.icu -> Settings -> Developer Settings). Athlete id '0' means 'me'.

Endpoints checked against the public OpenAPI spec (https://intervals.icu/api/v1/docs):
  GET  /athlete/{id}                    athlete profile (connection test)
  GET  /athlete/{id}/events{format}     calendar events (oldest/newest/category)
  POST /athlete/{id}/events             create one event
  PUT  /athlete/{id}/events/{eventId}   update one event
  POST /athlete/{id}/activities         upload fit/tcx/gpx (multipart 'file')

Idempotency: the bulk 'upsert' flag only matches events created by the same
OAuth application, which an API key is not, so push_planned() looks the events
up itself (by external_id) and then updates or creates them one by one.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import requests

from .intervals_text import to_intervals_text
from .models import Workout

BASE_URL = "https://intervals.icu/api/v1"


class IntervalsError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "workout"


class IntervalsClient:
    def __init__(self, api_key: str, athlete_id: str = "0", http=None, base_url: str = BASE_URL):
        if not api_key:
            raise IntervalsError("missing API key (set INTERVALS_API_KEY)")
        self.api_key = api_key
        self.athlete_id = athlete_id or "0"
        self.http = http or requests.Session()
        self.base_url = base_url.rstrip("/")

    @classmethod
    def from_env(cls, http=None) -> "IntervalsClient":
        return cls(os.environ.get("INTERVALS_API_KEY", ""), os.environ.get("INTERVALS_ATHLETE_ID", "0"), http=http)

    def _call(self, method: str, path: str, **kwargs):
        return self._request(method, f"{self.base_url}/athlete/{self.athlete_id}{path}", f"/athlete{path or ''}", **kwargs)

    def _request(self, method: str, url: str, label: str, **kwargs):
        path = label
        try:
            resp = self.http.request(method, url, auth=("API_KEY", self.api_key), timeout=30, **kwargs)
        except requests.RequestException as exc:
            raise IntervalsError(f"{method} {path} failed: {exc.__class__.__name__}") from exc
        if resp.status_code in (401, 403):
            raise IntervalsError(f"{method} {path} -> {resp.status_code}: API key or athlete id rejected", resp.status_code)
        if resp.status_code >= 400:
            raise IntervalsError(f"{method} {path} -> {resp.status_code}: {resp.text[:300]}", resp.status_code)
        return resp.json() if resp.content else None

    # --- connection test --------------------------------------------------
    def athlete(self) -> dict:
        return self._call("GET", "")

    # --- planned workouts -------------------------------------------------
    @staticmethod
    def build_event(workout: Workout, date: str) -> dict:
        return {
            "category": "WORKOUT",
            "start_date_local": f"{date}T00:00:00",
            "type": "Run",
            "name": workout.name,
            "description": to_intervals_text(workout),
            "external_id": f"tcoach-{date}-{slug(workout.name)}",
            "moving_time": workout.duration_s,
            "distance": round(workout.distance_km * 1000),  # intervals.icu cannot derive it from our step text
        }

    def list_events(self, oldest: str, newest: str, category: str | None = "WORKOUT") -> list[dict]:
        params = {"oldest": oldest, "newest": newest}
        if category:
            params["category"] = category
        try:
            return self._call("GET", "/events", params=params) or []
        except IntervalsError as exc:
            if exc.status != 404:
                raise
            return self._call("GET", "/events.json", params=params) or []  # spec path is /events{format}

    list_planned = list_events

    def push_planned(self, items: list[tuple[Workout, str]], dry_run: bool = False) -> list[dict]:
        """Create or update planned workouts (items = [(workout, 'YYYY-MM-DD'), ...]).

        Matching is by external_id, so re-sending a workout updates it in place."""
        events = [self.build_event(w, d) for w, d in items]
        if dry_run:
            return events
        dates = sorted(e["start_date_local"][:10] for e in events)
        existing = {e.get("external_id"): e for e in self.list_events(dates[0], dates[-1], category=None) if e.get("external_id")}
        out = []
        for ev in events:
            old = existing.get(ev["external_id"])
            if old:
                out.append(self._call("PUT", f"/events/{old['id']}", json=ev))
            else:
                out.append(self._call("POST", "/events", json=ev))
        return out

    # --- reading (coach connector) ----------------------------------------
    def _list_with_json_fallback(self, path: str, params: dict) -> list[dict]:
        try:
            return self._call("GET", path, params=params) or []
        except IntervalsError as exc:
            if exc.status != 404:
                raise
            return self._call("GET", path + ".json", params=params) or []  # spec path is {path}{ext}

    def list_activities(self, oldest: str, newest: str, limit: int | None = None, fields: str | None = None) -> list[dict]:
        params = {"oldest": oldest, "newest": newest}
        if limit:
            params["limit"] = limit
        if fields:
            params["fields"] = fields
        return self._list_with_json_fallback("/activities", params)

    def get_activity(self, activity_id: str, intervals: bool = True) -> dict:
        return self._request("GET", f"{self.base_url}/activity/{activity_id}", f"/activity/{activity_id}",
                             params={"intervals": "true" if intervals else "false"}) or {}

    def get_activity_file(self, activity_id: str) -> bytes:
        """The original uploaded file (FIT from Garmin; may come gzipped). Raw bytes, not JSON."""
        path = f"/activity/{activity_id}/file"
        try:
            resp = self.http.request("GET", f"{self.base_url}{path}", auth=("API_KEY", self.api_key), timeout=60)
        except requests.RequestException as exc:
            raise IntervalsError(f"GET {path} failed: {exc.__class__.__name__}") from exc
        if resp.status_code >= 400:
            raise IntervalsError(f"GET {path} -> {resp.status_code}", resp.status_code)
        return resp.content or b""

    def get_streams(self, activity_id: str, types: str) -> list[dict]:
        """Time series of one activity (time, heartrate, velocity_smooth, ...), a list of {type, data}."""
        path = f"/activity/{activity_id}/streams"
        try:
            return self._request("GET", f"{self.base_url}{path}", path, params={"types": types}) or []
        except IntervalsError as exc:
            if exc.status != 404:
                raise
            return self._request("GET", f"{self.base_url}{path}.json", path + ".json", params={"types": types}) or []

    def list_wellness(self, oldest: str, newest: str) -> list[dict]:
        return self._list_with_json_fallback("/wellness", {"oldest": oldest, "newest": newest})

    # --- calendar writes (coach connector) --------------------------------
    def upsert_event(self, ev: dict) -> dict:
        """Create or update one calendar event, matched by external_id on its day."""
        day = ev["start_date_local"][:10]
        old = next((e for e in self.list_events(day, day, category=None) if e.get("external_id") == ev["external_id"]), None)
        if old:
            return self._call("PUT", f"/events/{old['id']}", json=ev) | {"_updated": True}
        return self._call("POST", "/events", json=ev) | {"_updated": False}

    def get_event(self, event_id: int) -> dict:
        return self._call("GET", f"/events/{int(event_id)}") or {}

    def update_event(self, event_id: int, fields: dict) -> dict:
        """Partial update: fields that are not sent keep their value."""
        return self._call("PUT", f"/events/{int(event_id)}", json=fields) or {}

    def delete_event(self, event_id: int) -> None:
        self._call("DELETE", f"/events/{int(event_id)}")

    # --- activities -------------------------------------------------------
    def update_activity(self, activity_id: str, fields: dict) -> dict:
        """Partial update (icu_rpe, feel, description, carbs_ingested, ...). Not athlete-scoped in the API."""
        return self._request("PUT", f"{self.base_url}/activity/{activity_id}", f"/activity/{activity_id}", json=fields)

    def create_manual_activity(self, ev: dict) -> dict:
        """Activity without a file (strength / mat sessions): type, start, duration, name, description."""
        return self._call("POST", "/activities/manual", json=ev)

    def upload_activity(self, fit_path, name: str | None = None, description: str | None = None,
                        external_id: str | None = None, paired_event_id: int | None = None,
                        device_name: str | None = None, dry_run: bool = False) -> dict:
        path = Path(fit_path)
        params = {k: v for k, v in (("name", name), ("description", description), ("external_id", external_id),
                                    ("paired_event_id", paired_event_id), ("device_name", device_name)) if v}
        if dry_run:
            return {"would_upload": path.name, "bytes": path.stat().st_size, "params": params}
        with path.open("rb") as fh:
            return self._call("POST", "/activities", params=params, files={"file": (path.name, fh)})
