"""Print-ready PDF exporter using Pandoc (Markdown -> Typst) + Typst 0.15."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from pypdf import PdfReader

from inkpress.assembler import AssembledBook, resolve_root_relative_links
from inkpress.exporters import resolve_theme_dir
from inkpress.exporters.cover import ensure_cover_image
from inkpress.font_presets import render_typst_fonts_module
from inkpress.fonts import typst_font_args
from inkpress.kdp import (
    INCH_TO_MM,
    calculate_kdp_interior_margins_mm,
    get_kdp_trim_in,
    validate_kdp_spec,
)


def _typst_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _compile_typst(typst_bin: str, book_root: Path, main_typ: Path, out_pdf: Path) -> None:
    p_typst = subprocess.run(
        [
            typst_bin,
            "compile",
            *typst_font_args(book_root, ignore_system_fonts=True),
            str(main_typ),
            str(out_pdf),
        ],
        capture_output=True,
        text=True,
    )
    if p_typst.returncode != 0:
        raise RuntimeError(f"Typst 编译 PDF 失败：{p_typst.stderr.strip()}")


def export_pdf(book: AssembledBook) -> Path:
    pandoc_bin = shutil.which("pandoc")
    typst_bin = shutil.which("typst")
    if not pandoc_bin:
        raise RuntimeError("未找到 pandoc，请先安装（macOS: brew install pandoc）")
    if not typst_bin:
        raise RuntimeError("未找到 typst，请先安装（macOS: brew install typst）")

    cfg = book.config
    is_kdp = cfg.profile == "kdp"
    kdp_paper_type = str(cfg.kdp.get("paper_type", "bw_white")).strip().lower() or "bw_white"
    kdp_bleed = bool(cfg.kdp.get("bleed", False))

    if is_kdp:
        # Hard-validate KDP binding x trim x paper_type before compiling
        validate_kdp_spec(binding=cfg.binding, trim=cfg.paper, paper_type=kdp_paper_type)

    theme_dir = resolve_theme_dir(cfg)
    print_typ = theme_dir / "print.typ"
    if not print_typ.is_file():
        raise FileNotFoundError(f"主题缺少 print.typ：{print_typ}")

    work_dir = cfg.build_dir / "_typst"
    work_dir.mkdir(parents=True, exist_ok=True)
    cfg.build_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(print_typ, work_dir / "theme.typ")
    (work_dir / "fonts.typ").write_text(
        render_typst_fonts_module(cfg.effective_font_preset),
        encoding="utf-8",
    )

    if cfg.assets_dir.is_dir():
        dest_assets = work_dir / "assets"
        if dest_assets.exists():
            shutil.rmtree(dest_assets)
        shutil.copytree(cfg.assets_dir, dest_assets)

    # KDP strictly forbids front cover pages inside the interior PDF
    cover_image_rel = ""
    if cfg.pdf_cover and not is_kdp:
        cover_src = ensure_cover_image(cfg, cfg.build_dir / "_cover")
        cover_dest = work_dir / f"cover_front{cover_src.suffix.lower() or '.png'}"
        if cover_src.resolve() != cover_dest.resolve():
            shutil.copy2(cover_src, cover_dest)
        cover_image_rel = cover_dest.name

    manuscript_tmp = work_dir / "manuscript.md"
    manuscript_tmp.write_text(
        resolve_root_relative_links(book.manuscript_md, cfg.site_base_url),
        encoding="utf-8",
    )

    body_typ = work_dir / "body.typ"
    p_conv = subprocess.run(
        [
            pandoc_bin,
            str(manuscript_tmp),
            "--from=gfm+footnotes",
            "--to=typst",
            "--wrap=none",
            "-o",
            str(body_typ),
        ],
        capture_output=True,
        text=True,
    )
    if p_conv.returncode != 0:
        raise RuntimeError(f"Pandoc 转 Typst 失败：{p_conv.stderr.strip()}")

    body_text = body_typ.read_text(encoding="utf-8")
    out_pdf = cfg.build_dir / f"{cfg.slug}-{cfg.paper}.pdf"
    main_typ = work_dir / "main.typ"

    if not is_kdp and cfg.theme != "kdp-nonfiction":
        main_typ.write_text(
            f"""#import "theme.typ": inkpress-book
#let horizontalrule = align(center, line(length: 36%, stroke: 0.45pt + rgb("#CFC8BC")))

#show: inkpress-book.with(
  title: "{_typst_escape(cfg.title)}",
  subtitle: "{_typst_escape(cfg.subtitle)}",
  author: "{_typst_escape(cfg.author)}",
  publisher: "{_typst_escape(cfg.publisher)}",
  version: "{_typst_escape(cfg.version)}",
  date: "{_typst_escape(cfg.date)}",
  license: "{_typst_escape(cfg.license)}",
  paper: "{_typst_escape(cfg.paper)}",
  pad-even-pages: {"true" if cfg.pad_even_pages else "false"},
  cover-image: "{_typst_escape(cover_image_rel)}",
)

{body_text}
""",
            encoding="utf-8",
        )
        _compile_typst(typst_bin, cfg.root, main_typ, out_pdf)
        return out_pdf

    # KDP mode (or kdp-nonfiction theme): deterministic 2-pass dynamic gutter convergence (max 3 passes)
    trim_w_in, trim_h_in = get_kdp_trim_in(cfg.paper, cfg.binding)
    page_w_in = trim_w_in + (0.125 if kdp_bleed else 0.0)
    page_h_in = trim_h_in + (0.25 if kdp_bleed else 0.0)
    trim_w_mm = round(page_w_in * INCH_TO_MM, 2)
    trim_h_mm = round(page_h_in * INCH_TO_MM, 2)

    margins = calculate_kdp_interior_margins_mm(120, bleed=kdp_bleed, safety=True)
    locked_inside_mm = margins["inside_mm"]

    for _attempt in range(3):
        extra_args = ""
        if cfg.theme == "kdp-nonfiction":
            extra_args = (
                f'  isbn: "{_typst_escape(cfg.isbn)}",\n'
                f"  trim-width-mm: {trim_w_mm:.2f},\n"
                f"  trim-height-mm: {trim_h_mm:.2f},\n"
                f"  inside-margin-mm: {locked_inside_mm:.2f},\n"
                f"  outside-margin-mm: {margins['outside_mm']:.2f},\n"
                f"  top-margin-mm: {margins['top_mm']:.2f},\n"
                f"  bottom-margin-mm: {margins['bottom_mm']:.2f},\n"
                f'  kdp-mode: {"true" if is_kdp else "false"},\n'
            )

        main_typ.write_text(
            f"""#import "theme.typ": inkpress-book
#let horizontalrule = align(center, line(length: 36%, stroke: 0.75pt + rgb("#222222")))

#show: inkpress-book.with(
  title: "{_typst_escape(cfg.title)}",
  subtitle: "{_typst_escape(cfg.subtitle)}",
  author: "{_typst_escape(cfg.author)}",
  publisher: "{_typst_escape(cfg.publisher)}",
  version: "{_typst_escape(cfg.version)}",
  date: "{_typst_escape(cfg.date)}",
  license: "{_typst_escape(cfg.license)}",
  paper: "{_typst_escape(cfg.paper)}",
{extra_args}  pad-even-pages: {"true" if cfg.pad_even_pages else "false"},
  cover-image: "{_typst_escape(cover_image_rel)}",
)

{body_text}
""",
            encoding="utf-8",
        )
        _compile_typst(typst_bin, cfg.root, main_typ, out_pdf)

        actual_pages = len(PdfReader(str(out_pdf)).pages)
        needed = calculate_kdp_interior_margins_mm(actual_pages, bleed=kdp_bleed, safety=True)
        # Monotonic lock: if actual page count requires a wider gutter tier, recompile;
        # never shrink back (prevents oscillation across tier boundaries like 150/151).
        if needed["inside_mm"] <= locked_inside_mm + 1e-6:
            break
        locked_inside_mm = needed["inside_mm"]

    return out_pdf
