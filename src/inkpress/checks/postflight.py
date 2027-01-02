"""Post-build print PDF font embedding, positive allowlist gate, EPUBCheck, and KDP QA."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

from PIL import Image
from pypdf import PdfReader
from pypdf.generic import ContentStream

from inkpress.checks import PreflightReport
from inkpress.kdp import (
    INCH_TO_MM,
    KdpCoverGeometry,
    estimate_epub_delivery_fee,
    estimate_kdp_print_royalty_us,
    get_kdp_trim_in,
    validate_kdp_spec,
)

SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")


def _strip_subset_tag(base_font: str) -> str:
    """Strip PDF 6-letter subset tag (e.g. `ABCDEF+NotoSerifCJKsc-Regular` -> `NotoSerifCJKsc-Regular`)."""
    return SUBSET_PREFIX_RE.sub("", base_font.lstrip("/"))


def _is_font_allowed(base_font: str, allowed_prefixes: tuple[str, ...]) -> bool:
    clean = _strip_subset_tag(base_font).lower()
    return any(clean.startswith(prefix.lower()) for prefix in allowed_prefixes)


def check_pdf_preflight(
    pdf_path: Path,
    report: PreflightReport,
    *,
    allowed_font_prefixes: Iterable[str] | None = None,
) -> dict[str, object]:
    if not pdf_path.is_file():
        report.add("ERROR", "PDF-MISSING", f"未找到 PDF 产物：{pdf_path}")
        return {}

    reader = PdfReader(str(pdf_path))
    page_count = len(reader.pages)
    embedded_fonts: set[str] = set()
    unembedded_fonts: set[str] = set()
    type3_fonts: set[str] = set()

    for page in reader.pages:
        resources = page.get("/Resources")
        if not resources or "/Font" not in resources:
            continue
        fonts = resources["/Font"].get_object()
        for font_ref in fonts.values():
            font_obj = font_ref.get_object()
            subtype = str(font_obj.get("/Subtype", ""))
            base_font = str(font_obj.get("/BaseFont", "Unknown")).lstrip("/")
            if subtype == "/Type3":
                type3_fonts.add(base_font or "Type3")
                unembedded_fonts.add(base_font or "Type3")
                continue
            desc = font_obj.get("/FontDescriptor")
            if desc is None and "/DescendantFonts" in font_obj:
                descendants = font_obj["/DescendantFonts"].get_object()
                if descendants:
                    desc = descendants[0].get_object().get("/FontDescriptor")
            if desc is not None:
                desc_obj = desc.get_object()
                has_file = any(k in desc_obj for k in ("/FontFile", "/FontFile2", "/FontFile3"))
                if has_file:
                    embedded_fonts.add(base_font)
                else:
                    unembedded_fonts.add(base_font)
            else:
                # Standard 14 fonts without descriptor
                unembedded_fonts.add(base_font)

    if unembedded_fonts:
        report.add(
            "ERROR",
            "PDF-FONT-UNEMBEDDED",
            f"检测到未嵌入字体：{', '.join(sorted(unembedded_fonts))}",
            pdf_path.name,
        )
    else:
        report.add(
            "PASS",
            "PDF-FONT-EMBEDDED",
            f"PDF 全部 {len(embedded_fonts)} 个字体子集已完整嵌入，总计 {page_count} 页",
            pdf_path.name,
        )

    if type3_fonts:
        report.add(
            "ERROR",
            "PDF-FONT-TYPE3",
            f"检测到 KDP 禁止的 Type3 字体：{', '.join(sorted(type3_fonts))}",
            pdf_path.name,
        )

    unverified_fonts: set[str] = set()
    if allowed_font_prefixes is not None:
        prefixes = tuple(str(p).strip() for p in allowed_font_prefixes if str(p).strip())
        all_fonts = embedded_fonts | unembedded_fonts
        for bf in all_fonts:
            if not _is_font_allowed(bf, prefixes):
                unverified_fonts.add(bf)
        if unverified_fonts:
            report.add(
                "ERROR",
                "PDF-FONT-UNVERIFIED",
                f"检测到不在开源字体白名单内的 /BaseFont（禁止系统闭源字体渗漏）：{', '.join(sorted(unverified_fonts))}",
                pdf_path.name,
            )
        else:
            report.add(
                "PASS",
                "PDF-FONT-ALLOWLIST",
                f"PDF 字体正向白名单校验通过（全部 {len(all_fonts)} 个字体均属于 SIL OFL 1.1 / Typst 开源白名单）",
                pdf_path.name,
            )

    if page_count % 2 != 0:
        report.add(
            "WARN",
            "PDF-ODD-PAGES",
            f"当前总页数 {page_count} 为奇数；双面骑马/胶装印刷建议补足偶数页",
            pdf_path.name,
        )

    return {
        "path": str(pdf_path),
        "pages": page_count,
        "embedded_fonts": sorted(embedded_fonts),
        "unembedded_fonts": sorted(unembedded_fonts),
        "type3_fonts": sorted(type3_fonts),
        "unverified_fonts": sorted(unverified_fonts),
    }


def scan_pdf_content_stream_limits(
    pdf_path: Path,
    *,
    min_line_width_pt: float = 0.75,
    min_font_size_pt: float = 7.0,
) -> dict[str, Any]:
    """Inspect PDF content stream operators for KDP print minimums (`w >= 0.75pt`, `Tf >= 7pt`)."""
    reader = PdfReader(str(pdf_path))
    thin_lines: list[dict[str, Any]] = []
    tiny_fonts: list[dict[str, Any]] = []

    for page_idx, page in enumerate(reader.pages, start=1):
        try:
            stream = ContentStream(page.get_contents(), reader)
        except Exception:
            continue
        for operands, operator in stream.operations:
            op = operator.decode("latin1") if isinstance(operator, bytes) else str(operator)
            if op == "w" and len(operands) == 1:
                try:
                    w = float(operands[0])
                except (TypeError, ValueError):
                    continue
                if 0.0 < w < (min_line_width_pt - 0.005):
                    thin_lines.append({"page": page_idx, "width_pt": round(w, 3)})
            elif op == "Tf" and len(operands) == 2:
                try:
                    sz = abs(float(operands[1]))
                except (TypeError, ValueError):
                    continue
                if 0.0 < sz < (min_font_size_pt - 0.05):
                    tiny_fonts.append({"page": page_idx, "size_pt": round(sz, 2)})

    return {
        "thin_lines": thin_lines,
        "tiny_fonts": tiny_fonts,
    }


def scan_raster_margin_ink(
    image_path: Path,
    *,
    page_num: int,
    page_w_in: float,
    page_h_in: float,
    bleed: bool = False,
    dark_threshold: int = 200,
) -> list[str]:
    """Scan a rasterized interior page PNG for dark ink (<200) intruding into KDP minimum margins."""
    with Image.open(image_path) as im:
        gray = im.convert("L")
        w_px, h_px = gray.size
        px = gray.load()

    sx = w_px / max(0.01, page_w_in)
    sy = h_px / max(0.01, page_h_in)

    # KDP hard minimum margins: 0.25" outer/top/bottom (no-bleed) or 0.375" (bleed), 0.375" inside gutter
    outer_in = 0.375 if bleed else 0.25
    inner_in = 0.375
    is_odd = page_num % 2 == 1
    left_in = inner_in if is_odd else outer_in
    right_in = outer_in if is_odd else inner_in

    left_px = max(1, int(left_in * sx) - 1)
    right_px = max(1, int(right_in * sx) - 1)
    top_px = max(1, int(outer_in * sy) - 1)
    bottom_px = max(1, int(outer_in * sy) - 1)

    violations: list[str] = []

    def _has_dark(x0: int, y0: int, x1: int, y1: int) -> bool:
        for y in range(max(0, y0), min(h_px, y1)):
            for x in range(max(0, x0), min(w_px, x1)):
                if px[x, y] < dark_threshold:
                    return True
        return False

    if _has_dark(0, 0, w_px, top_px):
        violations.append("top")
    if _has_dark(0, h_px - bottom_px, w_px, h_px):
        violations.append("bottom")
    if _has_dark(0, 0, left_px, h_px):
        violations.append("inside-gutter" if is_odd else "outside")
    if _has_dark(w_px - right_px, 0, w_px, h_px):
        violations.append("outside" if is_odd else "inside-gutter")
    return violations


def scan_cover_barcode_clearance(
    preview_png: Path,
    geom: KdpCoverGeometry,
    *,
    dark_threshold: int = 200,
) -> dict[str, Any]:
    """Verify the KDP 2.0" x 1.2" barcode clearance box on the back cover is clean white."""
    with Image.open(preview_png) as im:
        rgb = im.convert("RGB")
        w_px, h_px = rgb.size
        sx = w_px / geom.full_w_in
        sy = h_px / geom.full_h_in

        bx = geom.bleed_in * sx
        by = geom.bleed_in * sy
        back_right_x = bx + geom.panel_w_in * sx
        back_bottom_y = by + geom.panel_h_in * sy

        bc_x1 = int(back_right_x - geom.barcode_inset_in * sx) - 2
        bc_x0 = int(bc_x1 - geom.barcode_w_in * sx) + 4
        bc_y1 = int(back_bottom_y - geom.barcode_inset_in * sy) - 2
        bc_y0 = int(bc_y1 - geom.barcode_h_in * sy) + 4

        crop = rgb.crop((max(0, bc_x0), max(0, bc_y0), min(w_px, bc_x1), min(h_px, bc_y1)))
        gray = crop.convert("L")
        min_luma = gray.getextrema()[0] if (gray.size[0] > 0 and gray.size[1] > 0) else 255
        extrema = crop.getextrema()
        max_spread = max((hi - lo) for lo, hi in extrema) if extrema else 0

    clean = (min_luma >= dark_threshold) and (max_spread <= 40)
    return {
        "clean": clean,
        "min_luma": int(min_luma),
        "max_spread": int(max_spread),
    }


def check_kdp_pdf_qa(
    pdf_path: Path,
    report: PreflightReport,
    *,
    trim: str,
    binding: str = "paperback",
    paper_type: str = "bw_white",
    bleed: bool = False,
    list_price_usd: float | None = None,
    raster_pages: list[Path] | None = None,
) -> dict[str, Any]:
    """Run KDP interior PDF print QA gates (MediaBox, page range, stream limits, GS, raster margins)."""
    if not pdf_path.is_file():
        report.add("ERROR", "KDP-PDF-MISSING", f"未找到 KDP 内文 PDF：{pdf_path}")
        return {}

    reader = PdfReader(str(pdf_path))
    page_count = len(reader.pages)
    trim_w_in, trim_h_in = get_kdp_trim_in(trim, binding)
    expected_w_in = trim_w_in + (0.125 if bleed else 0.0)
    expected_h_in = trim_h_in + (0.25 if bleed else 0.0)

    # 1. Page range check
    try:
        spec_warns = validate_kdp_spec(
            binding=binding,
            trim=trim,
            paper_type=paper_type,
            page_count=page_count,
        )
        for w in spec_warns:
            report.add("WARN", w["code"], w["message"], pdf_path.name)
    except ValueError as exc:
        report.add("ERROR", "KDP-PDF-PAGE-RANGE", str(exc), pdf_path.name)

    # 2. Per-page MediaBox precision check (±0.015")
    bad_boxes: list[str] = []
    for idx, page in enumerate(reader.pages, start=1):
        box = page.mediabox
        w_in = float(box.width) / 72.0
        h_in = float(box.height) / 72.0
        if abs(w_in - expected_w_in) > 0.015 or abs(h_in - expected_h_in) > 0.015:
            bad_boxes.append(f"p{idx}({w_in:.3f}x{h_in:.3f}in)")
    if bad_boxes:
        report.add(
            "ERROR",
            "KDP-PDF-TRIM-MISMATCH",
            f"内文 PDF 尺寸与 KDP {trim}（期望 {expected_w_in:.3f}×{expected_h_in:.3f}in）不符：{', '.join(bad_boxes[:5])}",
            pdf_path.name,
        )
    else:
        report.add(
            "PASS",
            "KDP-PDF-TRIM-OK",
            f"KDP 内文尺寸校验通过（{page_count} 页均为 {expected_w_in:.3f}×{expected_h_in:.3f}in）",
            pdf_path.name,
        )

    # 3. Content stream print minimums (w >= 0.75pt, Tf >= 7pt)
    stream_res = scan_pdf_content_stream_limits(pdf_path)
    if stream_res["thin_lines"]:
        sample = stream_res["thin_lines"][0]
        report.add(
            "ERROR",
            "KDP-PDF-THIN-LINE",
            f"检测到 {len(stream_res['thin_lines'])} 处线条宽度低于 KDP 0.75pt 下限（例如第 {sample['page']} 页 {sample['width_pt']}pt）",
            pdf_path.name,
        )
    else:
        report.add("PASS", "KDP-PDF-LINE-WIDTH-OK", "PDF 内容流线条宽度全部 ≥0.75pt", pdf_path.name)

    if stream_res["tiny_fonts"]:
        sample = stream_res["tiny_fonts"][0]
        report.add(
            "ERROR",
            "KDP-PDF-TINY-FONT",
            f"检测到 {len(stream_res['tiny_fonts'])} 处字号低于 KDP 7pt 下限（例如第 {sample['page']} 页 {sample['size_pt']}pt）",
            pdf_path.name,
        )
    else:
        report.add("PASS", "KDP-PDF-FONT-SIZE-OK", "PDF 内容流字号全部 ≥7pt", pdf_path.name)

    # 4. Ghostscript end-to-end PDF syntax verification (if gs installed)
    gs_bin = shutil.which("gs")
    if gs_bin:
        proc = subprocess.run(
            [gs_bin, "-q", "-dNOPAUSE", "-dBATCH", "-dPDFSTOPONERROR", "-sDEVICE=nullpage", str(pdf_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            report.add("PASS", "KDP-GS-OK", "Ghostscript (-dPDFSTOPONERROR) 端到端 PDF 语法验真通过", pdf_path.name)
        else:
            report.add(
                "ERROR",
                "KDP-GS-FAIL",
                f"Ghostscript 解析 PDF 报错：{(proc.stderr or proc.stdout).strip()[:300]}",
                pdf_path.name,
            )
    else:
        report.add(
            "WARN",
            "KDP-GS-SKIPPED",
            "本机未安装 Ghostscript (gs)，跳过 -dPDFSTOPONERROR 语法验真（macOS 可执行 brew install ghostscript）",
            pdf_path.name,
        )

    # 5. Raster pixel-level safe-margin scan (explicit raster_pages or pdftoppm if available)
    margin_hits: list[str] = []
    pages_to_scan: list[tuple[int, Path]] = []
    tmp_dir_obj: tempfile.TemporaryDirectory[str] | None = None
    if raster_pages:
        pages_to_scan = [(idx, p) for idx, p in enumerate(raster_pages, start=1)]
    else:
        pdftoppm_bin = shutil.which("pdftoppm")
        if pdftoppm_bin:
            tmp_dir_obj = tempfile.TemporaryDirectory(prefix="inkpress-kdp-qa-")
            prefix = Path(tmp_dir_obj.name) / "page"
            proc = subprocess.run(
                [pdftoppm_bin, "-png", "-r", "72", str(pdf_path), str(prefix)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                pngs = sorted(Path(tmp_dir_obj.name).glob("page-*.png"))
                pages_to_scan = [(idx, p) for idx, p in enumerate(pngs, start=1)]
        else:
            report.add(
                "WARN",
                "KDP-MARGIN-SCAN-SKIPPED",
                "本机未安装 pdftoppm，跳过内文 PDF 光栅像素级边距扫描（macOS 可执行 brew install poppler）",
                pdf_path.name,
            )

    try:
        for pno, img_path in pages_to_scan:
            viol = scan_raster_margin_ink(
                img_path,
                page_num=pno,
                page_w_in=expected_w_in,
                page_h_in=expected_h_in,
                bleed=bleed,
            )
            if viol:
                margin_hits.append(f"p{pno}({','.join(viol)})")
    finally:
        if tmp_dir_obj is not None:
            tmp_dir_obj.cleanup()

    if pages_to_scan:
        if margin_hits:
            report.add(
                "ERROR",
                "KDP-PDF-MARGIN-INK",
                f"光栅扫描发现暗像素侵入 KDP 最小安全边距：{', '.join(margin_hits[:6])}",
                pdf_path.name,
            )
        else:
            report.add(
                "PASS",
                "KDP-PDF-MARGIN-OK",
                f"光栅像素级安全边距扫描通过（共核验 {len(pages_to_scan)} 页，0 侵边）",
                pdf_path.name,
            )

    # 6. Optional print royalty cliff check
    royalty_info: dict[str, Any] | None = None
    if list_price_usd is not None:
        royalty_info = estimate_kdp_print_royalty_us(
            list_price_usd=float(list_price_usd),
            page_count=page_count,
            paper_type=paper_type,
            binding=binding,
        )
        if royalty_info["net_royalty_usd"] <= 0:
            report.add(
                "ERROR",
                "KDP-ROYALTY-NEGATIVE",
                f"定价 ${royalty_info['list_price_usd']:.2f} 低于印刷成本（最低需 ≥${royalty_info['min_list_price_usd']:.2f}，当前净版税 ${royalty_info['net_royalty_usd']:.2f}）",
                pdf_path.name,
            )
        elif royalty_info["below_60_cliff"]:
            report.add(
                "WARN",
                "KDP-ROYALTY-50-CLIFF",
                f"定价 ${royalty_info['list_price_usd']:.2f} 落入 2025-06-10 后 50% 版税档（≥$9.99 为 60%），预估单本净版税 ${royalty_info['net_royalty_usd']:.2f}（保本 ACoS {royalty_info['break_even_acos']*100:.1f}%）",
                pdf_path.name,
            )
        else:
            report.add(
                "PASS",
                "KDP-ROYALTY-OK",
                f"定价 ${royalty_info['list_price_usd']:.2f}（60% 档），预估印刷费 ${royalty_info['print_cost_usd']:.2f}，净版税 ${royalty_info['net_royalty_usd']:.2f}（保本 ACoS {royalty_info['break_even_acos']*100:.1f}%）",
                pdf_path.name,
            )

    return {
        "pages": page_count,
        "thin_lines": stream_res["thin_lines"],
        "tiny_fonts": stream_res["tiny_fonts"],
        "margin_hits": margin_hits,
        "royalty": royalty_info,
    }


def check_kdp_cover_wrap_qa(wrap_meta: dict[str, Any], report: PreflightReport) -> dict[str, Any]:
    """Run KDP cover wrap QA: barcode box purity + spine text page threshold."""
    geom = wrap_meta.get("kdp_geometry")
    preview_png = wrap_meta.get("preview_png")
    wrap_name = Path(wrap_meta["path"]).name if wrap_meta.get("path") else "cover-wrap.pdf"
    if not isinstance(geom, KdpCoverGeometry):
        return {}

    barcode_res: dict[str, Any] = {}
    if preview_png and Path(preview_png).is_file():
        barcode_res = scan_cover_barcode_clearance(Path(preview_png), geom)
        if not barcode_res["clean"]:
            report.add(
                "ERROR",
                "KDP-COVER-BARCODE-INK",
                f"封底 2.0\"×1.2\" 条码避让区检测到杂墨或非纯白背景（最低亮度 {barcode_res['min_luma']}，色差 {barcode_res['max_spread']}）",
                wrap_name,
            )
        else:
            report.add(
                "PASS",
                "KDP-COVER-BARCODE-OK",
                "封底 2.0\"×1.2\" ISBN 条码避让区像素纯净校验通过",
                wrap_name,
            )
    return {"barcode": barcode_res}


def check_kdp_epub_qa(epub_path: Path, report: PreflightReport) -> dict[str, Any]:
    """Report KDP EPUB delivery fee ($0.15/MB at 70% tier), top heaviest assets, and 650MB cap."""
    if not epub_path.is_file():
        return {}
    info = estimate_epub_delivery_fee(epub_path)
    top3 = ", ".join(f"{a['path']}({a['kb']}KB)" for a in info["top_assets"][:3])
    if info["size_mb"] > 650.0:
        report.add(
            "ERROR",
            "KDP-EPUB-TOO-LARGE",
            f"EPUB 体积 {info['size_mb']:.2f} MB 超出 KDP 650 MB 上限",
            epub_path.name,
        )
    elif info["size_mb"] > 10.0:
        report.add(
            "WARN",
            "KDP-EPUB-DELIVERY-FEE-HIGH",
            f"EPUB 体积 {info['size_mb']:.2f} MB，70% 档单本传输费约 ${info['delivery_fee_usd']:.2f}（最大资源：{top3}）",
            epub_path.name,
        )
    else:
        report.add(
            "PASS",
            "KDP-EPUB-DELIVERY-FEE",
            f"EPUB 体积 {info['size_mb']:.3f} MB，70% 档预估单本传输费 ${info['delivery_fee_usd']:.3f}（最大资源：{top3}）",
            epub_path.name,
        )
    return info


def check_epub_validity(epub_path: Path, report: PreflightReport) -> dict[str, object]:
    if not epub_path.is_file():
        report.add("ERROR", "EPUB-MISSING", f"未找到 EPUB 产物：{epub_path}")
        return {"tool": "none", "valid": False}

    epubcheck_bin = shutil.which("epubcheck")
    if epubcheck_bin:
        proc = subprocess.run(
            [epubcheck_bin, str(epub_path)],
            capture_output=True,
            text=True,
        )
        output = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode == 0:
            report.add("PASS", "EPUBCHECK-OK", "官方 W3C EPUBCheck 校验通过（0 Error）", epub_path.name)
            return {"tool": "epubcheck", "valid": True}
        report.add(
            "ERROR",
            "EPUBCHECK-FAIL",
            f"EPUBCheck 校验失败：{output[:400]}",
            epub_path.name,
        )
        return {"tool": "epubcheck", "valid": False, "output": output[:600]}

    # Fallback: JVM-free @likecoin/epubcheck-ts if npx is available
    npx_bin = shutil.which("npx")
    if npx_bin:
        proc = subprocess.run(
            [npx_bin, "--yes", "@likecoin/epubcheck-ts", str(epub_path)],
            capture_output=True,
            text=True,
        )
        output = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode == 0:
            report.add(
                "PASS",
                "EPUBCHECK-TS-OK",
                "EPUBCheck (epubcheck-ts) 校验通过（0 Error）；正式发行建议 CI 复跑官方 W3C epubcheck",
                epub_path.name,
            )
            return {"tool": "epubcheck-ts", "valid": True}
        report.add(
            "ERROR",
            "EPUBCHECK-TS-FAIL",
            f"epubcheck-ts 校验失败：{output[:400]}",
            epub_path.name,
        )
        return {"tool": "epubcheck-ts", "valid": False, "output": output[:600]}

    report.add(
        "WARN",
        "EPUBCHECK-SKIPPED",
        "本机未安装 epubcheck 或 npx，跳过 EPUBCheck（CI 将执行官方校验）",
        epub_path.name,
    )
    return {"tool": "skipped", "valid": None}
