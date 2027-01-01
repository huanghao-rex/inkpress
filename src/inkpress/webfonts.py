"""Optional Web & EPUB font subsetting and SIL OFL 1.1 license bundling (`inkpress[webfonts]`).

Core Inkpress stays zero-heavy-dependency: when `fonttools` / `brotli` are not installed,
all functions degrade gracefully without breaking PDF/EPUB/Web builds.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

from inkpress.font_presets import resolve_font_preset
from inkpress.fonts import FONT_MANIFEST, FontAsset, default_font_cache_dir

if TYPE_CHECKING:
    from inkpress.assembler import AssembledBook

LICENSES_DIR = Path(__file__).resolve().parent / "licenses"

# Common CJK punctuation & full-width symbols always preserved in subsets
COMMON_CJK_PUNCTUATION = (
    "，。、；：？！“”‘’（）《》【】〈〉「」『』—…·～　"
    "￥％＃＆＊＋－＝／＼｜＜＞〔〕〖〗"
)

# Assets whose upstream OFL license explicitly grants a Web subsetting RFN exemption
LXGW_RFN_WEB_EXEMPT_IDS: frozenset[str] = frozenset(
    {
        "lxgw-wenkai-lite-regular",
        "lxgw-wenkai-lite-medium",
        "lxgw-wenkai-mono-lite-regular",
    }
)

APPLE_BOOKS_DISPLAY_OPTIONS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<display_options>
  <platform name="*">
    <option name="specified-fonts">true</option>
  </platform>
</display_options>
"""


def is_webfonts_available() -> bool:
    """Return True if optional `fonttools` and `brotli` packages are importable."""
    try:
        import brotli  # noqa: F401
        from fontTools import subset  # noqa: F401

        return True
    except ImportError:
        return False


def collect_book_unicodes(texts: Iterable[str]) -> set[int]:
    """Collect unique Unicode code points from book texts + printable ASCII + common CJK punctuation."""
    codepoints: set[int] = set(range(0x20, 0x7F))
    for ch in COMMON_CJK_PUNCTUATION:
        codepoints.add(ord(ch))
    for text in texts:
        if not text:
            continue
        for ch in text:
            cp = ord(ch)
            if cp >= 0x20:
                codepoints.add(cp)
    return codepoints


def should_strip_rfn(asset: FontAsset, *, for_web: bool = True) -> str | None:
    """Return a clean derivative family name if SIL OFL 1.1 Clause 3 requires stripping RFN."""
    if not asset.reserved_font_names:
        return None
    if for_web and asset.id in LXGW_RFN_WEB_EXEMPT_IDS:
        return None
    return f"Inkpress Subset {asset.id}"


def _resolve_cached_asset_path(
    asset: FontAsset,
    *,
    book_root: Path | None = None,
    cache_dir: Path | None = None,
) -> Path | None:
    candidates: list[Path] = []
    if book_root is not None:
        root_res = book_root.resolve()
        candidates.extend(
            [
                root_res / "fonts" / asset.filename,
                root_res / "assets" / "fonts" / asset.filename,
            ]
        )
    resolved_cache = cache_dir.resolve() if cache_dir is not None else default_font_cache_dir()
    candidates.append(resolved_cache / asset.filename)
    for path in candidates:
        if path.is_file():
            return path
    return None


def _strip_rfn_in_name_table(font: Any, replacement_family: str) -> None:
    """Replace family/full/PostScript names in the OpenType `name` table to remove RFNs."""
    name_table = font.get("name")
    if name_table is None:
        return
    ps_name = "".join(ch for ch in replacement_family if ch.isalnum()) or "InkpressSubset"
    for rec in list(name_table.names):
        if rec.nameID in (1, 3, 4, 16):
            name_table.setName(replacement_family, rec.nameID, rec.platformID, rec.platEncID, rec.langID)
        elif rec.nameID == 6:
            name_table.setName(ps_name, rec.nameID, rec.platformID, rec.platEncID, rec.langID)


def subset_font_file(
    src_path: Path,
    dest_path: Path,
    unicodes: set[int],
    *,
    flavor: str | None = None,
    strip_rfn_to: str | None = None,
) -> Path:
    """Subset a font binary with `fontTools.subset` and optionally convert to WOFF2 / strip RFN."""
    if not is_webfonts_available():
        raise RuntimeError(
            "未安装可选依赖 inkpress[webfonts]（fonttools + brotli），无法执行字体子集化。"
            "请运行：uv pip install -e '.[webfonts]'"
        )
    from fontTools import subset

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    options = subset.Options()
    options.layout_features = ["kern", "liga", "clig", "ccmp", "locl", "mark", "mkmk", "tnum"]
    options.desubroutinize = True
    if flavor:
        options.flavor = flavor

    font = subset.load_font(str(src_path), options)
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(unicodes=unicodes)
    subsetter.subset(font)

    if strip_rfn_to:
        _strip_rfn_in_name_table(font, strip_rfn_to)

    subset.save_font(font, str(dest_path), options)
    return dest_path


def copy_preset_licenses(
    preset_name: str,
    dest_dir: Path,
    *,
    asset_ids: Iterable[str] | None = None,
    licenses_dir: Path = LICENSES_DIR,
    manifest: tuple[FontAsset, ...] = FONT_MANIFEST,
) -> list[Path]:
    """Copy SIL OFL 1.1 license texts for the given preset (or explicit asset IDs) to `dest_dir`."""
    preset = resolve_font_preset("editorial-a5", preset_name)
    wanted_ids = set(asset_ids) if asset_ids is not None else None
    dest_dir.mkdir(parents=True, exist_ok=True)

    copied: list[Path] = []
    seen_files: set[str] = set()
    for asset in manifest:
        if wanted_ids is not None:
            if asset.id not in wanted_ids:
                continue
        elif preset not in asset.presets:
            continue
        if not asset.license_file:
            continue
        lic_name = Path(asset.license_file).name
        if lic_name in seen_files:
            continue
        src = licenses_dir / lic_name
        if src.is_file():
            dst = dest_dir / lic_name
            shutil.copy2(src, dst)
            copied.append(dst)
            seen_files.add(lic_name)
    return copied


def _select_bundle_assets(
    preset_name: str,
    *,
    mode: str,
    manifest: tuple[FontAsset, ...] = FONT_MANIFEST,
) -> tuple[FontAsset, ...]:
    preset = resolve_font_preset("editorial-a5", preset_name)
    candidates = [a for a in manifest if preset in a.presets]
    if mode == "accent":
        accent_roles = {
            "serif-title",
            "sans-heading",
            "kai-quote",
            "latin-mono",
            "latin-display-semibold",
            "latin-display-bold",
            "display-cover-only",
        }
        return tuple(a for a in candidates if a.role in accent_roles)
    return tuple(candidates)


def _css_font_weight(role: str) -> str:
    if "bold" in role or role in ("serif-title", "sans-heading"):
        return "700"
    if "semibold" in role:
        return "600"
    if "medium" in role or role == "sans-ui":
        return "500"
    return "400"


def _css_font_style(role: str) -> str:
    if "italic" in role:
        return "italic"
    if "display-cover-only" in role:
        return "oblique"
    return "normal"


def build_web_font_bundle(
    book: AssembledBook,
    out_fonts_dir: Path,
    *,
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Build per-book WOFF2 subsets, copy OFL.txt licenses, and emit `@font-face` CSS."""
    if not is_webfonts_available():
        return {
            "enabled": False,
            "reason": "webfonts_extra_not_installed",
            "css": "",
            "files": [],
            "licenses": [],
        }

    cfg = book.config
    preset = cfg.effective_font_preset
    assets = _select_bundle_assets(preset, mode="full")
    unicodes = collect_book_unicodes(
        [cfg.title, cfg.subtitle, cfg.author, cfg.publisher, book.manuscript_md]
    )

    out_fonts_dir.mkdir(parents=True, exist_ok=True)
    css_rules: list[str] = []
    files: list[Path] = []
    included_ids: list[str] = []

    for asset in assets:
        if asset.role == "display-cover-only":
            continue
        src = _resolve_cached_asset_path(asset, book_root=cfg.root, cache_dir=cache_dir)
        if src is None:
            continue
        stem = Path(asset.filename).stem
        out_woff2 = out_fonts_dir / f"{stem}.woff2"
        strip_to = should_strip_rfn(asset, for_web=True)
        subset_font_file(src, out_woff2, unicodes, flavor="woff2", strip_rfn_to=strip_to)
        files.append(out_woff2)
        included_ids.append(asset.id)
        fam = strip_to or asset.family
        weight = _css_font_weight(asset.role)
        style = _css_font_style(asset.role)
        css_rules.append(
            f'@font-face {{\n'
            f'  font-family: "{fam}";\n'
            f'  src: url("assets/fonts/{out_woff2.name}") format("woff2");\n'
            f'  font-weight: {weight};\n'
            f'  font-style: {style};\n'
            f'  font-display: swap;\n'
            f'}}'
        )

    licenses = copy_preset_licenses(
        preset,
        out_fonts_dir / "licenses",
        asset_ids=included_ids,
    )
    return {
        "enabled": bool(files),
        "reason": "ok" if files else "no_cached_fonts",
        "css": "\n".join(css_rules),
        "files": files,
        "licenses": licenses,
    }


def build_epub_font_bundle(
    book: AssembledBook,
    work_dir: Path,
    *,
    mode: str = "accent",
    cache_dir: Path | None = None,
) -> dict[str, Any]:
    """Build subsetted TTF/OTF fonts, OFL.txt files, CSS, and Apple Books display options for EPUB 3."""
    if mode not in ("accent", "full"):
        return {"enabled": False, "reason": "disabled", "fonts": [], "licenses": [], "css": "", "extra_zip_files": {}}
    if not is_webfonts_available():
        return {
            "enabled": False,
            "reason": "webfonts_extra_not_installed",
            "fonts": [],
            "licenses": [],
            "css": "",
            "extra_zip_files": {},
        }

    cfg = book.config
    preset = cfg.effective_font_preset
    assets = _select_bundle_assets(preset, mode=mode)
    unicodes = collect_book_unicodes(
        [cfg.title, cfg.subtitle, cfg.author, cfg.publisher, book.manuscript_md]
    )

    fonts_dir = work_dir / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    subset_files: list[Path] = []
    included_ids: list[str] = []
    css_rules: list[str] = []

    for asset in assets:
        if asset.role == "display-cover-only":
            continue
        src = _resolve_cached_asset_path(asset, book_root=cfg.root, cache_dir=cache_dir)
        if src is None:
            continue
        out_font = fonts_dir / asset.filename
        strip_to = should_strip_rfn(asset, for_web=False)
        subset_font_file(src, out_font, unicodes, flavor=None, strip_rfn_to=strip_to)
        subset_files.append(out_font)
        included_ids.append(asset.id)
        fam = strip_to or asset.family
        weight = _css_font_weight(asset.role)
        style = _css_font_style(asset.role)
        fmt = "opentype" if out_font.suffix.lower() == ".otf" else "truetype"
        css_rules.append(
            f'@font-face {{\n'
            f'  font-family: "{fam}";\n'
            f'  src: url("../fonts/{out_font.name}") format("{fmt}");\n'
            f'  font-weight: {weight};\n'
            f'  font-style: {style};\n'
            f'}}'
        )

    licenses = copy_preset_licenses(
        preset,
        work_dir / "licenses",
        asset_ids=included_ids,
    )
    extra_zip_files: dict[str, bytes] = {
        "META-INF/com.apple.ibooks.display-options.xml": APPLE_BOOKS_DISPLAY_OPTIONS_XML.encode("utf-8"),
    }
    for lic in licenses:
        extra_zip_files[f"EPUB/licenses/{lic.name}"] = lic.read_bytes()

    return {
        "enabled": bool(subset_files),
        "reason": "ok" if subset_files else "no_cached_fonts",
        "fonts": subset_files,
        "licenses": licenses,
        "css": "\n".join(css_rules),
        "extra_zip_files": extra_zip_files,
    }


def inject_epub_bundle_files(epub_path: Path, extra_zip_files: dict[str, bytes]) -> None:
    """Append license texts and Apple Books display options cleanly into an EPUB 3 archive."""
    if not extra_zip_files or not epub_path.is_file():
        return
    with zipfile.ZipFile(epub_path, "r") as zf:
        existing = set(zf.namelist())
    to_add = {k: v for k, v in extra_zip_files.items() if k not in existing}
    if not to_add:
        return
    with zipfile.ZipFile(epub_path, "a", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc_name, payload in to_add.items():
            zf.writestr(arc_name, payload)
