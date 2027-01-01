"""End-to-end and unit tests for Inkpress (墨印)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from inkpress.assembler import assemble_book
from inkpress.checks import PreflightReport
from inkpress.checks.preflight import run_preflight_checks
from inkpress.cli import main as cli_main
from inkpress.config import load_book_config


def test_init_and_check_clean_book(tmp_path: Path) -> None:
    book_dir = tmp_path / "demo-book"
    rc = cli_main(["init", str(book_dir), "--title", "测试书", "--author", "测试作者"])
    assert rc == 0
    assert (book_dir / "book.yaml").is_file()
    assert (book_dir / "chapters" / "00-preface.md").is_file()

    rc_check = cli_main(["check", str(book_dir)])
    assert rc_check == 0
    assert (book_dir / "build" / "preflight-report.md").is_file()
    assert (book_dir / "build" / "preflight-report.json").is_file()


def test_preflight_blocks_placeholders_and_missing_images(tmp_path: Path) -> None:
    book_dir = tmp_path / "bad-book"
    cli_main(["init", str(book_dir), "--title", "门禁测试", "--author", "测试作者"])

    ch = book_dir / "chapters" / "01-first-chapter.md"
    ch.write_text(
        "# 第一章 问题章节\n\n这里有一个 [TBD] 未决项。\n\n![缺图](assets/missing.png)\n",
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

    assert not report.passed
    codes = {i.code for i in report.items}
    assert "DISC-PLACEHOLDER" in codes
    assert "LINK-IMAGE-MISSING" in codes


def test_preflight_evidence_citation_check(tmp_path: Path) -> None:
    book_dir = tmp_path / "ev-book"
    cli_main(["init", str(book_dir), "--title", "证据测试", "--author", "测试作者"])
    ev = book_dir / "evidence"
    ev.mkdir()
    (ev / "references.bib").write_text("@book{valid2026,\n  title={Valid},\n}\n", encoding="utf-8")

    ch = book_dir / "chapters" / "01-first-chapter.md"
    ch.write_text("# 第一章\n\n引用存在 [@valid2026]，以及幽灵引用 [@ghost999]。\n", encoding="utf-8")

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
    assert not report.passed
    assert any(i.code == "EVID-MISSING-KEY" and "ghost999" in i.message for i in report.items)


def test_full_build_minimal_book(tmp_path: Path) -> None:
    book_dir = tmp_path / "build-book"
    cli_main(["init", str(book_dir), "--title", "完整构建", "--author", "黄昊"])
    rc = cli_main(["build", str(book_dir)])
    assert rc == 0

    build_dir = book_dir / "build"
    assert (build_dir / "build-book-a5.pdf").is_file()
    assert (build_dir / "build-book.epub").is_file()
    assert (build_dir / "web" / "standalone" / "index.html").is_file()
    assert (build_dir / "web" / "huanghao" / "build-book.md").is_file()

    manifest = json.loads((build_dir / "web" / "huanghao" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["slug"] == "build-book"
    assert manifest["schema"] == "inkpress-huanghao-v1"


def test_root_relative_links_resolved_for_epub() -> None:
    from inkpress.assembler import resolve_root_relative_links

    src = "详见 [联系我](/contact/) 和 [官网](https://huanghao.ink) 以及 ![图](/img/a.png)。\n\n```\n[代码里不改](/raw/)\n```\n"
    out = resolve_root_relative_links(src, "https://www.huanghao.ink/")
    assert "[联系我](https://www.huanghao.ink/contact/)" in out
    assert "[官网](https://huanghao.ink)" in out
    assert "![图](/img/a.png)" in out
    assert "[代码里不改](/raw/)" in out


def test_preflight_ignores_fenced_code_blocks(tmp_path: Path) -> None:
    book_dir = tmp_path / "code-book"
    cli_main(["init", str(book_dir), "--title", "代码书", "--author", "测试作者"])
    ch = book_dir / "chapters" / "01-first-chapter.md"
    ch.write_text(
        "# 第一章 代码示例\n\n正文干净无误。\n\n```python\n# TODO: [TBD] 毫无疑问\n# ![fake](assets/nope.png)\n```\n",
        encoding="utf-8",
    )
    rc = cli_main(["check", str(book_dir)])
    assert rc == 0
    report = json.loads((book_dir / "build" / "preflight-report.json").read_text(encoding="utf-8"))
    assert report["items"]
    assert all(item["level"] not in ("ERROR", "WARN") for item in report["items"])


def test_chapter_relative_image_and_clean_sans_even_pages(tmp_path: Path) -> None:
    from PIL import Image
    from pypdf import PdfReader

    book_dir = tmp_path / "img-book"
    cli_main(["init", str(book_dir), "--title", "配图测试书", "--author", "测试作者"])

    img_path = book_dir / "assets" / "diagram.png"
    Image.new("RGB", (320, 180), color="#9E2A2B").save(img_path, format="PNG")

    ch = book_dir / "chapters" / "01-first-chapter.md"
    ch.write_text(
        "# 第一章 带图章节\n\n下面是一张位于 assets/ 的相对路径插图：\n\n![示意图](../assets/diagram.png)\n",
        encoding="utf-8",
    )

    rc = cli_main(["build", str(book_dir), "--theme", "clean-sans", "--paper", "a5"])
    assert rc == 0

    pdf_path = book_dir / "build" / "img-book-a5.pdf"
    assert pdf_path.is_file()
    reader = PdfReader(str(pdf_path))
    assert len(reader.pages) % 2 == 0
    assert (book_dir / "build" / "img-book.epub").is_file()
    html_text = (book_dir / "build" / "web" / "standalone" / "index.html").read_text(encoding="utf-8")
    assert 'src="assets/diagram.png"' in html_text


def test_import_single_markdown_book(tmp_path: Path) -> None:
    src_md = tmp_path / "demo-guide.md"
    src_md.write_text(
        """# 示例单文件书

一本用于测试导入的书
黄昊 著

---

# 前言 起点

这是前言。

```bash
# 这不是章节标题
echo "hello"
```

# 第一章 行动

详见 [联系](/contact/)。
""",
        encoding="utf-8",
    )
    out_dir = tmp_path / "imported-book"
    rc = cli_main([
        "import",
        str(src_md),
        str(out_dir),
        "--author",
        "黄昊",
        "--site-base-url",
        "https://www.huanghao.ink",
    ])
    assert rc == 0
    cfg = load_book_config(out_dir)
    assert cfg.title == "示例单文件书"
    assert len(cfg.chapters) == 2

    rc_build = cli_main(["build", str(out_dir)])
    assert rc_build == 0
    report = json.loads((out_dir / "build" / "preflight-report.json").read_text(encoding="utf-8"))
    assert report["artifacts"]["pdf_pages"] % 2 == 0


def test_audio_script_plugin_and_standalone_reader_controls(tmp_path: Path) -> None:
    book_dir = tmp_path / "audio-book"
    cli_main(["init", str(book_dir), "--title", "有声书测试", "--author", "黄昊"])
    rc = cli_main(["build", str(book_dir), "--targets", "web,audio"])
    assert rc == 0

    audio_dir = book_dir / "build" / "audio"
    manifest = json.loads((audio_dir / "audio-manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "inkpress-audio-v1"
    assert len(manifest["chapters"]) == 2
    assert manifest["total_spoken_cjk_chars"] > 20

    script_file = audio_dir / manifest["chapters"][1]["script_file"]
    spoken = script_file.read_text(encoding="utf-8")
    assert "此处有一张对照表" in spoken
    assert "|" not in spoken

    runner = audio_dir / "run_qwen3_tts.sh"
    assert runner.is_file()
    proc = subprocess.run(["bash", str(runner), "--dry-run"], capture_output=True, text=True, check=True)
    assert "[DRY-RUN]" in proc.stdout

    html_text = (book_dir / "build" / "web" / "standalone" / "index.html").read_text(encoding="utf-8")
    assert "progressBar" in html_text
    assert "localStorage" in html_text
    assert "tocToggle" in html_text
    assert "setSize(" in html_text


def test_sync_site_and_import_manifest(tmp_path: Path) -> None:
    open_books = tmp_path / "open-books"
    (open_books / "book-a").mkdir(parents=True)
    (open_books / "book-a" / "book_full.md").write_text(
        "# 公开书测试\n\n作者：黄昊\n\n---\n\n# 第一章 开始\n\n真实交付内容。\n",
        encoding="utf-8",
    )
    (open_books / "secret").mkdir(parents=True)
    (open_books / "secret" / "private.md").write_text("# 私有书\n\n不应导入。\n", encoding="utf-8")

    manifest_path = open_books / "books-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "books": [
                    {
                        "open_books_dir": "book-a",
                        "open_books_entry": "book-a/book_full.md",
                        "current_title": "公开书测试",
                        "website_slug": "public-book",
                        "status": "published",
                    },
                    {
                        "open_books_dir": "secret",
                        "open_books_entry": "secret/private.md",
                        "current_title": "私有书",
                        "website_slug": "secret-book",
                        "status": "private",
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    workspace = tmp_path / "books-ws"
    rc_imp = cli_main(["import-manifest", str(manifest_path), "--out-root", str(workspace)])
    assert rc_imp == 0
    assert (workspace / "public-book" / "book.yaml").is_file()
    assert not (workspace / "secret-book").exists()

    rc_bld = cli_main(["build", str(workspace / "public-book"), "--targets", "web"])
    assert rc_bld == 0

    site_root = tmp_path / "site"
    rc_dry = cli_main(["sync-site", str(workspace / "public-book"), "--site-root", str(site_root), "--dry-run"])
    assert rc_dry == 0
    assert not (site_root / "content" / "library" / "public-book.md").exists()

    rc_sync = cli_main(["sync-site", str(workspace / "public-book"), "--site-root", str(site_root)])
    assert rc_sync == 0
    assert (site_root / "content" / "library" / "public-book.md").is_file()

    rc_again = cli_main(["sync-site", str(workspace / "public-book"), "--site-root", str(site_root)])
    assert rc_again == 0


# === v0.3 Tests (Tasks 1 + 2 + 3 + 4) ===


def test_v03_audio_pronunciation_resume_and_m4b_dry_run(tmp_path: Path) -> None:
    book_dir = tmp_path / "audio-v03"
    cli_main(["init", str(book_dir), "--title", "有声书进阶测试", "--author", "黄昊"])

    checks_dir = book_dir / "checks"
    checks_dir.mkdir(parents=True, exist_ok=True)
    (checks_dir / "pronunciation.yaml").write_text(
        """builtin_normalize: true
replacements:
  "FDE": "前线部署工程师"
  "v1.5": "一点五版"
regex_replacements:
  - pattern: "\\\\bAPI\\\\b"
    replacement: "接口"
""",
        encoding="utf-8",
    )

    ch = book_dir / "chapters" / "01-first-chapter.md"
    orig_md = "# 第一章 现场部署\n\n2026-12-28 发布的 v1.5 与 v2.0 版本由 FDE 通过 API 完成交付。\n"
    ch.write_text(orig_md, encoding="utf-8")

    rc = cli_main(["build", str(book_dir), "--targets", "audio"])
    assert rc == 0
    # Source Markdown must never be mutated
    assert ch.read_text(encoding="utf-8") == orig_md

    audio_dir = book_dir / "build" / "audio"
    manifest = json.loads((audio_dir / "audio-manifest.json").read_text(encoding="utf-8"))
    ch1 = manifest["chapters"][1]
    assert len(ch1["script_sha256"]) == 64

    spoken = (audio_dir / ch1["script_file"]).read_text(encoding="utf-8")
    assert "2026年12月28日" in spoken
    assert "一点五版" in spoken
    assert "v2点0" in spoken
    assert "前线部署工程师" in spoken
    assert "接口" in spoken

    # Sidecar SHA-256 resume skip check
    wav_dir = audio_dir / "wav"
    wav_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(ch1["script_file"]).stem
    (wav_dir / f"{stem}.wav").write_bytes(b"RIFF-fake-wav")
    (wav_dir / f"{stem}.sha256").write_text(ch1["script_sha256"] + "\n", encoding="utf-8")

    runner = audio_dir / "run_qwen3_tts.sh"
    proc_skip = subprocess.run(["bash", str(runner), "--dry-run"], capture_output=True, text=True, check=True)
    assert f"[SKIP] {stem}" in proc_skip.stdout

    proc_force = subprocess.run(["bash", str(runner), "--dry-run", "--force"], capture_output=True, text=True, check=True)
    assert f"[SKIP] {stem}" not in proc_force.stdout
    assert "[DRY-RUN]" in proc_force.stdout

    # .m4b packaging script dry-run must work cleanly even without ffmpeg
    m4b_script = audio_dir / "package_m4b.sh"
    assert m4b_script.is_file()
    proc_m4b = subprocess.run(["bash", str(m4b_script), "--dry-run"], capture_output=True, text=True, check=True)
    assert "loudnorm=I=-16:TP=-1.5:LRA=11" in proc_m4b.stdout
    assert "audio-v03.m4b" in proc_m4b.stdout


def test_v03_glossary_and_structure_gates(tmp_path: Path) -> None:
    book_dir = tmp_path / "gate-v03"
    cli_main(["init", str(book_dir), "--title", "术语与结构门禁", "--author", "测试作者"])

    # 1. Without glossary.yaml, no TERM-* items should be emitted
    rc_clean = cli_main(["check", str(book_dir)])
    assert rc_clean == 0
    rep0 = json.loads((book_dir / "build" / "preflight-report.json").read_text(encoding="utf-8"))
    assert not any(item["code"].startswith("TERM-") for item in rep0["items"])
    assert any(item["code"] == "STRUCT-OK" for item in rep0["items"])

    # 2. Add glossary.yaml + trigger alias hit, quote exemption, comment exemption, heading skip, empty chapter, orphan footnotes
    checks_dir = book_dir / "checks"
    checks_dir.mkdir(parents=True, exist_ok=True)
    (checks_dir / "glossary.yaml").write_text(
        """terms:
  - canonical: "现场交付工程师"
    aliases: ["前线部署工程师", "一线部署工程师"]
    allow_in_quotes: true
""",
        encoding="utf-8",
    )

    (book_dir / "chapters" / "01-first-chapter.md").write_text(
        """# 第一章 结构与术语测试

正文里写了前线部署工程师，应当触发告警。
引用里写「前线部署工程师」应当被豁免。
这一行写了 一线部署工程师 <!-- inkpress:allow-term --> 应当被注释豁免。

### 跳级三级标题

这里引用了缺失脚注[^missing_fn]。

[^unused_fn]: 这是一条正文从未引用的脚注。
""",
        encoding="utf-8",
    )
    (book_dir / "chapters" / "02-empty.md").write_text("# 第二章 空章\n\n太短\n", encoding="utf-8")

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

    term_hits = [i for i in report.items if i.code == "TERM-ALIAS"]
    assert len(term_hits) == 1
    assert term_hits[0].level == "WARN"
    assert "前线部署工程师" in term_hits[0].message

    assert any(i.code == "STRUCT-HEADING-SKIP" and i.level == "WARN" for i in report.items)
    assert any(i.code == "STRUCT-EMPTY-CHAPTER" and i.level == "WARN" for i in report.items)
    assert any(i.code == "STRUCT-FOOTNOTE-ORPHAN" and i.level == "ERROR" and "missing_fn" in i.message for i in report.items)
    assert any(i.code == "STRUCT-FOOTNOTE-ORPHAN" and i.level == "WARN" and "unused_fn" in i.message for i in report.items)
    assert not report.passed  # missing_fn is an ERROR


def test_v03_standalone_fulltext_search_markup(tmp_path: Path) -> None:
    book_dir = tmp_path / "search-v03"
    cli_main(["init", str(book_dir), "--title", "搜索测试书", "--author", "黄昊"])
    rc = cli_main(["build", str(book_dir), "--targets", "web"])
    assert rc == 0

    html_text = (book_dir / "build" / "web" / "standalone" / "index.html").read_text(encoding="utf-8")
    assert 'name="inkpress-manuscript-sha256"' in html_text
    assert 'id="searchInput"' in html_text
    assert 'id="searchResults"' in html_text
    assert "search-flash" in html_text
    assert "未找到包含" in html_text
    assert "e.key === '/'" in html_text


def test_v03_status_command_alignment_and_stale_detection(tmp_path: Path, capsys) -> None:
    book_dir = tmp_path / "status-v03"
    site_root = tmp_path / "site"
    cli_main(["init", str(book_dir), "--title", "指纹状态测试", "--author", "黄昊"])
    assert cli_main(["build", str(book_dir), "--targets", "web,audio"]) == 0
    assert cli_main(["sync-site", str(book_dir), "--site-root", str(site_root)]) == 0
    capsys.readouterr()

    # 1. Fresh build + synced site -> no stale items, --fail-on-stale returns 0
    rc_ok = cli_main(["status", str(book_dir), "--site-root", str(site_root), "--json", "--fail-on-stale"])
    assert rc_ok == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["has_stale"] is False
    states = {item["name"]: item["state"] for item in payload["items"]}
    assert states["preflight"] == "IN-SYNC"
    assert states["web:standalone"] == "IN-SYNC"
    assert states["web:huanghao"] == "IN-SYNC"
    assert states["site-sync"] == "IN-SYNC"
    assert states["audio"] == "PARTIAL"

    # 2. Mutate chapter -> products become STALE and --fail-on-stale returns 1
    ch = book_dir / "chapters" / "01-first-chapter.md"
    ch.write_text(ch.read_text(encoding="utf-8") + "\n新增一行触发指纹漂移。\n", encoding="utf-8")
    rc_stale = cli_main(["status", str(book_dir), "--site-root", str(site_root), "--json", "--fail-on-stale"])
    assert rc_stale == 1
    payload2 = json.loads(capsys.readouterr().out)
    assert payload2["has_stale"] is True
    states2 = {item["name"]: item["state"] for item in payload2["items"]}
    assert states2["web:standalone"] == "STALE"
    assert states2["web:huanghao"] == "STALE"
    assert states2["site-sync"] == "STALE"
    assert states2["audio"] == "STALE"


# === v0.4 Tests (Publication-Grade Cover System + Print Cover Wrap) ===


def test_v04_vector_covers_all_three_styles_and_pillow_fallback(tmp_path: Path, monkeypatch) -> None:
    from PIL import Image

    from inkpress.exporters import cover as cover_mod

    book_dir = tmp_path / "cover-styles"
    cli_main(["init", str(book_dir), "--title", "先到现场", "--author", "黄昊"])
    cfg = load_book_config(book_dir)
    cfg.cover_tagline = "从单源 Markdown 到印刷级开源书的实战手册"

    for style in ("editorial", "swiss-grid", "bold-nonfiction"):
        cfg.cover_style = style
        out_dir = tmp_path / f"out-{style}"
        cover_path = cover_mod.ensure_cover_image(cfg, out_dir)
        assert cover_path.is_file()
        with Image.open(cover_path) as im:
            w, h = im.size
        assert w >= 1000 and h >= 1500
        ratio = w / h
        assert 0.64 <= ratio <= 0.70

    # Graceful fallback to Pillow when typst binary is unavailable
    monkeypatch.setattr(cover_mod.shutil, "which", lambda _name: None)
    cfg.cover_style = "editorial"
    fb_path = cover_mod.ensure_cover_image(cfg, tmp_path / "out-fallback")
    assert fb_path.is_file()
    with Image.open(fb_path) as im:
        assert im.size == (1200, 1800)


def test_v04_custom_cover_preflight_gates(tmp_path: Path) -> None:
    from PIL import Image

    book_dir = tmp_path / "cover-gate"
    cli_main(["init", str(book_dir), "--title", "封面门禁测试", "--author", "测试作者"])

    def _run_gate(cover_rel: str | None, strict: bool = False) -> PreflightReport:
        cfg = load_book_config(book_dir)
        cfg.cover = cover_rel
        cfg.checks.strict = strict
        book = assemble_book(cfg)
        rep = PreflightReport(
            book_title=cfg.title,
            book_slug=cfg.slug,
            manuscript_sha256=book.manuscript_sha256,
            chapter_count=len(book.chapters),
            total_cjk_chars=book.total_cjk_chars,
            total_latin_words=book.total_latin_words,
        )
        run_preflight_checks(book, rep)
        return rep

    # 0. No custom cover -> silent skip
    rep_none = _run_gate(None)
    assert not any(i.code.startswith("COVER-") for i in rep_none.items)

    # 1. Missing cover -> COVER-MISSING ERROR
    rep_missing = _run_gate("assets/no-such-cover.png")
    assert any(i.code == "COVER-MISSING" and i.level == "ERROR" for i in rep_missing.items)
    assert not rep_missing.passed

    # 2. Invalid/corrupted image -> COVER-INVALID ERROR
    bad_img = book_dir / "assets" / "corrupt.png"
    bad_img.write_bytes(b"not-a-valid-png-stream")
    rep_bad = _run_gate("assets/corrupt.png")
    assert any(i.code == "COVER-INVALID" and i.level == "ERROR" for i in rep_bad.items)
    assert not rep_bad.passed

    # 3. Low resolution (400x600) -> WARN normally, ERROR under strict
    low_img = book_dir / "assets" / "low.png"
    Image.new("RGB", (400, 600), color="#F6F2EA").save(low_img, format="PNG")
    rep_low = _run_gate("assets/low.png", strict=False)
    assert any(i.code == "COVER-LOW-RES" and i.level == "WARN" for i in rep_low.items)
    assert rep_low.passed
    rep_low_strict = _run_gate("assets/low.png", strict=True)
    assert any(i.code == "COVER-LOW-RES" and i.level == "ERROR" for i in rep_low_strict.items)
    assert not rep_low_strict.passed

    # 4. Bad aspect ratio (1600x900 landscape) -> COVER-ASPECT WARN
    wide_img = book_dir / "assets" / "wide.png"
    Image.new("RGB", (1600, 1500), color="#181A1F").save(wide_img, format="PNG")
    rep_wide = _run_gate("assets/wide.png")
    assert any(i.code == "COVER-ASPECT" and i.level == "WARN" for i in rep_wide.items)

    # 5. Publication-ready 1200x1800 -> COVER-OK PASS
    ok_img = book_dir / "assets" / "good.png"
    Image.new("RGB", (1200, 1800), color="#1E3A8A").save(ok_img, format="PNG")
    rep_ok = _run_gate("assets/good.png")
    assert any(i.code == "COVER-OK" and i.level == "PASS" for i in rep_ok.items)
    assert rep_ok.passed


def test_v04_pdf_cover_embedding_and_web_cover_thumbnail(tmp_path: Path) -> None:
    from pypdf import PdfReader

    book_dir = tmp_path / "cover-embed"
    cli_main(["init", str(book_dir), "--title", "全端封面内嵌测试", "--author", "黄昊"])

    book_yaml = book_dir / "book.yaml"
    book_yaml.write_text(
        book_yaml.read_text(encoding="utf-8") + "\ncover_style: \"swiss-grid\"\npdf_cover: true\n",
        encoding="utf-8",
    )

    rc = cli_main(["build", str(book_dir), "--targets", "pdf,web"])
    assert rc == 0

    pdf_path = book_dir / "build" / "cover-embed-a5.pdf"
    assert pdf_path.is_file()
    reader = PdfReader(str(pdf_path))
    assert len(reader.pages) % 2 == 0
    assert (book_dir / "build" / "_typst" / "cover_front.png").is_file()

    standalone_dir = book_dir / "build" / "web" / "standalone"
    assert (standalone_dir / "assets" / "cover.png").is_file()
    html_text = (standalone_dir / "index.html").read_text(encoding="utf-8")
    assert 'class="book-head-cover"' in html_text
    assert 'src="assets/cover.png"' in html_text
    assert 'id="searchInput"' in html_text


def test_v04_spine_calculation_cover_wrap_cli_and_status(tmp_path: Path, capsys) -> None:
    from pypdf import PdfReader

    from inkpress.exporters.cover_wrap import calculate_spine_mm, export_cover_wrap

    # 1. Spine formula unit checks
    assert calculate_spine_mm(200, 80) == 10.5
    assert calculate_spine_mm(20, 80) == 3.0  # minimum clamp
    assert calculate_spine_mm(100, 100) == 6.75
    assert calculate_spine_mm(200, 80, caliper_mm=0.12, cover_board_mm=0.6) == 12.6

    book_dir = tmp_path / "wrap-book"
    cli_main(["init", str(book_dir), "--title", "印刷通封测试", "--author", "黄昊"])

    # 2. Standalone CLI `inkpress cover-wrap` with manual --pages 200 (A5: 148x210, spine 10.5, bleed 3.0)
    rc_wrap = cli_main([
        "cover-wrap",
        str(book_dir),
        "--pages",
        "200",
        "--paper-gsm",
        "80",
        "--bleed-mm",
        "3.0",
        "--back-blurb",
        "这是一段用于检验印刷通封封底排版的简介文案。",
        "--cover-style",
        "bold-nonfiction",
    ])
    assert rc_wrap == 0
    wrap_pdf = book_dir / "build" / "wrap-book-a5-wrap.pdf"
    assert wrap_pdf.is_file()

    reader = PdfReader(str(wrap_pdf))
    assert len(reader.pages) == 1
    box = reader.pages[0].mediabox
    width_mm = float(box.width) * 25.4 / 72.0
    height_mm = float(box.height) * 25.4 / 72.0
    # Expected: 2*3 + 148 + 10.5 + 148 = 312.5mm; 2*3 + 210 = 216.0mm
    assert abs(width_mm - 312.5) < 0.6
    assert abs(height_mm - 216.0) < 0.6

    # 3. Thin book (< 6mm spine) disables spine vertical text
    cfg = load_book_config(book_dir)
    book = assemble_book(cfg)
    thin_meta = export_cover_wrap(book, pages=40, paper_gsm=80)
    assert thin_meta["spine_mm"] == 3.0
    assert thin_meta["spine_text_enabled"] is False

    # 4. Integrated `inkpress build --targets pdf,cover-wrap` + `inkpress status`
    rc_bld = cli_main(["build", str(book_dir), "--targets", "pdf,cover-wrap", "--cover-style", "editorial"])
    assert rc_bld == 0
    rep = json.loads((book_dir / "build" / "preflight-report.json").read_text(encoding="utf-8"))
    assert rep["artifacts"]["cover_wrap"] == "build/wrap-book-a5-wrap.pdf"
    assert rep["artifacts"]["cover_wrap_spine_mm"] >= 3.0

    capsys.readouterr()
    rc_stat = cli_main(["status", str(book_dir), "--json", "--fail-on-stale"])
    assert rc_stat == 0
    payload = json.loads(capsys.readouterr().out)
    states = {item["name"]: item["state"] for item in payload["items"]}
    assert states["cover-wrap"] == "IN-SYNC"

    # Mutate chapter -> cover-wrap becomes STALE
    ch = book_dir / "chapters" / "01-first-chapter.md"
    ch.write_text(ch.read_text(encoding="utf-8") + "\n新增一行触发通封过期。\n", encoding="utf-8")
    rc_stale = cli_main(["status", str(book_dir), "--json", "--fail-on-stale"])
    assert rc_stale == 1
    payload2 = json.loads(capsys.readouterr().out)
    states2 = {item["name"]: item["state"] for item in payload2["items"]}
    assert states2["cover-wrap"] == "STALE"


"""Inkpress v0.5.0 unit tests — appended to tests/test_inkpress.py."""

import json
import shutil
import subprocess
from pathlib import Path

import pypdf
import pytest
import yaml
from PIL import Image

from inkpress.assembler import assemble_book
from inkpress.checks import PreflightReport
from inkpress.checks.preflight import run_preflight_checks
from inkpress.config import load_book_config
from inkpress.exporters.cover import (
    SERIES_ACCENTS,
    _normalize_to_rgb_png,
    analyze_artwork_luminance,
    build_cover_contact_sheet,
    build_front_cover_panel_typst,
    compute_cover_sha256,
    ensure_cover_image,
    export_share_card,
)
from inkpress.exporters.cover_wrap import (
    _build_spine_typst,
    _check_effective_dpi,
    _estimate_blurb_overflow,
    calculate_spine_mm,
    export_cover_wrap,
    resolve_spine_orientation,
)
from inkpress.exporters.web_export import export_web
from inkpress.fonts import FontAsset, resolve_typst_font_paths, sync_fonts
from inkpress.status import inspect_book_status
from inkpress.sync import parse_library_ts_media_paths, sync_huanghao_site


def _make_v05_sample_book(
    tmp_path: Path,
    extra_yaml: dict | None = None,
    chapter_text: str = "# 第一章 现场\n\n这是用于验证 Inkpress v0.5.0 的真实中文测试章节。\n",
) -> Path:
    book_dir = tmp_path / "sample-book"
    (book_dir / "chapters").mkdir(parents=True)
    (book_dir / "assets").mkdir(parents=True)
    cfg = {
        "title": "先到现场",
        "subtitle": "在 AI 时代如何做真实交付",
        "author": "黄昊 Rex",
        "slug": "xian-dao-xian-chang",
        "version": "1.0.0",
        "language": "zh-CN",
        "paper": "a5",
        "theme": "editorial-a5",
        "cover_style": "editorial",
    }
    if extra_yaml:
        cfg.update(extra_yaml)
    (book_dir / "book.yaml").write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    (book_dir / "chapters" / "01-intro.md").write_text(chapter_text, encoding="utf-8")
    return book_dir


def _make_pdf_with_mediabox_mm(path: Path, width_mm: float, height_mm: float, pages: int = 1) -> Path:
    writer = pypdf.PdfWriter()
    w_pt = width_mm * 72.0 / 25.4
    h_pt = height_mm * 72.0 / 25.4
    for _ in range(pages):
        writer.add_blank_page(width=w_pt, height=h_pt)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        writer.write(fh)
    return path


def test_v05_config_six_semantic_fields_and_enum_validation(tmp_path: Path) -> None:
    book_dir = _make_v05_sample_book(
        tmp_path,
        extra_yaml={
            "cover_artwork": "assets/art.png",
            "cover_title_lines": ["先到", "现场"],
            "cover_scrim": "dark",
            "series": "practice",
            "binding": "hardcover",
            "cover_pattern": "architectural-grid",
            "spine_orientation": "zh-upright",
        },
    )
    cfg = load_book_config(book_dir)
    assert cfg.cover_artwork == "assets/art.png"
    assert cfg.cover_title_lines == ["先到", "现场"]
    assert cfg.cover_scrim == "dark"
    assert cfg.series == "practice"
    assert cfg.binding == "hardcover"
    assert cfg.cover_pattern == "architectural-grid"
    assert cfg.spine_orientation == "zh-upright"

    for field_name, bad_value in [
        ("cover_scrim", "diagonal"),
        ("series", "unknown-series"),
        ("binding", "spiral"),
        ("cover_pattern", "polka-dots"),
        ("spine_orientation", "upside-down"),
    ]:
        bad_dir = _make_v05_sample_book(tmp_path / f"bad-{field_name}", extra_yaml={field_name: bad_value})
        with pytest.raises(ValueError):
            load_book_config(bad_dir)


def test_v05_artwork_wcag_scrim_rgb_normalization_and_series_pattern(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    book_dir = _make_v05_sample_book(
        tmp_path,
        extra_yaml={
            "cover_artwork": "assets/art.png",
            "cover_title_lines": ["先到", "现场"],
            "cover_scrim": "auto",
            "series": "learning",
            "cover_pattern": "series-motif",
        },
    )
    art_path = book_dir / "assets" / "art.png"
    # Top bright white (245), bottom deep slate (22) — RGBA input with odd size
    im = Image.new("RGBA", (1199, 1798), (22, 26, 32, 255))
    top_patch = Image.new("RGBA", (1199, 720), (245, 245, 245, 255))
    im.paste(top_patch, (0, 0))
    im.save(art_path)

    analysis = analyze_artwork_luminance(art_path, scrim_mode="auto")
    assert analysis["top_luminance"] > analysis["bottom_luminance"]
    assert analysis["scrim_mode"] in {"light", "dark"}
    assert analysis["estimated_contrast"] >= 4.5

    # Verify strict 1600x2400 pure RGB PNG normalization (eliminates RGBA & 1199x1798 drift)
    raw_out = tmp_path / "raw_rgba.png"
    Image.new("RGBA", (1199, 1798), (20, 40, 60, 200)).save(raw_out)
    norm_size = _normalize_to_rgb_png(raw_out, target_size=(1600, 2400))
    assert norm_size == (1600, 2400)
    with Image.open(raw_out) as check_im:
        assert check_im.size == (1600, 2400)
        assert check_im.mode == "RGB"

    # Two-stage artwork cover generation with Typst mocked away -> Pillow compositing outputs 1600x2400 RGB
    cfg = load_book_config(book_dir)
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)
    cover_png = ensure_cover_image(cfg, book_dir / "build" / "_cover")
    with Image.open(cover_png) as out_im:
        assert out_im.size == (1600, 2400)
        assert out_im.mode == "RGB"
    assert (cover_png.with_suffix(".webp")).is_file()

    # Deterministic Typst front cover panel with series accent & subtle pattern
    t1 = build_front_cover_panel_typst(cfg, bleed_top=3.0, bleed_right=3.0, bleed_bottom=3.0)
    t2 = build_front_cover_panel_typst(cfg, bleed_top=3.0, bleed_right=3.0, bleed_bottom=3.0)
    assert t1 == t2
    assert SERIES_ACCENTS["learning"] in t1


def test_v05_share_card_1200x630_and_contact_sheet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    book_dir = _make_v05_sample_book(
        tmp_path,
        extra_yaml={
            "series": "admissions",
            "cover_tagline": "给普通家庭的清醒升学指南",
        },
    )
    cfg = load_book_config(book_dir)
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)

    cover_dir = book_dir / "build" / "_cover"
    cover_png = ensure_cover_image(cfg, cover_dir)
    share_paths = export_share_card(cfg, cover_png, cover_dir)
    share_png = share_paths["png"]
    share_webp = share_paths["webp"]

    assert share_png.is_file()
    assert share_webp.is_file()
    with Image.open(share_png) as sim:
        assert sim.size == (1200, 630)
        assert sim.mode == "RGB"

    sheet_path = build_cover_contact_sheet(cfg, cover_dir, cover_path=cover_png, share_path=share_png)
    assert sheet_path.is_file()
    with Image.open(sheet_path) as cim:
        assert cim.mode == "RGB"
        assert cim.size[0] >= 1200 and cim.size[1] >= 800


def test_v05_spine_orientation_chinese_upright_vs_english_rotated() -> None:
    assert resolve_spine_orientation("认知跃迁", "auto") == "zh-upright"
    assert resolve_spine_orientation("Systems Thinking", "auto") == "western-90"
    assert resolve_spine_orientation("Systems Thinking", "zh-upright") == "zh-upright"

    pal = {"bg": "#F6F2EA", "ink": "#181818", "accent": "#8B2E2E", "muted": "#66605A"}
    zh_typ = _build_spine_typst(
        title="认知跃迁", author="黄昊", spine_mm=12.0, panel_h=210.0, pal=pal, orientation="zh-upright"
    )
    en_typ = _build_spine_typst(
        title="Systems Thinking", author="Rex", spine_mm=12.0, panel_h=210.0, pal=pal, orientation="western-90"
    )

    # Chinese upright vertical spine stacks characters vertically without 90deg block rotation
    assert "stack(dir: ttb" in zh_typ
    assert "rotate(90deg" not in zh_typ
    # English spine uses standard 90deg clockwise rotation
    assert "rotate(90deg" in en_typ


def test_v05_hardcover_geometry_and_min_pages_gate(tmp_path: Path) -> None:
    book_dir = _make_v05_sample_book(tmp_path, extra_yaml={"binding": "hardcover", "paper": "a5"})
    cfg = load_book_config(book_dir)
    book = assemble_book(cfg)

    # Hardcover physical gate: < 72 pages must raise ValueError before calling Typst
    with pytest.raises(ValueError, match="72"):
        export_cover_wrap(book, pages=64, binding="hardcover")

    # Valid hardcover spine calculation (includes 4.8mm board thickness)
    spine = calculate_spine_mm(160, paper_gsm=80, binding="hardcover")
    expected_spine = max(3.0, round((160 / 2) * 0.10 + 4.8, 2))
    assert spine == pytest.approx(expected_spine)


def test_v05_cover_wrap_postbuild_mediabox_barcode_and_dpi_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    book_dir = _make_v05_sample_book(
        tmp_path,
        extra_yaml={"paper": "a5", "binding": "paperback", "cover_artwork": "assets/lowres.png"},
    )
    lowres = book_dir / "assets" / "lowres.png"
    Image.new("RGB", (600, 900), (40, 50, 60)).save(lowres)

    cfg = load_book_config(book_dir)
    book = assemble_book(cfg)

    dpi = _check_effective_dpi(lowres, target_w_mm=148.0, target_h_mm=210.0)
    assert dpi < 300.0
    assert _estimate_blurb_overflow("这是一段极长的封底文案。" * 80, panel_w=148.0, panel_h=210.0, hinge_mm=0.0)

    # Mock typst binary to emit an intentionally wrong-sized PDF (+5mm width drift) -> must raise RuntimeError
    monkeypatch.setattr(shutil, "which", lambda cmd: "/usr/bin/typst" if cmd == "typst" else None)

    def _fake_run(cmd, **_kw):
        out_pdf = Path(cmd[-1])
        if out_pdf.suffix == ".pdf":
            _make_pdf_with_mediabox_mm(out_pdf, 320.0, 216.0, pages=1)
        elif out_pdf.suffix == ".png":
            Image.new("RGB", (1600, 2400), (30, 40, 50)).save(out_pdf)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    with pytest.raises(RuntimeError, match="尺寸公差|MediaBox|mm"):
        export_cover_wrap(book, pages=160)


def test_v05_preflight_dual_cover_and_title_lines_mismatch(tmp_path: Path) -> None:
    book_dir = _make_v05_sample_book(
        tmp_path,
        extra_yaml={
            "cover": "assets/custom.png",
            "cover_artwork": "assets/art.png",
            "cover_title_lines": ["完全不同的", "错乱书名"],
        },
    )
    Image.new("RGB", (1600, 2400), (30, 40, 50)).save(book_dir / "assets" / "custom.png")
    Image.new("RGB", (1600, 2400), (50, 60, 70)).save(book_dir / "assets" / "art.png")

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

    levels_by_code = {i.code: i.level for i in report.items}
    assert levels_by_code.get("COVER-PRIORITY") == "WARN"
    assert levels_by_code.get("COVER-TITLE-LINES-MISMATCH") == "ERROR"
    assert levels_by_code.get("COVER-KDP-HINT") == "INFO"


def test_v05_cover_sha256_change_triggers_status_stale(tmp_path: Path) -> None:
    book_dir = _make_v05_sample_book(tmp_path, extra_yaml={"cover_artwork": "assets/art.png"})
    art = book_dir / "assets" / "art.png"
    Image.new("RGB", (1600, 2400), (20, 30, 40)).save(art)

    cfg = load_book_config(book_dir)
    book = assemble_book(cfg)
    cover_sha_before = compute_cover_sha256(cfg)

    cover_dir = book_dir / "build" / "_cover"
    cover_dir.mkdir(parents=True)
    (cover_dir / "cover.png").write_bytes(b"fake-png")
    (cover_dir / "cover-meta.json").write_text(
        json.dumps({"cover_sha256": cover_sha_before}), encoding="utf-8"
    )
    web_dir = book_dir / "build" / "web" / "huanghao"
    web_dir.mkdir(parents=True)
    (web_dir / f"{cfg.slug}.md").write_text("demo", encoding="utf-8")
    (web_dir / "manifest.json").write_text(
        json.dumps(
            {
                "manuscript_sha256": book.manuscript_sha256,
                "cover_sha256": cover_sha_before,
            }
        ),
        encoding="utf-8",
    )

    st_fresh = inspect_book_status(book_dir)
    by_name_fresh = {a.name: a.state for a in st_fresh.items}
    assert by_name_fresh["cover"] == "IN-SYNC"
    assert by_name_fresh["web:huanghao"] == "IN-SYNC"

    # Modify artwork bytes -> cover_sha256 drifts -> status becomes STALE
    Image.new("RGB", (1600, 2400), (200, 120, 60)).save(art)
    st_stale = inspect_book_status(book_dir)
    by_name_stale = {a.name: a.state for a in st_stale.items}
    assert by_name_stale["cover"] == "STALE"
    assert by_name_stale["web:huanghao"] == "STALE"
    assert st_stale.has_stale


def test_v05_fonts_three_layer_offline_resolution_and_sha256_rejection(tmp_path: Path) -> None:
    book_dir = _make_v05_sample_book(tmp_path)
    book_fonts = book_dir / "fonts"
    book_fonts.mkdir(parents=True)
    (book_fonts / "dummy.otf").write_bytes(b"OTTO" + b"\x00" * 16)

    cache_dir = tmp_path / "font-cache"
    cache_dir.mkdir(parents=True)
    (cache_dir / "cached.otf").write_bytes(b"OTTO" + b"\x00" * 16)

    # 3-layer offline resolution: project fonts -> user cache -> system (zero network!)
    paths = resolve_typst_font_paths(book_dir, cache_dir=cache_dir)
    assert paths[0] == book_fonts.resolve()
    assert cache_dir.resolve() in paths

    # Strict SHA-256 verification failure must reject and leave no broken file
    pinned = (
        FontAsset(
            id="test-font",
            family="Test Serif",
            filename="TestSerif.otf",
            url="https://example.invalid/TestSerif.otf",
            sha256="a" * 64,
        ),
    )
    bad_cache = tmp_path / "bad-sync"
    with pytest.raises(ValueError, match="SHA-256"):
        sync_fonts(cache_dir=bad_cache, manifest=pinned, fetcher=lambda _u, _t: b"corrupted-font")
    assert not (bad_cache / "TestSerif.otf").exists()


def test_v05_sync_site_with_covers_parses_library_ts_dry_run(tmp_path: Path) -> None:
    book_dir = _make_v05_sample_book(tmp_path)
    cfg = load_book_config(book_dir)

    web_dir = book_dir / "build" / "web" / "huanghao"
    (web_dir / "assets").mkdir(parents=True)
    (web_dir / f"{cfg.slug}.md").write_text("# 同步正文\n", encoding="utf-8")
    (web_dir / "assets" / f"{cfg.slug}-cover.webp").write_bytes(b"WEBP-COVER-DATA")
    (web_dir / "assets" / f"{cfg.slug}-share.webp").write_bytes(b"WEBP-SHARE-DATA")
    (web_dir / "manifest.json").write_text(
        json.dumps({
            "schema": "inkpress-huanghao-v1",
            "slug": cfg.slug,
            "markdown_file": f"{cfg.slug}.md",
            "cover_webp": f"assets/{cfg.slug}-cover.webp",
            "share_webp": f"assets/{cfg.slug}-share.webp",
            "manuscript_sha256": "abc123",
        }),
        encoding="utf-8",
    )

    site_root = tmp_path / "website"
    (site_root / "content" / "library").mkdir(parents=True)
    (site_root / "public" / "books").mkdir(parents=True)
    (site_root / "lib").mkdir(parents=True)
    library_ts = site_root / "lib" / "library.ts"
    library_ts.write_text(
        """
export const LIBRARY_BOOKS = [
  {
    slug: "xian-dao-xian-chang",
    title: "先到现场",
    coverImage: "/books/xian-dao-xian-chang-cover-20270101.webp",
    shareImage: "/books/xian-dao-xian-chang-share-20270101.webp",
  },
];
""",
        encoding="utf-8",
    )

    parsed = parse_library_ts_media_paths(library_ts, cfg.slug)
    assert parsed["coverImage"] == "/books/xian-dao-xian-chang-cover-20270101.webp"
    assert parsed["shareImage"] == "/books/xian-dao-xian-chang-share-20270101.webp"

    result = sync_huanghao_site(book_dir, site_root, dry_run=True, sync_covers=True)
    dests = {item.kind: item.target_file for item in result.cover_items}
    assert dests["coverImage"] == site_root / "public" / "books" / "xian-dao-xian-chang-cover-20270101.webp"
    assert dests["shareImage"] == site_root / "public" / "books" / "xian-dao-xian-chang-share-20270101.webp"
    assert not dests["coverImage"].exists()
    assert not dests["shareImage"].exists()


def test_v05_standalone_html_3d_book_thickness_and_backward_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    book_dir = _make_v05_sample_book(tmp_path)
    cfg = load_book_config(book_dir)
    book = assemble_book(cfg)
    monkeypatch.setattr(shutil, "which", lambda _cmd: None)

    out = export_web(book)
    html_text = out["standalone_html"].read_text(encoding="utf-8")

    # Backward compatibility with v0.4 test assertions
    assert 'class="book-head-cover"' in html_text
    assert 'src="assets/cover.png"' in html_text
    # New v0.5 pure CSS 3D book volume
    assert "--book3d-thickness:" in html_text
    assert "book3d-volume" in html_text
    assert "prefers-reduced-motion" in html_text
