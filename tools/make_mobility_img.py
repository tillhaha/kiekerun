"""Generates the stick-figure SVGs for the mobility exercises into ./img (run: python tools/make_mobility_img.py).
Same look as the existing graphics: cream card, ink lines, orange torso, teal props."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tcoach import mat  # noqa: E402

BG, INK, ORANGE, TEAL, GREY = "#f4f1ea", "#1b1b1b", "#ff6a1a", "#0a8fb0", "#555"
W, H, GROUND = 320, 230, 202


def pl(pts, w=7):
    return (f'<polyline points="{" ".join(f"{x},{y}" for x, y in pts)}" fill="none" stroke="{INK}" '
            f'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>')


def fig(head, torso, limbs, props=(), caption="", tag=None, wall=False):
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">',
         f'<defs><marker id="a" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">'
         f'<path d="M0,0 L10,5 L0,10 z" fill="{TEAL}"/></marker></defs>',
         f'<rect width="{W}" height="{H}" rx="14" fill="{BG}"/>',
         f'<line x1="20" y1="{GROUND}" x2="300" y2="{GROUND}" stroke="{INK}" stroke-width="3" opacity=".35"/>']
    if wall:
        s.append(f'<line x1="26" y1="40" x2="26" y2="{GROUND}" stroke="{INK}" stroke-width="5" opacity=".35"/>')
    s.extend(props)
    (x1, y1), (x2, y2) = torso
    s.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{ORANGE}" stroke-width="22" stroke-linecap="round" opacity=".9"/>')
    s.append(pl(torso))
    for i, limb in enumerate(limbs):
        s.append(pl(limb, 7 if i % 2 == 0 else 6))
    s.append(f'<circle cx="{head[0]}" cy="{head[1]}" r="13" fill="{BG}" stroke="{INK}" stroke-width="6"/>')
    if caption:
        s.append(f'<text x="{W / 2:g}" y="222" text-anchor="middle" font-family="Arial,sans-serif" font-size="13" fill="{GREY}">{caption}</text>')
    if tag:
        tw = 14 + 9 * len(tag)
        s.append(f'<rect x="12" y="12" width="{tw}" height="26" rx="13" fill="{ORANGE}"/>'
                 f'<text x="{12 + tw / 2}" y="30" text-anchor="middle" font-family="Arial,sans-serif" font-size="14" font-weight="700" fill="#fff">{tag}</text>')
    s.append("</svg>")
    return "".join(s)


def ball(cx, cy, r=10):
    return f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{TEAL}" opacity=".85"/>'


def roller(cx, cy, r=12):
    return f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#9fd3df" stroke="{TEAL}" stroke-width="3"/>'


def band(pts, anchor=None):
    out = [f'<polyline points="{" ".join(f"{x},{y}" for x, y in pts)}" fill="none" stroke="{TEAL}" stroke-width="4" stroke-dasharray="7 4" marker-end="url(#a)"/>']
    if anchor:
        out.append(f'<circle cx="{anchor[0]}" cy="{anchor[1]}" r="6" fill="{TEAL}"/>')
    return "".join(out)


def arc(d):
    return f'<path d="{d}" fill="none" stroke="{TEAL}" stroke-width="3.5" stroke-dasharray="6 4" marker-end="url(#a)"/>'


POSES = {
    "Child's pose": dict(head=(122, 182), torso=[(145, 168), (222, 172)],
        limbs=[[(145, 168), (100, 190), (55, 198)], [(222, 172), (175, 196), (238, 196)], [(145, 168), (105, 184), (62, 196)]],
        caption=["Hüfte zu den Fersen,", "Arme lang, in den Rücken atmen"]),
    "World's greatest stretch": dict(head=(200, 86), torso=[(150, 150), (183, 100)],
        limbs=[[(150, 150), (205, 150), (200, 198)], [(150, 150), (100, 172), (48, 196)], [(183, 104), (205, 150), (215, 198)], [(183, 100), (196, 60), (200, 28)]],
        props=[arc("M 232 40 Q 250 70 232 100")], caption=["Tiefer Ausfallschritt,", "Arm zum Himmel aufdrehen"]),
    "Couch stretch": dict(head=(115, 70), torso=[(110, 150), (115, 92)],
        limbs=[[(110, 150), (175, 150), (170, 198)], [(110, 150), (75, 196), (42, 130)], [(115, 94), (150, 120), (172, 148)]],
        caption=["Hinteres Knie an der Wand,", "Gesäß fest, Rippen runter"], tag="WAND", wall=True),
    "Couch stretch, gentle": None,
    "Banded hip distraction": dict(head=(135, 70), torso=[(130, 150), (134, 92)],
        limbs=[[(130, 150), (200, 150), (180, 198)], [(130, 150), (90, 198), (40, 198)], [(134, 96), (170, 125), (195, 148)]],
        props=[band([(128, 150), (80, 130), (30, 112)], anchor=(24, 110))], caption=["Band hoch am Oberschenkel,", "nach hinten ziehen, in den Ausfall sinken"], tag="BAND"),
    "Glute smash": dict(head=(115, 104), torso=[(150, 178), (125, 126)],
        limbs=[[(150, 178), (200, 135), (225, 198)], [(150, 178), (185, 142), (203, 134)], [(125, 130), (105, 165), (95, 198)]],
        props=[ball(150, 191, 11)], caption=["Auf dem Ball, Knöchel über Knie,", "langsam rollen"], tag="BALL"),
    "Pigeon stretch": dict(head=(195, 118), torso=[(118, 170), (178, 130)],
        limbs=[[(118, 172), (70, 190), (25, 198)], [(118, 172), (180, 178), (132, 198)], [(178, 132), (210, 165), (226, 198)]],
        caption=["Schienbein quer,", "Becken gerade, nach vorn falten"]),
    "90/90": dict(head=(160, 110), torso=[(160, 190), (160, 136)],
        limbs=[[(160, 192), (222, 186), (196, 198)], [(160, 192), (98, 186), (124, 198)], [(160, 140), (196, 152), (214, 150)], [(160, 140), (124, 152), (106, 150)]],
        props=[arc("M 120 98 Q 160 70 200 98")]),
    "Deep squat": dict(head=(140, 86), torso=[(120, 170), (135, 108)],
        limbs=[[(120, 170), (170, 150), (150, 198)], [(135, 110), (165, 135), (178, 144)]],
        caption=["Ellbogen drücken die Knie raus,", "Brust hoch, Fersen am Boden"]),
    "Downward dog walk": dict(head=(70, 138), torso=[(85, 122), (150, 78)],
        limbs=[[(150, 78), (195, 140), (230, 198)], [(150, 78), (200, 112), (214, 168)], [(85, 122), (70, 160), (60, 198)]],
        caption=["Hüfte hoch, abwechselnd", "ein Knie beugen, Fersen runter"]),
    "Plantar ball roll": dict(head=(150, 30), torso=[(150, 55), (150, 110)],
        limbs=[[(150, 110), (152, 155), (150, 198)], [(150, 110), (180, 150), (208, 186)], [(150, 58), (168, 85), (152, 108)]],
        props=[ball(214, 191, 11)], caption=["Langsamer Druck", "von Ferse bis Vorfuß"], tag="BALL"),
    "Calf smash": dict(head=(73, 110), torso=[(110, 180), (85, 130)],
        limbs=[[(110, 180), (165, 185), (215, 188)], [(110, 180), (150, 148), (200, 176)], [(85, 133), (70, 170), (62, 198)]],
        props=[roller(178, 190, 11)], caption=["Auf Tiefpunkten pausieren,", "Fuß beugen"], tag="BALL / ROLLE"),
    "Banded ankle mobilization": dict(head=(132, 70), torso=[(130, 148), (132, 92)],
        limbs=[[(130, 148), (205, 148), (172, 198)], [(130, 148), (90, 198), (40, 198)], [(132, 96), (168, 125), (205, 146)]],
        props=[band([(172, 196), (100, 170), (30, 140)], anchor=(24, 138))], caption=["Band am Knöchel,", "Knie über die Zehen schieben"], tag="BAND"),
    "Shin roll": dict(head=(222, 118), torso=[(120, 135), (200, 128)],
        limbs=[[(120, 135), (118, 190), (50, 194)], [(200, 130), (212, 165), (215, 198)], [(200, 134), (225, 168), (240, 198)]],
        props=[roller(90, 190, 12)], caption=["Schienbein auf der Rolle,", "vom Knöchel bis unters Knie"], tag="ROLLE"),
    "Hamstring stretch": dict(head=(205, 150), torso=[(120, 190), (190, 160)],
        limbs=[[(120, 190), (180, 194), (245, 196)], [(120, 190), (90, 152), (110, 198)], [(190, 162), (220, 178), (240, 190)]],
        caption=["Bein gestreckt, aus der Hüfte beugen,", "Rücken flach"]),
    "Back rolls": dict(head=(74, 190), torso=[(165, 186), (98, 182)],
        limbs=[[(165, 186), (122, 128), (160, 146)], [(100, 182), (112, 154), (124, 132)]],
        props=[arc("M 205 150 Q 225 185 195 196")]),
    "Hamstring floss": dict(head=(130, 62), torso=[(130, 138), (130, 86)],
        limbs=[[(130, 140), (190, 148), (250, 154)], [(130, 140), (180, 148), (185, 198)], [(130, 92), (160, 115), (180, 140)]],
        props=[f'<rect x="88" y="172" width="90" height="30" rx="4" fill="#c9c3b4" stroke="{INK}" stroke-width="3"/>', ball(130, 158, 14),
               arc("M 262 120 Q 275 150 262 180")], caption=["Auf Ball und Box,", "Knie strecken und beugen"], tag="BALL + BOX"),
    "Banded hamstring stretch": dict(head=(68, 190), torso=[(85, 194), (150, 194)],
        limbs=[[(150, 194), (215, 196), (262, 196)], [(150, 194), (185, 120), (205, 70)], [(88, 194), (105, 160), (125, 140)]],
        props=[band([(205, 72), (160, 105), (126, 140)])], caption=["Band um den Fuß, Bein gestreckt,", "5 s drücken, dann weiter ziehen"], tag="BAND"),
    "Quad smash": dict(head=(62, 140), torso=[(88, 150), (160, 165)],
        limbs=[[(160, 165), (205, 172), (250, 182)], [(88, 150), (86, 196), (125, 196)]],
        props=[roller(172, 184, 14)], caption=["Langsame Bahnen,", "anspannen und lösen"], tag="ROLLE"),
    "Deep lunge": dict(head=(150, 75), torso=[(140, 152), (145, 98)],
        limbs=[[(140, 152), (205, 150), (200, 198)], [(140, 152), (95, 175), (45, 196)], [(146, 100), (160, 62), (172, 30)]],
        caption=["Hüfte nach vorn,", "Brust aufrecht, Arme hoch"]),
    "T-spine extension": dict(head=(82, 184), torso=[(172, 184), (105, 172)],
        limbs=[[(172, 184), (200, 148), (218, 198)], [(105, 172), (96, 148), (82, 158)]],
        props=[roller(112, 190, 12)], caption=["Rolle quer unter dem oberen Rücken,", "Segment für Segment überstrecken"], tag="ROLLE"),
    "Cobra": dict(head=(105, 128), torso=[(180, 192), (115, 150)],
        limbs=[[(180, 192), (230, 196), (272, 198)], [(115, 154), (118, 178), (120, 198)]],
        caption=["Hüfte bleibt am Boden,", "Brust hoch, Schultern weg von den Ohren"]),
    "Open book": dict(head=(85, 190), torso=[(170, 190), (100, 188)],
        limbs=[[(170, 190), (215, 170), (235, 196)], [(100, 188), (60, 196)], [(102, 184), (100, 130), (96, 96)]],
        props=[arc("M 135 120 Q 110 80 80 100")], caption=["Seitlage, Knie 90°,", "oberen Arm aufdrehen, Blick folgt"]),
}


CAPTIONS = {
    "Child's pose": "Hüfte zu den Fersen, Arme lang",
    "World's greatest stretch": "Tiefer Ausfallschritt, Arm aufdrehen",
    "Couch stretch": "Knie an der Wand, Gesäß fest",
    "Couch stretch, gentle": "Knie an der Wand, nur sanft dehnen",
    "Banded hip distraction": "Band nach hinten, in den Ausfall sinken",
    "Glute smash": "Auf dem Ball, Knöchel über Knie",
    "Pigeon stretch": "Schienbein quer, nach vorn falten",
    "90/90": "Knie 90°, von Seite zu Seite schwenken",
    "Deep squat": "Ellbogen drücken Knie raus, Brust hoch",
    "Downward dog walk": "Hüfte hoch, abwechselnd Knie beugen",
    "Plantar ball roll": "Langsam von Ferse bis Vorfuß rollen",
    "Calf smash": "Auf Tiefpunkten pausieren, Fuß beugen",
    "Banded ankle mobilization": "Band am Knöchel, Knie über die Zehen",
    "Shin roll": "Schienbein rollen, Knöchel bis unters Knie",
    "Hamstring stretch": "Bein gestreckt, aus der Hüfte beugen",
    "Back rolls": "Wirbel für Wirbel abrollen, schaukeln",
    "Hamstring floss": "Auf Ball und Box, Knie strecken und beugen",
    "Banded hamstring stretch": "5 s ins Band drücken, dann weiter ziehen",
    "Quad smash": "Langsame Bahnen, anspannen und lösen",
    "Deep lunge": "Hüfte nach vorn, Brust aufrecht",
    "T-spine extension": "Rolle quer unter dem oberen Rücken",
    "Cobra": "Hüfte am Boden, Brust hoch",
    "Open book": "Seitlage, oberen Arm aufdrehen",
}


def main():
    out = Path(__file__).resolve().parent.parent / "img"
    out.mkdir(exist_ok=True)
    names = {ex for _, _, items in mat.MOB.values() for ex, *_ in items}
    pose = dict(POSES)
    pose["Couch stretch, gentle"] = dict(POSES["Couch stretch"])
    missing = sorted(names - set(pose))
    if missing:
        sys.exit("no pose for: " + ", ".join(missing))
    for name in sorted(names):
        (out / (mat.key(name) + ".svg")).write_text(fig(**{**pose[name], "caption": CAPTIONS[name]}), encoding="utf-8")
        print(mat.key(name))


if __name__ == "__main__":
    main()
