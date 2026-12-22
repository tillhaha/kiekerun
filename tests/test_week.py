"""Week view: /api/week and moving a planned workout."""
from datetime import datetime, timedelta

import pytest

import server.app as appmod
from tests.test_mat import AUTH, FakeResp, make3  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(appmod, "today_local", lambda: "2026-12-22")


def ev(i, day, name, desc="", typ="Run", **kw):
    return {"id": i, "category": "WORKOUT", "start_date_local": day + "T00:00:00", "name": name, "description": desc, "type": typ, "moving_time": 3000, **kw}


def test_week_groups_days_and_marks_done(make3):  # noqa: F811
    events = [ev(1, "2026-12-21", "Z1 Easy", "- 50m Z1 HR"),
              ev(2, "2026-12-22", "Core 15", "KiekeRun: core15 rounds=3", "WeightTraining"),
              ev(3, "2026-12-22", "Hill run", "- 10m 8 km/h @ 5% incline"),
              ev(4, "2026-12-22", "M3", "KiekeRun: mobility m=3", "WeightTraining"),
              ev(5, "2026-12-26", "Gym", "legs", "WeightTraining"),
              {"id": 9, "category": "TARGET", "start_date_local": "2026-12-21T00:00:00", "name": "Weekly"}]
    acts = [{"id": "a1", "type": "Run", "start_date_local": "2026-12-21T12:00:00", "paired_event_id": 1, "moving_time": 2800},
            {"id": "a2", "type": "WeightTraining", "start_date_local": "2026-12-22T18:00:00", "description": "KiekeRun: mobility m=3", "moving_time": 1000},
            {"id": "a3", "type": "Ride", "name": "Commute", "start_date_local": "2026-12-22T08:00:00", "moving_time": 1200, "distance": 6400}]
    c, http = make3({("GET", "/events"): FakeResp(200, events), ("GET", "/activities"): FakeResp(200, acts)})
    w = c.get("/api/week", headers=AUTH).json()
    assert w["start"] == "2026-12-21" and [d["date"][-2:] for d in w["days"]] == ["21", "22", "23", "24", "25", "26", "27"]
    assert w["total"] == 5 and w["done"] == 2                       # the weekly target is no workout
    mon, tue, sat = w["days"][0], w["days"][1], w["days"][5]
    assert mon["items"][0]["done"] and mon["items"][0]["where"] == "outdoor" and mon["items"][0]["treadmill"] and mon["extra"] == []
    assert [i["event_id"] for i in tue["items"]] == [3, 2, 4]        # run first, mobility last, done at the end
    assert [i["done"] for i in tue["items"]] == [False, False, True]  # M3 was logged without pairing
    assert tue["items"][0]["where"] == "treadmill" and tue["items"][1]["where"] == "mat"
    assert tue["extra"] == [{"name": "Commute", "type": "Ride", "min": 20, "km": 6.4}]
    assert sat["items"][0]["where"] == "watch"
    lists = [k["params"] for m, p, k in http.calls if p == "/activities"]
    assert lists == [{"oldest": "2026-12-21", "newest": "2026-12-22"}]
    assert c.get("/api/week?date=nonsense", headers=AUTH).status_code == 422
    assert c.get("/api/week").status_code == 401


def test_future_week_asks_for_no_activities(make3):  # noqa: F811
    c, http = make3({("GET", "/events"): FakeResp(200, [])})
    w = c.get("/api/week?date=2027-01-06", headers=AUTH).json()
    assert w["start"] == "2027-01-04" and w["total"] == 0 and not [1 for m, p, k in http.calls if p == "/activities"]


def test_move_changes_only_the_date(make3):  # noqa: F811
    e = ev(7, "2026-12-23", "Core 15", "KiekeRun: core15 rounds=3", end_date_local="2026-12-24T00:00:00")
    puts = []

    def put(kw):
        puts.append(kw["json"])
        return FakeResp(200, {**e, **kw["json"]})
    c, _ = make3({("GET", "/events/7"): FakeResp(200, e), ("PUT", "/events/7"): put})
    r = c.post("/api/planned/7/move", json={"date": "2026-12-25"}, headers=AUTH).json()
    assert r == {"ok": True, "event_id": 7, "from": "2026-12-23", "date": "2026-12-25"}
    assert puts == [{"start_date_local": "2026-12-25T00:00:00", "end_date_local": "2026-12-26T00:00:00"}]
    past = "2026-12-21"
    far = (datetime(2026, 12, 22) + timedelta(days=61)).strftime("%Y-%m-%d")
    for bad in (past, far, "x"):
        assert c.post("/api/planned/7/move", json={"date": bad}, headers=AUTH).status_code == 422
    assert len(puts) == 1 and c.post("/api/planned/7/move", json={"date": "2026-12-25"}).status_code == 401


def test_move_restores_text_and_refuses_done_or_other_entries(make3):  # noqa: F811
    e, puts = ev(7, "2026-12-23", "Run", "- 50m Z1 HR"), []

    def put(kw):
        puts.append(kw["json"])
        return FakeResp(200, {"id": 7, "name": "Run", "description": kw["json"].get("description")})
    c, _ = make3({("GET", "/events/7"): FakeResp(200, e), ("PUT", "/events/7"): put,
                  ("GET", "/events/8"): FakeResp(200, {**e, "paired_activity_id": "i1"}),
                  ("GET", "/events/9"): FakeResp(200, {**e, "category": "RACE_A"})})
    assert c.post("/api/planned/7/move", json={"date": "2026-12-24"}, headers=AUTH).status_code == 200
    assert puts[-1]["description"] == "- 50m Z1 HR" and len(puts) == 2
    assert c.post("/api/planned/8/move", json={"date": "2026-12-24"}, headers=AUTH).status_code == 409
    assert c.post("/api/planned/9/move", json={"date": "2026-12-24"}, headers=AUTH).status_code == 422
