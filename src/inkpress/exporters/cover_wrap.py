"""Print-ready full cover wrap (Back + Spine + Front + Bleed/Wrap/Trim/Fold Marks) via Typst."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter, ImageOps
from pypdf import PdfReader

from inkpress.assembler import AssembledBook
from inkpress.exporters.cover import (
    analyze_artwork_luminance,
    build_front_cover_panel_typst,
    compute_cover_sha256,
    get_style_palette,
    typst_escape,
)
from inkpress.font_presets import render_typst_fonts_module
from inkpress.fonts import typst_font_args
from inkpress.kdp import (
    INCH_TO_MM,
    KdpCoverGeometry,
    calculate_kdp_cover_geometry,
    render_kdp_proof_overlay,
)

PAPER_TRIM_MM: dict[str, tuple[float, float]] = {
    "a5": (148.0, 210.0),
    "6x9": (152.4, 228.6),
    "b6": (128.0, 182.0),
}

PAPER_CALIPER_MM: dict[int, float] = {
    70: 0.09,
    80: 0.10,
    100: 0.125,
    120: 0.15,
}

# Independent industry-standard Case Laminate vs Paperback print geometry
BINDING_SPECS: dict[str, dict[str, float]] = {
    "paperback": {
        "default_bleed_mm": 3.0,
        "board_w_extra_mm": 0.0,
        "board_h_extra_mm": 0.0,
        "cover_board_mm": 0.5,
        "hinge_mm": 5.0,
    },
    "hardcover": {
        "default_bleed_mm": 15.0,  # outer case-laminate turn-in wrap
        "board_w_extra_mm": 4.0,
        "board_h_extra_mm": 6.0,
        "cover_board_mm": 4.8,
        "hinge_mm": 10.0,
    },
}

HARDCOVER_MIN_PAGES = 72
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text))


def resolve_spine_orientation(title: str, orientation: str = "auto") -> str:
    """Resolve effective spine orientation ('zh-upright' | 'western-90')."""
    if orientation == "zh-upright":
        return "zh-upright"
    if orientation == "western-90":
        return "western-90"
    return "zh-upright" if _has_cjk(title) else "western-90"


def calculate_spine_mm(
    page_count: int,
    paper_gsm: int = 80,
    *,
    caliper_mm: float | None = None,
    cover_board_mm: float | None = None,
    binding: str = "paperback",
) -> float:
    """Calculate book spine thickness in millimeters.

    Formula: max(3.0, round((page_count / 2) * caliper + cover_board_mm, 2))
    When `binding="hardcover"`, enforces `page_count >= 72` and defaults `cover_board_mm=4.8`.
    """
    if page_count <= 0:
        raise ValueError(f"内文总页数必须为正整数，当前值：{page_count}")

    if binding not in BINDING_SPECS:
        raise ValueError(f"不支持的装帧类型：{binding!r}，可选值：paperback, hardcover")

    if binding == "hardcover" and page_count < HARDCOVER_MIN_PAGES:
        raise ValueError(
            f"精装（hardcover）模式要求内文总页数 ≥ {HARDCOVER_MIN_PAGES} 页，当前仅 {page_count} 页，"
            "薄书无法在实体印厂正常包壳成脊，请改用 paperback 或扩充内文页数。"
        )

    if caliper_mm is not None:
        if caliper_mm <= 0:
            raise ValueError(f"单张纸厚 caliper_mm 必须为正数，当前值：{caliper_mm}")
        caliper = float(caliper_mm)
    else:
        if paper_gsm not in PAPER_CALIPER_MM:
            supported = ", ".join(str(g) for g in sorted(PAPER_CALIPER_MM))
            raise ValueError(
                f"不支持的纸张克重：{paper_gsm}g（内置支持：{supported}g，或通过 caliper_mm 自定义单张厚度）"
            )
        caliper = PAPER_CALIPER_MM[paper_gsm]

    board = (
        float(cover_board_mm)
        if cover_board_mm is not None
        else BINDING_SPECS[binding]["cover_board_mm"]
    )
    return max(3.0, round((page_count / 2.0) * caliper + board, 2))


def _build_spine_typst(
    *,
    title: str,
    author: str,
    spine_mm: float,
    panel_h: float,
    pal: dict[str, str],
    orientation: str,
    allow_spine_text: bool | None = None,
) -> str:
    """Build Typst spine text block: GB/T 11668 upright vertical CJK or 90-deg Western rotation."""
    enabled = (spine_mm >= 6.0) if allow_spine_text is None else bool(allow_spine_text)
    if not enabled:
        return ""

    effective = resolve_spine_orientation(title, orientation)
    title_font_pt = round(min(max(spine_mm * 0.95, 7.2), 11.5), 1)
    author_font_pt = round(min(max(title_font_pt * 0.78, 5.8), title_font_pt - 1.0), 1)

    if effective == "zh-upright":
        # Upright character-by-character vertical stack (GB/T 11668 — Chinese characters never lie sideways)
        title_chars = [ch for ch in title.strip() if not ch.isspace()]
        author_chars = [ch for ch in author.strip() if not ch.isspace()]
        title_items = ", ".join(f'[{typst_escape(ch)}]' for ch in title_chars)
        author_items = ", ".join(f'[{typst_escape(ch)}]' for ch in author_chars)
        return f"""
  #pad(top: 14mm, bottom: 14mm)[
    #align(center)[
      #text(font: serif-fonts, weight: "bold", size: {title_font_pt}pt, fill: rgb("{pal['ink']}"))[
        #stack(dir: ttb, spacing: 1.6pt, {title_items})
      ]
      #v(1fr)
      #text(font: sans-fonts, size: {author_font_pt}pt, fill: rgb("{pal['muted']}"))[
        #stack(dir: ttb, spacing: 1.2pt, {author_items})
      ]
    ]
  ]
"""

    title_esc = typst_escape(title)
    author_esc = typst_escape(author)
    return f"""
  #align(center + horizon)[
    #rotate(90deg, reflow: true)[
      #box(width: {panel_h - 32:.2f}mm)[
        #grid(
          columns: (1fr, auto),
          align: (left + horizon, right + horizon),
          text(font: serif-fonts, weight: "bold", size: {title_font_pt}pt, fill: rgb("{pal['ink']}"), tracking: 0.06em)[{title_esc}],
          text(font: sans-fonts, size: {author_font_pt}pt, fill: rgb("{pal['muted']}"))[{author_esc}],
        )
      ]
    ]
  ]
"""


def _build_trim_and_fold_marks_typst(
    *,
    bleed_mm: float,
    panel_w: float,
    panel_h: float,
    spine_mm: float,
    hinge_mm: float = 0.0,
) -> str:
    """Render trim and fold marks strictly inside the outer bleed/wrap margin."""
    if bleed_mm < 1.0:
        return ""

    mark_len = min(round(bleed_mm * 0.60, 2), 4.5)
    left_x = bleed_mm
    spine_left_x = bleed_mm + panel_w
    spine_right_x = bleed_mm + panel_w + spine_mm
    right_x = bleed_mm + panel_w + spine_mm + panel_w
    top_y = bleed_mm
    bottom_y = bleed_mm + panel_h
    total_w = right_x + bleed_mm
    total_h = bottom_y + bleed_mm

    trim_stroke = '0.3pt + rgb("#444444")'
    fold_stroke = '(paint: rgb("#888888"), thickness: 0.3pt, dash: "dashed")'

    lines = [
        f'place(top + left)[#line(start: ({left_x:.2f}mm, 0mm), end: ({left_x:.2f}mm, {mark_len:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: (0mm, {top_y:.2f}mm), end: ({mark_len:.2f}mm, {top_y:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: ({right_x:.2f}mm, 0mm), end: ({right_x:.2f}mm, {mark_len:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: ({total_w - mark_len:.2f}mm, {top_y:.2f}mm), end: ({total_w:.2f}mm, {top_y:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: ({left_x:.2f}mm, {total_h - mark_len:.2f}mm), end: ({left_x:.2f}mm, {total_h:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: (0mm, {bottom_y:.2f}mm), end: ({mark_len:.2f}mm, {bottom_y:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: ({right_x:.2f}mm, {total_h - mark_len:.2f}mm), end: ({right_x:.2f}mm, {total_h:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: ({total_w - mark_len:.2f}mm, {bottom_y:.2f}mm), end: ({total_w:.2f}mm, {bottom_y:.2f}mm), stroke: {trim_stroke})]',
        # Spine fold marks
        f'place(top + left)[#line(start: ({spine_left_x:.2f}mm, 0mm), end: ({spine_left_x:.2f}mm, {mark_len:.2f}mm), stroke: {fold_stroke})]',
        f'place(top + left)[#line(start: ({spine_right_x:.2f}mm, 0mm), end: ({spine_right_x:.2f}mm, {mark_len:.2f}mm), stroke: {fold_stroke})]',
        f'place(top + left)[#line(start: ({spine_left_x:.2f}mm, {total_h - mark_len:.2f}mm), end: ({spine_left_x:.2f}mm, {total_h:.2f}mm), stroke: {fold_stroke})]',
        f'place(top + left)[#line(start: ({spine_right_x:.2f}mm, {total_h - mark_len:.2f}mm), end: ({spine_right_x:.2f}mm, {total_h:.2f}mm), stroke: {fold_stroke})]',
    ]
    if hinge_mm >= 8.0:
        # Extra hardcover hinge crease guide ticks inside outer wrap only
        hl = spine_left_x - hinge_mm
        hr = spine_right_x + hinge_mm
        hinge_stroke = '(paint: rgb("#AAAAAA"), thickness: 0.25pt, dash: "dotted")'
        lines.extend([
            f'place(top + left)[#line(start: ({hl:.2f}mm, 0mm), end: ({hl:.2f}mm, {mark_len:.2f}mm), stroke: {hinge_stroke})]',
            f'place(top + left)[#line(start: ({hr:.2f}mm, 0mm), end: ({hr:.2f}mm, {mark_len:.2f}mm), stroke: {hinge_stroke})]',
            f'place(top + left)[#line(start: ({hl:.2f}mm, {total_h - mark_len:.2f}mm), end: ({hl:.2f}mm, {total_h:.2f}mm), stroke: {hinge_stroke})]',
            f'place(top + left)[#line(start: ({hr:.2f}mm, {total_h - mark_len:.2f}mm), end: ({hr:.2f}mm, {total_h:.2f}mm), stroke: {hinge_stroke})]',
        ])
    return "\n".join(f"#{ln}" for ln in lines)


def _prepare_back_mirror_artwork(src: Path, dest: Path, bg_hex: str) -> Path:
    """Horizontally mirror artwork + gentle Gaussian blur + soft paper veil for back-cover continuity."""
    h = bg_hex.lstrip("#")
    bg_rgb = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    with Image.open(src) as im:
        mirrored = ImageOps.mirror(im.convert("RGB"))
        blurred = mirrored.filter(ImageFilter.GaussianBlur(radius=14))
        veil = Image.new("RGB", blurred.size, color=bg_rgb)
        blended = Image.blend(blurred, veil, alpha=0.72)
        blended.save(dest, format="PNG", optimize=True)
    return dest


def _check_effective_dpi(image_path: Path, target_w_mm: float, target_h_mm: float) -> float:
    with Image.open(image_path) as im:
        px_w, px_h = im.size
    dpi_x = px_w / max(0.01, target_w_mm / 25.4)
    dpi_y = px_h / max(0.01, target_h_mm / 25.4)
    return round(min(dpi_x, dpi_y), 1)


def _estimate_blurb_overflow(blurb_text: str, *, panel_w: float, panel_h: float, hinge_mm: float) -> bool:
    """Check whether back-cover blurb risks colliding with the bottom-right 20mm barcode reservation box."""
    usable_w_mm = max(60.0, panel_w - 16.0 - max(16.0, hinge_mm + 8.0))
    # 9.2pt ≈ 3.25mm per CJK char
    chars_per_line = max(12, int(usable_w_mm / 3.3))
    lines = 0
    for para in blurb_text.splitlines():
        lines += max(1, (len(para.strip()) + chars_per_line - 1) // chars_per_line)
    # Leading ~ 5.8mm per line; top header takes ~44mm; bottom barcode + gap needs ~48mm
    est_height_mm = 44.0 + lines * 5.8
    available_h_mm = panel_h - 48.0
    return est_height_mm > available_h_mm


def export_cover_wrap(
    book: AssembledBook,
    *,
    paper_gsm: int = 80,
    bleed_mm: float | None = None,
    pages: int | None = None,
    back_blurb: str = "",
    caliper_mm: float | None = None,
    cover_board_mm: float | None = None,
    binding: str | None = None,
    spine_orientation: str | None = None,
    profile: str | None = None,
    paper_type: str | None = None,
) -> dict[str, Any]:
    """Export a print-ready full cover wrap PDF (`build/<slug>-<paper>-wrap.pdf`) with post-build verification."""
    cfg = book.config
    eff_profile = (profile or cfg.profile or "default").strip().lower()
    eff_binding = (binding or cfg.binding or "paperback").strip().lower()
    if eff_binding not in BINDING_SPECS:
        raise ValueError(f"不支持的装帧类型：{eff_binding!r}")
    spec = BINDING_SPECS[eff_binding]

    eff_orientation = (spine_orientation or cfg.spine_orientation or "auto").strip().lower()
    eff_paper_type = (
        paper_type
        or str(cfg.kdp.get("paper_type", "bw_white"))
        or "bw_white"
    ).strip().lower()

    if pages is not None:
        page_count = int(pages)
    else:
        pdf_path = cfg.build_dir / f"{cfg.slug}-{cfg.paper}.pdf"
        if not pdf_path.is_file():
            raise FileNotFoundError(
                f"未找到内文 PDF（{pdf_path}），请先运行 `inkpress build --targets pdf` 或通过 `--pages` 指定内文总页数"
            )
        page_count = len(PdfReader(str(pdf_path)).pages)

    typst_bin = shutil.which("typst")
    if not typst_bin:
        raise RuntimeError("未找到 typst，请先安装（macOS: brew install typst）")

    kdp_geom: KdpCoverGeometry | None = None
    warnings: list[dict[str, str]] = []

    if eff_profile == "kdp":
        kdp_geom = calculate_kdp_cover_geometry(
            trim=cfg.paper,
            page_count=page_count,
            binding=eff_binding,
            paper_type=eff_paper_type,
        )
        spine_mm = kdp_geom.spine_mm
        spine_text_enabled = kdp_geom.spine_text_allowed
        panel_w = kdp_geom.panel_w_mm
        panel_h = kdp_geom.panel_h_mm
        hinge_mm = kdp_geom.hinge_mm
        bleed = kdp_geom.bleed_mm
        total_width_mm = kdp_geom.full_w_mm
        total_height_mm = kdp_geom.full_h_mm
        warnings.extend(dict(w) for w in kdp_geom.warnings)
    else:
        spine_mm = calculate_spine_mm(
            page_count,
            paper_gsm,
            caliper_mm=caliper_mm,
            cover_board_mm=cover_board_mm,
            binding=eff_binding,
        )
        spine_text_enabled = spine_mm >= 6.0
        trim_w, trim_h = PAPER_TRIM_MM.get(cfg.paper, PAPER_TRIM_MM["a5"])
        panel_w = round(trim_w + spec["board_w_extra_mm"], 2)
        panel_h = round(trim_h + spec["board_h_extra_mm"], 2)
        hinge_mm = spec["hinge_mm"]
        bleed = max(0.0, float(bleed_mm if bleed_mm is not None else spec["default_bleed_mm"]))
        total_width_mm = round(2.0 * bleed + panel_w + spine_mm + panel_w, 2)
        total_height_mm = round(2.0 * bleed + panel_h, 2)

    resolved_spine_dir = resolve_spine_orientation(cfg.title, eff_orientation)

    work_dir = cfg.build_dir / "_cover_wrap"
    work_dir.mkdir(parents=True, exist_ok=True)
    cfg.build_dir.mkdir(parents=True, exist_ok=True)

    pal = get_style_palette(cfg.cover_style, series=cfg.series)
    effective_dpi: float | None = None

    # Front cover source: custom `cover` > `cover_artwork` two-stage > pure vector panel
    custom_front_rel = ""
    artwork_rel = ""
    artwork_analysis: dict[str, Any] | None = None
    back_artwork_rel = ""

    if cfg.cover:
        candidate = (cfg.root / cfg.cover).resolve()
        if candidate.is_file():
            dest_front = work_dir / f"front_cover{candidate.suffix.lower() or '.png'}"
            shutil.copy2(candidate, dest_front)
            custom_front_rel = dest_front.name
            effective_dpi = _check_effective_dpi(candidate, panel_w + bleed, total_height_mm)
    elif cfg.cover_artwork:
        cand_art = (cfg.root / cfg.cover_artwork).resolve()
        if cand_art.is_file():
            dest_art = work_dir / f"front_artwork{cand_art.suffix.lower() or '.png'}"
            shutil.copy2(cand_art, dest_art)
            artwork_rel = dest_art.name
            artwork_analysis = analyze_artwork_luminance(cand_art, scrim_mode=cfg.cover_scrim)
            effective_dpi = _check_effective_dpi(cand_art, panel_w + bleed, total_height_mm)
            back_dest = work_dir / "back_artwork.png"
            _prepare_back_mirror_artwork(cand_art, back_dest, pal["bg"])
            back_artwork_rel = back_dest.name

    if effective_dpi is not None and effective_dpi < 300.0:
        msg = f"通封底图实效分辨率偏低（{effective_dpi:.1f} DPI < 300 DPI），印厂印刷可能模糊"
        warnings.append({"code": "WRAP-LOW-DPI", "message": msg})
        if cfg.checks.strict:
            raise ValueError(f"[WRAP-LOW-DPI] {msg}")

    blurb_text = (
        back_blurb.strip()
        or cfg.description.strip()
        or cfg.subtitle.strip()
        or f"《{cfg.title}》由 {cfg.author} 著，使用 Inkpress（墨印）单源出版构建。"
    )
    if _estimate_blurb_overflow(blurb_text, panel_w=panel_w, panel_h=panel_h, hinge_mm=hinge_mm):
        msg = "封底简介文字偏长，存在撞击右下角条码预留框（40×20mm）风险，建议精简至 180 字以内"
        warnings.append({"code": "WRAP-BARCODE-OVERLAP", "message": msg})
        if cfg.checks.strict:
            raise ValueError(f"[WRAP-BARCODE-OVERLAP] {msg}")

    blurb_esc = typst_escape(blurb_text)
    title_esc = typst_escape(cfg.title)
    author_esc = typst_escape(cfg.author)
    publisher_esc = typst_escape(cfg.publisher)
    version_esc = typst_escape(cfg.version)
    date_esc = typst_escape(cfg.date)
    license_esc = typst_escape(cfg.license)
    isbn_label = (
        f"ISBN {cfg.isbn}"
        if cfg.isbn
        else f"开源版 · 源稿指纹 {book.manuscript_sha256[:12]}"
    )
    isbn_label_esc = typst_escape(isbn_label)

    spine_content_typst = _build_spine_typst(
        title=cfg.title,
        author=cfg.author,
        spine_mm=spine_mm,
        panel_h=panel_h,
        pal=pal,
        orientation=eff_orientation,
        allow_spine_text=spine_text_enabled,
    )

    kdp_hinge_offset = hinge_mm if kdp_geom is not None else 0.0
    spine_x = bleed + panel_w + kdp_hinge_offset
    front_x = spine_x + spine_mm + kdp_hinge_offset
    if custom_front_rel:
        front_panel_typst = f"""
#place(top + left, dx: {front_x:.2f}mm, dy: 0mm)[
  #image("{typst_escape(custom_front_rel)}", width: {panel_w + bleed:.2f}mm, height: {total_height_mm:.2f}mm, fit: "cover")
]
"""
    else:
        vector_front = build_front_cover_panel_typst(
            cfg,
            width_mm=panel_w,
            height_mm=panel_h,
            bleed_top=bleed,
            bleed_right=bleed,
            bleed_bottom=bleed,
            hinge_left_mm=hinge_mm,
            artwork_rel=artwork_rel,
            artwork_analysis=artwork_analysis,
        )
        front_panel_typst = f"""
#place(top + left, dx: {front_x:.2f}mm, dy: 0mm)[
  #{vector_front.strip()}
]
"""

    back_bg_typst = (
        f'#place(top + left, dx: 0mm, dy: 0mm)[#image("{typst_escape(back_artwork_rel)}", width: {panel_w + bleed:.2f}mm, height: {total_height_mm:.2f}mm, fit: "cover")]'
        if back_artwork_rel
        else ""
    )

    back_pad_right = round(max(16.0, hinge_mm + 8.0), 2)
    # KDP upload cover PDFs must NOT include crop/fold marks inside the bleed area
    marks_typst = (
        ""
        if kdp_geom is not None
        else _build_trim_and_fold_marks_typst(
            bleed_mm=bleed,
            panel_w=panel_w,
            panel_h=panel_h,
            spine_mm=spine_mm,
            hinge_mm=hinge_mm,
        )
    )

    if kdp_geom is not None:
        # KDP requires a clean, solid-white 2.0" x 1.2" (50.8mm x 30.48mm) barcode clearance zone
        # inset 0.25" (6.35mm) from the bottom trim and spine/back-board right edge.
        bc_w_mm = round(kdp_geom.barcode_w_in * INCH_TO_MM, 2)
        bc_h_mm = round(kdp_geom.barcode_h_in * INCH_TO_MM, 2)
        bc_inset_mm = round(kdp_geom.barcode_inset_in * INCH_TO_MM, 2)
        bc_dx = round(panel_w - bc_inset_mm - bc_w_mm, 2)
        bc_dy = round(panel_h - bc_inset_mm - bc_h_mm, 2)
        back_panel_inner = f"""    #pad(left: 14mm, right: 14mm, top: 20mm, bottom: {bc_inset_mm + bc_h_mm + 8.0:.2f}mm)[
      #set par(first-line-indent: 0pt, justify: true, leading: 0.75em)
      #rect(width: 18mm, height: 2pt, fill: rgb("{pal['accent']}"))
      #v(6mm)
      #text(font: serif-fonts, weight: "bold", size: 12.5pt, fill: rgb("{pal['ink']}"))[{title_esc}]
      #v(4.5mm)
      #text(font: serif-fonts, size: 9.2pt, fill: rgb("{pal['muted']}"))[{blurb_esc}]
    ]
    #place(top + left, dx: 14mm, dy: {bc_dy + 4.0:.2f}mm)[
      #box(width: {max(30.0, bc_dx - 18.0):.2f}mm)[
        #set par(leading: 0.65em, first-line-indent: 0pt)
        #text(font: sans-fonts, size: 7.6pt, fill: rgb("{pal['muted']}"))[
          {author_esc} \\
          #if "{publisher_esc}" != "" [{publisher_esc} \\ ]
          #if "{cfg.isbn}" != "" [ISBN {typst_escape(cfg.isbn)}]
        ]
      ]
    ]
    #place(top + left, dx: {bc_dx:.2f}mm, dy: {bc_dy:.2f}mm)[
      // Clean KDP 2.0" x 1.2" barcode clearance zone (Amazon places barcode here)
      #rect(width: {bc_w_mm:.2f}mm, height: {bc_h_mm:.2f}mm, fill: white, stroke: none)
    ]"""
    else:
        back_panel_inner = f"""    #pad(left: 16mm, right: {back_pad_right:.2f}mm, top: 24mm, bottom: 16mm)[
      #set par(first-line-indent: 0pt, justify: true, leading: 0.8em)
      #rect(width: 18mm, height: 2pt, fill: rgb("{pal['accent']}"))
      #v(7mm)
      #text(font: serif-fonts, weight: "bold", size: 12.5pt, fill: rgb("{pal['ink']}"))[{title_esc}]
      #v(5mm)
      #text(font: serif-fonts, size: 9.2pt, fill: rgb("{pal['muted']}"))[{blurb_esc}]
      #v(1fr)
      #grid(
        columns: (1fr, 40mm),
        gutter: 6mm,
        align: (left + bottom, right + bottom),
        [
          #set par(leading: 0.65em)
          #text(font: sans-fonts, size: 7.6pt, fill: rgb("{pal['muted']}"))[
            作者：{author_esc} \\
            #if "{publisher_esc}" != "" [出品：{publisher_esc} \\ ]
            #if "{version_esc}" != "" [版本：{version_esc} #if "{date_esc}" != "" [（{date_esc}）] \\ ]
            #if "{license_esc}" != "" [许可：{license_esc}]
          ]
        ],
        [
          // Bottom-right white ISBN / Open Edition barcode reservation box
          #box(
            width: 40mm,
            height: 20mm,
            fill: white,
            stroke: 0.4pt + rgb("#CBD5E1"),
            inset: 3.5pt,
            radius: 1pt,
          )[
            #align(center + horizon)[
              #text(font: sans-fonts, size: 6.4pt, weight: "semibold", fill: rgb("#111827"))[{isbn_label_esc}]
              #v(2.5pt)
              #line(length: 84%, stroke: 0.5pt + rgb("#9CA3AF"))
              #v(2pt)
              #text(font: sans-fonts, size: 5.6pt, fill: rgb("#6B7280"))[
                {cfg.paper.upper()} · {eff_binding.upper()} · {page_count}P · {spine_mm:.2f}mm
              ]
            ]
          ]
        ],
      )
    ]"""

    fonts_block = render_typst_fonts_module(cfg.effective_font_preset)
    wrap_typ_path = work_dir / "wrap.typ"
    wrap_typ_path.write_text(
        f"""// Auto-generated by Inkpress (墨印) v0.5 Print Cover Wrap Engine
{fonts_block}

#set page(
  width: {total_width_mm:.2f}mm,
  height: {total_height_mm:.2f}mm,
  margin: 0pt,
  fill: rgb("{pal['bg']}"),
  header: none,
  footer: none,
)
#set text(lang: "zh", region: "cn", cjk-latin-spacing: auto)

// === 1. Left Zone: Back Cover (with bleed-aware mirrored artwork if configured) ===
{back_bg_typst}
#place(top + left, dx: {bleed:.2f}mm, dy: {bleed:.2f}mm)[
  #box(width: {panel_w:.2f}mm, height: {panel_h:.2f}mm, clip: true)[
{back_panel_inner}
  ]
]

// === 2. Center Zone: Spine (full height including bleed/wrap) ===
#place(top + left, dx: {spine_x:.2f}mm, dy: 0mm)[
  #box(
    width: {spine_mm:.2f}mm,
    height: {total_height_mm:.2f}mm,
    fill: rgb("{pal['surface']}"),
    clip: true,
  )[
    #pad(top: {bleed:.2f}mm, bottom: {bleed:.2f}mm)[
{spine_content_typst}
    ]
  ]
]

// === 3. Right Zone: Front Cover (bleed-aware full extension) ===
{front_panel_typst}

// === 4. Outer Bleed/Wrap-only Trim, Fold & Hinge Marks ===
{marks_typst}
""",
        encoding="utf-8",
    )

    out_pdf = cfg.build_dir / f"{cfg.slug}-{cfg.paper}-wrap.pdf"
    font_flags = typst_font_args(cfg.root, ignore_system_fonts=True)
    proc = subprocess.run(
        [typst_bin, "compile", *font_flags, str(wrap_typ_path), str(out_pdf)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Typst 编译印刷通封 PDF 失败：{proc.stderr.strip()}")

    # Post-build Hard Gate: verify exact PDF page count & mediabox mm via pypdf
    reader = PdfReader(str(out_pdf))
    if len(reader.pages) != 1:
        raise RuntimeError(f"印刷通封 PDF 必须严格为 1 页，当前为 {len(reader.pages)} 页")
    box = reader.pages[0].mediabox
    actual_w_mm = round(float(box.width) * 25.4 / 72.0, 2)
    actual_h_mm = round(float(box.height) * 25.4 / 72.0, 2)
    if abs(actual_w_mm - total_width_mm) > 0.3 or abs(actual_h_mm - total_height_mm) > 0.3:
        raise RuntimeError(
            f"通封 PDF 物理尺寸校验失败：期望 {total_width_mm:.2f}×{total_height_mm:.2f}mm，"
            f"实际 mediabox {actual_w_mm:.2f}×{actual_h_mm:.2f}mm（允许误差 ±0.3mm）"
        )

    # Render PNG preview (150 DPI for KDP proof overlay, 120 DPI for standard contact sheet)
    preview_png = work_dir / "wrap-preview.png"
    preview_ppi = "150" if kdp_geom is not None else "120"
    subprocess.run(
        [typst_bin, "compile", *font_flags, "--format", "png", "--ppi", preview_ppi, str(wrap_typ_path), str(preview_png)],
        capture_output=True,
        text=True,
    )

    kdp_proof_png: Path | None = None
    if kdp_geom is not None and preview_png.is_file():
        kdp_proof_png = render_kdp_proof_overlay(
            preview_png,
            cfg.build_dir / "_cover" / "kdp-proof.png",
            kdp_geom,
        )

    cover_sha = compute_cover_sha256(cfg)
    result: dict[str, Any] = {
        "path": out_pdf,
        "preview_png": preview_png if preview_png.is_file() else None,
        "kdp_proof_png": kdp_proof_png,
        "profile": eff_profile,
        "paper_type": eff_paper_type if kdp_geom is not None else None,
        "kdp_geometry": kdp_geom,
        "pages": page_count,
        "binding": eff_binding,
        "spine_mm": spine_mm,
        "hinge_mm": hinge_mm,
        "bleed_mm": bleed,
        "total_width_mm": total_width_mm,
        "total_height_mm": total_height_mm,
        "actual_width_mm": actual_w_mm,
        "actual_height_mm": actual_h_mm,
        "spine_text_enabled": spine_text_enabled,
        "spine_orientation": resolved_spine_dir,
        "effective_dpi": effective_dpi,
        "warnings": warnings,
        "cover_sha256": cover_sha,
    }

    meta_sidecar = {
        "manuscript_sha256": book.manuscript_sha256,
        "cover_sha256": cover_sha,
        "profile": eff_profile,
        "paper_type": eff_paper_type if kdp_geom is not None else None,
        "pages": page_count,
        "paper_gsm": paper_gsm,
        "binding": eff_binding,
        "bleed_mm": bleed,
        "hinge_mm": hinge_mm,
        "spine_mm": spine_mm,
        "total_width_mm": total_width_mm,
        "total_height_mm": total_height_mm,
        "actual_width_mm": actual_w_mm,
        "actual_height_mm": actual_h_mm,
        "spine_text_enabled": spine_text_enabled,
        "spine_orientation": resolved_spine_dir,
        "cover_style": cfg.cover_style,
        "effective_dpi": effective_dpi,
        "kdp_proof_png": str(kdp_proof_png.relative_to(cfg.root)) if kdp_proof_png else None,
        "warnings": warnings,
    }
    (work_dir / "wrap-meta.json").write_text(
        json.dumps(meta_sidecar, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return result
