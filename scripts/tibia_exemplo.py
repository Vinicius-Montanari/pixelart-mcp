"""Criatura de exemplo no formato Tibia/OTClient: 'faisca', 32x32, andando nas 4 direções.

Gera walk_n, walk_e e walk_s (walk_w sai espelhado) com 3 frames: 0 parado, 1 e 2 passos.
Depois exporta a spritesheet do ObjectBuilder em export/faisca/.
"""
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJ))
from pixelart.engine import Sprite, Workspace  # noqa: E402

ws = Workspace(PROJ)

PALETTE = {
    "k": "#1d1a2b",
    "t": "#4fc6b8", "T": "#2f8f8f", "h": "#8ee8d6",
    "c": "#f4ead2", "C": "#d6c6a2",
    "v": "#8a6ad1", "V": "#5d449a",
    "y": "#ffe45c", "Y": "#f5a623", "w": "#ffffff",
    "p": "#f28fb0",
}

s = Sprite("faisca", 32, 32, PALETTE, ["outline", "body", "face", "fx"])
STEPS = [(0, 0), (1, -1), (1, 1)]  # (quique do corpo, passo: -1 pé esquerdo à frente, 1 direito)


def put(anim, i, layer, ops):
    for op in ops:
        s.apply(op, anim, i, layer)


def antenna(anim, i, dy, ax):
    put(anim, i, "body", [
        {"op": "line", "x0": ax, "y0": 13 + dy, "x1": ax, "y1": 9 + dy, "color": "T"},
        {"op": "pixels", "points": [[ax + 1, 8 + dy], [ax + 2, 7 + dy], [ax + 2, 6 + dy]], "color": "T"},
    ])
    put(anim, i, "fx", [
        {"op": "ellipse", "x": ax + 1, "y": 2 + dy, "w": 4, "h": 4, "color": "y"},
        {"op": "pixels", "points": [[ax + 2, 3 + dy]], "color": "w"},
    ])


def feet(anim, i, step, left_x, right_x):
    ly = 27 - (1 if step < 0 else 0)
    ry = 27 - (1 if step > 0 else 0)
    put(anim, i, "body", [
        {"op": "ellipse", "x": left_x, "y": ly, "w": 6, "h": 3, "color": "v"},
        {"op": "ellipse", "x": right_x, "y": ry, "w": 6, "h": 3, "color": "V"},
    ])


def front(anim, i, dy, step, face: bool):
    feet(anim, i, step, 9, 17)
    put(anim, i, "body", [
        {"op": "ellipse", "x": 7, "y": 9 + dy, "w": 6, "h": 7, "color": "t"},
        {"op": "ellipse", "x": 19, "y": 9 + dy, "w": 6, "h": 7, "color": "T"},
        {"op": "ellipse", "x": 7, "y": 12 + dy, "w": 18, "h": 16 - dy, "color": "T"},
        {"op": "ellipse", "x": 7, "y": 12 + dy, "w": 16, "h": 15 - dy, "color": "t"},
    ])
    if face:
        ey = 16 + dy
        put(anim, i, "body", [
            {"op": "ellipse", "x": 9, "y": 11 + dy, "w": 2, "h": 3, "color": "v"},
            {"op": "ellipse", "x": 21, "y": 11 + dy, "w": 2, "h": 3, "color": "V"},
            {"op": "pixels", "points": [[10, 14 + dy], [11, 14 + dy], [9, 15 + dy], [12, 13 + dy]], "color": "h"},
            {"op": "ellipse", "x": 11, "y": 19 + dy, "w": 10, "h": 8 - dy, "color": "C"},
            {"op": "ellipse", "x": 11, "y": 19 + dy, "w": 9, "h": 7 - dy, "color": "c"},
            {"op": "rect", "x": 9, "y": 21 + dy + (1 if step < 0 else 0), "w": 2, "h": 2, "color": "v"},
            {"op": "rect", "x": 21, "y": 21 + dy + (1 if step > 0 else 0), "w": 2, "h": 2, "color": "V"},
        ])
        put(anim, i, "face", [
            {"op": "rect", "x": 12, "y": ey, "w": 2, "h": 3, "color": "k"},
            {"op": "rect", "x": 18, "y": ey, "w": 2, "h": 3, "color": "k"},
            {"op": "pixels", "points": [[12, ey], [18, ey]], "color": "w"},
            {"op": "pixels", "points": [[15, ey + 4], [16, ey + 4]], "color": "p"},
            {"op": "pixels", "points": [[14, ey + 3], [17, ey + 3]], "color": "k"},
        ])
    else:  # de costas: rabinho em espiral no lugar da barriga
        put(anim, i, "body", [
            {"op": "pixels", "points": [[19, 14 + dy], [20, 15 + dy], [11, 14 + dy]], "color": "h"},
            {"op": "ellipse", "x": 13, "y": 21 + dy, "w": 6, "h": 5, "color": "T"},
            {"op": "pixels", "points": [[15, 23 + dy], [16, 23 + dy]], "color": "t"},
        ])
    antenna(anim, i, dy, 16)


def side(anim, i, dy, step):
    """Vista de perfil olhando para a direita (leste)."""
    feet(anim, i, step, 9 - 2 * step, 15 + 2 * step)
    put(anim, i, "body", [
        {"op": "ellipse", "x": 10, "y": 9 + dy, "w": 6, "h": 7, "color": "T"},
        {"op": "ellipse", "x": 4, "y": 19 + dy, "w": 5, "h": 5, "color": "T"},
        {"op": "ellipse", "x": 7, "y": 12 + dy, "w": 18, "h": 16 - dy, "color": "T"},
        {"op": "ellipse", "x": 7, "y": 12 + dy, "w": 17, "h": 15 - dy, "color": "t"},
        {"op": "ellipse", "x": 12, "y": 11 + dy, "w": 2, "h": 3, "color": "v"},
        {"op": "pixels", "points": [[10, 14 + dy], [11, 14 + dy], [9, 15 + dy]], "color": "h"},
        {"op": "ellipse", "x": 15, "y": 19 + dy, "w": 8, "h": 8 - dy, "color": "c"},
        {"op": "rect", "x": 19, "y": 21 + dy, "w": 3, "h": 2, "color": "v"},
    ])
    ey = 16 + dy
    put(anim, i, "face", [
        {"op": "rect", "x": 20, "y": ey, "w": 2, "h": 3, "color": "k"},
        {"op": "pixels", "points": [[20, ey]], "color": "w"},
        {"op": "pixels", "points": [[23, ey + 4]], "color": "p"},
        {"op": "pixels", "points": [[22, ey + 3]], "color": "k"},
    ])
    antenna(anim, i, dy, 15)


for d, draw in (("s", lambda a, i, dy, st: front(a, i, dy, st, True)),
                ("n", lambda a, i, dy, st: front(a, i, dy, st, False)),
                ("e", side)):
    anim = f"walk_{d}"
    s.add_animation(anim, fps=6, frames=len(STEPS))
    for i, (dy, step) in enumerate(STEPS):
        draw(anim, i, dy, step)
        put(anim, i, "outline", [{"op": "outline", "color": "k", "sources": ["body", "face", "fx"]}])
s.mirror_animation("walk_e", "walk_w")

ws.create(s, overwrite=True)
out = PROJ / "export" / "faisca"
print(s.export_tibia(out, "walk", gif_scale=6))
for d in "nesw":
    (out / f"preview_{d}.png").write_bytes(s.preview_png(f"walk_{d}", scale=8))
