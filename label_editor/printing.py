"""Sends labels to the printer through dymo_bluetooth."""

from __future__ import annotations

import asyncio
import threading

from PIL import Image

from dymo_bluetooth.bluetooth import convert_image_to_canvas, discover_printers
from dymo_bluetooth.printer import Canvas

_lock = threading.Lock()


class PrintError(RuntimeError):
    pass


class PrinterBusy(PrintError):
    pass


def image_to_canvas(image: Image.Image, stretch: int = 2) -> Canvas:
    if stretch > 1:
        image = image.resize((image.width * stretch, image.height), Image.Resampling.NEAREST)
    return convert_image_to_canvas(image, dither=False)


async def _print(canvas: Canvas, timeout: int) -> str:
    printers = await discover_printers(timeout)
    if not printers:
        raise PrintError("No printer found. Is it switched on and awake?")
    printer = printers[0]
    await printer.connect()
    try:
        result = await printer.print(canvas)
    finally:
        await printer.disconnect()
    return result.name


def print_image(image: Image.Image, stretch: int = 2, timeout: int = 10) -> str:
    """Prints a mode "1", 30 px high image. Returns the printer's result name."""
    if not _lock.acquire(blocking=False):
        raise PrinterBusy("A print job is already in progress")
    try:
        return asyncio.run(_print(image_to_canvas(image, stretch), timeout))
    finally:
        _lock.release()
