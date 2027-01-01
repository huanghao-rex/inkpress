"""Preflight and postflight quality gate data structures and report renderer."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class CheckItem:
    level: str  # "PASS" | "INFO" | "WARN" | "ERROR"
    code: str
    message: str
    location: str = ""


@dataclass
class PreflightReport:
    book_title: str
    book_slug: str
    manuscript_sha256: str
    chapter_count: int
    total_cjk_chars: int
    total_latin_words: int
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    items: list[CheckItem] = field(default_factory=list)
    artifacts: dict[str, Any] = field(default_factory=dict)

    def add(self, level: str, code: str, message: str, location: str = "") -> None:
        self.items.append(CheckItem(level=level, code=code, message=message, location=location))

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.items if i.level == "ERROR")

    @property
    def warn_count(self) -> int:
        return sum(1 for i in self.items if i.level == "WARN")

    @property
    def passed(self) -> bool:
        return self.error_count == 0

    def to_markdown(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [
            f"# 出版前体检报告 · {self.book_title}",
            "",
            f"- **总判定**：`{status}`（错误 {self.error_count} / 警告 {self.warn_count}）",
            f"- **书目标识**：`{self.book_slug}`",
            f"- **源稿 SHA-256**：`{self.manuscript_sha256[:16]}`",
            f"- **体量统计**：{self.chapter_count} 章 · {self.total_cjk_chars:,} 中文字 · {self.total_latin_words:,} 西文/数字词",
            f"- **生成时间 (UTC)**：{self.generated_at}",
            "",
        ]
        if self.artifacts:
            lines.append("## 交付产物")
            lines.append("")
            for name, meta in self.artifacts.items():
                lines.append(f"- **{name}**：`{meta}`")
            lines.append("")

        lines.append("## 门禁明细")
        lines.append("")
        lines.append("| 级别 | 规则码 | 位置 | 说明 |")
        lines.append("|---|---|---|---|")
        for item in self.items:
            loc = f"`{item.location}`" if item.location else "—"
            msg = item.message.replace("|", "\\|")
            lines.append(f"| `{item.level}` | `{item.code}` | {loc} | {msg} |")
        lines.append("")
        return "\n".join(lines)

    def write(self, build_dir: Path) -> tuple[Path, Path]:
        build_dir.mkdir(parents=True, exist_ok=True)
        md_path = build_dir / "preflight-report.md"
        json_path = build_dir / "preflight-report.json"
        md_path.write_text(self.to_markdown(), encoding="utf-8")
        json_path.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return md_path, json_path
