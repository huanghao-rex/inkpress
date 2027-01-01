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
