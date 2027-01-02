// Inkpress (墨印) — kdp-nonfiction print theme (MIT License)
// Commercial American English non-fiction typography for Amazon KDP (Typst 0.14+ / 0.15+)
// Enforces pure #000000 body ink, >= 0.75pt strokes, >= 7pt typography, and KDP dynamic gutters.

#import "fonts.typ": (
  serif-fonts,
  sans-fonts,
  mono-fonts,
  display-fonts,
  emph-latin-font,
)

#let inkpress-book(
  title: "",
  subtitle: "",
  author: "",
  publisher: "",
  version: "",
  date: "",
  license: "All Rights Reserved",
  isbn: "",
  paper: "6x9",
  trim-width-mm: 152.4,
  trim-height-mm: 228.6,
  inside-margin-mm: 13.5,
  outside-margin-mm: 14.0,
  top-margin-mm: 16.5,
  bottom-margin-mm: 16.5,
  pad-even-pages: true,
  cover-image: "",
  kdp-mode: true,
  body,
) = {
  let page-w = trim-width-mm * 1mm
  let page-h = trim-height-mm * 1mm
  let body-size = if trim-width-mm <= 130 { 9.8pt } else if trim-width-mm >= 200 { 11pt } else { 10.5pt }

  set document(title: title, author: author)

  set text(
    font: ("Source Serif 4", "Libertinus Serif"),
    size: body-size,
    lang: "en",
    region: "us",
    fill: rgb("#000000"),
  )

  set par(
    first-line-indent: (amount: 1.5em, all: false),
    justify: true,
    leading: 0.62em,
    spacing: 0.55em,
  )

  show strong: set text(weight: "bold")
  show emph: set text(font: emph-latin-font, style: "italic")

  // Dual image clamp: <= 80% line width AND <= 35% page height, never upscaling
  show image: it => layout(bounds => {
    let max-w = bounds.width * 0.80
    let max-h = page-h * 0.35
    let sz = measure(it)
    let sw = if sz.width > max-w { max-w / sz.width } else { 1.0 }
    let sh = if sz.height > max-h { max-h / sz.height } else { 1.0 }
    let ratio = calc.min(sw, sh)
    if ratio < 1.0 {
      align(center, block(breakable: false, scale(ratio * 100%, reflow: true, it)))
    } else {
      align(center, block(breakable: false, it))
    }
  })

  // KDP strictly forbids cover pages inside interior PDF
  if (not kdp-mode) and cover-image != "" {
    page(
      width: page-w,
      height: page-h,
      margin: 0pt,
      header: none,
      footer: none,
    )[
      #image(cover-image, width: 100%, height: 100%, fit: "cover")
    ]
  }

  set page(
    width: page-w,
    height: page-h,
    margin: (
      inside: inside-margin-mm * 1mm,
      outside: outside-margin-mm * 1mm,
      top: top-margin-mm * 1mm,
      bottom: bottom-margin-mm * 1mm,
    ),
    header: none,
    footer: none,
  )

  // Title Page (recto, unnumbered)
  v(2.4cm)
  block(width: 100%)[
    #set par(first-line-indent: 0pt, justify: false)
    #line(length: 2.2cm, stroke: 1.5pt + rgb("#000000"))
    #v(0.75cm)
    #text(font: ("Source Serif 4", "Libertinus Serif"), weight: "bold", size: 22pt)[#title]
    #if subtitle != "" [
      #v(0.45cm)
      #text(font: ("Source Serif 4", "Libertinus Serif"), style: "italic", size: 12pt, fill: rgb("#222222"))[#subtitle]
    ]
    #v(2.2cm)
    #text(font: ("Inter", "Source Serif 4"), size: 11pt, weight: "medium")[#author]
  ]
  v(1fr)
  block(width: 100%)[
    #set par(first-line-indent: 0pt, justify: false)
    #text(font: ("Inter", "Source Serif 4"), size: 8.5pt, fill: rgb("#222222"))[
      #if publisher != "" [#publisher]
    ]
  ]

  // Copyright Page (verso, unnumbered)
  pagebreak()
  v(1fr)
  block(width: 100%)[
    #set par(first-line-indent: 0pt, justify: false, leading: 0.65em, spacing: 0.5em)
    #set text(font: ("Inter", "Source Serif 4"), size: 8pt, fill: rgb("#111111"))
    *#title* #if subtitle != "" [: #subtitle] \
    Copyright © #if date != "" [#date] else [2027] by #author. \
    #if license != "" [#license. \ ] else [All rights reserved. No part of this book may be reproduced without written permission. \ ]
    #if publisher != "" [Published by #publisher. \ ]
    #if isbn != "" [ISBN: #isbn \ ]
    #if version != "" [Edition: #version \ ]
    Typeset with Inkpress (KDP Print Profile).
  ]

  // Table of Contents (Roman numerals, >= 8pt)
  pagebreak()
  counter(page).update(1)
  set page(
    numbering: "i",
    footer: context align(
      center,
      text(font: ("Inter", "Source Serif 4"), size: 8.5pt, fill: rgb("#111111"), number-width: "tabular", counter(page).display("i")),
    ),
  )
  block(above: 0.6cm, below: 0.8cm)[
    #set par(first-line-indent: 0pt)
    #text(font: ("Source Serif 4", "Libertinus Serif"), weight: "bold", size: 16pt)[Contents]
    #v(0.2cm)
    #line(length: 100%, stroke: 0.8pt + rgb("#222222"))
  ]
  {
    set par(first-line-indent: 0pt)
    set text(number-width: "tabular", size: 9.5pt)
    show outline.entry.where(level: 1): it => {
      v(0.35em, weak: true)
      strong(it)
    }
    outline(title: none, depth: 2, indent: 1.4em)
  }

  // Main Matter starts on odd (recto) page
  pagebreak(to: "odd")
  counter(page).update(1)

  set page(
    numbering: "1",
    header: context {
      let current-page = here().page()
      let h1s-here = query(heading.where(level: 1)).filter(h => h.location().page() == current-page)
      let back-here = query(<inkpress-back-pad>).filter(m => m.location().page() == current-page)
      if h1s-here.len() > 0 or back-here.len() > 0 {
        return none
      }
      let prev-h1s = query(selector(heading.where(level: 1)).before(here()))
      let chapter-name = if prev-h1s.len() > 0 { prev-h1s.last().body } else { title }
      let is-odd = calc.odd(counter(page).get().first())
      set text(font: ("Inter", "Source Serif 4"), size: 8pt, fill: rgb("#222222"))
      if is-odd {
        align(right, chapter-name)
      } else {
        align(left, title)
      }
      v(-0.4em)
      line(length: 100%, stroke: 0.75pt + rgb("#333333"))
    },
    footer: context {
      let current-page = here().page()
      if query(<inkpress-back-pad>).filter(m => m.location().page() == current-page).len() > 0 {
        return none
      }
      let is-odd = calc.odd(counter(page).get().first())
      set text(font: ("Inter", "Source Serif 4"), size: 8.5pt, fill: rgb("#111111"), number-width: "tabular")
      if is-odd {
        align(right, counter(page).display("1"))
      } else {
        align(left, counter(page).display("1"))
      }
    },
  )

  set heading(numbering: none)
  show heading: set block(sticky: true)

  show heading.where(level: 1): it => {
    pagebreak(weak: true)
    v(1.4cm)
    block(above: 0pt, below: 1.0cm)[
      #set par(first-line-indent: 0pt, justify: false)
      #line(length: 1.6cm, stroke: 1.2pt + rgb("#000000"))
      #v(0.35cm)
      #text(font: ("Source Serif 4", "Libertinus Serif"), weight: "bold", size: 17pt, fill: rgb("#000000"))[#it.body]
    ]
  }

  show heading.where(level: 2): it => {
    block(above: 1.3em, below: 0.55em)[
      #set par(first-line-indent: 0pt, justify: false)
      #text(font: ("Source Serif 4", "Libertinus Serif"), weight: "bold", size: 12.5pt, fill: rgb("#000000"))[#it.body]
    ]
  }

  show heading.where(level: 3): it => {
    block(above: 1.0em, below: 0.4em)[
      #set par(first-line-indent: 0pt, justify: false)
      #text(font: ("Inter", "Source Serif 4"), weight: "semibold", size: 10.5pt, fill: rgb("#111111"))[#it.body]
    ]
  }

  show quote: it => {
    block(
      width: 100%,
      inset: (left: 0.9em, right: 0.5em, top: 0.4em, bottom: 0.4em),
      above: 0.8em,
      below: 0.8em,
      stroke: (left: 1.5pt + rgb("#222222")),
    )[
      #set par(first-line-indent: 0pt, leading: 0.6em)
      #set text(font: ("Source Serif 4", "Libertinus Serif"), style: "italic", size: 9.8pt, fill: rgb("#111111"))
      #it.body
    ]
  }

  set list(indent: 0.8em, body-indent: 0.5em, spacing: 0.45em)
  set enum(indent: 0.8em, body-indent: 0.5em, spacing: 0.45em)

  // Booktabs-style tables with >= 0.75pt strokes (KDP print safe)
  set table(
    align: left,
    inset: (x: 6pt, y: 5pt),
    stroke: (x, y) => (
      top: if y == 0 { 1.0pt + rgb("#000000") } else { 0.75pt + rgb("#333333") },
      bottom: 0.75pt + rgb("#333333"),
      left: none,
      right: none,
    ),
  )
  show table: set text(size: 9pt, number-width: "tabular")
  show table.cell.where(y: 0): set text(font: ("Inter", "Source Serif 4"), weight: "semibold")

  show raw.where(block: true): it => {
    block(
      width: 100%,
      inset: 8pt,
      radius: 0pt,
      stroke: 0.75pt + rgb("#333333"),
    )[
      #set par(first-line-indent: 0pt, leading: 0.55em)
      #set text(font: ("JetBrains Mono", "DejaVu Sans Mono"), size: 8.5pt, fill: rgb("#000000"))
      #it
    ]
  }
  show raw.where(block: false): it => text(
    font: ("JetBrains Mono", "DejaVu Sans Mono"),
    size: 8.8pt,
    fill: rgb("#000000"),
    it,
  )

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
          #line(length: 1.8cm, stroke: 0.75pt + rgb("#333333"))
        ]
        #v(1.2cm)
      ]
    }
  }
}
