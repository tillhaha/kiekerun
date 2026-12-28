"""Mat workouts (no treadmill): Muscular Endurance (ME, WO 1-14), Core 15, Strength (Stage 3 at home, weight vest) and Mobility M1-M5.

A planned calendar entry carries a one-line marker in its description, e.g.
    KiekeRun: me wo=5 sets=5
    KiekeRun: core15 rounds=3
    KiekeRun: strength rounds=4 vest=8
    KiekeRun: mobility m=3
    KiekeRun: calves rounds=2
The page turns the marker into timed steps (everything runs on timers). The progression lives here, so
the planner (Claude) only writes the marker, and the page can rebuild the exact same session.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

KINDS = ("me", "core15", "strength", "mobility", "calves")
ME_REPS = 10
LEAD_IN_S = 10   # "get ready" countdown before the first exercise of every workout

# WO: (default sets, load, rest between sets s, rest between right/left s, rest between exercises s, note)
ME_WO = {
    1: (4, "Bodyweight", 60, 30, 60, "1 circuit; 4-6 sets possible"),
    2: (4, "Bodyweight", 60, 30, 60, "as WO 1"),
    3: (6, "Bodyweight", 45, 30, 60, "more density"),
    4: (5, "+10 % BW (vest)", 60, 30, 60, "adds goblet squat + kettlebell swing"),
    5: (6, "+10 % BW", 45, 30, 90, ""),
    6: (6, "+10 % BW", 40, 30, 60, ""),
    7: (6, "+10 % BW", 30, 30, 60, ""),
    8: (8, "+10 % BW", 45, 30, 60, "volume bump"),
    9: (6, "+15 % BW", 40, 30, 45, ""),
    10: (8, "+15 % BW", 45, 30, 30, ""),
    11: (8, "+15 % BW", 30, 20, 30, ""),
    12: (8, "+15 % BW", 15, 15, 20, ""),
    13: (8, "+15 % BW", 10, 10, 10, "max density"),
    14: (8, "+15 % BW", 10, 10, 10, "as WO 13"),
}
# name, seconds per rep (the book tempo doubled: 20 s per set of 10), unilateral, cue, first WO
ME_EX = [
    ("Split jump squat", 2.0, False, "Alternate legs in the air, soft landing", 1),
    ("Squat jump", 1.5, False, "Moderate height in the first weeks", 1),
    ("Box step-up", 2.0, True, "Drive through the full foot on the box", 1),
    ("Front lunge", 2.0, True, "Knee tracks over the toes", 1),
    ("Goblet squat", 3.0, False, "Weight at the chest, upright torso, controlled", 4),
    ("2-hand kettlebell swing", 2.0, False, "Hinge from the hips, not a squat", 4),
]

CORE_WARM_CHANGE_S = 5   # between the warm-up exercises
CORE_WARM = [("Cat-cow", ""), ("Glute bridge", ""), ("Dead bug, slow", ""), ("Bird dog, slow, alternating", "")]
CORE_WARM_IMG = {"Cat-cow": "cat-cow", "Glute bridge": "glute-bridge", "Dead bug, slow": "dead-bug",
                 "Bird dog, slow, alternating": "bird-dog"}
CORE_EX = [
    ("Dead bug", "Lower back stays on the floor, 3 s per reach", "Anti-extension"),
    ("Side plank right", "Raise the top leg once it gets easy", "Lateral hip, downhill stability"),
    ("Side plank left", "Same as right", "Lateral hip, downhill stability"),
    ("Windshield wiper", "Arms wide, both legs slowly from side to side, shoulders down. Easier: bend the knees", "Rotation control, obliques"),
    ("Plank with shoulder taps", "Hips still, feet wide", "Anti-rotation"),
    ("Kayaker", "Lean back, feet up, turn the chest side to side. Easier: heels down. Harder: hold a weight", "Rotational strength"),
]


def key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _step(t: str, label: str, dur: float | None, **kw) -> dict:
    s = {"t": t, "label": label, "dur": dur}
    s.update({k: v for k, v in kw.items() if v not in (None, "")})
    if t == "work":
        s["img"] = key(label.split(" · ")[0])
    return s


def me_workout(wo: int, sets: int | None = None) -> dict:
    if not isinstance(wo, int) or isinstance(wo, bool) or wo not in ME_WO:
        raise ValueError("wo must be a whole number 1-14")
    d_sets, load, rs, ri, re_, note = ME_WO[wo]
    sets = d_sets if sets is None else sets
    if not isinstance(sets, int) or isinstance(sets, bool) or not 4 <= sets <= 8:
        raise ValueError("sets must be a whole number 4-8")
    steps = []   # the warm-up is done by hand, not part of the session
    ex = [e for e in ME_EX if wo >= e[4]]
    for ei, (name, tempo, uni, cue, _) in enumerate(ex):
        for s in range(1, sets + 1):
            if s == 1:
                steps.append(_step("rest", f"Next: {name}", re_ if ei else 10, cue=cue))
            else:
                steps.append(_step("rest", f"Rest · {name} set {s}/{sets}", rs))
            for si, side in enumerate(("right", "left") if uni else (None,)):
                if si:
                    steps.append(_step("rest", f"Switch side · {name}", ri))
                steps.append(_step("work", f"{name}" + (f" · {side.upper()}" if side else ""), ME_REPS * tempo,
                                   cue=cue, reps=ME_REPS, tempo=tempo, set=f"{s}/{sets}", load=load))
    equipment = ["Yoga mat", "Box or sturdy step (step-ups)"]
    if wo >= 4:
        equipment += ["Weight vest or loaded backpack (+10 % body weight)", "Kettlebell or dumbbell (goblet squat, swing)"]
    return {"kind": "me", "name": f"ME WO {wo}", "wo": wo, "sets": sets, "load": load, "note": note,
            "equipment": equipment, "steps": steps, "duration_s": sum(s["dur"] or 90 for s in steps)}


def core15_workout(rounds: int = 3, hard: bool = False) -> dict:
    if not isinstance(rounds, int) or isinstance(rounds, bool) or not 2 <= rounds <= 4:
        raise ValueError("rounds must be a whole number 2-4")
    work, change = (45, 5) if hard else (40, 10)
    steps = [_step("rest", f"Next: {CORE_WARM[0][0]}", LEAD_IN_S)]
    for i, (n, cue) in enumerate(CORE_WARM):
        if i:
            steps.append(_step("rest", "Change", CORE_WARM_CHANGE_S))
        steps.append(_step("warm", f"Warm-up · {n}", 30, cue=cue or ("2 min warm-up, 30 s each" if i == 0 else ""), img=CORE_WARM_IMG[n]))
    steps.append(_step("rest", f"Next: {CORE_EX[0][0]}", LEAD_IN_S))
    for r in range(1, rounds + 1):
        for i, (n, cue, focus) in enumerate(CORE_EX):
            steps.append(_step("work", n, work, cue=cue, focus=focus, set=f"{r}/{rounds}"))
            if not (r == rounds and i == len(CORE_EX) - 1):
                steps.append(_step("rest", "Change" if i < len(CORE_EX) - 1 else f"Round {r + 1} next", change))
    return {"kind": "core15", "name": "Core 15", "rounds": rounds, "hard": hard,
            "note": "Best straight after an easy Z1 run.", "equipment": ["Yoga mat", "Optional: dumbbell, kettlebell or water bottle (kayaker)"], "steps": steps,
            "duration_s": sum(s["dur"] or 0 for s in steps)}


# Strength (Uphill Athlete Stage 3, home version with a weight vest only).
# name, reps, seconds per rep, unilateral, vest, cue
ST_WARM = [
    ("Single-leg glute bridge", 12, 2.0, True, "Push through the heel, hips level"),
    ("Side plank", None, 30, True, "Body in one line"),
    ("Single-leg balance", None, 30, True, "Soft knee, hips level"),
    ("Front lunge", 5, 2.5, True, "Bodyweight, groove the movement"),
]
ST_PUSHUP = ("Push-up", 8, 2.5)
ST_ROUND = [  # in order; the push-up follows the step-up and the step-down
    ("Box step-up", 6, 3.0, "Drive only with the leg on the box, no push-off from below"),
    ("Box step-down", 6, 4.0, "3 s lowering, heel only taps the floor, knee over the foot"),
    ("Front lunge", 6, 3.0, "Controlled, stop the back knee just above the floor"),
]
ST_ROUND_REST = 180
# Second part: one circuit without the vest. Hamstring exercises (RDL, Nordic) are never back to back, so the rests can be short.
ST_CIRCUIT_ROUNDS, ST_CIRCUIT_CHANGE, ST_CIRCUIT_REST = 3, 15, 45
ST_CIRCUIT = [  # name, reps (per side), seconds per rep, unilateral, cue
    ("Single-leg RDL", 6, 4.0, True, "Backpack in both hands, hips back, flat back, standing knee slightly bent"),
    ("One-arm row", 10, 2.5, True, "Free hand on the box, flat back, pull the backpack to the hip"),
    ("Nordic hamstring curl", 4, 6.0, False, "Feet hooked under the sofa, fall forward as slowly as you can, push back with the arms"),
    ("Single-leg calf raise", 12, 3.0, True, "Toes on the box edge, 1 s up, 2 s down. Harder: hold the backpack"),
]


def _vest(on: bool, kg: int) -> str:
    return f"WITH vest {kg} kg" if on and kg else "NO vest"


def strength_workout(rounds: int = 4, vest: int = 8) -> dict:
    if not isinstance(rounds, int) or isinstance(rounds, bool) or not 3 <= rounds <= 5:
        raise ValueError("rounds must be a whole number 3-5")
    if not isinstance(vest, int) or isinstance(vest, bool) or not 0 <= vest <= 20:
        raise ValueError("vest must be a whole number of kg 0-20")
    steps = [_step("rest", f"Next: {ST_WARM[0][0]}", LEAD_IN_S)]
    for name, reps, t, uni, cue in ST_WARM:
        for side in ("right", "left") if uni else (None,):
            lab = name + (f" · {side.upper()}" if side else "")
            if reps:
                steps.append(_step("warm", f"Warm-up · {lab}", reps * t, cue=f"NO vest · {cue}", reps=reps, tempo=t))
            else:
                steps.append(_step("warm", f"Warm-up · {lab}", t, cue=f"NO vest · {cue}"))
            steps[-1]["img"] = key(name)
    if vest:
        steps.append(_step("rest", f"Vest ON · {vest} kg", 45, cue="Put the weight vest on now"))
    for r in range(1, rounds + 1):
        feet = "feet on the floor" if r <= rounds // 2 else "feet on the bench"
        pu_img = "push-up" if r <= rounds // 2 else "push-up-feet-elevated"
        for i, (name, reps, t, cue) in enumerate(ST_ROUND):
            if i:
                steps.append(_step("rest", f"Next: {name}", 15, cue=cue))
            elif r == 1:
                steps.append(_step("rest", f"Round 1/{rounds} · {name}", 15, cue=cue))
            else:
                steps.append(_step("rest", f"Rest · round {r}/{rounds} next: {name}", ST_ROUND_REST, cue=cue))
            for si, side in enumerate(("right", "left")):
                if si:
                    steps.append(_step("rest", f"Switch side · {name}", 10))
                steps.append(_step("work", f"{name} · {side.upper()}", reps * t, cue=f"{_vest(True, vest)} · {cue}",
                                   reps=reps, tempo=t, set=f"{r}/{rounds}", load=_vest(True, vest)))
            if i < 2:
                pn, pr, pt = ST_PUSHUP
                steps.append(_step("rest", f"Next: {pn}, {feet}", 15))
                w = _step("work", pn, pr * pt, cue=f"{_vest(True, vest)} · {feet}", reps=pr, tempo=pt,
                          set=f"{r}/{rounds}", load=_vest(True, vest))
                w["img"] = pu_img
                steps.append(w)
    if vest:
        steps.append(_step("rest", "Vest OFF", 45, cue=f"Take the weight vest off, then a circuit: {ST_CIRCUIT_ROUNDS} rounds, short rests"))
    for r in range(1, ST_CIRCUIT_ROUNDS + 1):
        for i, (name, reps, t, uni, cue) in enumerate(ST_CIRCUIT):
            if i:
                steps.append(_step("rest", f"Next: {name}", ST_CIRCUIT_CHANGE, cue=cue))
            elif r > 1:
                steps.append(_step("rest", f"Rest · round {r}/{ST_CIRCUIT_ROUNDS} next: {name}", ST_CIRCUIT_REST, cue=cue))
            else:
                steps.append(_step("rest", f"Next: {name}", ST_CIRCUIT_CHANGE if vest else ST_CIRCUIT_REST, cue=cue))
            for si, side in enumerate(("right", "left") if uni else (None,)):
                if si:
                    steps.append(_step("rest", f"Switch side · {name}", 10))
                steps.append(_step("work", name + (f" · {side.upper()}" if side else ""), reps * t, cue=f"{_vest(False, vest)} · {cue}",
                                   reps=reps, tempo=t, set=f"{r}/{ST_CIRCUIT_ROUNDS}", load=_vest(False, vest)))
    equipment = ["Yoga mat", "Box or sturdy step (step-up, step-down, feet-up push-ups, calf raise)"]
    if vest:
        equipment.append(f"Weight vest {vest} kg")
    equipment.append("Loaded backpack, about 10 kg (RDL, one-arm row)")
    equipment.append("Sofa to hook your feet under (Nordic curls)")
    return {"kind": "strength", "name": "Strength Stage 3 (home)", "rounds": rounds, "vest": vest, "equipment": equipment,
            "note": f"Weight vest {vest} kg; last rep should feel like 2 more were possible" if vest else "No vest",
            "steps": steps, "duration_s": sum(s["dur"] or 0 for s in steps)}


# ---- Calves and hips: short add-on after an easy run, twice a week (doc: "Calves & Achilles", "Hip & lateral stability") ----
# calves and hips alternate, so there are only change-over pauses: name, reps per side (None = hold), seconds per rep / hold, cue
CALVES_EX = [
    ("Single-leg calf raise", 12, 3.0, "Knee straight, toes on the step edge, 1 s up, 2 s down. Harder: hold a backpack"),
    ("Single-leg glute bridge", 12, 4.0, "Push up through the heel, hold 2 s at the top, hips level"),
    ("Bent-knee calf raise", 12, 3.0, "Knee bent all the time, toes on the step edge, 1 s up, 2 s down"),
    ("Single-leg balance", None, 45, "Hips level, knee soft. Harder: close your eyes"),
]
CALVES_SWITCH_S, CALVES_CHANGE_S = 5, 10


def calves_workout(rounds: int = 2) -> dict:
    if not isinstance(rounds, int) or isinstance(rounds, bool) or not 1 <= rounds <= 3:
        raise ValueError("rounds must be 1-3")
    steps = []
    for r in range(1, rounds + 1):
        for name, reps, t, cue in CALVES_EX:
            steps.append(_step("rest", f"Next: {name}", LEAD_IN_S if not steps else CALVES_CHANGE_S, cue=cue))
            for si, side in enumerate(("right", "left")):
                if si:
                    steps.append(_step("rest", f"Switch side · {name}", CALVES_SWITCH_S))
                steps.append(_step("work", f"{name} · {side.upper()}", reps * t if reps else t, cue=cue, reps=reps,
                                   tempo=t if reps else None, set=f"{r}/{rounds}"))
    return {"kind": "calves", "name": "Calves and hips", "rounds": rounds, "note": "Best right after an easy run, not the day before a long run",
            "equipment": ["Stair, curb or box edge (calf raises)", "Yoga mat", "Wall or rail to hold on to (calf raises)"],
            "steps": steps, "duration_s": sum(s["dur"] or 0 for s in steps)}


# ---- Mobility library M1-M5 (from the "Mobility" tab of the training principles doc) ---------------------
# name, total seconds (both sides together), unilateral, dose hint shown in the cue
MOB = {
    1: ("M1 Hips", "Desk days or long sitting; before hill or Z3 sessions", [
        ("Child's pose", 30, False, ""), ("World's greatest stretch", 120, True, "6 reps per side"),
        ("Couch stretch", 240, True, ""), ("Banded hip distraction", 240, True, ""),
        ("Glute smash", 120, True, ""), ("Pigeon stretch", 120, True, ""),
        ("90/90", 120, True, "12 reps per side"), ("Deep squat", 60, False, "")]),
    2: ("M2 Calves, ankles and feet", "After long runs, downhill reps or treadmill -6 %", [
        ("Downward dog walk", 90, False, "Alternate sides, 12 reps per side"), ("Plantar ball roll", 180, True, ""),
        ("Calf smash", 240, True, ""), ("Banded ankle mobilization", 240, True, ""),
        ("Shin roll", 120, True, ""), ("Deep squat", 60, False, ""), ("Hamstring stretch", 60, True, "")]),
    3: ("M3 Hamstrings, glutes and back", "After strength days; tight hamstrings or lower back", [
        ("Back rolls", 30, False, ""), ("Downward dog walk", 90, False, "Alternate sides, 12 reps per side"),
        ("Hamstring floss", 240, True, ""), ("Glute smash", 180, True, ""), ("Pigeon stretch", 120, True, ""),
        ("Banded hamstring stretch", 120, True, ""), ("World's greatest stretch", 120, True, "6 reps per side"),
        ("Child's pose", 60, False, "")]),
    4: ("M4 Quads and downhill recovery", "Day after an Alps day, a back-to-back weekend or a race. Light pressure only: blood flow, not working into sore spots", [
        ("Quad smash", 240, True, ""), ("Calf smash", 180, True, ""), ("Couch stretch, gentle", 180, True, ""),
        ("Deep lunge", 60, True, ""), ("Plantar ball roll", 120, True, ""), ("T-spine extension", 120, False, ""),
        ("Back rolls", 30, False, ""), ("Child's pose", 60, False, "")]),
    5: ("M5 Full-body reset", "Rest day or recovery week", [
        ("Child's pose", 20, False, ""), ("Cobra", 20, False, ""), ("Downward dog walk", 40, False, "Alternate sides, 12 reps per side"),
        ("Deep lunge", 40, True, ""), ("Couch stretch", 40, True, ""), ("Pigeon stretch", 40, True, ""),
        ("90/90", 40, True, "12 reps per side"), ("Deep squat", 30, False, ""),
        ("World's greatest stretch", 60, True, ""), ("Hamstring stretch", 30, True, ""), ("Back rolls", 20, False, ""),
        ("Couch stretch", 240, True, "long hold"), ("Calf smash", 240, True, ""), ("T-spine extension", 120, False, ""),
        ("Open book", 120, True, "8 reps per side")]),
}
MOB_FLOW = 11  # M5: the first 11 exercises are the 7-minute flow
# equipment and cue per exercise
MOB_CUE = {
    "Child's pose": ("", "Hips back to the heels, arms long, breathe into the lower back"),
    "Cobra": ("", "Hips on the floor, press the chest up, shoulders away from the ears"),
    "World's greatest stretch": ("", "Deep lunge, inside elbow towards the floor, then rotate and reach the top arm up"),
    "Couch stretch": ("", "Back knee against the wall, squeeze the glute, ribs down"),
    "Couch stretch, gentle": ("", "Back knee against the wall, squeeze the glute, only a gentle stretch"),
    "Banded hip distraction": ("Band", "Band high around the thigh, pulling backward; sink into a lunge"),
    "Glute smash": ("Lacrosse ball", "Sit on the ball, ankle crossed over the other knee; roll slowly and pause on tight spots"),
    "Pigeon stretch": ("", "Shin across in front, hips square, fold forward and breathe"),
    "90/90": ("", "Both knees at 90 degrees, rotate from side to side, chest tall"),
    "Deep squat": ("", "Elbows press the knees out, chest tall, heels down"),
    "Downward dog walk": ("", "Hips high, bend one knee and then the other, press the heels down"),
    "Plantar ball roll": ("Lacrosse ball", "Standing, slow pressure from heel to forefoot"),
    "Calf smash": ("Lacrosse ball or roller", "Pause on tight spots and flex the ankle"),
    "Banded ankle mobilization": ("Band", "Band low around the ankle; drive the knee over the toes"),
    "Shin roll": ("Foam roller", "Kneel with the shins on the roller; roll from the ankle to just below the knee"),
    "Hamstring stretch": ("", "Straight leg, hinge from the hips, flat back"),
    "Back rolls": ("", "Roll along the spine, knees to the chest, small rocking"),
    "Hamstring floss": ("Ball and box", "Sit on a ball on a box; extend and bend the knee"),
    "Banded hamstring stretch": ("Band", "On your back, band around the foot, straight leg up; 5 s press into the band, then relax and pull further"),
    "Quad smash": ("Foam roller", "Slow passes, contract and relax"),
    "Deep lunge": ("", "Back knee down or up, hips forward, chest tall"),
    "T-spine extension": ("Foam roller", "Roller across the upper back; arch over it segment by segment"),
    "Open book": ("", "Side-lying, knees bent 90 degrees; open the top arm to the other side, eyes follow the hand, exhale"),
}
MOB_SWITCH_S = 5
MOB_NEXT_S = 10


def mobility_equipment(items) -> list[str]:
    """What to lay out before a mobility session: mat always, then the tools of its exercises."""
    out = ["Yoga mat"]
    alts = []
    for ex, *_ in items:
        eq = MOB_CUE[ex][0]
        if ex.startswith("Couch stretch") and "Wall" not in out:
            out.append("Wall")
        for part in ([] if not eq else ["Ball + box (hamstring floss)"] if eq == "Ball and box" else [eq]):
            if " or " in part:
                alts.append(part)
            elif part not in out:
                out.append(part)
    for a in alts:  # "Lacrosse ball or roller": only needed if neither is already on the list
        if "Lacrosse ball" not in out and "Foam roller" not in out:
            out.append("Lacrosse ball or foam roller")
    return out


def mobility_workout(m: int) -> dict:
    if not isinstance(m, int) or isinstance(m, bool) or m not in MOB:
        raise ValueError("m must be a whole number 1-5 (M1-M5)")
    name, when, items = MOB[m]
    steps = []
    for i, (ex, total, uni, dose) in enumerate(items):
        eq, cue = MOB_CUE[ex]
        flow = m == 5 and i < MOB_FLOW
        label_ex = ("Flow · " if flow and i == 0 else "") + ex
        text = " · ".join(x for x in (cue, dose) if x)   # equipment is on the graphic tag and the start screen
        steps.append(_step("rest", f"Next: {ex}", 5 if flow and i else MOB_NEXT_S, cue=text))
        sides = ("right", "left") if uni else (None,)
        for si, side in enumerate(sides):
            if si:
                steps.append(_step("rest", f"Switch side · {ex}", MOB_SWITCH_S))
            steps.append(_step("work", ex + (f" · {side.upper()}" if side else ""), total / len(sides), cue=text,
                               set=f"{i + 1}/{len(items)}"))
    return {"kind": "mobility", "name": name, "m": m, "note": when, "equipment": mobility_equipment(items), "steps": steps,
            "duration_s": sum(s["dur"] or 0 for s in steps)}


def build(kind: str, **kw) -> dict:
    if kind == "me":
        return me_workout(kw.get("wo"), kw.get("sets"))
    if kind == "core15":
        return core15_workout(kw.get("rounds") or 3, bool(kw.get("hard")))
    if kind == "strength":
        return strength_workout(kw.get("rounds") or 4, 8 if kw.get("vest") is None else kw.get("vest"))
    if kind == "mobility":
        return mobility_workout(kw.get("m"))
    if kind == "calves":
        return calves_workout(2 if kw.get("rounds") is None else kw.get("rounds"))
    raise ValueError("kind must be me, core15, strength, mobility or calves")


# ---- calendar marker --------------------------------------------------------------------
MARKER = re.compile(r"^\s*KiekeRun:\s*(me|core15|strength|mobility|calves)\b(.*)$", re.I | re.M)


def marker(kind: str, **kw) -> str:
    parts = [kind]
    for k in ("wo", "sets", "rounds", "vest", "m"):
        if kw.get(k) is not None:
            parts.append(f"{k}={kw[k]}")
    if kw.get("hard"):
        parts.append("hard=1")
    return "KiekeRun: " + " ".join(parts)


def parse_marker(desc: str | None) -> tuple[str, dict] | None:
    m = MARKER.search(desc or "")
    if not m:
        return None
    kw: dict = {}
    for k, v in re.findall(r"(\w+)=(\d+)", m.group(2)):
        kw[k] = int(v)
    if kw.get("hard"):
        kw["hard"] = True
    return m.group(1).lower(), kw


def parse_loose_mobility(name: str | None, desc: str | None) -> tuple[str, dict] | None:
    """Hand-written calendar entry ("Mobility 20 min", "MOBILITY: Routine M1 Hüften + M2 Waden") without
    a KiekeRun marker: mobility with the first M1-M5 named in the text (M1 if none)."""
    txt = f"{name or ''}\n{desc or ''}"
    if not (re.search(r"mobility", name or "", re.I) or re.match(r"\s*mobility\b", desc or "", re.I)):
        return None
    mm = re.search(r"\bM([1-5])\b", txt)
    return "mobility", {"m": int(mm.group(1)) if mm else 1}


def loose_mobility_ms(name: str | None, desc: str | None) -> list[int]:
    """All routines named in a hand-written mobility entry ("M1 Hüften + M2 Waden" -> [1, 2]); [1] if none."""
    ms: list[int] = []
    for x in re.findall(r"\bM([1-5])\b", f"{name or ''}\n{desc or ''}"):
        if int(x) not in ms:
            ms.append(int(x))
    return ms or [1]


def title(kind: str, **kw) -> str:
    if kind == "mobility":
        return MOB[kw["m"]][0]
    if kind == "calves":
        return "Calves and hips"
    return f"ME WO {kw['wo']}" if kind == "me" else "Core 15" if kind == "core15" else "Strength Stage 3 (home)"


def overview(w: dict) -> str:
    """Readable calendar text below the marker line."""
    if w["kind"] == "me":
        names = []
        for s in w["steps"]:
            if s["t"] == "work":
                n = s["label"].split(" · ")[0]
                if n not in names:
                    names.append(n)
        lines = [f"Muscular endurance WO {w['wo']}: {w['sets']} x {ME_REPS} per exercise, {w['load']}"]
        lines += ["- " + n for n in names]
        if w["note"]:
            lines.append(w["note"])
    elif w["kind"] == "mobility":
        lines = [f"{w['name']} (~{round(w['duration_s'] / 60)} min): {w['note']}", "Equipment: " + ", ".join(w["equipment"])]
        for i, (n, tot, uni, dose) in enumerate(MOB[w["m"]][2]):
            per = tot / 2 if uni else tot
            d = f"{per:g} s" if per < 60 or per % 60 else f"{per / 60:g} min"
            lines.append(f"- {'Flow: ' if w['m'] == 5 and i == 0 else ''}{n} {d}{' per side' if uni else ''}")
    elif w["kind"] == "calves":
        lines = [f"Calves and hips: {w['rounds']} round{'s' if w['rounds'] > 1 else ''}, no weight, only short changes. {w['note']}"]
        lines += [f"- {n}, {'knee straight, ' if n == 'Single-leg calf raise' else ''}{f'{reps}/leg' if reps else f'{t:g} s/leg'}" for n, reps, t, _ in CALVES_EX]
    elif w["kind"] == "strength":
        v = w["vest"]
        lines = [f"Strength Stage 3 at home: {w['rounds']} rounds, weight vest {v} kg" if v else f"Strength Stage 3 at home: {w['rounds']} rounds, no vest",
                 "Warm-up (NO vest): single-leg glute bridge 12/side, side plank 30 s/side, single-leg balance 30 s/side, front lunge 5/leg",
                 f"{w['rounds']} rounds (WITH vest), 3 min rest between rounds:",
                 "- Box step-up 6/leg", "- Push-up 8 (first half of the rounds feet on the floor, then feet on the bench)",
                 "- Box step-down 6/leg, 3 s lowering", "- Push-up 8", "- Front lunge 6/leg",
                 "Vest OFF, then 3 rounds as a circuit, 15 s between exercises, 45 s between rounds:",
                 "- Single-leg RDL 6/leg (loaded backpack)", "- One-arm row 10/side (loaded backpack)",
                 "- Nordic hamstring curl 4", "- Single-leg calf raise 12/leg"]
    else:
        lines = [f"Core 15: {w['rounds']} rounds, " + ("45 s work / 5 s change" if w["hard"] else "40 s work / 10 s change")]
        lines += ["- " + n for n, _, _ in CORE_EX]
    return "\n".join(lines)


def progress(cl, today: str) -> dict:
    """Last done and already planned ME WO / Core sessions, found by the marker in activities and calendar."""
    t = datetime.strptime(today, "%Y-%m-%d").date()
    out = {"me": {"last_done": None, "planned": []}, "core15": {"last_done": None, "planned": []},
           "strength": {"last_done": None, "planned": []}, "mobility": {"last_done": None, "planned": []},
           "calves": {"last_done": None, "planned": []}}
    acts = cl.list_activities((t - timedelta(days=200)).isoformat(), today, fields="id,name,description,start_date_local")
    for a in sorted(acts, key=lambda x: str(x.get("start_date_local"))):
        mk = parse_marker(a.get("description"))
        if mk:
            out[mk[0]]["last_done"] = {"date": str(a.get("start_date_local"))[:10], **mk[1]}
    for e in cl.list_events(today, (t + timedelta(days=120)).isoformat()):
        mk = parse_marker(e.get("description"))
        if mk:
            out[mk[0]]["planned"].append({"date": str(e.get("start_date_local"))[:10], "event_id": e.get("id"), **mk[1]})
    ld = out["me"]["last_done"]
    nxt = (ld.get("wo") or 0) + 1 if ld else 1
    if out["me"]["planned"]:
        nxt = max(nxt, max(p.get("wo", 0) for p in out["me"]["planned"]) + 1)
    out["me"]["next_wo"] = min(14, nxt)
    return out
