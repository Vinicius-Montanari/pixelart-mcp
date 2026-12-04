"""MCP server exposing the pixel art engine to Claude Code."""

from __future__ import annotations

import os
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp.server.mcpserver import Image, MCPServer

from pixelart.engine import PixelError, Sprite, Workspace

ROOT = Path(os.environ.get("PIXELART_ROOT") or Path(__file__).resolve().parents[1])
ws = Workspace(ROOT)

mcp = MCPServer(
    "pixelart",
    instructions=(
        "Desenha e anima pixel art por código. Fluxo: sprite_create com uma paleta pequena "
        "(chaves de 1 caractere), anim_add, depois draw com várias ops por chamada (a op 'rows' "
        "desenha uma grade de texto de uma vez). Olhe o resultado com preview (imagem) e confira "
        "coordenadas exatas com get_pixels. Para animar com consistência, desenhe uma pose base, "
        "copie frames com frame_add(copy_from=...) e mexa só o que muda (shift em regiões, "
        "parts carimbados com rotação). undo desfaz. export gera PNG, GIF, spritesheet+JSON "
        "e SpriteFrames .tres do Godot. Tudo é salvo em sprites/<nome>.json. "
        "Para criaturas de Tibia/OTClient: canvas 32x32 ou 64x64, animações walk_n, walk_e, "
        "walk_s (walk_w sai com anim_mirror), frame 0 parado e os demais andando; "
        "export_tibia gera a spritesheet do ObjectBuilder."
    ),
)


@mcp.tool()
def sprite_create(name: str, width: int, height: int, palette: dict[str, str],
                  layers: list[str] | None = None, overwrite: bool = False) -> str:
    """Create a sprite canvas.

    palette maps one-character keys to colors, e.g. {"k": "#1a1c2c", "s": "#f4b41b"}.
    Keys '.', '-' and space are reserved. Colors may be #rgb, #rrggbb or #rrggbbaa.
    layers is the bottom-to-top layer order (default ["main"]). Add animations with anim_add.
    """
    ws.create(Sprite(name, width, height, palette, layers), overwrite)
    return f"created {name} {width}x{height}, layers {layers or ['main']}; next: anim_add"


@mcp.tool()
def sprite_list() -> list[str]:
    """List saved sprites."""
    return ws.names()


@mcp.tool()
def sprite_info(name: str) -> dict:
    """Show a sprite's size, palette, layers, parts and animations (fps, loop, frame durations)."""
    return ws.get(name).info()


@mcp.tool()
def palette_set(name: str, colors: dict[str, str]) -> dict[str, str]:
    """Add palette keys or change their colors. Changing a color recolors every pixel using that key."""
    ws.edit(name, lambda s: s.set_colors(colors))
    return ws.get(name).palette


@mcp.tool()
def layer_add(name: str, layer: str, below: str | None = None) -> list[str]:
    """Add an empty layer to every frame, on top or just below an existing layer. Returns the layer order."""
    ws.edit(name, lambda s: s.add_layer(layer, below))
    return ws.get(name).layers


@mcp.tool()
def layer_remove(name: str, layer: str) -> list[str]:
    """Delete a layer from every frame. Returns the layer order."""
    ws.edit(name, lambda s: s.remove_layer(layer))
    return ws.get(name).layers


@mcp.tool()
def anim_add(name: str, anim: str, fps: float = 8, loop: bool = True, frames: int = 1,
             copy_from_anim: str | None = None, copy_from_frame: int = 0) -> dict:
    """Add an animation with `frames` frames.

    Frames start empty, or as copies of copy_from_anim[copy_from_frame] (handy to start a new
    animation from the idle pose).
    """
    src = (copy_from_anim, copy_from_frame) if copy_from_anim else None
    ws.edit(name, lambda s: s.add_animation(anim, fps, loop, frames, src))
    return ws.get(name).info()["animations"][anim]


@mcp.tool()
def anim_update(name: str, anim: str, fps: float | None = None, loop: bool | None = None,
                remove: bool = False) -> str:
    """Change an animation's fps or loop flag, or delete it with remove=true."""
    if remove:
        ws.edit(name, lambda s: s.remove_animation(anim))
        return f"removed {anim}"
    ws.edit(name, lambda s: s.set_animation(anim, fps, loop))
    return str(ws.get(name).info()["animations"][anim])


@mcp.tool()
def frame_add(name: str, anim: str, copy_from: int | None = None, src_anim: str | None = None,
              at: int | None = None) -> str:
    """Insert a frame (empty, or a copy of src_anim[copy_from], src_anim defaulting to anim).

    at is the insert position (default: end). Returns the new frame index.
    """
    i = ws.edit(name, lambda s: s.add_frame(anim, copy_from, src_anim, at))
    return f"{anim}[{i}] added; {anim} now has {len(ws.get(name).animations[anim]['frames'])} frames"


@mcp.tool()
def frame_update(name: str, anim: str, index: int, duration_ms: int | None = None,
                 move_to: int | None = None, remove: bool = False, reset_duration: bool = False) -> str:
    """Set a frame's own duration (reset_duration=true goes back to the animation fps), move it, or remove it."""
    def run(s: Sprite):
        if remove:
            s.remove_frame(anim, index)
            return
        if duration_ms is not None or reset_duration:
            s.set_frame_duration(anim, index, None if reset_duration else duration_ms)
        if move_to is not None:
            s.move_frame(anim, index, move_to)
    ws.edit(name, run)
    return str(ws.get(name).info()["animations"][anim])


@mcp.tool()
def draw(name: str, anim: str, frame: int, layer: str, ops: list[dict]) -> str:
    """Apply a list of drawing ops in order as one undoable step (all or nothing).

    Every op draws on (anim, frame, layer) unless it sets its own "anim", "frame" or "layer".
    Colors are palette keys; "." or "-" as a color erases. frame may be negative (-1 = last).
    Ops:
      {"op":"rows","x":0,"y":0,"rows":["..kk..",".kssk."]}  text grid; '.'/space skip, '-' erases
      {"op":"pixels","points":[[x,y],...],"color":"k"}
      {"op":"line","x0":0,"y0":0,"x1":5,"y1":3,"color":"k"}
      {"op":"rect","x":0,"y":0,"w":4,"h":3,"color":"k","fill":true}
      {"op":"ellipse","x":0,"y":0,"w":6,"h":4,"color":"k","fill":true}   bounding box
      {"op":"fill","x":3,"y":3,"color":"s"}                 4-connected flood fill on this layer
      {"op":"clear","region":[x,y,w,h]?,"all_layers":false}
      {"op":"shift","dx":1,"dy":0,"region":[x,y,w,h]?,"all_layers":false}  move pixels
      {"op":"flip","horizontal":true,"region":[x,y,w,h]?,"all_layers":false}
      {"op":"replace","src":"a","dst":"b","region":[x,y,w,h]?,"all_layers":false}
      {"op":"outline","color":"k","sources":["body"]?,"corners":false}  outline around the
          opaque pixels of sources (default: all layers), written to this layer
      {"op":"copy","src":{"anim":"idle","frame":0,"layer":"body"},"region":[x,y,w,h],
          "to":[x,y],"flip_h":false,"flip_v":false}
      {"op":"stamp","part":"sword","x":30,"y":20,"angle":45,"flip_h":false}  place a part
          so its pivot lands on (x,y); angle in degrees clockwise, RotSprite-style smoothing
    """
    def run(s: Sprite):
        for n, op in enumerate(ops):
            try:
                s.apply(op, op.get("anim", anim), op.get("frame", frame), op.get("layer", layer))
            except PixelError as exc:
                raise PixelError(f"op #{n} ({op.get('op')}): {exc}") from None
    ws.edit(name, run)
    return f"applied {len(ops)} ops to {anim}[{frame}]; look with preview"


@mcp.tool()
def part_define(name: str, part: str, rows: list[str], pivot_x: int, pivot_y: int) -> str:
    """Define a reusable part (sword, arm, cape...) from a text grid with a pivot pixel.

    Stamp it with the draw op "stamp", optionally rotated or flipped around the pivot.
    """
    ws.edit(name, lambda s: s.define_part(part, rows, (pivot_x, pivot_y)))
    return f"part {part} defined"


@mcp.tool()
def part_from_region(name: str, part: str, anim: str, frame: int, layer: str,
                     x: int, y: int, w: int, h: int, pivot_x: int, pivot_y: int,
                     cut: bool = False) -> str:
    """Capture already-drawn pixels as a part. Pivot is in canvas coordinates; cut=true clears the source."""
    ws.edit(name, lambda s: s.part_from_region(part, anim, frame, layer, (x, y, w, h),
                                                (pivot_x, pivot_y), cut))
    return f"part {part} captured from {anim}[{frame}] {layer}"


@mcp.tool()
def get_pixels(name: str, anim: str, frame: int, layer: str | None = None,
               x: int | None = None, y: int | None = None, w: int | None = None,
               h: int | None = None) -> str:
    """Return pixels as a text grid of palette keys with x/y rulers ('.' = transparent).

    Without layer it shows all layers merged. Pass x, y, w, h to read just a region.
    """
    s = ws.get(name)
    region = None if x is None else [x, y or 0, w or s.width - x, h or s.height - (y or 0)]
    return s.pixels_text(anim, frame, layer, region)


@mcp.tool()
def preview(name: str, anim: str, frames: list[int] | None = None, scale: int | None = None,
            grid: bool = False, onion: bool = False, layers: list[str] | None = None,
            background: str | None = None) -> Image:
    """Render frames of an animation side by side, enlarged, as an image to look at.

    frames defaults to all. grid=true draws pixel lines (darker every 8 px). onion=true shows the
    previous frame as a blue ghost, to check motion. layers limits which layers render.
    """
    return Image(data=ws.get(name).preview_png(anim, frames, scale, grid, onion, layers, background),
                 format="png")


@mcp.tool()
def undo(name: str, steps: int = 1) -> str:
    """Undo the last edits made in this server session (each tool call is one step)."""
    n = ws.undo(name, steps)
    return f"undid {n} step(s)"


@mcp.tool()
def export(name: str, out_dir: str | None = None, gif_scale: int = 4,
           godot_res_dir: str | None = None) -> dict:
    """Export frame PNGs, one GIF per animation, a spritesheet (rows = animations) with JSON,
    and a Godot 4 SpriteFrames .tres.

    out_dir defaults to export/<name>. godot_res_dir is where the sheet will live inside the
    Godot project (default res://sprites/<name>); export straight into a Godot project folder
    to use the .tres as is. In Godot set the texture filter to Nearest.
    """
    s = ws.get(name)
    target = Path(out_dir) if out_dir else ws.export_dir / name
    return s.export(target, gif_scale, godot_res_dir)


@mcp.tool()
def anim_mirror(name: str, src_anim: str, dst_anim: str, overwrite: bool = False) -> str:
    """Copy an animation flipped horizontally, e.g. walk_e -> walk_w for a Tibia outfit."""
    ws.edit(name, lambda s: s.mirror_animation(src_anim, dst_anim, overwrite))
    return f"{dst_anim} = {src_anim} mirrored"


@mcp.tool()
def export_tibia(name: str, anim: str = "walk", out_dir: str | None = None,
                 magenta_background: bool = False, gif_scale: int = 4) -> dict:
    """Export a Tibia/OTClient outfit sprite sheet for ObjectBuilder (Import > sprite sheet).

    The sprite must be 32x32, 64x64 or another multiple of 32, with animations
    <anim>_n, <anim>_s and <anim>_e or <anim>_w (the missing side is mirrored), all with the
    same number of frames. In OTClient, frame 0 is the standing pose and the rest are the
    walk cycle. The sheet has one column per direction (north, east, south, west) and one row
    per frame. Returns the values to type in ObjectBuilder (width/height in 32 px tiles,
    layers 1, pattern X 4, pattern Y 1, pattern Z 1, frames) and writes them to a .txt.
    magenta_background fills empty pixels with #ff00ff, which ObjectBuilder treats as transparent.
    """
    s = ws.get(name)
    target = Path(out_dir) if out_dir else ws.export_dir / name
    return s.export_tibia(target, anim, magenta_background, gif_scale)


if __name__ == "__main__":
    mcp.run()
