// Inkpress (墨印) — editorial-a5 print theme (MIT License)
// Clean Chinese non-fiction book typography for Typst 0.14+ / 0.15+
// Single-source 100% SIL OFL 1.1 typography via auto-generated `fonts.typ`

#import "fonts.typ": (
  serif-fonts,
  sans-fonts,
  kai-fonts,
  quote-fonts,
  mono-fonts,
  display-fonts,
  emph-latin-font,
  font-colophon,
  apply-bilingual-emph,
)

#let inkpress-book(
  title: "",
  subtitle: "",
  author: "",
  publisher: "",
  version: "",
  date: "",
  license: "",
  paper: "a5",
  pad-even-pages: true,
  cover-image: "",
  body,
) = {
  let page-dims = if paper == "6x9" {
    (width: 152.4mm, height: 228.6mm, inside: 22mm, outside: 16mm, top: 20mm, bottom: 20mm, size: 10pt)
  } else if paper == "b6" {
    (width: 128mm, height: 182mm, inside: 18mm, outside: 14mm, top: 17mm, bottom: 17mm, size: 9pt)
  } else {
    // Default A5 (148mm x 210mm)
    (width: 148mm, height: 210mm, inside: 21mm, outside: 15mm, top: 19mm, bottom: 19mm, size: 9.5pt)
  }

  set document(title: title, author: author)

  set text(
    font: serif-fonts,
    size: page-dims.size,
    lang: "zh",
    region: "cn",
    fill: rgb("#1C1B19"),
    cjk-latin-spacing: auto,
  )

  set par(
    first-line-indent: (amount: 2em, all: true),
    justify: true,
    leading: 0.78em,
    spacing: 0.82em,
  )

  // Real bold weight via Noto Serif CJK SC Bold / Source Serif 4 Bold (no faux-bold)
  show strong: set text(weight: "bold")
  // Bilingual emphasis: CJK renders in upright Kai (LXGW WenKai Lite); Latin runs render in true Italic
  show: apply-bilingual-emph

  // Optional full-bleed PDF front cover page before the title page
  if cover-image != "" {
    page(
      width: page-dims.width,
      height: page-dims.height,
      margin: 0pt,
      header: none,
      footer: none,
    )[
      #image(cover-image, width: 100%, height: 100%, fit: "cover")
    ]
  }

  // Title page (unnumbered)
  set page(
    width: page-dims.width,
    height: page-dims.height,
    margin: (
      inside: page-dims.inside,
      outside: page-dims.outside,
      top: page-dims.top,
      bottom: page-dims.bottom,
    ),
    header: none,
    footer: none,
  )

  // Cover / Half-Title Page
  v(2.6cm)
  block(width: 100%)[
    #set par(first-line-indent: 0pt)
    #line(length: 2.2cm, stroke: 1.5pt + rgb("#9E2A2B"))
    #v(0.8cm)
    #text(font: display-fonts, weight: "bold", size: 24pt, tracking: 0.04em)[#title]
    #if subtitle != "" [
      #v(0.45cm)
      #text(font: kai-fonts, size: 12pt, fill: rgb("#4A4742"))[#subtitle]
    ]
    #v(2.4cm)
    #text(font: sans-fonts, size: 10.5pt, fill: rgb("#2F2D2A"))[#author 著]
  ]
  v(1fr)
  block(width: 100%)[
    #set par(first-line-indent: 0pt)
    #text(font: sans-fonts, size: 8.5pt, fill: rgb("#6B665F"), number-width: "tabular")[
      #if publisher != "" [#publisher]
      #if version != "" [ · #version]
      #if date != "" [ · #date]
    ]
  ]

  // Copyright / Colophon verso page
  pagebreak()
  v(1fr)
  block(width: 100%)[
    #set par(first-line-indent: 0pt, leading: 0.7em, spacing: 0.5em)
    #set text(font: sans-fonts, size: 8pt, fill: rgb("#5A5650"))
    *#title* #if subtitle != "" [— #subtitle] \
    作者：#author \
    #if publisher != "" [出品：#publisher \ ]
    #if version != "" [版本：#version #if date != "" [（#date）] \ ]
    #if license != "" [许可协议：#license \ ]
    排版引擎：Inkpress（墨印）· Typst 印刷母版 \
    字族配置：#font-colophon
  ]

  // Table of Contents (Roman numerals + tabular figures)
  pagebreak()
  counter(page).update(1)
  set page(
    numbering: "i",
    footer: context align(
      center,
      text(font: sans-fonts, size: 8pt, fill: rgb("#78736C"), number-width: "tabular", counter(page).display("i")),
    ),
  )
  block(above: 0.8cm, below: 0.9cm)[
    #set par(first-line-indent: 0pt)
    #text(font: serif-fonts, weight: "bold", size: 15pt, tracking: 0.12em)[目 录]
    #v(0.2cm)
    #line(length: 100%, stroke: 0.5pt + rgb("#D6CFC4"))
  ]
  {
    set par(first-line-indent: 0pt)
    set text(number-width: "tabular")
    show outline.entry.where(level: 1): it => {
      v(0.35em, weak: true)
      strong(it)
    }
    outline(title: none, depth: 2, indent: 1.4em)
  }

  // Main matter starts on odd (recto) page with running headers & mirror tabular page numbers
  pagebreak(to: "odd")
  counter(page).update(1)

  set page(
    numbering: "1",
    header: context {
      let current-page = here().page()
      let h1s-here = query(heading.where(level: 1)).filter(h => h.location().page() == current-page)
      let back-here = query(<inkpress-back-pad>).filter(m => m.location().page() == current-page)
      // Hide running header on chapter opening pages and back pad page
      if h1s-here.len() > 0 or back-here.len() > 0 {
        return none
      }
      let prev-h1s = query(selector(heading.where(level: 1)).before(here()))
      let chapter-name = if prev-h1s.len() > 0 { prev-h1s.last().body } else { title }
      let is-odd = calc.odd(counter(page).get().first())
      set text(font: sans-fonts, size: 7.5pt, fill: rgb("#7A756E"))
      if is-odd {
        align(right, chapter-name)
      } else {
        align(left, title)
      }
      v(-0.45em)
      line(length: 100%, stroke: 0.35pt + rgb("#E2DCD2"))
    },
    footer: context {
      let current-page = here().page()
      if query(<inkpress-back-pad>).filter(m => m.location().page() == current-page).len() > 0 {
        return none
      }
      let is-odd = calc.odd(counter(page).get().first())
      set text(font: sans-fonts, size: 8pt, fill: rgb("#6B665F"), number-width: "tabular")
      if is-odd {
        align(right, counter(page).display("1"))
      } else {
        align(left, counter(page).display("1"))
      }
    },
  )

  // Heading styles
  set heading(numbering: none)
  show heading: set block(sticky: true)

  show heading.where(level: 1): it => {
    pagebreak(weak: true)
    v(1.6cm)
    block(above: 0pt, below: 1.1cm)[
      #set par(first-line-indent: 0pt)
      #line(length: 1.4cm, stroke: 1.2pt + rgb("#9E2A2B"))
      #v(0.35cm)
      #text(font: serif-fonts, weight: "bold", size: 17pt, fill: rgb("#1C1B19"))[#it.body]
    ]
  }

  show heading.where(level: 2): it => {
    block(above: 1.4em, below: 0.65em)[
      #set par(first-line-indent: 0pt)
      #text(font: serif-fonts, weight: "bold", size: 12pt, fill: rgb("#262421"))[#it.body]
    ]
  }

  show heading.where(level: 3): it => {
    block(above: 1.1em, below: 0.45em)[
      #set par(first-line-indent: 0pt)
      #text(font: sans-fonts, weight: "semibold", size: 10.2pt, fill: rgb("#3A3732"))[#it.body]
    ]
  }

  // Blockquotes: hairline left accent + WenKai Lite
  show quote: it => {
    block(
      width: 100%,
      inset: (left: 0.9em, right: 0.5em, top: 0.45em, bottom: 0.45em),
      above: 0.9em,
      below: 0.9em,
      stroke: (left: 1.5pt + rgb("#9E2A2B")),
      fill: rgb("#FAF8F4"),
    )[
      #set par(first-line-indent: 0pt, leading: 0.72em)
      #set text(font: quote-fonts, size: 9pt, fill: rgb("#3E3B36"))
      #it.body
    ]
  }

  // Lists
  set list(indent: 0.6em, body-indent: 0.5em, spacing: 0.55em)
  set enum(indent: 0.6em, body-indent: 0.5em, spacing: 0.55em)

  // Clean booktabs tables with tabular figures
  set table(
    align: left,
    inset: (x: 6pt, y: 5pt),
    stroke: (x, y) => (
      top: if y == 0 { 0.8pt + rgb("#2C2A27") } else if y == 1 { 0.5pt + rgb("#7A756E") } else { 0.25pt + rgb("#E6E0D6") },
      bottom: 0.5pt + rgb("#D6CFC4"),
      left: none,
      right: none,
    ),
    fill: (x, y) => if y == 0 { rgb("#F5F1EA") } else { none },
  )
  show table: set text(size: 8.5pt, number-width: "tabular")
  show table: set par(first-line-indent: 0pt, justify: false, leading: 0.62em)
  show table: set align(left)

  // Code blocks
  show raw.where(block: true): it => {
    block(
      width: 100%,
      inset: 8pt,
      radius: 2pt,
      fill: rgb("#F6F4EF"),
      stroke: 0.4pt + rgb("#E2DCD2"),
    )[
      #set par(first-line-indent: 0pt, leading: 0.6em)
      #set text(font: mono-fonts, size: 8pt)
      #it
    ]
  }
  show raw.where(block: false): it => {
    box(inset: (x: 2pt), radius: 1.5pt, fill: rgb("#F3EFE8"))[
      #text(font: mono-fonts, size: 8.5pt)[#it]
    ]
  }

  // Links: subtle ink underline, no jarring bright blue in print
  show link: it => underline(stroke: 0.35pt + rgb("#8C857B"), offset: 1.5pt, it)

  body
  [#metadata("body-end") <inkpress-body-end>]

  if pad-even-pages {
    context {
      let end-nodes = query(<inkpress-body-end>)
      let end-page = if end-nodes.len() > 0 { end-nodes.last().location().page() } else { here().page() }
      if calc.odd(end-page) [
        #pagebreak()
        #metadata("back-pad") <inkpress-back-pad>
        #v(1fr)
        #align(center)[
          #line(length: 1.8cm, stroke: 0.6pt + rgb("#D6CFC4"))
          #v(0.5cm)
          #text(font: sans-fonts, size: 7.5pt, fill: rgb("#8C857B"))[#title · 完]
        ]
        #v(1.2cm)
      ]
    }
  }
}
