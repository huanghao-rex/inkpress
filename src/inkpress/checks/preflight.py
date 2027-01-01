"""Pre-build manuscript discipline, link, and evidence consistency checks."""

from __future__ import annotations

import re
from pathlib import Path

from inkpress.assembler import AssembledBook
from inkpress.checks import PreflightReport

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

IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
CITE_RE = re.compile(r"\[@([A-Za-z0-9_:-]+)\]")
BIB_KEY_RE = re.compile(r"@\w+\s*\{\s*([^,\s]+)\s*,")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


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
