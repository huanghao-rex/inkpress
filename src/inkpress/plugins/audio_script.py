"""v0.3 Audio-script plugin: pronunciation mapping, SHA-256 resumable TTS runner, and .m4b packager."""

from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path
from typing import Any

import yaml

from inkpress.assembler import AssembledBook
from inkpress.exporters.cover import ensure_cover_image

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

ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
VERSION_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([vV])(\d+(?:\.\d+)+)(?![A-Za-z0-9])")


def load_pronunciation_config(book_root: Path) -> dict[str, Any]:
    """Load optional `<book_root>/checks/pronunciation.yaml` without failing when absent."""
    cfg_path = book_root / "checks" / "pronunciation.yaml"
    if not cfg_path.is_file():
        return {"builtin_normalize": True, "replacements": {}, "regex_replacements": []}

    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"checks/pronunciation.yaml 根节点必须是 YAML 映射：{cfg_path}")

    replacements_raw = raw.get("replacements") or {}
    replacements = {str(k): str(v) for k, v in replacements_raw.items()} if isinstance(replacements_raw, dict) else {}

    regex_rules: list[dict[str, str]] = []
    for item in raw.get("regex_replacements") or []:
        if isinstance(item, dict) and item.get("pattern") is not None:
            regex_rules.append(
                {
                    "pattern": str(item["pattern"]),
                    "replacement": str(item.get("replacement", "")),
                }
            )

    return {
        "builtin_normalize": bool(raw.get("builtin_normalize", True)),
        "replacements": replacements,
        "regex_replacements": regex_rules,
    }


def _apply_builtin_spoken_normalization(text: str) -> str:
    """Apply lightweight default Chinese spoken normalization (dates and version tags)."""

    def _fmt_date(match: re.Match[str]) -> str:
        year, month, day = match.group(1), int(match.group(2)), int(match.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year}年{month}月{day}日"
        return match.group(0)

    def _fmt_version(match: re.Match[str]) -> str:
        prefix, nums = match.group(1), match.group(2)
        return f"{prefix}{nums.replace('.', '点')}"

    text = ISO_DATE_RE.sub(_fmt_date, text)
    text = VERSION_TOKEN_RE.sub(_fmt_version, text)
    return text


def apply_pronunciation_rules(text: str, pronunciation: dict[str, Any] | None = None) -> str:
    """Apply user pronunciation overrides followed by optional built-in Chinese spoken normalization."""
    cfg = pronunciation if pronunciation is not None else {"builtin_normalize": True}

    replacements = cfg.get("replacements") or {}
    for src in sorted(replacements.keys(), key=len, reverse=True):
        if src:
            text = text.replace(src, str(replacements[src]))

    for rule in cfg.get("regex_replacements") or []:
        pattern = rule.get("pattern")
        if pattern:
            text = re.sub(pattern, str(rule.get("replacement", "")), text)

    if cfg.get("builtin_normalize", True):
        text = _apply_builtin_spoken_normalization(text)

    return text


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


def markdown_to_spoken_text(
    markdown_body: str,
    pronunciation: dict[str, Any] | None = None,
) -> str:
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

    text = apply_pronunciation_rules(text, pronunciation)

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
    description = "有声书口播映射、SHA-256 断点续跑与 .m4b 封装导出（对接 Qwen3-TTS-MLX）"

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

        pronunciation = load_pronunciation_config(cfg.root)
        if "builtin_normalize" in opts:
            pronunciation["builtin_normalize"] = bool(opts["builtin_normalize"])

        cover_path = ensure_cover_image(cfg, out_dir)
        try:
            cover_rel = cover_path.relative_to(cfg.root).as_posix()
        except ValueError:
            cover_rel = str(cover_path)

        chapter_entries: list[dict[str, Any]] = []
        total_spoken_chars = 0
        total_chunks = 0

        for ch in book.chapters:
            spoken = markdown_to_spoken_text(ch.body, pronunciation=pronunciation)
            chunks = chunk_spoken_text(spoken, max_chars=max_chars)
            spoken_chars = len(CJK_RE.findall(spoken))
            est_sec = round(spoken_chars / max(chars_per_minute, 60) * 60)

            script_rel = f"scripts/{ch.index:02d}-{ch.slug}.txt"
            script_text = "\n\n".join(chunks) + "\n"
            (out_dir / script_rel).write_text(script_text, encoding="utf-8")
            script_sha256 = hashlib.sha256(script_text.encode("utf-8")).hexdigest()

            total_spoken_chars += spoken_chars
            total_chunks += len(chunks)
            chapter_entries.append(
                {
                    "index": ch.index,
                    "slug": ch.slug,
                    "title": ch.title,
                    "script_file": script_rel,
                    "script_sha256": script_sha256,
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
            "cover_file": cover_rel,
            "m4b_output": f"{cfg.slug}.m4b",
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

        # 1. Resumable Qwen3-TTS-MLX batch synthesis script (with per-chapter SHA-256 sidecar)
        runner_path = out_dir / "run_qwen3_tts.sh"
        runner_path.write_text(
            f"""#!/usr/bin/env bash
set -euo pipefail

# Inkpress（墨印）v0.3 有声书按章断点续跑合成脚本 — 对接本地 Qwen3-TTS-MLX
TTS_REPO="${{QWEN3_TTS_REPO:-{tts_repo}}}"
TTS_BIN="$TTS_REPO/.venv/bin/qwen-tts-mlx"
SPEAKER="${{QWEN3_SPEAKER:-{speaker}}}"
AUDIO_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT_DIR="$AUDIO_DIR/scripts"
OUT_DIR="$AUDIO_DIR/wav"
DRY_RUN=0
FORCE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --force)   FORCE=1 ;;
    *)
      echo "未知参数：$1（支持 --dry-run / --force）" >&2
      exit 1
      ;;
  esac
  shift
done

calc_sha256() {{
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{{print $1}}'
  elif command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{{print $1}}'
  else
    python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$1"
  fi
}}

if [[ "$DRY_RUN" -eq 0 && ! -x "$TTS_BIN" ]]; then
  echo "未找到本地 Qwen3-TTS-MLX 可执行文件：$TTS_BIN" >&2
  echo "可通过 QWEN3_TTS_REPO=/path/to/Qwen3-TTS-MLX 指定路径" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
for txt in "$SCRIPT_DIR"/*.txt; do
  base="$(basename "$txt" .txt)"
  out_wav="$OUT_DIR/$base.wav"
  hash_file="$OUT_DIR/$base.sha256"
  cur_hash="$(calc_sha256 "$txt")"

  if [[ "$FORCE" -eq 0 && -f "$out_wav" && -f "$hash_file" ]]; then
    prev_hash="$(cat "$hash_file" 2>/dev/null || true)"
    if [[ "$prev_hash" == "$cur_hash" ]]; then
      echo "[SKIP] ${{base}}（SHA-256 一致，复用现有音频：${{out_wav}}）"
      continue
    fi
  fi

  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[DRY-RUN] $TTS_BIN --speaker \\"$SPEAKER\\" --input \\"$txt\\" --output \\"$out_wav\\" (sha256=${{cur_hash:0:12}})"
  else
    echo "正在合成：$base -> $out_wav"
    "$TTS_BIN" --speaker "$SPEAKER" --input "$txt" --output "$out_wav"
    printf '%s\\n' "$cur_hash" > "$hash_file"
  fi
done
""",
            encoding="utf-8",
        )
        runner_path.chmod(runner_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        # 2. Single-file .m4b audiobook packaging script (ffmpeg + ffprobe + FFMETADATA1 chapters + cover)
        m4b_script_path = out_dir / "package_m4b.sh"
        m4b_script_path.write_text(
            f"""#!/usr/bin/env bash
set -euo pipefail

# Inkpress（墨印）v0.3 出版级 .m4b 有声书封装脚本
# 响度归一化 (loudnorm I=-16 TP=-1.5 LRA=11) + 章前 0.8s / 章尾 1.8s 静音缓冲 + 精确毫秒章节书签 + 内嵌封面
AUDIO_DIR="$(cd "$(dirname "$0")" && pwd)"
BUILD_DIR="$(cd "$AUDIO_DIR/.." && pwd)"
BOOK_ROOT="$(cd "$BUILD_DIR/.." && pwd)"
MANIFEST="$AUDIO_DIR/audio-manifest.json"
WAV_DIR="$AUDIO_DIR/wav"
OUT_M4B="$BUILD_DIR/{cfg.slug}.m4b"
COVER_PATH="{cover_path}"
DRY_RUN=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    *)
      echo "未知参数：$1（支持 --dry-run）" >&2
      exit 1
      ;;
  esac
  shift
done

if [[ ! -f "$MANIFEST" ]]; then
  echo "未找到 audio-manifest.json：$MANIFEST" >&2
  exit 1
fi

HAS_FFMPEG=1
if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  HAS_FFMPEG=0
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "[DRY-RUN] 清单文件：$MANIFEST"
  echo "[DRY-RUN] 封面文件：$COVER_PATH"
  echo "[DRY-RUN] 目标输出：$OUT_M4B"
  echo "[DRY-RUN] 音频滤镜：loudnorm=I=-16:TP=-1.5:LRA=11,adelay=800:all=1,apad=pad_dur=1.8"
  if [[ "$HAS_FFMPEG" -eq 0 ]]; then
    echo "[DRY-RUN] 提示：本机尚未安装 ffmpeg/ffprobe，正式封装前请运行 brew install ffmpeg"
  fi
  python3 - "$MANIFEST" "$WAV_DIR" <<'PY'
import json, pathlib, sys
manifest = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
wav_dir = pathlib.Path(sys.argv[2])
for ch in manifest.get("chapters", []):
    stem = pathlib.Path(ch["script_file"]).stem
    wav_path = wav_dir / f"{{stem}}.wav"
    state = "OK" if wav_path.is_file() else "MISSING"
    print(f"[DRY-RUN] 第 {{ch['index']:02d}} 章 | {{ch['title']}} | {{wav_path.name}} ({{state}})")
PY
  exit 0
fi

if [[ "$HAS_FFMPEG" -eq 0 ]]; then
  echo "未检测到 ffmpeg 或 ffprobe，无法封装 .m4b 有声书。" >&2
  echo "macOS 请运行：brew install ffmpeg" >&2
  exit 1
fi

WORK_DIR="$(mktemp -d "${{TMPDIR:-/tmp}}/inkpress-m4b.XXXXXX")"
trap 'rm -rf "$WORK_DIR"' EXIT

python3 - "$MANIFEST" "$WAV_DIR" "$WORK_DIR" "$OUT_M4B" "$COVER_PATH" <<'PY'
import json
import pathlib
import subprocess
import sys

manifest_path = pathlib.Path(sys.argv[1])
wav_dir = pathlib.Path(sys.argv[2])
work_dir = pathlib.Path(sys.argv[3])
out_m4b = pathlib.Path(sys.argv[4])
cover_path = pathlib.Path(sys.argv[5])

manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
chapters = manifest.get("chapters") or []
if not chapters:
    print("audio-manifest.json 中没有章节条目，无法封装。", file=sys.stderr)
    sys.exit(1)

def escape_ffmeta(value: str) -> str:
    return (
        value.replace("\\\\", "\\\\\\\\")
        .replace("=", "\\\\=")
        .replace(";", "\\\\;")
        .replace("#", "\\\\#")
        .replace("\\n", " ")
    )

concat_lines = []
ffmeta_lines = [
    ";FFMETADATA1",
    f"title={{escape_ffmeta(str(manifest.get('title', '')))}}",
    f"artist={{escape_ffmeta(str(manifest.get('author', '')))}}",
    f"album={{escape_ffmeta(str(manifest.get('title', '')))}}",
    "genre=Audiobook",
    "",
]

cursor_ms = 0
for ch in chapters:
    stem = pathlib.Path(ch["script_file"]).stem
    src_wav = wav_dir / f"{{stem}}.wav"
    if not src_wav.is_file():
        print(f"缺少章节音频文件：{{src_wav}}（请先运行 run_qwen3_tts.sh）", file=sys.stderr)
        sys.exit(1)

    norm_wav = work_dir / f"{{stem}}.norm.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(src_wav),
            "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=11,adelay=800:all=1,apad=pad_dur=1.8",
            "-ar",
            "44100",
            "-ac",
            "1",
            str(norm_wav),
        ],
        check=True,
    )

    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(norm_wav),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    dur_ms = max(1, round(float(probe.stdout.strip()) * 1000))
    start_ms = cursor_ms
    end_ms = cursor_ms + dur_ms
    cursor_ms = end_ms

    safe_norm = str(norm_wav).replace("'", "'\\\\''")
    concat_lines.append(f"file '{{safe_norm}}'")
    ffmeta_lines.extend(
        [
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={{start_ms}}",
            f"END={{end_ms}}",
            f"title={{escape_ffmeta(str(ch.get('title', stem)))}}",
            "",
        ]
    )

concat_file = work_dir / "concat.txt"
ffmeta_file = work_dir / "chapters.ffmeta"
concat_file.write_text("\\n".join(concat_lines) + "\\n", encoding="utf-8")
ffmeta_file.write_text("\\n".join(ffmeta_lines), encoding="utf-8")

cmd = [
    "ffmpeg",
    "-y",
    "-v",
    "error",
    "-f",
    "concat",
    "-safe",
    "0",
    "-i",
    str(concat_file),
    "-i",
    str(ffmeta_file),
]
if cover_path.is_file():
    cmd.extend(["-i", str(cover_path), "-map", "0:a", "-map", "2:v", "-c:v", "mjpeg", "-disposition:v", "attached_pic"])
else:
    cmd.extend(["-map", "0:a"])

cmd.extend(
    [
        "-map_metadata",
        "1",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(out_m4b),
    ]
)
subprocess.run(cmd, check=True)
print(f"已封装出版级有声书：{{out_m4b}}（共 {{len(chapters)}} 章，总时长 {{cursor_ms / 1000:.1f}} 秒）")
PY
""",
            encoding="utf-8",
        )
        m4b_script_path.chmod(m4b_script_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return out_dir
