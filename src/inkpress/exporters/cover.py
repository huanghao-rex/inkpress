"""Minimal editorial cover image generator (used when no custom cover is provided)."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from inkpress.config import BookConfig

FONT_CANDIDATES_BOLD = [
    Path.home() / "Library/Fonts/NotoSerifCJKsc-Bold.otf",
    Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"),
    Path("/System/Library/Fonts/STHeiti Medium.ttc"),
]

FONT_CANDIDATES_REGULAR = [
    Path.home() / "Library/Fonts/NotoSerifCJKsc-Regular.otf",
    Path.home() / "Library/Fonts/LXGWWenKai-Regular.ttf",
    Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"),
    Path("/System/Library/Fonts/STHeiti Light.ttc"),
]


def _load_font(candidates: list[Path], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in candidates:
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap_cjk(text: str, max_chars: int) -> list[str]:
    if not text:
        return []
    lines: list[str] = []
    cur = ""
    for ch in text:
        cur += ch
        if len(cur) >= max_chars:
            lines.append(cur)
            cur = ""
    if cur:
        lines.append(cur)
    return lines


def ensure_cover_image(config: BookConfig, out_dir: Path) -> Path:
    if config.cover:
        candidate = (config.root / config.cover).resolve()
        if candidate.is_file():
            return candidate

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{config.slug}-cover.png"

    w, h = 1200, 1800
    img = Image.new("RGB", (w, h), color="#F7F4EE")
    draw = ImageDraw.Draw(img)

    # Subtle frame border
    draw.rectangle([72, 72, w - 72, h - 72], outline="#DDD6C8", width=2)
    # Editorial vermilion accent bar
    draw.rectangle([140, 290, 320, 302], fill="#9E2A2B")

    title_font = _load_font(FONT_CANDIDATES_BOLD, 108)
    sub_font = _load_font(FONT_CANDIDATES_REGULAR, 44)
    meta_font = _load_font(FONT_CANDIDATES_REGULAR, 36)

    y = 360
    for line in _wrap_cjk(config.title, 8):
        draw.text((140, y), line, fill="#1C1B19", font=title_font)
        y += 136

    if config.subtitle:
        y += 30
        for line in _wrap_cjk(config.subtitle, 19):
            draw.text((140, y), line, fill="#4E4A44", font=sub_font)
            y += 64

    draw.text((140, h - 360), f"{config.author} 著", fill="#2A2825", font=sub_font)
    footer_parts = [p for p in (config.publisher, config.version, config.date) if p]
    if footer_parts:
        draw.text((140, h - 220), " · ".join(footer_parts), fill="#736D65", font=meta_font)

    img.save(out_path, format="PNG")
    return out_path
