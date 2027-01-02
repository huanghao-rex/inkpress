"""Inkpress (墨印) command-line interface."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

from inkpress import __version__
from inkpress.assembler import assemble_book
from inkpress.checks import PreflightReport
from inkpress.checks.postflight import (
    check_epub_validity,
    check_kdp_cover_wrap_qa,
    check_kdp_epub_qa,
    check_kdp_pdf_qa,
    check_pdf_preflight,
)
from inkpress.checks.preflight import run_preflight_checks
from inkpress.config import (
    VALID_BINDINGS,
    VALID_COVER_STYLES,
    VALID_PROFILES,
    VALID_SPINE_ORIENTATIONS,
    load_book_config,
)
from inkpress.exporters.cover_wrap import export_cover_wrap
from inkpress.exporters.epub_pandoc import export_epub
from inkpress.exporters.pdf_typst import export_pdf
from inkpress.exporters.web_export import export_web
from inkpress.font_presets import VALID_FONT_PRESETS, get_allowed_pdf_basefont_prefixes
from inkpress.fonts import inspect_fonts_status, sync_fonts
from inkpress.kdp import VALID_KDP_PAPER_TYPES
from inkpress.plugins import BUILTIN_PLUGINS, RESERVED_PLUGINS
from inkpress.status import inspect_book_status, render_status_table
from inkpress.sync import sync_huanghao_site


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.dir).resolve()
    chapters_dir = target / "chapters"
    (target / "assets").mkdir(parents=True, exist_ok=True)
    chapters_dir.mkdir(parents=True, exist_ok=True)

    book_yaml = target / "book.yaml"
    if book_yaml.exists() and not args.force:
        print(f"目录已存在 book.yaml：{book_yaml}（如需覆盖请加 --force）", file=sys.stderr)
        return 1

    slug = target.name.lower().replace(" ", "-")
    book_yaml.write_text(
        f"""title: "{args.title}"
subtitle: "一本从干净 Markdown 出发的开源书"
author: "{args.author}"
publisher: "Inkpress Open Books"
version: "v0.1"
date: "2027-01-01"
lang: "zh-CN"
slug: "{slug}"
license: "CC BY-NC-SA 4.0"
theme: "editorial-a5"
font_preset: "editorial-classic"
paper: "a5"
web_mode: "both"
targets:
  - pdf
  - epub
  - web
checks:
  discipline: true
  links: true
  evidence: true
  structure: true
  cover: true
  epubcheck: true
  pdf_fonts: true
  strict: false
""",
        encoding="utf-8",
    )

    (chapters_dir / "00-preface.md").write_text(
        """# 前言 为什么写这本书

这是一本由 **Inkpress（墨印）** 单源构建的示例书。你只需要维护干净的 Markdown 章节，运行一条 `inkpress build` 命令，就能同时得到 A5 印刷级 PDF、通过 EPUBCheck 校验的 EPUB 3，以及静态网页阅读版。

> 好的排版不喧宾夺主，它让读者的注意力停留在思想本身。
""",
        encoding="utf-8",
    )
    (chapters_dir / "01-first-chapter.md").write_text(
        """# 第一章 从第一份真实交付开始

写作和工程一样，都需要把标准前置。

## 三端同步输出

| 格式 | 主力引擎 | 核心门禁 |
|---|---|---|
| 印刷 PDF | Typst 0.15 | 字体完整嵌入、开源白名单、页数奇偶提醒 |
| 电子书 EPUB 3 | Pandoc 3.15 | EPUBCheck 0 Error |
| 静态网页书 | 原生 HTML / huanghao.ink 协议 | 源稿 SHA-256 一致性 |
""",
        encoding="utf-8",
    )

    print(f"已初始化 Inkpress 书稿项目：{target}")
    print(f"下一步：运行 `inkpress build {target}`")
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    print(f"Inkpress（墨印）v{__version__} 环境体检")
    print("-" * 52)
    checks = [
        ("typst", "印刷 PDF 引擎", "brew install typst"),
        ("pandoc", "EPUB 3 与 Markdown 转换引擎", "brew install pandoc"),
        ("epubcheck", "官方 W3C EPUB 校验器（推荐）", "brew install epubcheck"),
        ("npx", "本地免 Java EPUBCheck 备选", "brew install node"),
        ("ffmpeg", "有声书 .m4b 封装引擎（可选）", "brew install ffmpeg"),
    ]
    missing_required = False
    for bin_name, desc, install_hint in checks:
        found = shutil.which(bin_name)
        status = f"OK  ({found})" if found else f"缺失 -> {install_hint}"
        if not found and bin_name in ("typst", "pandoc"):
            missing_required = True
        print(f"  {bin_name:<12} | {desc:<24} | {status}")

    font_report = inspect_fonts_status()
    for f in font_report["fonts"]:
        st = f"OK ({f['layer']})" if f["layer"] != "missing" else "缺失 -> inkpress fonts sync"
        print(f"  {f['family']:<22} | {f['role']:<18} | {st}")
    return 1 if missing_required else 0


def cmd_fonts(args: argparse.Namespace) -> int:
    cache_dir = Path(args.cache_dir).resolve() if getattr(args, "cache_dir", "") else None
    preset = getattr(args, "preset", "") or None
    if args.fonts_action == "status":
        book_root = Path(args.dir).resolve() if getattr(args, "dir", "") else None
        report = inspect_fonts_status(book_root, cache_dir=cache_dir, preset=preset)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        print(
            f"Inkpress OFL 字体三层解析状态（预设：{report['preset']}，缓存目录：{report['cache_dir']}）"
        )
        print("-" * 88)
        for item in report["fonts"]:
            loc = item["path"] or "未安装（运行 inkpress fonts sync 拉取）"
            print(f"  {item['filename']:<32} | {item['layer']:<8} | {item['license']} | {loc}")
        return 0

    if args.fonts_action == "sync":
        results = sync_fonts(cache_dir=cache_dir, preset=preset)
        for r in results:
            print(f"[{r['status'].upper()}] {r['filename']} -> {r['path']} (sha256={r['sha256'][:12]})")
        return 0

    return 1


def cmd_check(args: argparse.Namespace) -> int:
    book_dir = Path(args.dir).resolve()
    cfg = load_book_config(book_dir)
    if getattr(args, "profile", None):
        cfg.profile = args.profile.lower()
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
    md_path, _ = report.write(cfg.build_dir)
    print(f"前置门禁结果：{'PASS' if report.passed else 'FAIL'}（错误 {report.error_count} / 警告 {report.warn_count}）")
    print(f"报告已写入：{md_path}")
    return 0 if report.passed else 1


def cmd_build(args: argparse.Namespace) -> int:
    book_dir = Path(args.dir).resolve()
    cfg = load_book_config(book_dir)
    if getattr(args, "profile", None):
        cfg.profile = args.profile.lower()
    if args.theme:
        cfg.theme = args.theme
    elif cfg.profile == "kdp" and cfg.theme == "editorial-a5":
        cfg.theme = "kdp-nonfiction"
    if getattr(args, "font_preset", None):
        cfg.font_preset = args.font_preset.lower()
    if args.paper:
        cfg.paper = args.paper.lower()
    if args.cover_style:
        cfg.cover_style = args.cover_style.lower()
    if args.targets:
        cfg.targets = [t.strip().lower() for t in args.targets.split(",") if t.strip()]

    book = assemble_book(cfg)
    cfg.build_dir.mkdir(parents=True, exist_ok=True)

    report = PreflightReport(
        book_title=cfg.title,
        book_slug=cfg.slug,
        manuscript_sha256=book.manuscript_sha256,
        chapter_count=len(book.chapters),
        total_cjk_chars=book.total_cjk_chars,
        total_latin_words=book.total_latin_words,
    )

    run_preflight_checks(book, report)
    if not report.passed and not args.allow_errors:
        md_path, _ = report.write(cfg.build_dir)
        print(f"前置门禁未通过（错误 {report.error_count}），已阻断构建。详情见：{md_path}", file=sys.stderr)
        return 1

    if "pdf" in cfg.targets:
        pdf_path = export_pdf(book)
        report.artifacts["pdf"] = str(pdf_path.relative_to(cfg.root))
        if cfg.checks.pdf_fonts:
            allowed_prefixes = get_allowed_pdf_basefont_prefixes(cfg.effective_font_preset)
            pdf_meta = check_pdf_preflight(
                pdf_path,
                report,
                allowed_font_prefixes=allowed_prefixes,
            )
            if pdf_meta:
                report.artifacts["pdf_pages"] = pdf_meta["pages"]
        if cfg.profile == "kdp":
            kdp_paper_type = str(cfg.kdp.get("paper_type", "bw_white")).strip().lower() or "bw_white"
            kdp_bleed = bool(cfg.kdp.get("bleed", False))
            raw_price = cfg.kdp.get("list_price_usd")
            list_price = float(raw_price) if raw_price is not None else None
            check_kdp_pdf_qa(
                pdf_path,
                report,
                trim=cfg.paper,
                binding=cfg.binding,
                paper_type=kdp_paper_type,
                bleed=kdp_bleed,
                list_price_usd=list_price,
            )

    if "cover-wrap" in cfg.targets:
        wrap_meta = export_cover_wrap(book, profile=cfg.profile)
        report.artifacts["cover_wrap"] = str(wrap_meta["path"].relative_to(cfg.root))
        report.artifacts["cover_wrap_spine_mm"] = wrap_meta["spine_mm"]
        if wrap_meta.get("kdp_proof_png"):
            report.artifacts["kdp_proof_png"] = str(wrap_meta["kdp_proof_png"].relative_to(cfg.root))
        for w in wrap_meta.get("warnings") or []:
            report.add("WARN", w["code"], w["message"], report.artifacts["cover_wrap"])
        if cfg.profile == "kdp":
            check_kdp_cover_wrap_qa(wrap_meta, report)

    if "epub" in cfg.targets:
        epub_path = export_epub(book)
        report.artifacts["epub"] = str(epub_path.relative_to(cfg.root))
        if cfg.checks.epubcheck:
            check_epub_validity(epub_path, report)
        if cfg.profile == "kdp":
            epub_fee = check_kdp_epub_qa(epub_path, report)
            if epub_fee:
                report.artifacts["epub_delivery_fee_usd"] = epub_fee["delivery_fee_usd"]

    if "web" in cfg.targets:
        web_out = export_web(book)
        for k, p in web_out.items():
            report.artifacts[k] = str(p.relative_to(cfg.root))

    plugins_to_run: dict[str, object] = {}
    if "audio" in cfg.targets or "audio-script" in cfg.targets:
        plugins_to_run["audio-script"] = cfg.plugins.get("audio-script") or True
    for plugin_name, plugin_cfg in cfg.plugins.items():
        if plugin_cfg:
            plugins_to_run[plugin_name] = plugin_cfg

    for plugin_name, plugin_cfg in plugins_to_run.items():
        if plugin_name in BUILTIN_PLUGINS:
            plugin = BUILTIN_PLUGINS[plugin_name]
            out_path = plugin.build(book, plugin_cfg if isinstance(plugin_cfg, dict) else {})
            report.artifacts[f"plugin:{plugin_name}"] = str(out_path.relative_to(cfg.root))
            report.add("PASS", "PLUGIN-OK", f"插件 `{plugin_name}` 执行完成 -> `{out_path.relative_to(cfg.root)}`")
        else:
            desc = RESERVED_PLUGINS.get(plugin_name, "自定义扩展插件")
            report.add("INFO", "PLUGIN-SLOT", f"已声明外部插件槽位 `{plugin_name}`（{desc}），需安装对应扩展后执行")

    md_path, json_path = report.write(cfg.build_dir)
    print(f"构建完成：《{cfg.title}》({cfg.slug})")
    print(f"门禁总评：{'PASS' if report.passed else 'FAIL'}（错误 {report.error_count} / 警告 {report.warn_count}）")
    for k, v in report.artifacts.items():
        print(f"  - {k}: {v}")
    print(f"体检报告：{md_path}")
    print(f"JSON报告：{json_path}")
    return 0 if report.passed else 1


def cmd_cover_wrap(args: argparse.Namespace) -> int:
    book_dir = Path(args.dir).resolve()
    cfg = load_book_config(book_dir)
    if getattr(args, "profile", None):
        cfg.profile = args.profile.lower()
    if args.cover_style:
        cfg.cover_style = args.cover_style.lower()
    if args.binding:
        cfg.binding = args.binding.lower()
    if args.spine_orientation:
        cfg.spine_orientation = args.spine_orientation.lower()
    book = assemble_book(cfg)

    meta = export_cover_wrap(
        book,
        paper_gsm=args.paper_gsm,
        bleed_mm=args.bleed_mm,
        pages=args.pages,
        back_blurb=args.back_blurb,
        binding=cfg.binding,
        spine_orientation=cfg.spine_orientation,
        profile=cfg.profile,
        paper_type=getattr(args, "paper_type", None),
    )
    spine_note = (
        f"已排书脊竖字({meta['spine_orientation']})"
        if meta["spine_text_enabled"]
        else ("KDP <79 页，已按规定禁用书脊文字" if meta.get("profile") == "kdp" else "书脊 < 6mm，已自动隐藏书脊文字")
    )
    paper_desc = meta.get("paper_type") or f"{args.paper_gsm}g"
    print(f"印刷通封已生成：{meta['path']}")
    if meta.get("kdp_proof_png"):
        print(f"KDP 5 层叠加 Proof 图：{meta['kdp_proof_png']}")
    print(
        f"规格：{cfg.paper.upper()} · {meta['binding']} · 内文 {meta['pages']} 页 ({paper_desc}) · "
        f"书脊 {meta['spine_mm']:.2f}mm（{spine_note}）· "
        f"展平实测 {meta['actual_width_mm']:.2f} × {meta['actual_height_mm']:.2f}mm（含 {meta['bleed_mm']:.2f}mm 出血/包边）"
    )
    for w in meta.get("warnings") or []:
        print(f"  [WARN:{w['code']}] {w['message']}")
    return 0


def _split_markdown_by_h1(raw_text: str) -> tuple[str, list[tuple[str, str]]]:
    """Split a single Markdown book into (optional_book_title, [(heading, body), ...])."""
    frontmatter_re = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
    fm_title = ""
    m_fm = frontmatter_re.match(raw_text)
    if m_fm:
        try:
            meta = yaml.safe_load(m_fm.group(1)) or {}
            if isinstance(meta, dict) and meta.get("title"):
                fm_title = str(meta["title"]).strip()
        except yaml.YAMLError:
            pass
        raw_text = raw_text[m_fm.end() :]

    fence_re = re.compile(r"^\s*(`{3,}|~{3,})")
    h1_re = re.compile(r"^#\s+(.+?)\s*$")
    sections: list[tuple[str, list[str]]] = []
    preamble: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in raw_text.splitlines():
        mf = fence_re.match(line)
        if mf:
            marker = mf.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
        if not in_fence:
            mh = h1_re.match(line)
            if mh:
                sections.append((mh.group(1).strip(), [line]))
                continue
        if sections:
            sections[-1][1].append(line)
        else:
            preamble.append(line)

    if not sections:
        body = raw_text.strip()
        return fm_title, [(fm_title or "正文", body)] if body else []

    book_title = fm_title
    if len(sections) >= 2:
        first_heading, first_lines = sections[0]
        first_body = "\n".join(first_lines[1:]).strip()
        non_empty = [ln for ln in first_body.splitlines() if ln.strip() and ln.strip() != "---"]
        if len(non_empty) <= 6 and len(first_body) < 300:
            if not book_title:
                book_title = first_heading
            sections = sections[1:]

    result = [(h, "\n".join(lines).strip() + "\n") for h, lines in sections]
    return book_title, result


def cmd_import(args: argparse.Namespace) -> int:
    source = Path(args.source).resolve()
    if not source.is_file():
        print(f"未找到源 Markdown 文件：{source}", file=sys.stderr)
        return 1

    target = Path(args.dir).resolve()
    book_yaml = target / "book.yaml"
    if book_yaml.exists() and not args.force:
        print(f"目标目录已存在 book.yaml：{book_yaml}（如需覆盖请加 --force）", file=sys.stderr)
        return 1

    raw = source.read_text(encoding="utf-8")
    inferred_title, sections = _split_markdown_by_h1(raw)
    if not sections:
        print(f"源文件内容为空，无法导入：{source}", file=sys.stderr)
        return 1

    title = args.title or inferred_title or source.stem
    slug = args.slug or source.stem.lower().replace(" ", "-")
    chapters_dir = target / "chapters"
    (target / "assets").mkdir(parents=True, exist_ok=True)
    chapters_dir.mkdir(parents=True, exist_ok=True)

    if args.force:
        for old in chapters_dir.glob("*.md"):
            old.unlink()

    for idx, (_heading, body) in enumerate(sections):
        (chapters_dir / f"{idx:02d}-chapter.md").write_text(body, encoding="utf-8")

    cfg_data = {
        "title": title,
        "subtitle": args.subtitle or "",
        "author": args.author,
        "publisher": "Inkpress Open Books",
        "version": "v0.1",
        "date": "2027-01-01",
        "lang": "zh-CN",
        "slug": slug,
        "license": "CC BY-NC-SA 4.0",
        "site_base_url": args.site_base_url or "",
        "theme": "editorial-a5",
        "paper": "a5",
        "pad_even_pages": True,
        "web_mode": "both",
        "targets": ["pdf", "epub", "web"],
        "checks": {
            "discipline": True,
            "links": True,
            "evidence": True,
            "structure": True,
            "cover": True,
            "epubcheck": True,
            "pdf_fonts": True,
            "strict": False,
        },
    }
    book_yaml.write_text(
        yaml.safe_dump(cfg_data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    print(f"已导入单文件书稿：{source.name} -> {target}（共拆分 {len(sections)} 章）")
    print(f"下一步：运行 `inkpress build {target}`")
    return 0


def cmd_sync_site(args: argparse.Namespace) -> int:
    result = sync_huanghao_site(
        Path(args.dir),
        Path(args.site_root),
        dry_run=bool(args.dry_run),
        sync_covers=bool(args.with_covers),
    )
    if result.status == "up-to-date":
        print(f"[UP-TO-DATE] {result.slug} -> {result.target_file}（内容一致，无需同步）")
    elif result.status == "would-update":
        print(
            f"[DRY-RUN] 将同步 {result.slug} -> {result.target_file} "
            f"({result.target_bytes} B -> {result.source_bytes} B)"
        )
    else:
        print(
            f"[SYNCED] {result.slug} -> {result.target_file} "
            f"({result.source_bytes} B, sha256={result.source_sha256[:12]})"
        )
    for item in result.cover_items:
        tag = item.status.upper()
        print(
            f"  [COVER:{tag}] {item.kind} ({item.declared_url}) -> {item.target_file} "
            f"({item.target_bytes} B -> {item.source_bytes} B)"
        )
    for w in result.warnings:
        print(f"  [WARN] {w}")
    return 0


def cmd_import_manifest(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest).resolve()
    if not manifest_path.is_file():
        print(f"未找到清单文件：{manifest_path}", file=sys.stderr)
        return 1

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    books = data.get("books") or []
    base_dir = manifest_path.parent
    out_root = Path(args.out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    imported = 0
    skipped = 0
    for entry in books:
        status = str(entry.get("status", ""))
        title = str(entry.get("current_title") or entry.get("open_books_dir") or "未命名")
        slug = entry.get("website_slug")
        if args.only_published and status != "published":
            print(f"[SKIP] 《{title}》status={status}（按安全边界跳过非公开书）")
            skipped += 1
            continue
        if not slug:
            print(f"[SKIP] 《{title}》缺少 website_slug")
            skipped += 1
            continue

        rel_entry = str(entry.get("open_books_entry") or "")
        src_path = (base_dir / rel_entry).resolve()
        if not src_path.is_file():
            print(f"[SKIP] 《{title}》未找到源文件：{src_path}", file=sys.stderr)
            skipped += 1
            continue

        ns = argparse.Namespace(
            source=str(src_path),
            dir=str(out_root / slug),
            title=title,
            subtitle="",
            author=args.author,
            slug=slug,
            site_base_url=args.site_base_url,
            force=args.force,
        )
        rc = cmd_import(ns)
        if rc == 0:
            imported += 1
        else:
            skipped += 1

    print(f"清单导入完成：成功 {imported} 本，跳过 {skipped} 本 -> {out_root}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    site_root = Path(args.site_root) if args.site_root else None
    report = inspect_book_status(Path(args.dir), site_root=site_root)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(render_status_table(report))
    if args.fail_on_stale and report.has_stale:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="inkpress",
        description="Inkpress（墨印）— 单源 Markdown 开源书籍多端出版与质检 CLI",
    )
    parser.add_argument("--version", action="version", version=f"inkpress {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="初始化一本新的 Inkpress 书稿项目")
    p_init.add_argument("dir", nargs="?", default=".", help="目标目录")
    p_init.add_argument("--title", default="未命名开源书", help="书名")
    p_init.add_argument("--author", default="作者名", help="作者")
    p_init.add_argument("--force", action="store_true", help="允许覆盖已有 book.yaml")
    p_init.set_defaults(func=cmd_init)

    p_imp = sub.add_parser("import", help="将单文件 Markdown 书稿按一级标题拆分为标准 Inkpress 项目")
    p_imp.add_argument("source", help="源 Markdown 文件路径")
    p_imp.add_argument("dir", help="输出书稿项目目录")
    p_imp.add_argument("--title", default="", help="覆盖书名（默认自动提取）")
    p_imp.add_argument("--subtitle", default="", help="副标题")
    p_imp.add_argument("--author", default="黄昊", help="作者")
    p_imp.add_argument("--slug", default="", help="书目 slug（默认取源文件名）")
    p_imp.add_argument("--site-base-url", default="", help="根相对链接补全域名（如 https://www.huanghao.ink）")
    p_imp.add_argument("--force", action="store_true", help="允许覆盖已有目录")
    p_imp.set_defaults(func=cmd_import)

    p_doc = sub.add_parser("doctor", help="检查本机排版引擎、字体与校验器环境")
    p_doc.set_defaults(func=cmd_doctor)

    p_fonts = sub.add_parser("fonts", help="查看或同步 OFL 1.1 开源字体离线缓存")
    fonts_sub = p_fonts.add_subparsers(dest="fonts_action", required=True)
    p_f_stat = fonts_sub.add_parser("status", help="只读查看三层离线字体命中状态")
    p_f_stat.add_argument("dir", nargs="?", default="", help="可选：书稿项目目录（检查 <book>/fonts）")
    p_f_stat.add_argument("--cache-dir", default="", help="自定义字体缓存目录")
    p_f_stat.add_argument(
        "--preset",
        choices=list(VALID_FONT_PRESETS),
        default="",
        help="仅查看指定字体预设（editorial-classic / literary-warm / modern-tech）",
    )
    p_f_stat.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_f_stat.set_defaults(func=cmd_fonts)

    p_f_sync = fonts_sub.add_parser("sync", help="显式联网下载 OFL 字体并校验 SHA-256 原子写入缓存")
    p_f_sync.add_argument("--cache-dir", default="", help="自定义字体缓存目录")
    p_f_sync.add_argument(
        "--preset",
        choices=list(VALID_FONT_PRESETS),
        default="",
        help="仅同步指定字体预设（editorial-classic / literary-warm / modern-tech）",
    )
    p_f_sync.set_defaults(func=cmd_fonts)

    p_chk = sub.add_parser("check", help="仅运行出版前文稿、链接、证据、术语、结构与封面门禁")
    p_chk.add_argument("dir", nargs="?", default=".", help="书稿目录")
    p_chk.add_argument("--profile", choices=list(VALID_PROFILES), default=None, help="出版配置档（default / kdp）")
    p_chk.set_defaults(func=cmd_check)

    p_bld = sub.add_parser("build", help="一键输出 PDF / EPUB 3 / Web / Audio / Cover Wrap 与出版前体检报告")
    p_bld.add_argument("dir", nargs="?", default=".", help="书稿目录")
    p_bld.add_argument("--profile", choices=list(VALID_PROFILES), default=None, help="出版配置档（default / kdp）")
    p_bld.add_argument("--theme", help="覆盖装帧主题（如 editorial-a5, clean-sans, kdp-nonfiction）")
    p_bld.add_argument(
        "--font-preset",
        choices=list(VALID_FONT_PRESETS),
        help="覆盖字体预设（editorial-classic, literary-warm, modern-tech）",
    )
    p_bld.add_argument("--paper", help="覆盖纸型（a5, 6x9, b6）")
    p_bld.add_argument(
        "--cover-style",
        choices=list(VALID_COVER_STYLES),
        help="覆盖矢量封面风格（editorial, swiss-grid, bold-nonfiction）",
    )
    p_bld.add_argument("--targets", help="指定目标，逗号分隔（pdf,epub,web,audio,cover-wrap）")
    p_bld.add_argument("--allow-errors", action="store_true", help="前置门禁报错时仍继续构建用于预览")
    p_bld.set_defaults(func=cmd_build)

    p_wrap = sub.add_parser("cover-wrap", help="生成带精确书脊与出血裁切/折痕线的印刷通封 PDF")
    p_wrap.add_argument("dir", nargs="?", default=".", help="书稿目录")
    p_wrap.add_argument("--profile", choices=list(VALID_PROFILES), default=None, help="出版配置档（default / kdp）")
    p_wrap.add_argument("--paper-type", choices=list(VALID_KDP_PAPER_TYPES), default=None, help="KDP 纸张类型（bw_white / bw_cream / color_standard / color_premium）")
    p_wrap.add_argument("--paper-gsm", type=int, default=80, help="内文纸张克重（70/80/100/120，默认 80）")
    p_wrap.add_argument("--bleed-mm", type=float, default=None, help="四边出血/包边毫米数（平装默认 3.0，精装默认 15.0）")
    p_wrap.add_argument("--pages", type=int, default=None, help="手动指定内文总页数（默认自动读取已编译 PDF 页数）")
    p_wrap.add_argument("--back-blurb", default="", help="封底简介文案（默认回退至 book.yaml 的 description/subtitle）")
    p_wrap.add_argument(
        "--cover-style",
        choices=list(VALID_COVER_STYLES),
        default=None,
        help="覆盖矢量封面风格（editorial, swiss-grid, bold-nonfiction）",
    )
    p_wrap.add_argument(
        "--binding",
        choices=list(VALID_BINDINGS),
        default=None,
        help="覆盖装帧形态（paperback 平装 / hardcover 精装）",
    )
    p_wrap.add_argument(
        "--spine-orientation",
        choices=list(VALID_SPINE_ORIENTATIONS),
        default=None,
        help="覆盖书脊文字方向（auto / zh-upright / western-90）",
    )
    p_wrap.set_defaults(func=cmd_cover_wrap)

    p_sync = sub.add_parser("sync-site", help="将已构建的 huanghao 协议包同步至主站目录")
    p_sync.add_argument("dir", nargs="?", default=".", help="书稿目录")
    p_sync.add_argument("--site-root", required=True, help="目标主站根目录（如 ~/Developer/codex-workspace/website）")
    p_sync.add_argument("--dry-run", action="store_true", help="仅预检差异，不写入文件")
    p_sync.add_argument("--with-covers", action="store_true", help="解析 lib/library.ts 缓存破坏路径并同步封面与分享图")
    p_sync.set_defaults(func=cmd_sync_site)

    p_iman = sub.add_parser("import-manifest", help="从 open-books 的 books-manifest.json 批量导入公开书")
    p_iman.add_argument("manifest", help="books-manifest.json 路径")
    p_iman.add_argument("--out-root", required=True, help="批量导出书稿项目的根目录")
    p_iman.add_argument("--author", default="黄昊", help="默认作者")
    p_iman.add_argument("--site-base-url", default="https://www.huanghao.ink", help="根相对链接补全域名")
    p_iman.add_argument("--only-published", action="store_true", default=True, help="仅导入 status=published 的公开书（默认开启）")
    p_iman.add_argument("--force", action="store_true", help="覆盖已有书稿目录")
    p_iman.set_defaults(func=cmd_import_manifest)

    p_stat = sub.add_parser("status", help="核对当前书稿与多端构建产物的 SHA-256 指纹对齐状态")
    p_stat.add_argument("dir", nargs="?", default=".", help="书稿目录")
    p_stat.add_argument("--site-root", default="", help="可选：额外核对主站目录中的同步文件")
    p_stat.add_argument("--json", action="store_true", help="以 JSON 格式输出状态明细")
    p_stat.add_argument("--fail-on-stale", action="store_true", help="存在过期产物（STALE）时返回退出码 1")
    p_stat.set_defaults(func=cmd_status)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
