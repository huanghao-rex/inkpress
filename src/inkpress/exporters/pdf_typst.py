"""Print-ready PDF exporter using Pandoc (Markdown -> Typst) + Typst 0.15."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from inkpress.assembler import AssembledBook, resolve_root_relative_links
from inkpress.exporters import resolve_theme_dir
from inkpress.exporters.cover import ensure_cover_image
from inkpress.font_presets import render_typst_fonts_module
from inkpress.fonts import typst_font_args


def _typst_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def export_pdf(book: AssembledBook) -> Path:
    pandoc_bin = shutil.which("pandoc")
    typst_bin = shutil.which("typst")
    if not pandoc_bin:
        raise RuntimeError("未找到 pandoc，请先安装（macOS: brew install pandoc）")
    if not typst_bin:
        raise RuntimeError("未找到 typst，请先安装（macOS: brew install typst）")

    cfg = book.config
    theme_dir = resolve_theme_dir(cfg)
    print_typ = theme_dir / "print.typ"
    if not print_typ.is_file():
        raise FileNotFoundError(f"主题缺少 print.typ：{print_typ}")

    work_dir = cfg.build_dir / "_typst"
    work_dir.mkdir(parents=True, exist_ok=True)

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

    cover_image_rel = ""
    if cfg.pdf_cover:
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
    main_typ = work_dir / "main.typ"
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

    out_pdf = cfg.build_dir / f"{cfg.slug}-{cfg.paper}.pdf"
    p_typst = subprocess.run(
        [
            typst_bin,
            "compile",
            *typst_font_args(cfg.root, ignore_system_fonts=True),
            str(main_typ),
            str(out_pdf),
        ],
        capture_output=True,
        text=True,
    )
    if p_typst.returncode != 0:
        raise RuntimeError(f"Typst 编译 PDF 失败：{p_typst.stderr.strip()}")

    return out_pdf
