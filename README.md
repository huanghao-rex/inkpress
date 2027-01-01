# Inkpress · 墨印

> **Single-source Markdown → Print-ready Chinese PDF (Typst) + EPUB 3 (Pandoc + EPUBCheck) + Static Web Book + Preflight Quality Gate.**  
> 从干净的 Markdown 书稿仓库出发，一条命令输出多端出版成品与出版前体检报告。

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

## 为什么做 Inkpress（墨印）？

写一本严肃非虚构书或开源书时，最消耗精力的往往不是写作，而是把同一份 Markdown 变成三套体面的成品：

1. **印刷级 PDF**：中文字体真实多字重（告别发糊伪粗体）、A5 / 6×9 / B6 纸型、奇偶镜像装订边距、跑动页眉、精确目录页码、字体完整嵌入。
2. **标准 EPUB 3**：干净语义、深浅色自适应、通过 **EPUBCheck 0 Error** 校验，直接可进 Apple Books / Kindle / 微信读书。
3. **静态网页书**：既支持直连个人站（如 `huanghao.ink` 的 `content/library/<slug>.md` + `manifest.json` 协议），也支持生成零外部依赖的单页静态阅读器（纸白 / 护眼 / 夜间模式）。
4. **出版前门禁（Preflight Gate）**：自动拦截未决占位符（`[TBD]` / `[待核实]`）、提示过冲词、核查本地图片与相对链接、核查 `evidence/` 源卡引文一致性、校验 PDF 字体嵌入与 EPUBCheck 合规性，并输出 `build/preflight-report.md`。

**依赖极轻**：无需 4GB+ 的 TeXLive，无需 300MB+ 的 Headless Chromium。只要 `typst` + `pandoc` + 开源中文字体（思源宋体 / 霞鹜文楷），冷启动不到 0.2 秒，整本书秒级编译。

---

## 快速上手（5 分钟出书）

### 1. 安装轻量工具链（macOS）

```bash
brew install typst pandoc
brew install --cask font-noto-serif-cjk-sc font-lxgw-wenkai
# 可选：安装官方 W3C EPUBCheck（未安装时本地自动回退免 Java 的 epubcheck-ts，CI 强制跑官方版）
brew install epubcheck
```

### 2. 安装并运行 Inkpress

```bash
git clone https://github.com/huanghao-rex/inkpress.git
cd inkpress
uv sync

# 检查本机排版与校验环境
uv run inkpress doctor

# 试跑内置示例书
uv run inkpress build examples/minimal-book

# 或试跑《先到现场》试验田
uv run inkpress build examples/xian-dao-xian-chang
```

### 3. 创建或导入你自己的书

```bash
# 从零初始化一本新书
uv run inkpress init my-book --title "我的第一本开源书" --author "你的名字"

# 或把已有的单文件 Markdown 书稿按一级标题一键拆成标准项目
uv run inkpress import existing-book.md my-book --author "你的名字" --site-base-url "https://www.huanghao.ink"

# 或从 open-books 的 books-manifest.json 批量导入所有已发布公开书
uv run inkpress import-manifest /path/to/open-books/books-manifest.json --out-root ./books-workspace

uv run inkpress check my-book
uv run inkpress build my-book --theme editorial-a5 --paper a5 --targets pdf,epub,web,audio

# 将构建产物同步至个人主站（先 --dry-run 预检）
uv run inkpress sync-site my-book --site-root /path/to/website --dry-run
```

---

## 标准书稿目录规范

```text
my-book/
├── book.yaml          # 书名、作者、版本、纸型、主题、目标格式、门禁开关
├── chapters/          # 唯一内容真源（纯干净 Markdown）
│   ├── 00-preface.md
│   └── 01-chapter.md
├── assets/            # 封面与插图（无封面时自动生成极简排版封面）
├── evidence/          # [可选] 严肃非虚构源卡或 references.bib
├── themes/            # [可选] 自定义装帧主题（覆盖内置主题）
├── checks/            # [可选] forbidden.txt 自定义禁用词表
└── build/             # 派生构建产物（PDF / EPUB / Web / preflight-report.md）
```

---

## 内置主题与扩展槽位

- **内置主题**：
  - `editorial-a5`（默认）：出版明体纸书风（思源宋体 + 霞鹜文楷引文 + 奇偶镜像边距 + 三线表格）。
  - `clean-sans`：现代非虚构清爽无衬线风。
- **内置与扩展插件（`book.yaml -> plugins`）**：
  - `audio-script`（**v0.2 内置可用**）：有声书分镜与 TTS 纯净切分导出，自动清洗代码块与表格，生成分章口播稿、`audio-manifest.json` 及 `Qwen3-TTS-MLX` 批量合成脚本。
  - `vrain-classic`（外部插件槽位）：古籍刻本直排彩蛋版（对接 MIT 许可的 `vRain`）。

---

## GitHub Actions 一键自动化出版

仓库内置 [`.github/workflows/release-book.yml`](.github/workflows/release-book.yml)，配置好后推送 `v*` 标签即可在云端自动完成：安装 Typst + Pandoc + 思源宋体 + 官方 EPUBCheck → 跑全套门禁 → 输出 PDF / EPUB / Web 并上传构建产物。

---

## License

MIT License © 2027 黄昊 Rex ([huanghao.ink](https://huanghao.ink))
