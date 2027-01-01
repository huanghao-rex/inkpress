"""Site synchronization with explicit cache-busting cover/share path resolution (`lib/library.ts`)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

SLUG_BLOCK_RE = re.compile(r'slug\s*:\s*["\']([^"\']+)["\']')
COVER_IMAGE_RE = re.compile(r'coverImage\s*:\s*["\']([^"\']+)["\']')
SHARE_IMAGE_RE = re.compile(r'shareImage\s*:\s*["\']([^"\']+)["\']')
DATE_STAMP_RE = re.compile(r"(\d{8})\.webp$")


@dataclass
class CoverSyncItem:
    kind: str  # "coverImage" | "shareImage"
    source_file: Path
    target_file: Path
    declared_url: str
    status: str  # "up-to-date" | "would-update" | "updated" | "skipped"
    source_bytes: int
    target_bytes: int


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
    cover_items: list[CoverSyncItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_library_ts_media_paths(library_ts_path: Path, slug: str) -> dict[str, str]:
    """Extract `coverImage` and `shareImage` declared for `slug` in `lib/library.ts`."""
    if not library_ts_path.is_file():
        return {}
    text = library_ts_path.read_text(encoding="utf-8")
    matches = list(SLUG_BLOCK_RE.finditer(text))
    for idx, m in enumerate(matches):
        if m.group(1) != slug:
            continue
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        chunk = text[start:end]
        out: dict[str, str] = {}
        cm = COVER_IMAGE_RE.search(chunk)
        if cm:
            out["coverImage"] = cm.group(1)
        sm = SHARE_IMAGE_RE.search(chunk)
        if sm:
            out["shareImage"] = sm.group(1)
        return out
    return {}


def _sync_single_asset(
    kind: str,
    src_file: Path,
    declared_url: str,
    site_root: Path,
    *,
    dry_run: bool,
) -> CoverSyncItem:
    rel = declared_url.lstrip("/")
    target_file = (site_root / "public" / rel).resolve()
    try:
        target_file.relative_to(site_root)
    except ValueError as exc:
        raise ValueError(f"{kind} 路径越出站点根目录：{declared_url}") from exc

    src_sha = _file_sha256(src_file)
    src_bytes = src_file.stat().st_size
    tgt_sha = _file_sha256(target_file) if target_file.is_file() else None
    tgt_bytes = target_file.stat().st_size if target_file.is_file() else 0

    if tgt_sha == src_sha:
        status = "up-to-date"
    elif dry_run:
        status = "would-update"
    else:
        target_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = target_file.with_suffix(target_file.suffix + ".tmp")
        shutil.copy2(src_file, tmp)
        tmp.replace(target_file)
        tgt_bytes = src_bytes
        status = "updated"

    return CoverSyncItem(
        kind=kind,
        source_file=src_file,
        target_file=target_file,
        declared_url=declared_url,
        status=status,
        source_bytes=src_bytes,
        target_bytes=tgt_bytes,
    )


def sync_huanghao_site(
    book_dir: Path,
    site_root: Path,
    *,
    dry_run: bool = False,
    sync_covers: bool = False,
) -> SyncResult:
    """Sync a built `huanghao` bundle into a target website repo (e.g. huanghao.ink).

    When `sync_covers=True`, inspects `lib/library.ts` for cache-busted `coverImage`/`shareImage`
    filenames to prevent silent stale-filename mismatches.
    """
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
    try:
        target_md.relative_to(site_root)
    except ValueError as exc:
        raise ValueError(f"target_file 越出站点根目录：{target_rel}") from exc

    src_sha = _file_sha256(source_md)
    src_bytes = source_md.stat().st_size
    tgt_sha = _file_sha256(target_md) if target_md.is_file() else None
    tgt_bytes = target_md.stat().st_size if target_md.is_file() else 0

    if tgt_sha == src_sha:
        md_status = "up-to-date"
    elif dry_run:
        md_status = "would-update"
    else:
        target_md.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_md.with_suffix(target_md.suffix + ".tmp")
        shutil.copy2(source_md, tmp_path)
        tmp_path.replace(target_md)
        tgt_sha = src_sha
        tgt_bytes = src_bytes
        md_status = "updated"

    cover_items: list[CoverSyncItem] = []
    warnings: list[str] = []

    if sync_covers:
        lib_ts = site_root / "lib" / "library.ts"
        declared = parse_library_ts_media_paths(lib_ts, slug)
        if not lib_ts.is_file():
            warnings.append(f"目标站点缺少 {lib_ts}，无法解析缓存破坏文件名，已跳过封面同步以防假同步")
        elif not declared:
            warnings.append(f"在 {lib_ts} 中未找到 slug={slug!r} 的 coverImage / shareImage 声明")
        else:
            candidates = [
                ("coverImage", manifest.get("cover_webp") or f"assets/{slug}-cover.webp"),
                ("shareImage", manifest.get("share_webp") or f"assets/{slug}-share.webp"),
            ]
            for kind, rel_src in candidates:
                declared_url = declared.get(kind)
                if not declared_url:
                    warnings.append(f"lib/library.ts 中 `{slug}` 缺少 `{kind}` 字段，已跳过")
                    continue
                src_asset = (bundle_dir / str(rel_src)).resolve()
                if not src_asset.is_file():
                    fallback = (book_dir / "build" / "_cover" / Path(str(rel_src)).name).resolve()
                    src_asset = fallback if fallback.is_file() else src_asset
                if not src_asset.is_file():
                    warnings.append(f"本地构建包缺少 `{rel_src}`，无法同步 `{kind}`")
                    continue

                # Warn if library.ts lacks a date-stamped cache-buster or uses a legacy filename
                if not DATE_STAMP_RE.search(declared_url):
                    warnings.append(
                        f"`{kind}` ({declared_url}) 未带日期版本号，CDN/浏览器可能命中旧缓存"
                    )
                item = _sync_single_asset(kind, src_asset, declared_url, site_root, dry_run=dry_run)
                cover_items.append(item)

    return SyncResult(
        slug=slug,
        source_file=source_md,
        target_file=target_md,
        status=md_status,
        source_sha256=src_sha,
        target_sha256=tgt_sha,
        source_bytes=src_bytes,
        target_bytes=tgt_bytes,
        cover_items=cover_items,
        warnings=warnings,
    )
