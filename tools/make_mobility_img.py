"""Generates the stick-figure SVGs for ALL mat exercises (mobility, strength, core, ME) into ./img (run: python tools/make_mobility_img.py).
Colours: the body is plain ink, everything that is equipment or movement (tag, band, ball, roller, box, wall, arrows) is teal,
and the area that is stretched, massaged or working is a rough orange line next to the body part (ZONES).
Every head has a face (FACES), so front and back of the body are clear."""
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tcoach import mat  # noqa: E402

BG, INK, ORANGE, TEAL, GREY = "#f4f1ea", "#1b1b1b", "#ff7a1a", "#0a8fb0", "#555"
W, H, GROUND = 320, 212, 202


def pl(pts, w=7):
    return (f'<polyline points="{" ".join(f"{x},{y}" for x, y in pts)}" fill="none" stroke="{INK}" '
            f'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>')


def zone(p, q, side, a=0.1, b=0.9, off=10):
    """Orange line next to the segment p-q (from share a to share b), on the side given as u(p), d(own), l(eft) or r(ight)."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    n = math.hypot(dx, dy)
    nx, ny = -dy / n, dx / n
    hx, hy = {"u": (0, -1), "d": (0, 1), "l": (-1, 0), "r": (1, 0)}[side]
    if nx * hx + ny * hy < 0:
        nx, ny = -nx, -ny
    x1, y1, x2, y2 = p[0] + dx * a + nx * off, p[1] + dy * a + ny * off, p[0] + dx * b + nx * off, p[1] + dy * b + ny * off
    return zpath(f"M {x1:.1f} {y1:.1f} Q {(x1 + x2) / 2 + nx * 5:.1f} {(y1 + y2) / 2 + ny * 5:.1f} {x2:.1f} {y2:.1f}")


def zpath(d):
    return f'<path d="{d}" fill="none" stroke="{ORANGE}" stroke-width="6" stroke-linecap="round"/>'


def glute(x, y):
    """Glute of a figure that looks to the right, hip at x, y."""
    return zpath(f"M {x - 9} {y - 13} Q {x - 21} {y + 3} {x - 10} {y + 17}")


def face(cx, cy, look, crown):
    """Eyes, mouth and nose. look: degrees (0 right, 90 up, 180 left, 270 down) or "front" (towards the viewer); crown: where the top of the head points."""
    c = math.radians(crown)
    cv = (math.cos(c), -math.sin(c))
    front = look == "front"
    f = math.radians(crown - 90 if front else look)
    fv = (math.cos(f), -math.sin(f))

    def at(a, b):
        return f"{cx + a * fv[0] + b * cv[0]:.1f} {cy + a * fv[1] + b * cv[1]:.1f}"
    eyes, mouth = (((-4.5, 3), (4.5, 3)), ((-5, -4), (0, -9.5), (5, -4))) if front else (((1.5, 3), (8, 3)), ((0.5, -4.5), (5, -9), (9, -4)))
    out = []
    for e in eyes:
        x, y = at(*e).split()
        out.append(f'<circle cx="{x}" cy="{y}" r="2.1" fill="{INK}"/>')
    out.append(f'<path d="M {at(*mouth[0])} Q {at(*mouth[1])} {at(*mouth[2])}" fill="none" stroke="{INK}" stroke-width="2.4" stroke-linecap="round"/>')
    if not front:
        out.append(f'<path d="M {at(15, 4)} L {at(21, -1)} L {at(15, -3)} z" fill="{INK}" stroke="{INK}" stroke-width="2" stroke-linejoin="round"/>')
    return "".join(out)


def fig(head, torso, limbs, props=(), caption="", tag=None, wall=False, flip=False, look=None, zones=(), ground=True):
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">',
         f'<defs><marker id="a" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto">'
         f'<path d="M0,0 L10,5 L0,10 z" fill="{TEAL}"/></marker></defs>',
         f'<rect width="{W}" height="{H}" rx="14" fill="{BG}"/>',
         f'<line x1="20" y1="{GROUND}" x2="300" y2="{GROUND}" stroke="{INK}" stroke-width="3" opacity=".35"/>' if ground else ""]
    if flip:
        s.append('<g transform="translate(320,0) scale(-1,1)">')
    if wall:
        s.append(f'<line x1="26" y1="40" x2="26" y2="{GROUND}" stroke="{TEAL}" stroke-width="6" opacity=".55"/>')
    s.extend(props)
    (x1, y1), (x2, y2) = torso
    s.append(pl(torso, 9))
    for i, limb in enumerate(limbs):
        s.append(pl(limb, 7 if i % 2 == 0 else 6))
    s.extend(zones)
    s.append(f'<circle cx="{head[0]}" cy="{head[1]}" r="15" fill="{BG}" stroke="{INK}" stroke-width="5"/>')
    if look:
        s.append(face(*head, *look))
    if flip:
        s.append("</g>")
    if caption:
        s.append(f'<text x="{W / 2:g}" y="222" text-anchor="middle" font-family="Arial,sans-serif" font-size="13" fill="{GREY}">{caption}</text>')
    if tag:
        tw = 14 + 9 * len(tag)
        s.append(f'<rect x="12" y="12" width="{tw}" height="26" rx="13" fill="{TEAL}"/>'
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
        caption=["Hinteres Knie an der Wand,", "Gesäß fest, Rippen runter"], tag="WALL", wall=True),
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
        limbs=[[(150, 78), (195, 140), (230, 198)], [(150, 78), (166, 148), (218, 194)], [(85, 122), (70, 160), (60, 198)]],
        caption=["Hüfte hoch, abwechselnd", "ein Knie beugen, Fersen runter"]),
    "Plantar ball roll": dict(head=(150, 30), torso=[(150, 55), (150, 110)],
        limbs=[[(150, 110), (152, 155), (150, 198)], [(150, 110), (178, 142), (204, 173), (232, 173)], [(150, 58), (132, 84), (149, 108)]],
        props=[ball(216, 190, 11)], caption=["Langsamer Druck", "von Ferse bis Vorfuß"], tag="BALL"),
    "Calf smash": dict(head=(73, 110), torso=[(110, 180), (85, 130)],
        limbs=[[(110, 180), (165, 185), (215, 188)], [(110, 180), (150, 148), (200, 176)], [(85, 133), (70, 170), (62, 198)]],
        props=[roller(178, 190, 11)], caption=["Auf Tiefpunkten pausieren,", "Fuß beugen"], tag="BALL / ROLLER"),
    "Banded ankle mobilization": dict(head=(132, 70), torso=[(130, 148), (132, 92)],
        limbs=[[(130, 148), (205, 148), (172, 198)], [(130, 148), (90, 198), (40, 198)], [(132, 96), (168, 125), (205, 146)]],
        props=[band([(172, 196), (100, 170), (30, 140)], anchor=(24, 138))], caption=["Band am Knöchel,", "Knie über die Zehen schieben"], tag="BAND"),
    "Shin roll": dict(head=(222, 118), torso=[(120, 135), (200, 128)],
        limbs=[[(120, 135), (120, 182), (50, 174)], [(200, 130), (212, 165), (215, 198)], [(200, 134), (225, 168), (240, 198)]],
        props=[roller(84, 190, 12)], caption=["Schienbein auf der Rolle,", "vom Knöchel bis unters Knie"], tag="ROLLER"),
    "Hamstring stretch": dict(head=(192, 112), torso=[(120, 190), (174, 134)],
        limbs=[[(120, 190), (180, 194), (245, 196)], [(120, 190), (168, 170), (160, 192)], [(172, 138), (205, 162), (236, 186)]],
        caption=["Bein gestreckt, aus der Hüfte beugen,", "Rücken flach"]),
    "Back rolls": dict(head=(74, 190), torso=[(165, 186), (98, 182)],
        limbs=[[(165, 186), (122, 128), (160, 146)], [(100, 182), (112, 154), (124, 132)]],
        props=[arc("M 205 150 Q 225 185 195 196")]),
    "Hamstring floss": dict(head=(130, 62), torso=[(130, 138), (130, 86)],
        limbs=[[(130, 140), (190, 148), (250, 154)], [(130, 140), (180, 148), (185, 198)], [(130, 92), (160, 115), (180, 140)]],
        props=[f'<rect x="88" y="172" width="90" height="30" rx="4" fill="#9fd3df" stroke="{TEAL}" stroke-width="3"/>', ball(130, 158, 14),
               arc("M 262 120 Q 275 150 262 180")], caption=["Auf Ball und Box,", "Knie strecken und beugen"], tag="BALL + BOX"),
    "Banded hamstring stretch": dict(head=(68, 190), torso=[(85, 194), (150, 194)],
        limbs=[[(150, 194), (215, 196), (262, 196)], [(150, 194), (185, 120), (205, 70)], [(88, 194), (105, 160), (125, 140)]],
        props=[band([(205, 72), (160, 105), (126, 140)])], caption=["Band um den Fuß, Bein gestreckt,", "5 s drücken, dann weiter ziehen"], tag="BAND"),
    "Quad smash": dict(head=(62, 140), torso=[(88, 150), (160, 165)],
        limbs=[[(160, 165), (205, 172), (250, 182)], [(88, 150), (86, 196), (125, 196)]],
        props=[roller(172, 184, 14)], caption=["Langsame Bahnen,", "anspannen und lösen"], tag="ROLLER"),
    "Deep lunge": dict(head=(150, 75), torso=[(140, 152), (145, 98)],
        limbs=[[(140, 152), (205, 150), (200, 198)], [(140, 152), (95, 175), (45, 196)], [(146, 100), (160, 62), (172, 30)]],
        caption=["Hüfte nach vorn,", "Brust aufrecht, Arme hoch"]),
    "T-spine extension": dict(head=(82, 184), torso=[(172, 184), (105, 172)],
        limbs=[[(172, 184), (200, 148), (218, 198)], [(105, 172), (96, 148), (82, 158)]],
        props=[roller(112, 190, 12)], caption=["Rolle quer unter dem oberen Rücken,", "Segment für Segment überstrecken"], tag="ROLLER"),
    "Cobra": dict(head=(105, 128), torso=[(180, 192), (115, 150)],
        limbs=[[(180, 192), (230, 196), (272, 198)], [(115, 154), (118, 178), (120, 198)]],
        caption=["Hüfte bleibt am Boden,", "Brust hoch, Schultern weg von den Ohren"]),
    "Open book": dict(head=(85, 190), torso=[(170, 190), (100, 188)],
        limbs=[[(170, 190), (215, 170), (235, 196)], [(100, 188), (60, 196)], [(102, 184), (100, 130), (96, 96)]],
        props=[arc("M 135 120 Q 110 80 80 100")], caption=["Seitlage, Knie 90°,", "oberen Arm aufdrehen, Blick folgt"]),
}


def box(x, y, w, h):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="#9fd3df" stroke="{TEAL}" stroke-width="3"/>'


def weight(cx, cy, r=11):
    return f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{TEAL}"/><circle cx="{cx}" cy="{cy}" r="{r // 2}" fill="{BG}"/>'


def up(x, y1, y2):
    return arc(f"M {x} {y1} L {x} {y2}")


# graphics keyed by file name (strength, core, ME); body is plain ink, equipment teal, no text except the tag
EXTRA = {
    "single-leg-glute-bridge": dict(head=(62, 184), torso=[(84, 194), (168, 150)],
        limbs=[[(168, 150), (212, 142), (224, 198)], [(168, 150), (250, 102)], [(88, 196), (128, 198)]],
        props=[up(110, 150, 112)]),
    "glute-bridge": dict(head=(62, 184), torso=[(84, 194), (168, 150)],
        limbs=[[(168, 150), (212, 142), (224, 198)], [(168, 150), (196, 140), (208, 198)], [(88, 196), (128, 198)]],
        props=[up(110, 150, 112)]),
    "side-plank": dict(head=(66, 108), torso=[(84, 130), (168, 162)],
        limbs=[[(168, 162), (254, 192)], [(84, 130), (84, 198), (124, 198)], [(88, 128), (94, 76)]]),
    "side-plank-right": None,
    "side-plank-left": None,
    "single-leg-balance": dict(head=(160, 42), torso=[(160, 60), (160, 126)],
        limbs=[[(160, 126), (158, 165), (158, 200)], [(160, 126), (198, 128), (198, 168)], [(160, 72), (128, 98), (120, 120)], [(160, 72), (192, 98), (200, 120)]]),
    "front-lunge": dict(head=(150, 46), torso=[(150, 66), (150, 124)],
        limbs=[[(150, 124), (198, 130), (198, 198)], [(150, 124), (112, 190), (62, 194)], [(150, 76), (136, 90), (150, 103)]],
        props=[up(262, 84, 150)]),
    "box-step-up": dict(head=(168, 40), torso=[(164, 60), (160, 118)],
        limbs=[[(160, 118), (205, 126), (208, 160)], [(160, 118), (148, 160), (140, 200)], [(164, 70), (148, 92), (164, 108)]],
        props=[box(188, 162, 92, 40), up(100, 160, 100)], tag="BOX"),
    "box-step-down": dict(head=(120, 28), torso=[(122, 48), (124, 98)],
        limbs=[[(124, 98), (130, 132), (122, 166)], [(124, 98), (166, 130), (178, 198)], [(122, 58), (107, 80), (122, 96)]],
        props=[box(80, 168, 90, 34), up(236, 100, 170)], tag="BOX"),
    "push-up": dict(head=(232, 112), torso=[(205, 130), (130, 160)],
        limbs=[[(130, 160), (62, 196)], [(205, 130), (212, 198)]], props=[up(150, 76, 118)]),
    "push-up-feet-elevated": dict(head=(232, 112), torso=[(205, 130), (130, 148)],
        limbs=[[(130, 148), (66, 160)], [(205, 130), (212, 198)]], props=[box(28, 164, 86, 38), up(160, 76, 112)], tag="BOX"),
    "single-leg-rdl": dict(head=(248, 100), torso=[(148, 118), (226, 106)],
        limbs=[[(148, 118), (146, 160), (142, 200)], [(148, 118), (104, 112), (58, 108)], [(224, 108), (228, 148), (226, 172)]],
        props=[arc("M 168 70 L 110 70"), f'<rect x="212" y="166" width="28" height="32" rx="7" fill="#9fd3df" stroke="{TEAL}" stroke-width="3"/>'], tag="BACKPACK"),
    "nordic-hamstring-curl": dict(head=(122, 80), torso=[(130, 102), (162, 152)],
        limbs=[[(162, 152), (186, 198)], [(186, 198), (262, 198)], [(130, 104), (100, 134), (90, 164)]],
        props=[box(240, 164, 64, 38), arc("M 84 60 Q 56 100 76 150")], tag="SOFA"),
    "split-jump-squat": dict(head=(160, 36), torso=[(160, 54), (160, 108)],
        limbs=[[(160, 108), (204, 118), (206, 164)], [(160, 108), (118, 142), (78, 150)], [(160, 64), (138, 88), (150, 100)], [(160, 64), (182, 88), (170, 100)]],
        props=[up(40, 170, 120), up(280, 170, 120)]),
    "squat-jump": dict(head=(160, 28), torso=[(160, 46), (160, 104)],
        limbs=[[(160, 104), (162, 146), (160, 176)], [(160, 104), (150, 146), (150, 176)], [(160, 54), (142, 22)], [(160, 54), (180, 22)]],
        props=[up(56, 170, 110), up(264, 170, 110)]),
    "goblet-squat": dict(head=(146, 54), torso=[(124, 150), (142, 80)],
        limbs=[[(124, 150), (178, 138), (170, 198)], [(142, 84), (168, 112), (160, 96)]],
        props=[weight(162, 94, 12)], tag="WEIGHT"),
    "2-hand-kettlebell-swing": dict(head=(140, 40), torso=[(140, 60), (140, 120)],
        limbs=[[(140, 120), (152, 160), (146, 200)], [(140, 70), (178, 76), (208, 80)]],
        props=[weight(220, 82, 12), arc("M 190 176 Q 250 150 232 100")], tag="KETTLEBELL"),
    "dead-bug": dict(head=(60, 184), torso=[(82, 194), (166, 194)],
        limbs=[[(166, 194), (166, 146), (214, 146)], [(166, 194), (222, 186), (270, 174)], [(92, 192), (92, 122)], [(90, 192), (64, 136), (36, 116)]]),
    "plank-with-shoulder-taps": dict(head=(236, 120), torso=[(205, 132), (130, 160)],
        limbs=[[(130, 160), (62, 196)], [(205, 132), (212, 198)], [(205, 132), (232, 156), (214, 164)]],
        props=[arc("M 226 168 Q 190 190 200 146")]),
    "single-leg-calf-raise": dict(head=(160, 26), torso=[(158, 46), (156, 96)],
        limbs=[[(156, 96), (161, 128), (158, 154), (182, 164)], [(156, 96), (148, 130), (116, 142)], [(158, 56), (182, 74), (206, 72)]],
        props=[box(172, 168, 92, 34), up(70, 160, 100)], tag="BOX"),
    "bent-knee-calf-raise": dict(head=(150, 34), torso=[(146, 54), (142, 102)],
        limbs=[[(142, 102), (180, 126), (160, 156), (184, 166)], [(142, 102), (136, 136), (104, 148)], [(146, 64), (172, 80), (198, 76)]],
        props=[box(174, 169, 92, 33), up(64, 160, 100)], tag="BOX"),
    "one-arm-row": dict(head=(214, 76), torso=[(110, 108), (190, 92)],
        limbs=[[(110, 108), (120, 152), (108, 198)], [(190, 94), (202, 126), (206, 158)], [(110, 108), (98, 154), (80, 198)], [(188, 94), (150, 74), (152, 118)]],
        props=[box(186, 162, 92, 40), f'<rect x="139" y="122" width="26" height="34" rx="7" fill="#9fd3df" stroke="{TEAL}" stroke-width="3"/>', up(50, 160, 110)], tag="BACKPACK"),
    # seen from above, lying on the mat
    "windshield-wiper": dict(head=(160, 38), torso=[(160, 60), (160, 116)],
        limbs=[[(160, 116), (208, 122), (256, 128)], [(160, 116), (206, 132), (252, 142)], [(160, 66), (122, 68), (84, 66)], [(160, 66), (198, 68), (236, 66)]],
        props=[f'<rect x="112" y="12" width="96" height="188" rx="8" fill="#e3dccb"/>',
               f'<g opacity=".22">{pl([(160, 116), (112, 122), (64, 128)])}{pl([(160, 116), (114, 132), (68, 142)])}</g>',
               arc("M 84 160 Q 160 206 238 160")], ground=False),
    "kayaker": dict(head=(98, 92), torso=[(134, 186), (106, 118)],
        limbs=[[(134, 186), (184, 148), (232, 166)], [(108, 124), (140, 140), (170, 130)]],
        props=[arc("M 214 124 Q 200 84 146 98")]),
    "cat-cow": dict(head=(212, 150), torso=[(104, 136), (150, 106)],
        limbs=[[(150, 106), (192, 132)], [(104, 136), (104, 198), (58, 198)], [(192, 132), (196, 198)]],
        props=[up(150, 82, 48), up(150, 156, 190)]),
    "bird-dog": dict(head=(214, 122), torso=[(112, 132), (190, 126)],
        limbs=[[(112, 132), (112, 198), (66, 198)], [(112, 132), (62, 126), (30, 126)], [(190, 126), (192, 198)], [(190, 126), (252, 122)]]),
}
EXTRA["side-plank-right"] = EXTRA["side-plank"]
EXTRA["side-plank-left"] = dict(EXTRA["side-plank"], flip=True)


# where each figure looks: (look, crown), see face()
R = (0, 90)            # upright, looks to the right
SUPINE = (90, 180)     # on the back, head on the left
PRONE = (290, 20)      # hands and knees / plank, head on the right
FACES = {
    "child-s-pose": (270, 180), "world-s-greatest-stretch": ("front", 65), "couch-stretch": R, "couch-stretch-gentle": R,
    "banded-hip-distraction": R, "glute-smash": R, "pigeon-stretch": (345, 75), "90-90": ("front", 90), "deep-squat": R,
    "downward-dog-walk": (304, 214), "plantar-ball-roll": (335, 65), "calf-smash": R, "banded-ankle-mobilization": R,
    "shin-roll": PRONE, "hamstring-stretch": (330, 60), "back-rolls": SUPINE, "hamstring-floss": R, "banded-hamstring-stretch": SUPINE,
    "quad-smash": (195, 105), "deep-lunge": R, "t-spine-extension": (105, 195), "cobra": (180, 90), "open-book": SUPINE,
    "single-leg-glute-bridge": SUPINE, "glute-bridge": SUPINE, "side-plank": ("front", 150), "single-leg-balance": R, "front-lunge": R,
    "box-step-up": R, "box-step-down": R, "push-up": PRONE, "push-up-feet-elevated": PRONE, "single-leg-rdl": (285, 15),
    "nordic-hamstring-curl": (213, 123), "split-jump-squat": R, "squat-jump": ("front", 90), "goblet-squat": R,
    "2-hand-kettlebell-swing": R, "dead-bug": SUPINE, "plank-with-shoulder-taps": PRONE, "windshield-wiper": ("front", 90), "single-leg-calf-raise": R, "bent-knee-calf-raise": R, "one-arm-row": (300, 30), "kayaker": R, "cat-cow": (240, 330), "bird-dog": (285, 15),
}
# what is stretched (mobility), massaged (ball, roller) or working (strength): rough on purpose
ZONES = {
    "child-s-pose": [zone((145, 168), (222, 172), "u")],                                                  # back, lats
    "world-s-greatest-stretch": [zone((150, 150), (100, 172), "d", 0, .9), zone((150, 150), (183, 100), "l", .2, .9)],  # hip flexor, upper back
    "couch-stretch": [zone((110, 150), (75, 196), "r", -.05, .85)],                                       # quad, hip flexor
    "banded-hip-distraction": [zone((130, 150), (90, 198), "r", .05, .65)],                               # hip flexor
    "glute-smash": [zone((150, 178), (200, 135), "d", .05, .5)],                                          # glute
    "pigeon-stretch": [zpath("M 94 168 Q 102 148 126 150")],                                              # glute
    "90-90": [zone((160, 192), (222, 186), "u", .15, .7), zone((160, 192), (98, 186), "u", .15, .7)],     # hips
    "deep-squat": [zone((120, 170), (170, 150), "d", -.05, .38), zone((170, 150), (150, 198), "l", .5, .95)],  # hips / adductors, ankle
    "downward-dog-walk": [zone((150, 78), (195, 140), "r", .3, .95), zone((195, 140), (230, 198), "r", .15, .85)],      # hamstring, calf
    "plantar-ball-roll": [zpath("M 202 182 L 233 182")],                                                  # sole
    "calf-smash": [zone((165, 185), (215, 188), "d", 0, .7, 9)],                                          # calf
    "banded-ankle-mobilization": [zone((205, 148), (172, 198), "l", .35, .9)],                            # calf, Achilles
    "shin-roll": [zone((120, 182), (50, 174), "d", .2, .85, 8)],                                          # shin
    "hamstring-stretch": [zone((120, 190), (180, 194), "d", .15, 1.1, 8)],                                # hamstring
    "back-rolls": [zone((165, 186), (98, 182), "d", .1, .9, 9)],                                          # back
    "hamstring-floss": [zone((130, 140), (190, 148), "d", .35, .95)],                                     # hamstring
    "banded-hamstring-stretch": [zone((150, 194), (185, 120), "r", .2, .95)],                             # hamstring
    "quad-smash": [zone((160, 165), (205, 172), "d", -.05, .95)],                                         # quad
    "deep-lunge": [zone((140, 152), (95, 175), "d", 0, .9)],                                              # hip flexor
    "t-spine-extension": [zone((172, 184), (105, 172), "d", .5, 1.05, 9)],                                # upper back
    "cobra": [zone((180, 192), (115, 150), "d", .2, .85)],                                                # belly, front of the hip
    "open-book": [zone((170, 190), (100, 188), "u", .3, .8)],                                             # chest, upper back
    "single-leg-glute-bridge": [zpath("M 146 174 Q 172 172 194 157")], "glute-bridge": [zpath("M 146 174 Q 172 172 190 157")],   # glutes
    "side-plank": [zone((84, 130), (168, 162), "d", .2, 1.05)],                                           # obliques
    "single-leg-balance": [glute(160, 126)],
    "front-lunge": [zone((150, 124), (198, 130), "u", .25, .95), glute(150, 124)],                        # quad, glute
    "box-step-up": [zone((160, 118), (205, 126), "u", .3, .95), glute(160, 118)],
    "box-step-down": [zone((124, 98), (130, 132), "r", .4, 1.05, 9)],                                         # quad
    "push-up": [zone((205, 130), (130, 160), "d", .12, .5), zone((205, 130), (212, 198), "l", .42, .82)],  # chest, triceps
    "push-up-feet-elevated": [zone((205, 130), (130, 148), "d", .12, .5), zone((205, 130), (212, 198), "l", .42, .82)],
    "single-leg-rdl": [zone((148, 118), (146, 160), "l", .2, 1)],                                         # hamstring
    "nordic-hamstring-curl": [zone((162, 152), (186, 198), "r", 0, .8)],                                  # hamstring
    "split-jump-squat": [zone((160, 108), (204, 118), "u", .3, .95), zone((160, 108), (118, 142), "d", .1, .9)],
    "squat-jump": [zone((160, 104), (162, 146), "r", .15, 1), zone((160, 104), (150, 146), "l", .15, 1)],  # quads
    "goblet-squat": [zone((124, 150), (178, 138), "u", .3, .95), glute(124, 150)],
    "2-hand-kettlebell-swing": [glute(140, 120), zone((140, 120), (152, 160), "l", .55, 1.05)],           # glute, hamstring
    "dead-bug": [zone((82, 194), (166, 194), "u", .3, .88)],                                              # abs
    "plank-with-shoulder-taps": [zone((205, 132), (130, 160), "d", .3, .95)],                             # abs
    "single-leg-calf-raise": [zone((161, 128), (158, 154), "l", .1, 1)],                                  # calf, Achilles
    "bent-knee-calf-raise": [zone((180, 126), (160, 156), "l", .15, 1.05)],                                # soleus, Achilles
    "one-arm-row": [zone((190, 92), (110, 108), "u", .1, .85)],                                           # upper back, lats
    "windshield-wiper": [zone((160, 60), (160, 116), "l", .3, .95), zone((160, 60), (160, 116), "r", .3, .95)],   # obliques
    "kayaker": [zone((134, 186), (106, 118), "r", .22, .68)],                                             # obliques
    "cat-cow": [zpath("M 106 122 Q 150 66 190 118")],                                                     # spine
    "bird-dog": [zpath("M 80 117 Q 112 119 152 117")],                                                    # glute, lower back
}


def drawing(k, kw):
    """SVG for file name k: pose plus its face and zone. The variants of an exercise share both."""
    base = k if k in FACES else re.sub("-(right|left|gentle)$", "", k)
    kw = {a: b for a, b in kw.items() if a != "caption"}
    return fig(**kw, look=FACES[base], zones=ZONES[re.sub("-gentle$", "", base)])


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
        (out / (mat.key(name) + ".svg")).write_text(drawing(mat.key(name), pose[name]), encoding="utf-8")
        print(mat.key(name))
    for k, kw in EXTRA.items():
        (out / (k + ".svg")).write_text(drawing(k, kw), encoding="utf-8")
        print(k)


if __name__ == "__main__":
    main()
