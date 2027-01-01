"""Standard EPUB 3 exporter using Pandoc."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import yaml

from inkpress.assembler import AssembledBook, resolve_root_relative_links
from inkpress.exporters import resolve_theme_dir
from inkpress.exporters.cover import ensure_cover_image
from inkpress.webfonts import build_epub_font_bundle, inject_epub_bundle_files


def export_epub(book: AssembledBook) -> Path:
    pandoc_bin = shutil.which("pandoc")
    if not pandoc_bin:
        raise RuntimeError("未找到 pandoc，请先安装（macOS: brew install pandoc）")

    cfg = book.config
    theme_dir = resolve_theme_dir(cfg)
    epub_css = theme_dir / "epub.css"
    if not epub_css.is_file():
        raise FileNotFoundError(f"主题缺少 epub.css：{epub_css}")

    work_dir = cfg.build_dir / "_epub"
    work_dir.mkdir(parents=True, exist_ok=True)

    cover_path = ensure_cover_image(cfg, work_dir)
    manuscript_tmp = work_dir / "manuscript.md"
    manuscript_tmp.write_text(
        resolve_root_relative_links(book.manuscript_md, cfg.site_base_url),
        encoding="utf-8",
    )

    css_to_use = epub_css
    bundle: dict = {"enabled": False, "fonts": [], "css": "", "extra_zip_files": {}}
    if cfg.epub_embed_fonts in ("accent", "full"):
        bundle = build_epub_font_bundle(book, work_dir, mode=cfg.epub_embed_fonts)
        if bundle.get("enabled") and bundle.get("css"):
            combined_css = work_dir / "epub-combined.css"
            base_css = epub_css.read_text(encoding="utf-8")
            combined_css.write_text(
                f"{bundle['css']}\n\n{base_css}",
                encoding="utf-8",
            )
            css_to_use = combined_css

    meta = {
        "title": cfg.title,
        "author": cfg.author,
        "lang": cfg.lang,
        "publisher": cfg.publisher,
        "rights": cfg.license,
    }
    if cfg.subtitle:
        meta["subtitle"] = cfg.subtitle
    if cfg.date:
        meta["date"] = cfg.date
    if cfg.description:
        meta["description"] = cfg.description

    meta_path = work_dir / "metadata.yaml"
    meta_path.write_text(
        yaml.safe_dump(meta, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    out_epub = cfg.build_dir / f"{cfg.slug}.epub"
    cmd = [
        pandoc_bin,
        str(manuscript_tmp),
        "--from=gfm+footnotes",
        "--to=epub3",
        f"--metadata-file={meta_path}",
        f"--css={css_to_use}",
        f"--epub-cover-image={cover_path}",
        "--toc",
        "--toc-depth=2",
        "--split-level=1",
        f"--resource-path={cfg.root}:{cfg.assets_dir}",
    ]
    if bundle.get("enabled"):
        for font_path in bundle.get("fonts", []):
            cmd.append(f"--epub-embed-font={font_path}")
    cmd.extend(["-o", str(out_epub)])

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Pandoc 生成 EPUB 3 失败：{proc.stderr.strip()}")

    if bundle.get("enabled") and bundle.get("extra_zip_files"):
        inject_epub_bundle_files(out_epub, bundle["extra_zip_files"])

    return out_epub
