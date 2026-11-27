"""Emoji fallback for text blocks.

Pillow does not do font fallback: characters missing from a font are drawn as blank boxes.
This module splits text into graphemes, decides which ones the block's font cannot draw, and
renders those with an emoji font instead:

1. a monochrome outline emoji font (Noto Emoji), rendered as crisp 1-bit lines, or
2. a color emoji font (Noto Color Emoji) converted to 1-bit with a threshold, as a last resort.
"""

from __future__ import annotations

import glob
from functools import lru_cache
from typing import FrozenSet, Iterator, List, Optional

from PIL import Image, ImageDraw, ImageFont

from .fonts import _search_dirs, registry

ZWJ = 0x200D
VS15, VS16 = 0xFE0E, 0xFE0F
KEYCAP = 0x20E3

# Bitmap fonts are converted to latin-1 .pil fonts, so that is all they can draw.
LATIN1: FrozenSet[int] = frozenset(range(0x20, 0x100))

COLOR_SIZE = 109  # Noto Color Emoji only ships bitmaps at this size
COLOR_THRESHOLD = 160


def _is_modifier(cp: int) -> bool:
    """Codepoints that attach to the previous character instead of standing alone."""
    return (
        cp in (ZWJ, VS15, VS16, KEYCAP)
        or 0x1F3FB <= cp <= 0x1F3FF  # skin tones
        or 0xE0020 <= cp <= 0xE007F  # tag sequences (subdivision flags)
        or 0x0300 <= cp <= 0x036F  # combining diacritics
    )


def _is_regional_indicator(cp: int) -> bool:
    return 0x1F1E6 <= cp <= 0x1F1FF


def graphemes(text: str) -> Iterator[str]:
    """Simplified grapheme cluster split, good enough for emoji sequences and flags."""
    cluster = ""
    join_next = False
    for char in text:
        cp = ord(char)
        if cluster and (join_next or _is_modifier(cp)):
            cluster += char
        elif (
            cluster
            and _is_regional_indicator(cp)
            and len(cluster) == 1
            and _is_regional_indicator(ord(cluster))
        ):
            cluster += char  # two regional indicators make a flag
        else:
            if cluster:
                yield cluster
            cluster = char
        join_next = cp == ZWJ
    if cluster:
        yield cluster


@lru_cache(maxsize=128)
def coverage(path: str) -> FrozenSet[int]:
    """Set of codepoints a TrueType/OpenType font has glyphs for."""
    from fontTools.ttLib import TTFont

    try:
        with TTFont(path, fontNumber=0, lazy=True) as font:
            return frozenset(font.getBestCmap() or {})
    except Exception:
        return frozenset()


def _base_codepoints(cluster: str) -> List[int]:
    return [ord(c) for c in cluster if not _is_modifier(ord(c))]


def needs_fallback(cluster: str, primary: FrozenSet[int]) -> bool:
    """True if the cluster should be drawn with an emoji font rather than the block font."""
    cps = [ord(c) for c in cluster]
    if VS16 in cps or KEYCAP in cps or ZWJ in cps:
        return True  # explicitly asks for emoji presentation
    if VS15 in cps:
        return False  # explicitly asks for text presentation
    return any(cp not in primary for cp in _base_codepoints(cluster))


@lru_cache(maxsize=1)
def _color_font_path() -> Optional[str]:
    for directory, _group in _search_dirs():
        matches = sorted(glob.glob(str(directory / "**" / "NotoColorEmoji*.ttf"), recursive=True))
        if matches:
            return matches[0]
    return None


def _mono_font_path() -> Optional[str]:
    for font in registry.list():
        if font.kind == "scalable" and font.name.lower().startswith("noto emoji"):
            return font.id
    return None


@lru_cache(maxsize=8)
def _mono_ink_ratio(path: str) -> float:
    """Ink height of a typical emoji divided by the font size."""
    font = ImageFont.truetype(path, 100)
    _, top, _, bottom = font.getbbox("\U0001F600")
    return max((bottom - top) / 100, 0.1)


@lru_cache(maxsize=512)
def _mono_mask(path: str, cluster: str, height: int, bold: bool) -> Optional[Image.Image]:
    size = max(4, round(height / _mono_ink_ratio(path)))
    font = ImageFont.truetype(path, size)
    if bold:
        try:
            font.set_variation_by_axes([700])
        except (OSError, ValueError):
            pass  # not a variable font
    left, top, right, bottom = font.getbbox(cluster)
    canvas = Image.new("1", (int(right - left) + 4, int(bottom - top) + 4), 0)
    draw = ImageDraw.Draw(canvas)
    draw.fontmode = "1"  # FreeType's 1-bit hinting stays crisp at small sizes
    draw.text((2 - left, 2 - top), cluster, font=font, fill=255)
    box = canvas.getbbox()
    return canvas.crop(box) if box else None


@lru_cache(maxsize=512)
def _color_mask(path: str, cluster: str, height: int) -> Optional[Image.Image]:
    font = ImageFont.truetype(path, COLOR_SIZE)
    left, top, right, bottom = font.getbbox(cluster)
    canvas = Image.new("RGBA", (int(right - left) + 4, int(bottom - top) + 4), (255, 255, 255, 0))
    ImageDraw.Draw(canvas).text((2 - left, 2 - top), cluster, font=font, embedded_color=True)
    box = canvas.getbbox()
    if not box:
        return None
    canvas = canvas.crop(box)
    background = Image.new("RGBA", canvas.size, "white")
    background.alpha_composite(canvas)
    gray = background.convert("L")
    width = max(1, round(gray.width * height / gray.height))
    gray = gray.resize((width, height), Image.Resampling.LANCZOS)
    mask = gray.point(lambda v: 255 if v < COLOR_THRESHOLD else 0, "1")
    return mask if mask.getbbox() else None


def emoji_mask(cluster: str, height: int, bold: bool = False) -> Optional[Image.Image]:
    """Renders an emoji cluster as a 1-bit mask (255 = ink), or None if no emoji font has it."""
    base = _base_codepoints(cluster)
    mono = _mono_font_path()
    if mono and base and all(cp in coverage(mono) for cp in base):
        mask = _mono_mask(mono, cluster, height, bold)
        if mask is not None:
            return mask
    color = _color_font_path()
    if color and base and all(cp in coverage(color) for cp in base):
        return _color_mask(color, cluster, height)
    return None
