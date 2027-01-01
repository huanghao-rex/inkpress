"""Phase 1 unit tests for Inkpress open-source typography (editorial-classic) & allowlist gate."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import pytest
import yaml
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, StreamObject

from inkpress.checks import PreflightReport
from inkpress.checks.postflight import check_pdf_preflight
from inkpress.config import load_book_config
from inkpress.exporters.cover import (
    FONT_CANDIDATES_BOLD,
    FONT_CANDIDATES_REGULAR,
    render_standalone_cover_typst,
)
from inkpress.font_presets import (
    VALID_FONT_PRESETS,
    get_allowed_pdf_basefont_prefixes,
    render_typst_fonts_module,
)
from inkpress.fonts import (
    FONT_MANIFEST,
    FontAsset,
    _apply_font_mirror,
    inspect_fonts_status,
    sync_fonts,
    typst_font_args,
)

CLOSED_SOURCE_FONTS = (
    "Georgia",
    "Helvetica Neue",
    "PingFang SC",
    "Songti SC",
    "Kaiti SC",
    "Menlo",
    "STHeiti",
)


def _make_minimal_pdf_with_fonts(pdf_path: Path, base_fonts: list[str]) -> None:
    """Create a valid 2-page PDF with embedded FontFile2 streams for each requested /BaseFont."""
    writer = PdfWriter()
    for _ in range(2):
        page = writer.add_blank_page(width=420, height=595)
        font_dict = DictionaryObject()
        for idx, bf in enumerate(base_fonts):
            font_stream = StreamObject()
            font_stream._data = b"\x00\x01\x00\x00" + b"\x00" * 16
            stream_ref = writer._add_object(font_stream)

            desc = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/FontDescriptor"),
                    NameObject("/FontName"): NameObject(f"/{bf}"),
                    NameObject("/FontFile2"): stream_ref,
                }
            )
            desc_ref = writer._add_object(desc)

            font_obj = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/TrueType"),
                    NameObject("/BaseFont"): NameObject(f"/{bf}"),
                    NameObject("/FontDescriptor"): desc_ref,
                }
            )
            font_ref = writer._add_object(font_obj)
            font_dict[NameObject(f"/F{idx + 1}")] = font_ref

        resources = DictionaryObject({NameObject("/Font"): font_dict})
        page[NameObject("/Resources")] = resources

    with pdf_path.open("wb") as fh:
        writer.write(fh)


def test_font_manifest_zero_latest_urls_and_ofl_licenses() -> None:
    assert len(FONT_MANIFEST) >= 14
    ids = {a.id for a in FONT_MANIFEST}
    assert "noto-serif-sc-regular" in ids
    assert "source-serif-4-regular" in ids
    assert "inter-regular" in ids
    assert "jetbrains-mono-regular" in ids
    assert "cormorant-garamond-bold" in ids
    assert "zhuque-fangsong-regular" in ids

    pkg_root = Path(__file__).resolve().parent.parent / "src" / "inkpress"
    for asset in FONT_MANIFEST:
        assert asset.license == "SIL OFL 1.1"
        assert "releases/latest" not in asset.url
        assert asset.ps_prefixes, f"{asset.id} missing ps_prefixes"
        assert asset.license_file.endswith(".txt")
        assert (pkg_root / asset.license_file).is_file(), f"Missing license file {asset.license_file}"


def test_config_font_preset_default_inference_and_validation(tmp_path: Path) -> None:
    book_dir = tmp_path / "book-a"
    (book_dir / "chapters").mkdir(parents=True)
    (book_dir / "chapters" / "01.md").write_text("# 第一章\n\n正文。\n", encoding="utf-8")

    # 1. Omit font_preset -> editorial-a5 infers editorial-classic
    (book_dir / "book.yaml").write_text(
        yaml.safe_dump({"title": "测试书", "author": "测试", "theme": "editorial-a5"}, allow_unicode=True),
        encoding="utf-8",
    )
    cfg = load_book_config(book_dir)
    assert cfg.font_preset == ""
    assert cfg.effective_font_preset == "editorial-classic"

    # 2. Omit font_preset -> clean-sans infers modern-tech
    (book_dir / "book.yaml").write_text(
        yaml.safe_dump({"title": "测试书", "author": "测试", "theme": "clean-sans"}, allow_unicode=True),
        encoding="utf-8",
    )
    cfg_clean = load_book_config(book_dir)
    assert cfg_clean.effective_font_preset == "modern-tech"

    # 3. Explicit literary-warm
    (book_dir / "book.yaml").write_text(
        yaml.safe_dump(
            {"title": "测试书", "author": "测试", "theme": "editorial-a5", "font_preset": "literary-warm"},
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    cfg_warm = load_book_config(book_dir)
    assert cfg_warm.effective_font_preset == "literary-warm"

    # 4. Invalid font_preset fails fast
    (book_dir / "book.yaml").write_text(
        yaml.safe_dump({"title": "测试书", "author": "测试", "font_preset": "nonexistent-preset"}, allow_unicode=True),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="font_preset"):
        load_book_config(book_dir)


def test_render_typst_fonts_module_and_zero_closed_source_leakage(tmp_path: Path) -> None:
    for preset in VALID_FONT_PRESETS:
        typ = render_typst_fonts_module(preset)
        assert f'#let font-preset = "{preset}"' in typ
        assert "#let serif-fonts =" in typ
        assert "#let sans-fonts =" in typ
        assert "#let kai-fonts =" in typ
        assert "#let mono-fonts =" in typ
        assert "#let display-fonts =" in typ
        assert "#let font-colophon =" in typ
        assert "#let apply-bilingual-emph(body) =" in typ
        assert 'style: "italic"' in typ
        for forbidden in CLOSED_SOURCE_FONTS:
            assert forbidden not in typ, f"Forbidden closed-source font {forbidden!r} in preset {preset}"

    # Verify editorial-a5/print.typ has zero closed-source fonts and imports fonts.typ
    print_typ = (
        Path(__file__).resolve().parent.parent
        / "src"
        / "inkpress"
        / "themes"
        / "editorial-a5"
        / "print.typ"
    ).read_text(encoding="utf-8")
    assert '#import "fonts.typ":' in print_typ
    assert "#font-colophon" in print_typ
    assert 'number-width: "tabular"' in print_typ
    assert "apply-bilingual-emph" in print_typ
    for forbidden in CLOSED_SOURCE_FONTS:
        assert forbidden not in print_typ, f"Forbidden closed-source font {forbidden!r} in editorial-a5/print.typ"

    # Verify cover.py Pillow fallback and standalone Typst have zero closed-source fonts
    for p in FONT_CANDIDATES_BOLD + FONT_CANDIDATES_REGULAR:
        assert "STHeiti" not in str(p)

    book_dir = tmp_path / "cover-test"
    (book_dir / "chapters").mkdir(parents=True)
    (book_dir / "book.yaml").write_text(
        yaml.safe_dump({"title": "测试封面", "author": "黄昊", "theme": "editorial-a5"}, allow_unicode=True),
        encoding="utf-8",
    )
    cfg = load_book_config(book_dir)
    cover_typ = render_standalone_cover_typst(cfg)
    for forbidden in CLOSED_SOURCE_FONTS:
        assert forbidden not in cover_typ


def test_typst_font_args_includes_ignore_system_fonts(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    proj_fonts = tmp_path / "book" / "fonts"
    proj_fonts.mkdir(parents=True)

    args = typst_font_args(tmp_path / "book", cache_dir=cache_dir)
    assert "--ignore-system-fonts" in args
    assert "--font-path" in args
    assert str(proj_fonts.resolve()) in args
    assert str(cache_dir.resolve()) in args

    args_allow_sys = typst_font_args(tmp_path / "book", cache_dir=cache_dir, ignore_system_fonts=False)
    assert "--ignore-system-fonts" not in args_allow_sys


def test_sync_fonts_preset_zip_sha256_and_mirror(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_otf = b"OTTO" + b"\x00\x01" * 32
    fake_ttf = b"\x00\x01\x00\x00" + b"\x02\x03" * 32
    fake_otf_sha = hashlib.sha256(fake_otf).hexdigest()

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("OTF/SourceSerif4-Regular.otf", fake_otf)
    fake_zip = zip_buf.getvalue()

    mini_manifest = (
        FontAsset(
            id="ss4-reg",
            family="Source Serif 4",
            filename="SourceSerif4-Regular.otf",
            archive_member="OTF/SourceSerif4-Regular.otf",
            url="https://github.com/adobe-fonts/source-serif/releases/download/4.005R/source-serif-4.005_Desktop.zip",
            sha256=fake_otf_sha,
            presets=("editorial-classic",),
            ps_prefixes=("SourceSerif4",),
        ),
        FontAsset(
            id="wk-reg",
            family="LXGW WenKai Lite",
            filename="LXGWWenKaiLite-Regular.ttf",
            url="https://github.com/lxgw/LxgwWenKai-Lite/releases/download/v1.530/LXGWWenKaiLite-Regular.ttf",
            sha256="",
            presets=("editorial-classic",),
            ps_prefixes=("LXGWWenKaiLite",),
        ),
        FontAsset(
            id="zq-reg",
            family="Zhuque Fangsong",
            filename="ZhuqueFangsong-Regular.ttf",
            url="https://github.com/TrionesType/zhuque/releases/download/v0.212/ZhuqueFangsong-v0.212.zip",
            sha256="",
            presets=("literary-warm",),
            ps_prefixes=("ZhuqueFangsong",),
        ),
    )

    fetched_urls: list[str] = []

    def fake_fetcher(url: str, _timeout: int) -> bytes:
        fetched_urls.append(url)
        if url.endswith(".zip"):
            return fake_zip
        return fake_ttf

    cache_dir = tmp_path / "font-cache"
    results = sync_fonts(cache_dir=cache_dir, manifest=mini_manifest, preset="editorial-classic", fetcher=fake_fetcher)
    assert len(results) == 2
    assert {r["filename"] for r in results} == {"SourceSerif4-Regular.otf", "LXGWWenKaiLite-Regular.ttf"}
    assert all(r["status"] == "downloaded" for r in results)
    assert (cache_dir / "SourceSerif4-Regular.otf").read_bytes() == fake_otf
    assert (cache_dir / "LXGWWenKaiLite-Regular.ttf").read_bytes() == fake_ttf
    assert (cache_dir / "fonts-lock.json").is_file()

    # Second run hits local cache with 0 network fetches
    fetched_urls.clear()
    results2 = sync_fonts(cache_dir=cache_dir, manifest=mini_manifest, preset="editorial-classic", fetcher=fake_fetcher)
    assert fetched_urls == []
    assert all(r["status"] == "cached" for r in results2)

    # Status filtered by preset
    st = inspect_fonts_status(cache_dir=cache_dir, manifest=mini_manifest, preset="editorial-classic")
    assert st["preset"] == "editorial-classic"
    assert len(st["fonts"]) == 2
    assert all(item["layer"] == "cache" for item in st["fonts"])

    # Mirror env var rewrites GitHub URLs
    monkeypatch.setenv("INKPRESS_FONT_MIRROR", "https://mirror.example.com/")
    assert _apply_font_mirror("https://github.com/a/b.otf") == "https://mirror.example.com/https://github.com/a/b.otf"


def test_postflight_pdf_positive_font_allowlist_gate(tmp_path: Path) -> None:
    allowed = get_allowed_pdf_basefont_prefixes("editorial-classic")

    # 1. Clean PDF with only SIL OFL 1.1 subset-tagged fonts -> PASS
    clean_pdf = tmp_path / "clean.pdf"
    _make_minimal_pdf_with_fonts(
        clean_pdf,
        [
            "ABCDEF+NotoSerifCJKsc-Regular",
            "GHIJKL+SourceSerif4-Regular",
            "MNOPQR+Inter-Regular",
            "STUVWX+LXGWWenKaiLite-Regular",
            "YZABCD+JetBrainsMono-Regular",
        ],
    )
    rep_ok = PreflightReport(book_title="测试", book_slug="test", manuscript_sha256="0" * 64, chapter_count=1, total_cjk_chars=100, total_latin_words=10)
    meta_ok = check_pdf_preflight(clean_pdf, rep_ok, allowed_font_prefixes=allowed)
    assert rep_ok.passed is True
    assert meta_ok["unverified_fonts"] == []
    assert any(f.code == "PDF-FONT-ALLOWLIST" and f.level == "PASS" for f in rep_ok.items)

    # 2. Polluted PDF with closed-source macOS Georgia / PingFangSC -> ERROR [PDF-FONT-UNVERIFIED]
    dirty_pdf = tmp_path / "dirty.pdf"
    _make_minimal_pdf_with_fonts(
        dirty_pdf,
        [
            "ABCDEF+NotoSerifCJKsc-Regular",
            "ZZZZZZ+Georgia",
            "YYYYYY+PingFangSC-Regular",
        ],
    )
    rep_fail = PreflightReport(book_title="测试", book_slug="test", manuscript_sha256="0" * 64, chapter_count=1, total_cjk_chars=100, total_latin_words=10)
    meta_fail = check_pdf_preflight(dirty_pdf, rep_fail, allowed_font_prefixes=allowed)
    assert rep_fail.passed is False
    assert set(meta_fail["unverified_fonts"]) == {"ZZZZZZ+Georgia", "YYYYYY+PingFangSC-Regular"}
    assert any(f.code == "PDF-FONT-UNVERIFIED" and f.level == "ERROR" for f in rep_fail.items)
