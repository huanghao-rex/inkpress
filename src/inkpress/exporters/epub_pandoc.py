"""Standard EPUB 3 exporter using Pandoc."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import yaml

from inkpress.assembler import AssembledBook, resolve_root_relative_links
from inkpress.exporters import resolve_theme_dir
from inkpress.exporters.cover import ensure_cover_image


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
        f"--css={epub_css}",
        f"--epub-cover-image={cover_path}",
        "--toc",
        "--toc-depth=2",
        "--split-level=1",
        f"--resource-path={cfg.root}:{cfg.assets_dir}",
        "-o",
        str(out_epub),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Pandoc 生成 EPUB 3 失败：{proc.stderr.strip()}")

    return out_epub
