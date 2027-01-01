"""Web exporter supporting huanghao.ink sync bundle and pure-CSS 3D standalone HTML reader."""

from __future__ import annotations

import html
import json
import shutil
from pathlib import Path
from typing import Any

from markdown_it import MarkdownIt
from mdit_py_plugins.footnote import footnote_plugin
from pypdf import PdfReader

from inkpress.assembler import AssembledBook, resolve_root_relative_links
from inkpress.exporters import resolve_theme_dir
from inkpress.exporters.cover import (
    build_cover_contact_sheet,
    compute_cover_sha256,
    ensure_cover_image,
    export_share_card,
)
from inkpress.exporters.cover_wrap import calculate_spine_mm
from inkpress.webfonts import build_web_font_bundle


def _resolve_spine_and_pages(book: AssembledBook) -> tuple[float | None, int | None, dict[str, Any] | None]:
    """Read real spine_mm and pages from wrap-meta.json or built PDF if available."""
    cfg = book.config
    wrap_meta_path = cfg.build_dir / "_cover_wrap" / "wrap-meta.json"
    if wrap_meta_path.is_file():
        try:
            wm = json.loads(wrap_meta_path.read_text(encoding="utf-8"))
            spine = float(wm["spine_mm"]) if wm.get("spine_mm") is not None else None
            pages = int(wm["pages"]) if wm.get("pages") is not None else None
            return spine, pages, wm
        except Exception:
            pass

    pdf_path = cfg.build_dir / f"{cfg.slug}-{cfg.paper}.pdf"
    if pdf_path.is_file():
        try:
            pages = len(PdfReader(str(pdf_path)).pages)
            spine = calculate_spine_mm(pages, 80, binding="paperback")
            return spine, pages, None
        except Exception:
            pass

    return None, None, None


def _spine_mm_to_px(spine_mm: float | None) -> int:
    """Map real spine_mm linearly to CSS 3D thickness (10px-26px; default 14px when unknown)."""
    if spine_mm is None:
        return 14
    px = round(10.0 + max(0.0, spine_mm - 3.0) * 0.65)
    return max(10, min(26, px))


def _ensure_cover_suite(book: AssembledBook) -> dict[str, Path]:
    """Ensure cover PNG/WebP, 1200x630 share card, and 4-in-1 contact sheet exist in build/_cover."""
    cfg = book.config
    cover_dir = cfg.build_dir / "_cover"
    cover_png = ensure_cover_image(cfg, cover_dir)
    cover_webp = cover_dir / f"{cfg.slug}-cover.webp"
    share_paths = export_share_card(cfg, cover_png, cover_dir)

    wrap_preview = cfg.build_dir / "_cover_wrap" / "wrap-preview.png"
    _, _, wrap_meta = _resolve_spine_and_pages(book)
    contact_sheet = build_cover_contact_sheet(
        cfg,
        cover_dir,
        cover_path=cover_png,
        share_path=share_paths["png"],
        wrap_preview_path=wrap_preview if wrap_preview.is_file() else None,
        wrap_meta=wrap_meta,
    )
    return {
        "cover_png": cover_png,
        "cover_webp": cover_webp,
        "share_png": share_paths["png"],
        "share_webp": share_paths["webp"],
        "contact_sheet": contact_sheet,
    }


def export_web(book: AssembledBook) -> dict[str, Path]:
    cfg = book.config
    outputs: dict[str, Path] = {}
    suite = _ensure_cover_suite(book)
    outputs["contact_sheet"] = suite["contact_sheet"]

    if cfg.web_mode in ("huanghao", "both"):
        outputs["huanghao_dir"] = _export_huanghao_bundle(book, suite=suite)
    if cfg.web_mode in ("standalone", "both"):
        outputs["standalone_html"] = _export_standalone_html(book, suite=suite)

    return outputs


def _export_huanghao_bundle(book: AssembledBook, *, suite: dict[str, Path] | None = None) -> Path:
    cfg = book.config
    suite = suite or _ensure_cover_suite(book)
    out_dir = cfg.build_dir / "web" / "huanghao"
    out_dir.mkdir(parents=True, exist_ok=True)

    header_lines = [f"# {cfg.title}", ""]
    if cfg.subtitle:
        header_lines.extend([cfg.subtitle, ""])
    meta_parts = [f"{cfg.author} 著"]
    if cfg.version:
        meta_parts.append(cfg.version)
    if cfg.date:
        meta_parts.append(cfg.date)
    header_lines.extend([" · ".join(meta_parts), "", "---", ""])

    full_md = "\n".join(header_lines) + book.manuscript_md
    md_path = out_dir / f"{cfg.slug}.md"
    md_path.write_text(full_md, encoding="utf-8")

    dest_assets = out_dir / "assets"
    if cfg.assets_dir.is_dir():
        if dest_assets.exists():
            shutil.rmtree(dest_assets)
        shutil.copytree(cfg.assets_dir, dest_assets)
    else:
        dest_assets.mkdir(parents=True, exist_ok=True)

    cover_webp_rel = f"assets/{cfg.slug}-cover.webp"
    share_webp_rel = f"assets/{cfg.slug}-share.webp"
    if suite["cover_webp"].is_file():
        shutil.copy2(suite["cover_webp"], out_dir / cover_webp_rel)
    if suite["share_webp"].is_file():
        shutil.copy2(suite["share_webp"], out_dir / share_webp_rel)

    spine_mm, pages, _ = _resolve_spine_and_pages(book)
    cover_sha = compute_cover_sha256(cfg)

    manifest = {
        "schema": "inkpress-huanghao-v1",
        "slug": cfg.slug,
        "title": cfg.title,
        "subtitle": cfg.subtitle,
        "author": cfg.author,
        "version": cfg.version,
        "date": cfg.date,
        "license": cfg.license,
        "series": cfg.series,
        "binding": cfg.binding,
        "pages": pages,
        "spine_mm": spine_mm,
        "manuscript_sha256": book.manuscript_sha256,
        "cover_sha256": cover_sha,
        "cover_webp": cover_webp_rel,
        "share_webp": share_webp_rel,
        "cjk_chars": book.total_cjk_chars,
        "latin_words": book.total_latin_words,
        "target_file": f"content/library/{cfg.slug}.md",
        "chapters": [
            {"index": c.index, "slug": c.slug, "title": c.title, "cjk_chars": c.cjk_chars}
            for c in book.chapters
        ],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return out_dir


def _export_standalone_html(book: AssembledBook, *, suite: dict[str, Path] | None = None) -> Path:
    cfg = book.config
    suite = suite or _ensure_cover_suite(book)
    theme_dir = resolve_theme_dir(cfg)
    theme_vars = (theme_dir / "web.css").read_text(encoding="utf-8") if (theme_dir / "web.css").is_file() else ""

    out_dir = cfg.build_dir / "web" / "standalone"
    out_dir.mkdir(parents=True, exist_ok=True)
    dest_assets = out_dir / "assets"
    if cfg.assets_dir.is_dir():
        if dest_assets.exists():
            shutil.rmtree(dest_assets)
        shutil.copytree(cfg.assets_dir, dest_assets)
    else:
        dest_assets.mkdir(parents=True, exist_ok=True)

    cover_src = suite["cover_png"]
    cover_ext = cover_src.suffix.lower() or ".png"
    cover_dest = dest_assets / f"cover{cover_ext}"
    if cover_src.resolve() != cover_dest.resolve():
        shutil.copy2(cover_src, cover_dest)
    cover_rel = f"assets/{cover_dest.name}"

    spine_mm, _, _ = _resolve_spine_and_pages(book)
    thickness_px = _spine_mm_to_px(spine_mm)
    thickness_half_px = round(thickness_px / 2.0, 1)

    md = MarkdownIt("gfm-like", {"html": False, "typographer": True, "linkify": False}).use(footnote_plugin)

    toc_items: list[str] = []
    sections: list[str] = []
    for ch in book.chapters:
        toc_items.append(
            f'<li><a href="#{ch.slug}">{html.escape(ch.title)}</a></li>'
        )
        rendered = md.render(resolve_root_relative_links(ch.body, cfg.site_base_url))
        sections.append(
            f'<section id="{ch.slug}" class="chapter" data-chapter-title="{html.escape(ch.title)}">{rendered}</section>'
        )

    subtitle_html = f"<p class=\"book-head-sub\">{html.escape(cfg.subtitle)}</p>" if cfg.subtitle else ""

    webfont_css = ""
    webfont_notice = ""
    if cfg.web_embed_fonts:
        wf_bundle = build_web_font_bundle(book, dest_assets / "fonts")
        if wf_bundle.get("enabled") and wf_bundle.get("css"):
            webfont_css = wf_bundle["css"] + "\n"
            if wf_bundle.get("licenses"):
                webfont_notice = ' · 内嵌字体遵循 <a href="assets/fonts/licenses/">SIL OFL 1.1</a>'

    page_html = f"""<!doctype html>
<html lang="{html.escape(cfg.lang)}" data-mode="light" data-size="md">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="inkpress-manuscript-sha256" content="{html.escape(book.manuscript_sha256)}">
  <title>{html.escape(cfg.title)} — {html.escape(cfg.author)}</title>
  <style>
{webfont_css}{theme_vars}
* {{ box-sizing: border-box; }}
html {{ scroll-behavior: smooth; }}
html[data-size="sm"] main {{ font-size: 0.94rem; }}
html[data-size="md"] main {{ font-size: 1.04rem; }}
html[data-size="lg"] main {{ font-size: 1.18rem; }}
.progress-bar {{
  position: fixed;
  top: 0;
  left: 0;
  height: 3px;
  width: 0%;
  background: var(--accent);
  z-index: 100;
  transition: width 0.08s linear;
}}
body {{
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: "Noto Serif CJK SC", "Source Serif 4", serif;
  line-height: 1.82;
  display: grid;
  grid-template-columns: 292px minmax(0, 1fr);
  min-height: 100vh;
}}
aside {{
  position: sticky;
  top: 0;
  height: 100vh;
  overflow-y: auto;
  padding: 28px 22px;
  background: var(--surface);
  border-right: 1px solid var(--border);
  font-family: "Inter", "Noto Sans CJK SC", sans-serif;
}}
.aside-top {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }}
.brand {{ font-size: 1.05rem; font-weight: 700; margin: 0 0 4px; }}
.sub {{ font-size: 0.82rem; color: var(--muted); margin: 0 0 14px; }}
.toc-toggle {{
  display: none;
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink);
  padding: 5px 10px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.8rem;
  white-space: nowrap;
}}
.controls {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }}
.controls button {{
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink);
  padding: 4px 9px;
  border-radius: 6px;
  cursor: pointer;
  font-size: 0.78rem;
}}
.controls button.active {{
  border-color: var(--accent);
  color: var(--accent);
  font-weight: 600;
}}
.search-box {{ margin-bottom: 14px; }}
.search-input-wrap {{
  position: relative;
  display: flex;
  align-items: center;
}}
.search-input-wrap input {{
  width: 100%;
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink);
  padding: 7px 28px 7px 10px;
  border-radius: 6px;
  font-size: 0.84rem;
  outline: none;
}}
.search-input-wrap input:focus {{
  border-color: var(--accent);
}}
.search-clear {{
  position: absolute;
  right: 6px;
  border: none;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  font-size: 0.9rem;
  padding: 2px 4px;
  line-height: 1;
}}
.search-clear:hover {{ color: var(--ink); }}
.search-meta {{
  font-size: 0.76rem;
  color: var(--muted);
  margin: 6px 2px 0;
}}
.search-results {{
  margin: 8px 0 14px;
  max-height: 46vh;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--bg);
  padding: 6px;
}}
.search-group-title {{
  font-size: 0.76rem;
  font-weight: 700;
  color: var(--muted);
  padding: 6px 6px 4px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 4px;
}}
.search-hit {{
  display: block;
  width: 100%;
  text-align: left;
  border: none;
  background: transparent;
  color: var(--ink);
  padding: 6px 8px;
  border-radius: 5px;
  cursor: pointer;
  font-size: 0.8rem;
  line-height: 1.5;
  margin-bottom: 2px;
}}
.search-hit:hover,
.search-hit.current {{
  background: var(--surface);
  outline: 1px solid var(--accent);
}}
.search-hit mark {{
  background: rgba(158, 42, 43, 0.2);
  color: inherit;
  padding: 0 2px;
  border-radius: 2px;
  font-weight: 600;
}}
.search-empty {{
  padding: 12px 8px;
  font-size: 0.8rem;
  color: var(--muted);
  text-align: center;
}}
.search-flash {{
  background: rgba(158, 42, 43, 0.14);
  border-radius: 4px;
  transition: background 0.6s ease;
}}
nav ul {{ list-style: none; padding: 0; margin: 0; }}
nav li {{ margin: 6px 0; }}
nav a {{
  color: var(--ink);
  text-decoration: none;
  font-size: 0.88rem;
  line-height: 1.45;
  display: block;
  padding: 3px 8px;
  border-radius: 5px;
  border-left: 2px solid transparent;
}}
nav a:hover {{ color: var(--accent); }}
nav a.active {{
  color: var(--accent);
  border-left-color: var(--accent);
  background: var(--bg);
  font-weight: 600;
}}
main {{ max-width: 740px; width: 100%; margin: 0 auto; padding: 48px 32px 96px; }}
header.book-head {{
  display: flex;
  align-items: flex-start;
  gap: 32px;
  border-bottom: 1px solid var(--border);
  padding-bottom: 30px;
  margin-bottom: 40px;
}}
/* Pure CSS 3D hardcover book volume (zero JS, thickness driven by --book3d-thickness) */
.book-head-cover {{
  flex: 0 0 144px;
  perspective: 900px;
  padding: 6px 10px 10px 0;
}}
.book3d-volume {{
  position: relative;
  width: 132px;
  aspect-ratio: 2 / 3;
  transform-style: preserve-3d;
  transform: rotateY(-18deg);
  transition: transform 0.35s cubic-bezier(0.22, 1, 0.36, 1);
}}
.book-head-cover:hover .book3d-volume {{
  transform: rotateY(-5deg) translateY(-3px);
}}
.book3d-volume::before {{
  content: "";
  position: absolute;
  top: 3px;
  bottom: 3px;
  right: 0;
  width: var(--book3d-thickness, 14px);
  background: repeating-linear-gradient(
    90deg,
    #f7f3ea 0px,
    #f7f3ea 1px,
    #e5dfd2 1px,
    #e5dfd2 2px
  );
  border-top: 1px solid rgba(28, 27, 25, 0.14);
  border-bottom: 1px solid rgba(28, 27, 25, 0.14);
  transform-origin: right center;
  transform: rotateY(90deg) translateX(var(--book3d-thickness-half, 7px));
  pointer-events: none;
}}
.book3d-volume::after {{
  content: "";
  position: absolute;
  inset: 0;
  border-radius: 2px 5px 5px 2px;
  background: #232220;
  transform: translateZ(calc(var(--book3d-thickness, 14px) * -1));
  box-shadow: 10px 14px 26px rgba(0, 0, 0, 0.22);
  pointer-events: none;
}}
.book-head-cover img {{
  position: relative;
  z-index: 2;
  display: block;
  width: 132px;
  aspect-ratio: 2 / 3;
  object-fit: cover;
  border-radius: 2px 5px 5px 2px;
  border: 1px solid var(--border);
  backface-visibility: hidden;
  box-shadow: inset 8px 0 12px rgba(0, 0, 0, 0.08);
}}
@media (prefers-reduced-motion: reduce) {{
  .book3d-volume,
  .book-head-cover:hover .book3d-volume {{
    transform: none;
    transition: none;
  }}
}}
.book-head-meta {{
  flex: 1 1 auto;
  min-width: 0;
}}
header.book-head h1 {{ font-size: 2rem; line-height: 1.28; margin: 0 0 10px; border: none; padding: 0; }}
header.book-head p {{ margin: 5px 0; color: var(--muted); text-indent: 0; text-align: left; }}
.book-head-byline {{ font-size: 0.9rem; margin-top: 12px; }}
section.chapter {{ margin-bottom: 56px; scroll-margin-top: 24px; }}
section.chapter h1 {{ font-size: 1.55rem; border-top: 2px solid var(--accent); padding-top: 14px; margin: 40px 0 18px; }}
section.chapter h2 {{ font-size: 1.2rem; margin: 28px 0 12px; }}
p {{ margin: 0 0 1.05em; text-align: justify; }}
blockquote {{ margin: 1.2em 0; padding: 10px 16px; border-left: 3px solid var(--accent); background: var(--surface); }}
table {{ width: 100%; border-collapse: collapse; margin: 1.3em 0; font-size: 0.92rem; }}
th, td {{ padding: 8px 10px; border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
th {{ background: var(--surface); font-weight: 700; }}
img {{ max-width: 100%; height: auto; border-radius: 4px; }}
code {{ font-family: "JetBrains Mono", "LXGW WenKai Mono Lite", monospace; font-size: 0.88em; background: var(--surface); padding: 1px 4px; border-radius: 3px; }}
pre {{ background: var(--surface); padding: 14px; border-radius: 6px; overflow-x: auto; }}
pre code {{ background: transparent; padding: 0; }}
a {{ color: var(--accent); }}
footer {{ margin-top: 64px; padding-top: 20px; border-top: 1px solid var(--border); font-size: 0.82rem; color: var(--muted); font-family: "Inter", "Noto Sans CJK SC", sans-serif; }}
@media (max-width: 860px) {{
  body {{ grid-template-columns: 1fr; }}
  aside {{ position: sticky; top: 0; height: auto; z-index: 50; padding: 14px 18px; border-right: none; border-bottom: 1px solid var(--border); }}
  .toc-toggle {{ display: inline-block; }}
  .toc-panel {{ display: none; margin-top: 12px; max-height: 68vh; overflow-y: auto; }}
  aside.open .toc-panel {{ display: block; }}
  main {{ padding: 28px 20px 64px; }}
  header.book-head {{ flex-direction: column; align-items: center; text-align: center; gap: 18px; }}
  header.book-head p {{ text-align: center; }}
  .book-head-cover {{ flex: 0 0 auto; padding: 6px 0 10px; }}
  .book3d-volume, .book-head-cover img {{ width: 112px; }}
}}
  </style>
</head>
<body>
  <div class="progress-bar" id="progressBar"></div>
  <aside id="sidebar">
    <div class="aside-top">
      <div>
        <div class="brand">{html.escape(cfg.title)}</div>
        <div class="sub">{html.escape(cfg.author)} · {html.escape(cfg.version)}</div>
      </div>
      <button class="toc-toggle" id="tocToggle" type="button" aria-expanded="false">目录</button>
    </div>
    <div class="toc-panel" id="tocPanel">
      <div class="controls" role="group" aria-label="阅读外观">
        <button data-mode-btn="light" onclick="setMode('light')">纸白</button>
        <button data-mode-btn="sepia" onclick="setMode('sepia')">护眼</button>
        <button data-mode-btn="dark" onclick="setMode('dark')">夜间</button>
        <button data-size-btn="sm" onclick="setSize('sm')">小字</button>
        <button data-size-btn="md" onclick="setSize('md')">标准</button>
        <button data-size-btn="lg" onclick="setSize('lg')">大字</button>
      </div>
      <div class="search-box" role="search">
        <div class="search-input-wrap">
          <input id="searchInput" type="search" placeholder="搜索全书（按 / 聚焦）" aria-label="全文搜索" autocomplete="off">
          <button id="searchClear" class="search-clear" type="button" title="清空搜索 (Esc)" hidden>×</button>
        </div>
        <div id="searchMeta" class="search-meta" hidden></div>
        <div id="searchResults" class="search-results" hidden></div>
      </div>
      <nav><ul>{''.join(toc_items)}</ul></nav>
    </div>
  </aside>
  <main>
    <header class="book-head">
      <div class="book-head-cover">
        <div class="book3d-volume" style="--book3d-thickness: {thickness_px}px; --book3d-thickness-half: {thickness_half_px}px;">
          <img src="{html.escape(cover_rel)}" alt="{html.escape(cfg.title)} 封面" loading="eager">
        </div>
      </div>
      <div class="book-head-meta">
        <h1>{html.escape(cfg.title)}</h1>
        {subtitle_html}
        <p class="book-head-byline">{html.escape(cfg.author)} 著 · {html.escape(cfg.version)} {html.escape(cfg.date)}</p>
      </div>
    </header>
    {''.join(sections)}
    <footer>由 Inkpress（墨印）单源构建 · 许可协议：{html.escape(cfg.license)}{webfont_notice} · 源稿指纹：{book.manuscript_sha256[:12]}</footer>
  </main>
  <script>
    (function() {{
      const slug = {json.dumps(cfg.slug)};
      const KEY_MODE = 'inkpress:' + slug + ':mode';
      const KEY_SIZE = 'inkpress:' + slug + ':size';
      const KEY_SCROLL = 'inkpress:' + slug + ':scroll';

      function syncButtons(attr, val) {{
        document.querySelectorAll('[data-' + attr + '-btn]').forEach(function(btn) {{
          btn.classList.toggle('active', btn.getAttribute('data-' + attr + '-btn') === val);
        }});
      }}

      window.setMode = function(m) {{
        document.documentElement.setAttribute('data-mode', m);
        syncButtons('mode', m);
        try {{ localStorage.setItem(KEY_MODE, m); }} catch (e) {{}}
      }};

      window.setSize = function(s) {{
        document.documentElement.setAttribute('data-size', s);
        syncButtons('size', s);
        try {{ localStorage.setItem(KEY_SIZE, s); }} catch (e) {{}}
      }};

      try {{
        setMode(localStorage.getItem(KEY_MODE) || 'light');
        setSize(localStorage.getItem(KEY_SIZE) || 'md');
      }} catch (e) {{
        setMode('light');
        setSize('md');
      }}

      const sidebar = document.getElementById('sidebar');
      const tocToggle = document.getElementById('tocToggle');
      function closeDrawer() {{
        sidebar.classList.remove('open');
        if (tocToggle) tocToggle.setAttribute('aria-expanded', 'false');
      }}
      if (tocToggle) {{
        tocToggle.addEventListener('click', function() {{
          const open = sidebar.classList.toggle('open');
          tocToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        }});
      }}
      document.querySelectorAll('nav a').forEach(function(a) {{
        a.addEventListener('click', closeDrawer);
      }});

      const bar = document.getElementById('progressBar');
      let saveTimer = null;
      function updateProgress() {{
        const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
        const pct = Math.min(100, Math.max(0, (window.scrollY / maxScroll) * 100));
        if (bar) bar.style.width = pct.toFixed(2) + '%';
        clearTimeout(saveTimer);
        saveTimer = setTimeout(function() {{
          try {{ localStorage.setItem(KEY_SCROLL, String(Math.round(window.scrollY))); }} catch (e) {{}}
        }}, 200);
      }}
      window.addEventListener('scroll', updateProgress, {{ passive: true }});

      if (!window.location.hash) {{
        try {{
          const saved = parseInt(localStorage.getItem(KEY_SCROLL) || '0', 10);
          if (saved > 120) window.scrollTo(0, saved);
        }} catch (e) {{}}
      }}
      updateProgress();

      const navLinks = Array.from(document.querySelectorAll('nav a'));
      const sections = Array.from(document.querySelectorAll('section.chapter'));
      if ('IntersectionObserver' in window && sections.length) {{
        const observer = new IntersectionObserver(function(entries) {{
          entries.forEach(function(entry) {{
            if (entry.isIntersecting) {{
              const id = '#' + entry.target.id;
              navLinks.forEach(function(a) {{
                a.classList.toggle('active', a.getAttribute('href') === id);
              }});
            }}
          }});
        }}, {{ rootMargin: '-15% 0px -70% 0px' }});
        sections.forEach(function(sec) {{ observer.observe(sec); }});
      }}

      const searchInput = document.getElementById('searchInput');
      const searchClear = document.getElementById('searchClear');
      const searchMeta = document.getElementById('searchMeta');
      const searchResults = document.getElementById('searchResults');
      const searchBlocks = [];
      sections.forEach(function(sec) {{
        const chTitle = sec.getAttribute('data-chapter-title') || sec.id;
        sec.querySelectorAll('h1, h2, h3, h4, p, li, blockquote, td, th, pre').forEach(function(el) {{
          const raw = (el.textContent || '').replace(/\\s+/g, ' ').trim();
          if (raw) {{
            searchBlocks.push({{
              chapterId: sec.id,
              chapterTitle: chTitle,
              el: el,
              text: raw,
              lower: raw.toLowerCase()
            }});
          }}
        }});
      }});

      function escapeHtml(s) {{
        return s.replace(/[&<>"']/g, function(ch) {{
          return ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[ch];
        }});
      }}

      let currentHits = [];
      let activeHitIdx = -1;
      let flashTimer = null;
      let lastFlashed = null;

      function focusHit(idx, shouldCloseDrawer) {{
        if (!currentHits.length) return;
        activeHitIdx = ((idx % currentHits.length) + currentHits.length) % currentHits.length;
        const hit = currentHits[activeHitIdx];
        searchResults.querySelectorAll('.search-hit').forEach(function(btn, i) {{
          btn.classList.toggle('current', i === activeHitIdx);
          if (i === activeHitIdx) {{
            btn.scrollIntoView({{ block: 'nearest' }});
          }}
        }});
        if (lastFlashed) lastFlashed.classList.remove('search-flash');
        hit.el.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
        hit.el.classList.add('search-flash');
        lastFlashed = hit.el;
        clearTimeout(flashTimer);
        flashTimer = setTimeout(function() {{
          if (lastFlashed) lastFlashed.classList.remove('search-flash');
        }}, 2200);
        if (shouldCloseDrawer) closeDrawer();
      }}

      function clearSearch(blurInput) {{
        if (!searchInput) return;
        searchInput.value = '';
        currentHits = [];
        activeHitIdx = -1;
        searchResults.innerHTML = '';
        searchResults.hidden = true;
        searchMeta.hidden = true;
        searchClear.hidden = true;
        if (lastFlashed) lastFlashed.classList.remove('search-flash');
        if (blurInput) searchInput.blur();
      }}

      function runSearch() {{
        const q = (searchInput.value || '').trim();
        if (!q) {{
          clearSearch(false);
          return;
        }}
        searchClear.hidden = false;
        const qLower = q.toLowerCase();
        const grouped = new Map();
        currentHits = [];
        activeHitIdx = -1;

        for (let i = 0; i < searchBlocks.length; i++) {{
          const blk = searchBlocks[i];
          const pos = blk.lower.indexOf(qLower);
          if (pos === -1) continue;
          const start = Math.max(0, pos - 25);
          const end = Math.min(blk.text.length, pos + q.length + 25);
          const prefix = (start > 0 ? '…' : '') + escapeHtml(blk.text.slice(start, pos));
          const matchText = escapeHtml(blk.text.slice(pos, pos + q.length));
          const suffix = escapeHtml(blk.text.slice(pos + q.length, end)) + (end < blk.text.length ? '…' : '');
          const hitObj = {{
            el: blk.el,
            snippetHtml: prefix + '<mark>' + matchText + '</mark>' + suffix
          }};
          const hitIndex = currentHits.length;
          currentHits.push(hitObj);
          if (!grouped.has(blk.chapterTitle)) grouped.set(blk.chapterTitle, []);
          grouped.get(blk.chapterTitle).push({{ hitIndex: hitIndex, snippetHtml: hitObj.snippetHtml }});
        }}

        searchResults.hidden = false;
        searchMeta.hidden = false;
        if (!currentHits.length) {{
          searchMeta.textContent = '0 条匹配';
          searchResults.innerHTML = '<div class="search-empty">未找到包含「' + escapeHtml(q) + '」的内容</div>';
          return;
        }}

        searchMeta.textContent = '共 ' + currentHits.length + ' 处匹配（Enter 循环跳转，Esc 清空）';
        const parts = [];
        grouped.forEach(function(items, chTitle) {{
          parts.push('<div class="search-group-title">' + escapeHtml(chTitle) + '（' + items.length + '）</div>');
          items.forEach(function(item) {{
            parts.push('<button type="button" class="search-hit" data-hit-idx="' + item.hitIndex + '">' + item.snippetHtml + '</button>');
          }});
        }});
        searchResults.innerHTML = parts.join('');
        searchResults.querySelectorAll('.search-hit').forEach(function(btn) {{
          btn.addEventListener('click', function() {{
            focusHit(parseInt(btn.getAttribute('data-hit-idx'), 10), true);
          }});
        }});
      }}

      if (searchInput) {{
        let searchTimer = null;
        searchInput.addEventListener('input', function() {{
          clearTimeout(searchTimer);
          searchTimer = setTimeout(runSearch, 60);
        }});
        searchInput.addEventListener('keydown', function(e) {{
          if (e.key === 'Escape') {{
            e.preventDefault();
            clearSearch(true);
          }} else if (e.key === 'Enter' && currentHits.length) {{
            e.preventDefault();
            const step = e.shiftKey ? -1 : 1;
            const next = activeHitIdx === -1 ? 0 : activeHitIdx + step;
            focusHit(next, false);
          }}
        }});
      }}
      if (searchClear) {{
        searchClear.addEventListener('click', function() {{
          clearSearch(false);
          searchInput.focus();
        }});
      }}
      document.addEventListener('keydown', function(e) {{
        const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
        if (e.key === '/' && tag !== 'input' && tag !== 'textarea' && !e.ctrlKey && !e.metaKey && !e.altKey) {{
          e.preventDefault();
          sidebar.classList.add('open');
          if (tocToggle) tocToggle.setAttribute('aria-expanded', 'true');
          if (searchInput) {{
            searchInput.focus();
            searchInput.select();
          }}
        }} else if (e.key === 'Escape' && document.activeElement !== searchInput && searchInput && searchInput.value) {{
          clearSearch(false);
        }}
      }});
    }})();
  </script>
</body>
</html>
"""
    html_path = out_dir / "index.html"
    html_path.write_text(page_html, encoding="utf-8")
    return html_path
