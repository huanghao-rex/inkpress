"""Print-ready full cover wrap (Back + Spine + Front + Bleed/Trim/Fold Marks) via Typst."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from inkpress.assembler import AssembledBook
from inkpress.exporters.cover import (
    build_front_cover_panel_typst,
    get_style_palette,
    typst_escape,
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


def calculate_spine_mm(
    page_count: int,
    paper_gsm: int = 80,
    *,
    caliper_mm: float | None = None,
    cover_board_mm: float = 0.5,
) -> float:
    """Calculate book spine thickness in millimeters.

    Formula: max(3.0, round((page_count / 2) * caliper + cover_board_mm, 2))
    """
    if page_count <= 0:
        raise ValueError(f"内文总页数必须为正整数，当前值：{page_count}")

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

    return max(3.0, round((page_count / 2.0) * caliper + cover_board_mm, 2))


def _build_trim_and_fold_marks_typst(
    *,
    bleed_mm: float,
    trim_w: float,
    trim_h: float,
    spine_mm: float,
) -> str:
    """Render trim and fold marks strictly inside the bleed margin without entering the trim area."""
    if bleed_mm < 1.0:
        return ""

    # Keep a small safety gap before the actual trim line so marks never touch finished artwork
    mark_len = min(round(bleed_mm * 0.65, 2), 2.2)
    left_x = bleed_mm
    spine_left_x = bleed_mm + trim_w
    spine_right_x = bleed_mm + trim_w + spine_mm
    right_x = bleed_mm + trim_w + spine_mm + trim_w
    top_y = bleed_mm
    bottom_y = bleed_mm + trim_h
    total_w = right_x + bleed_mm
    total_h = bottom_y + bleed_mm

    trim_stroke = '0.3pt + rgb("#444444")'
    fold_stroke = '(paint: rgb("#888888"), thickness: 0.3pt, dash: "dashed")'

    lines = [
        # Top-left corner trim marks
        f'place(top + left)[#line(start: ({left_x:.2f}mm, 0mm), end: ({left_x:.2f}mm, {mark_len:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: (0mm, {top_y:.2f}mm), end: ({mark_len:.2f}mm, {top_y:.2f}mm), stroke: {trim_stroke})]',
        # Top-right corner trim marks
        f'place(top + left)[#line(start: ({right_x:.2f}mm, 0mm), end: ({right_x:.2f}mm, {mark_len:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: ({total_w - mark_len:.2f}mm, {top_y:.2f}mm), end: ({total_w:.2f}mm, {top_y:.2f}mm), stroke: {trim_stroke})]',
        # Bottom-left corner trim marks
        f'place(top + left)[#line(start: ({left_x:.2f}mm, {total_h - mark_len:.2f}mm), end: ({left_x:.2f}mm, {total_h:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: (0mm, {bottom_y:.2f}mm), end: ({mark_len:.2f}mm, {bottom_y:.2f}mm), stroke: {trim_stroke})]',
        # Bottom-right corner trim marks
        f'place(top + left)[#line(start: ({right_x:.2f}mm, {total_h - mark_len:.2f}mm), end: ({right_x:.2f}mm, {total_h:.2f}mm), stroke: {trim_stroke})]',
        f'place(top + left)[#line(start: ({total_w - mark_len:.2f}mm, {bottom_y:.2f}mm), end: ({total_w:.2f}mm, {bottom_y:.2f}mm), stroke: {trim_stroke})]',
        # Spine fold marks (top & bottom bleed only)
        f'place(top + left)[#line(start: ({spine_left_x:.2f}mm, 0mm), end: ({spine_left_x:.2f}mm, {mark_len:.2f}mm), stroke: {fold_stroke})]',
        f'place(top + left)[#line(start: ({spine_right_x:.2f}mm, 0mm), end: ({spine_right_x:.2f}mm, {mark_len:.2f}mm), stroke: {fold_stroke})]',
        f'place(top + left)[#line(start: ({spine_left_x:.2f}mm, {total_h - mark_len:.2f}mm), end: ({spine_left_x:.2f}mm, {total_h:.2f}mm), stroke: {fold_stroke})]',
        f'place(top + left)[#line(start: ({spine_right_x:.2f}mm, {total_h - mark_len:.2f}mm), end: ({spine_right_x:.2f}mm, {total_h:.2f}mm), stroke: {fold_stroke})]',
    ]
    return "\n".join(f"#{ln}" for ln in lines)


def export_cover_wrap(
    book: AssembledBook,
    *,
    paper_gsm: int = 80,
    bleed_mm: float = 3.0,
    pages: int | None = None,
    back_blurb: str = "",
    caliper_mm: float | None = None,
    cover_board_mm: float = 0.5,
) -> dict[str, Any]:
    """Export a print-ready full cover wrap PDF (`build/<slug>-<paper>-wrap.pdf`)."""
    typst_bin = shutil.which("typst")
    if not typst_bin:
        raise RuntimeError("未找到 typst，请先安装（macOS: brew install typst）")

    cfg = book.config
    if pages is not None:
        page_count = int(pages)
    else:
        pdf_path = cfg.build_dir / f"{cfg.slug}-{cfg.paper}.pdf"
        if not pdf_path.is_file():
            raise FileNotFoundError(
                f"未找到内文 PDF（{pdf_path}），请先运行 `inkpress build --targets pdf` 或通过 `--pages` 指定内文总页数"
            )
        page_count = len(PdfReader(str(pdf_path)).pages)

    spine_mm = calculate_spine_mm(
        page_count,
        paper_gsm,
        caliper_mm=caliper_mm,
        cover_board_mm=cover_board_mm,
    )
    spine_text_enabled = spine_mm >= 6.0

    trim_w, trim_h = PAPER_TRIM_MM.get(cfg.paper, PAPER_TRIM_MM["a5"])
    bleed = max(0.0, float(bleed_mm))
    total_width_mm = round(2.0 * bleed + trim_w + spine_mm + trim_w, 2)
    total_height_mm = round(2.0 * bleed + trim_h, 2)

    work_dir = cfg.build_dir / "_cover_wrap"
    work_dir.mkdir(parents=True, exist_ok=True)
    cfg.build_dir.mkdir(parents=True, exist_ok=True)

    # Check if user supplied a custom front cover
    custom_front_rel = ""
    if cfg.cover:
        candidate = (cfg.root / cfg.cover).resolve()
        if candidate.is_file():
            dest_front = work_dir / f"front_cover{candidate.suffix.lower() or '.png'}"
            shutil.copy2(candidate, dest_front)
            custom_front_rel = dest_front.name

    pal = get_style_palette(cfg.cover_style)
    blurb_text = (
        back_blurb.strip()
        or cfg.description.strip()
        or cfg.subtitle.strip()
        or f"《{cfg.title}》由 {cfg.author} 著，使用 Inkpress（墨印）单源出版构建。"
    )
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

    # Spine vertical text block (disabled automatically when spine_mm < 6.0)
    if spine_text_enabled:
        spine_font_pt = round(min(spine_mm * 0.52, 9.2), 1)
        spine_content_typst = f"""
  #align(center + horizon)[
    #rotate(90deg, reflow: true)[
      #box(width: {trim_h - 32:.2f}mm)[
        #grid(
          columns: (1fr, auto),
          align: (left + horizon, right + horizon),
          text(font: serif-fonts, weight: "bold", size: {spine_font_pt}pt, fill: rgb("{pal['ink']}"), tracking: 0.06em)[{title_esc}],
          text(font: sans-fonts, size: {max(6.2, round(spine_font_pt * 0.82, 1))}pt, fill: rgb("{pal['muted']}"))[{author_esc}],
        )
      ]
    ]
  ]
"""
    else:
        spine_content_typst = ""

    # Front cover zone (right panel)
    front_x = bleed + trim_w + spine_mm
    if custom_front_rel:
        front_panel_typst = f"""
#place(top + left, dx: {front_x:.2f}mm, dy: 0mm)[
  #image("{typst_escape(custom_front_rel)}", width: {trim_w + bleed:.2f}mm, height: {total_height_mm:.2f}mm, fit: "cover")
]
"""
    else:
        vector_front = build_front_cover_panel_typst(cfg, width_mm=trim_w, height_mm=trim_h)
        front_panel_typst = f"""
#place(top + left, dx: {front_x:.2f}mm, dy: {bleed:.2f}mm)[
  #{vector_front.strip()}
]
"""

    marks_typst = _build_trim_and_fold_marks_typst(
        bleed_mm=bleed,
        trim_w=trim_w,
        trim_h=trim_h,
        spine_mm=spine_mm,
    )

    wrap_typ_path = work_dir / "wrap.typ"
    wrap_typ_path.write_text(
        f"""// Auto-generated by Inkpress (墨印) v0.4 Print Cover Wrap Engine
#let serif-fonts = (
  (name: "Georgia", covers: "latin-in-cjk"),
  "Noto Serif CJK SC",
  "Songti SC",
)
#let kai-fonts = (
  (name: "Georgia", covers: "latin-in-cjk"),
  "LXGW WenKai",
  "Kaiti SC",
  "Noto Serif CJK SC",
)
#let sans-fonts = (
  (name: "Helvetica Neue", covers: "latin-in-cjk"),
  "PingFang SC",
  "Noto Sans CJK SC",
  "Noto Serif CJK SC",
)

#set page(
  width: {total_width_mm:.2f}mm,
  height: {total_height_mm:.2f}mm,
  margin: 0pt,
  fill: rgb("{pal['bg']}"),
  header: none,
  footer: none,
)
#set text(lang: "zh", region: "cn", cjk-latin-spacing: auto)

// === 1. Left Zone: Back Cover ===
#place(top + left, dx: {bleed:.2f}mm, dy: {bleed:.2f}mm)[
  #box(width: {trim_w:.2f}mm, height: {trim_h:.2f}mm, clip: true)[
    #pad(left: 16mm, right: 16mm, top: 24mm, bottom: 16mm)[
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
                {cfg.paper.upper()} · {page_count}P · SPINE {spine_mm:.2f}mm
              ]
            ]
          ]
        ],
      )
    ]
  ]
]

// === 2. Center Zone: Spine ===
#place(top + left, dx: {bleed + trim_w:.2f}mm, dy: {bleed:.2f}mm)[
  #box(
    width: {spine_mm:.2f}mm,
    height: {trim_h:.2f}mm,
    fill: rgb("{pal['surface']}"),
    clip: true,
  )[
{spine_content_typst}
  ]
]

// === 3. Right Zone: Front Cover ===
{front_panel_typst}

// === 4. Bleed-only Trim & Fold Marks ===
{marks_typst}
""",
        encoding="utf-8",
    )

    out_pdf = cfg.build_dir / f"{cfg.slug}-{cfg.paper}-wrap.pdf"
    proc = subprocess.run(
        [typst_bin, "compile", str(wrap_typ_path), str(out_pdf)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Typst 编译印刷通封 PDF 失败：{proc.stderr.strip()}")

    result: dict[str, Any] = {
        "path": out_pdf,
        "pages": page_count,
        "spine_mm": spine_mm,
        "total_width_mm": total_width_mm,
        "total_height_mm": total_height_mm,
        "spine_text_enabled": spine_text_enabled,
    }

    # Record sidecar metadata for `inkpress status` fingerprint tracking
    meta_sidecar = {
        "manuscript_sha256": book.manuscript_sha256,
        "pages": page_count,
        "paper_gsm": paper_gsm,
        "bleed_mm": bleed,
        "spine_mm": spine_mm,
        "total_width_mm": total_width_mm,
        "total_height_mm": total_height_mm,
        "spine_text_enabled": spine_text_enabled,
        "cover_style": cfg.cover_style,
    }
    (work_dir / "wrap-meta.json").write_text(
        json.dumps(meta_sidecar, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return result
