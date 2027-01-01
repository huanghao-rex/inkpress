"""Web exporter supporting both huanghao.ink direct sync package and standalone HTML reader."""

from __future__ import annotations

import html
import json
import shutil
from pathlib import Path

from markdown_it import MarkdownIt
from mdit_py_plugins.footnote import footnote_plugin

from inkpress.assembler import AssembledBook, resolve_root_relative_links
from inkpress.exporters import resolve_theme_dir


def export_web(book: AssembledBook) -> dict[str, Path]:
    cfg = book.config
    outputs: dict[str, Path] = {}

    if cfg.web_mode in ("huanghao", "both"):
        outputs["huanghao_dir"] = _export_huanghao_bundle(book)
    if cfg.web_mode in ("standalone", "both"):
        outputs["standalone_html"] = _export_standalone_html(book)

    return outputs


def _export_huanghao_bundle(book: AssembledBook) -> Path:
    cfg = book.config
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

    manifest = {
        "schema": "inkpress-huanghao-v1",
        "slug": cfg.slug,
        "title": cfg.title,
        "subtitle": cfg.subtitle,
        "author": cfg.author,
        "version": cfg.version,
        "date": cfg.date,
        "license": cfg.license,
        "manuscript_sha256": book.manuscript_sha256,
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

    if cfg.assets_dir.is_dir():
        dest_assets = out_dir / "assets"
        if dest_assets.exists():
            shutil.rmtree(dest_assets)
        shutil.copytree(cfg.assets_dir, dest_assets)

    return out_dir


def _export_standalone_html(book: AssembledBook) -> Path:
    cfg = book.config
    theme_dir = resolve_theme_dir(cfg)
    theme_vars = (theme_dir / "web.css").read_text(encoding="utf-8") if (theme_dir / "web.css").is_file() else ""

    out_dir = cfg.build_dir / "web" / "standalone"
    out_dir.mkdir(parents=True, exist_ok=True)
    if cfg.assets_dir.is_dir():
        dest_assets = out_dir / "assets"
        if dest_assets.exists():
            shutil.rmtree(dest_assets)
        shutil.copytree(cfg.assets_dir, dest_assets)

    md = MarkdownIt("gfm-like", {"html": False, "typographer": True, "linkify": False}).use(footnote_plugin)

    toc_items: list[str] = []
    sections: list[str] = []
    for ch in book.chapters:
        toc_items.append(
            f'<li><a href="#{ch.slug}">{html.escape(ch.title)}</a></li>'
        )
        rendered = md.render(resolve_root_relative_links(ch.body, cfg.site_base_url))
        sections.append(f'<section id="{ch.slug}" class="chapter">{rendered}</section>')

    page_html = f"""<!doctype html>
<html lang="{html.escape(cfg.lang)}" data-mode="light" data-size="md">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(cfg.title)} — {html.escape(cfg.author)}</title>
  <style>
{theme_vars}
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
  font-family: "Noto Serif CJK SC", "Songti SC", Georgia, serif;
  line-height: 1.82;
  display: grid;
  grid-template-columns: 276px minmax(0, 1fr);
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
  font-family: -apple-system, "PingFang SC", sans-serif;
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
.controls {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 16px; }}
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
header.book-head {{ border-bottom: 1px solid var(--border); padding-bottom: 24px; margin-bottom: 40px; }}
header.book-head h1 {{ font-size: 2rem; margin: 0 0 8px; border: none; padding: 0; }}
header.book-head p {{ margin: 4px 0; color: var(--muted); text-indent: 0; }}
section.chapter {{ margin-bottom: 56px; scroll-margin-top: 24px; }}
section.chapter h1 {{ font-size: 1.55rem; border-top: 2px solid var(--accent); padding-top: 14px; margin: 40px 0 18px; }}
section.chapter h2 {{ font-size: 1.2rem; margin: 28px 0 12px; }}
p {{ margin: 0 0 1.05em; text-align: justify; }}
blockquote {{ margin: 1.2em 0; padding: 10px 16px; border-left: 3px solid var(--accent); background: var(--surface); }}
table {{ width: 100%; border-collapse: collapse; margin: 1.3em 0; font-size: 0.92rem; }}
th, td {{ padding: 8px 10px; border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
th {{ background: var(--surface); font-weight: 700; }}
img {{ max-width: 100%; height: auto; border-radius: 4px; }}
code {{ font-family: "LXGW WenKai Mono", Menlo, monospace; font-size: 0.88em; background: var(--surface); padding: 1px 4px; border-radius: 3px; }}
pre {{ background: var(--surface); padding: 14px; border-radius: 6px; overflow-x: auto; }}
pre code {{ background: transparent; padding: 0; }}
a {{ color: var(--accent); }}
footer {{ margin-top: 64px; padding-top: 20px; border-top: 1px solid var(--border); font-size: 0.82rem; color: var(--muted); font-family: -apple-system, sans-serif; }}
@media (max-width: 860px) {{
  body {{ grid-template-columns: 1fr; }}
  aside {{ position: sticky; top: 0; height: auto; z-index: 50; padding: 14px 18px; border-right: none; border-bottom: 1px solid var(--border); }}
  .toc-toggle {{ display: inline-block; }}
  .toc-panel {{ display: none; margin-top: 12px; max-height: 62vh; overflow-y: auto; }}
  aside.open .toc-panel {{ display: block; }}
  main {{ padding: 28px 20px 64px; }}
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
      <nav><ul>{''.join(toc_items)}</ul></nav>
    </div>
  </aside>
  <main>
    <header class="book-head">
      <h1>{html.escape(cfg.title)}</h1>
      <p>{html.escape(cfg.subtitle)}</p>
      <p>{html.escape(cfg.author)} 著 · {html.escape(cfg.version)} {html.escape(cfg.date)}</p>
    </header>
    {''.join(sections)}
    <footer>由 Inkpress（墨印）单源构建 · 许可协议：{html.escape(cfg.license)} · 源稿指纹：{book.manuscript_sha256[:12]}</footer>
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
      if (tocToggle) {{
        tocToggle.addEventListener('click', function() {{
          const open = sidebar.classList.toggle('open');
          tocToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
        }});
      }}
      document.querySelectorAll('nav a').forEach(function(a) {{
        a.addEventListener('click', function() {{
          sidebar.classList.remove('open');
          if (tocToggle) tocToggle.setAttribute('aria-expanded', 'false');
        }});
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
    }})();
  </script>
</body>
</html>
"""
    html_path = out_dir / "index.html"
    html_path.write_text(page_html, encoding="utf-8")
    return html_path
