"""Publication-grade Typst vector cover engine, two-stage artwork compositor, share cards, and contact sheet."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from inkpress.config import BookConfig
from inkpress.font_presets import render_typst_fonts_module
from inkpress.fonts import default_font_cache_dir, typst_font_args


def _pillow_font_candidates(bold: bool) -> list[Path]:
    cache = default_font_cache_dir()
    if bold:
        return [
            cache / "NotoSerifCJKsc-Bold.otf",
            cache / "NotoSansCJKsc-Bold.otf",
            Path.home() / "Library/Fonts/NotoSerifCJKsc-Bold.otf",
            Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"),
        ]
    return [
        cache / "NotoSerifCJKsc-Regular.otf",
        cache / "LXGWWenKaiLite-Regular.ttf",
        Path.home() / "Library/Fonts/NotoSerifCJKsc-Regular.otf",
        Path.home() / "Library/Fonts/LXGWWenKaiLite-Regular.ttf",
        Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"),
    ]


FONT_CANDIDATES_BOLD = _pillow_font_candidates(bold=True)
FONT_CANDIDATES_REGULAR = _pillow_font_candidates(bold=False)

STYLE_PALETTES: dict[str, dict[str, str]] = {
    "editorial": {
        "bg": "#F6F2EA",
        "surface": "#EFE9DD",
        "ink": "#1C1B19",
        "muted": "#5C564E",
        "accent": "#9E2A2B",
        "rule": "#D5CCBE",
    },
    "swiss-grid": {
        "bg": "#F8F9FA",
        "surface": "#EEF2F7",
        "ink": "#0F172A",
        "muted": "#475569",
        "accent": "#1E3A8A",
        "rule": "#CBD5E1",
    },
    "bold-nonfiction": {
        "bg": "#181A1F",
        "surface": "#23262E",
        "ink": "#F8FAFC",
        "muted": "#CBD5E1",
        "accent": "#D97706",
        "rule": "#383D49",
    },
}

# Restrained rice-paper museum accents matching huanghao.ink series
SERIES_ACCENTS: dict[str, str] = {
    "learning": "#2F5D50",    # 墨绿 · 学习与成长
    "admissions": "#9E2A2B",  # 朱砂 · 升学与志愿
    "practice": "#1E3A8A",    # 深靛蓝 · AI 与实践
    "decisions": "#8C5A2B",   # 暖赭石 · 家庭与选择
}

SERIES_LABELS: dict[str, str] = {
    "learning": "学习与成长",
    "admissions": "升学与志愿",
    "practice": "AI 与实践",
    "decisions": "家庭与选择",
}

COVER_TARGET_SIZE = (1600, 2400)
COVER_WEBP_SIZE = (1200, 1800)
SHARE_CARD_SIZE = (1200, 630)


def typst_escape(value: str) -> str:
    """Escape a Python string for safe embedding inside a Typst string literal."""
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "")
        .replace("\n", "\\n")
    )


def get_style_palette(style: str, *, series: str = "") -> dict[str, str]:
    pal = dict(STYLE_PALETTES.get(style, STYLE_PALETTES["editorial"]))
    if series and series in SERIES_ACCENTS:
        pal["accent"] = SERIES_ACCENTS[series]
    return pal


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _srgb_channel_linear(v: float) -> float:
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


def _relative_luminance_rgb(r: float, g: float, b: float) -> float:
    rl = _srgb_channel_linear(max(0.0, min(1.0, r / 255.0)))
    gl = _srgb_channel_linear(max(0.0, min(1.0, g / 255.0)))
    bl = _srgb_channel_linear(max(0.0, min(1.0, b / 255.0)))
    return 0.2126 * rl + 0.7152 * gl + 0.0722 * bl


def _wcag_contrast(l1: float, l2: float) -> float:
    hi, lo = max(l1, l2), min(l1, l2)
    return round((hi + 0.05) / (lo + 0.05), 2)


def _region_avg_luminance(img: Image.Image, box: tuple[int, int, int, int]) -> float:
    crop = img.crop(box).resize((48, 48), Image.Resampling.BILINEAR).convert("RGB")
    pixels = list(getattr(crop, "get_flattened_data", crop.getdata)())
    if not pixels:
        return 0.5
    total = sum(_relative_luminance_rgb(r, g, b) for r, g, b in pixels)
    return total / len(pixels)


def analyze_artwork_luminance(
    image_path: Path,
    *,
    scrim_mode: str = "auto",
) -> dict[str, Any]:
    """Sample top 40% (title) & bottom 20% (author) relative luminance and select WCAG >= 4.5:1 ink + scrim."""
    with Image.open(image_path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        top_lum = _region_avg_luminance(rgb, (0, 0, w, max(1, int(h * 0.40))))
        bottom_lum = _region_avg_luminance(rgb, (0, max(0, int(h * 0.80)), w, h))

    # Decide scrim polarity
    if scrim_mode == "light":
        effective_scrim = "light"
    elif scrim_mode == "dark":
        effective_scrim = "dark"
    elif scrim_mode == "none":
        effective_scrim = "none"
    else:
        effective_scrim = "light" if top_lum >= 0.42 else "dark"

    if effective_scrim == "light":
        ink_hex, muted_hex = "#1C1B19", "#4A453E"
        ink_lum = _relative_luminance_rgb(*_hex_to_rgb(ink_hex))
        # Blend soft rice-paper veil (alpha 0.72 over artwork)
        effective_bg_lum = top_lum * 0.28 + _relative_luminance_rgb(246, 242, 234) * 0.72
        contrast = _wcag_contrast(effective_bg_lum, ink_lum)
    elif effective_scrim == "dark":
        ink_hex, muted_hex = "#FAF7F2", "#DED8CE"
        ink_lum = _relative_luminance_rgb(*_hex_to_rgb(ink_hex))
        # Blend soft charcoal veil (alpha 0.68 over artwork)
        effective_bg_lum = top_lum * 0.32 + _relative_luminance_rgb(24, 26, 31) * 0.68
        contrast = _wcag_contrast(effective_bg_lum, ink_lum)
    else:
        ink_hex, muted_hex = ("#1C1B19", "#4A453E") if top_lum >= 0.42 else ("#FAF7F2", "#DED8CE")
        ink_lum = _relative_luminance_rgb(*_hex_to_rgb(ink_hex))
        contrast = _wcag_contrast(top_lum, ink_lum)

    return {
        "top_luminance": round(top_lum, 4),
        "bottom_luminance": round(bottom_lum, 4),
        "scrim_mode": effective_scrim,
        "ink": ink_hex,
        "muted": muted_hex,
        "estimated_contrast": contrast,
    }


def compute_cover_sha256(config: BookConfig) -> str:
    """Deterministic SHA-256 over all cover-affecting metadata and source artwork/cover bytes."""
    payload: dict[str, Any] = {
        "title": config.title,
        "subtitle": config.subtitle,
        "author": config.author,
        "publisher": config.publisher,
        "version": config.version,
        "date": config.date,
        "cover_style": config.cover_style,
        "cover_tagline": config.cover_tagline,
        "cover_title_lines": list(config.cover_title_lines),
        "cover_scrim": config.cover_scrim,
        "series": config.series,
        "binding": config.binding,
        "cover_pattern": config.cover_pattern,
        "spine_orientation": config.spine_orientation,
        "cover_file_sha256": "",
        "artwork_file_sha256": "",
    }
    if config.cover:
        cpath = (config.root / config.cover).resolve()
        if cpath.is_file():
            payload["cover_file_sha256"] = hashlib.sha256(cpath.read_bytes()).hexdigest()
    if config.cover_artwork:
        apath = (config.root / config.cover_artwork).resolve()
        if apath.is_file():
            payload["artwork_file_sha256"] = hashlib.sha256(apath.read_bytes()).hexdigest()

    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _format_title_typst(config: BookConfig) -> str:
    """Render title with optional semantic line breaks while keeping uniform size & weight."""
    if config.cover_title_lines:
        clean_lines = [typst_escape(line.strip()) for line in config.cover_title_lines if line.strip()]
        if clean_lines:
            return " #linebreak() ".join(clean_lines)
    return typst_escape(config.title)


def _build_pattern_typst(
    config: BookConfig,
    pal: dict[str, str],
    *,
    width_mm: float,
    height_mm: float,
    scale: float,
) -> str:
    """Minimal vector background motif (opacity <= 8%) with deterministic seed from slug:title."""
    pattern = config.cover_pattern
    if pattern == "none":
        return ""

    seed_bytes = hashlib.sha256(f"{config.slug}:{config.title}".encode("utf-8")).digest()
    offset_mm = round((seed_bytes[0] % 9) * 0.6 * scale, 2)
    # 7% alpha hex suffix ("12" / 255 ≈ 7.1%, strictly <= 8%)
    accent_faint = f'{pal["accent"]}12'
    ink_faint = f'{pal["ink"]}10'

    if pattern == "architectural-grid":
        gx1 = round(width_mm * 0.382 + offset_mm, 2)
        gx2 = round(width_mm * 0.618, 2)
        gy1 = round(height_mm * 0.382, 2)
        gy2 = round(height_mm * 0.618 + offset_mm, 2)
        return f"""
  // Minimal architectural golden-ratio grid (<= 7% opacity)
  #place(top + left)[#line(start: ({gx1:.2f}mm, 0mm), end: ({gx1:.2f}mm, {height_mm:.2f}mm), stroke: 0.4pt + rgb("{ink_faint}"))]
  #place(top + left)[#line(start: ({gx2:.2f}mm, 0mm), end: ({gx2:.2f}mm, {height_mm:.2f}mm), stroke: 0.4pt + rgb("{accent_faint}"))]
  #place(top + left)[#line(start: (0mm, {gy1:.2f}mm), end: ({width_mm:.2f}mm, {gy1:.2f}mm), stroke: 0.4pt + rgb("{ink_faint}"))]
  #place(top + left)[#line(start: (0mm, {gy2:.2f}mm), end: ({width_mm:.2f}mm, {gy2:.2f}mm), stroke: 0.4pt + rgb("{accent_faint}"))]
"""

    if pattern == "seal-frame":
        inset1 = round(6.5 * scale, 2)
        inset2 = round(9.5 * scale, 2)
        corner = round(6.0 * scale, 2)
        return f"""
  // Traditional rice-paper double hairline seal frame (<= 7% opacity)
  #place(top + left, dx: {inset1:.2f}mm, dy: {inset1:.2f}mm)[
    #rect(width: {width_mm - 2 * inset1:.2f}mm, height: {height_mm - 2 * inset1:.2f}mm, stroke: 0.45pt + rgb("{accent_faint}"), fill: none)
  ]
  #place(top + left, dx: {inset2:.2f}mm, dy: {inset2:.2f}mm)[
    #rect(width: {width_mm - 2 * inset2:.2f}mm, height: {height_mm - 2 * inset2:.2f}mm, stroke: 0.35pt + rgb("{ink_faint}"), fill: none)
  ]
  #place(bottom + right, dx: -{inset2 + 2.0:.2f}mm, dy: -{inset2 + 2.0:.2f}mm)[
    #rect(width: {corner:.2f}mm, height: {corner:.2f}mm, stroke: 0.5pt + rgb("{accent_faint}"), fill: none)
  ]
"""

    # Default: "series-motif"
    col_step = round((18.0 + (seed_bytes[1] % 5) * 1.5) * scale, 2)
    seal_x = round((14.0 + (seed_bytes[2] % 4) * 1.2) * scale, 2)
    seal_size = round(9.0 * scale, 2)
    return f"""
  // Restrained series shelf motif + micro seal frame (<= 7% opacity)
  #place(top + left)[#line(start: ({col_step:.2f}mm, 0mm), end: ({col_step:.2f}mm, {height_mm:.2f}mm), stroke: 0.4pt + rgb("{accent_faint}"))]
  #place(top + left)[#line(start: ({width_mm - col_step:.2f}mm, 0mm), end: ({width_mm - col_step:.2f}mm, {height_mm:.2f}mm), stroke: 0.4pt + rgb("{accent_faint}"))]
  #place(top + left)[#line(start: (0mm, {height_mm * 0.72 + offset_mm:.2f}mm), end: ({width_mm:.2f}mm, {height_mm * 0.72 + offset_mm:.2f}mm), stroke: 0.4pt + rgb("{ink_faint}"))]
  #place(bottom + right, dx: -{seal_x:.2f}mm, dy: -{seal_x:.2f}mm)[
    #rect(width: {seal_size:.2f}mm, height: {seal_size:.2f}mm, stroke: 0.5pt + rgb("{accent_faint}"), fill: none)
  ]
"""


def build_front_cover_panel_typst(
    config: BookConfig,
    *,
    width_mm: float = 150.0,
    height_mm: float = 225.0,
    bleed_top: float = 0.0,
    bleed_right: float = 0.0,
    bleed_bottom: float = 0.0,
    hinge_left_mm: float = 0.0,
    artwork_rel: str = "",
    artwork_analysis: dict[str, Any] | None = None,
) -> str:
    """Return a self-contained Typst `box(...)` expression for the front cover panel.

    Supports:
    - Full-bleed extension (`bleed_top`, `bleed_right`, `bleed_bottom`) for print cover wraps
    - Two-stage compositing (`artwork_rel` + WCAG-aware soft gradient scrim + real CJK fonts)
    - Uniform-weight semantic title breaks (`cover_title_lines`)
    - Series 4-color accents (`series`) & restrained vector patterns (`cover_pattern`)
    """
    style = config.cover_style if config.cover_style in STYLE_PALETTES else "editorial"
    pal = get_style_palette(style, series=config.series)

    box_w = width_mm + bleed_right
    box_h = height_mm + bleed_top + bleed_bottom
    scale = width_mm / 150.0

    title_typst = _format_title_typst(config)
    subtitle_esc = typst_escape(config.subtitle)
    author_esc = typst_escape(config.author)
    publisher_esc = typst_escape(config.publisher)
    tagline_esc = typst_escape(config.cover_tagline)

    meta_parts = [p for p in (config.publisher, config.version, config.date) if p]
    meta_esc = typst_escape(" · ".join(meta_parts))

    # Scale title size gently by longest line or total title length
    effective_len = (
        max(len(ln.strip()) for ln in config.cover_title_lines if ln.strip())
        if config.cover_title_lines
        else len(config.title)
    )
    base_title_pt = 30.0 if effective_len <= 8 else (25.5 if effective_len <= 14 else 21.5)
    title_pt = round(base_title_pt * scale, 1)
    sub_pt = round(12.2 * scale, 1)
    author_pt = round(11.5 * scale, 1)
    meta_pt = round(8.6 * scale, 1)
    tag_pt = round(9.2 * scale, 1)

    # Extra safe inset from spine hinge on the left + bleed offsets on top/right/bottom
    pad_l_base = max(14.0 * scale, hinge_left_mm + 8.0 * scale)

    # Two-stage mode: textless artwork full-bleed + soft feathered gradient scrim + real Typst fonts
    if artwork_rel:
        analysis = artwork_analysis or {
            "scrim_mode": "light" if config.cover_scrim != "dark" else "dark",
            "ink": "#1C1B19" if config.cover_scrim != "dark" else "#FAF7F2",
            "muted": "#4A453E" if config.cover_scrim != "dark" else "#DED8CE",
        }
        ink_hex = analysis["ink"]
        muted_hex = analysis["muted"]
        scrim_mode = analysis["scrim_mode"]

        if scrim_mode == "light":
            top_scrim = f"""
  #place(top + left)[
    #rect(
      width: {box_w:.2f}mm,
      height: {box_h * 0.56:.2f}mm,
      fill: gradient.linear(
        rgb(246, 242, 234, 212),
        rgb(246, 242, 234, 155),
        rgb(246, 242, 234, 0),
        angle: 90deg,
      ),
    )
  ]
  #place(bottom + left)[
    #rect(
      width: {box_w:.2f}mm,
      height: {box_h * 0.28:.2f}mm,
      fill: gradient.linear(
        rgb(246, 242, 234, 0),
        rgb(246, 242, 234, 196),
        angle: 90deg,
      ),
    )
  ]
"""
        elif scrim_mode == "dark":
            top_scrim = f"""
  #place(top + left)[
    #rect(
      width: {box_w:.2f}mm,
      height: {box_h * 0.56:.2f}mm,
      fill: gradient.linear(
        rgb(20, 22, 28, 208),
        rgb(20, 22, 28, 145),
        rgb(20, 22, 28, 0),
        angle: 90deg,
      ),
    )
  ]
  #place(bottom + left)[
    #rect(
      width: {box_w:.2f}mm,
      height: {box_h * 0.28:.2f}mm,
      fill: gradient.linear(
        rgb(20, 22, 28, 0),
        rgb(20, 22, 28, 192),
        angle: 90deg,
      ),
    )
  ]
"""
        else:
            top_scrim = ""

        series_badge = SERIES_LABELS.get(config.series, "")
        series_typst = (
            f'#text(font: sans-fonts, size: {8.0 * scale:.1f}pt, weight: "semibold", fill: rgb("{pal["accent"]}"), tracking: 0.12em)[{typst_escape(series_badge)}]\n    #v({5 * scale:.2f}mm)'
            if series_badge
            else ""
        )

        return f"""
box(width: {box_w:.2f}mm, height: {box_h:.2f}mm, fill: rgb("{pal['bg']}"), clip: true)[
  #place(top + left)[
    #image("{typst_escape(artwork_rel)}", width: {box_w:.2f}mm, height: {box_h:.2f}mm, fit: "cover")
  ]
{top_scrim}
  #pad(
    left: {pad_l_base + 2 * scale:.2f}mm,
    right: {16 * scale + bleed_right:.2f}mm,
    top: {24 * scale + bleed_top:.2f}mm,
    bottom: {16 * scale + bleed_bottom:.2f}mm,
  )[
    #set par(first-line-indent: 0pt, justify: false)
    #rect(width: {20 * scale:.2f}mm, height: {2.4 * scale:.1f}pt, fill: rgb("{pal['accent']}"))
    #v({6 * scale:.2f}mm)
    {series_typst}
    #text(font: serif-fonts, weight: "bold", size: {title_pt}pt, fill: rgb("{ink_hex}"), tracking: 0.03em)[
      #par(leading: 0.50em)[{title_typst}]
    ]
    #if "{subtitle_esc}" != "" [
      #v({6 * scale:.2f}mm)
      #text(font: kai-fonts, size: {sub_pt}pt, fill: rgb("{muted_hex}"))[
        #par(leading: 0.66em)[{subtitle_esc}]
      ]
    ]
    #if "{tagline_esc}" != "" [
      #v({8 * scale:.2f}mm)
      #text(font: sans-fonts, size: {tag_pt}pt, fill: rgb("{ink_hex}"))[{tagline_esc}]
    ]
    #v(1fr)
    #text(font: sans-fonts, weight: "semibold", size: {author_pt}pt, fill: rgb("{ink_hex}"))[{author_esc} 著]
    #if "{meta_esc}" != "" [
      #v({2.5 * scale:.2f}mm)
      #text(font: sans-fonts, size: {meta_pt}pt, fill: rgb("{muted_hex}"))[{meta_esc}]
    ]
  ]
]
"""

    pattern_typst = _build_pattern_typst(config, pal, width_mm=box_w, height_mm=box_h, scale=scale)

    if style == "swiss-grid":
        badge_text = typst_escape(
            SERIES_LABELS.get(config.series)
            or " · ".join([p for p in (config.version, config.date) if p])
            or "OPEN EDITION"
        )
        return f"""
box(width: {box_w:.2f}mm, height: {box_h:.2f}mm, fill: rgb("{pal['bg']}"), clip: true)[
{pattern_typst}
  // Bleed-aware geometric header block + golden-ratio grid rules
  #place(top + left)[
    #rect(width: {width_mm * 0.24:.2f}mm, height: {height_mm * 0.085 + bleed_top:.2f}mm, fill: rgb("{pal['accent']}"))
  ]
  #place(top + left, dx: {width_mm * 0.24:.2f}mm, dy: 0mm)[
    #line(start: (0mm, 0mm), end: (0mm, {box_h:.2f}mm), stroke: 0.45pt + rgb("{pal['rule']}"))
  ]
  #place(top + left, dx: 0mm, dy: {bleed_top + height_mm * 0.618:.2f}mm)[
    #line(start: (0mm, 0mm), end: ({box_w:.2f}mm, 0mm), stroke: 0.5pt + rgb("{pal['rule']}"))
  ]
  #place(top + right, dx: -{12 * scale + bleed_right:.2f}mm, dy: {11 * scale + bleed_top:.2f}mm)[
    #box(
      inset: (x: {6 * scale:.1f}pt, y: {3.5 * scale:.1f}pt),
      stroke: 0.75pt + rgb("{pal['accent']}"),
      radius: 1.5pt,
    )[
      #text(font: sans-fonts, size: {7.8 * scale:.1f}pt, weight: "semibold", fill: rgb("{pal['accent']}"), tracking: 0.06em)[{badge_text}]
    ]
  ]

  #pad(
    left: {pad_l_base:.2f}mm,
    right: {14 * scale + bleed_right:.2f}mm,
    top: {34 * scale + bleed_top:.2f}mm,
    bottom: {15 * scale + bleed_bottom:.2f}mm,
  )[
    #set par(first-line-indent: 0pt, justify: false)
    #rect(width: {18 * scale:.2f}mm, height: {2.4 * scale:.1f}pt, fill: rgb("{pal['accent']}"))
    #v({8 * scale:.2f}mm)
    #text(font: sans-fonts, weight: "bold", size: {title_pt}pt, fill: rgb("{pal['ink']}"), tracking: 0.01em)[
      #par(leading: 0.48em)[{title_typst}]
    ]
    #if "{subtitle_esc}" != "" [
      #v({6 * scale:.2f}mm)
      #text(font: sans-fonts, size: {sub_pt}pt, fill: rgb("{pal['muted']}"))[
        #par(leading: 0.65em)[{subtitle_esc}]
      ]
    ]
    #if "{tagline_esc}" != "" [
      #v({10 * scale:.2f}mm)
      #block(
        width: 100%,
        inset: (left: {8 * scale:.1f}pt, y: {4.5 * scale:.1f}pt, right: {6 * scale:.1f}pt),
        stroke: (left: {2.2 * scale:.1f}pt + rgb("{pal['accent']}")),
        fill: rgb("{pal['surface']}"),
      )[
        #text(font: sans-fonts, size: {tag_pt}pt, fill: rgb("{pal['ink']}"))[{tagline_esc}]
      ]
    ]
    #v(1fr)
    #line(length: 100%, stroke: 0.6pt + rgb("{pal['accent']}"))
    #v({5.5 * scale:.2f}mm)
    #grid(
      columns: (1fr, auto),
      align: (left + bottom, right + bottom),
      [
        #text(font: sans-fonts, weight: "semibold", size: {author_pt}pt, fill: rgb("{pal['ink']}"))[{author_esc} 著]
        #if "{publisher_esc}" != "" [
          #linebreak()
          #text(font: sans-fonts, size: {meta_pt}pt, fill: rgb("{pal['muted']}"))[{publisher_esc}]
        ]
      ],
      [
        #text(font: sans-fonts, size: {7.5 * scale:.1f}pt, fill: rgb("{pal['muted']}"))[INKPRESS]
      ],
    )
  ]
]
"""

    if style == "bold-nonfiction":
        return f"""
box(width: {box_w:.2f}mm, height: {box_h:.2f}mm, fill: rgb("{pal['bg']}"), clip: true)[
{pattern_typst}
  // Bleed-aware top accent anchor bar
  #place(top + left)[
    #rect(width: {box_w:.2f}mm, height: {4.2 * scale + bleed_top:.2f}mm, fill: rgb("{pal['accent']}"))
  ]
  #pad(
    left: {pad_l_base:.2f}mm,
    right: {14 * scale + bleed_right:.2f}mm,
    top: {22 * scale + bleed_top:.2f}mm,
    bottom: {14 * scale + bleed_bottom:.2f}mm,
  )[
    #set par(first-line-indent: 0pt, justify: false)
    #text(font: sans-fonts, size: {8.2 * scale:.1f}pt, weight: "semibold", fill: rgb("{pal['accent']}"), tracking: 0.14em)[
      {typst_escape(SERIES_LABELS.get(config.series) or (config.publisher.upper() if config.publisher else "NONFICTION"))}
    ]
    #v({10 * scale:.2f}mm)
    #text(font: sans-fonts, weight: "bold", size: {round(title_pt * 1.12, 1)}pt, fill: rgb("{pal['ink']}"), tracking: 0.02em)[
      #par(leading: 0.44em)[{title_typst}]
    ]
    #v({7 * scale:.2f}mm)
    #rect(width: {24 * scale:.2f}mm, height: {2.8 * scale:.1f}pt, fill: rgb("{pal['accent']}"))
    #if "{subtitle_esc}" != "" [
      #v({7 * scale:.2f}mm)
      #text(font: serif-fonts, size: {sub_pt}pt, fill: rgb("{pal['muted']}"))[
        #par(leading: 0.65em)[{subtitle_esc}]
      ]
    ]
    #v(1fr)
    #if "{tagline_esc}" != "" [
      #block(
        width: 100%,
        inset: (x: {9 * scale:.1f}pt, y: {7 * scale:.1f}pt),
        fill: rgb("{pal['accent']}"),
        radius: 1.5pt,
      )[
        #text(font: sans-fonts, weight: "bold", size: {tag_pt}pt, fill: rgb("{pal['bg']}"))[
          #par(leading: 0.55em)[{tagline_esc}]
        ]
      ]
      #v({8 * scale:.2f}mm)
    ] else [
      #line(length: 100%, stroke: 0.6pt + rgb("{pal['rule']}"))
      #v({6 * scale:.2f}mm)
    ]
    #text(font: sans-fonts, weight: "semibold", size: {author_pt}pt, fill: rgb("{pal['ink']}"))[{author_esc} 著]
    #if "{meta_esc}" != "" [
      #v({2.5 * scale:.2f}mm)
      #text(font: sans-fonts, size: {meta_pt}pt, fill: rgb("{pal['muted']}"))[{meta_esc}]
    ]
  ]
]
"""

    # Default: "editorial" — Warm rice-paper + fine border + series/vermilion accent
    frame_dx = round(max(8.5 * scale, hinge_left_mm + 3.0 * scale), 2)
    frame_w = round(width_mm - frame_dx - 8.5 * scale, 2)
    return f"""
box(width: {box_w:.2f}mm, height: {box_h:.2f}mm, fill: rgb("{pal['bg']}"), clip: true)[
{pattern_typst}
  // Outer fine frame border strictly inside trim area
  #place(top + left, dx: {frame_dx:.2f}mm, dy: {8.5 * scale + bleed_top:.2f}mm)[
    #rect(
      width: {frame_w:.2f}mm,
      height: {height_mm - 17 * scale:.2f}mm,
      stroke: 0.6pt + rgb("{pal['rule']}"),
      fill: none,
    )
  ]
  #pad(
    left: {max(17 * scale, hinge_left_mm + 10 * scale):.2f}mm,
    right: {17 * scale + bleed_right:.2f}mm,
    top: {26 * scale + bleed_top:.2f}mm,
    bottom: {18 * scale + bleed_bottom:.2f}mm,
  )[
    #set par(first-line-indent: 0pt, justify: false)
    #rect(width: {24 * scale:.2f}mm, height: {2.4 * scale:.1f}pt, fill: rgb("{pal['accent']}"))
    #v({9 * scale:.2f}mm)
    #text(font: serif-fonts, weight: "bold", size: {title_pt}pt, fill: rgb("{pal['ink']}"), tracking: 0.04em)[
      #par(leading: 0.52em)[{title_typst}]
    ]
    #if "{subtitle_esc}" != "" [
      #v({6.5 * scale:.2f}mm)
      #text(font: kai-fonts, size: {sub_pt}pt, fill: rgb("{pal['muted']}"))[
        #par(leading: 0.68em)[{subtitle_esc}]
      ]
    ]
    #if "{tagline_esc}" != "" [
      #v({10 * scale:.2f}mm)
      #block(
        width: 100%,
        inset: (left: {8 * scale:.1f}pt, y: {4.5 * scale:.1f}pt, right: {6 * scale:.1f}pt),
        stroke: (left: {1.6 * scale:.1f}pt + rgb("{pal['accent']}")),
        fill: rgb("{pal['surface']}"),
      )[
        #text(font: kai-fonts, size: {tag_pt}pt, fill: rgb("{pal['ink']}"))[{tagline_esc}]
      ]
    ]
    #v(1fr)
    #line(length: {18 * scale:.2f}mm, stroke: 0.6pt + rgb("{pal['rule']}"))
    #v({5 * scale:.2f}mm)
    #text(font: sans-fonts, weight: "medium", size: {author_pt}pt, fill: rgb("{pal['ink']}"))[{author_esc} 著]
    #if "{meta_esc}" != "" [
      #v({3 * scale:.2f}mm)
      #text(font: sans-fonts, size: {meta_pt}pt, fill: rgb("{pal['muted']}"))[{meta_esc}]
    ]
  ]
]
"""


def render_standalone_cover_typst(
    config: BookConfig,
    *,
    artwork_rel: str = "",
    artwork_analysis: dict[str, Any] | None = None,
) -> str:
    """Build a complete 2:3 vertical Typst source (150mm x 225mm) for PNG compilation."""
    panel = build_front_cover_panel_typst(
        config,
        width_mm=150.0,
        height_mm=225.0,
        artwork_rel=artwork_rel,
        artwork_analysis=artwork_analysis,
    )
    fonts_block = render_typst_fonts_module(config.effective_font_preset)
    return f"""// Auto-generated by Inkpress (墨印) v0.5 cover engine
{fonts_block}
#set page(width: 150mm, height: 225mm, margin: 0pt, header: none, footer: none)
#set text(lang: "zh", region: "cn", cjk-latin-spacing: auto)

#{panel.strip()}
"""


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


def _normalize_to_rgb_png(
    src_path: Path,
    *,
    target_size: tuple[int, int] | None = COVER_TARGET_SIZE,
    bg_hex: str = "#F6F2EA",
) -> tuple[int, int]:
    """Flatten any alpha channel onto bg_hex, enforce exact pixel size, and save pure RGB PNG."""
    with Image.open(src_path) as im:
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, color=_hex_to_rgb(bg_hex))
            canvas.paste(rgba, mask=rgba.split()[-1])
            rgb = canvas
        else:
            rgb = im.convert("RGB")
        if target_size is not None and rgb.size != target_size:
            rgb = rgb.resize(target_size, Image.Resampling.LANCZOS)
        rgb.save(src_path, format="PNG", optimize=True)
        return rgb.size


def _export_cover_webp(src_png: Path, out_webp: Path, *, size: tuple[int, int] = COVER_WEBP_SIZE) -> Path:
    with Image.open(src_png) as im:
        rgb = im.convert("RGB")
        if rgb.size != size:
            rgb = rgb.resize(size, Image.Resampling.LANCZOS)
        rgb.save(out_webp, format="WEBP", quality=88, method=6)
    return out_webp


def _render_pillow_cover(
    config: BookConfig,
    out_path: Path,
    *,
    artwork_path: Path | None = None,
    artwork_analysis: dict[str, Any] | None = None,
    size: tuple[int, int] = (1200, 1800),
) -> Path:
    """Graceful fallback cover generator using Pillow (pure RGB PNG)."""
    pal = get_style_palette(config.cover_style, series=config.series)
    w, h = size

    if artwork_path is not None and artwork_path.is_file():
        with Image.open(artwork_path) as art:
            rgb_art = art.convert("RGB")
            # Cover-fit center crop
            src_ratio = rgb_art.width / max(1, rgb_art.height)
            dst_ratio = w / h
            if src_ratio > dst_ratio:
                new_w = int(rgb_art.height * dst_ratio)
                left = (rgb_art.width - new_w) // 2
                rgb_art = rgb_art.crop((left, 0, left + new_w, rgb_art.height))
            else:
                new_h = int(rgb_art.width / dst_ratio)
                top = (rgb_art.height - new_h) // 2
                rgb_art = rgb_art.crop((0, top, rgb_art.width, top + new_h))
            img = rgb_art.resize((w, h), Image.Resampling.LANCZOS)

        analysis = artwork_analysis or analyze_artwork_luminance(artwork_path, scrim_mode=config.cover_scrim)
        ink_color = analysis["ink"]
        muted_color = analysis["muted"]
        if analysis["scrim_mode"] in ("light", "dark"):
            veil_rgb = (246, 242, 234) if analysis["scrim_mode"] == "light" else (20, 22, 28)
            overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ov_draw = ImageDraw.Draw(overlay)
            top_h = int(h * 0.52)
            for y_pos in range(top_h):
                alpha = int(205 * (1.0 - y_pos / top_h) ** 1.35)
                ov_draw.line([(0, y_pos), (w, y_pos)], fill=(*veil_rgb, alpha))
            bot_h = int(h * 0.25)
            for idx in range(bot_h):
                alpha = int(190 * (idx / bot_h) ** 1.3)
                ov_draw.line([(0, h - bot_h + idx), (w, h - bot_h + idx)], fill=(*veil_rgb, alpha))
            img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    else:
        img = Image.new("RGB", (w, h), color=pal["bg"])
        ink_color = pal["ink"]
        muted_color = pal["muted"]

    draw = ImageDraw.Draw(img)
    sx = w / 1200.0
    sy = h / 1800.0

    if artwork_path is None:
        draw.rectangle([int(72 * sx), int(72 * sy), int(w - 72 * sx), int(h - 72 * sy)], outline=pal["rule"], width=2)
    draw.rectangle([int(140 * sx), int(290 * sy), int(320 * sx), int(304 * sy)], fill=pal["accent"])

    title_font = _load_font(FONT_CANDIDATES_BOLD, int(108 * sx))
    sub_font = _load_font(FONT_CANDIDATES_REGULAR, int(44 * sx))
    meta_font = _load_font(FONT_CANDIDATES_REGULAR, int(36 * sx))

    title_lines = (
        [ln.strip() for ln in config.cover_title_lines if ln.strip()]
        if config.cover_title_lines
        else _wrap_cjk(config.title, 8)
    )
    y = int(360 * sy)
    for line in title_lines:
        draw.text((int(140 * sx), y), line, fill=ink_color, font=title_font)
        y += int(136 * sy)

    if config.subtitle:
        y += int(30 * sy)
        for line in _wrap_cjk(config.subtitle, 19):
            draw.text((int(140 * sx), y), line, fill=muted_color, font=sub_font)
            y += int(64 * sy)

    if config.cover_tagline:
        y += int(40 * sy)
        for line in _wrap_cjk(config.cover_tagline, 22):
            draw.text((int(140 * sx), y), line, fill=pal["accent"], font=meta_font)
            y += int(52 * sy)

    draw.text((int(140 * sx), int(h - 360 * sy)), f"{config.author} 著", fill=ink_color, font=sub_font)
    footer_parts = [p for p in (config.publisher, config.version, config.date) if p]
    if footer_parts:
        draw.text((int(140 * sx), int(h - 220 * sy)), " · ".join(footer_parts), fill=muted_color, font=meta_font)

    img.save(out_path, format="PNG")
    return out_path


def _write_cover_meta(
    out_dir: Path,
    config: BookConfig,
    *,
    cover_png: Path,
    cover_webp: Path | None,
    size: tuple[int, int],
    mode: str,
    artwork_analysis: dict[str, Any] | None = None,
) -> Path:
    meta = {
        "slug": config.slug,
        "cover_sha256": compute_cover_sha256(config),
        "cover_png": cover_png.name,
        "cover_webp": cover_webp.name if cover_webp is not None else None,
        "width": size[0],
        "height": size[1],
        "color_mode": mode,
        "cover_style": config.cover_style,
        "series": config.series,
        "binding": config.binding,
        "cover_pattern": config.cover_pattern,
        "artwork_analysis": artwork_analysis,
    }
    meta_path = out_dir / "cover-meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return meta_path


def ensure_cover_image(config: BookConfig, out_dir: Path) -> Path:
    """Return custom cover if configured; else compile 2-stage artwork or Typst vector cover (exact 1600x2400 RGB)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pal = get_style_palette(config.cover_style, series=config.series)

    if config.cover:
        candidate = (config.root / config.cover).resolve()
        if candidate.is_file():
            webp_path = out_dir / f"{config.slug}-cover.webp"
            _export_cover_webp(candidate, webp_path)
            with Image.open(candidate) as im:
                sz = im.size
                cmode = im.mode
            _write_cover_meta(
                out_dir,
                config,
                cover_png=candidate,
                cover_webp=webp_path,
                size=sz,
                mode=cmode,
            )
            return candidate

    out_path = out_dir / f"{config.slug}-cover.png"
    webp_path = out_dir / f"{config.slug}-cover.webp"

    artwork_path: Path | None = None
    artwork_analysis: dict[str, Any] | None = None
    if config.cover_artwork:
        cand_art = (config.root / config.cover_artwork).resolve()
        if cand_art.is_file():
            artwork_path = cand_art
            artwork_analysis = analyze_artwork_luminance(cand_art, scrim_mode=config.cover_scrim)

    typst_bin = shutil.which("typst")
    if typst_bin:
        try:
            with tempfile.TemporaryDirectory(prefix="inkpress-cover-") as tmp_dir:
                tmp_root = Path(tmp_dir)
                artwork_rel = ""
                if artwork_path is not None:
                    art_dest = tmp_root / f"artwork{artwork_path.suffix.lower() or '.png'}"
                    shutil.copy2(artwork_path, art_dest)
                    artwork_rel = art_dest.name

                src_typ = tmp_root / "cover.typ"
                src_typ.write_text(
                    render_standalone_cover_typst(
                        config,
                        artwork_rel=artwork_rel,
                        artwork_analysis=artwork_analysis,
                    ),
                    encoding="utf-8",
                )
                cmd = [
                    typst_bin,
                    "compile",
                    *typst_font_args(config.root, ignore_system_fonts=True),
                    "--format",
                    "png",
                    "--ppi",
                    "271",
                    str(src_typ),
                    str(out_path),
                ]
                proc = subprocess.run(cmd, capture_output=True, text=True)
                if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0:
                    final_size = _normalize_to_rgb_png(out_path, target_size=COVER_TARGET_SIZE, bg_hex=pal["bg"])
                    _export_cover_webp(out_path, webp_path)
                    _write_cover_meta(
                        out_dir,
                        config,
                        cover_png=out_path,
                        cover_webp=webp_path,
                        size=final_size,
                        mode="RGB",
                        artwork_analysis=artwork_analysis,
                    )
                    return out_path
        except Exception:
            pass

    # Pillow fallback: 1600x2400 when two-stage artwork is explicitly used, 1200x1800 default (v0.4 compat)
    fb_size = COVER_TARGET_SIZE if artwork_path is not None else (1200, 1800)
    _render_pillow_cover(
        config,
        out_path,
        artwork_path=artwork_path,
        artwork_analysis=artwork_analysis,
        size=fb_size,
    )
    _export_cover_webp(out_path, webp_path)
    _write_cover_meta(
        out_dir,
        config,
        cover_png=out_path,
        cover_webp=webp_path,
        size=fb_size,
        mode="RGB",
        artwork_analysis=artwork_analysis,
    )
    return out_path


def export_share_card(
    config: BookConfig,
    cover_path: Path,
    out_dir: Path,
) -> dict[str, Path]:
    """Generate a 1200x630 horizontal editorial share card (PNG + WebP, pure RGB).

    Layout: Left 2:3 book cover with soft drop shadow + Right large title, tagline/subtitle, author & imprint.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    pal = get_style_palette(config.cover_style, series=config.series)
    w, h = SHARE_CARD_SIZE

    canvas = Image.new("RGBA", (w, h), color=(*_hex_to_rgb(pal["bg"]), 255))
    draw = ImageDraw.Draw(canvas)

    # Subtle outer frame + top accent stripe
    draw.rectangle([0, 0, w, 8], fill=(*_hex_to_rgb(pal["accent"]), 255))
    draw.rectangle([28, 28, w - 28, h - 28], outline=(*_hex_to_rgb(pal["rule"]), 255), width=2)

    # Left book cover with soft ambient shadow (320x480, exact 2:3)
    book_w, book_h = 316, 474
    book_x, book_y = 84, (h - book_h) // 2

    shadow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sh_draw = ImageDraw.Draw(shadow_layer)
    sh_draw.rectangle(
        [book_x + 12, book_y + 16, book_x + book_w + 18, book_y + book_h + 20],
        fill=(24, 24, 24, 72),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=14))
    canvas = Image.alpha_composite(canvas, shadow_layer)

    with Image.open(cover_path) as cov:
        cov_rgb = cov.convert("RGB").resize((book_w, book_h), Image.Resampling.LANCZOS).convert("RGBA")
        # Subtle spine crease on left edge of book
        crease = Image.new("RGBA", (book_w, book_h), (0, 0, 0, 0))
        cr_draw = ImageDraw.Draw(crease)
        for dx in range(14):
            alpha = int(42 * (1.0 - dx / 14.0))
            cr_draw.line([(dx, 0), (dx, book_h)], fill=(0, 0, 0, alpha))
        cov_rgb = Image.alpha_composite(cov_rgb, crease)
        canvas.paste(cov_rgb, (book_x, book_y))

    draw = ImageDraw.Draw(canvas)
    draw.rectangle([book_x, book_y, book_x + book_w, book_y + book_h], outline=(*_hex_to_rgb(pal["rule"]), 255), width=1)

    # Right editorial typography column
    rx = book_x + book_w + 68
    ry = 112

    series_label = SERIES_LABELS.get(config.series, "")
    eyebrow_text = series_label or config.publisher or "INKPRESS OPEN BOOKS"
    eyebrow_font = _load_font(FONT_CANDIDATES_REGULAR, 24)
    title_font = _load_font(FONT_CANDIDATES_BOLD, 56 if len(config.title) <= 10 else 46)
    sub_font = _load_font(FONT_CANDIDATES_REGULAR, 28)
    meta_font = _load_font(FONT_CANDIDATES_REGULAR, 24)

    draw.rectangle([rx, ry, rx + 56, ry + 5], fill=(*_hex_to_rgb(pal["accent"]), 255))
    ry += 22
    draw.text((rx, ry), eyebrow_text, fill=(*_hex_to_rgb(pal["accent"]), 255), font=eyebrow_font)
    ry += 44

    for line in _wrap_cjk(config.title, 11)[:2]:
        draw.text((rx, ry), line, fill=(*_hex_to_rgb(pal["ink"]), 255), font=title_font)
        ry += 68

    blurb_line = config.cover_tagline or config.subtitle
    if blurb_line:
        ry += 14
        for line in _wrap_cjk(blurb_line, 21)[:2]:
            draw.text((rx, ry), line, fill=(*_hex_to_rgb(pal["muted"]), 255), font=sub_font)
            ry += 40

    # Bottom imprint bar in right column
    imprint_y = h - 118
    draw.line([(rx, imprint_y - 20), (w - 72, imprint_y - 20)], fill=(*_hex_to_rgb(pal["rule"]), 255), width=1)
    site_host = config.site_base_url.replace("https://", "").replace("http://", "").strip("/") or config.publisher
    footer_line = f"{config.author} 著 · {site_host}"
    draw.text((rx, imprint_y), footer_line, fill=(*_hex_to_rgb(pal["ink"]), 255), font=meta_font)

    rgb_out = canvas.convert("RGB")
    png_path = out_dir / f"{config.slug}-share.png"
    webp_path = out_dir / f"{config.slug}-share.webp"
    rgb_out.save(png_path, format="PNG", optimize=True)
    rgb_out.save(webp_path, format="WEBP", quality=88, method=6)
    return {"png": png_path, "webp": webp_path}


def _paste_contained(canvas: Image.Image, img: Image.Image, box: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = box
    bw, bh = x1 - x0, y1 - y0
    ratio = min(bw / max(1, img.width), bh / max(1, img.height))
    nw, nh = max(1, int(img.width * ratio)), max(1, int(img.height * ratio))
    resized = img.convert("RGB").resize((nw, nh), Image.Resampling.LANCZOS)
    px = x0 + (bw - nw) // 2
    py = y0 + (bh - nh) // 2
    canvas.paste(resized, (px, py))


def build_cover_contact_sheet(
    config: BookConfig,
    out_dir: Path,
    *,
    cover_path: Path,
    share_path: Path | None = None,
    wrap_preview_path: Path | None = None,
    wrap_meta: dict[str, Any] | None = None,
) -> Path:
    """Assemble a 4-panel visual inspection contact sheet (`contact-sheet.png`, pure RGB)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    w, h = 1800, 1260
    sheet = Image.new("RGB", (w, h), color=(244, 241, 235))
    draw = ImageDraw.Draw(sheet)

    label_font = _load_font(FONT_CANDIDATES_BOLD, 22)
    meta_font = _load_font(FONT_CANDIDATES_REGULAR, 20)

    panels = [
        ("1. 电子书高清封面 (2:3)", (36, 36, 882, 594)),
        ("2. 180px 书架缩略可读性", (918, 36, 1764, 594)),
        ("3. 1200×630 横向分享卡片", (36, 624, 882, 1170)),
        ("4. 印刷通封 / 书脊规格", (918, 624, 1764, 1170)),
    ]

    for title, (x0, y0, x1, y1) in panels:
        draw.rectangle([x0, y0, x1, y1], fill=(255, 255, 255), outline=(213, 204, 190), width=2)
        draw.text((x0 + 18, y0 + 14), title, fill=(28, 27, 25), font=label_font)

    with Image.open(cover_path) as cov:
        cov_rgb = cov.convert("RGB")
        cov_sz = cov_rgb.size
        # Panel 1: full cover preview
        _paste_contained(sheet, cov_rgb, (64, 84, 854, 570))
        # Panel 2: exact 180px wide thumbnail centered
        thumb_h = max(1, int(180 * cov_rgb.height / max(1, cov_rgb.width)))
        thumb = cov_rgb.resize((180, thumb_h), Image.Resampling.LANCZOS)
        tx = 918 + (846 - 180) // 2
        ty = 84 + (486 - thumb_h) // 2
        sheet.paste(thumb, (tx, ty))
        draw.rectangle([tx, ty, tx + 180, ty + thumb_h], outline=(190, 184, 174), width=1)
        draw.text((tx, ty + thumb_h + 14), f"180×{thumb_h}px 实寸", fill=(92, 86, 78), font=meta_font)

    # Panel 3: share card
    if share_path is not None and share_path.is_file():
        with Image.open(share_path) as sh:
            _paste_contained(sheet, sh, (60, 678, 858, 1146))
    else:
        draw.text((70, 880), "未生成横向分享图", fill=(120, 115, 108), font=meta_font)

    # Panel 4: wrap preview or spec card
    if wrap_preview_path is not None and wrap_preview_path.is_file():
        with Image.open(wrap_preview_path) as wp:
            _paste_contained(sheet, wp, (942, 678, 1740, 1146))
    else:
        spec_lines = [
            f"纸型 / 装帧：{config.paper.upper()} · {config.binding}",
            f"书脊方向：{config.spine_orientation}",
            f"系列 / 风格：{config.series or 'default'} / {config.cover_style}",
            f"底纹：{config.cover_pattern}",
        ]
        if wrap_meta:
            spec_lines.append(f"页数 / 书脊：{wrap_meta.get('pages', '-')}P / {wrap_meta.get('spine_mm', '-')}mm")
            spec_lines.append(
                f"展平尺寸：{wrap_meta.get('total_width_mm', '-')} × {wrap_meta.get('total_height_mm', '-')}mm"
            )
        else:
            spec_lines.append("提示：运行 `inkpress cover-wrap` 后可自动嵌入通封预览")
        sy = 710
        for line in spec_lines:
            draw.text((954, sy), line, fill=(60, 56, 52), font=meta_font)
            sy += 44

    # Bottom metadata bar
    draw.rectangle([0, h - 62, w, h], fill=(28, 27, 25))
    cover_sha = compute_cover_sha256(config)
    meta_line = (
        f"slug={config.slug}  |  style={config.cover_style}  |  series={config.series or 'none'}  |  "
        f"binding={config.binding}  |  cover={cov_sz[0]}x{cov_sz[1]} RGB  |  cover_sha256={cover_sha[:12]}"
    )
    draw.text((36, h - 44), meta_line, fill=(246, 242, 234), font=meta_font)

    out_path = out_dir / "contact-sheet.png"
    sheet.save(out_path, format="PNG", optimize=True)
    return out_path
