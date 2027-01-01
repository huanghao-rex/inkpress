"""OFL 1.1 open-source font manifest, SHA-256 atomic cache, and 3-layer offline resolution."""

from __future__ import annotations

import hashlib
import io
import json
import os
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

SFNT_MAGIC_HEADERS: tuple[bytes, ...] = (
    b"\x00\x01\x00\x00",  # TrueType (.ttf)
    b"OTTO",              # OpenType CFF (.otf)
    b"true",              # Apple TrueType
    b"ttcf",              # TrueType Collection (.ttc)
)

MANIFEST_PATH = Path(__file__).resolve().parent / "fonts_manifest.json"


@dataclass(frozen=True)
class FontAsset:
    id: str
    family: str
    filename: str
    url: str
    sha256: str = ""
    license: str = "SIL OFL 1.1"
    role: str = "serif"
    typst_family: str = ""
    archive_member: str = ""
    reserved_font_names: tuple[str, ...] = ()
    ps_prefixes: tuple[str, ...] = ()
    license_file: str = ""
    presets: tuple[str, ...] = ("editorial-classic",)


def load_font_manifest(manifest_path: Path = MANIFEST_PATH) -> tuple[FontAsset, ...]:
    """Load the single-source SIL OFL 1.1 font manifest from `fonts_manifest.json`."""
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets: list[FontAsset] = []
    for item in raw.get("assets") or []:
        assets.append(
            FontAsset(
                id=str(item["id"]),
                family=str(item["family"]),
                typst_family=str(item.get("typst_family") or item["family"]),
                filename=str(item["filename"]),
                archive_member=str(item.get("archive_member") or ""),
                url=str(item["url"]),
                sha256=str(item.get("sha256") or ""),
                license=str(item.get("license") or "SIL OFL 1.1"),
                role=str(item.get("role") or "serif"),
                reserved_font_names=tuple(str(x) for x in (item.get("reserved_font_names") or [])),
                ps_prefixes=tuple(str(x) for x in (item.get("ps_prefixes") or [])),
                license_file=str(item.get("license_file") or ""),
                presets=tuple(str(x) for x in (item.get("presets") or ["editorial-classic"])),
            )
        )
    return tuple(assets)


# Curated SIL OFL 1.1 open-source typography manifest loaded from fonts_manifest.json.
# Network downloads occur ONLY when the user explicitly runs `inkpress fonts sync`.
# `inkpress build` / `cover-wrap` are strictly offline and never hit the network.
FONT_MANIFEST: tuple[FontAsset, ...] = load_font_manifest()

SYSTEM_FONT_DIRS: tuple[Path, ...] = (
    Path.home() / "Library" / "Fonts",
    Path("/Library/Fonts"),
    Path("/System/Library/Fonts"),
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
)


def filter_manifest_by_preset(
    manifest: tuple[FontAsset, ...] = FONT_MANIFEST,
    preset: str | None = None,
) -> tuple[FontAsset, ...]:
    if not preset:
        return manifest
    target = preset.strip().lower()
    filtered = tuple(a for a in manifest if target in a.presets)
    if not filtered:
        raise ValueError(f"字体清单中未找到预设 {preset!r} 对应的资产")
    return filtered


def default_font_cache_dir() -> Path:
    env_override = os.environ.get("INKPRESS_FONT_CACHE", "").strip()
    if env_override:
        return Path(env_override).expanduser().resolve()
    return (Path.home() / ".cache" / "inkpress" / "fonts").resolve()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_valid_sfnt_bytes(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] in SFNT_MAGIC_HEADERS


def _load_lockfile(cache_dir: Path) -> dict[str, str]:
    lock_path = cache_dir / "fonts-lock.json"
    if not lock_path.is_file():
        return {}
    try:
        raw = json.loads(lock_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): str(v).lower() for k, v in raw.items() if isinstance(v, str)}
    except (OSError, ValueError):
        return {}
    return {}


def _save_lockfile(cache_dir: Path, locks: dict[str, str]) -> None:
    lock_path = cache_dir / "fonts-lock.json"
    tmp_lock = cache_dir / ".fonts-lock.json.tmp"
    tmp_lock.write_text(
        json.dumps(dict(sorted(locks.items())), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp_lock.replace(lock_path)


def resolve_typst_font_paths(
    book_root: Path | None = None,
    *,
    cache_dir: Path | None = None,
) -> list[Path]:
    """Return existing font directories in strict offline precedence:
    1. Project-local `<book_root>/fonts` and `<book_root>/assets/fonts`
    2. User cache `~/.cache/inkpress/fonts` (or `cache_dir`)
    """
    paths: list[Path] = []
    if book_root is not None:
        root_resolved = book_root.resolve()
        for candidate in (root_resolved / "fonts", root_resolved / "assets" / "fonts"):
            if candidate.is_dir() and candidate not in paths:
                paths.append(candidate)

    resolved_cache = cache_dir.resolve() if cache_dir is not None else default_font_cache_dir()
    if resolved_cache.is_dir() and resolved_cache not in paths:
        paths.append(resolved_cache)

    return paths


def typst_font_args(
    book_root: Path | None = None,
    *,
    cache_dir: Path | None = None,
    ignore_system_fonts: bool = True,
) -> list[str]:
    """Build `--ignore-system-fonts` and `--font-path <dir>` CLI arguments for Typst."""
    args: list[str] = []
    if ignore_system_fonts:
        args.append("--ignore-system-fonts")
    for p in resolve_typst_font_paths(book_root, cache_dir=cache_dir):
        args.extend(["--font-path", str(p)])
    return args


def _find_in_system_fonts(filename: str) -> Path | None:
    for base in SYSTEM_FONT_DIRS:
        if not base.is_dir():
            continue
        direct = base / filename
        if direct.is_file():
            return direct
    return None


def inspect_fonts_status(
    book_root: Path | None = None,
    *,
    cache_dir: Path | None = None,
    manifest: tuple[FontAsset, ...] = FONT_MANIFEST,
    preset: str | None = None,
) -> dict[str, Any]:
    """Read-only 3-layer font resolution report (never touches network)."""
    active_manifest = filter_manifest_by_preset(manifest, preset)
    resolved_cache = cache_dir.resolve() if cache_dir is not None else default_font_cache_dir()
    proj_dirs: list[Path] = []
    if book_root is not None:
        root_resolved = book_root.resolve()
        proj_dirs = [root_resolved / "fonts", root_resolved / "assets" / "fonts"]
    locks = _load_lockfile(resolved_cache)

    entries: list[dict[str, Any]] = []
    for asset in active_manifest:
        layer = "missing"
        found_path: str | None = None
        for pdir in proj_dirs:
            if (pdir / asset.filename).is_file():
                layer = "project"
                found_path = str(pdir / asset.filename)
                break
        if found_path is None and (resolved_cache / asset.filename).is_file():
            layer = "cache"
            found_path = str(resolved_cache / asset.filename)
        if found_path is None:
            sys_hit = _find_in_system_fonts(asset.filename)
            if sys_hit is not None:
                layer = "system"
                found_path = str(sys_hit)

        entries.append(
            {
                "id": asset.id,
                "family": asset.family,
                "typst_family": asset.typst_family or asset.family,
                "filename": asset.filename,
                "license": asset.license,
                "role": asset.role,
                "presets": list(asset.presets),
                "layer": layer,
                "path": found_path,
                "sha256": asset.sha256.lower() or locks.get(asset.filename, ""),
            }
        )

    return {
        "preset": preset or "all",
        "cache_dir": str(resolved_cache),
        "project_fonts_dir": str(proj_dirs[0]) if proj_dirs else None,
        "typst_font_paths": [str(p) for p in resolve_typst_font_paths(book_root, cache_dir=resolved_cache)],
        "fonts": entries,
    }


def _apply_font_mirror(url: str) -> str:
    """Optionally rewrite GitHub URLs through INKPRESS_FONT_MIRROR when configured."""
    mirror = os.environ.get("INKPRESS_FONT_MIRROR", "").strip().rstrip("/")
    if not mirror:
        return url
    if url.startswith(("https://github.com/", "https://raw.githubusercontent.com/")):
        return f"{mirror}/{url}"
    return url


def _default_fetch(url: str, timeout: int = 30) -> bytes:
    headers = {"User-Agent": "Inkpress/0.5.0 (+https://github.com/huanghao-rex/inkpress)"}
    mirrored = _apply_font_mirror(url)
    candidates = [mirrored, url] if mirrored != url else [url]
    last_exc: Exception | None = None
    for candidate in candidates:
        try:
            req = urllib.request.Request(candidate, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:
            last_exc = exc
            continue
    assert last_exc is not None
    raise last_exc


def _extract_font_payload(
    raw: bytes,
    target_filename: str,
    *,
    archive_member: str = "",
) -> bytes:
    """If downloaded payload is a ZIP archive, extract the matching font member."""
    if raw[:4] != b"PK\x03\x04":
        return raw
    member_norm = archive_member.strip().lstrip("/").lower()
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/") and not Path(n).name.startswith(".")]
        if member_norm:
            for name in names:
                low = name.lstrip("/").lower()
                if low == member_norm or low.endswith("/" + member_norm):
                    return zf.read(name)
        for name in names:
            if Path(name).name.lower() == target_filename.lower():
                return zf.read(name)
        for name in names:
            if name.lower().endswith((".ttf", ".otf", ".ttc")):
                return zf.read(name)
    raise ValueError(f"ZIP 压缩包中未找到目标字体文件：{archive_member or target_filename}")


def sync_fonts(
    cache_dir: Path | None = None,
    *,
    manifest: tuple[FontAsset, ...] = FONT_MANIFEST,
    preset: str | None = None,
    fetcher: Callable[[str, int], bytes] | None = None,
    timeout: int = 30,
) -> list[dict[str, Any]]:
    """Explicitly download OFL fonts into cache_dir with SHA-256 verification and atomic swap."""
    active_manifest = filter_manifest_by_preset(manifest, preset)
    target_dir = cache_dir.resolve() if cache_dir is not None else default_font_cache_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    fetch_fn = fetcher or _default_fetch
    locks = _load_lockfile(target_dir)
    locks_changed = False
    url_cache: dict[str, bytes] = {}

    results: list[dict[str, Any]] = []
    for asset in active_manifest:
        dest = target_dir / asset.filename
        expected_sha = (asset.sha256 or locks.get(asset.filename, "")).strip().lower()

        if dest.is_file():
            existing_sha = _sha256_file(dest).lower()
            if (expected_sha and existing_sha == expected_sha) or (
                not expected_sha and _is_valid_sfnt_bytes(dest.read_bytes()[:16])
            ):
                if not expected_sha:
                    locks[asset.filename] = existing_sha
                    locks_changed = True
                results.append(
                    {
                        "id": asset.id,
                        "filename": asset.filename,
                        "status": "cached",
                        "path": str(dest),
                        "sha256": existing_sha,
                    }
                )
                continue

        tmp_path = target_dir / f".{asset.filename}.tmp"
        try:
            if asset.url not in url_cache:
                url_cache[asset.url] = fetch_fn(asset.url, timeout)
            payload = _extract_font_payload(
                url_cache[asset.url],
                asset.filename,
                archive_member=asset.archive_member,
            )
            actual_sha = _sha256_bytes(payload).lower()
            if expected_sha:
                if actual_sha != expected_sha:
                    raise ValueError(
                        f"字体 {asset.filename} SHA-256 校验失败：期望 {expected_sha}，实际 {actual_sha}，已中止写入"
                    )
            else:
                if not _is_valid_sfnt_bytes(payload):
                    raise ValueError(
                        f"字体 {asset.filename} 文件头校验失败（非有效 OTF/TTF/TTC 字体二进制），已中止写入"
                    )
            tmp_path.write_bytes(payload)
            tmp_path.replace(dest)
            locks[asset.filename] = actual_sha
            locks_changed = True
            results.append(
                {
                    "id": asset.id,
                    "filename": asset.filename,
                    "status": "downloaded",
                    "path": str(dest),
                    "sha256": actual_sha,
                }
            )
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    if locks_changed:
        _save_lockfile(target_dir, locks)

    return results
