from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from server import app as appmod
from tcoach import mat
from tcoach.intervals_client import IntervalsClient
from tests.test_mcp_write import Cal, Resp, TOKEN, call
from tests.test_server import AUTH, ActHttp, FakeResp


def work(w):
    return [s for s in w["steps"] if s["t"] == "work"]


def test_me_wo1_has_four_exercises_and_doubled_times():
    w = mat.me_workout(1)
    names = {s["label"].split(" · ")[0] for s in work(w)}
    assert names == {"Split jump squat", "Squat jump", "Box step-up", "Front lunge"}
    assert len(work(w)) == 4 * 4 + 2 * 4          # 4 sets; step-up and lunge have right + left
    assert work(w)[0]["dur"] == 20 and work(w)[0]["reps"] == 10   # book: 10 s, doubled
    assert w["steps"][0]["t"] == "rest" and w["steps"][0]["dur"] == 10     # no warm-up: starts with the get-ready rest
    assert [s["t"] for s in w["steps"] if s["t"] in ("warm", "manual")] == []
    assert not any(s["t"] == "cool" for s in w["steps"]) and w["steps"][-1]["t"] == "work"   # no cool-down


def test_me_wo4_adds_goblet_and_swing_and_progression_rests():
    w = mat.me_workout(4)
    names = {s["label"].split(" · ")[0] for s in work(w)}
    assert {"Goblet squat", "2-hand kettlebell swing"} <= names and w["sets"] == 5
    rests = [s["dur"] for s in w["steps"] if s["t"] == "rest" and s["label"].startswith("Rest")]
    assert set(rests) == {60}
    assert {s["dur"] for s in mat.me_workout(13)["steps"] if s["label"].startswith("Switch")} == {10}


def test_me_validation():
    for bad in (0, 15, True, "3"):
        with pytest.raises(ValueError):
            mat.me_workout(bad)
    with pytest.raises(ValueError):
        mat.me_workout(3, sets=9)


def test_core15_structure():
    w = mat.core15_workout()
    # 10 s get-ready, 4 x 30 s warm-up with 5 s in between, 10 s before the first exercise
    assert [(s["t"], s["dur"]) for s in w["steps"][:10]] == [("rest", 10), ("warm", 30), ("rest", 5), ("warm", 30), ("rest", 5), ("warm", 30),
                                                            ("rest", 5), ("warm", 30), ("rest", 10), ("work", 40)]
    assert w["steps"][8]["label"] == "Next: Dead bug"
    assert w["steps"][0]["t"] == "rest" and w["equipment"][0] == "Yoga mat"
    assert len(work(w)) == 18 and {s["dur"] for s in work(w)} == {40}
    assert w["steps"][-1]["t"] == "work"                            # no trailing change
    assert w["duration_s"] == 1045
    assert [s["label"] for s in work(w)][:6] == ["Dead bug", "Side plank right", "Side plank left", "Windshield wiper",
                                                 "Plank with shoulder taps", "Kayaker"]      # stability and rotation
    h = mat.core15_workout(2, hard=True)
    assert len(work(h)) == 12 and {s["dur"] for s in work(h)} == {45}


def test_marker_roundtrip():
    assert mat.marker("me", wo=5, sets=6) == "KiekeRun: me wo=5 sets=6"
    assert mat.parse_marker("note\nKiekeRun: me wo=5 sets=6\n- x") == ("me", {"wo": 5, "sets": 6})
    assert mat.parse_marker("KiekeRun: core15 rounds=2 hard=1") == ("core15", {"rounds": 2, "hard": True})
    assert mat.parse_marker("- 30m Z2 HR") is None


@pytest.fixture
def make3(monkeypatch):
    monkeypatch.setenv("KIEKERUN_USER", "tito")
    monkeypatch.setenv("KIEKERUN_PASSWORD", "secret")

    def _make(routes):
        http = ActHttp(routes)
        monkeypatch.setattr(appmod, "client", lambda: IntervalsClient("k", "i1", http=http))
        return TestClient(appmod.app), http
    return _make


def test_planned_returns_mat_workout(make3):
    ev = {"id": 9, "name": "ME WO 5", "start_date_local": "2026-11-30T00:00:00",
          "description": "KiekeRun: me wo=5 sets=6\nMuscular endurance WO 5"}
    c, _ = make3({("GET", "/events"): FakeResp(200, [ev])})
    it = c.get("/api/planned?date=2026-11-30", headers=AUTH).json()["items"][0]
    assert it["where"] == "mat" and it["mat"]["wo"] == 5 and it["event_id"] == 9 and it["workout"] is None


def test_mat_workout_endpoint_and_bad_input(make3):
    c, _ = make3({})
    r = c.get("/api/mat/workout?kind=core15&rounds=2", headers=AUTH).json()
    assert r["rounds"] == 2
    assert c.get("/api/mat/workout?kind=me&wo=99", headers=AUTH).status_code == 422
    assert c.get("/api/mat/workout?kind=yoga", headers=AUTH).status_code == 422


def test_mat_upload_creates_manual_activity_with_feedback(make3):
    seen = {}

    def manual(method, url, **kw):
        seen["json"] = kw["json"]
        return FakeResp(200, {"id": "i88"})
    c, http = make3({("POST", "/activities/manual"): lambda kw: manual("POST", "", **kw)})
    body = {"kind": "me", "wo": 5, "sets": 6, "started_at": "2026-11-30T17:00:00Z", "duration_s": 2900,
            "feedback": {"rpe": 6, "feel": 2, "note": "solid"}, "paired_event_id": 9}
    r = c.post("/api/mat/upload", json=body, headers=AUTH).json()
    assert r["ok"] and r["id"] == "i88" and r["updated"] == ["feel", "icu_rpe"]
    ev = seen["json"]
    assert ev["type"] == "WeightTraining" and ev["name"] == "ME WO 5" and ev["paired_event_id"] == 9
    assert ev["moving_time"] == 2900 and ev["start_date_local"] == "2026-11-30T18:00:00"
    assert ev["description"].startswith("KiekeRun: me wo=5 sets=6") and ev["description"].endswith("solid")
    assert http.puts[0][1] == {"icu_rpe": 6, "feel": 2}
    assert c.post("/api/mat/upload", json={**body, "duration_s": 5}, headers=AUTH).status_code == 422


def test_mat_image_endpoint(make3, tmp_path, monkeypatch):
    monkeypatch.setenv("KIEKERUN_IMG_DIR", str(tmp_path))
    (tmp_path / "dead-bug.png").write_bytes(b"png")
    c, _ = make3({})
    assert c.get("/api/mat/img/dead-bug", headers=AUTH).content == b"png"
    assert c.get("/api/mat/img/nope", headers=AUTH).status_code == 404
    assert c.get("/api/mat/img/..%2Fx", headers=AUTH).status_code == 404


def test_mat_page_served(make3):
    c, _ = make3({})
    r = c.get("/mat", headers=AUTH)
    assert r.status_code == 200 and "Mat workout" in r.text
    assert c.get("/mat").status_code == 401


class MatCal(Cal):
    def request(self, method, url, **kw):
        if method == "GET" and url.endswith("/activities"):
            return Resp(200, [{"id": "a1", "start_date_local": "2026-11-23T08:00:00", "description": "KiekeRun: me wo=3 sets=6"},
                              {"id": "a2", "start_date_local": "2026-11-20T08:00:00", "description": "KiekeRun: core15 rounds=3"}])
        return super().request(method, url, **kw)


def test_mcp_save_mat_workout_and_progress(monkeypatch):
    monkeypatch.setenv("MCP_TOKEN", TOKEN)
    monkeypatch.setenv("MCP_ALLOW_WRITE", "1")
    cal = MatCal()
    monkeypatch.setattr(appmod, "client", lambda: IntervalsClient("k", "i1", http=cal))
    monkeypatch.setattr(appmod, "today_local", lambda: "2026-11-26")
    c = TestClient(appmod.app)
    r = call(c, "save_mat_workout", {"date": "2026-11-30", "kind": "me", "wo": 4, "sets": 5})
    assert not r["isError"] and r["data"]["name"] == "ME WO 4"
    ev = next(iter(cal.events.values()))
    assert ev["type"] == "WeightTraining" and ev["description"].startswith("KiekeRun: me wo=4 sets=5")
    assert call(c, "save_mat_workout", {"date": "2026-11-30", "kind": "me"})["isError"]          # wo missing
    assert call(c, "save_mat_workout", {"date": "2026-11-30", "kind": "core15", "rounds": 9})["isError"]
    p = call(c, "get_mat_progress", {})["data"]
    assert p["me"]["last_done"]["wo"] == 3 and p["me"]["next_wo"] == 5          # planned WO 4 counts
    assert p["core15"]["last_done"]["rounds"] == 3


def test_strength_stage3_home_with_vest():
    w = mat.build("strength", rounds=4, vest=8)
    labels = [s["label"] for s in w["steps"]]
    assert labels[0] == "Next: Single-leg glute bridge" and w["steps"][0]["dur"] == 10   # get-ready first
    assert labels[1].startswith("Warm-up · Single-leg glute bridge") and "Vest ON · 8 kg" in labels
    assert labels.index("Vest ON · 8 kg") < labels.index("Box step-up · RIGHT")
    names = [s["label"].split(" · ")[0] for s in work(w)]
    assert names[:7] == ["Box step-up", "Box step-up", "Push-up", "Box step-down", "Box step-down", "Push-up", "Front lunge"]
    assert names.count("Push-up") == 8 and names.count("Nordic hamstring curl") == 3
    # every main-block and RDL set is WITH vest, Nordics come after "Vest OFF" and are NO vest
    for s in work(w):
        assert s["cue"].startswith("NO vest" if s["label"].startswith(("Nordic", "Single-leg", "One-arm")) else "WITH vest 8 kg")
    # second part: one circuit without the vest, short rests, the two hamstring exercises never back to back
    circuit = ["Single-leg RDL"] * 2 + ["One-arm row"] * 2 + ["Nordic hamstring curl"] + ["Single-leg calf raise"] * 2
    assert names[-21:] == circuit * 3 and labels.count("Vest OFF") == 1
    after = w["steps"][labels.index("Vest OFF"):]
    assert labels.index("Front lunge · LEFT") < labels.index("Vest OFF") and max(s["dur"] for s in after if s["t"] == "rest") == 45
    assert any("backpack" in e for e in w["equipment"])
    assert all(s["cue"].startswith("NO vest") for s in w["steps"] if s["t"] == "warm")
    assert sum(1 for s in w["steps"] if s["dur"] == 180) == 3          # rest between 4 rounds
    pu = [s for s in work(w) if s["label"] == "Push-up"]
    assert "feet on the floor" in pu[0]["cue"] and "feet on the bench" in pu[-1]["cue"]
    assert all(s.get("img") for s in work(w)) and 43 * 60 < w["duration_s"] < 49 * 60
    none = mat.build("strength", rounds=3, vest=0)
    assert "Vest ON · 0 kg" not in [s["label"] for s in none["steps"]] and "Vest OFF" not in [s["label"] for s in none["steps"]]
    for bad in ({"rounds": 6}, {"rounds": 2}, {"vest": 25}, {"vest": True}):
        with pytest.raises(ValueError):
            mat.build("strength", **({"rounds": 4, "vest": 8} | bad))
    kind, kw = mat.parse_marker(mat.marker("strength", rounds=4, vest=8))
    assert kind == "strength" and kw == {"rounds": 4, "vest": 8}


def test_bundled_stick_figures_cover_strength_exercises(make3, tmp_path, monkeypatch):
    monkeypatch.setenv("KIEKERUN_IMG_DIR", str(tmp_path))
    c, _ = make3({})
    for img in {s["img"] for s in mat.build("strength")["steps"] if s.get("img")}:
        r = c.get(f"/api/mat/img/{img}", headers=AUTH)
        assert r.status_code == 200 and b"<svg" in r.content, img


def test_mobility_m1_to_m5():
    for m in range(1, 6):
        w = mat.build("mobility", m=m)
        assert w["kind"] == "mobility" and w["m"] == m and w["name"].startswith(f"M{m} ")
        assert 15 * 60 <= w["duration_s"] <= 22 * 60
        work = [s for s in w["steps"] if s["t"] == "work"]
        assert work and all(s["dur"] and "reps" not in s for s in work)
        for s in work:  # one-sided exercises always come as right + left
            if s["label"].endswith("RIGHT"):
                assert any(x["label"] == s["label"].replace("RIGHT", "LEFT") for x in work)
    m1 = mat.build("mobility", m=1)
    assert [s["label"] for s in m1["steps"] if s["t"] == "work"][:4] == [
        "Child's pose", "World's greatest stretch · RIGHT", "World's greatest stretch · LEFT", "Couch stretch · RIGHT"]
    assert next(s for s in m1["steps"] if s["label"] == "Couch stretch · RIGHT")["dur"] == 120
    assert "Lacrosse ball" in m1["equipment"]
    assert next(s for s in m1["steps"] if s["label"] == "Glute smash · RIGHT")["cue"].startswith("Sit on the ball")
    m5 = mat.build("mobility", m=5)
    assert sum(1 for s in m5["steps"] if s["t"] == "work" and s["label"].startswith("Couch stretch")) == 4
    kind, kw = mat.parse_marker(mat.marker("mobility", m=4))
    assert kind == "mobility" and kw == {"m": 4}
    assert mat.title("mobility", m=2) == "M2 Calves, ankles and feet"
    assert "Couch stretch 2 min per side" in mat.overview(m1)
    for bad in (0, 6, None, True, "3"):
        with pytest.raises(ValueError):
            mat.build("mobility", m=bad)


def test_loose_mobility_entry():
    from tcoach import mat
    assert mat.parse_loose_mobility("Mobility 20 min", "MOBILITY: Routine M1 Hüften + M2 Waden") == ("mobility", {"m": 1})
    assert mat.parse_loose_mobility("Mobility", "M3 only")[1] == {"m": 3}
    assert mat.parse_loose_mobility("Z1 Easy", "TARGET:\n- Danach Mobility 20 min") is None
    assert mat.parse_loose_mobility("Z1 Easy", "easy") is None


def test_mat_upload_without_rpe_feel(make3):
    c, http = make3({("POST", "/activities/manual"): lambda kw: FakeResp(200, {"id": "i89"})})
    body = {"kind": "core15", "rounds": 3, "started_at": "2026-11-30T17:00:00Z", "duration_s": 900,
            "feedback": {"note": "ok"}}
    r = c.post("/api/mat/upload", json=body, headers=AUTH).json()
    assert r["ok"] and r["updated"] == [] and not http.puts


def test_mobility_equipment():
    from tcoach import mat
    for m in range(1, 6):
        eq = mat.mobility_workout(m)["equipment"]
        assert eq[0] == "Yoga mat" and len(eq) == len(set(eq))
    assert "Foam roller" in mat.mobility_workout(2)["equipment"]
    assert "Band" in mat.mobility_workout(1)["equipment"]
    assert "Equipment: Yoga mat" in mat.overview(mat.mobility_workout(1))


def test_loose_mobility_lists_all_routines():
    from tcoach import mat
    assert mat.loose_mobility_ms("Mobility 20 min", "MOBILITY: Routine M1 Hüften + M2 Waden") == [1, 2]
    assert mat.loose_mobility_ms("Mobility", "") == [1]


def test_planned_marks_done_routines_and_dedupes_explicit_entry(make3):
    loose = {"id": 1, "name": "Mobility 20 min", "start_date_local": "2026-12-06T00:00:00",
             "description": "MOBILITY: Routine M3 Hamstrings + M4 Quads"}
    explicit = {"id": 2, "name": "M4 Quads and downhill recovery", "start_date_local": "2026-12-06T00:00:00",
                "description": "KiekeRun: mobility m=4\nM4 ..."}
    act = {"id": "i1", "description": "KiekeRun: mobility m=3\nM3 ..."}
    c, _ = make3({("GET", "/events"): FakeResp(200, [loose, explicit]), ("GET", "/activities"): FakeResp(200, [act])})
    items = c.get("/api/planned?date=2026-12-06", headers=AUTH).json()["items"]
    got = {(i["event_id"], i["mat"]["m"], i["done"]) for i in items}
    assert got == {(1, 3, True), (2, 4, False)}


def test_every_mobility_exercise_has_a_graphic():
    from pathlib import Path
    from tcoach import mat
    img = Path(__file__).resolve().parent.parent / "img"
    for m in range(1, 6):
        for s in mat.mobility_workout(m)["steps"]:
            if s["t"] == "work":
                assert (img / (s["img"] + ".svg")).exists(), s["img"]


def test_strength_equipment_follows_vest():
    from tcoach import mat
    assert "Weight vest 8 kg" in mat.strength_workout(4, 8)["equipment"]
    eq = mat.strength_workout(3, 0)["equipment"]
    assert eq[0] == "Yoga mat" and not any("vest" in e.lower() for e in eq)


def test_every_exercise_step_of_every_workout_has_a_graphic():
    """Quality gate: no work/warm-up step may run without an exercise graphic that actually exists."""
    img = Path(__file__).resolve().parent.parent / "img"
    workouts = [mat.me_workout(wo) for wo in (1, 4, 14)] + [mat.core15_workout(3), mat.core15_workout(4, True)]
    workouts += [mat.strength_workout(r, v) for r in (3, 4, 5) for v in (0, 8)] + [mat.mobility_workout(m) for m in range(1, 6)]
    for w in workouts:
        for s in w["steps"]:
            if s["t"] in ("work", "warm"):
                assert s.get("img"), (w["name"], s["label"])
                assert (img / (s["img"] + ".svg")).exists(), (w["name"], s["label"], s["img"])


def test_graphics_are_english_and_have_no_vest_marking():
    for f in (Path(__file__).resolve().parent.parent / "img").glob("*.svg"):
        txt = f.read_text(encoding="utf-8")
        for bad in ("WESTE", "Bank", "Sofa<", "Runde", "hoch", "WAND", "ROLLE<", "Körper", "halten"):
            assert bad not in txt, (f.name, bad)
        assert "#ff6a1a" not in txt, f.name   # the old vest orange


def test_every_graphic_has_a_face_and_a_marked_area():
    files = list((Path(__file__).resolve().parent.parent / "img").glob("*.svg"))
    assert files
    for f in files:
        txt = f.read_text(encoding="utf-8")
        assert txt.count('r="2.1"') == 2, f.name      # two eyes
        assert 'stroke="#ff7a1a"' in txt, f.name      # stretched or working area


def test_me_equipment_and_every_workout_starts_with_a_get_ready():
    assert mat.me_workout(1)["equipment"] == ["Yoga mat", "Box or sturdy step (step-ups)"]
    assert len(mat.me_workout(4)["equipment"]) == 4
    for w in (mat.me_workout(2), mat.core15_workout(), mat.strength_workout(), mat.mobility_workout(2)):
        assert w["steps"][0]["t"] == "rest" and w["steps"][0]["dur"] == 10 and w["steps"][0]["label"].startswith("Next: ")
        assert w["equipment"]


def test_pwa_files_are_public_and_the_page_links_them(make3):
    c, _ = make3({})
    m = c.get("/manifest.webmanifest")                      # no login needed: the browser fetches these on its own
    assert m.status_code == 200 and m.json()["start_url"] == "/" and m.json()["display"] == "standalone"
    sw = c.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["service-worker-allowed"] == "/" and "/api/mat/img/" in sw.text
    for n in ("icon-192.png", "icon-512.png", "apple-touch-icon.png"):
        r = c.get("/pwa/" + n)
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert c.get("/pwa/../server/app.py").status_code in (404, 422) and c.get("/pwa/sw.js").status_code == 404
    html = (Path(__file__).resolve().parent.parent / "mat.html").read_text(encoding="utf-8")
    for needle in ('rel="manifest"', "apple-touch-icon", "serviceWorker.register"):
        assert needle in html


def test_mat_upload_retry_does_not_create_a_second_activity(make3):
    """First answer lost on the way back: the retry finds the activity by external_id and only confirms it."""
    created = []

    def post(kw):
        created.append(kw["json"] if "json" in kw else kw)
        return FakeResp(200, {"id": "i90"})
    body = {"kind": "core15", "rounds": 3, "started_at": "2026-11-30T17:00:00Z", "duration_s": 900}
    c, _ = make3({("POST", "/activities/manual"): post})
    assert c.post("/api/mat/upload", json=body, headers=AUTH).json()["id"] == "i90" and len(created) == 1
    ext = created[0]["external_id"]
    c, _ = make3({("GET", "/activities"): FakeResp(200, [{"id": "i90", "external_id": ext}]), ("POST", "/activities/manual"): post})
    r = c.post("/api/mat/upload", json=body, headers=AUTH).json()
    assert r["ok"] and r["id"] == "i90" and r["duplicate"] and len(created) == 1


def test_calves_and_hips():
    w = mat.build("calves")
    assert w["kind"] == "calves" and w["rounds"] == 2 and 10 * 60 < w["duration_s"] < 14 * 60
    names = [s["label"].split(" · ")[0] for s in work(w)]
    assert names == [n for n in ("Single-leg calf raise", "Single-leg glute bridge", "Bent-knee calf raise", "Single-leg balance") for _ in "RL"] * 2
    assert w["steps"][0]["label"] == "Next: Single-leg calf raise" and w["steps"][0]["dur"] == 10     # get-ready first
    assert max(s["dur"] for s in w["steps"] if s["t"] == "rest") == 10 and w["equipment"]
    kind, kw = mat.parse_marker(mat.marker("calves", rounds=1) + "\n" + mat.overview(w))
    assert (kind, kw) == ("calves", {"rounds": 1}) and mat.title(kind, **kw) == w["name"]
    for bad in (0, 4, True):
        with pytest.raises(ValueError):
            mat.build("calves", rounds=bad)


def test_calves_plan_run_and_upload(monkeypatch, make3, tmp_path):
    monkeypatch.setenv("KIEKERUN_IMG_DIR", str(tmp_path))
    seen = {}

    def manual(kw):
        seen.update(kw["json"])
        return FakeResp(200, {"id": "i91"})
    ev = {"id": 12, "name": "Calves and hips", "start_date_local": "2026-12-29T00:00:00", "description": "KiekeRun: calves rounds=2\nCalves"}
    c, _ = make3({("GET", "/events"): FakeResp(200, [ev]), ("POST", "/activities/manual"): manual})
    it = c.get("/api/planned?date=2026-12-29", headers=AUTH).json()["items"][0]
    assert it["where"] == "mat" and it["mat"]["kind"] == "calves" and it["event_id"] == 12
    w = c.get("/api/mat/workout?kind=calves&rounds=3", headers=AUTH).json()
    assert w["rounds"] == 3
    for img in {s["img"] for s in w["steps"] if s.get("img")}:
        assert c.get(f"/api/mat/img/{img}", headers=AUTH).status_code == 200, img
    r = c.post("/api/mat/upload", headers=AUTH, json={"kind": "calves", "rounds": 2, "started_at": "2026-12-29T09:00:00Z", "duration_s": 780})
    assert r.status_code == 200 and r.json()["ok"]
    assert seen["name"] == "Calves and hips" and seen["description"].startswith("KiekeRun: calves rounds=2") and seen["paired_event_id"] == 12
