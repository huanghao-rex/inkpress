"""Site synchronization and open-books manifest batch import utilities."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass
class SyncResult:
    slug: str
    source_file: Path
    target_file: Path
    status: str  # "up-to-date" | "would-update" | "updated"
    source_sha256: str
    target_sha256: str | None
    source_bytes: int
    target_bytes: int


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync_huanghao_site(
    book_dir: Path,
    site_root: Path,
    *,
    dry_run: bool = False,
) -> SyncResult:
    """Sync a built `huanghao` bundle into a target website repo (e.g. huanghao.ink)."""
    book_dir = book_dir.resolve()
    site_root = site_root.resolve()

    bundle_dir = book_dir / "build" / "web" / "huanghao"
    manifest_path = bundle_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(
            f"未找到站点同步包：{manifest_path}（请先运行 `inkpress build {book_dir}`）"
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") != "inkpress-huanghao-v1":
        raise ValueError(f"不支持的 manifest schema：{manifest.get('schema')}")

    slug = str(manifest["slug"])
    source_md = bundle_dir / f"{slug}.md"
    if not source_md.is_file():
        raise FileNotFoundError(f"未找到导出文稿：{source_md}")

    target_rel = str(manifest.get("target_file") or f"content/library/{slug}.md")
    target_md = (site_root / target_rel).resolve()
    # Guard against path traversal outside site_root
    try:
        target_md.relative_to(site_root)
    except ValueError as exc:
        raise ValueError(f"target_file 越出站点根目录：{target_rel}") from exc

    src_sha = _file_sha256(source_md)
    src_bytes = source_md.stat().st_size
    tgt_sha = _file_sha256(target_md) if target_md.is_file() else None
    tgt_bytes = target_md.stat().st_size if target_md.is_file() else 0

    if tgt_sha == src_sha:
        return SyncResult(
            slug=slug,
            source_file=source_md,
            target_file=target_md,
            status="up-to-date",
            source_sha256=src_sha,
            target_sha256=tgt_sha,
            source_bytes=src_bytes,
            target_bytes=tgt_bytes,
        )

    if dry_run:
        return SyncResult(
            slug=slug,
            source_file=source_md,
            target_file=target_md,
            status="would-update",
            source_sha256=src_sha,
            target_sha256=tgt_sha,
            source_bytes=src_bytes,
            target_bytes=tgt_bytes,
        )

    target_md.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_md.with_suffix(target_md.suffix + ".tmp")
    shutil.copy2(source_md, tmp_path)
    tmp_path.replace(target_md)

    return SyncResult(
        slug=slug,
        source_file=source_md,
        target_file=target_md,
        status="updated",
        source_sha256=src_sha,
        target_sha256=src_sha,
        source_bytes=src_bytes,
        target_bytes=src_bytes,
    )
