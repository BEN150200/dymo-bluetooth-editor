"""Font discovery and loading: scalable (TTF/OTF) and bitmap (BDF/PCF) fonts."""

from __future__ import annotations

import gzip
import hashlib
import io
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from PIL import BdfFontFile, ImageFont, PcfFontFile


def _xdg(var: str, default: str) -> Path:
    value = os.environ.get(var)
    return Path(value) if value else Path.home() / default


DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / "dymo-label-editor"
CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache") / "dymo-label-editor"
USER_FONT_DIR = DATA_DIR / "fonts"

SCALABLE_EXT = (".ttf", ".otf", ".ttc")
BITMAP_EXT = (".bdf", ".bdf.gz", ".pcf", ".pcf.gz")
FONT_EXT = SCALABLE_EXT + BITMAP_EXT

# Order in which font groups are shown in the editor.
GROUP_ORDER = {"app": 0, "user": 1, "bitmap": 2, "system": 3}

AnyFont = Union[ImageFont.FreeTypeFont, ImageFont.ImageFont]


class FontError(ValueError):
    pass


@dataclass(frozen=True)
class FontInfo:
    id: str  # absolute path of the font file
    name: str
    kind: str  # "scalable" | "bitmap"
    group: str  # "app" | "user" | "bitmap" | "system"

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "kind": self.kind, "group": self.group}


def font_kind(path: Path) -> Optional[str]:
    name = path.name.lower()
    if name.endswith(SCALABLE_EXT):
        return "scalable"
    if name.endswith(BITMAP_EXT):
        return "bitmap"
    return None


def _search_dirs() -> List[Tuple[Path, str]]:
    return [
        (USER_FONT_DIR, "app"),
        (_xdg("XDG_DATA_HOME", ".local/share") / "fonts", "user"),
        (Path.home() / ".fonts", "user"),
        (Path("/usr/local/share/fonts"), "system"),
        (Path("/usr/share/fonts"), "system"),
    ]


def _strip_ext(name: str) -> str:
    lower = name.lower()
    for ext in sorted(FONT_EXT, key=len, reverse=True):
        if lower.endswith(ext):
            return name[: -len(ext)]
    return name


def _display_name(path: Path, kind: str) -> Optional[str]:
    if kind == "bitmap":
        return _strip_ext(path.name)
    try:
        family, style = ImageFont.truetype(str(path), 12).getname()
    except OSError:
        return None  # fonts FreeType cannot scale (color emoji, bitmap-only TTFs...)
    family = family or _strip_ext(path.name)
    if not style or style.lower() in ("regular", "normal", "book", "roman"):
        return family
    return f"{family} {style}"


def _load_bitmap(path: Path) -> ImageFont.ImageFont:
    """Converts a BDF/PCF font to Pillow's .pil format (cached) and loads it."""
    stat = path.stat()
    digest = hashlib.sha1(f"{path}:{stat.st_mtime_ns}:{stat.st_size}".encode()).hexdigest()[:16]
    target = CACHE_DIR / "bitmap" / digest
    pil_file = target.with_suffix(".pil")
    if not pil_file.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = path.read_bytes()
        if path.name.lower().endswith(".gz"):
            raw = gzip.decompress(raw)
        fp = io.BytesIO(raw)
        try:
            if ".bdf" in path.name.lower():
                font_file = BdfFontFile.BdfFontFile(fp)
            else:
                font_file = PcfFontFile.PcfFontFile(fp, "iso8859-1")
            font_file.save(str(target))
        except Exception as exc:  # unusual or corrupt files
            raise FontError(f"Could not convert bitmap font {path.name}: {exc}") from exc
    return ImageFont.load(str(pil_file))


class FontRegistry:
    def __init__(self) -> None:
        self._fonts: Dict[str, FontInfo] = {}
        self._cache: Dict[Tuple[str, int], AnyFont] = {}
        self._lock = threading.Lock()
        self._scanned = False

    def scan(self) -> int:
        found: Dict[str, FontInfo] = {}
        seen_real = set()
        for directory, group in _search_dirs():
            if not directory.is_dir():
                continue
            for root, _dirs, files in os.walk(directory):
                for filename in sorted(files):
                    path = Path(root) / filename
                    kind = font_kind(path)
                    if kind is None:
                        continue
                    real = os.path.realpath(path)
                    if real in seen_real:
                        continue
                    seen_real.add(real)
                    name = _display_name(path, kind)
                    if name is None:
                        continue
                    effective_group = "bitmap" if (kind == "bitmap" and group == "system") else group
                    found[str(path)] = FontInfo(str(path), name, kind, effective_group)
        with self._lock:
            self._fonts = found
            self._scanned = True
        return len(found)

    def _ensure(self) -> None:
        if not self._scanned:
            self.scan()

    def list(self) -> List[FontInfo]:
        self._ensure()
        with self._lock:
            fonts = list(self._fonts.values())
        return sorted(fonts, key=lambda f: (GROUP_ORDER.get(f.group, 9), f.name.lower()))

    def get(self, font_id: str) -> FontInfo:
        self._ensure()
        with self._lock:
            info = self._fonts.get(font_id)
        if info is None:
            raise FontError(f"Font not found: {font_id}")
        return info

    def find(self, query: str) -> FontInfo:
        """Finds a font by path, exact name or partial name (case-insensitive)."""
        self._ensure()
        candidate = Path(query).expanduser()
        if candidate.is_file():
            resolved = str(candidate.resolve())
            with self._lock:
                if resolved not in self._fonts:
                    kind = font_kind(candidate)
                    name = _display_name(candidate, kind) if kind else None
                    if not kind or not name:
                        raise FontError(f"Not a usable font: {query}")
                    self._fonts[resolved] = FontInfo(resolved, name, kind, "user")
                return self._fonts[resolved]
        fonts = self.list()
        q = query.lower().replace(" ", "")

        def norm(name: str) -> str:
            return name.lower().replace(" ", "")

        for matcher in (
            lambda f: norm(f.name) == q,
            lambda f: norm(_strip_ext(Path(f.id).name)) == q,
            lambda f: norm(f.name).startswith(q),
            lambda f: q in norm(f.name),
        ):
            matches = [f for f in fonts if matcher(f)]
            if matches:
                return matches[0]
        raise FontError(f"No font matches '{query}'. Run `dymo-label fonts` to list them.")

    def load(self, font_id: str, size: int) -> AnyFont:
        info = self.get(font_id)
        key = (info.id, size if info.kind == "scalable" else 0)
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached
        if info.kind == "bitmap":
            font: AnyFont = _load_bitmap(Path(info.id))
        else:
            try:
                font = ImageFont.truetype(info.id, size)
            except OSError as exc:
                raise FontError(f"Could not load {info.name} at {size}px: {exc}") from exc
        with self._lock:
            self._cache[key] = font
        return font


def save_user_font(filename: str, data: bytes) -> FontInfo:
    """Stores an uploaded font in the editor's font folder and registers it."""
    name = Path(filename).name
    if not name or font_kind(Path(name)) is None:
        raise FontError("Unsupported format. Use .ttf, .otf, .ttc, .bdf or .pcf (optionally .gz).")
    USER_FONT_DIR.mkdir(parents=True, exist_ok=True)
    target = USER_FONT_DIR / name
    previous = target.read_bytes() if target.exists() else None
    target.write_bytes(data)
    try:
        if font_kind(target) == "bitmap":
            _load_bitmap(target)
        else:
            ImageFont.truetype(str(target), 16)
    except Exception as exc:
        if previous is None:
            target.unlink(missing_ok=True)
        else:
            target.write_bytes(previous)
        raise FontError(f"The file is not a valid font: {exc}") from exc
    registry.scan()
    return registry.get(str(target))


registry = FontRegistry()
