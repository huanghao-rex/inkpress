"""Pre-build manuscript discipline, link, evidence, glossary, structure, and cover checks."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from PIL import Image

from inkpress.assembler import AssembledBook, CJK_CHAR_RE, WORD_RE
from inkpress.checks import PreflightReport
from inkpress.kdp import evaluate_kdp_listing, validate_kdp_spec

PLACEHOLDERS = [
    "[VERIFICATION GAP]",
    "[TBD]",
    "[待核实]",
    "[待补充]",
    "TODO:",
    "FIXME:",
]

OVERCLAIM_ZH = [
    "毫无疑问",
    "众所周知",
    "毋庸置疑",
    "百分之百证明",
    "铁板钉钉",
    "无可辩驳",
]

ALLOW_TERM_COMMENT = "<!-- inkpress:allow-term -->"

IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
CITE_RE = re.compile(r"\[@([A-Za-z0-9_:-]+)\]")
BIB_KEY_RE = re.compile(r"@\w+\s*\{\s*([^,\s]+)\s*,")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+\S")
INLINE_CODE_RE = re.compile(r"`[^`]*`")
QUOTED_SEGMENTS_RE = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"\n]*\"")
FOOTNOTE_DEF_RE = re.compile(r"^\[\^([^\]]+)\]:")
FOOTNOTE_REF_RE = re.compile(r"\[\^([^\]]+)\](?!:)")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


@dataclass
class GlossaryRule:
    canonical: str
    aliases: list[str]
    allow_in_quotes: bool = True


def _iter_non_code_lines(text: str):
    """Yield (lineno, line) pairs outside fenced code blocks."""
    in_fence = False
    fence_char = ""
    fence_len = 0
    for lineno, line in enumerate(text.splitlines(), start=1):
        m = FENCE_RE.match(line)
        if m:
            marker = m.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            continue
        if not in_fence:
            yield lineno, line


def _load_extra_forbidden(book_root: Path, cfg_words: list[str]) -> list[str]:
    words = list(cfg_words)
    custom = book_root / "checks" / "forbidden.txt"
    if custom.is_file():
        for line in custom.read_text(encoding="utf-8").splitlines():
            w = line.strip()
            if w and not w.startswith("#"):
                words.append(w)
    return list(dict.fromkeys(words))


def _load_glossary_rules(book_root: Path) -> list[GlossaryRule] | None:
    """Load optional `checks/glossary.yaml`. Returns None when the file does not exist."""
    glossary_path = book_root / "checks" / "glossary.yaml"
    if not glossary_path.is_file():
        return None

    raw = yaml.safe_load(glossary_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"checks/glossary.yaml 根节点必须是 YAML 映射：{glossary_path}")

    rules: list[GlossaryRule] = []
    for entry in raw.get("terms") or []:
        if not isinstance(entry, dict):
            continue
        canonical = str(entry.get("canonical", "")).strip()
        aliases = [str(a).strip() for a in (entry.get("aliases") or []) if str(a).strip()]
        if canonical and aliases:
            rules.append(
                GlossaryRule(
                    canonical=canonical,
                    aliases=aliases,
                    allow_in_quotes=bool(entry.get("allow_in_quotes", True)),
                )
            )
    return rules


def _check_glossary(book: AssembledBook, report: PreflightReport) -> None:
    rules = _load_glossary_rules(book.config.root)
    if rules is None:
        return

    cfg = book.config.checks
    level = "ERROR" if cfg.strict else "WARN"
    hits = 0

    for ch in book.chapters:
        for lineno, line in _iter_non_code_lines(ch.body):
            if ALLOW_TERM_COMMENT in line:
                continue
            loc = f"{ch.rel_path}:{lineno}"
            no_inline_code = INLINE_CODE_RE.sub("", line)
            no_quotes = QUOTED_SEGMENTS_RE.sub("", no_inline_code)

            for rule in rules:
                haystack = no_quotes if rule.allow_in_quotes else no_inline_code
                for alias in rule.aliases:
                    if alias in haystack:
                        hits += 1
                        report.add(
                            level,
                            "TERM-ALIAS",
                            f"术语不统一：命中别名 `{alias}`，建议统一为规范术语 `{rule.canonical}`",
                            loc,
                        )

    if hits == 0:
        report.add(
            "PASS",
            "TERM-CLEAN",
            f"全书术语一致性检查通过（已校验 {len(rules)} 组规范术语）",
        )


def _check_structure(book: AssembledBook, report: PreflightReport) -> None:
    cfg = book.config.checks
    skip_level = "ERROR" if cfg.strict else "WARN"
    issues = 0

    footnote_defs: dict[str, list[str]] = {}
    footnote_refs: dict[str, list[str]] = {}

    for ch in book.chapters:
        prev_heading_level = 0
        non_heading_parts: list[str] = []

        for lineno, line in _iter_non_code_lines(ch.body):
            loc = f"{ch.rel_path}:{lineno}"

            hm = ATX_HEADING_RE.match(line)
            if hm:
                level = len(hm.group(1))
                if prev_heading_level > 0 and level - prev_heading_level > 1:
                    issues += 1
                    report.add(
                        skip_level,
                        "STRUCT-HEADING-SKIP",
                        f"标题层级跳级：从 H{prev_heading_level} 直接跳至 H{level}（跨级超过 1）",
                        loc,
                    )
                prev_heading_level = level
            else:
                non_heading_parts.append(line)

            dm = FOOTNOTE_DEF_RE.match(line)
            if dm:
                fid = dm.group(1).strip()
                footnote_defs.setdefault(fid, []).append(loc)
                rest = INLINE_CODE_RE.sub("", line[dm.end() :])
                for rm in FOOTNOTE_REF_RE.finditer(rest):
                    footnote_refs.setdefault(rm.group(1).strip(), []).append(loc)
            else:
                clean_line = INLINE_CODE_RE.sub("", line)
                for rm in FOOTNOTE_REF_RE.finditer(clean_line):
                    footnote_refs.setdefault(rm.group(1).strip(), []).append(loc)

        substantive_text = HTML_COMMENT_RE.sub("", "\n".join(non_heading_parts))
        cjk_count = len(CJK_CHAR_RE.findall(substantive_text))
        latin_count = len(WORD_RE.findall(substantive_text))
        has_fenced_code = bool(FENCE_RE.search(ch.body))
        if (cjk_count + latin_count) < 5 and not has_fenced_code:
            issues += 1
            report.add(
                "WARN",
                "STRUCT-EMPTY-CHAPTER",
                f"疑似空章节：除标题外实质内容仅 {cjk_count + latin_count} 字/词（阈值 5）",
                ch.rel_path,
            )

    for fid, locs in footnote_refs.items():
        if fid not in footnote_defs:
            issues += 1
            report.add(
                "ERROR",
                "STRUCT-FOOTNOTE-ORPHAN",
                f"孤立脚注引用：正文引用了 `[^{fid}]` 但全书缺少对应 `[^{fid}]:` 定义",
                locs[0],
            )

    for fid, locs in footnote_defs.items():
        if fid not in footnote_refs:
            issues += 1
            report.add(
                "WARN",
                "STRUCT-FOOTNOTE-ORPHAN",
                f"未使用的脚注定义：定义了 `[^{fid}]:` 但正文从未引用",
                locs[0],
            )

    if issues == 0:
        report.add("PASS", "STRUCT-OK", "出版结构体检通过（标题层级、章节正文与脚注引用完整）")


def _validate_cover_image_asset(
    book: AssembledBook,
    report: PreflightReport,
    *,
    rel_path: str,
    label: str,
) -> None:
    cfg = book.config
    img_path = (cfg.root / rel_path).resolve()
    if not img_path.is_file():
        report.add(
            "ERROR",
            "COVER-MISSING",
            f"{label}文件不存在：`{rel_path}`",
            "book.yaml",
        )
        return

    try:
        with Image.open(img_path) as im:
            im.load()
            width, height = im.size
    except Exception as exc:
        report.add(
            "ERROR",
            "COVER-INVALID",
            f"{label}图片无法解码（`{rel_path}`）：{exc}",
            "book.yaml",
        )
        return

    ratio = (width / height) if height else 0.0
    issues = 0

    if width < 1000 or height < 1500:
        issues += 1
        level = "ERROR" if cfg.checks.strict else "WARN"
        report.add(
            level,
            "COVER-LOW-RES",
            f"{label}分辨率偏低（{width}×{height}px，出版建议 ≥ 1000×1500px）",
            rel_path,
        )

    if not (0.55 <= ratio <= 0.85):
        issues += 1
        report.add(
            "WARN",
            "COVER-ASPECT",
            f"{label}宽高比异常（{ratio:.2f}，竖版书封建议在 0.55–0.85 之间，理想 2:3 ≈ 0.67）",
            rel_path,
        )

    if issues == 0:
        report.add(
            "PASS",
            "COVER-OK",
            f"{label}体检通过（{width}×{height}px，宽高比 {ratio:.2f}）",
            rel_path,
        )
        if width < 1600 or height < 2560:
            report.add(
                "INFO",
                "COVER-KDP-HINT",
                f"提示：{label}当前 {width}×{height}px，如需上架 Amazon KDP 推荐准备 1600×2560px（1:1.6）母版",
                rel_path,
            )


def _check_cover(book: AssembledBook, report: PreflightReport) -> None:
    """Validate `cover`, `cover_artwork`, and `cover_title_lines` when configured in `book.yaml`."""
    cfg = book.config
    if not cfg.checks.cover:
        return

    # 1. Validate explicit semantic title line breaks if configured
    if cfg.cover_title_lines:
        if any(not str(line).strip() for line in cfg.cover_title_lines):
            report.add(
                "ERROR",
                "COVER-TITLE-LINES-INVALID",
                "cover_title_lines 存在空白行，请移除空行后再构建",
                "book.yaml",
            )
        else:
            joined = re.sub(r"\s+", "", "".join(cfg.cover_title_lines))
            expected = re.sub(r"\s+", "", cfg.title)
            if joined != expected:
                report.add(
                    "ERROR",
                    "COVER-TITLE-LINES-MISMATCH",
                    f"cover_title_lines 拼接文本（{joined!r}）与 title（{expected!r}）不一致，请检查漏字或错字",
                    "book.yaml",
                )

    # 2. Warn when both `cover` and `cover_artwork` are set simultaneously
    if cfg.cover and cfg.cover_artwork:
        report.add(
            "WARN",
            "COVER-PRIORITY",
            f"同时配置了 cover（`{cfg.cover}`）与 cover_artwork（`{cfg.cover_artwork}`）：构建时 cover 优先于 cover_artwork",
            "book.yaml",
        )

    # Progressive disclosure: stay silent when neither cover nor cover_artwork is set
    if cfg.cover:
        _validate_cover_image_asset(book, report, rel_path=cfg.cover, label="自定义封面")
    if cfg.cover_artwork:
        _validate_cover_image_asset(book, report, rel_path=cfg.cover_artwork, label="无字封面底图")


def run_preflight_checks(book: AssembledBook, report: PreflightReport) -> None:
    cfg = book.config.checks
    extra_forbidden = _load_extra_forbidden(book.config.root, cfg.forbidden_words)

    placeholder_hits = 0
    overclaim_hits = 0
    forbidden_hits = 0
    missing_assets = 0

    for ch in book.chapters:
        for lineno, line in _iter_non_code_lines(ch.body):
            loc = f"{ch.rel_path}:{lineno}"

            if cfg.discipline:
                for token in PLACEHOLDERS:
                    if token in line:
                        placeholder_hits += 1
                        report.add("ERROR", "DISC-PLACEHOLDER", f"发现未决占位符 `{token}`", loc)

                for word in OVERCLAIM_ZH:
                    if word in line:
                        overclaim_hits += 1
                        level = "ERROR" if cfg.strict else "WARN"
                        report.add(level, "DISC-OVERCLAIM", f"存在过度断言用语 `{word}`", loc)

                for word in extra_forbidden:
                    if word in line:
                        forbidden_hits += 1
                        report.add("ERROR", "DISC-FORBIDDEN", f"命中自定义禁用词 `{word}`", loc)

            if cfg.links:
                for m in IMAGE_RE.finditer(line):
                    target = m.group(1).strip().split()[0]
                    if target.startswith(("http://", "https://", "data:")):
                        continue
                    resolved_chapter = (ch.abs_path.parent / target).resolve()
                    resolved_root = (book.config.root / target).resolve()
                    if not (resolved_chapter.is_file() or resolved_root.is_file()):
                        missing_assets += 1
                        report.add("ERROR", "LINK-IMAGE-MISSING", f"图片文件不存在：`{target}`", loc)

                for m in LINK_RE.finditer(line):
                    target = m.group(1).strip().split()[0]
                    if target.startswith(("http://", "https://", "mailto:", "#")):
                        continue
                    if target.startswith("/"):
                        if not book.config.site_base_url:
                            missing_assets += 1
                            report.add(
                                "WARN",
                                "LINK-ROOT-RELATIVE",
                                f"根相对链接 `{target}` 在 EPUB 中会报错，请在 book.yaml 配置 site_base_url",
                                loc,
                            )
                        continue
                    clean = target.split("#", 1)[0].split("?", 1)[0]
                    if clean and not (ch.abs_path.parent / clean).resolve().exists():
                        missing_assets += 1
                        report.add("WARN", "LINK-LOCAL-MISSING", f"本地相对链接目标不存在：`{target}`", loc)

    if cfg.discipline:
        if placeholder_hits == 0 and forbidden_hits == 0:
            report.add(
                "PASS",
                "DISC-CLEAN",
                f"文稿纪律硬门禁通过（占位符 0，禁用词 0，过冲词提示 {overclaim_hits}）",
            )

    if cfg.links and missing_assets == 0:
        report.add("PASS", "LINK-LOCAL-OK", "所有本地图片与相对路径链接检查通过")

    if cfg.evidence:
        _check_evidence(book, report)

    _check_glossary(book, report)

    if cfg.structure:
        _check_structure(book, report)

    _check_cover(book, report)

    if book.config.profile == "kdp":
        _check_kdp_preflight(book, report)


def _check_kdp_preflight(book: AssembledBook, report: PreflightReport) -> None:
    """Run KDP pre-build checks: spec matrix, workbench handoff gate, and listing metadata."""
    cfg = book.config
    paper_type = str(cfg.kdp.get("paper_type", "bw_white")).strip().lower() or "bw_white"
    try:
        warns = validate_kdp_spec(binding=cfg.binding, trim=cfg.paper, paper_type=paper_type)
        for w in warns:
            report.add("WARN", w["code"], w["message"], "book.yaml")
        report.add(
            "PASS",
            "KDP-SPEC-OK",
            f"KDP 印刷规格矩阵校验通过（{cfg.binding} / {cfg.paper} / {paper_type}）",
            "book.yaml",
        )
    except ValueError as exc:
        report.add("ERROR", "KDP-SPEC-INVALID", str(exc), "book.yaml")

    if cfg.pdf_cover:
        report.add(
            "WARN",
            "KDP-PDF-COVER-DISABLED",
            "KDP 严禁内文 PDF 包含封面页，已自动强制关闭内文 pdf_cover（封面仅用于 EPUB 与通封）",
            "book.yaml",
        )

    # Check kdp-handoff.json from kdp-voice-workbench if present
    handoff_path = cfg.root / "kdp-handoff.json"
    if handoff_path.is_file():
        try:
            handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
        except Exception as exc:
            report.add("ERROR", "KDP-HANDOFF-INVALID", f"kdp-handoff.json 解析失败：{exc}", "kdp-handoff.json")
        else:
            has_demo = bool(handoff.get("hasDemo"))
            missing_drafts = int(handoff.get("missingDraftCount") or 0)
            unconfirmed = int(handoff.get("unconfirmedCount") or 0)
            stale = int(handoff.get("staleCount") or 0)
            if has_demo:
                report.add(
                    "ERROR",
                    "KDP-HANDOFF-DEMO",
                    "交接包包含演示数据（is_demo=1），严禁编译为 KDP 出版成品",
                    "kdp-handoff.json",
                )
            if missing_drafts > 0:
                report.add(
                    "ERROR",
                    "KDP-HANDOFF-MISSING-DRAFT",
                    f"交接包存在 {missing_drafts} 个缺少英文稿的小节，阻断 KDP 构建",
                    "kdp-handoff.json",
                )
            if unconfirmed > 0 or stale > 0:
                level = "ERROR" if cfg.checks.strict else "WARN"
                report.add(
                    level,
                    "KDP-HANDOFF-UNVERIFIED",
                    f"交接包存在未闭环段落（未确认原意 {unconfirmed} 处，过期英文稿 {stale} 处）",
                    "kdp-handoff.json",
                )
            if not has_demo and missing_drafts == 0 and unconfirmed == 0 and stale == 0:
                report.add(
                    "PASS",
                    "KDP-HANDOFF-OK",
                    "工作台交接包（kdp-handoff.json）来源与复核状态校验通过",
                    "kdp-handoff.json",
                )

    # Listing & metadata preflight
    raw_kw = cfg.kdp.get("keywords")
    kw_list = [str(x) for x in raw_kw] if isinstance(raw_kw, list) else None
    desc = str(cfg.kdp.get("description") or cfg.description or "")
    for item in evaluate_kdp_listing(
        title=cfg.title,
        subtitle=cfg.subtitle,
        keywords=kw_list,
        description=desc,
    ):
        report.add(item["level"], item["code"], item["message"], "book.yaml")


def _check_evidence(book: AssembledBook, report: PreflightReport) -> None:
    ev_dir = book.config.evidence_dir
    if not ev_dir.is_dir():
        report.add("INFO", "EVID-SKIP", "未启用 evidence/ 目录，跳过源卡引用一致性检查")
        return

    known_keys: set[str] = set()
    for bib in ev_dir.rglob("*.bib"):
        known_keys.update(BIB_KEY_RE.findall(bib.read_text(encoding="utf-8")))
    for md in ev_dir.rglob("*.md"):
        known_keys.add(md.stem)

    missing_cites = 0
    for ch in book.chapters:
        for lineno, line in _iter_non_code_lines(ch.body):
            for m in CITE_RE.finditer(line):
                key = m.group(1)
                if key not in known_keys:
                    missing_cites += 1
                    report.add(
                        "ERROR",
                        "EVID-MISSING-KEY",
                        f"引文 `[@{key}]` 未在 evidence/ 源卡或 .bib 中登记",
                        f"{ch.rel_path}:{lineno}",
                    )

    if missing_cites == 0:
        report.add("PASS", "EVID-OK", f"源卡与引文一致性通过（已索引 {len(known_keys)} 条来源）")
