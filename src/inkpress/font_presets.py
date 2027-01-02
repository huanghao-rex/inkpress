"""Single-source open-source font preset engine and Typst `fonts.typ` generator."""

from __future__ import annotations

from typing import Any

from inkpress.fonts import FONT_MANIFEST, FontAsset

VALID_FONT_PRESETS: tuple[str, ...] = (
    "editorial-classic",
    "literary-warm",
    "modern-tech",
)

THEME_DEFAULT_PRESETS: dict[str, str] = {
    "editorial-a5": "editorial-classic",
    "clean-sans": "modern-tech",
    "kdp-nonfiction": "editorial-classic",
}

# Typst ships with these open-source fallback families (all OFL/GUST/Bitstream Vera).
TYPST_BUILTIN_FONT_PREFIXES: tuple[str, ...] = (
    "LibertinusSerif",
    "NewCM",
    "DejaVuSansMono",
)

PRESET_TYPOGRAPHY: dict[str, dict[str, Any]] = {
    "editorial-classic": {
        "label": "出版明体经典（Editorial Classic）",
        "serif_latin": "Source Serif 4",
        "serif_cjk": ("Noto Serif CJK SC",),
        "sans_latin": "Inter",
        "sans_cjk": ("Noto Sans CJK SC", "Noto Serif CJK SC"),
        "kai_latin": "Source Serif 4",
        "kai_cjk": ("霞鶩文楷 輕便版", "LXGW WenKai Lite", "Noto Serif CJK SC"),
        "quote_latin": "Source Serif 4",
        "quote_cjk": ("霞鶩文楷 輕便版", "LXGW WenKai Lite", "Noto Serif CJK SC"),
        "emph_latin": "Source Serif 4",
        "mono_stack": ("JetBrains Mono", "霞鶩文楷等寬 輕便版", "LXGW WenKai Mono Lite", "Noto Sans CJK SC"),
        "display_latin": "Cormorant Garamond",
        "display_cjk": ("Noto Serif CJK SC",),
        "colophon": (
            "Noto Serif CJK SC / Noto Sans CJK SC / LXGW WenKai Lite / "
            "Source Serif 4 / Inter / JetBrains Mono / Cormorant Garamond（全链路 SIL OFL 1.1）"
        ),
    },
    "literary-warm": {
        "label": "文艺温润楷宋（Literary Warm）",
        "serif_latin": "Source Serif 4",
        "serif_cjk": ("霞鶩文楷 輕便版", "LXGW WenKai Lite", "Noto Serif CJK SC"),
        "sans_latin": "Inter",
        "sans_cjk": ("Noto Sans CJK SC", "Noto Serif CJK SC"),
        "kai_latin": "Source Serif 4",
        "kai_cjk": ("霞鶩文楷 輕便版", "LXGW WenKai Lite", "Noto Serif CJK SC"),
        "quote_latin": "Source Serif 4",
        "quote_cjk": ("Noto Serif CJK SC",),
        "emph_latin": "Source Serif 4",
        "mono_stack": ("JetBrains Mono", "霞鶩文楷等寬 輕便版", "LXGW WenKai Mono Lite", "Noto Sans CJK SC"),
        "display_latin": "Cormorant Garamond",
        "display_cjk": ("Zhuque Fangsong", "Zhuque Fangsong (technical preview)", "Noto Serif CJK SC"),
        "colophon": (
            "LXGW WenKai Lite / Zhuque Fangsong / Noto Serif CJK SC / Noto Sans CJK SC / "
            "Source Serif 4 / Inter / JetBrains Mono / Cormorant Garamond（全链路 SIL OFL 1.1）"
        ),
    },
    "modern-tech": {
        "label": "现代技术无衬线（Modern Tech）",
        "serif_latin": "Inter",
        "serif_cjk": ("Noto Sans CJK SC",),
        "sans_latin": "Inter",
        "sans_cjk": ("Noto Sans CJK SC",),
        "kai_latin": "Inter",
        "kai_cjk": ("Noto Sans CJK SC",),
        "quote_latin": "Inter",
        "quote_cjk": ("Noto Sans CJK SC",),
        "emph_latin": "Inter",
        "mono_stack": ("JetBrains Mono", "霞鶩文楷等寬 輕便版", "LXGW WenKai Mono Lite", "Noto Sans CJK SC"),
        "display_latin": "Smiley Sans",
        "display_cjk": ("得意黑", "Smiley Sans", "Inter", "Noto Sans CJK SC"),
        "colophon": (
            "Noto Sans CJK SC / Inter / JetBrains Mono / LXGW WenKai Mono Lite / "
            "Smiley Sans（仅封面主标）（全链路 SIL OFL 1.1）"
        ),
    },
}


def resolve_font_preset(theme: str, font_preset: str = "") -> str:
    """Resolve effective font preset from explicit `font_preset` or theme fallback."""
    explicit = (font_preset or "").strip().lower()
    if explicit:
        if explicit not in VALID_FONT_PRESETS:
            opts = ", ".join(repr(p) for p in VALID_FONT_PRESETS)
            raise ValueError(f"不支持的字体预设 font_preset：{explicit!r}，可选值：{opts}")
        return explicit
    return THEME_DEFAULT_PRESETS.get((theme or "").strip().lower(), "editorial-classic")


def _typst_font_tuple(latin_first: str, cjk_fallbacks: tuple[str, ...]) -> str:
    lines = [f'  (name: "{latin_first}", covers: "latin-in-cjk"),']
    for fam in cjk_fallbacks:
        lines.append(f'  "{fam}",')
    return "(\n" + "\n".join(lines) + "\n)"


def _typst_plain_tuple(families: tuple[str, ...]) -> str:
    lines = [f'  "{fam}",' for fam in families]
    return "(\n" + "\n".join(lines) + "\n)"


def render_typst_fonts_module(preset_name: str) -> str:
    """Render a standalone Typst module (`fonts.typ`) with 100% SIL OFL 1.1 font stacks."""
    preset = resolve_font_preset("editorial-a5", preset_name)
    spec = PRESET_TYPOGRAPHY[preset]

    serif_tuple = _typst_font_tuple(spec["serif_latin"], spec["serif_cjk"])
    sans_tuple = _typst_font_tuple(spec["sans_latin"], spec["sans_cjk"])
    kai_tuple = _typst_font_tuple(spec["kai_latin"], spec["kai_cjk"])
    quote_tuple = _typst_font_tuple(spec["quote_latin"], spec["quote_cjk"])
    display_tuple = _typst_font_tuple(spec["display_latin"], spec["display_cjk"])
    mono_tuple = _typst_plain_tuple(spec["mono_stack"])
    emph_latin = spec["emph_latin"]
    colophon = spec["colophon"].replace("\\", "\\\\").replace('"', '\\"')

    return f'''// Auto-generated by Inkpress (墨印) font_presets.py — preset: {preset}
// 100% SIL OFL 1.1 open-source typography (zero closed-source system fonts).

#let font-preset = "{preset}"

#let serif-fonts = {serif_tuple}

#let sans-fonts = {sans_tuple}

#let kai-fonts = {kai_tuple}

#let quote-fonts = {quote_tuple}

#let mono-fonts = {mono_tuple}

#let display-fonts = {display_tuple}

#let emph-latin-font = "{emph_latin}"

#let font-colophon = "{colophon}"

// Bilingual emphasis: CJK uses Kai upright (or preset sans), Latin runs use true Italic
#let apply-bilingual-emph(body) = {{
  show emph: it => {{
    set text(font: kai-fonts)
    show regex("[A-Za-z][A-Za-z0-9'\\-]*"): set text(font: emph-latin-font, style: "italic")
    it
  }}
  body
}}
'''


def get_allowed_pdf_basefont_prefixes(
    preset_name: str = "editorial-classic",
    *,
    manifest: tuple[FontAsset, ...] = FONT_MANIFEST,
) -> tuple[str, ...]:
    """Return positive allowlist of PDF /BaseFont prefixes (after stripping 6-letter subset tag)."""
    preset = resolve_font_preset("editorial-a5", preset_name)
    prefixes: list[str] = []
    for asset in manifest:
        if preset in asset.presets:
            for pfx in asset.ps_prefixes:
                if pfx and pfx not in prefixes:
                    prefixes.append(pfx)
    for builtin in TYPST_BUILTIN_FONT_PREFIXES:
        if builtin not in prefixes:
            prefixes.append(builtin)
    return tuple(prefixes)
