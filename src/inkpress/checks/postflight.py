"""Post-build print PDF font embedding, positive allowlist gate, and EPUBCheck validation."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable

from pypdf import PdfReader

from inkpress.checks import PreflightReport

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

    for page in reader.pages:
        resources = page.get("/Resources")
        if not resources or "/Font" not in resources:
            continue
        fonts = resources["/Font"].get_object()
        for font_ref in fonts.values():
            font_obj = font_ref.get_object()
            base_font = str(font_obj.get("/BaseFont", "Unknown")).lstrip("/")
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
                # Type 3 or standard 14 fonts without descriptor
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
        "unverified_fonts": sorted(unverified_fonts),
    }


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
