"""Single-source Markdown manuscript assembler."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from inkpress.config import BookConfig

FRONTMATTER_RE = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.DOTALL)
HEADING1_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
WORD_RE = re.compile(r"[A-Za-z0-9_]+")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
IMG_MD_RE = re.compile(r"(!\[[^\]]*\]\()([^)\s]+)([^)]*\))")
ROOT_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\((/[^)\s]+)\)")


def _transform_outside_fences(text: str, fn) -> str:
    """Apply a line-level transform only outside fenced code blocks."""
    out: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in text.splitlines(keepends=True):
        m = FENCE_RE.match(line)
        if m:
            marker = m.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                in_fence = False
            out.append(line)
            continue
        out.append(line if in_fence else fn(line))
    return "".join(out)


def _normalize_chapter_image_paths(body: str, chapter_dir: Path, book_root: Path) -> str:
    """Normalize local image paths in a chapter so they resolve relative to book_root."""
    root_resolved = book_root.resolve()

    def _replace(match: re.Match[str]) -> str:
        prefix, target, suffix = match.group(1), match.group(2), match.group(3)
        if target.startswith(("http://", "https://", "data:", "/")):
            return match.group(0)
        cand_chapter = (chapter_dir / target).resolve()
        cand_root = (root_resolved / target).resolve()
        chosen = cand_chapter if cand_chapter.is_file() else (cand_root if cand_root.is_file() else None)
        if chosen is not None:
            try:
                rel = chosen.relative_to(root_resolved).as_posix()
                return f"{prefix}{rel}{suffix}"
            except ValueError:
                return match.group(0)
        return match.group(0)

    return _transform_outside_fences(body, lambda line: IMG_MD_RE.sub(_replace, line))


@dataclass
class ChapterDoc:
    index: int
    rel_path: str
    abs_path: Path
    title: str
    slug: str
    body: str
    cjk_chars: int
    latin_words: int


@dataclass
class AssembledBook:
    config: BookConfig
    chapters: list[ChapterDoc]
    manuscript_md: str
    manuscript_sha256: str
    total_cjk_chars: int
    total_latin_words: int


def _strip_frontmatter(text: str) -> str:
    return FRONTMATTER_RE.sub("", text, count=1).lstrip("\n")


def _extract_title(body: str, fallback: str) -> str:
    m = HEADING1_RE.search(body)
    if m:
        return m.group(1).strip()
    return fallback


def resolve_root_relative_links(markdown_text: str, site_base_url: str) -> str:
    """Expand root-relative links like (/contact/) to absolute URLs for EPUB/PDF/standalone."""
    if not site_base_url:
        return markdown_text
    base = site_base_url.rstrip("/")
    return _transform_outside_fences(
        markdown_text,
        lambda line: ROOT_LINK_RE.sub(rf"[\1]({base}\2)", line),
    )


def assemble_book(config: BookConfig) -> AssembledBook:
    if not config.chapters:
        raise ValueError("未找到任何章节文件，请检查 chapters/ 目录或 book.yaml 的 chapters 配置")

    chapters: list[ChapterDoc] = []
    parts: list[str] = []

    for idx, rel in enumerate(config.chapters, start=1):
        abs_path = (config.root / rel).resolve()
        if not abs_path.is_file():
            raise FileNotFoundError(f"章节文件不存在：{rel} ({abs_path})")

        raw = abs_path.read_text(encoding="utf-8")
        body = _strip_frontmatter(raw).strip()
        normalized_body = _normalize_chapter_image_paths(body, abs_path.parent, config.root)
        title = _extract_title(normalized_body, abs_path.stem)
        cjk = len(CJK_CHAR_RE.findall(normalized_body))
        latin = len(WORD_RE.findall(normalized_body))

        chapters.append(
            ChapterDoc(
                index=idx,
                rel_path=rel,
                abs_path=abs_path,
                title=title,
                slug=f"ch-{idx:02d}",
                body=normalized_body,
                cjk_chars=cjk,
                latin_words=latin,
            )
        )
        parts.append(normalized_body)

    manuscript_md = "\n\n".join(parts) + "\n"
    sha = hashlib.sha256(manuscript_md.encode("utf-8")).hexdigest()

    return AssembledBook(
        config=config,
        chapters=chapters,
        manuscript_md=manuscript_md,
        manuscript_sha256=sha,
        total_cjk_chars=sum(c.cjk_chars for c in chapters),
        total_latin_words=sum(c.latin_words for c in chapters),
    )
