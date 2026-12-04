"""Builds the 'guerreiro' sprite through the same engine the MCP server uses."""
import math
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJ))
from pixelart.engine import Sprite, Workspace  # noqa: E402

OUT = PROJ / "export" / "guerreiro" / "previews"
ws = Workspace(PROJ)

PALETTE = {
    "k": "#1a1420",
    "s": "#f0c09a", "S": "#c98a6a",
    "m": "#d4dbe6", "M": "#95a0b5", "n": "#5d6680", "w": "#ffffff",
    "r": "#c0393f", "R": "#80243a",
    "p": "#6d6a98", "P": "#4b4870", "q": "#353252",
    "b": "#8a5530", "B": "#573420", "c": "#3d2416",
    "g": "#f2c14e", "G": "#b07a24",
    "u": "#3a6fc4", "U": "#24447e",
}
LAYERS = ["outline", "leg_far", "shield", "leg_near", "body", "arm", "fx"]

PARTS = {
    "head": ([
        "....mmmmm....",
        "..mmmwwmmmm..",
        ".mmmwmmmmmmM.",
        "mmmmmmmmmmmMM",
        "MMMMMMMMMMMMn",
        "nMMMMnSSssss.",
        "nMMMMnssskss.",
        "nMMMMnsssssss",
        "nnMMMnSssss..",
        ".nnnnnSSSs...",
        "......SS.....",
    ], (6, 10)),
    "torso": ([
        "..rrrrrrr..",
        ".rrmmmmmmr.",
        ".rmmwwmmmmM",
        ".rmmwmmmmmM",
        ".rmmmmmmmMM",
        ".rRmmmmmMMn",
        ".rRMMMMMMnn",
        ".bbbbbbbgbb",
        ".rrrrrrrrrR",
        "rrRrrrrRrrR",
        "rRRrRRrRRrR",
    ], (5, 8)),
    "thigh": ([
        "ppp",
        "ppP",
        "ppP",
        "ppP",
        "ppP",
    ], (1, 0)),
    "shin": ([
        "ppP.",
        "ppP.",
        "ppP.",
        "bbB.",
        "bbbB.",
        "bbbbB",
        "BBBBB",
    ], (1, 0)),
    "upper_arm": ([
        "MMMn",
        "MMnn",
        ".rR.",
        ".rR.",
        ".rR.",
    ], (1, 0)),
    "forearm": ([
        ".rR",
        ".bB",
        "bbB",
        "bbB",
    ], (1, 0)),
    "sword": ([
        "....g............",
        "GbbbgwwwwwwwwwwwM",
        "GbbbgMMMMMMMMMMM.",
        "....g............",
    ], (2, 1)),
    "shield": ([
        "..gggg..",
        ".guuuuG.",
        "guuuuuuG",
        "guuuuuuG",
        "guugguuG",
        "guugwgUG",
        "guuggUUG",
        "guuuuuUG",
        "gUuuuUUG",
        ".GUUUUG.",
        "..GGGG..",
    ], (3, 5)),
}
FAR = str.maketrans({"p": "P", "P": "q", "b": "B", "B": "c"})


def rot(dx, dy, a):
    r = math.radians(a)
    return dx * math.cos(r) - dy * math.sin(r), dx * math.sin(r) + dy * math.cos(r)


def add(p, d):
    return (p[0] + d[0], p[1] + d[1])


def ri(p):
    return (round(p[0]), round(p[1]))


def leg(hip, thigh_a, knee_bend):
    knee = add(hip, rot(0, 5, thigh_a))
    shin_a = thigh_a + knee_bend
    foot = add(knee, rot(0, 6, shin_a))
    return knee, shin_a, foot


def pose(p, ground=44):
    """Joint angles in degrees, clockwise on screen; for a hanging limb, negative swings it forward."""
    root_x = p.get("x", 24)
    lean = p.get("lean", 0)
    legs = {}
    for side in ("near", "far"):
        hip_off = (0, 0) if side == "near" else (1, 0)
        legs[side] = (hip_off,) + leg((0, 0), p[f"{side}_hip"], p[f"{side}_knee"])
    lowest = max(max(l[3][1] for l in legs.values()), max(l[1][1] for l in legs.values()))
    legs_root = (root_x, ground - lowest + p.get("lift", 0))
    root = (root_x, legs_root[1] + p.get("upper_dy", 0))
    ops = [{"op": "clear", "all_layers": True}]
    for side, (hip_off, knee, shin_a, foot) in legs.items():
        hip = add(legs_root, hip_off)
        part_suffix = "" if side == "near" else "_far"
        layer = "leg_near" if side == "near" else "leg_far"
        ops.append({"op": "stamp", "part": "thigh" + part_suffix, "x": round(hip[0]), "y": round(hip[1]),
                    "angle": p[f"{side}_hip"], "layer": layer})
        k = ri(add(hip, knee))
        ops.append({"op": "stamp", "part": "shin" + part_suffix, "x": k[0], "y": k[1],
                    "angle": shin_a, "layer": layer})
    ops.append({"op": "stamp", "part": "torso", "x": root[0], "y": root[1], "angle": lean, "layer": "body"})
    neck = ri(add(root, rot(0, -8, lean)))
    ops.append({"op": "stamp", "part": "head", "x": neck[0] + p.get("head_dx", 0), "y": neck[1] + p.get("head_dy", 0),
                "angle": lean + p.get("head", 0), "layer": "body"})
    shoulder = add(root, rot(1, -7, lean))
    sh = ri(shoulder)
    elbow = add(shoulder, rot(0, 4, p["shoulder"]))
    fa = p["shoulder"] + p["elbow"]
    el = ri(elbow)
    hand = ri(add(elbow, rot(0, 2, fa)))
    ops.append({"op": "stamp", "part": "sword", "x": hand[0], "y": hand[1], "angle": p.get("sword", fa + p.get("sword_rel", 90)), "layer": "arm",
                "flip_v": p.get("sword_flip", False)})
    ops.append({"op": "stamp", "part": "upper_arm", "x": sh[0], "y": sh[1], "angle": p["shoulder"], "layer": "arm"})
    ops.append({"op": "stamp", "part": "forearm", "x": el[0], "y": el[1], "angle": fa, "layer": "arm"})
    sp = ri(add(root, rot(*p.get("shield_at", (6, -3)), lean)))
    ops.append({"op": "stamp", "part": "shield", "x": sp[0], "y": sp[1], "angle": p.get("shield_a", 0),
                "layer": "shield"})
    if "smear" in p:
        ops += smear(shoulder, *p["smear"])
    for layer in ("shield", "leg_near", "arm"):
        ops.append({"op": "outline", "color": "k", "sources": [layer], "layer": layer})
    ops.append({"op": "outline", "color": "k", "sources": LAYERS[:-1], "layer": "outline"})
    return ops


def build(anims):
    s = Sprite("guerreiro", 64, 48, PALETTE, LAYERS)
    for name, (rows, pivot) in PARTS.items():
        s.define_part(name, rows, pivot)
        if name in ("thigh", "shin"):
            s.define_part(name + "_far", [r.translate(FAR) for r in rows], pivot)
    ws.create(s, overwrite=True)
    for anim, (fps, loop, poses) in anims.items():
        def run(sp, anim=anim, fps=fps, loop=loop, poses=poses):
            sp.add_animation(anim, fps, loop, len(poses))
            for i, ps in enumerate(poses):
                for op in pose(ps) + ps.get("extra", []):
                    sp.apply(op, anim, i, op.get("layer", "body"))
                if "ms" in ps:
                    sp.set_frame_duration(anim, i, ps["ms"])
        ws.edit("guerreiro", run)
    return ws.get("guerreiro")


def smear(center, a0, a1, r_out, width):
    """Slash trail: an arc around the shoulder, bright on the outer edge, from angle a0 to a1."""
    pts = {}
    steps = int(abs(a1 - a0) * r_out / 20) + 2
    for n in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * n / steps)
        for d in range(width):
            r = r_out - d
            x, y = round(center[0] + r * math.cos(a)), round(center[1] + r * math.sin(a))
            pts.setdefault((x, y), "w" if d < width / 2 else "m")
    ops = []
    for color in ("m", "w"):
        pts_c = [list(k) for k, v in pts.items() if v == color]
        if pts_c:
            ops.append({"op": "pixels", "points": pts_c, "color": color, "layer": "fx"})
    return ops


IDLE = dict(near_hip=-18, near_knee=8, far_hip=16, far_knee=2, shoulder=-5, elbow=-45, sword=40,
            shield_at=(7, -2))


def cycle(n, amp, knee, lean, arm_amp, elbow, lift=0, shield_at=(7, -2), sword_rel=90):
    frames = []
    for i in range(n):
        t = 2 * math.pi * i / n
        c, s = math.cos(t), math.sin(t)
        frames.append(dict(
            near_hip=-amp * c, far_hip=amp * c,
            near_knee=6 + knee * max(0.0, -s), far_knee=6 + knee * max(0.0, s),
            lean=lean, shoulder=-5 + arm_amp * c, elbow=elbow,
            lift=lift if i % (n // 2) == 1 else 0, shield_at=shield_at, sword_rel=sword_rel))
    return frames


ANIMS = {
    "idle": (6, True, [
        dict(IDLE, ms=300),
        dict(IDLE, upper_dy=1, head_dy=-1, ms=150),
        dict(IDLE, upper_dy=1, sword=42, ms=300),
        dict(IDLE, head_dy=1, ms=150),
    ]),
    "walk": (10, True, cycle(6, amp=24, knee=34, lean=2, arm_amp=8, elbow=-45)),
    "run": (14, True, cycle(6, amp=36, knee=70, lean=10, arm_amp=30, elbow=-80, lift=-2, shield_at=(8, -3), sword_rel=30)),
    "attack": (12, False, [
        dict(near_hip=-24, near_knee=22, far_hip=22, far_knee=8, lean=-6, shoulder=150, elbow=-30,
             sword=-150, shield_at=(6, -2), ms=200),
        dict(near_hip=-26, near_knee=22, far_hip=24, far_knee=8, lean=0, shoulder=185, elbow=-15,
             sword=-75, shield_at=(6, -2), ms=60),
        dict(x=26, near_hip=-34, near_knee=26, far_hip=28, far_knee=4, lean=12, shoulder=-95, elbow=-5,
             sword=5, shield_at=(4, -2), ms=100, smear=(-110, -14, 17, 3)),
        dict(x=26, near_hip=-34, near_knee=26, far_hip=28, far_knee=4, lean=10, shoulder=-55, elbow=-10,
             sword=55, shield_at=(4, -2), ms=100, smear=(-40, 30, 15, 2)),
        dict(x=25, near_hip=-22, near_knee=12, far_hip=20, far_knee=4, lean=4, shoulder=-15, elbow=-40,
             sword=45, shield_at=(6, -2), ms=160),
    ]),
}

if __name__ == "__main__":
    s = build(ANIMS)
    OUT.mkdir(parents=True, exist_ok=True)
    for a in ANIMS:
        (OUT / f"prev_{a}.png").write_bytes(s.preview_png(a))
    print(s.export(PROJ / "export" / "guerreiro"))



