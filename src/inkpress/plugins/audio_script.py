"""v0.2 Audio-script plugin: clean TTS scripts, chunk manifest, and Qwen3-TTS-MLX batch runner."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path
from typing import Any

from inkpress.assembler import AssembledBook

FENCE_BLOCK_RE = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$")
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
INLINE_CODE_RE = re.compile(r"`([^`]+)`")
EMPHASIS_RE = re.compile(r"(\*\*|__|\*|~~)(.*?)\1")
HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
BLOCKQUOTE_RE = re.compile(r"^>\s?", re.MULTILINE)
LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+", re.MULTILINE)
HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$", re.MULTILINE)
FOOTNOTE_REF_RE = re.compile(r"\[\^[^\]]+\]")
FOOTNOTE_DEF_RE = re.compile(r"^\[\^[^\]]+\]:.*$", re.MULTILINE)
CITE_RE = re.compile(r"\[@[A-Za-z0-9_:-]+\]")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _strip_markdown_tables(text: str) -> str:
    """Replace Markdown pipe tables with a brief spoken transition notice."""
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        if (
            "|" in lines[i]
            and i + 1 < len(lines)
            and re.match(r"^\s*\|?[\s:-]+\|[\s|:-]*$", lines[i + 1])
        ):
            out.append("此处有一张对照表，建议配合书面版阅读。")
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                i += 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def markdown_to_spoken_text(markdown_body: str) -> str:
    """Convert chapter Markdown into clean spoken text suitable for Chinese TTS."""
    text = FENCE_BLOCK_RE.sub("此处略去代码示例，详见书面版。", markdown_body)
    text = _strip_markdown_tables(text)
    text = FOOTNOTE_DEF_RE.sub("", text)
    text = FOOTNOTE_REF_RE.sub("", text)
    text = CITE_RE.sub("", text)
    text = IMAGE_RE.sub(lambda m: f"（插图：{m.group(1).strip()}）" if m.group(1).strip() else "", text)
    text = LINK_RE.sub(r"\1", text)
    text = INLINE_CODE_RE.sub(r"\1", text)
    text = EMPHASIS_RE.sub(r"\2", text)
    text = HR_RE.sub("", text)
    text = HEADING_RE.sub("", text)
    text = BLOCKQUOTE_RE.sub("", text)
    text = LIST_MARKER_RE.sub("", text)

    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n+", text)]
    cleaned = [p for p in paragraphs if p]
    return "\n\n".join(cleaned)


def chunk_spoken_text(text: str, max_chars: int = 320) -> list[str]:
    """Split spoken text into TTS-friendly chunks under `max_chars` without cutting sentences."""
    chunks: list[str] = []
    for para in text.split("\n\n"):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            chunks.append(para)
            continue
        sentences = re.split(r"(?<=[。！？；!?])", para)
        buf = ""
        for sent in sentences:
            sent = sent.strip()
            if not sent:
                continue
            if len(buf) + len(sent) <= max_chars:
                buf += sent
            else:
                if buf:
                    chunks.append(buf)
                buf = sent
        if buf:
            chunks.append(buf)
    return chunks


class AudioScriptPlugin:
    name = "audio-script"
    description = "有声书分镜与 TTS 纯净切分导出（对接 Qwen3-TTS-MLX）"

    def build(self, book: AssembledBook, options: dict[str, Any] | bool | None = None) -> Path:
        opts = options if isinstance(options, dict) else {}
        max_chars = int(opts.get("max_chars", 320))
        chars_per_minute = int(opts.get("chars_per_minute", 220))
        tts_repo = str(opts.get("tts_repo", "$HOME/Qwen3-TTS-MLX"))
        speaker = str(opts.get("speaker", "Vivian"))

        cfg = book.config
        out_dir = cfg.build_dir / "audio"
        scripts_dir = out_dir / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)

        chapter_entries: list[dict[str, Any]] = []
        total_spoken_chars = 0
        total_chunks = 0

        for ch in book.chapters:
            spoken = markdown_to_spoken_text(ch.body)
            chunks = chunk_spoken_text(spoken, max_chars=max_chars)
            spoken_chars = len(CJK_RE.findall(spoken))
            est_sec = round(spoken_chars / max(chars_per_minute, 60) * 60)

            script_rel = f"scripts/{ch.index:02d}-{ch.slug}.txt"
            (out_dir / script_rel).write_text("\n\n".join(chunks) + "\n", encoding="utf-8")

            total_spoken_chars += spoken_chars
            total_chunks += len(chunks)
            chapter_entries.append(
                {
                    "index": ch.index,
                    "slug": ch.slug,
                    "title": ch.title,
                    "script_file": script_rel,
                    "spoken_cjk_chars": spoken_chars,
                    "chunk_count": len(chunks),
                    "estimated_seconds": est_sec,
                }
            )

        manifest = {
            "schema": "inkpress-audio-v1",
            "book_slug": cfg.slug,
            "title": cfg.title,
            "author": cfg.author,
            "manuscript_sha256": book.manuscript_sha256,
            "max_chunk_chars": max_chars,
            "chars_per_minute": chars_per_minute,
            "total_spoken_cjk_chars": total_spoken_chars,
            "total_chunks": total_chunks,
            "estimated_total_minutes": round(total_spoken_chars / max(chars_per_minute, 60), 1),
            "tts_backend": "Qwen3-TTS-MLX",
            "default_speaker": speaker,
            "chapters": chapter_entries,
        }
        (out_dir / "audio-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        # Generate ready-to-run Qwen3-TTS-MLX batch synthesis script
        runner_path = out_dir / "run_qwen3_tts.sh"
        runner_path.write_text(
            f"""#!/usr/bin/env bash
set -euo pipefail

# Inkpress（墨印）有声书批量合成脚本 — 对接本地 Qwen3-TTS-MLX
TTS_REPO="${{QWEN3_TTS_REPO:-{tts_repo}}}"
TTS_BIN="$TTS_REPO/.venv/bin/qwen-tts-mlx"
SPEAKER="${{QWEN3_SPEAKER:-{speaker}}}"
SCRIPT_DIR="$(cd "$(dirname "$0")/scripts" && pwd)"
OUT_DIR="$(cd "$(dirname "$0")" && pwd)/wav"
DRY_RUN=0

if [[ "${{1:-}}" == "--dry-run" ]]; then
  DRY_RUN=1
fi

if [[ "$DRY_RUN" -eq 0 && ! -x "$TTS_BIN" ]]; then
  echo "未找到本地 Qwen3-TTS-MLX 可执行文件：$TTS_BIN" >&2
  echo "可通过 QWEN3_TTS_REPO=/path/to/Qwen3-TTS-MLX 指定路径" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
for txt in "$SCRIPT_DIR"/*.txt; do
  base="$(basename "$txt" .txt)"
  out_wav="$OUT_DIR/$base.wav"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[DRY-RUN] $TTS_BIN --speaker \\"$SPEAKER\\" --input \\"$txt\\" --output \\"$out_wav\\""
  else
    echo "正在合成：$base -> $out_wav"
    "$TTS_BIN" --speaker "$SPEAKER" --input "$txt" --output "$out_wav"
  fi
done
""",
            encoding="utf-8",
        )
        runner_path.chmod(runner_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return out_dir
