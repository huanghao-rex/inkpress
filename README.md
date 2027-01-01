# Inkpress · 墨印

> **Single-source Markdown → Print-ready Chinese PDF (Typst) + Print Cover Wrap + EPUB 3 (Pandoc + EPUBCheck) + Static Web Book + Audiobook (.m4b) + Preflight Quality Gate.**  
> 从干净的 Markdown 书稿仓库出发，一条命令输出多端出版成品、印刷通封与出版前体检报告。

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

## 为什么做 Inkpress（墨印）？

写一本严肃非虚构书或开源书时，最消耗精力的往往不是写作，而是把同一份 Markdown 变成多套体面的成品：

1. **印刷级 PDF & 印刷通封（v0.4–v0.5）**：中文字体真实多字重（告别发糊伪粗体）、A5 / 6×9 / B6 纸型、奇偶镜像装订边距、跑动页眉、精确目录页码、全链路 SIL OFL 1.1 开源字体完整嵌入；支持可选满出血 PDF 封面页（`pdf_cover: true`）与一键生成带精确书脊、四边出血、裁切线、折痕线与封底 ISBN 留白框的印刷通封 PDF（`inkpress cover-wrap`）。
2. **出版级矢量封面系统（v0.4–v0.5）**：内置三套 Typst 矢量封面风格（`editorial` 出版明体 / `swiss-grid` 瑞士网格 / `bold-nonfiction` 大字报非虚构），自动生成 1600×2400px 2:3 竖版封面并全端复用于 EPUB、Web 单页阅读器、PDF 与印刷通封；无 Typst 环境时优雅回退至 Pillow 封面。
3. **标准 EPUB 3**：干净语义、深浅色自适应、通过 **EPUBCheck 0 Error** 校验，直接可进 Apple Books / Kindle / 微信读书；可选通过 `inkpress[webfonts]` 按书子集化内嵌字体。
4. **静态网页书**：既支持直连个人站（如 `huanghao.ink` 的 `content/library/<slug>.md` + `manifest.json` 协议），也支持生成零外部依赖的单页静态阅读器（纸白 / 护眼 / 夜间模式 + 封面书影展示 + 快捷键 `/` 全文搜索与按章分组高亮）；可选自动生成单书 WOFF2 子集与 `@font-face`。
5. **出版前门禁（Preflight Gate）**：自动拦截未决占位符（`[TBD]` / `[待核实]`）、提示过冲词、核查本地图片与相对链接、核查 `evidence/` 源卡引文一致性、校验全书术语一致性（`checks/glossary.yaml`）、出版结构（标题跳级 / 空章节 / 孤立脚注）、自定义封面分辨率与宽高比硬门禁（`checks.cover`），以及 PDF 字体正向白名单校验（`PDF-FONT-ALLOWLIST`）。
6. **出版级有声书封装**：支持 `checks/pronunciation.yaml` 口播发音映射、按章 SHA-256 断点续跑，以及 `ffmpeg` 单文件 `.m4b` 响度归一化与毫秒级章节书签封装。

**依赖极轻**：无需 4GB+ 的 TeXLive，无需 300MB+ 的 Headless Chromium。只要 `typst` + `pandoc` + 一条 `inkpress fonts sync` 拉取的开源字体缓存，冷启动不到 0.2 秒，整本书秒级编译。

---

## 快速上手（5 分钟出书）

### 1. 安装轻量工具链（macOS）

```bash
brew install typst pandoc
# 可选：安装官方 W3C EPUBCheck（未安装时本地自动回退免 Java 的 epubcheck-ts，CI 强制跑官方版）
brew install epubcheck
# 可选：仅在封装单文件 .m4b 有声书时需要
brew install ffmpeg
```

> 无需再通过 Homebrew 手动安装系统字体；开源字体统一由 `inkpress fonts sync --preset <name>` 按需拉取并做 SHA-256 校验缓存至 `~/.cache/inkpress/fonts`。

### 2. 安装并同步开源字体预设

```bash
git clone https://github.com/huanghao-rex/inkpress.git
cd inkpress
uv sync

# 按需同步开源字体预设（零字体二进制入 Git，仅拉取当前预设所需文件）
uv run inkpress fonts sync --preset editorial-classic

# 可选：启用 Web WOFF2 / EPUB 子集化内嵌（不安装时核心构建零影响、优雅降级）
# uv sync --extra webfonts

# 检查本机排版、字体预设与校验环境
uv run inkpress doctor

# 试跑内置示例书
uv run inkpress build examples/minimal-book

# 或试跑《先到现场》试验田
uv run inkpress build examples/xian-dao-xian-chang
```

### 3. 创建、构建、生成印刷通封与核对指纹

```bash
# 从零初始化一本新书
uv run inkpress init my-book --title "我的第一本开源书" --author "你的名字"

# 或把已有的单文件 Markdown 书稿按一级标题一键拆成标准项目
uv run inkpress import existing-book.md my-book --author "你的名字" --site-base-url "https://www.huanghao.ink"

# 或从 open-books 的 books-manifest.json 批量导入所有已发布公开书
uv run inkpress import-manifest /path/to/open-books/books-manifest.json --out-root ./books-workspace

uv run inkpress check my-book
uv run inkpress build my-book --theme editorial-a5 --font-preset editorial-classic --paper a5 --cover-style editorial --targets pdf,epub,web,audio,cover-wrap

# 单独生成或调优印刷通封 PDF（自动读取内文 PDF 页数计算书脊，也可用 --pages 手动指定）
uv run inkpress cover-wrap my-book --paper-gsm 80 --bleed-mm 3.0 --cover-style bold-nonfiction

# 核对当前手稿与 PDF / Cover Wrap / EPUB / Web / Audio / 主站文件的 SHA-256 指纹对齐状态
uv run inkpress status my-book --site-root /path/to/website
# 接入 CI：若存在过期产物（STALE）则返回退出码 1
uv run inkpress status my-book --site-root /path/to/website --fail-on-stale

# 将构建产物同步至个人主站（先 --dry-run 预检）
uv run inkpress sync-site my-book --site-root /path/to/website --dry-run
```

---

## v0.5 封面合成、开源字体预设与可选 WebFonts

### 1. 两阶段真实字体封面合成（`book.yaml`）

```yaml
cover_artwork: "assets/cover-artwork.png"   # 纯无字插画/摄影底图；开启两阶段真实字体合成
cover_title_lines: ["先到", "现场"]          # 手动断行（Preflight 自动核验与 title 字符一致）
cover_scrim: "auto"                         # auto（Pillow 亮度采样 >= 4.5:1）| light | dark | none
series: "practice"                          # learning | admissions | practice | decisions（自动注入系列强调色）
binding: "paperback"                        # paperback（平装）| hardcover（硬壳精装，要求 >= 72 页）
cover_pattern: "architectural-grid"         # none | series-motif | architectural-grid | seal-frame
spine_orientation: "auto"                   # auto（中文自动 GB/T 11668 正立竖排，英文 90°）| zh-upright | western-90
```

构建后在 `build/_cover/` 自动产出：
- `cover.png`（严格归一化为 `1600×2400` 纯 RGB 无 Alpha）与轻量 `cover.webp`；
- `share.png` / `share.webp`（`1200×630` 出版级社媒横卡，左书影 + 右主副标题与系列徽章）；
- `contact-sheet.png`（四合一视觉验收联系表：正面大图、缩略图可读性、1200×630 社媒横卡、书脊/通封预检参数卡）；
- `cover-meta.json`（记录 `cover_sha256`，任一封面字段或底图字节变动时 `inkpress status` 立即标黄 `STALE`）。

### 2. 中文正立竖排书脊、硬壳精装与印前硬门禁（`inkpress cover-wrap`）

```bash
# 平装（默认，中文自动正立竖排书脊）
uv run inkpress cover-wrap my-book --paper-gsm 80 --bleed-mm 3.0

# 精装硬壳（Case Laminate：15mm 包边 + 灰板外扩 + 4.8mm 板厚 + 10mm 书沟，内文 < 72 页直接硬拦截）
uv run inkpress cover-wrap my-book --binding hardcover --pages 180
```

通封生成后自动执行三项印前验收：
1. `pypdf` 核验输出 PDF 严格为 1 页且 `MediaBox` 宽/高与理论毫米尺寸误差 `≤ ±0.3mm`；
2. 封底长文案与右下角 ISBN 条码安全区碰撞检测（`WRAP-BARCODE-OVERLAP`）；
3. 封面底图按目标面板毫米尺寸折算有效印刷分辨率低于 `300 DPI` 时告警（`WRAP-LOW-DPI`）。

### 3. 离线开源字体管理（`inkpress fonts`）

仓库内置单源 19 项 **SIL OFL 1.1** 字体清单（零字体二进制入 Git，全部 64 位 SHA-256 锁定），并在 `src/inkpress/licenses/` 随包附带 8 份官方 `OFL.txt` 许可文本。内置三套开箱出版预设：

| 预设名 (`font_preset`) | 适用题材与默认主题 | 字体搭配 |
| --- | --- | --- |
| `editorial-classic` | 非虚构经典（`editorial-a5` 默认） | `Noto Serif CJK SC` + `Source Serif 4`（含真 Italic）+ `LXGW WenKai Lite` + `Inter` + `JetBrains Mono` + `Cormorant Garamond` |
| `literary-warm` | 温润文学（楷正宋引） | `LXGW WenKai Lite` 正文 + `Zhuque Fangsong` 扉页/主标 + `Noto Serif CJK SC` 引语 |
| `modern-tech` | 现代科技（`clean-sans` 默认） | `Noto Sans CJK SC` + `Inter` + `JetBrains Mono` + `Smiley Sans`（得意黑，仅限封面主标，不进入正文栈） |

在 `book.yaml` 中配置字体预设与可选子集化内嵌：

```yaml
font_preset: "editorial-classic"  # editorial-classic | literary-warm | modern-tech
web_embed_fonts: false            # 设为 true 时为单页静态阅读器生成单书 WOFF2 子集与 @font-face
epub_embed_fonts: "none"          # none | accent（仅标题/强调/代码）| full（全书子集）
```

常用字体管理命令：

```bash
# 查看当前预设的 3 层离线字体解析状态（项目 fonts/ -> ~/.cache/inkpress/fonts -> 校验结果；零网络请求）
uv run inkpress fonts status --preset editorial-classic

# 显式同步指定预设的 SIL OFL 1.1 字体到本地缓存（含 SFNT 文件头 + SHA-256 锁定校验与原子落盘）
uv run inkpress fonts sync --preset editorial-classic
uv run inkpress fonts sync --preset literary-warm
uv run inkpress fonts sync --preset modern-tech
```

**编译硬隔离与正向白名单门禁**：
- `inkpress build` 与 `inkpress cover-wrap` 默认对 Typst 附加 `--ignore-system-fonts`，并通过 `--font-path` 仅注入已校验的本地开源字体目录，彻底切断 macOS/Windows 闭源系统字体渗入；
- `postflight.py` 强制执行 `PDF-FONT-ALLOWLIST` 正向白名单校验，任何未登记字体均直接报 `ERROR [PDF-FONT-UNVERIFIED]`。

**可选依赖 `inkpress[webfonts]`（`fonttools` + `brotli`）实测参考**（以《先到现场》为例）：
- 安装方式：`uv sync --extra webfonts`（核心安装保持零重依赖；未安装时 PDF/EPUB/Web 构建不受影响并优雅降级）；
- `web_embed_fonts: true`：自动生成 15 个单书 WOFF2 子集（总计 **1.75 MB**，相对 95 MB 完整缓存缩小 98%+，例如 `NotoSerifCJKsc-Regular.woff2` 仅 `352.9 KB`、`LXGWWenKaiLite-Regular.woff2` 仅 `201.3 KB`），复制 6 份 `OFL.txt` 至 `assets/fonts/licenses/`，并注入 `font-display: swap` 的 `@font-face`；
- `epub_embed_fonts: accent`：产出 **1.14 MB** 含 6 个强调/标题/代码子集字体的 EPUB 3，自动写入 `EPUB/licenses/*-OFL.txt` 与 `META-INF/com.apple.ibooks.display-options.xml`，通过 **EPUBCheck 0 Error** 校验。

### 4. 主站封面与社媒图协同同步（`inkpress sync-site --with-covers`）

```bash
# 预检同步正文 Markdown + 自动解析 lib/library.ts 中带缓存破坏后缀的 coverImage / shareImage 路径
uv run inkpress sync-site my-book --site-root /path/to/website --with-covers --dry-run

# 确认无误后正式写入
uv run inkpress sync-site my-book --site-root /path/to/website --with-covers
```

---

## v0.4 进阶配置（放文件即生效，不放即静默）

### 1. 出版级封面与满出血 PDF 封面（`book.yaml`）

```yaml
cover_style: "editorial"           # editorial（出版明体）| swiss-grid（瑞士网格）| bold-nonfiction（大字报非虚构）
cover_tagline: "一本从干净 Markdown 出发的实战指南"  # 可选：腰封 / 封面标语
pdf_cover: false                   # 默认 false（纯印刷内文）；设为 true 可在 PDF 扉页前插入满出血封面页
# cover: "assets/custom-cover.png" # 可选：指定自定义封面时自动触发分辨率（≥1000x1500）与竖版宽高比（0.55–0.85）门禁
```

### 2. 印刷通封（Cover Wrap）书脊换算规则

`inkpress cover-wrap` 默认读取 `build/<slug>-<paper>.pdf` 的实际总页数（或通过 `--pages` 手动指定），按公式 `max(3.0, round((pages / 2) * caliper + 0.5, 2))` 精确计算书脊宽度（内置 `70g→0.09mm`、`80g→0.10mm`、`100g→0.125mm`、`120g→0.15mm`），并输出 `build/<slug>-<paper>-wrap.pdf`：
- 当书脊宽度 `< 6.0mm` 时自动隐藏书脊竖排文字，避免薄书窄脊溢墨。
- 裁切线与折痕线严格置于出血区外缘，不侵入成品画面；封底右下角预留 ISBN / 开源版源稿指纹留白框。

### 3. 全书术语一致性门禁（`checks/glossary.yaml`）

```yaml
terms:
  - canonical: "现场交付工程师"
    aliases: ["前线部署工程师", "一线部署工程师"]
    allow_in_quotes: true   # 默认 true：忽略中文「」『』“”与英文 "" 内的引用
```

支持行内注释豁免 `<!-- inkpress:allow-term -->`。未提供该文件时静默跳过。出版结构体检（标题跳级、空章节、孤立脚注）与自定义封面体检默认开启，可在 `book.yaml -> checks` 下按需开关。

### 4. 有声书口播映射、断点续跑与 `.m4b` 封装

在书稿目录下可选新增 `checks/pronunciation.yaml`（仅作用于口播清洗，绝不修改原书 Markdown）：

```yaml
builtin_normalize: true     # 默认开启：日期 2026-12-28 -> 2026年12月28日、v1.5 -> v1点5
replacements:
  "FDE": "前线部署工程师"
  "v1.5": "一点五版"
regex_replacements:
  - pattern: "\\bAPI\\b"
    replacement: "接口"
```

构建后在 `build/audio/` 生成两个可执行脚本：
- `bash build/audio/run_qwen3_tts.sh`：按章对比 `.sha256` 侧车缓存实现断点续跑（支持 `--dry-run` / `--force`）。
- `bash build/audio/package_m4b.sh`：执行 `loudnorm` 响度归一化、添加章前 `0.8s` / 章尾 `1.8s` 静音缓冲、写入 `FFMETADATA1` 毫秒级章节书签并内嵌封面，输出 `build/<slug>.m4b`（支持 `--dry-run`）。

---

## 标准书稿目录规范

```text
my-book/
├── book.yaml          # 书名、作者、版本、纸型、主题、字体预设、封面风格、目标格式、门禁开关
├── chapters/          # 唯一内容真源（纯干净 Markdown）
│   ├── 00-preface.md
│   └── 01-chapter.md
├── assets/            # 封面与插图（无自定义封面时自动生成出版级矢量封面）
├── evidence/          # [可选] 严肃非虚构源卡或 references.bib
├── themes/            # [可选] 自定义装帧主题（覆盖内置主题）
├── checks/            # [可选] forbidden.txt / glossary.yaml / pronunciation.yaml
└── build/             # 派生构建产物（PDF / Cover Wrap / EPUB / Web / Audio / .m4b / preflight-report.md）
```

---

## 内置主题与扩展槽位

- **内置排版主题**：
  - `editorial-a5`（默认，对应 `editorial-classic` 预设）：出版明体纸书风（思源宋体 + Source Serif 4 + 霞鹜文楷引文 + 奇偶镜像边距 + 三线表格）。
  - `clean-sans`（对应 `modern-tech` 预设）：现代非虚构清爽无衬线风（Noto Sans CJK SC + Inter + JetBrains Mono）。
- **内置矢量封面风格**：
  - `editorial`（默认）、`swiss-grid`、`bold-nonfiction`。
- **内置与扩展插件（`book.yaml -> plugins`）**：
  - `audio-script`（内置可用）：口播发音映射 + 按章 SHA-256 断点续跑 + `.m4b` 单文件章节有声书封装。
  - `vrain-classic`（外部插件槽位）：古籍刻本直排彩蛋版（对接 MIT 许可的 `vRain`）。

---

## GitHub Actions 一键自动化出版

仓库内置 [`.github/workflows/release-book.yml`](.github/workflows/release-book.yml)，已移除 `apt-get install fonts-noto-cjk`，改为通过 `actions/cache@v4` 缓存 `~/.cache/inkpress/fonts` 并按书目预设执行 `inkpress fonts sync --preset`。推送 `v*` 标签即可在 `ubuntu-latest` 云端自动完成：安装 Typst + Pandoc + 官方 EPUBCheck → 同步校验开源字体 → 跑全套门禁与 `PDF-FONT-ALLOWLIST` → 输出 PDF / EPUB / Web 并上传构建产物（commit `b9ac3e8` 实测全绿耗时 1 分 38 秒）。

---

## License

MIT License © 2027 黄昊 Rex ([huanghao.ink](https://huanghao.ink))
