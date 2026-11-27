"""Command line interface: `dymo-label [serve|text|print|fonts]`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .fonts import FontError, registry
from .printing import PrintError, image_to_canvas, print_image
from .render import DesignError, is_blank, render


def _output(design: dict, args: argparse.Namespace) -> int:
    image, warnings = render(design)
    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    if args.save:
        image.save(args.save)
        print(f"Saved to {args.save} ({image.width}x{image.height} px)", file=sys.stderr)
    if args.preview:
        print(image_to_canvas(image, 1).text())
        return 0
    if args.save:
        return 0
    if is_blank(image):
        print("The label is blank; there is nothing to print.", file=sys.stderr)
        return 1
    stretch = int(design.get("stretch", 2))
    print(f"Printing {image.width * stretch}x{image.height} px...", file=sys.stderr)
    result = print_image(image, stretch=stretch, timeout=args.timeout)
    print(f"Result: {result}", file=sys.stderr)
    return 0 if result == "SUCCESS" else 1


def _cmd_text(args: argparse.Namespace) -> int:
    font = registry.find(args.font)
    block = {
        "type": "text",
        "text": args.text.replace("\\n", "\n"),
        "font": font.id,
        "size": args.size,
        "scale": args.scale,
        "letter_spacing": args.spacing,
        "align": "center",
        "bold": args.bold,
        "underline": args.underline,
        "strike": args.strike,
        "offset_y": args.offset_y,
    }
    design = {
        "stretch": args.stretch,
        "margin": args.margin,
        "invert": args.invert,
        "border": {"style": args.border, "thickness": 1, "padding": 1},
        "blocks": [block],
    }
    print(f"Font: {font.name} ({font.id})", file=sys.stderr)
    return _output(design, args)


def _cmd_print(args: argparse.Namespace) -> int:
    design = json.loads(Path(args.design).read_text())
    return _output(design, args)


def _cmd_fonts(args: argparse.Namespace) -> int:
    query = (args.filter or "").lower()
    for font in registry.list():
        if query and query not in font.name.lower() and query not in font.id.lower():
            continue
        print(f"{font.group:7} {font.kind:8} {font.name}  -  {font.id}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve

    serve(args.host, args.port, open_browser=not args.no_browser)
    return 0


def _add_output_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--preview", action="store_true", help="Show the label in the terminal instead of printing.")
    parser.add_argument("--save", metavar="PNG", help="Save the label as an image instead of printing.")
    parser.add_argument("--timeout", type=int, default=10, help="Seconds to search for the printer (10).")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dymo-label", description="Label editor and tools for the DYMO LetraTag LT-200B."
    )
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="Open the web editor (default).")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8030)
    serve.add_argument("--no-browser", action="store_true", help="Don't open the browser.")
    serve.set_defaults(func=_cmd_serve)

    text = sub.add_parser("text", help="Print text with any font.")
    text.add_argument("text", help="Text to print (use \\n for a second line).")
    text.add_argument("-f", "--font", required=True, help="Font name (or part of it) or path.")
    text.add_argument("-s", "--size", type=int, default=16, help="Size in px for TTF/OTF fonts (16).")
    text.add_argument("--scale", type=int, default=1, help="Integer scale, great for pixel fonts (1).")
    text.add_argument("--spacing", type=int, default=0, help="Extra letter spacing in px.")
    text.add_argument("--offset-y", type=int, default=0, help="Vertical offset in px.")
    text.add_argument("--bold", action="store_true", help="Fake bold (+1 px).")
    text.add_argument("--underline", action="store_true")
    text.add_argument("--strike", action="store_true")
    text.add_argument("--invert", action="store_true", help="White text on black.")
    text.add_argument("--border", choices=("none", "box", "rounded", "double"), default="none")
    text.add_argument("--margin", type=int, default=4, help="Blank space at both ends (4).")
    text.add_argument("--stretch", type=int, default=2, help="Horizontal stretch (2).")
    _add_output_args(text)
    text.set_defaults(func=_cmd_text)

    design = sub.add_parser("print", help="Print a .json design exported from the editor.")
    design.add_argument("design", help=".json file")
    _add_output_args(design)
    design.set_defaults(func=_cmd_print)

    fonts = sub.add_parser("fonts", help="List available fonts.")
    fonts.add_argument("filter", nargs="?", help="Filter by name or path.")
    fonts.set_defaults(func=_cmd_fonts)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        args = parser.parse_args(["serve"])
    try:
        return args.func(args)
    except (DesignError, FontError, PrintError, OSError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
