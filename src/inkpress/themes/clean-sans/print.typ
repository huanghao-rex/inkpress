// Inkpress (墨印) — clean-sans print theme (MIT License)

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
    (width: 152.4mm, height: 228.6mm, inside: 22mm, outside: 16mm, top: 20mm, bottom: 20mm, size: 9.8pt)
  } else if paper == "b6" {
    (width: 128mm, height: 182mm, inside: 18mm, outside: 14mm, top: 17mm, bottom: 17mm, size: 8.8pt)
  } else {
    (width: 148mm, height: 210mm, inside: 20mm, outside: 15mm, top: 18mm, bottom: 18mm, size: 9.2pt)
  }

  let sans-fonts = (
    (name: "Helvetica Neue", covers: "latin-in-cjk"),
    "PingFang SC",
    "Noto Sans CJK SC",
    "Noto Serif CJK SC",
  )
  let mono-fonts = ("LXGW WenKai Mono", "Menlo", "Noto Serif CJK SC")

  set document(title: title, author: author)
  set text(
    font: sans-fonts,
    size: page-dims.size,
    lang: "zh",
    region: "cn",
    fill: rgb("#181A1F"),
    cjk-latin-spacing: auto,
  )
  set par(first-line-indent: 0pt, justify: true, leading: 0.78em, spacing: 0.95em)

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

  set page(
    width: page-dims.width,
    height: page-dims.height,
    margin: (inside: page-dims.inside, outside: page-dims.outside, top: page-dims.top, bottom: page-dims.bottom),
  )

  v(2.4cm)
  rect(width: 1.8cm, height: 3pt, fill: rgb("#1D4ED8"))
  v(0.7cm)
  text(weight: "bold", size: 23pt)[#title]
  if subtitle != "" [
    #v(0.4cm)
    #text(size: 11.5pt, fill: rgb("#4B5563"))[#subtitle]
  ]
  v(2cm)
  text(size: 10pt, fill: rgb("#374151"))[#author]
  v(1fr)
  text(size: 8.5pt, fill: rgb("#6B7280"))[#publisher · #version · #date]

  pagebreak()
  counter(page).update(1)
  set page(
    numbering: "1",
    header: context {
      let current-page = here().page()
      if query(heading.where(level: 1)).filter(h => h.location().page() == current-page).len() > 0 { return none }
      if query(<inkpress-back-pad>).filter(m => m.location().page() == current-page).len() > 0 { return none }
      let prev = query(selector(heading.where(level: 1)).before(here()))
      let ch = if prev.len() > 0 { prev.last().body } else { title }
      set text(size: 7.5pt, fill: rgb("#6B7280"))
      if calc.odd(counter(page).get().first()) { align(right, ch) } else { align(left, title) }
    },
    footer: context {
      let current-page = here().page()
      if query(<inkpress-back-pad>).filter(m => m.location().page() == current-page).len() > 0 { return none }
      set text(size: 8pt, fill: rgb("#6B7280"))
      if calc.odd(counter(page).get().first()) { align(right, counter(page).display("1")) } else { align(left, counter(page).display("1")) }
    },
  )

  block(above: 0.6cm, below: 0.8cm)[#text(weight: "bold", size: 14pt)[目录]]
  outline(title: none, depth: 2, indent: 1.2em)
  pagebreak()

  show heading: set block(sticky: true)
  show heading.where(level: 1): it => {
    pagebreak(weak: true)
    v(1.2cm)
    block(above: 0pt, below: 0.9cm)[
      #text(weight: "bold", size: 16.5pt, fill: rgb("#111827"))[#it.body]
    ]
  }
  show heading.where(level: 2): it => block(above: 1.3em, below: 0.55em)[#text(weight: "bold", size: 11.8pt)[#it.body]]
  show quote: it => block(inset: (left: 0.9em, y: 0.45em), stroke: (left: 2pt + rgb("#1D4ED8")), fill: rgb("#F8FAFC"))[#it.body]
  set table(inset: 5.5pt, stroke: 0.35pt + rgb("#D1D5DB"), fill: (x, y) => if y == 0 { rgb("#F3F4F6") } else { none })
  show table: set text(size: 8.4pt)
  show table: set align(left)
  show raw: set text(font: mono-fonts, size: 8.2pt)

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
          #line(length: 1.8cm, stroke: 0.6pt + rgb("#D1D5DB"))
          #v(0.5cm)
          #text(font: sans-fonts, size: 7.5pt, fill: rgb("#6B7280"))[#title · 完]
        ]
        #v(1.2cm)
      ]
    }
  }
}
