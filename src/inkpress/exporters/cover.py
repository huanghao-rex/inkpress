"""Publication-grade Typst vector cover generator with Pillow fallback."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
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


def typst_escape(value: str) -> str:
    """Escape a Python string for safe embedding inside a Typst string literal."""
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "")
        .replace("\n", "\\n")
    )


def get_style_palette(style: str) -> dict[str, str]:
    return STYLE_PALETTES.get(style, STYLE_PALETTES["editorial"])


def build_front_cover_panel_typst(
    config: BookConfig,
    *,
    width_mm: float = 150.0,
    height_mm: float = 225.0,
) -> str:
    """Return a self-contained Typst `box(...)` expression for the front cover panel.

    Shared by both standalone 2:3 PNG cover generation and print cover wrap right-panel rendering.
    """
    style = config.cover_style if config.cover_style in STYLE_PALETTES else "editorial"
    pal = get_style_palette(style)

    title_esc = typst_escape(config.title)
    subtitle_esc = typst_escape(config.subtitle)
    author_esc = typst_escape(config.author)
    publisher_esc = typst_escape(config.publisher)
    version_esc = typst_escape(config.version)
    date_esc = typst_escape(config.date)
    tagline_esc = typst_escape(config.cover_tagline)

    meta_parts = [p for p in (config.publisher, config.version, config.date) if p]
    meta_esc = typst_escape(" · ".join(meta_parts))

    # Scale title size gently by title length and panel width
    scale = width_mm / 150.0
    title_len = len(config.title)
    base_title_pt = 30.0 if title_len <= 8 else (25.5 if title_len <= 14 else 21.5)
    title_pt = round(base_title_pt * scale, 1)
    sub_pt = round(12.2 * scale, 1)
    author_pt = round(11.5 * scale, 1)
    meta_pt = round(8.6 * scale, 1)
    tag_pt = round(9.2 * scale, 1)

    if style == "swiss-grid":
        badge_text = typst_escape(
            " · ".join([p for p in (config.version, config.date) if p]) or "OPEN EDITION"
        )
        return f"""
box(width: {width_mm:.2f}mm, height: {height_mm:.2f}mm, fill: rgb("{pal['bg']}"), clip: true)[
  // Deep indigo geometric header block + golden-ratio grid rules
  #place(top + left)[
    #rect(width: {width_mm * 0.24:.2f}mm, height: {height_mm * 0.085:.2f}mm, fill: rgb("{pal['accent']}"))
  ]
  #place(top + left, dx: {width_mm * 0.24:.2f}mm, dy: 0mm)[
    #line(start: (0mm, 0mm), end: (0mm, {height_mm:.2f}mm), stroke: 0.45pt + rgb("{pal['rule']}"))
  ]
  #place(top + left, dx: 0mm, dy: {height_mm * 0.618:.2f}mm)[
    #line(start: (0mm, 0mm), end: ({width_mm:.2f}mm, 0mm), stroke: 0.5pt + rgb("{pal['rule']}"))
  ]
  #place(top + right, dx: -{12 * scale:.2f}mm, dy: {11 * scale:.2f}mm)[
    #box(
      inset: (x: {6 * scale:.1f}pt, y: {3.5 * scale:.1f}pt),
      stroke: 0.75pt + rgb("{pal['accent']}"),
      radius: 1.5pt,
    )[
      #text(font: sans-fonts, size: {7.8 * scale:.1f}pt, weight: "semibold", fill: rgb("{pal['accent']}"), tracking: 0.06em)[{badge_text}]
    ]
  ]

  #pad(left: {14 * scale:.2f}mm, right: {14 * scale:.2f}mm, top: {34 * scale:.2f}mm, bottom: {15 * scale:.2f}mm)[
    #set par(first-line-indent: 0pt, justify: false)
    #rect(width: {18 * scale:.2f}mm, height: {2.4 * scale:.1f}pt, fill: rgb("{pal['accent']}"))
    #v({8 * scale:.2f}mm)
    #text(font: sans-fonts, weight: "bold", size: {title_pt}pt, fill: rgb("{pal['ink']}"), tracking: 0.01em)[
      #par(leading: 0.48em)[{title_esc}]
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
box(width: {width_mm:.2f}mm, height: {height_mm:.2f}mm, fill: rgb("{pal['bg']}"), clip: true)[
  // Top amber visual anchor bar
  #place(top + left)[
    #rect(width: {width_mm:.2f}mm, height: {4.2 * scale:.2f}mm, fill: rgb("{pal['accent']}"))
  ]
  #pad(left: {14 * scale:.2f}mm, right: {14 * scale:.2f}mm, top: {22 * scale:.2f}mm, bottom: {14 * scale:.2f}mm)[
    #set par(first-line-indent: 0pt, justify: false)
    #text(font: sans-fonts, size: {8.2 * scale:.1f}pt, weight: "semibold", fill: rgb("{pal['accent']}"), tracking: 0.14em)[
      {typst_escape(config.publisher.upper() if config.publisher else "NONFICTION")}
    ]
    #v({10 * scale:.2f}mm)
    #text(font: sans-fonts, weight: "bold", size: {round(title_pt * 1.12, 1)}pt, fill: rgb("{pal['ink']}"), tracking: 0.02em)[
      #par(leading: 0.44em)[{title_esc}]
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

    # Default: "editorial" — Warm rice-paper + fine border + vermilion accent + Noto Serif + WenKai
    return f"""
box(width: {width_mm:.2f}mm, height: {height_mm:.2f}mm, fill: rgb("{pal['bg']}"), clip: true)[
  // Outer fine frame border
  #place(top + left, dx: {8.5 * scale:.2f}mm, dy: {8.5 * scale:.2f}mm)[
    #rect(
      width: {width_mm - 17 * scale:.2f}mm,
      height: {height_mm - 17 * scale:.2f}mm,
      stroke: 0.6pt + rgb("{pal['rule']}"),
      fill: none,
    )
  ]
  #pad(left: {17 * scale:.2f}mm, right: {17 * scale:.2f}mm, top: {26 * scale:.2f}mm, bottom: {18 * scale:.2f}mm)[
    #set par(first-line-indent: 0pt, justify: false)
    #rect(width: {24 * scale:.2f}mm, height: {2.4 * scale:.1f}pt, fill: rgb("{pal['accent']}"))
    #v({9 * scale:.2f}mm)
    #text(font: serif-fonts, weight: "bold", size: {title_pt}pt, fill: rgb("{pal['ink']}"), tracking: 0.04em)[
      #par(leading: 0.52em)[{title_esc}]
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


def render_standalone_cover_typst(config: BookConfig) -> str:
    """Build a complete 2:3 vertical Typst source (150mm x 225mm) for PNG compilation."""
    panel = build_front_cover_panel_typst(config, width_mm=150.0, height_mm=225.0)
    return f"""// Auto-generated by Inkpress (墨印) v0.4 cover engine
#let serif-fonts = (
  (name: "Georgia", covers: "latin-in-cjk"),
  "Noto Serif CJK SC",
  "Songti SC",
)
#let kai-fonts = (
  (name: "Georgia", covers: "latin-in-cjk"),
  "LXGW WenKai",
  "Kaiti SC",
  "Noto Serif CJK SC",
)
#let sans-fonts = (
  (name: "Helvetica Neue", covers: "latin-in-cjk"),
  "PingFang SC",
  "Noto Sans CJK SC",
  "Noto Serif CJK SC",
)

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


def _render_pillow_cover(config: BookConfig, out_path: Path) -> Path:
    """Graceful fallback cover generator using Pillow (1200x1800 PNG)."""
    pal = get_style_palette(config.cover_style)
    w, h = 1200, 1800
    img = Image.new("RGB", (w, h), color=pal["bg"])
    draw = ImageDraw.Draw(img)

    # Subtle frame border
    draw.rectangle([72, 72, w - 72, h - 72], outline=pal["rule"], width=2)
    # Accent bar
    draw.rectangle([140, 290, 320, 304], fill=pal["accent"])

    title_font = _load_font(FONT_CANDIDATES_BOLD, 108)
    sub_font = _load_font(FONT_CANDIDATES_REGULAR, 44)
    meta_font = _load_font(FONT_CANDIDATES_REGULAR, 36)

    y = 360
    for line in _wrap_cjk(config.title, 8):
        draw.text((140, y), line, fill=pal["ink"], font=title_font)
        y += 136

    if config.subtitle:
        y += 30
        for line in _wrap_cjk(config.subtitle, 19):
            draw.text((140, y), line, fill=pal["muted"], font=sub_font)
            y += 64

    if config.cover_tagline:
        y += 40
        for line in _wrap_cjk(config.cover_tagline, 22):
            draw.text((140, y), line, fill=pal["accent"], font=meta_font)
            y += 52

    draw.text((140, h - 360), f"{config.author} 著", fill=pal["ink"], font=sub_font)
    footer_parts = [p for p in (config.publisher, config.version, config.date) if p]
    if footer_parts:
        draw.text((140, h - 220), " · ".join(footer_parts), fill=pal["muted"], font=meta_font)

    img.save(out_path, format="PNG")
    return out_path


def ensure_cover_image(config: BookConfig, out_dir: Path) -> Path:
    """Return custom cover if configured and present; else compile Typst vector cover (with Pillow fallback)."""
    if config.cover:
        candidate = (config.root / config.cover).resolve()
        if candidate.is_file():
            return candidate

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{config.slug}-cover.png"

    typst_bin = shutil.which("typst")
    if typst_bin:
        try:
            with tempfile.TemporaryDirectory(prefix="inkpress-cover-") as tmp_dir:
                src_typ = Path(tmp_dir) / "cover.typ"
                src_typ.write_text(render_standalone_cover_typst(config), encoding="utf-8")
                proc = subprocess.run(
                    [
                        typst_bin,
                        "compile",
                        "--format",
                        "png",
                        "--ppi",
                        "203",
                        str(src_typ),
                        str(out_path),
                    ],
                    capture_output=True,
                    text=True,
                )
                if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0:
                    return out_path
        except Exception:
            pass

    return _render_pillow_cover(config, out_path)
