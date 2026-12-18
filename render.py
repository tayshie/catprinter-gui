"""Rendering helpers: text/image -> 384px bitmap -> packed printer data."""

from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageFont

LINE_PIXELS = 384

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\comic.ttf",      # Comic Sans MS - cat printer energy
    r"C:\Windows\Fonts\segoepr.ttf",    # Segoe Print
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\consola.ttf",
]

DITHER_METHODS = ["FloydSteinberg", "Bayer4x4", "Bayer8x8", "Threshold"]


def _font_path() -> str | None:
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return path
    return None


def get_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = _font_path()
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def render_text(text: str, font_size: int = 28) -> Image.Image:
    """Render wrapped text into a 384px-wide grayscale image."""
    font = get_font(font_size)
    margin = 8
    max_width = LINE_PIXELS - margin * 2

    probe = ImageDraw.Draw(Image.new("L", (1, 1)))

    lines: list[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split(" ")
        current = ""
        for word in words:
            trial = f"{current} {word}".strip()
            if probe.textlength(trial, font=font) <= max_width:
                current = trial
            else:
                if current:
                    lines.append(current)
                current = word
        lines.append(current)

    line_height = int(font_size * 1.25)
    height = max(line_height, line_height * len(lines) + margin * 2)
    img = Image.new("L", (LINE_PIXELS, height), 255)
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((margin, margin + i * line_height), line, font=font, fill=0)
    return img


def load_image(path: str) -> Image.Image:
    """Load any image and resize to 384px wide, preserving aspect ratio."""
    img = Image.open(path).convert("L")
    ratio = LINE_PIXELS / img.width
    height = max(1, int(img.height * ratio))
    return img.resize((LINE_PIXELS, height), Image.Resampling.LANCZOS)


def _bayer_matrix(size: int) -> list[list[int]]:
    matrix = [[0]]
    while len(matrix) < size:
        n = len(matrix)
        bigger = [[0] * (n * 2) for _ in range(n * 2)]
        for y in range(n):
            for x in range(n):
                v = matrix[y][x] * 4
                bigger[y][x] = v
                bigger[y][x + n] = v + 2
                bigger[y + n][x] = v + 3
                bigger[y + n][x + n] = v + 1
        matrix = bigger
    return matrix


_BAYER_CACHE: dict[int, list[list[int]]] = {}


def dither(img: Image.Image, method: str) -> Image.Image:
    """Reduce a grayscale image to pure black/white."""
    if method == "Threshold":
        return img.point(lambda p: 255 if p >= 128 else 0)

    if method.startswith("Bayer"):
        size = int(method[5:].split("x")[0])
        if size not in _BAYER_CACHE:
            _BAYER_CACHE[size] = _bayer_matrix(size)
        matrix = _BAYER_CACHE[size]
        n = len(matrix)
        pixels = img.load()
        out = Image.new("L", img.size)
        out_pixels = out.load()
        for y in range(img.height):
            for x in range(img.width):
                threshold = (matrix[y % n][x % n] + 0.5) / (n * n)
                out_pixels[x, y] = 0 if (pixels[x, y] / 255.0) < threshold else 255
        return out

    # Floyd-Steinberg via Pillow
    return img.convert("1").convert("L")


def pack_1bpp(img: Image.Image) -> bytes:
    """Pack 1 bit per pixel, LSB-first, 1 = black (matches MXW01)."""
    if img.width != LINE_PIXELS:
        img = img.resize((LINE_PIXELS, img.height))
    pixels = img.load()
    stride = LINE_PIXELS // 8
    data = bytearray(stride * img.height)
    for y in range(img.height):
        base = y * stride
        for x in range(LINE_PIXELS):
            if pixels[x, y] < 128:
                data[base + (x >> 3)] |= 1 << (x & 7)
    return bytes(data)


def pack_4bpp(img: Image.Image) -> bytes:
    """Pack 4 bits per pixel, even pixel -> high nibble (matches MXW01)."""
    if img.width != LINE_PIXELS:
        img = img.resize((LINE_PIXELS, img.height))
    pixels = img.load()
    stride = LINE_PIXELS // 2
    data = bytearray(stride * img.height)
    for y in range(img.height):
        base = y * stride
        for x in range(LINE_PIXELS):
            nibble = (255 - pixels[x, y]) >> 4
            shift = 4 if (x & 1) == 0 else 0
            data[base + (x >> 1)] |= nibble << shift
    return bytes(data)
