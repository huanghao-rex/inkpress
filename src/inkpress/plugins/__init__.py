"""Plugin protocol and built-in v0.2 plugin registry."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from inkpress.assembler import AssembledBook
from inkpress.plugins.audio_script import AudioScriptPlugin


class TargetPlugin(Protocol):
    name: str
    description: str

    def build(self, book: AssembledBook, options: dict[str, Any] | bool | None = None) -> Path:
        ...


BUILTIN_PLUGINS: dict[str, TargetPlugin] = {
    "audio-script": AudioScriptPlugin(),
}

RESERVED_PLUGINS: dict[str, str] = {
    "vrain-classic": "古籍刻本直排彩蛋版（可选外部插件，调用 MIT 许可的 shanleiguang/vRain）",
    "audio-script": "有声书分镜与 TTS 纯净切分导出（内置插件，对接 Qwen3-TTS-MLX）",
}
