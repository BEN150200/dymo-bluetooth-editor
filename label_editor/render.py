"""Turns a label design (dict/JSON) into a 1-bit image ready to print.

Design format (every field is optional except the blocks):

    {
      "stretch": 2,           # horizontal stretch when printing (the printer needs it)
      "margin": 4,            # blank space at both ends
      "gap": 4,               # space between blocks
      "min_width": 0,         # minimum label length in px (before stretching)
      "align": "center",      # content alignment when there is spare length
      "invert": false,        # invert the whole label
      "border": {"style": "none|box|rounded|double", "thickness": 1, "padding": 1, "radius": 4},
      "blocks": [
        {"type": "text", "text": "Hello", "font": "/path/font.ttf", "size": 16, ...},
        {"type": "image", "image": "<uploaded id>" | "path": "/path/image.png", ...},
        {"type": "space", "width": 10},
        {"type": "separator", "thickness": 1}
      ]
    }
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import FrozenSet, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageOps

from dymo_bluetooth.printer import Canvas

from . import emoji
from .fonts import FontError, registry
from .images import ImageError, image_path

LABEL_HEIGHT = Canvas.FIXED_EDGE_PIXELS  # 30 printable pixels
MAX_WIDTH = Canvas.UNFIXED_EDGE_MAX_PIXELS

# Reference characters used to compute the line height (accented capitals and descenders).
_REF_CHARS = "ÁÑHhpgjyq|"

INK = 255  # in internal masks, 255 = ink


class DesignError(ValueError):
    pass


def _int(data: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(data.get(key, default))
    except (TypeError, ValueError):
        raise DesignError(f"'{key}' must be an integer")
    return max(lo, min(hi, value))


def _invert(mask: Image.Image) -> Image.Image:
    return ImageOps.invert(mask.convert("L")).point(lambda v: 255 if v >= 128 else 0, "1")


def _text_width(font, line: str, spacing: int) -> Tuple[int, int]:
    """Returns (width, x_shift) of a line, accounting for glyphs that overhang to the left."""
    if not line:
        return 0, 0
    if spacing == 0:
        advance = font.getlength(line)
        left, _, right, _ = font.getbbox(line)
    else:
        advance = sum(font.getlength(c) for c in line) + spacing * (len(line) - 1)
        left, right = font.getbbox(line[0])[0], advance
    shift = -min(0, int(left))
    return int(math.ceil(max(advance, right))) + shift, shift


def _ink_rows(font, text: str, top: int) -> Tuple[int, int]:
    """Rows (first, last + 1) that contain ink for `text`, relative to the top of the line."""
    left, t, right, b = font.getbbox(text)
    probe = Image.new("1", (int(right - left) + 4, int(b - t) + 4), 0)
    draw = ImageDraw.Draw(probe)
    draw.fontmode = "1"
    draw.text((2 - left, 2 - top), text, font=font, fill=INK)
    box = probe.getbbox()
    if not box:
        return 0, int(b - t)
    return box[1] - 2, box[3] - 2


@dataclass
class _Run:
    """A piece of a line: plain text drawn with the block font, or a pre-rendered emoji mask."""

    width: int
    text: str = ""
    shift: int = 0
    mask: Optional[Image.Image] = None
    y: int = 0  # emoji only: top of the mask relative to the top of the line


@dataclass
class _Line:
    runs: List[_Run]
    width: int
    above: int  # extra rows needed above the line for tall emoji
    below: int  # extra rows needed below the line


def _layout_line(
    line: str, font, primary: FrozenSet[int], spacing: int, bitmap: bool,
    emoji_h: int, emoji_center: float, bold: bool, line_h: int,
) -> _Line:
    runs: List[_Run] = []
    pending = ""

    def flush() -> None:
        nonlocal pending
        if pending:
            width, shift = _text_width(font, pending, spacing)
            runs.append(_Run(width=width, text=pending, shift=shift))
            pending = ""

    for cluster in emoji.graphemes(line):
        if emoji.needs_fallback(cluster, primary):
            mask = emoji.emoji_mask(cluster, emoji_h, bold)
            if mask is not None:
                flush()
                padded = Image.new("1", (mask.width + 2, mask.height), 0)  # 1 px gap on each side
                padded.paste(mask, (1, 0))
                y = round(emoji_center - mask.height / 2)
                runs.append(_Run(width=padded.width, mask=padded, y=y))
                continue
            if bitmap:
                cluster = "?"  # bitmap fonts can only draw latin-1
        pending += cluster
    flush()

    width = sum(run.width for run in runs) + spacing * max(len(runs) - 1, 0)
    masks = [run for run in runs if run.mask is not None]
    above = max([0] + [-run.y for run in masks])
    below = max([0] + [run.y + run.mask.height - line_h for run in masks])
    return _Line(runs, max(width, 0), above, below)


def render_text(block: dict) -> Image.Image:
    font_id = block.get("font")
    if not font_id:
        raise DesignError("text block has no font")
    size = _int(block, "size", 16, 1, 300)
    font = registry.load(font_id, size)
    bitmap = registry.get(font_id).kind == "bitmap"
    primary = emoji.LATIN1 if bitmap else emoji.coverage(font_id)

    spacing = _int(block, "letter_spacing", 0, -10, 50)
    line_gap = _int(block, "line_spacing", 1, -10, 50)
    bold = bool(block.get("bold"))
    underline = bool(block.get("underline"))
    strike = bool(block.get("strike"))
    align = block.get("align", "left")

    _, top, _, bottom = font.getbbox(_REF_CHARS)
    line_h = max(bottom - top, 1)
    # Bitmap fonts report the whole glyph cell in getbbox(), so measure the actual ink instead.
    cap_top, baseline = _ink_rows(font, "H", top)  # baseline = first row below the "H"
    x_top, x_bottom = _ink_rows(font, "x", top)
    strike_y = (x_top + x_bottom - 1) // 2
    underline_y = baseline + 1
    if underline:
        line_h = max(line_h, underline_y + 1)

    # Emoji are centered on the capital letters; auto size is a bit taller than a capital.
    emoji_h = _int(block, "emoji_size", 0, 0, LABEL_HEIGHT) or max(8, baseline - cap_top + 2)
    emoji_center = (cap_top + baseline) / 2

    lines = [
        _layout_line(text, font, primary, spacing, bitmap, emoji_h, emoji_center, bold, line_h)
        for text in str(block.get("text", "")).split("\n")
    ]
    extra = 1 if bold else 0
    width = max((line.width for line in lines), default=0) + extra
    height = sum(line.above + line_h + line.below for line in lines) + line_gap * (len(lines) - 1)
    height = max(height, 1)
    if width <= extra:
        return Image.new("1", (0, height), 0)

    mask = Image.new("1", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    draw.fontmode = "1"  # no antialiasing: crisp pixels
    y = 0
    for line in lines:
        if align == "center":
            x0 = (width - extra - line.width) // 2
        elif align == "right":
            x0 = width - extra - line.width
        else:
            x0 = 0
        line_top = y + line.above
        x = x0
        for run in line.runs:
            if run.mask is not None:
                mask.paste(INK, (x, line_top + run.y, x + run.width, line_top + run.y + run.mask.height), run.mask)
            else:
                for dx in (0, 1) if bold else (0,):  # fake bold: draw twice, 1 px apart
                    if spacing == 0:
                        draw.text((x + run.shift + dx, line_top - top), run.text, font=font, fill=INK)
                    else:
                        cx = x + run.shift + dx
                        for char in run.text:
                            draw.text((cx, line_top - top), char, font=font, fill=INK)
                            cx += font.getlength(char) + spacing
            x += run.width + spacing
        if line.width:
            x_end = x0 + line.width - 1 + extra
            if underline:
                draw.line([(x0, line_top + underline_y), (x_end, line_top + underline_y)], fill=INK)
            if strike:
                draw.line([(x0, line_top + strike_y), (x_end, line_top + strike_y)], fill=INK)
        y = line_top + line_h + line.below + line_gap

    scale = _int(block, "scale", 1, 1, 6)
    if scale > 1:
        mask = mask.resize((mask.width * scale, mask.height * scale), Image.Resampling.NEAREST)
    return mask


def render_image(block: dict, content_h: int) -> Image.Image:
    if block.get("path"):
        path = Path(str(block["path"])).expanduser()
        if not path.is_file():
            raise DesignError(f"image not found: {path}")
    elif block.get("image"):
        path = image_path(block["image"])
    else:
        return Image.new("1", (0, 1), 0)

    with Image.open(path) as src:
        src.load()
        image = src.convert("RGBA")
    background = Image.new("RGBA", image.size, "white")  # transparency becomes white
    background.alpha_composite(image)
    gray = background.convert("L")

    target_h = _int(block, "height", 0, 0, LABEL_HEIGHT) or content_h
    target_w = max(1, round(gray.width * target_h / gray.height))
    resample = Image.Resampling.NEAREST if block.get("resample") == "nearest" else Image.Resampling.LANCZOS
    gray = gray.resize((target_w, target_h), resample)

    if block.get("dither", True):
        bw = gray.convert("1")  # Floyd-Steinberg; 0 = black
        return _invert(bw)
    threshold = _int(block, "threshold", 128, 0, 255)
    return gray.point(lambda v: INK if v < threshold else 0, "1")


def _render_block(block: dict, content_h: int) -> Image.Image:
    kind = block.get("type")
    if kind == "text":
        return render_text(block)
    if kind == "image":
        return render_image(block, content_h)
    if kind == "space":
        return Image.new("1", (_int(block, "width", 10, 0, 2000), 1), 0)
    if kind == "separator":
        return Image.new("1", (_int(block, "thickness", 1, 1, 20), content_h), INK)
    raise DesignError(f"unknown block type: {kind}")


def _draw_border(label: Image.Image, x0: int, x1: int, style: str, thickness: int, radius: int) -> None:
    draw = ImageDraw.Draw(label)
    y1 = label.height - 1
    if style == "box":
        draw.rectangle([x0, 0, x1, y1], outline=INK, width=thickness)
    elif style == "rounded":
        draw.rounded_rectangle([x0, 0, x1, y1], radius=radius, outline=INK, width=thickness)
    elif style == "double":
        draw.rectangle([x0, 0, x1, y1], outline=INK, width=thickness)
        off = thickness + 1
        draw.rectangle([x0 + off, off, x1 - off, y1 - off], outline=INK, width=thickness)


def render(design: dict) -> Tuple[Image.Image, List[str]]:
    """Returns the label as a mode "1" image (black = ink) and a list of warnings."""
    if not isinstance(design, dict):
        raise DesignError("The design must be a JSON object")
    warnings: List[str] = []

    border = design.get("border") or {}
    style = border.get("style", "none")
    if style not in ("none", "box", "rounded", "double"):
        raise DesignError(f"Unknown border style: {style}")
    thickness = _int(border, "thickness", 1, 1, 6)
    border_pad = _int(border, "padding", 1, 0, 10)
    radius = _int(border, "radius", 4, 0, 15)
    frame = {"none": 0, "double": 2 * thickness + 1}.get(style, thickness)
    inset = frame + border_pad if style != "none" else 0
    content_h = LABEL_HEIGHT - 2 * inset
    if content_h < 4:
        raise DesignError("The border and its padding leave no room for content")

    pieces = []
    for index, block in enumerate(design.get("blocks") or [], start=1):
        if not isinstance(block, dict) or block.get("hidden"):
            continue
        try:
            mask = _render_block(block, content_h)
        except (FontError, ImageError, DesignError) as exc:
            raise DesignError(f"Block {index}: {exc}") from exc
        if mask.height > content_h:
            top = (mask.height - content_h) // 2
            mask = mask.crop((0, top, mask.width, top + content_h))
            warnings.append(f"Block {index} is taller than {content_h} px and gets cropped.")
        pieces.append((block, mask))

    gap = _int(design, "gap", 4, 0, 500)
    slots = [mask.width + 2 * _int(block, "pad", 0, 0, 200) for block, mask in pieces]
    content_w = sum(slots) + gap * max(len(slots) - 1, 0)
    margin = _int(design, "margin", 4, 0, 1000)
    min_width = _int(design, "min_width", 0, 0, MAX_WIDTH)
    inner_w = max(content_w, min_width - 2 * margin - 2 * inset)
    total_w = inner_w + 2 * inset + 2 * margin

    stretch = _int(design, "stretch", 2, 1, 4)
    if total_w * stretch > MAX_WIDTH:
        raise DesignError(f"The label is too long ({total_w * stretch} px; maximum is {MAX_WIDTH}).")

    # Blocks are composed on their own image so anything off-limits gets clipped.
    content = Image.new("1", (max(inner_w, 1), content_h), 0)
    align = design.get("align", "center")
    x = {"left": 0, "right": inner_w - content_w}.get(align, (inner_w - content_w) // 2)
    for (block, mask), slot_w in zip(pieces, slots):
        pad = (slot_w - mask.width) // 2
        valign = block.get("valign", "center")
        if valign == "top":
            y = 0
        elif valign == "bottom":
            y = content_h - mask.height
        else:
            y = (content_h - mask.height) // 2
        y += _int(block, "offset_y", 0, -LABEL_HEIGHT, LABEL_HEIGHT)
        if mask.width:
            if block.get("invert"):
                content.paste(INK, (x, 0, x + slot_w, content_h))
                content.paste(0, (x + pad, y, x + pad + mask.width, y + mask.height), mask)
            else:
                content.paste(INK, (x + pad, y, x + pad + mask.width, y + mask.height), mask)
        elif block.get("invert") and slot_w:
            content.paste(INK, (x, 0, x + slot_w, content_h))
        x += slot_w + gap

    label = Image.new("1", (max(total_w, 1), LABEL_HEIGHT), 0)
    if inner_w:
        label.paste(content, (margin + inset, inset))
    if style != "none" and total_w > 2 * margin:
        _draw_border(label, margin, total_w - margin - 1, style, thickness, radius)
    if design.get("invert"):
        label = _invert(label)

    if not pieces:
        warnings.append("The label is empty: add a block.")
    # Output: mode "1" with 0 = black (ink), as dymo_bluetooth expects.
    return _invert(label), warnings


def is_blank(image: Image.Image) -> bool:
    return image.getextrema() == (255, 255)
