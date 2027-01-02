"""Tests for Inkpress KDP profile (PR 1 geometry/theme/proof + PR 2 QA/listing/handoff)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from inkpress.assembler import assemble_book
from inkpress.checks import PreflightReport
from inkpress.checks.postflight import (
    check_kdp_cover_wrap_qa,
    check_kdp_epub_qa,
    check_kdp_pdf_qa,
    check_pdf_preflight,
    scan_cover_barcode_clearance,
    scan_pdf_content_stream_limits,
    scan_raster_margin_ink,
)
from inkpress.checks.preflight import run_preflight_checks
from inkpress.cli import main as cli_main
from inkpress.config import load_book_config
from inkpress.exporters.cover_wrap import export_cover_wrap
from inkpress.exporters.epub_pandoc import export_epub
from inkpress.exporters.pdf_typst import export_pdf
from inkpress.font_presets import get_allowed_pdf_basefont_prefixes
from inkpress.kdp import (
    SAFETY_MARGIN_IN,
    calculate_kdp_cover_geometry,
    calculate_kdp_gutter_in,
    estimate_kdp_print_royalty_us,
    evaluate_kdp_listing,
    validate_kdp_spec,
)


def _make_synthetic_kdp_book(tmp_path: Path, *, chapters: int = 8, paragraphs_per_ch: int = 12) -> Path:
    book_dir = tmp_path / "synthetic-kdp-book"
    (book_dir / "chapters").mkdir(parents=True)
    (book_dir / "assets").mkdir(parents=True)

    (book_dir / "book.yaml").write_text(
        """title: "Synthetic Field Guide to Clear Thinking"
subtitle: "Practical Methods for Independent Producers"
author: "Jane Synthetic"
publisher: "Synthetic Press"
version: "First Edition"
date: "2027"
lang: "en-US"
slug: "synthetic-field-guide"
isbn: "979-8-0000-0000-0"
description: "A synthetic test manuscript used strictly for KDP print and EPUB verification."
license: "All Rights Reserved"
profile: "kdp"
theme: "kdp-nonfiction"
font_preset: "editorial-classic"
paper: "6x9"
binding: "paperback"
pdf_cover: true
pad_even_pages: true
targets:
  - pdf
  - epub
  - cover-wrap
kdp:
  paper_type: "bw_white"
  bleed: false
  list_price_usd: 14.99
  keywords:
    - "systems thinking workbook"
    - "decision analysis framework"
    - "structured writing guide"
    - "nonfiction research craft"
    - "evidence based reasoning"
    - "mental models handbook"
    - "practical problem solving"
  description: "<p><b>Build durable judgment</b> with repeatable checklists.</p><ul><li>Structured frameworks</li><li>Real verification habits</li></ul>"
""",
        encoding="utf-8",
    )

    para = (
        "Clear thinking begins with separating observed facts from convenient assumptions. "
        "When you write down a concrete hypothesis and name the single test that could disprove it, "
        "ambiguous debates turn into measurable work. "
    ) * 3

    for idx in range(1, chapters + 1):
        lines = [f"# Chapter {idx}: Principle {idx}", ""]
        for p in range(1, paragraphs_per_ch + 1):
            if p == 4:
                lines.extend([f"## Section {idx}.1: Checkpoints", ""])
            if p == 7:
                lines.extend([
                    "| Check | Threshold | Status |",
                    "|---|---|---|",
                    "| Line width | >= 0.75pt | Pass |",
                    "| Font size | >= 7pt | Pass |",
                    "",
                ])
            lines.extend([f"{para} (Synthetic section {idx}.{p}.)", ""])
        (book_dir / "chapters" / f"{idx:02d}-chapter.md").write_text("\n".join(lines), encoding="utf-8")

    return book_dir


def test_kdp_geometry_and_matrix_validation():
    # Paperback white 200p 6x9
    pb = calculate_kdp_cover_geometry(trim="6x9", page_count=200, binding="paperback", paper_type="bw_white")
    assert pb.spine_in == pytest.approx(200 * 0.002252, abs=1e-4)
    assert pb.full_w_in == pytest.approx(6.0 * 2 + pb.spine_in + 0.25, abs=1e-4)
    assert pb.full_h_in == pytest.approx(9.25, abs=1e-4)
    assert pb.spine_text_allowed is True

    # Paperback cream 78p -> spine text disabled (<79p)
    thin = calculate_kdp_cover_geometry(trim="6x9", page_count=78, binding="paperback", paper_type="bw_cream")
    assert thin.spine_in == pytest.approx(78 * 0.0025, abs=1e-4)
    assert thin.spine_text_allowed is False
    assert any(w["code"] == "KDP-SPINE-TEXT-DISABLED" for w in thin.warnings)

    # Hardcover 120p 6x9 white
    hc = calculate_kdp_cover_geometry(trim="6x9", page_count=120, binding="hardcover", paper_type="bw_white")
    assert hc.spine_in == pytest.approx(120 * 0.002252 + 0.189, abs=1e-4)
    assert hc.bleed_in == pytest.approx(0.591, abs=1e-4)
    assert hc.hinge_in == pytest.approx(0.197, abs=1e-4)
    assert hc.full_w_in == pytest.approx(12.0 + hc.spine_in + 2 * 0.197 + 2 * 0.591, abs=1e-4)
    assert hc.full_h_in == pytest.approx(9.0 + 0.236 + 2 * 0.591, abs=1e-4)

    # Hardcover 75p boundary warning
    hc75 = calculate_kdp_cover_geometry(trim="6x9", page_count=75, binding="hardcover", paper_type="bw_white")
    assert any(w["code"] == "KDP-HC-PAGE-BOUNDARY" for w in hc75.warnings)
    assert hc75.spine_text_allowed is False

    # Illegal combos must fail-closed
    with pytest.raises(ValueError, match="米黄纸"):
        validate_kdp_spec(binding="hardcover", trim="6x9", paper_type="bw_cream", page_count=120)
    with pytest.raises(ValueError, match="不支持纸型"):
        validate_kdp_spec(binding="hardcover", trim="5x8", paper_type="bw_white", page_count=120)
    with pytest.raises(ValueError, match="75–550"):
        validate_kdp_spec(binding="hardcover", trim="6x9", paper_type="bw_white", page_count=74)
    with pytest.raises(ValueError, match="24–828"):
        validate_kdp_spec(binding="paperback", trim="6x9", paper_type="bw_white", page_count=23)


def test_kdp_5_tier_dynamic_gutter():
    assert calculate_kdp_gutter_in(150, safety=True) == pytest.approx(0.375 + SAFETY_MARGIN_IN, abs=1e-5)
    assert calculate_kdp_gutter_in(151, safety=True) == pytest.approx(0.500 + SAFETY_MARGIN_IN, abs=1e-5)
    assert calculate_kdp_gutter_in(300, safety=True) == pytest.approx(0.500 + SAFETY_MARGIN_IN, abs=1e-5)
    assert calculate_kdp_gutter_in(301, safety=True) == pytest.approx(0.625 + SAFETY_MARGIN_IN, abs=1e-5)
    assert calculate_kdp_gutter_in(501, safety=True) == pytest.approx(0.750 + SAFETY_MARGIN_IN, abs=1e-5)
    assert calculate_kdp_gutter_in(701, safety=True) == pytest.approx(0.875 + SAFETY_MARGIN_IN, abs=1e-5)


def test_kdp_listing_and_royalty_preflight():
    # Valid listing
    ok = evaluate_kdp_listing(
        title="Clean Field Guide",
        subtitle="Practical Checklists",
        keywords=["systems thinking", "decision craft", "research habits", "nonfiction guide", "mental models", "editing workflow", "writing clarity"],
        description="<p><b>Sharp</b> and <i>practical</i>.<br/>Easy to follow.</p>",
    )
    assert not any(f["level"] == "ERROR" for f in ok)

    # Violations: >200 char title, forbidden word, >50 UTF-8 byte keyword, unclosed HTML & inline style
    bad = evaluate_kdp_listing(
        title="A" * 150,
        subtitle="B" * 60 + " Bestseller",
        keywords=["x" * 51, "中文关键词超长测试" * 4],
        description='<p style="color:red"><script>alert(1)</script><b>Unclosed</p>',
    )
    codes = {f["code"] for f in bad if f["level"] == "ERROR"}
    assert "KDP-META-TITLE-LEN" in codes
    assert "KDP-META-FORBIDDEN-TERM" in codes
    assert "KDP-META-KW-BYTES" in codes
    assert "KDP-META-DESC-HTML" in codes

    # Post-2025-06-10 50% vs 60% royalty cliff
    r50 = estimate_kdp_print_royalty_us(list_price_usd=8.99, page_count=150)
    assert r50["royalty_rate"] == 0.50
    assert r50["below_60_cliff"] is True
    r60 = estimate_kdp_print_royalty_us(list_price_usd=12.99, page_count=150)
    assert r60["royalty_rate"] == 0.60
    assert r60["below_60_cliff"] is False
    assert r60["net_royalty_usd"] > 4.0
    rneg = estimate_kdp_print_royalty_us(list_price_usd=2.00, page_count=200)
    assert rneg["net_royalty_usd"] < 0


def test_kdp_pdf_stream_and_raster_qa_catch_violations(tmp_path: Path):
    # 1. Craft a minimal PDF containing a 0.45pt thin line (`0.45 w`) and 6pt font (`6 Tf`)
    writer = PdfWriter()
    page = writer.add_blank_page(width=6 * 72, height=9 * 72)
    stream = DecodedStreamObject()
    stream.set_data(b"q 0.45 w 72 72 m 200 72 l S Q BT /F1 6 Tf (tiny) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    bad_pdf = tmp_path / "bad-stream.pdf"
    with bad_pdf.open("wb") as fh:
        writer.write(fh)

    res = scan_pdf_content_stream_limits(bad_pdf)
    assert len(res["thin_lines"]) == 1
    assert res["thin_lines"][0]["width_pt"] == pytest.approx(0.45, abs=0.01)
    assert len(res["tiny_fonts"]) == 1
    assert res["tiny_fonts"][0]["size_pt"] == pytest.approx(6.0, abs=0.05)

    # 2. Craft a raster page with dark ink intruding into top & left (inside gutter) margins
    img = Image.new("RGB", (600, 900), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([5, 5, 18, 18], fill=(0, 0, 0))
    bad_png = tmp_path / "bad-margin.png"
    img.save(bad_png)
    viol = scan_raster_margin_ink(bad_png, page_num=1, page_w_in=6.0, page_h_in=9.0, bleed=False)
    assert "top" in viol
    assert "inside-gutter" in viol

    # 3. Craft a cover preview with dark ink stamped inside the 2.0"x1.2" barcode box
    geom = calculate_kdp_cover_geometry(trim="6x9", page_count=120, binding="paperback", paper_type="bw_white")
    w_px = int(round(geom.full_w_in * 100))
    h_px = int(round(geom.full_h_in * 100))
    cov = Image.new("RGB", (w_px, h_px), (255, 255, 255))
    cdraw = ImageDraw.Draw(cov)
    # Stamp dark text inside barcode clearance zone (back panel bottom-right)
    bx = (geom.bleed_in + geom.panel_w_in - geom.barcode_inset_in - 1.0) * 100
    by = (geom.bleed_in + geom.panel_h_in - geom.barcode_inset_in - 0.6) * 100
    cdraw.rectangle([bx - 10, by - 10, bx + 10, by + 10], fill=(20, 20, 20))
    bad_cov_png = tmp_path / "bad-barcode.png"
    cov.save(bad_cov_png)
    bc_res = scan_cover_barcode_clearance(bad_cov_png, geom)
    assert bc_res["clean"] is False


def test_kdp_handoff_gate_blocks_demo_and_missing_draft(tmp_path: Path):
    book_dir = _make_synthetic_kdp_book(tmp_path, chapters=1, paragraphs_per_ch=2)
    (book_dir / "kdp-handoff.json").write_text(
        json.dumps({
            "schemaVersion": 1,
            "kdpPublishability": "NOT_ASSESSED",
            "hasDemo": True,
            "missingDraftCount": 1,
            "unconfirmedCount": 2,
            "staleCount": 0,
        }),
        encoding="utf-8",
    )
    cfg = load_book_config(book_dir)
    book = assemble_book(cfg)
    report = PreflightReport(
        book_title=cfg.title,
        book_slug=cfg.slug,
        manuscript_sha256=book.manuscript_sha256,
        chapter_count=len(book.chapters),
        total_cjk_chars=book.total_cjk_chars,
        total_latin_words=book.total_latin_words,
    )
    run_preflight_checks(book, report)
    err_codes = {f.code for f in report.items if f.level == "ERROR"}
    assert "KDP-HANDOFF-DEMO" in err_codes
    assert "KDP-HANDOFF-MISSING-DRAFT" in err_codes
    assert report.passed is False


def test_kdp_end_to_end_build_and_qa(tmp_path: Path):
    book_dir = _make_synthetic_kdp_book(tmp_path, chapters=8, paragraphs_per_ch=12)
    rc = cli_main(["build", str(book_dir), "--profile", "kdp"])
    assert rc == 0

    cfg = load_book_config(book_dir)
    pdf_path = cfg.build_dir / f"{cfg.slug}-6x9.pdf"
    wrap_path = cfg.build_dir / f"{cfg.slug}-6x9-wrap.pdf"
    proof_png = cfg.build_dir / "_cover" / "kdp-proof.png"
    epub_path = cfg.build_dir / f"{cfg.slug}.epub"
    report_json = cfg.build_dir / "preflight-report.json"

    assert pdf_path.is_file()
    assert wrap_path.is_file()
    assert proof_png.is_file()
    assert epub_path.is_file()
    assert report_json.is_file()

    data = json.loads(report_json.read_text(encoding="utf-8"))
    items = data["items"]
    assert not any(f["level"] == "ERROR" for f in items)
    codes = {f["code"] for f in items}
    assert "KDP-SPEC-OK" in codes
    assert "KDP-PDF-TRIM-OK" in codes
    assert "KDP-PDF-LINE-WIDTH-OK" in codes
    assert "KDP-PDF-FONT-SIZE-OK" in codes
    assert "KDP-COVER-BARCODE-OK" in codes
    assert "KDP-EPUB-DELIVERY-FEE" in codes
    assert "KDP-ROYALTY-OK" in codes
    assert "PDF-FONT-ALLOWLIST" in codes
    assert data["artifacts"]["pdf_pages"] >= 24
    assert data["artifacts"]["pdf_pages"] % 2 == 0
