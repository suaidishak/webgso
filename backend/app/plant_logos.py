"""Decode plant logo uploads and store them as bounded, metadata-free PNGs."""
from base64 import b64encode
from io import BytesIO

from PIL import Image, ImageOps

MAX_UPLOAD_BYTES = 512 * 1024


def normalize_logo(data: bytes) -> bytes:
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
            if max(image.size) > 2048:
                raise ValueError("Logo width and height must be 2048 pixels or smaller")
            if getattr(image, "is_animated", False):
                raise ValueError("Choose a static logo image")
            png = ImageOps.exif_transpose(image).convert("RGBA")
            png.thumbnail((256, 256))
            png.info.clear()
            output = BytesIO()
            png.save(output, format="PNG")
            return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as e:
        raise ValueError("Choose a valid PNG, JPEG or WebP image") from e


def logo_source(png: bytes) -> str:
    return "data:image/png;base64," + b64encode(png).decode("ascii")
