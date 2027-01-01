"""Phase 2 verification tests for Inkpress font presets, CI sync, and optional webfonts."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from inkpress.config import load_book_config
from inkpress.font_presets import VALID_FONT_PRESETS, render_typst_fonts_module, resolve_font_preset
from inkpress.fonts import FONT_MANIFEST
from inkpress.webfonts import (
    build_epub_font_bundle,
    build_web_font_bundle,
    collect_book_unicodes,
    copy_preset_licenses,
    should_strip_rfn,
)

CLOSED_SOURCE_FONTS = ("PingFang SC", "Songti SC", "Kaiti SC", "Menlo", "Hiragino")


def test_clean_sans_print_typ_and_css_zero_closed_source() -> None:
    clean_print = (SRC_DIR / "inkpress" / "themes" / "clean-sans" / "print.typ").read_text(encoding="utf-8")
    assert '#import "fonts.typ"' in clean_print
    assert "apply-bilingual-emph" in clean_print
    assert 'number-width: "tabular"' in clean_print
    assert "font-colophon" in clean_print
    for name in CLOSED_SOURCE_FONTS:
        assert name not in clean_print, f"Closed-source font {name} leaked into clean-sans/print.typ"

    for css_rel in (
        "inkpress/themes/clean-sans/epub.css",
        "inkpress/themes/editorial-a5/epub.css",
        "inkpress/exporters/web_export.py",
    ):
        content = (SRC_DIR / css_rel).read_text(encoding="utf-8")
        for name in CLOSED_SOURCE_FONTS:
            assert name not in content, f"Closed-source font {name} leaked into {css_rel}"


def test_manifest_and_three_presets_display_only_guard() -> None:
    manifest_data = json.loads((SRC_DIR / "inkpress" / "fonts_manifest.json").read_text(encoding="utf-8"))
    assets = manifest_data["assets"]
    assert len(assets) == 19
    by_id = {a["id"]: a for a in assets}

    new_ids = {"noto-sans-sc-regular", "lxgw-wenkai-lite-medium", "smiley-sans-oblique"}
    assert new_ids.issubset(by_id.keys())
    for aid, item in by_id.items():
        assert len(item["sha256"]) == 64, f"Expected locked 64-char sha256 for {aid}"

    for preset_name in ("editorial-classic", "modern-tech", "literary-warm"):
        assert preset_name in VALID_FONT_PRESETS
        resolved = resolve_font_preset("editorial-a5", preset_name)
        assert resolved == preset_name
        typ = render_typst_fonts_module(preset_name)
        assert "quote-fonts" in typ
        assert "display-fonts" in typ
        body_part = typ.split("#let display-fonts")[0]
        assert "Smiley Sans" not in body_part
        assert "得意黑" not in body_part

    smiley = next(a for a in FONT_MANIFEST if a.id == "smiley-sans-oblique")
    assert smiley.role == "display-cover-only"


def test_config_web_and_epub_embed_fonts_validation() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "book.yaml").write_text(
            "title: 测试书\nslug: test-book\nauthor: 测试作者\n",
            encoding="utf-8",
        )
        cfg = load_book_config(root)
        assert cfg.web_embed_fonts is False
        assert cfg.epub_embed_fonts == "none"

        (root / "book.yaml").write_text(
            "title: 测试书\nslug: test-book\nauthor: 测试作者\nweb_embed_fonts: true\nepub_embed_fonts: accent\n",
            encoding="utf-8",
        )
        cfg2 = load_book_config(root)
        assert cfg2.web_embed_fonts is True
        assert cfg2.epub_embed_fonts == "accent"

        (root / "book.yaml").write_text(
            "title: 测试书\nslug: test-book\nauthor: 测试作者\nepub_embed_fonts: invalid\n",
            encoding="utf-8",
        )
        with pytest.raises(ValueError):
            load_book_config(root)


def test_webfonts_unicode_rfn_licenses_and_graceful_degradation() -> None:
    cps = collect_book_unicodes(["你好，World！2027"])
    assert ord("你") in cps
    assert ord("A") in cps
    assert ord("，") in cps

    by_id = {a.id: a for a in FONT_MANIFEST}
    assert should_strip_rfn(by_id["lxgw-wenkai-lite-regular"], for_web=True) is None
    assert should_strip_rfn(by_id["lxgw-wenkai-lite-regular"], for_web=False) is not None
    assert should_strip_rfn(by_id["smiley-sans-oblique"], for_web=True) is not None

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        lic_src = tmp_path / "lic_src"
        lic_src.mkdir()
        (lic_src / "NotoCJK-OFL.txt").write_text("SIL OFL 1.1 Noto", encoding="utf-8")
        (lic_src / "LXGWWenKai-OFL.txt").write_text("SIL OFL 1.1 LXGW", encoding="utf-8")
        lic_dst = tmp_path / "lic_dst"
        copied = copy_preset_licenses(
            "modern-tech",
            lic_dst,
            asset_ids=["noto-sans-sc-regular", "lxgw-wenkai-mono-lite-regular"],
            licenses_dir=lic_src,
        )
        assert {p.name for p in copied} == {"NotoCJK-OFL.txt", "LXGWWenKai-OFL.txt"}

        with mock.patch("inkpress.webfonts.is_webfonts_available", return_value=False):
            wf = build_web_font_bundle(mock.MagicMock(), tmp_path / "wf")
            assert wf["enabled"] is False
            assert wf["reason"] == "webfonts_extra_not_installed"
            ef = build_epub_font_bundle(mock.MagicMock(), tmp_path / "ef", mode="accent")
            assert ef["enabled"] is False
            assert ef["reason"] == "webfonts_extra_not_installed"


def test_release_workflow_ci_cache_and_font_sync() -> None:
    wf = (REPO_ROOT / ".github" / "workflows" / "release-book.yml").read_text(encoding="utf-8")
    assert "fonts-noto-cjk" not in wf
    assert "actions/cache@v4" in wf
    assert "inkpress fonts sync --preset" in wf
