"""Book configuration schema and loader (`book.yaml`)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from inkpress.font_presets import VALID_FONT_PRESETS, resolve_font_preset

VALID_COVER_STYLES = ("editorial", "swiss-grid", "bold-nonfiction")
VALID_COVER_SCRIMS = ("auto", "light", "dark", "none")
VALID_SERIES = ("", "learning", "admissions", "practice", "decisions")
VALID_BINDINGS = ("paperback", "hardcover")
VALID_COVER_PATTERNS = ("none", "series-motif", "architectural-grid", "seal-frame")
VALID_SPINE_ORIENTATIONS = ("auto", "zh-upright", "western-90")
VALID_CONFIG_FONT_PRESETS = ("", *VALID_FONT_PRESETS)
VALID_EPUB_EMBED_MODES = ("none", "accent", "full")
VALID_PROFILES = ("default", "kdp")


@dataclass
class CheckConfig:
    discipline: bool = True
    links: bool = True
    evidence: bool = True
    structure: bool = True
    cover: bool = True
    epubcheck: bool = True
    pdf_fonts: bool = True
    strict: bool = False
    forbidden_words: list[str] = field(default_factory=list)


@dataclass
class BookConfig:
    root: Path
    title: str
    author: str
    subtitle: str = ""
    publisher: str = "Inkpress Open Books"
    version: str = "v1.0"
    date: str = ""
    lang: str = "zh-CN"
    slug: str = "book"
    isbn: str = ""
    description: str = ""
    license: str = "CC BY-NC-SA 4.0"
    site_base_url: str = ""
    cover: str | None = None
    cover_style: str = "editorial"  # "editorial" | "swiss-grid" | "bold-nonfiction"
    cover_tagline: str = ""
    pdf_cover: bool = False
    # v0.5.0 — 6 high-frequency semantic cover fields + spine_orientation
    cover_artwork: str | None = None
    cover_title_lines: list[str] = field(default_factory=list)
    cover_scrim: str = "auto"  # "auto" | "light" | "dark" | "none"
    series: str = ""  # "" | "learning" | "admissions" | "practice" | "decisions"
    binding: str = "paperback"  # "paperback" | "hardcover"
    cover_pattern: str = "none"  # "none" | "series-motif" | "architectural-grid" | "seal-frame"
    spine_orientation: str = "auto"  # "auto" | "zh-upright" | "western-90"
    # Phase 1 — single-source open-source font preset
    font_preset: str = ""  # "" (auto from theme) | "editorial-classic" | "literary-warm" | "modern-tech"
    # Phase 2 — optional webfont/EPUB subsetting (off by default, zero breaking change)
    web_embed_fonts: bool = False
    epub_embed_fonts: str = "none"  # "none" | "accent" | "full"
    theme: str = "editorial-a5"
    paper: str = "a5"
    pad_even_pages: bool = True
    chapters: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=lambda: ["pdf", "epub", "web"])
    web_mode: str = "both"  # "huanghao" | "standalone" | "both"
    checks: CheckConfig = field(default_factory=CheckConfig)
    plugins: dict[str, Any] = field(default_factory=dict)
    # Publishing profile ("default" | "kdp") & KDP-specific metadata/specs
    profile: str = "default"
    kdp: dict[str, Any] = field(default_factory=dict)

    @property
    def effective_font_preset(self) -> str:
        return resolve_font_preset(self.theme, self.font_preset)

    @property
    def build_dir(self) -> Path:
        return self.root / "build"

    @property
    def assets_dir(self) -> Path:
        return self.root / "assets"

    @property
    def evidence_dir(self) -> Path:
        return self.root / "evidence"


def _discover_chapters(book_dir: Path) -> list[str]:
    chapters_dir = book_dir / "chapters"
    if not chapters_dir.is_dir():
        return []
    return [
        str(p.relative_to(book_dir).as_posix())
        for p in sorted(chapters_dir.glob("*.md"))
        if p.is_file()
    ]


def _validate_enum(field_name: str, value: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        opts = ", ".join(repr(x) for x in allowed)
        raise ValueError(f"book.yaml 中的 {field_name} 无效：{value!r}，可选值：{opts}")
    return value


def load_book_config(book_dir: Path) -> BookConfig:
    book_dir = book_dir.resolve()
    cfg_path = book_dir / "book.yaml"
    if not cfg_path.is_file():
        raise FileNotFoundError(f"未找到 book.yaml：{cfg_path}")

    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("book.yaml 根节点必须是 YAML 映射（key-value）")

    title = str(raw.get("title", "")).strip()
    author = str(raw.get("author", "")).strip()
    if not title or not author:
        raise ValueError("book.yaml 必须填写 title 和 author")

    chapters = raw.get("chapters")
    if not chapters:
        chapters = _discover_chapters(book_dir)
    elif not isinstance(chapters, list):
        raise ValueError("book.yaml 中的 chapters 必须是文件路径列表")

    cover_style = _validate_enum(
        "cover_style",
        str(raw.get("cover_style", "editorial")).strip().lower() or "editorial",
        VALID_COVER_STYLES,
    )
    cover_scrim = _validate_enum(
        "cover_scrim",
        str(raw.get("cover_scrim", "auto")).strip().lower() or "auto",
        VALID_COVER_SCRIMS,
    )
    series = _validate_enum(
        "series",
        str(raw.get("series", "")).strip().lower(),
        VALID_SERIES,
    )
    binding = _validate_enum(
        "binding",
        str(raw.get("binding", "paperback")).strip().lower() or "paperback",
        VALID_BINDINGS,
    )
    cover_pattern = _validate_enum(
        "cover_pattern",
        str(raw.get("cover_pattern", "none")).strip().lower() or "none",
        VALID_COVER_PATTERNS,
    )
    spine_orientation = _validate_enum(
        "spine_orientation",
        str(raw.get("spine_orientation", "auto")).strip().lower() or "auto",
        VALID_SPINE_ORIENTATIONS,
    )
    font_preset = _validate_enum(
        "font_preset",
        str(raw.get("font_preset", "")).strip().lower(),
        VALID_CONFIG_FONT_PRESETS,
    )
    epub_embed_fonts = _validate_enum(
        "epub_embed_fonts",
        str(raw.get("epub_embed_fonts", "none")).strip().lower() or "none",
        VALID_EPUB_EMBED_MODES,
    )
    profile = _validate_enum(
        "profile",
        str(raw.get("profile", "default")).strip().lower() or "default",
        VALID_PROFILES,
    )
    raw_kdp = raw.get("kdp") or {}
    if not isinstance(raw_kdp, dict):
        raise ValueError("book.yaml 中的 kdp 字段必须是 YAML 映射（key-value）")

    raw_title_lines = raw.get("cover_title_lines")
    if raw_title_lines is None:
        cover_title_lines: list[str] = []
    elif isinstance(raw_title_lines, list):
        cover_title_lines = [str(line) for line in raw_title_lines]
    else:
        raise ValueError("book.yaml 中的 cover_title_lines 必须是字符串列表")

    checks_raw = raw.get("checks") or {}
    checks = CheckConfig(
        discipline=bool(checks_raw.get("discipline", True)),
        links=bool(checks_raw.get("links", True)),
        evidence=bool(checks_raw.get("evidence", True)),
        structure=bool(checks_raw.get("structure", True)),
        cover=bool(checks_raw.get("cover", True)),
        epubcheck=bool(checks_raw.get("epubcheck", True)),
        pdf_fonts=bool(checks_raw.get("pdf_fonts", True)),
        strict=bool(checks_raw.get("strict", False)),
        forbidden_words=[str(w) for w in (checks_raw.get("forbidden_words") or [])],
    )

    targets = raw.get("targets") or ["pdf", "epub", "web"]
    slug = str(raw.get("slug") or book_dir.name).strip()

    cover_val = raw.get("cover")
    cover_str = str(cover_val).strip() if cover_val is not None and str(cover_val).strip() else None

    artwork_val = raw.get("cover_artwork")
    artwork_str = (
        str(artwork_val).strip()
        if artwork_val is not None and str(artwork_val).strip()
        else None
    )

    return BookConfig(
        root=book_dir,
        title=title,
        subtitle=str(raw.get("subtitle", "")).strip(),
        author=author,
        publisher=str(raw.get("publisher", "Inkpress Open Books")).strip(),
        version=str(raw.get("version", "v1.0")).strip(),
        date=str(raw.get("date", "")).strip(),
        lang=str(raw.get("lang", "zh-CN")).strip(),
        slug=slug,
        isbn=str(raw.get("isbn", "")).strip(),
        description=str(raw.get("description", "")).strip(),
        license=str(raw.get("license", "CC BY-NC-SA 4.0")).strip(),
        site_base_url=str(raw.get("site_base_url", "")).strip().rstrip("/"),
        cover=cover_str,
        cover_style=cover_style,
        cover_tagline=str(raw.get("cover_tagline", "")).strip(),
        pdf_cover=bool(raw.get("pdf_cover", False)),
        cover_artwork=artwork_str,
        cover_title_lines=cover_title_lines,
        cover_scrim=cover_scrim,
        series=series,
        binding=binding,
        cover_pattern=cover_pattern,
        spine_orientation=spine_orientation,
        font_preset=font_preset,
        web_embed_fonts=bool(raw.get("web_embed_fonts", False)),
        epub_embed_fonts=epub_embed_fonts,
        theme=str(raw.get("theme", "editorial-a5")).strip(),
        paper=str(raw.get("paper", "a5")).strip().lower(),
        pad_even_pages=bool(raw.get("pad_even_pages", True)),
        chapters=[str(c) for c in chapters],
        targets=[str(t).lower() for t in targets],
        web_mode=str(raw.get("web_mode", "both")).strip().lower(),
        checks=checks,
        plugins=dict(raw.get("plugins") or {}),
        profile=profile,
        kdp=dict(raw_kdp),
    )
