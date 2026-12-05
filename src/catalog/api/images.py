"""Uploaded pictures (D19): checked before the model sees them.

Order: size (bytes) → format by magic bytes (JPEG, PNG, WebP only) → Pillow opens it with that format only, under
an error for decompression bombs → width and height at most MAX_SIDE → a full decode (truncated files fail here).
Messages are fixed strings: nothing from the file is echoed.
"""

import io
import warnings

from PIL import Image, UnidentifiedImageError

MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 4096
FORMATS = ("JPEG", "PNG", "WEBP")


class ImageRejected(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def sniff(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def check(data: bytes) -> str:
    """The picture's format if it may be embedded; raises ImageRejected otherwise."""
    if not data:
        raise ImageRejected(400, "the file is empty")
    if len(data) > MAX_BYTES:
        raise ImageRejected(413, f"the file is larger than {MAX_BYTES} bytes")
    kind = sniff(data)
    if kind not in FORMATS:
        raise ImageRejected(415, "only JPEG, PNG or WebP pictures are accepted")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            with Image.open(io.BytesIO(data), formats=[kind]) as image:
                width, height = image.size
                if width > MAX_SIDE or height > MAX_SIDE:
                    raise ImageRejected(413, f"the picture is larger than {MAX_SIDE} pixels on a side")
                image.load()
        except ImageRejected:
            raise
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ImageRejected(413, f"the picture is larger than {MAX_SIDE} pixels on a side") from None
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
            raise ImageRejected(400, "the file is not a readable picture") from None
    return kind
