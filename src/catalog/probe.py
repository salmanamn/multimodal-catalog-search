"""Probes for the model drift check (D15): inputs built from code, so every machine feeds the model the same pixels
and text. Needs numpy and pillow (the `embed` group)."""

import io

import numpy as np

SIZE = 256
TEXT = "a red office chair on a white background"
COLOURS = {"red": (220, 30, 30), "blue": (30, 60, 220)}
COLOUR_TEXT = "a photo of something {}"


def pattern() -> np.ndarray:
    """256x256 RGB: a diagonal grey gradient, a red square and a blue disc. Pure arithmetic, no randomness."""
    y, x = np.mgrid[0:SIZE, 0:SIZE]
    grey = ((x + y) * 255 // (2 * (SIZE - 1))).astype(np.uint8)
    pixels = np.stack([grey, grey, grey], axis=-1)
    pixels[40:120, 40:120] = COLOURS["red"]
    disc = (x - 180) ** 2 + (y - 170) ** 2 <= 45**2
    pixels[disc] = COLOURS["blue"]
    return pixels


def solid(colour: str) -> np.ndarray:
    return np.full((SIZE, SIZE, 3), COLOURS[colour], dtype=np.uint8)


def png(pixels: np.ndarray) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.fromarray(pixels, "RGB").save(buffer, format="PNG")
    return buffer.getvalue()
