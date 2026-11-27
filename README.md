# dymo-label-editor

A label editor for the **DYMO LetraTag LT-200B**, built on top of
[dymo-bluetooth](https://github.com/ysfchn/dymo-bluetooth). Design labels in your browser with
pixel/terminal fonts, images, borders, underline, inverted blocks and more, then print them over
Bluetooth. There is also a CLI to print text straight from the terminal.

The printer prints **30 px** high. Everything is rendered as a 1-bit bitmap with no antialiasing,
so what you see in the preview is exactly what gets printed.

## Install

Requires [uv](https://docs.astral.sh/uv/) and `git`. `dymo-bluetooth` is installed from
[a fork](https://github.com/BEN150200/dymo-bluetooth/tree/linux-scan-fix) with fixes that are
not yet released upstream (BLE scanning on recent BlueZ versions); `uv sync` fetches it
automatically (see `[tool.uv.sources]` in `pyproject.toml`).

```bash
uv sync
uv run dymo-label            # opens the editor at http://localhost:8030
# or install it as a global command:
uv tool install --editable .
dymo-label
```

## The editor

- **Blocks** are laid out left to right: *Text*, *Image*, *Space* and *Separator*.
  Reorder, hide, duplicate or delete them from each block's header.
- **Text**: any font, size, integer scale, letter/line spacing, multi-line text (press Enter),
  bold, underline, strikethrough and inverted (white on black).
- **Image**: PNG/JPG/GIF/BMP/WebP… scaled to the label height, with dithering or a threshold.
  Use *Pixel (nearest)* scaling for pixel art.
- **Label**: border (box, rounded, double), margins, gap, minimum length, invert all.
- **Fonts**: `+ Font` uploads a `.ttf`, `.otf`, `.ttc`, `.bdf` or `.pcf` font. Fonts in
  `~/.local/share/fonts` and system fonts (including X11 bitmap fonts) show up automatically.
- The design is autosaved in the browser; **Export/Import** saves it as a `.json` file.
- **Print** (or `Ctrl+Enter`) looks for the printer and prints.

### Emoji

Text blocks can contain emoji (`Cable 🔌`, `👍🏽`, `❤️`, flags…). Any character the block's font
doesn't have is drawn with an emoji font instead:

1. **Noto Emoji** (monochrome outlines), which stays crisp in 1-bit even at ~10 px. Install it in
   `~/.local/share/fonts` or upload it with `+ Font`; it is free under the
   [OFL](https://fonts.google.com/noto/specimen/Noto+Emoji).
2. **Noto Color Emoji**, converted to 1-bit with a threshold. This is only a last resort, for the
   few newest emoji Noto Emoji lacks, and looks rough at small sizes.

By default emoji are sized and centered to match the text's capital letters. *Emoji size* sets
their height in px, so a text block with just `☕` and *Emoji size* 22 makes a big icon. Emoji
follow *Bold* (heavier weight), *Scale* and *Inverted*. Font coverage is read with fontTools.

### Pixel fonts

Pixel fonts look crisp only at their native size (or a multiple of it). Find the size the font
was designed for (often 8, 12 or 16 px), set *Size* to it, and use *Scale ×* to make it bigger
instead of increasing the size. Bitmap fonts (`.bdf`/`.pcf`) always render at their native size.

## CLI

```bash
dymo-label fonts sporty                                   # list/search fonts
dymo-label text "Hello" -f Born2bSportyV2 -s 16 --preview # preview in the terminal
dymo-label text "CABLE\nUSB-C" -f 6x10 --border rounded   # print two lines
dymo-label text "Hi" -f 7x13 --scale 2 --invert --save hi.png
dymo-label print label.json                               # print a design exported from the editor
```

`--font` accepts a font name (or part of it) or a path to a font file.

## Where things are stored

- Uploaded fonts: `~/.local/share/dymo-label-editor/fonts/`
- Uploaded images: `~/.local/share/dymo-label-editor/images/`
- Converted bitmap fonts cache: `~/.cache/dymo-label-editor/`

## Notes

- The server only listens on `127.0.0.1` and rejects requests that are not addressed to
  localhost or are not JSON, so other websites cannot trigger prints.
- If no printer is found, wake the printer up (it stops advertising when idle) and retry.
