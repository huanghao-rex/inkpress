"""Theme resolution and exporter utilities."""

from __future__ import annotations

from pathlib import Path

from inkpress.config import BookConfig

BUILTIN_THEMES_DIR = Path(__file__).resolve().parent.parent / "themes"


def resolve_theme_dir(config: BookConfig) -> Path:
    local_theme = config.root / "themes" / config.theme
    if local_theme.is_dir():
        return local_theme
    builtin = BUILTIN_THEMES_DIR / config.theme
    if builtin.is_dir():
        return builtin
    raise FileNotFoundError(
        f"未找到主题 `{config.theme}`（已检索 {local_theme} 与 {builtin}）"
    )
