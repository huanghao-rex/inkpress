"""Amazon KDP print geometry, compatibility matrix, listing preflight, and royalty rules.

Clean-room Python implementation grounded in official Amazon KDP print specifications
(paperback & case-laminate hardcover) and post-2025-06-10 print royalty thresholds.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

INCH_TO_MM = 25.4
SAFETY_MARGIN_IN = 1.0 / 32.0  # 0.03125" extra inset to keep stroke half-widths off KDP margin lines

# Official KDP per-page thickness factors (inches per page)
KDP_PAPER_SPECS: dict[str, dict[str, Any]] = {
    "bw_white": {"label": "B&W White Paper", "factor_in": 0.002252, "hc_allowed": True},
    "bw_cream": {"label": "B&W Cream Paper", "factor_in": 0.0025, "hc_allowed": False},
    "color_standard": {"label": "Standard Color (White)", "factor_in": 0.002252, "hc_allowed": True},
    "color_premium": {"label": "Premium Color (White)", "factor_in": 0.002347, "hc_allowed": True},
}

VALID_KDP_PAPER_TYPES: tuple[str, ...] = tuple(KDP_PAPER_SPECS.keys())

# KDP trim sizes in inches (width, height)
KDP_PAPERBACK_TRIMS_IN: dict[str, tuple[float, float]] = {
    "5x8": (5.0, 8.0),
    "5.5x8.5": (5.5, 8.5),
    "6x9": (6.0, 9.0),
    "6.14x9.21": (6.14, 9.21),
    "7x10": (7.0, 10.0),
    "8x10": (8.0, 10.0),
    "8.25x11": (8.25, 11.0),
    "8.5x11": (8.5, 11.0),
}

# KDP Case Laminate Hardcover only supports these 5 trims
KDP_HARDCOVER_TRIMS_IN: dict[str, tuple[float, float]] = {
    "5.5x8.5": (5.5, 8.5),
    "6x9": (6.0, 9.0),
    "6.14x9.21": (6.14, 9.21),
    "7x10": (7.0, 10.0),
    "8.25x11": (8.25, 11.0),
}

KDP_PAPERBACK_MIN_PAGES = 24
KDP_PAPERBACK_MAX_PAGES = 828
KDP_HARDCOVER_MIN_PAGES = 75
KDP_HARDCOVER_MAX_PAGES = 550
KDP_SPINE_TEXT_MIN_PAGES = 79

# KDP 5-tier inside gutter table (upper_bound_pages, inside_gutter_in)
KDP_GUTTER_TIERS_IN: tuple[tuple[int | None, float], ...] = (
    (150, 0.375),
    (300, 0.500),
    (500, 0.625),
    (700, 0.750),
    (None, 0.875),
)

# KDP metadata / listing rules
KDP_MAX_TITLE_COMBINED_CHARS = 200
KDP_RECOMMENDED_TITLE_CHARS = 185
KDP_KEYWORD_BOX_COUNT = 7
KDP_MAX_KEYWORD_UTF8_BYTES = 50
KDP_MAX_DESCRIPTION_CHARS = 4000

KDP_FORBIDDEN_MARKETING_TERMS: tuple[str, ...] = (
    "bestseller",
    "best seller",
    "best-seller",
    "free",
    "kindle unlimited",
    "amazon",
    "#1",
    "number one",
    "award winning",
    "award-winning",
    "discount",
    "sale",
    "limited time",
    "buy now",
)

KDP_ALLOWED_DESC_HTML_TAGS: frozenset[str] = frozenset(
    {"b", "strong", "i", "em", "u", "p", "br", "ul", "ol", "li", "h4", "h5", "h6"}
)
KDP_VOID_DESC_HTML_TAGS: frozenset[str] = frozenset({"br"})


@dataclass(frozen=True)
class KdpCoverGeometry:
    binding: str
    trim: str
    paper_type: str
    pages: int
    trim_w_in: float
    trim_h_in: float
    panel_w_in: float
    panel_h_in: float
    spine_in: float
    bleed_in: float
    hinge_in: float
    overhang_in: float
    full_w_in: float
    full_h_in: float
    spine_text_allowed: bool
    safe_margin_in: float = 0.375
    hard_safe_margin_in: float = 0.125
    spine_safe_pad_in: float = 0.0625
    barcode_w_in: float = 2.0
    barcode_h_in: float = 1.2
    barcode_inset_in: float = 0.25
    warnings: tuple[dict[str, str], ...] = field(default_factory=tuple)

    @property
    def panel_w_mm(self) -> float:
        return round(self.panel_w_in * INCH_TO_MM, 2)

    @property
    def panel_h_mm(self) -> float:
        return round(self.panel_h_in * INCH_TO_MM, 2)

    @property
    def spine_mm(self) -> float:
        return round(self.spine_in * INCH_TO_MM, 2)

    @property
    def bleed_mm(self) -> float:
        return round(self.bleed_in * INCH_TO_MM, 2)

    @property
    def hinge_mm(self) -> float:
        return round(self.hinge_in * INCH_TO_MM, 2)

    @property
    def full_w_mm(self) -> float:
        return round(self.full_w_in * INCH_TO_MM, 2)

    @property
    def full_h_mm(self) -> float:
        return round(self.full_h_in * INCH_TO_MM, 2)


def get_kdp_trim_in(trim: str, binding: str = "paperback") -> tuple[float, float]:
    """Return (width_in, height_in) for a valid KDP trim size and binding."""
    key = trim.strip().lower()
    table = KDP_HARDCOVER_TRIMS_IN if binding == "hardcover" else KDP_PAPERBACK_TRIMS_IN
    if key not in table:
        supported = ", ".join(table.keys())
        raise ValueError(
            f"KDP {binding} 不支持纸型 {trim!r}（支持：{supported}）"
        )
    return table[key]


def validate_kdp_spec(
    *,
    binding: str,
    trim: str,
    paper_type: str = "bw_white",
    page_count: int | None = None,
) -> list[dict[str, str]]:
    """Validate KDP binding x trim x paper_type x page_count matrix.

    Raises ValueError on hard KDP rejections; returns non-fatal warnings.
    """
    b = binding.strip().lower()
    if b not in ("paperback", "hardcover"):
        raise ValueError(f"KDP 仅支持 paperback 或 hardcover，当前值：{binding!r}")

    p = paper_type.strip().lower()
    if p not in KDP_PAPER_SPECS:
        opts = ", ".join(VALID_KDP_PAPER_TYPES)
        raise ValueError(f"不支持的 KDP 纸张类型：{paper_type!r}（可选：{opts}）")

    # Validate trim compatibility with binding
    get_kdp_trim_in(trim, b)

    warnings: list[dict[str, str]] = []
    if b == "hardcover" and not KDP_PAPER_SPECS[p]["hc_allowed"]:
        raise ValueError(
            f"KDP 精装（hardcover）不支持 {p}（米黄纸），请改用 bw_white / color_standard / color_premium"
        )

    if page_count is not None:
        if page_count <= 0:
            raise ValueError(f"内文总页数必须为正整数，当前值：{page_count}")
        if b == "paperback":
            if page_count < KDP_PAPERBACK_MIN_PAGES or page_count > KDP_PAPERBACK_MAX_PAGES:
                raise ValueError(
                    f"KDP 平装页数必须在 {KDP_PAPERBACK_MIN_PAGES}–{KDP_PAPERBACK_MAX_PAGES} 页之间，当前为 {page_count} 页"
                )
        else:
            if page_count < KDP_HARDCOVER_MIN_PAGES or page_count > KDP_HARDCOVER_MAX_PAGES:
                raise ValueError(
                    f"KDP 精装页数必须在 {KDP_HARDCOVER_MIN_PAGES}–{KDP_HARDCOVER_MAX_PAGES} 页之间，当前为 {page_count} 页"
                )
            if page_count == KDP_HARDCOVER_MIN_PAGES:
                warnings.append({
                    "code": "KDP-HC-PAGE-BOUNDARY",
                    "message": "KDP 精装恰好 75 页处于最低临界值，建议扩充至 ≥76 偶数页以防印厂波动",
                })
        if page_count < KDP_SPINE_TEXT_MIN_PAGES:
            warnings.append({
                "code": "KDP-SPINE-TEXT-DISABLED",
                "message": f"内文 {page_count} 页 < {KDP_SPINE_TEXT_MIN_PAGES} 页，按 KDP 规定禁止印刷书脊文字（已自动关闭）",
            })

    return warnings


def calculate_kdp_gutter_in(page_count: int, *, safety: bool = True) -> float:
    """Return KDP inside gutter margin in inches for a given page count."""
    if page_count <= 0:
        raise ValueError(f"页数必须为正整数，当前值：{page_count}")
    base = 0.875
    for upper, gutter in KDP_GUTTER_TIERS_IN:
        if upper is None or page_count <= upper:
            base = gutter
            break
    return round(base + (SAFETY_MARGIN_IN if safety else 0.0), 5)


def calculate_kdp_interior_margins_mm(
    page_count: int,
    *,
    bleed: bool = False,
    safety: bool = True,
) -> dict[str, float]:
    """Return KDP interior margins (inside, outside, top, bottom) in millimeters."""
    inside_in = calculate_kdp_gutter_in(page_count, safety=safety)
    # KDP minimum outside/top/bottom: 0.25" no-bleed, 0.375" with bleed; we use comfortable 0.50"–0.65" book margins
    # while guaranteeing strictly above KDP minimums + 1/32" safety.
    min_outer_in = (0.375 + 0.125) if bleed else 0.375
    outer_in = max(0.55, min_outer_in + (SAFETY_MARGIN_IN if safety else 0.0))
    top_in = max(0.65, min_outer_in + (SAFETY_MARGIN_IN if safety else 0.0))
    bottom_in = max(0.65, min_outer_in + (SAFETY_MARGIN_IN if safety else 0.0))
    return {
        "inside_mm": round(inside_in * INCH_TO_MM, 2),
        "outside_mm": round(outer_in * INCH_TO_MM, 2),
        "top_mm": round(top_in * INCH_TO_MM, 2),
        "bottom_mm": round(bottom_in * INCH_TO_MM, 2),
        "inside_in": inside_in,
        "outside_in": round(outer_in, 5),
        "top_in": round(top_in, 5),
        "bottom_in": round(bottom_in, 5),
    }


def calculate_kdp_cover_geometry(
    *,
    trim: str,
    page_count: int,
    binding: str = "paperback",
    paper_type: str = "bw_white",
) -> KdpCoverGeometry:
    """Compute exact Amazon KDP full cover wrap geometry (inches & millimeters)."""
    b = binding.strip().lower()
    p = paper_type.strip().lower()
    t = trim.strip().lower()
    warnings = validate_kdp_spec(binding=b, trim=t, paper_type=p, page_count=page_count)
    trim_w, trim_h = get_kdp_trim_in(t, b)
    factor = float(KDP_PAPER_SPECS[p]["factor_in"])

    if b == "paperback":
        bleed_in = 0.125
        hinge_in = 0.0
        overhang_in = 0.0
        spine_in = page_count * factor
        panel_w_in = trim_w
        panel_h_in = trim_h
        full_w_in = trim_w * 2.0 + spine_in + bleed_in * 2.0
        full_h_in = trim_h + bleed_in * 2.0
    else:
        bleed_in = 0.591  # case-laminate turn-in wrap
        hinge_in = 0.197
        overhang_in = 0.236  # 0.118" top + 0.118" bottom
        spine_in = page_count * factor + 0.189  # board spine add
        panel_w_in = trim_w
        panel_h_in = trim_h + overhang_in
        full_w_in = trim_w * 2.0 + spine_in + hinge_in * 2.0 + bleed_in * 2.0
        full_h_in = panel_h_in + bleed_in * 2.0

    return KdpCoverGeometry(
        binding=b,
        trim=t,
        paper_type=p,
        pages=page_count,
        trim_w_in=trim_w,
        trim_h_in=trim_h,
        panel_w_in=panel_w_in,
        panel_h_in=panel_h_in,
        spine_in=round(spine_in, 4),
        bleed_in=bleed_in,
        hinge_in=hinge_in,
        overhang_in=overhang_in,
        full_w_in=round(full_w_in, 4),
        full_h_in=round(full_h_in, 4),
        spine_text_allowed=page_count >= KDP_SPINE_TEXT_MIN_PAGES,
        warnings=tuple(warnings),
    )


def _draw_dashed_rect(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    color: tuple[int, int, int, int],
    width: int = 2,
    dash: int = 10,
    gap: int = 6,
) -> None:
    x0, y0, x1, y1 = box
    step = dash + gap
    # Top & bottom
    x = x0
    while x < x1:
        nx = min(x + dash, x1)
        draw.line([(x, y0), (nx, y0)], fill=color, width=width)
        draw.line([(x, y1), (nx, y1)], fill=color, width=width)
        x += step
    # Left & right
    y = y0
    while y < y1:
        ny = min(y + dash, y1)
        draw.line([(x0, y), (x0, ny)], fill=color, width=width)
        draw.line([(x1, y), (x1, ny)], fill=color, width=width)
        y += step


def render_kdp_proof_overlay(
    base_png: Path,
    out_png: Path,
    geom: KdpCoverGeometry,
) -> Path:
    """Render 5-layer KDP preflight proof overlay onto the rasterized cover wrap PNG.

    Layers:
      1. Red translucent Bleed / Turn-In border
      2. Blue dashed Trim box
      3. Gold translucent Spine & Hardcover Hinges
      4. Green dashed Safe Margins (0.375" text safe + 0.125" hard safe)
      5. Amber ISBN Barcode clearance box (2.0" x 1.2", 0.25" inset from bottom & spine/board edge)
    """
    with Image.open(base_png) as src:
        canvas = src.convert("RGBA")

    w_px, h_px = canvas.size
    sx = w_px / geom.full_w_in
    sy = h_px / geom.full_h_in

    overlay = Image.new("RGBA", (w_px, h_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    bx = geom.bleed_in * sx
    by = geom.bleed_in * sy
    pw = geom.panel_w_in * sx
    ph = geom.panel_h_in * sy
    hw = geom.hinge_in * sx
    sw = geom.spine_in * sx

    # 1. Bleed / Turn-In (translucent red around all 4 edges)
    red_fill = (220, 38, 38, 52)
    draw.rectangle([0, 0, w_px, by], fill=red_fill)
    draw.rectangle([0, h_px - by, w_px, h_px], fill=red_fill)
    draw.rectangle([0, by, bx, h_px - by], fill=red_fill)
    draw.rectangle([w_px - bx, by, w_px, h_px - by], fill=red_fill)

    # 2. Trim box (blue dashed)
    _draw_dashed_rect(draw, (bx, by, w_px - bx, h_px - by), (37, 99, 235, 220), width=2)

    # 3. Spine & Hinges (gold translucent)
    back_right_x = bx + pw
    spine_x0 = back_right_x + hw
    spine_x1 = spine_x0 + sw
    front_left_x = spine_x1 + hw

    draw.rectangle([spine_x0, 0, spine_x1, h_px], fill=(234, 179, 8, 58))
    draw.line([(spine_x0, 0), (spine_x0, h_px)], fill=(202, 138, 4, 220), width=2)
    draw.line([(spine_x1, 0), (spine_x1, h_px)], fill=(202, 138, 4, 220), width=2)
    if hw > 0.5:
        draw.rectangle([back_right_x, 0, spine_x0, h_px], fill=(245, 158, 11, 45))
        draw.rectangle([spine_x1, 0, front_left_x, h_px], fill=(245, 158, 11, 45))

    # 4. Safe Margins on Back & Front panels (0.125" hard green + 0.375" text-safe bright green)
    for px0 in (bx, front_left_x):
        px1 = px0 + pw
        for inset_in, col in (
            (geom.hard_safe_margin_in, (21, 128, 61, 180)),
            (geom.safe_margin_in, (34, 197, 94, 220)),
        ):
            dx = inset_in * sx
            dy = inset_in * sy
            _draw_dashed_rect(draw, (px0 + dx, by + dy, px1 - dx, by + ph - dy), col, width=2, dash=8, gap=6)

    # 5. ISBN Barcode zone (2.0" x 1.2", 0.25" from back panel right edge and bottom trim)
    bc_x1 = back_right_x - geom.barcode_inset_in * sx
    bc_x0 = bc_x1 - geom.barcode_w_in * sx
    bc_y1 = (by + ph) - geom.barcode_inset_in * sy
    bc_y0 = bc_y1 - geom.barcode_h_in * sy
    draw.rectangle([bc_x0, bc_y0, bc_x1, bc_y1], fill=(245, 158, 11, 90), outline=(180, 83, 9, 240), width=3)

    # Compact legend strip at top-left inside bleed
    legend = (
        f"KDP PROOF | {geom.binding.upper()} {geom.trim} {geom.paper_type} {geom.pages}P | "
        f"SPINE {geom.spine_in:.3f}in ({geom.spine_mm:.2f}mm) | "
        f"FULL {geom.full_w_in:.3f}x{geom.full_h_in:.3f}in | "
        f"SPINE TEXT: {'OK' if geom.spine_text_allowed else 'FORBIDDEN (<79P)'}"
    )
    draw.rectangle([6, 6, min(w_px - 6, 980), 26], fill=(15, 23, 42, 200))
    draw.text((12, 10), legend, fill=(248, 250, 252, 255))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    merged = Image.alpha_composite(canvas, overlay).convert("RGB")
    merged.save(out_png, format="PNG", optimize=True)
    return out_png


class _KdpHtmlValidator(HTMLParser):
    """Validate KDP book description HTML against allowed tags, nesting, and zero inline styles."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t not in KDP_ALLOWED_DESC_HTML_TAGS:
            self.errors.append(f"不允许的 HTML 标签 <{tag}>")
            return
        for attr_name, _ in attrs:
            if attr_name.lower() == "style":
                self.errors.append(f"<{tag}> 禁止使用内联 style 属性")
            else:
                self.errors.append(f"<{tag}> 包含 KDP 简介不支持的属性 {attr_name}")
        if t not in KDP_VOID_DESC_HTML_TAGS:
            self.stack.append(t)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t not in KDP_ALLOWED_DESC_HTML_TAGS:
            self.errors.append(f"不允许的 HTML 标签 <{tag}/>")
            return
        for attr_name, _ in attrs:
            self.errors.append(f"<{tag}/> 不支持属性 {attr_name}")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in KDP_VOID_DESC_HTML_TAGS:
            return
        if not self.stack or self.stack[-1] != t:
            self.errors.append(f"HTML 标签闭合不匹配：</{tag}>")
            return
        self.stack.pop()

    def finalize(self) -> list[str]:
        if self.stack:
            self.errors.append(f"存在未闭合的 HTML 标签：{', '.join(f'<{t}>' for t in self.stack)}")
        return self.errors


def _tokenize_words(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[A-Za-z0-9]{2,}", text)}


def evaluate_kdp_listing(
    *,
    title: str,
    subtitle: str = "",
    keywords: list[str] | None = None,
    description: str = "",
) -> list[dict[str, str]]:
    """Run offline KDP listing & metadata preflight checks.

    Returns a list of finding dicts: {level: PASS|WARN|ERROR, code, message}.
    """
    findings: list[dict[str, str]] = []
    combined = f"{title} {subtitle}".strip() if subtitle else title.strip()
    if len(combined) > KDP_MAX_TITLE_COMBINED_CHARS:
        findings.append({
            "level": "ERROR",
            "code": "KDP-META-TITLE-LEN",
            "message": f"书名+副标题总长 {len(combined)} 字符，超出 KDP 上限 {KDP_MAX_TITLE_COMBINED_CHARS} 字符",
        })
    elif len(combined) > KDP_RECOMMENDED_TITLE_CHARS:
        findings.append({
            "level": "WARN",
            "code": "KDP-META-TITLE-LONG",
            "message": f"书名+副标题 {len(combined)} 字符接近 200 上限（建议 ≤{KDP_RECOMMENDED_TITLE_CHARS}）",
        })
    else:
        findings.append({
            "level": "PASS",
            "code": "KDP-META-TITLE-OK",
            "message": f"书名+副标题长度合规（{len(combined)}/{KDP_MAX_TITLE_COMBINED_CHARS} 字符）",
        })

    # Forbidden marketing terms in title/subtitle/keywords
    kw_list = [str(k).strip() for k in (keywords or []) if str(k).strip()]
    searchable = f"{combined} {' '.join(kw_list)}".lower()
    hit_terms = [
        term
        for term in KDP_FORBIDDEN_MARKETING_TERMS
        if re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", searchable)
    ]
    if hit_terms:
        findings.append({
            "level": "ERROR",
            "code": "KDP-META-FORBIDDEN-TERM",
            "message": f"标题或关键词命中 KDP 禁用营销词：{', '.join(hit_terms)}",
        })

    # 7 keyword boxes x 50 UTF-8 bytes + duplicate word check
    if keywords is not None:
        if len(kw_list) > KDP_KEYWORD_BOX_COUNT:
            findings.append({
                "level": "ERROR",
                "code": "KDP-META-KW-COUNT",
                "message": f"关键词框数量 {len(kw_list)} 超出 KDP 上限 {KDP_KEYWORD_BOX_COUNT} 个",
            })
        elif len(kw_list) < KDP_KEYWORD_BOX_COUNT:
            findings.append({
                "level": "WARN",
                "code": "KDP-META-KW-UNDERFILLED",
                "message": f"仅填写了 {len(kw_list)}/{KDP_KEYWORD_BOX_COUNT} 个 KDP 关键词框，建议填满以覆盖长尾搜索",
            })

        title_tokens = _tokenize_words(combined)
        seen_kw_tokens: set[str] = set()
        dup_tokens: set[str] = set()
        over_byte = False
        for idx, kw in enumerate(kw_list, start=1):
            byte_len = len(kw.encode("utf-8"))
            if byte_len > KDP_MAX_KEYWORD_UTF8_BYTES:
                over_byte = True
                findings.append({
                    "level": "ERROR",
                    "code": "KDP-META-KW-BYTES",
                    "message": f"第 {idx} 个关键词框占 {byte_len} UTF-8 字节，超出 KDP 50 字节上限：{kw!r}",
                })
            toks = _tokenize_words(kw)
            for tok in toks:
                if tok in title_tokens or tok in seen_kw_tokens:
                    dup_tokens.add(tok)
                seen_kw_tokens.add(tok)
        if dup_tokens:
            findings.append({
                "level": "WARN",
                "code": "KDP-META-KW-DUP",
                "message": f"关键词与标题或跨框存在重复词（浪费索引配额）：{', '.join(sorted(dup_tokens)[:10])}",
            })
        if not over_byte and len(kw_list) <= KDP_KEYWORD_BOX_COUNT:
            findings.append({
                "level": "PASS",
                "code": "KDP-META-KW-OK",
                "message": f"KDP 关键词字节长度校验通过（{len(kw_list)} 框均 ≤50 UTF-8 字节）",
            })

    # Description length + HTML allowlist & tag balance
    if description:
        if len(description) > KDP_MAX_DESCRIPTION_CHARS:
            findings.append({
                "level": "ERROR",
                "code": "KDP-META-DESC-LEN",
                "message": f"书籍简介 {len(description)} 字符，超出 KDP 上限 {KDP_MAX_DESCRIPTION_CHARS} 字符",
            })
        parser = _KdpHtmlValidator()
        parser.feed(description)
        html_errs = parser.finalize()
        if html_errs:
            findings.append({
                "level": "ERROR",
                "code": "KDP-META-DESC-HTML",
                "message": f"书籍简介 HTML 不符合 KDP 规范：{'；'.join(html_errs[:5])}",
            })
        elif len(description) <= KDP_MAX_DESCRIPTION_CHARS:
            findings.append({
                "level": "PASS",
                "code": "KDP-META-DESC-OK",
                "message": f"书籍简介长度与 HTML 白名单合规（{len(description)}/{KDP_MAX_DESCRIPTION_CHARS} 字符）",
            })

    return findings


def estimate_kdp_print_royalty_us(
    *,
    list_price_usd: float,
    page_count: int,
    paper_type: str = "bw_white",
    binding: str = "paperback",
) -> dict[str, Any]:
    """Estimate US Amazon.com print cost, royalty rate (post-2025-06-10 50%/60% cliff), and net royalty."""
    # Post-2025-06-10 Amazon.com US paperback/hardcover royalty cliff:
    # List price <= $9.98 -> 50%, list price >= $9.99 -> 60%.
    rate = 0.60 if list_price_usd >= 9.99 else 0.50

    # Standard US KDP printing cost schedule (black ink & color approximations)
    if binding == "hardcover":
        if paper_type in ("color_standard", "color_premium"):
            fixed, per_page = (6.80, 0.065)
        else:
            fixed, per_page = (5.65, 0.012) if page_count > 108 else (6.80, 0.0)
    else:
        if paper_type == "color_premium":
            fixed, per_page = (1.00, 0.065) if page_count > 40 else (3.60, 0.0)
        elif paper_type == "color_standard":
            fixed, per_page = (1.00, 0.0255) if page_count > 40 else (2.30, 0.0)
        else:
            fixed, per_page = (1.00, 0.012) if page_count > 108 else (2.30, 0.0)

    print_cost = round(fixed + page_count * per_page, 2)
    min_list_price = round(print_cost / rate, 2)
    royalty = round(list_price_usd * rate - print_cost, 2)
    break_even_acos = round(royalty / list_price_usd, 4) if list_price_usd > 0 and royalty > 0 else 0.0

    return {
        "list_price_usd": round(list_price_usd, 2),
        "royalty_rate": rate,
        "print_cost_usd": print_cost,
        "min_list_price_usd": min_list_price,
        "net_royalty_usd": royalty,
        "break_even_acos": break_even_acos,
        "below_60_cliff": list_price_usd < 9.99,
    }


def estimate_epub_delivery_fee(epub_path: Path, *, rate_per_mb: float = 0.15) -> dict[str, Any]:
    """Inspect EPUB file size, top-8 heaviest internal entries, and KDP 70% tier delivery fee."""
    import zipfile

    size_bytes = epub_path.stat().st_size
    size_mb = size_bytes / (1024.0 * 1024.0)
    fee_usd = round(math.ceil(size_mb * 100.0) / 100.0 * rate_per_mb, 4)
    entries: list[tuple[str, int]] = []
    with zipfile.ZipFile(epub_path, "r") as zf:
        for info in zf.infolist():
            if not info.is_dir():
                entries.append((info.filename, info.file_size))
    entries.sort(key=lambda x: x[1], reverse=True)
    top_assets = [
        {"path": name, "bytes": sz, "kb": round(sz / 1024.0, 1)}
        for name, sz in entries[:8]
    ]
    return {
        "size_bytes": size_bytes,
        "size_mb": round(size_mb, 3),
        "delivery_fee_usd": round(size_mb * rate_per_mb, 3),
        "estimated_billed_usd": fee_usd,
        "top_assets": top_assets,
    }
