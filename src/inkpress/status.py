"""Multi-target build fingerprint alignment checker (`inkpress status`) with cover_sha256 tracking."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from inkpress.assembler import assemble_book
from inkpress.config import load_book_config
from inkpress.exporters.cover import compute_cover_sha256

HTML_META_SHA_RE = re.compile(
    r'<meta\s+name="inkpress-manuscript-sha256"\s+content="([0-9a-fA-F]{12,64})"\s*/?>'
)
HTML_FOOTER_SHA_RE = re.compile(r"源稿指纹：([0-9a-fA-F]{12,64})")


@dataclass
class ArtifactStatus:
    name: str
    state: str  # "IN-SYNC" | "STALE" | "MISSING" | "PARTIAL"
    path: str
    detail: str
    recorded_sha256: str = ""


@dataclass
class BookStatusReport:
    book_title: str
    book_slug: str
    book_root: str
    manuscript_sha256: str
    chapter_count: int
    total_cjk_chars: int
    cover_sha256: str = ""
    items: list[ArtifactStatus] = field(default_factory=list)

    @property
    def has_stale(self) -> bool:
        return any(item.state == "STALE" for item in self.items)

    def to_dict(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "has_stale": self.has_stale,
        }


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha_matches(live_sha: str, recorded_sha: str) -> bool:
    if not recorded_sha:
        return False
    return live_sha.startswith(recorded_sha) or recorded_sha.startswith(live_sha)


def _extract_html_sha(html_text: str) -> str:
    m = HTML_META_SHA_RE.search(html_text)
    if m:
        return m.group(1).lower()
    m_footer = HTML_FOOTER_SHA_RE.search(html_text)
    if m_footer:
        return m_footer.group(1).lower()
    return ""


def _rel_display(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def inspect_book_status(
    book_dir: Path,
    *,
    site_root: Path | None = None,
) -> BookStatusReport:
    book_dir = book_dir.resolve()
    cfg = load_book_config(book_dir)
    book = assemble_book(cfg)
    live_sha = book.manuscript_sha256
    live_cover_sha = compute_cover_sha256(cfg)
    newest_chapter_mtime = max(ch.abs_path.stat().st_mtime for ch in book.chapters)

    items: list[ArtifactStatus] = []

    # 1. Preflight report
    preflight_path = cfg.build_dir / "preflight-report.json"
    preflight_sha = ""
    if preflight_path.is_file():
        pf = json.loads(preflight_path.read_text(encoding="utf-8"))
        preflight_sha = str(pf.get("manuscript_sha256", ""))
        gen_at = str(pf.get("generated_at", ""))
        state = "IN-SYNC" if _sha_matches(live_sha, preflight_sha) else "STALE"
        detail = f"sha={preflight_sha[:12] or 'N/A'} · 构建于 {gen_at or '未知'}"
        items.append(
            ArtifactStatus(
                name="preflight",
                state=state,
                path=_rel_display(preflight_path, cfg.root),
                detail=detail,
                recorded_sha256=preflight_sha,
            )
        )
    else:
        items.append(
            ArtifactStatus(
                name="preflight",
                state="MISSING",
                path=_rel_display(preflight_path, cfg.root),
                detail="尚未运行 check 或 build",
            )
        )

    # 1b. Cover metadata (progressive disclosure: only shown when cover-meta.json exists)
    cover_meta_path = cfg.build_dir / "_cover" / "cover-meta.json"
    if cover_meta_path.is_file():
        try:
            cm = json.loads(cover_meta_path.read_text(encoding="utf-8"))
            rec_cover_sha = str(cm.get("cover_sha256", ""))
            cover_fresh = _sha_matches(live_cover_sha, rec_cover_sha)
            size_desc = f"{cm.get('width', '?')}×{cm.get('height', '?')} {cm.get('color_mode', '')}".strip()
            items.append(
                ArtifactStatus(
                    name="cover",
                    state="IN-SYNC" if cover_fresh else "STALE",
                    path=_rel_display(cover_meta_path, cfg.root),
                    detail=(
                        f"{size_desc} · cover_sha={rec_cover_sha[:12] or 'N/A'}"
                        + ("" if cover_fresh else "（封面配置或底图已变更，需重建）")
                    ),
                    recorded_sha256=rec_cover_sha,
                )
            )
        except Exception:
            pass

    # 2. PDF
    pdf_path = cfg.build_dir / f"{cfg.slug}-{cfg.paper}.pdf"
    if pdf_path.is_file():
        try:
            pages = len(PdfReader(str(pdf_path)).pages)
            page_desc = f"{pages} 页"
        except Exception as exc:  # pragma: no cover - defensive
            page_desc = f"读取失败({exc})"

        if preflight_sha:
            pdf_fresh = _sha_matches(live_sha, preflight_sha) and pdf_path.stat().st_mtime >= newest_chapter_mtime - 1.0
        else:
            pdf_fresh = pdf_path.stat().st_mtime >= newest_chapter_mtime
        items.append(
            ArtifactStatus(
                name="pdf",
                state="IN-SYNC" if pdf_fresh else "STALE",
                path=_rel_display(pdf_path, cfg.root),
                detail=f"{page_desc} · {'已对齐最新手稿' if pdf_fresh else '落后于最新手稿，需重新构建'}",
                recorded_sha256=preflight_sha,
            )
        )
    else:
        items.append(
            ArtifactStatus(
                name="pdf",
                state="MISSING",
                path=_rel_display(pdf_path, cfg.root),
                detail="尚未构建 PDF",
            )
        )

    # 2b. Print Cover Wrap (checks both manuscript_sha256 and cover_sha256)
    wrap_path = cfg.build_dir / f"{cfg.slug}-{cfg.paper}-wrap.pdf"
    if wrap_path.is_file():
        wrap_meta_path = cfg.build_dir / "_cover_wrap" / "wrap-meta.json"
        wrap_sha = ""
        wrap_cover_sha = ""
        spine_desc = ""
        if wrap_meta_path.is_file():
            try:
                wm = json.loads(wrap_meta_path.read_text(encoding="utf-8"))
                wrap_sha = str(wm.get("manuscript_sha256", ""))
                wrap_cover_sha = str(wm.get("cover_sha256", ""))
                if wm.get("spine_mm") is not None:
                    spine_desc = f"书脊 {wm['spine_mm']}mm · "
            except Exception:
                pass

        ref_sha = wrap_sha or preflight_sha
        if ref_sha:
            ms_fresh = _sha_matches(live_sha, ref_sha) and wrap_path.stat().st_mtime >= newest_chapter_mtime - 1.0
        else:
            ms_fresh = wrap_path.stat().st_mtime >= newest_chapter_mtime
        cov_fresh = _sha_matches(live_cover_sha, wrap_cover_sha) if wrap_cover_sha else True
        wrap_fresh = ms_fresh and cov_fresh

        if wrap_fresh:
            wrap_detail = f"{spine_desc}已对齐最新手稿与封面"
        elif not cov_fresh:
            wrap_detail = f"{spine_desc}封面配置/底图已变更（cover_sha 漂移），需重新生成通封"
        else:
            wrap_detail = f"{spine_desc}落后于最新手稿，需重新生成通封"

        items.append(
            ArtifactStatus(
                name="cover-wrap",
                state="IN-SYNC" if wrap_fresh else "STALE",
                path=_rel_display(wrap_path, cfg.root),
                detail=wrap_detail,
                recorded_sha256=ref_sha,
            )
        )

    # 3. EPUB
    epub_path = cfg.build_dir / f"{cfg.slug}.epub"
    if epub_path.is_file():
        size_kb = epub_path.stat().st_size / 1024
        if preflight_sha:
            epub_fresh = _sha_matches(live_sha, preflight_sha) and epub_path.stat().st_mtime >= newest_chapter_mtime - 1.0
        else:
            epub_fresh = epub_path.stat().st_mtime >= newest_chapter_mtime
        items.append(
            ArtifactStatus(
                name="epub",
                state="IN-SYNC" if epub_fresh else "STALE",
                path=_rel_display(epub_path, cfg.root),
                detail=f"{size_kb:.1f} KB · {'已对齐最新手稿' if epub_fresh else '落后于最新手稿，需重新构建'}",
                recorded_sha256=preflight_sha,
            )
        )
    else:
        items.append(
            ArtifactStatus(
                name="epub",
                state="MISSING",
                path=_rel_display(epub_path, cfg.root),
                detail="尚未构建 EPUB",
            )
        )

    # 4a. Web standalone HTML
    standalone_path = cfg.build_dir / "web" / "standalone" / "index.html"
    if standalone_path.is_file():
        html_sha = _extract_html_sha(standalone_path.read_text(encoding="utf-8"))
        matched = _sha_matches(live_sha, html_sha)
        items.append(
            ArtifactStatus(
                name="web:standalone",
                state="IN-SYNC" if matched else "STALE",
                path=_rel_display(standalone_path, cfg.root),
                detail=f"sha={html_sha[:12] or 'N/A'}",
                recorded_sha256=html_sha,
            )
        )
    else:
        items.append(
            ArtifactStatus(
                name="web:standalone",
                state="MISSING",
                path=_rel_display(standalone_path, cfg.root),
                detail="尚未构建单页阅读器",
            )
        )

    # 4b. Web huanghao bundle (checks both manuscript_sha256 and cover_sha256)
    hh_manifest_path = cfg.build_dir / "web" / "huanghao" / "manifest.json"
    hh_md_path = cfg.build_dir / "web" / "huanghao" / f"{cfg.slug}.md"
    hh_sha = ""
    if hh_manifest_path.is_file():
        hh = json.loads(hh_manifest_path.read_text(encoding="utf-8"))
        hh_sha = str(hh.get("manuscript_sha256", ""))
        hh_cover_sha = str(hh.get("cover_sha256", ""))
        ms_ok = _sha_matches(live_sha, hh_sha)
        cov_ok = _sha_matches(live_cover_sha, hh_cover_sha) if hh_cover_sha else True
        matched = ms_ok and cov_ok
        detail = f"sha={hh_sha[:12] or 'N/A'}"
        if hh_cover_sha:
            detail += f" · cover={hh_cover_sha[:12]}"
            if not cov_ok:
                detail += "（封面已漂移）"
        items.append(
            ArtifactStatus(
                name="web:huanghao",
                state="IN-SYNC" if matched else "STALE",
                path=_rel_display(hh_manifest_path, cfg.root),
                detail=detail,
                recorded_sha256=hh_sha,
            )
        )
    else:
        items.append(
            ArtifactStatus(
                name="web:huanghao",
                state="MISSING",
                path=_rel_display(hh_manifest_path, cfg.root),
                detail="尚未构建 huanghao 站点包",
            )
        )

    # 5. Audio manifest + wav / m4b progress
    audio_manifest_path = cfg.build_dir / "audio" / "audio-manifest.json"
    if audio_manifest_path.is_file():
        am = json.loads(audio_manifest_path.read_text(encoding="utf-8"))
        audio_sha = str(am.get("manuscript_sha256", ""))
        chapters_meta = am.get("chapters") or []
        wav_dir = cfg.build_dir / "audio" / "wav"
        wav_done = sum(
            1
            for ch in chapters_meta
            if (wav_dir / f"{Path(ch['script_file']).stem}.wav").is_file()
        )
        m4b_path = cfg.build_dir / f"{cfg.slug}.m4b"
        m4b_desc = "m4b 已封装" if m4b_path.is_file() else "m4b 未封装"

        if not _sha_matches(live_sha, audio_sha):
            audio_state = "STALE"
        elif wav_done == len(chapters_meta) and m4b_path.is_file():
            audio_state = "IN-SYNC"
        else:
            audio_state = "PARTIAL"

        items.append(
            ArtifactStatus(
                name="audio",
                state=audio_state,
                path=_rel_display(audio_manifest_path, cfg.root),
                detail=f"sha={audio_sha[:12] or 'N/A'} · wav {wav_done}/{len(chapters_meta)} · {m4b_desc}",
                recorded_sha256=audio_sha,
            )
        )
    else:
        items.append(
            ArtifactStatus(
                name="audio",
                state="MISSING",
                path=_rel_display(audio_manifest_path, cfg.root),
                detail="未启用或尚未构建 audio-script",
            )
        )

    # 6. Optional site sync alignment
    if site_root is not None:
        resolved_site = site_root.resolve()
        target_md = resolved_site / "content" / "library" / f"{cfg.slug}.md"
        if not hh_md_path.is_file():
            items.append(
                ArtifactStatus(
                    name="site-sync",
                    state="MISSING",
                    path=str(target_md),
                    detail="本地缺少 build/web/huanghao/<slug>.md，无法比对",
                )
            )
        elif not target_md.is_file():
            items.append(
                ArtifactStatus(
                    name="site-sync",
                    state="MISSING",
                    path=str(target_md),
                    detail="主站目录尚未同步该书文件",
                )
            )
        else:
            src_file_sha = _file_sha256(hh_md_path)
            tgt_file_sha = _file_sha256(target_md)
            bundle_fresh = _sha_matches(live_sha, hh_sha)
            if src_file_sha == tgt_file_sha and bundle_fresh:
                site_state = "IN-SYNC"
                site_detail = f"file_sha={tgt_file_sha[:12]}（与主站一致）"
            elif src_file_sha == tgt_file_sha and not bundle_fresh:
                site_state = "STALE"
                site_detail = f"file_sha={tgt_file_sha[:12]}（与当前手稿脱节，需先重建再同步）"
            else:
                site_state = "STALE"
                site_detail = f"主站={tgt_file_sha[:12]} != 构建={src_file_sha[:12]}"
            items.append(
                ArtifactStatus(
                    name="site-sync",
                    state=site_state,
                    path=str(target_md),
                    detail=site_detail,
                    recorded_sha256=tgt_file_sha,
                )
            )

    return BookStatusReport(
        book_title=cfg.title,
        book_slug=cfg.slug,
        book_root=str(cfg.root),
        manuscript_sha256=live_sha,
        cover_sha256=live_cover_sha,
        chapter_count=len(book.chapters),
        total_cjk_chars=book.total_cjk_chars,
        items=items,
    )


def render_status_table(report: BookStatusReport) -> str:
    lines = [
        f"Inkpress 多端指纹状态 · 《{report.book_title}》({report.book_slug})",
        (
            f"当前源稿 SHA-256：{report.manuscript_sha256[:16]} · "
            f"封面指纹：{report.cover_sha256[:16]}（{report.chapter_count} 章 · {report.total_cjk_chars:,} 中文字）"
        ),
        "-" * 92,
        f"{'产物':<16} | {'状态':<9} | {'路径':<32} | 说明",
        "-" * 92,
    ]
    for item in report.items:
        lines.append(f"{item.name:<16} | {item.state:<9} | {item.path:<32} | {item.detail}")
    lines.append("-" * 92)
    summary = (
        "存在过期产物（STALE），建议重新运行 inkpress build / cover-wrap / sync-site"
        if report.has_stale
        else "全部已构建产物均与当前手稿和封面配置对齐"
    )
    lines.append(f"总览：{summary}")
    return "\n".join(lines)
