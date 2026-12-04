"""Pixel art engine.

A sprite is a fixed-size canvas with a palette of single-character keys, an
ordered list of layers (bottom to top) and named animations. Every frame keeps
one grid per layer; a grid cell holds a palette key or "." for transparent.
Storing keys instead of RGB values keeps the art on-palette and makes palette
swaps global.
"""

from __future__ import annotations

import copy
import inspect
import io
import json
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw

TRANSPARENT = "."
ERASE = "-"
SKIP = {".", " "}
RESERVED = {".", " ", "-"}
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
HISTORY_LIMIT = 50
TIBIA_TILE = 32
TIBIA_DIRS = ("n", "e", "s", "w")  # Tibia/OTClient direction order: north, east, south, west

Grid = list[list[str]]


try:  # under the MCP server, report bad input as a tool error rather than a crash
    from mcp.server.mcpserver.exceptions import ToolError as _ErrorBase
except ImportError:
    _ErrorBase = ValueError


class PixelError(_ErrorBase):
    pass


def blank(w: int, h: int) -> Grid:
    return [[TRANSPARENT] * w for _ in range(h)]


def parse_color(value: str) -> tuple[int, int, int, int]:
    s = value.strip().lstrip("#")
    if len(s) in (3, 4):
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        s += "ff"
    if not re.fullmatch(r"[0-9a-fA-F]{8}", s):
        raise PixelError(f"invalid color {value!r}: use #rgb, #rrggbb or #rrggbbaa")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4, 6))


def check_name(kind: str, name: str) -> str:
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise PixelError(f"invalid {kind} name {name!r}: use 1-64 letters, digits, _ or -")
    return name


def grid_from_rows(rows: list[str]) -> Grid:
    width = max((len(r) for r in rows), default=0)
    return [list(r.replace(" ", TRANSPARENT).ljust(width, TRANSPARENT)) for r in rows]


def _scale2x(g: Grid) -> Grid:
    h, w = len(g), len(g[0])
    out = blank(w * 2, h * 2)
    for y in range(h):
        row = g[y]
        for x in range(w):
            p = row[x]
            a = g[y - 1][x] if y > 0 else p
            b = row[x + 1] if x < w - 1 else p
            c = row[x - 1] if x > 0 else p
            d = g[y + 1][x] if y < h - 1 else p
            out[2 * y][2 * x] = a if (c == a and c != d and a != b) else p
            out[2 * y][2 * x + 1] = b if (a == b and a != c and b != d) else p
            out[2 * y + 1][2 * x] = c if (d == c and d != b and c != a) else p
            out[2 * y + 1][2 * x + 1] = d if (b == d and b != a and d != c) else p
    return out


def transform(grid: Grid, pivot: tuple[int, int], angle: float = 0.0,
              flip_h: bool = False, flip_v: bool = False) -> list[tuple[int, int, str]]:
    """Return (dx, dy, key) offsets from the pivot pixel for a flipped, then rotated grid.

    The angle is in degrees, clockwise on screen. Angles that are not multiples
    of 90 sample an 8x Scale2x upscale (RotSprite style), which keeps rotated
    lines clean instead of jagged.
    """
    h = len(grid)
    w = len(grid[0]) if h else 0
    px, py = pivot
    if flip_h:
        grid = [list(reversed(r)) for r in grid]
        px = w - 1 - px
    if flip_v:
        grid = list(reversed(grid))
        py = h - 1 - py
    angle = angle % 360
    if angle == 0:
        return [(x - px, y - py, c) for y, r in enumerate(grid) for x, c in enumerate(r) if c != TRANSPARENT]
    exact = angle % 90 == 0
    src, k = grid, 1
    if not exact:
        k = 8
        for _ in range(3):
            src = _scale2x(src)
    rad = math.radians(angle)
    cs, sn = math.cos(rad), math.sin(rad)
    if exact:
        cs, sn = round(cs), round(sn)
    cx, cy = px + 0.5, py + 0.5
    reach = math.ceil(math.hypot(max(px + 1, w - px), max(py + 1, h - py))) + 1
    out = []
    for oy in range(-reach, reach + 1):
        for ox in range(-reach, reach + 1):
            ix = math.floor((cx + ox * cs + oy * sn) * k)
            iy = math.floor((cy - ox * sn + oy * cs) * k)
            if 0 <= ix < w * k and 0 <= iy < h * k:
                c = src[iy][ix]
                if c != TRANSPARENT:
                    out.append((ox, oy, c))
    return out


class Sprite:
    def __init__(self, name: str, width: int, height: int, palette: dict[str, str],
                 layers: list[str] | None = None):
        check_name("sprite", name)
        if not (1 <= width <= 512 and 1 <= height <= 512):
            raise PixelError("width and height must be between 1 and 512")
        self.name = name
        self.width = width
        self.height = height
        self.palette: dict[str, str] = {}
        self.set_colors(palette)
        self.layers: list[str] = []
        for layer in layers or ["main"]:
            check_name("layer", layer)
            if layer in self.layers:
                raise PixelError(f"duplicate layer {layer!r}")
            self.layers.append(layer)
        self.animations: dict[str, dict] = {}
        self.parts: dict[str, dict] = {}

    # ---------- serialization ----------

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "palette": self.palette,
            "layers": self.layers,
            "parts": {n: {"rows": ["".join(r) for r in p["grid"]], "pivot": list(p["pivot"])}
                      for n, p in self.parts.items()},
            "animations": {
                a: {"fps": d["fps"], "loop": d["loop"], "frames": [
                    {"duration": f.get("duration"),
                     "layers": {l: ["".join(r) for r in g] for l, g in f["layers"].items()}}
                    for f in d["frames"]]}
                for a, d in self.animations.items()},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Sprite":
        s = cls(data["name"], data["width"], data["height"], data["palette"], data["layers"])
        s.parts = {n: {"grid": grid_from_rows(p["rows"]), "pivot": tuple(p["pivot"])}
                   for n, p in data.get("parts", {}).items()}
        for a, d in data.get("animations", {}).items():
            s.animations[a] = {"fps": d["fps"], "loop": d["loop"], "frames": [
                {"duration": f.get("duration"),
                 "layers": {l: [list(r) for r in g] for l, g in f["layers"].items()}}
                for f in d["frames"]]}
        return s

    # ---------- lookup ----------

    def _anim(self, anim: str) -> dict:
        if anim not in self.animations:
            raise PixelError(f"no animation {anim!r}; have {list(self.animations)}")
        return self.animations[anim]

    def _index(self, anim: str, index: int) -> int:
        n = len(self._anim(anim)["frames"])
        i = index + n if index < 0 else index
        if not 0 <= i < n:
            raise PixelError(f"animation {anim!r} has {n} frames (0..{n - 1}); got {index}")
        return i

    def frame(self, anim: str, index: int) -> dict:
        return self._anim(anim)["frames"][self._index(anim, index)]

    def grid(self, anim: str, index: int, layer: str) -> Grid:
        if layer not in self.layers:
            raise PixelError(f"no layer {layer!r}; have {self.layers}")
        return self.frame(anim, index)["layers"][layer]

    def _key(self, color: str) -> str:
        if color in (TRANSPARENT, ERASE, ""):
            return TRANSPARENT
        if color not in self.palette:
            raise PixelError(f"color {color!r} is not a palette key; have {list(self.palette)}")
        return color

    def _blank_frame(self) -> dict:
        return {"duration": None, "layers": {l: blank(self.width, self.height) for l in self.layers}}

    # ---------- structure ----------

    def set_colors(self, colors: dict[str, str]) -> None:
        for key, value in colors.items():
            if len(key) != 1 or key in RESERVED:
                raise PixelError(f"palette key {key!r} must be one character other than '.', '-' or space")
            parse_color(value)
            self.palette[key] = value

    def add_layer(self, layer: str, below: str | None = None) -> None:
        check_name("layer", layer)
        if layer in self.layers:
            raise PixelError(f"layer {layer!r} already exists")
        if below is not None and below not in self.layers:
            raise PixelError(f"no layer {below!r}")
        pos = self.layers.index(below) if below else len(self.layers)
        self.layers.insert(pos, layer)
        for d in self.animations.values():
            for f in d["frames"]:
                f["layers"][layer] = blank(self.width, self.height)

    def remove_layer(self, layer: str) -> None:
        if layer not in self.layers:
            raise PixelError(f"no layer {layer!r}")
        if len(self.layers) == 1:
            raise PixelError("a sprite needs at least one layer")
        self.layers.remove(layer)
        for d in self.animations.values():
            for f in d["frames"]:
                f["layers"].pop(layer, None)

    def add_animation(self, anim: str, fps: float = 8, loop: bool = True, frames: int = 1,
                      copy_from: tuple[str, int] | None = None) -> None:
        check_name("animation", anim)
        if anim in self.animations:
            raise PixelError(f"animation {anim!r} already exists")
        if frames < 1:
            raise PixelError("frames must be at least 1")
        base = copy.deepcopy(self.frame(*copy_from)) if copy_from else self._blank_frame()
        base["duration"] = None
        self.animations[anim] = {"fps": fps, "loop": loop,
                                 "frames": [copy.deepcopy(base) for _ in range(frames)]}

    def remove_animation(self, anim: str) -> None:
        self._anim(anim)
        del self.animations[anim]

    def set_animation(self, anim: str, fps: float | None = None, loop: bool | None = None) -> None:
        d = self._anim(anim)
        if fps is not None:
            if fps <= 0:
                raise PixelError("fps must be positive")
            d["fps"] = fps
        if loop is not None:
            d["loop"] = loop

    def add_frame(self, anim: str, copy_from: int | None = None, src_anim: str | None = None,
                  at: int | None = None) -> int:
        frames = self._anim(anim)["frames"]
        if copy_from is not None:
            f = copy.deepcopy(self.frame(src_anim or anim, copy_from))
        else:
            f = self._blank_frame()
        pos = len(frames) if at is None else max(0, min(len(frames), at))
        frames.insert(pos, f)
        return pos

    def remove_frame(self, anim: str, index: int) -> None:
        frames = self._anim(anim)["frames"]
        if len(frames) == 1:
            raise PixelError("an animation needs at least one frame; remove the animation instead")
        del frames[self._index(anim, index)]

    def move_frame(self, anim: str, index: int, to: int) -> None:
        frames = self._anim(anim)["frames"]
        f = frames.pop(self._index(anim, index))
        frames.insert(max(0, min(len(frames), to)), f)

    def set_frame_duration(self, anim: str, index: int, ms: int | None) -> None:
        self.frame(anim, index)["duration"] = ms

    def define_part(self, part: str, rows: list[str], pivot: tuple[int, int]) -> None:
        check_name("part", part)
        g = grid_from_rows(rows)
        for row in g:
            for c in row:
                if c != TRANSPARENT:
                    self._key(c)
        self.parts[part] = {"grid": g, "pivot": tuple(pivot)}

    def part_from_region(self, part: str, anim: str, index: int, layer: str,
                         region: tuple[int, int, int, int], pivot: tuple[int, int],
                         cut: bool = False) -> None:
        check_name("part", part)
        g = self.grid(anim, index, layer)
        x, y, w, h = region
        out = blank(w, h)
        for yy in range(h):
            for xx in range(w):
                sx, sy = x + xx, y + yy
                if 0 <= sx < self.width and 0 <= sy < self.height:
                    out[yy][xx] = g[sy][sx]
                    if cut:
                        g[sy][sx] = TRANSPARENT
        self.parts[part] = {"grid": out, "pivot": (pivot[0] - x, pivot[1] - y)}

    # ---------- drawing ----------

    def _put(self, g: Grid, x: int, y: int, key: str) -> None:
        x, y = round(x), round(y)
        if 0 <= x < self.width and 0 <= y < self.height:
            g[y][x] = key

    def apply(self, op: dict, anim: str, index: int, layer: str) -> None:
        """Apply one drawing op (see DRAW_OPS_DOC) to the given frame and layer."""
        name = op.get("op")
        handler = getattr(self, f"_op_{name}", None) if isinstance(name, str) else None
        if handler is None:
            raise PixelError(f"unknown op {name!r}; ops: {', '.join(OP_NAMES)}")
        args = {k: v for k, v in op.items() if k not in ("op", "anim", "frame", "layer")}
        try:
            inspect.signature(handler).bind(anim, index, layer, **args)
        except TypeError as exc:
            raise PixelError(f"bad arguments for op {name!r}: {exc}") from None
        handler(anim, index, layer, **args)

    def _op_rows(self, anim, index, layer, x: int, y: int, rows: list[str]):
        g = self.grid(anim, index, layer)
        for dy, row in enumerate(rows):
            for dx, c in enumerate(row):
                if c in SKIP:
                    continue
                self._put(g, x + dx, y + dy, TRANSPARENT if c == ERASE else self._key(c))

    def _op_pixels(self, anim, index, layer, points: list[list[int]], color: str):
        g = self.grid(anim, index, layer)
        key = self._key(color)
        for x, y in points:
            self._put(g, x, y, key)

    def _op_line(self, anim, index, layer, x0: int, y0: int, x1: int, y1: int, color: str):
        g = self.grid(anim, index, layer)
        key = self._key(color)
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self._put(g, x0, y0, key)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def _op_rect(self, anim, index, layer, x: int, y: int, w: int, h: int, color: str, fill: bool = True):
        g = self.grid(anim, index, layer)
        key = self._key(color)
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                if fill or yy in (y, y + h - 1) or xx in (x, x + w - 1):
                    self._put(g, xx, yy, key)

    def _op_ellipse(self, anim, index, layer, x: int, y: int, w: int, h: int, color: str, fill: bool = True):
        g = self.grid(anim, index, layer)
        key = self._key(color)
        cx, cy, rx, ry = x + w / 2, y + h / 2, w / 2, h / 2
        inside = {(xx, yy) for yy in range(y, y + h) for xx in range(x, x + w)
                  if ((xx + 0.5 - cx) / rx) ** 2 + ((yy + 0.5 - cy) / ry) ** 2 <= 1.0}
        for xx, yy in inside:
            if fill or any(n not in inside for n in ((xx + 1, yy), (xx - 1, yy), (xx, yy + 1), (xx, yy - 1))):
                self._put(g, xx, yy, key)

    def _op_fill(self, anim, index, layer, x: int, y: int, color: str):
        g = self.grid(anim, index, layer)
        key = self._key(color)
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise PixelError(f"fill point ({x},{y}) is outside the canvas")
        target = g[y][x]
        if target == key:
            return
        stack = [(x, y)]
        while stack:
            cx, cy = stack.pop()
            if 0 <= cx < self.width and 0 <= cy < self.height and g[cy][cx] == target:
                g[cy][cx] = key
                stack += [(cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)]

    def _region(self, region) -> tuple[int, int, int, int]:
        if region is None:
            return 0, 0, self.width, self.height
        x, y, w, h = region
        return x, y, w, h

    def _layers_for(self, layer: str, all_layers: bool) -> list[str]:
        return list(self.layers) if all_layers else [layer]

    def _op_clear(self, anim, index, layer, region: list[int] | None = None, all_layers: bool = False):
        x, y, w, h = self._region(region)
        for l in self._layers_for(layer, all_layers):
            g = self.grid(anim, index, l)
            for yy in range(y, y + h):
                for xx in range(x, x + w):
                    self._put(g, xx, yy, TRANSPARENT)

    def _op_shift(self, anim, index, layer, dx: int = 0, dy: int = 0, region: list[int] | None = None,
                  all_layers: bool = False):
        x, y, w, h = self._region(region)
        for l in self._layers_for(layer, all_layers):
            g = self.grid(anim, index, l)
            moved = []
            for yy in range(max(0, y), min(self.height, y + h)):
                for xx in range(max(0, x), min(self.width, x + w)):
                    if g[yy][xx] != TRANSPARENT:
                        moved.append((xx, yy, g[yy][xx]))
                        g[yy][xx] = TRANSPARENT
            for xx, yy, c in moved:
                self._put(g, xx + dx, yy + dy, c)

    def _op_flip(self, anim, index, layer, horizontal: bool = True, region: list[int] | None = None,
                 all_layers: bool = False):
        x, y, w, h = self._region(region)
        for l in self._layers_for(layer, all_layers):
            g = self.grid(anim, index, l)
            cells = {}
            for yy in range(max(0, y), min(self.height, y + h)):
                for xx in range(max(0, x), min(self.width, x + w)):
                    cells[(xx, yy)] = g[yy][xx]
                    g[yy][xx] = TRANSPARENT
            for (xx, yy), c in cells.items():
                if horizontal:
                    self._put(g, x + w - 1 - (xx - x), yy, c)
                else:
                    self._put(g, xx, y + h - 1 - (yy - y), c)

    def _op_replace(self, anim, index, layer, src: str, dst: str, region: list[int] | None = None,
                    all_layers: bool = False):
        a, b = self._key(src), self._key(dst)
        x, y, w, h = self._region(region)
        for l in self._layers_for(layer, all_layers):
            g = self.grid(anim, index, l)
            for yy in range(max(0, y), min(self.height, y + h)):
                for xx in range(max(0, x), min(self.width, x + w)):
                    if g[yy][xx] == a:
                        g[yy][xx] = b

    def _op_outline(self, anim, index, layer, color: str, sources: list[str] | None = None,
                    corners: bool = False):
        key = self._key(color)
        srcs = [self.grid(anim, index, l) for l in (sources or self.layers)]
        target = self.grid(anim, index, layer)
        mask = [[any(s[y][x] != TRANSPARENT for s in srcs) for x in range(self.width)]
                for y in range(self.height)]
        nbrs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        if corners:
            nbrs += [(1, 1), (1, -1), (-1, 1), (-1, -1)]
        hits = []
        for y in range(self.height):
            for x in range(self.width):
                if mask[y][x] or target[y][x] != TRANSPARENT:
                    continue
                if any(0 <= x + ox < self.width and 0 <= y + oy < self.height and mask[y + oy][x + ox]
                       for ox, oy in nbrs):
                    hits.append((x, y))
        for x, y in hits:
            target[y][x] = key

    def _op_copy(self, anim, index, layer, src: dict, region: list[int], to: list[int],
                 flip_h: bool = False, flip_v: bool = False):
        sg = self.grid(src.get("anim", anim), src.get("frame", index), src.get("layer", layer))
        x, y, w, h = region
        cells = [[sg[yy][xx] if 0 <= xx < self.width and 0 <= yy < self.height else TRANSPARENT
                  for xx in range(x, x + w)] for yy in range(y, y + h)]
        g = self.grid(anim, index, layer)
        for dx, dy, c in transform(cells, (0, 0), 0, flip_h, flip_v):
            self._put(g, to[0] + dx + (w - 1 if flip_h else 0), to[1] + dy + (h - 1 if flip_v else 0), c)

    def _op_stamp(self, anim, index, layer, part: str, x: int, y: int, angle: float = 0,
                  flip_h: bool = False, flip_v: bool = False):
        if part not in self.parts:
            raise PixelError(f"no part {part!r}; have {list(self.parts)}")
        p = self.parts[part]
        g = self.grid(anim, index, layer)
        for dx, dy, c in transform(p["grid"], p["pivot"], angle, flip_h, flip_v):
            self._put(g, x + dx, y + dy, c)

    # ---------- reading ----------

    def composite_keys(self, anim: str, index: int, layers: list[str] | None = None) -> Grid:
        out = blank(self.width, self.height)
        for l in self.layers:
            if layers and l not in layers:
                continue
            g = self.grid(anim, index, l)
            for y in range(self.height):
                for x in range(self.width):
                    if g[y][x] != TRANSPARENT:
                        out[y][x] = g[y][x]
        return out

    def pixels_text(self, anim: str, index: int, layer: str | None = None,
                    region: list[int] | None = None) -> str:
        g = self.grid(anim, index, layer) if layer else self.composite_keys(anim, index)
        x, y, w, h = self._region(region)
        xs = range(max(0, x), min(self.width, x + w))
        ys = range(max(0, y), min(self.height, y + h))
        tens = "".join(str(xx // 10 % 10) if xx % 10 == 0 else " " for xx in xs)
        units = "".join(str(xx % 10) for xx in xs)
        lines = [f"    {tens}", f"    {units}"]
        lines += [f"{yy:>3} " + "".join(g[yy][xx] for xx in xs) for yy in ys]
        return "\n".join(lines)

    def bbox(self, anim: str, index: int) -> tuple[int, int, int, int] | None:
        g = self.composite_keys(anim, index)
        pts = [(x, y) for y in range(self.height) for x in range(self.width) if g[y][x] != TRANSPARENT]
        if not pts:
            return None
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1

    def info(self) -> dict:
        return {
            "name": self.name,
            "size": [self.width, self.height],
            "palette": self.palette,
            "layers": self.layers,
            "parts": {n: {"size": [len(p["grid"][0]) if p["grid"] else 0, len(p["grid"])],
                          "pivot": list(p["pivot"])} for n, p in self.parts.items()},
            "animations": {a: {"fps": d["fps"], "loop": d["loop"], "frames": len(d["frames"]),
                               "durations_ms": [self.duration_ms(a, i) for i in range(len(d["frames"]))]}
                           for a, d in self.animations.items()},
        }

    def duration_ms(self, anim: str, index: int) -> int:
        f = self.frame(anim, index)
        return int(f["duration"] or round(1000 / self._anim(anim)["fps"]))

    # ---------- rendering ----------

    def render(self, anim: str, index: int, layers: list[str] | None = None) -> Image.Image:
        rgba = {k: parse_color(v) for k, v in self.palette.items()}
        clear = (0, 0, 0, 0)
        img = Image.new("RGBA", (self.width, self.height), clear)
        for l in self.layers:
            if layers and l not in layers:
                continue
            g = self.grid(anim, index, l)
            li = Image.new("RGBA", (self.width, self.height))
            li.putdata([rgba.get(c, clear) for row in g for c in row])
            img = Image.alpha_composite(img, li)
        return img

    def preview_png(self, anim: str, frames: list[int] | None = None, scale: int | None = None,
                    grid: bool = False, onion: bool = False, layers: list[str] | None = None,
                    background: str | None = None) -> bytes:
        count = len(self._anim(anim)["frames"])
        idx = [self._index(anim, i) for i in frames] if frames else list(range(count))
        scale = scale or max(2, min(12, 1800 // (self.width * len(idx))))
        fw, fh = self.width * scale, self.height * scale
        gap, label_h = 8, 16
        sheet = Image.new("RGBA", (len(idx) * fw + (len(idx) + 1) * gap, fh + label_h + gap * 2),
                          (40, 40, 48, 255))
        draw = ImageDraw.Draw(sheet)
        cell = max(4, scale * 2)
        for n, i in enumerate(idx):
            ox, oy = gap + n * (fw + gap), gap + label_h
            if background:
                bg = Image.new("RGBA", (fw, fh), parse_color(background))
            else:
                bg = Image.new("RGBA", (fw, fh), (236, 236, 236, 255))
                bd = ImageDraw.Draw(bg)
                for cy in range(0, fh, cell):
                    for cx in range(0, fw, cell):
                        if (cx // cell + cy // cell) % 2:
                            bd.rectangle([cx, cy, cx + cell - 1, cy + cell - 1], fill=(212, 212, 212, 255))
            if onion and (i > 0 or self._anim(anim)["loop"]) and count > 1:
                prev = self.render(anim, (i - 1) % count, layers)
                ghost = Image.new("RGBA", prev.size, (60, 120, 255, 0))
                alpha = prev.getchannel("A").point(lambda a: 90 if a else 0)
                ghost.putalpha(alpha)
                bg = Image.alpha_composite(bg, ghost.resize((fw, fh), Image.NEAREST))
            frame = self.render(anim, i, layers).resize((fw, fh), Image.NEAREST)
            bg = Image.alpha_composite(bg, frame)
            if grid and scale >= 4:
                gd = ImageDraw.Draw(bg)
                for p in range(self.width + 1):
                    gd.line([(p * scale, 0), (p * scale, fh)],
                            fill=(0, 0, 0, 110) if p % 8 == 0 else (0, 0, 0, 30))
                for p in range(self.height + 1):
                    gd.line([(0, p * scale), (fw, p * scale)],
                            fill=(0, 0, 0, 110) if p % 8 == 0 else (0, 0, 0, 30))
            sheet.paste(bg, (ox, oy))
            draw.text((ox, gap), f"{anim}[{i}] {self.duration_ms(anim, i)}ms", fill=(230, 230, 230, 255))
        buf = io.BytesIO()
        sheet.save(buf, "PNG")
        return buf.getvalue()

    # ---------- export ----------

    def export(self, out_dir: Path, gif_scale: int = 4, godot_res_dir: str | None = None) -> dict:
        if not self.animations:
            raise PixelError("nothing to export: the sprite has no animations")
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "frames").mkdir(exist_ok=True)
        anims = list(self.animations)
        cols = max(len(self.animations[a]["frames"]) for a in anims)
        sheet = Image.new("RGBA", (cols * self.width, len(anims) * self.height), (0, 0, 0, 0))
        meta = {"image": f"{self.name}_sheet.png", "frame_size": [self.width, self.height], "animations": {}}
        written = []
        for row, a in enumerate(anims):
            d = self.animations[a]
            frames, durations, rects = [], [], []
            for i in range(len(d["frames"])):
                img = self.render(a, i)
                p = out_dir / "frames" / f"{a}_{i:02d}.png"
                img.save(p)
                written.append(p)
                sheet.paste(img, (i * self.width, row * self.height))
                frames.append(img)
                durations.append(self.duration_ms(a, i))
                rects.append({"x": i * self.width, "y": row * self.height, "w": self.width,
                              "h": self.height, "duration_ms": durations[-1]})
            meta["animations"][a] = {"fps": d["fps"], "loop": d["loop"], "frames": rects}
            gif = out_dir / f"{a}.gif"
            _save_gif(frames, durations, gif, gif_scale)
            written.append(gif)
        sheet_path = out_dir / f"{self.name}_sheet.png"
        sheet.save(sheet_path)
        json_path = out_dir / f"{self.name}_sheet.json"
        json_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        res_dir = (godot_res_dir or f"res://sprites/{self.name}").rstrip("/")
        tres_path = out_dir / f"{self.name}_frames.tres"
        tres_path.write_text(self.godot_tres(f"{res_dir}/{self.name}_sheet.png", meta), encoding="utf-8")
        written += [sheet_path, json_path, tres_path]
        return {"out_dir": str(out_dir), "files": [str(p) for p in written]}

    # ---------- Tibia / OTClient ----------

    def mirror_animation(self, src: str, dst: str, overwrite: bool = False) -> None:
        """Copy animation src to dst flipped horizontally (e.g. walk_e -> walk_w)."""
        check_name("animation", dst)
        if dst in self.animations and not overwrite:
            raise PixelError(f"animation {dst!r} already exists; pass overwrite=true to replace it")
        d = copy.deepcopy(self._anim(src))
        for f in d["frames"]:
            for layer, g in f["layers"].items():
                f["layers"][layer] = [row[::-1] for row in g]
        self.animations[dst] = d

    def tibia_frames(self, anim: str) -> dict[str, list[Image.Image]]:
        """Render the four directions of a Tibia outfit, mirroring east/west when one is missing."""
        if self.width % TIBIA_TILE or self.height % TIBIA_TILE:
            raise PixelError(f"Tibia sprites need a size in multiples of {TIBIA_TILE} px "
                             f"(32x32, 64x64...); this one is {self.width}x{self.height}")
        have = {d: f"{anim}_{d}" in self.animations for d in TIBIA_DIRS}
        missing = [d for d in ("n", "s") if not have[d]]
        if missing or not (have["e"] or have["w"]):
            need = [f"{anim}_{d}" for d in missing] + ([] if have["e"] or have["w"] else [f"{anim}_e"])
            raise PixelError(f"missing animations {need}; a Tibia outfit needs {anim}_n, {anim}_s and "
                             f"{anim}_e or {anim}_w (the other side is mirrored)")
        out: dict[str, list[Image.Image]] = {}
        for d in TIBIA_DIRS:
            if have[d]:
                a = f"{anim}_{d}"
                out[d] = [self.render(a, i) for i in range(len(self._anim(a)["frames"]))]
        for d, other in (("e", "w"), ("w", "e")):
            if d not in out:
                out[d] = [im.transpose(Image.FLIP_LEFT_RIGHT) for im in out[other]]
        counts = {d: len(v) for d, v in out.items()}
        if len(set(counts.values())) != 1:
            raise PixelError(f"every direction needs the same number of frames; got {counts}")
        return out

    def export_tibia(self, out_dir: Path, anim: str = "walk", magenta: bool = False,
                     gif_scale: int = 4) -> dict:
        """Export an outfit sprite sheet in ObjectBuilder's layout.

        Columns are the directions north, east, south, west (patternX); rows are frames.
        Each cell is the whole creature (width x height px). With one layer and
        patternY = patternZ = 1 this matches ThingType.getSpriteSheetSize/getTextureIndex.
        """
        dirs = self.tibia_frames(anim)
        frames = len(dirs["n"])
        w, h = self.width, self.height
        bg = (255, 0, 255, 255) if magenta else (0, 0, 0, 0)
        sheet = Image.new("RGBA", (w * len(TIBIA_DIRS), h * frames), bg)
        for x, d in enumerate(TIBIA_DIRS):
            for f, im in enumerate(dirs[d]):
                cell = Image.new("RGBA", (w, h), bg)
                cell.alpha_composite(im)
                sheet.paste(cell, (x * w, f * h))
        out_dir.mkdir(parents=True, exist_ok=True)
        base = f"{self.name}_{anim}"
        sheet_path = out_dir / f"{base}_tibia.png"
        sheet.save(sheet_path)
        dims = {"width": w // TIBIA_TILE, "height": h // TIBIA_TILE, "exact_size": max(w, h),
                "layers": 1, "pattern_x": 4, "pattern_y": 1, "pattern_z": 1, "frames": frames}
        txt_path = out_dir / f"{base}_tibia.txt"
        txt_path.write_text("".join(f"{k}: {v}\n" for k, v in dims.items()), encoding="utf-8")
        json_path = out_dir / f"{base}_tibia.json"
        json_path.write_text(json.dumps({"image": sheet_path.name, "directions": list(TIBIA_DIRS),
                                         "frame_size": [w, h], **dims}, indent=2), encoding="utf-8")
        written = [sheet_path, txt_path, json_path]
        ms = [self.duration_ms(f"{anim}_s", i) for i in range(frames)]
        for d in TIBIA_DIRS:
            gif = out_dir / f"{base}_{d}.gif"
            _save_gif(dirs[d], ms, gif, gif_scale)
            written.append(gif)
        return {"out_dir": str(out_dir), "objectbuilder": dims, "files": [str(p) for p in written]}

    def godot_tres(self, sheet_res_path: str, meta: dict) -> str:
        subs, anims = [], []
        for a, d in meta["animations"].items():
            base_ms = 1000 / d["fps"]
            entries = []
            for i, r in enumerate(d["frames"]):
                sid = f"AtlasTexture_{a}_{i}"
                subs.append(f'[sub_resource type="AtlasTexture" id="{sid}"]\n'
                            f'atlas = ExtResource("1_sheet")\n'
                            f'region = Rect2({r["x"]}, {r["y"]}, {r["w"]}, {r["h"]})\n')
                own = self.frame(a, i)["duration"]
                entries.append('{\n"duration": %s,\n"texture": SubResource("%s")\n}'
                               % (_num(own / base_ms if own else 1.0), sid))
            anims.append('{\n"frames": [%s],\n"loop": %s,\n"name": &"%s",\n"speed": %s\n}'
                         % (", ".join(entries), "true" if d["loop"] else "false", a, _num(d["fps"])))
        head = (f'[gd_resource type="SpriteFrames" load_steps={len(subs) + 2} format=3]\n\n'
                f'[ext_resource type="Texture2D" path="{sheet_res_path}" id="1_sheet"]\n')
        return head + "\n" + "\n".join(subs) + "\n[resource]\nanimations = [" + ", ".join(anims) + "]\n"


def _num(v: float) -> str:
    return f"{float(v):.4f}".rstrip("0").rstrip(".") if v != int(v) else f"{float(v):.1f}"


def _save_gif(frames: list[Image.Image], durations: list[int], path: Path, scale: int) -> None:
    """Save RGBA frames as a looping GIF with index 0 reserved for transparency."""
    colors: dict[tuple[int, int, int], int] = {}
    for im in frames:
        for px in im.getdata():
            if px[3] >= 128 and px[:3] not in colors:
                colors[px[:3]] = len(colors) + 1
    if len(colors) > 255:
        raise PixelError("too many colors for a GIF (max 255)")
    flat = [255, 0, 255]
    for rgb in sorted(colors, key=colors.get):
        flat += list(rgb)
    flat += [0] * (768 - len(flat))
    out = []
    for im in frames:
        p = Image.new("P", im.size)
        p.putdata([colors[px[:3]] if px[3] >= 128 else 0 for px in im.getdata()])
        p.putpalette(flat)
        out.append(p.resize((im.width * scale, im.height * scale), Image.NEAREST))
    out[0].save(path, save_all=True, append_images=out[1:], duration=durations, loop=0,
                transparency=0, disposal=2, optimize=False)


OP_NAMES = sorted(n[4:] for n in dir(Sprite) if n.startswith("_op_"))


class Workspace:
    """Loads, caches and saves sprites under <root>/sprites, with per-sprite undo."""

    def __init__(self, root: Path):
        self.root = root
        self.sprite_dir = root / "sprites"
        self.export_dir = root / "export"
        self._cache: dict[str, Sprite] = {}
        self._history: dict[str, list[str]] = {}

    def path(self, name: str) -> Path:
        return self.sprite_dir / f"{check_name('sprite', name)}.json"

    def names(self) -> list[str]:
        return sorted(p.stem for p in self.sprite_dir.glob("*.json")) if self.sprite_dir.exists() else []

    def get(self, name: str) -> Sprite:
        if name not in self._cache:
            p = self.path(name)
            if not p.exists():
                raise PixelError(f"no sprite {name!r}; have {self.names()}")
            self._cache[name] = Sprite.from_dict(json.loads(p.read_text(encoding="utf-8")))
        return self._cache[name]

    def create(self, sprite: Sprite, overwrite: bool = False) -> None:
        if self.path(sprite.name).exists() and not overwrite:
            raise PixelError(f"sprite {sprite.name!r} already exists; pass overwrite=true to replace it")
        self._cache[sprite.name] = sprite
        self._history.pop(sprite.name, None)
        self.save(sprite)

    def save(self, sprite: Sprite) -> None:
        self.sprite_dir.mkdir(parents=True, exist_ok=True)
        self.path(sprite.name).write_text(json.dumps(sprite.to_dict(), indent=1), encoding="utf-8")

    def edit(self, name: str, fn):
        """Run fn(sprite) as one undoable step; on error the sprite is left untouched."""
        sprite = self.get(name)
        snapshot = json.dumps(sprite.to_dict())
        try:
            result = fn(sprite)
        except Exception:
            self._cache[name] = Sprite.from_dict(json.loads(snapshot))
            raise
        hist = self._history.setdefault(name, [])
        hist.append(snapshot)
        del hist[:-HISTORY_LIMIT]
        self.save(sprite)
        return result

    def undo(self, name: str, steps: int = 1) -> int:
        self.get(name)
        hist = self._history.get(name, [])
        if not hist:
            raise PixelError("nothing to undo in this session")
        steps = max(1, min(steps, len(hist)))
        snapshot = hist[-steps]
        del hist[-steps:]
        self._cache[name] = Sprite.from_dict(json.loads(snapshot))
        self.save(self._cache[name])
        return steps
