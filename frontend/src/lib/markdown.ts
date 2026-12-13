import DOMPurify from 'dompurify'
import katex from 'katex'
import { Marked, type TokenizerAndRendererExtension } from 'marked'

/** Typeset LaTeX with KaTeX. Bad or half-streamed LaTeX shows as red source rather than throwing. */
function tex(source: string, displayMode: boolean): string {
  return katex.renderToString(source, { displayMode, throwOnError: false, output: 'htmlAndMathml' })
}

// Display maths: $$...$$ or \[...\], which may span lines.
const blockMath: TokenizerAndRendererExtension = {
  name: 'blockMath',
  level: 'block',
  start: (src) => src.match(/\$\$|\\\[/)?.index,
  tokenizer(src) {
    const match = /^\$\$([\s\S]+?)\$\$[^\S\n]*(?:\n|$)/.exec(src) ?? /^\\\[([\s\S]+?)\\\][^\S\n]*(?:\n|$)/.exec(src)
    if (match) return { type: 'blockMath', raw: match[0], text: match[1].trim() }
  },
  renderer: (token) => `<div class="math-display">${tex(token.text, true)}</div>\n`,
}

// Inline maths: \(...\), $$...$$ inside a line, or $...$. For single dollars the opening $ must
// not be followed by a space and the closing $ must not be preceded by one or followed by a
// digit, so prices like "$5 and $10" stay as text.
const inlineMath: TokenizerAndRendererExtension = {
  name: 'inlineMath',
  level: 'inline',
  start: (src) => src.match(/\$|\\\(/)?.index,
  tokenizer(src) {
    const match =
      /^\\\(([\s\S]+?)\\\)/.exec(src) ??
      /^\$\$([^$]+?)\$\$/.exec(src) ??
      /^\$(?!\s)((?:\\\$|[^$\n])+?)(?<!\s)\$(?!\d)/.exec(src)
    if (match) return { type: 'inlineMath', raw: match[0], text: match[1].trim(), display: match[0].startsWith('$$') }
  },
  // Short maths like "n − 1" stays on one line; a long formula may break after a relation or
  // operator, so it can't push the answer wider than the chat.
  renderer: (token) =>
    token.display
      ? `<span class="math-display">${tex(token.text, true)}</span>`
      : token.text.length > LONG_INLINE
        ? `<span class="math-long">${tex(token.text, false)}</span>`
        : tex(token.text, false),
}

/** Inline maths longer than this many characters of LaTeX may wrap. */
const LONG_INLINE = 24

/**
 * The one kind of image an answer may show: a plot the model drew in its sandbox, which the
 * backend kept and put in the text. Only that exact same-origin address passes, so nothing
 * can carry anything out in an image's address.
 */
export const PLOT_SRC = /^\/api\/images\/[0-9a-f]{32}\.(png|jpg)$/

/** Where an answer shows a visual the model made (see Visual.svelte): its own paragraph in the text. */
export const VISUAL_MARK = /\n*!\[Visual\]\(\/api\/visuals\/([0-9a-f]{32})\)\n*/g

/** An answer's text cut into Markdown pieces and the visuals between them. */
export function splitVisuals(text: string): ({ text: string } | { visual: string })[] {
  const parts: ({ text: string } | { visual: string })[] = []
  let last = 0
  for (const match of text.matchAll(VISUAL_MARK)) {
    if (match.index > last) parts.push({ text: text.slice(last, match.index) })
    parts.push({ visual: match[1] })
    last = match.index + match[0].length
  }
  if (last < text.length || !parts.length) parts.push({ text: text.slice(last) })
  return parts
}

/** An answer's text without one of its visuals. */
export function dropVisual(text: string, id: string): string {
  return text.replace(VISUAL_MARK, (mark, found: string) => (found === id ? '\n\n' : mark))
}

// Links open in a new tab: following one in place would leave the app and lose the open PDFs.
// Nothing in an answer may load from elsewhere: text in a PDF could get the model to write an
// image or style whose address carries what it was shown (the reader's notes, the question).
DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A' && node.getAttribute('href')) {
    node.setAttribute('target', '_blank')
    node.setAttribute('rel', 'noopener noreferrer')
  }
  if (/url\s*\(/i.test(node.getAttribute('style') ?? '')) node.removeAttribute('style')
  // Images are dropped from the page later (keepOnlyPlots); taking the address of any but a plot
  // here, while the HTML is still inert, means none of them is ever fetched meanwhile.
  if (node.tagName === 'IMG' && !PLOT_SRC.test(node.getAttribute('src') ?? '')) node.removeAttribute('src')
})

function keepOnlyPlots(fragment: DocumentFragment | HTMLElement) {
  for (const image of fragment.querySelectorAll('img')) {
    if (PLOT_SRC.test(image.getAttribute('src') ?? '')) {
      image.className = 'plot'
      image.alt = 'Plot'
    } else image.remove()
  }
}

const marked = new Marked({ gfm: true, breaks: true, extensions: [blockMath, inlineMath] })

/** Which PDFs an answer's citations can point at (see linkCitations). */
export type CitableDocs = {
  /** The topic's PDF names. */
  names: string[]
  /** The backend's aliases for them, like D1, as the model sees them. */
  aliases?: Record<string, string>
  /** The PDF a citation with only a page, like "(p. 12)", is about: the one the question was asked in. */
  current?: string
  /** What the reader calls each PDF (its title, by the Source names setting), shown in place of its file name. */
  titles?: Record<string, string>
}

/**
 * Turn an answer's Markdown, with LaTeX maths, into HTML that is safe to insert: the model's
 * text is untrusted, so anything like scripts or event handlers is stripped. Citations of the
 * PDFs in `docs` become links (see linkCitations).
 */
export function renderMarkdown(source: string, docs?: CitableDocs): string {
  const html = marked.parse(source, { async: false })
  // KaTeX's MathML copy (for screen readers and copying) keeps the LaTeX in <annotation>.
  const options = {
    ADD_TAGS: ['semantics', 'annotation'],
    ADD_ATTR: ['target', 'encoding'],
    FORBID_TAGS: ['image', 'video', 'audio', 'source', 'picture', 'link', 'style', 'form'],
    FORBID_ATTR: ['srcset', 'background', 'poster', 'formaction'],
  }
  const root = document.createElement('div')
  root.append(DOMPurify.sanitize(html, { ...options, RETURN_DOM_FRAGMENT: true }) ?? '')
  keepOnlyPlots(root)
  if (docs?.names.length) linkCitations(root, docs)
  return root.innerHTML
}

/**
 * What the reader typed, as safe HTML: plain text with only its maths typeset ($$...$$ or \[...\]
 * as display, $...$ or \(...\) inline, by the same rules as answers). Nothing else is read as
 * Markdown, so a typed * or # stays as typed. With `inline`, display maths is set inline too, for
 * short quotes. A $ with no partner, as in a quote cut off mid-formula, stays as text.
 */
export function renderMaths(source: string, { inline = false } = {}): string {
  const pattern = /\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|\$(?!\s)((?:\\\$|[^$\n])+?)(?<!\s)\$(?!\d)/g
  let html = ''
  let last = 0
  for (const match of source.matchAll(pattern)) {
    const [raw, dollars, brackets, parens, single] = match
    let before = source.slice(last, match.index)
    const display = !inline && (dollars !== undefined || brackets !== undefined)
    // $$...$$ alone on its line is a display formula; the line breaks around it are its own.
    const alone = display && /(^|\n)[^\S\n]*$/.test(before) && /^[^\S\n]*(\n|$)/.test(source.slice(match.index + raw.length))
    if (alone) before = before.replace(/\n[^\S\n]*$/, '')
    html += escapeHtml(before)
    const text = (dollars ?? brackets ?? parens ?? single).trim()
    html += display
      ? `<span class="math-display">${tex(text, true)}</span>`
      : text.length > LONG_INLINE
        ? `<span class="math-long">${tex(text, false)}</span>`
        : tex(text, false)
    last = match.index + raw.length
    if (alone) last += /^[^\S\n]*\n?/.exec(source.slice(last))![0].length
  }
  html += escapeHtml(source.slice(last))
  return DOMPurify.sanitize(html, { ADD_TAGS: ['semantics', 'annotation'], ADD_ATTR: ['encoding'] })
}

const escapeHtml = (text: string) =>
  text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

/**
 * The text of a selection in a rendered answer, to quote it back: maths goes back to its LaTeX
 * (from KaTeX's annotation, as $...$ or $$...$$) and blocks keep their line breaks.
 */
export function selectedMarkdown(range: Range): string {
  const root = document.createElement('div')
  // A selection inside one formula holds only part of KaTeX's output, so it takes the whole formula.
  const formula = (range.commonAncestorContainer instanceof Element
    ? range.commonAncestorContainer
    : range.commonAncestorContainer.parentElement
  )?.closest('.katex')
  root.append(formula ? formula.cloneNode(true) : range.cloneContents())
  for (const katex of root.querySelectorAll('.katex')) {
    const source = katex.querySelector('annotation[encoding="application/x-tex"]')?.textContent?.trim()
    const display = !!katex.closest('.katex-display') || (!!formula && !!formula.closest('.katex-display'))
    katex.replaceWith(source ? (display ? `$$${source}$$` : `$${source}$`) : '')
  }
  for (const block of root.querySelectorAll('p, li, h1, h2, h3, h4, h5, h6, pre, blockquote, tr, .math-display')) {
    block.append('\n')
  }
  return (root.textContent ?? '').replace(/\u2060/g, '').replace(/[^\S\n]*\n\s*/g, '\n').trim()
}

/** A name as citations are matched: composed letters, any case, underscores and runs of spaces as one space. */
const citeKey = (name: string) => name.normalize('NFC').toLowerCase().replace(/[_\s]+/g, ' ').trim()

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

// "p. 41", "pp. 41–43", also spelled out or in Swedish ("page 41", "s. 41", "sid. 41").
const PAGES = String.raw`(?:pp?\.|pages?|ss?\.|sid\.|sidorna|sidan|sida)\s*(\d+)(?:\s*[–—-]\s*(\d+))?`

/**
 * Wrap page citations in links carrying the PDF's name and the first page, so the chat can show
 * that page. ask.py asks for "(book.pdf, p. 41)" or "(book.pdf, pp. 41–43)"; the model sometimes
 * leaves out ".pdf" or the comma, uses the alias it sees in tool results ("D1, p. 41", shown with
 * the PDF's name instead), or gives only the page ("(p. 41)"), which means `current`.
 * Code, maths and links are left alone.
 */
export function linkCitations(root: HTMLElement, docs: CitableDocs) {
  // The model may write a name's letters composed where the file system decomposed them (a macOS
  // "ä" is "a" plus a combining mark), or underscores as spaces, or the source's title.
  const byName = new Map<string, string>()
  for (const doc of docs.names) {
    byName.set(citeKey(doc), doc)
    const bare = doc.replace(/\.pdf$/i, '')
    if (bare && bare !== doc) byName.set(citeKey(bare), doc)
    const title = docs.titles?.[doc]
    if (title && !byName.has(citeKey(title))) byName.set(citeKey(title), doc)
  }
  const byAlias = new Map<string, string>()
  for (const [alias, doc] of Object.entries(docs.aliases ?? {})) {
    if (docs.names.includes(doc)) byAlias.set(citeKey(alias), doc)
  }
  const names = [...byName.keys(), ...byAlias.keys()]
    .sort((a, b) => b.length - a.length)
    .map((key) => escapeRegExp(key).replace(/ /g, String.raw`[_\s]+`))
  if (!names.length) return
  // A note's section is cited by its heading: "(Formula sheet, § Fourier series)".
  const named = String.raw`(?<![\w.-])(${names.join('|')}),?\s*(?:${PAGES}|§\s*([^;)\n]+?)(?=\s*[;)]))`
  // A page alone counts only right after an opening parenthesis, as in "(p. 41)".
  const alone = String.raw`(?<=\(\s*)${PAGES}`
  const pattern = new RegExp(docs.current ? `${named}|${alone}` : named, 'gi')

  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) =>
      node.parentElement?.closest('code, pre, a, button, .katex') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
  })
  const texts: Text[] = []
  while (walker.nextNode()) texts.push(walker.currentNode as Text)

  for (const node of texts) {
    const text = node.data.normalize('NFC')
    const matches = [...text.matchAll(pattern)]
    if (!matches.length) continue
    const pieces: (string | HTMLElement)[] = []
    let at = 0
    for (const match of matches) {
      const [whole, name, namedPage, namedEnd, heading, alonePage, aloneEnd] = match
      const key = name ? citeKey(name) : undefined
      const doc = key ? (byName.get(key) ?? byAlias.get(key)!) : docs.current!
      const page = namedPage ?? alonePage ?? '1'
      const end = namedEnd ?? aloneEnd
      // The link shows the PDF as the reader knows it: its title, or its name in place of an alias.
      const title = docs.titles?.[doc]
      const label = !key ? '' : title ?? (byAlias.has(key) && !byName.has(key) ? doc : name)
      const shown = key ? label + whole.slice(name.length) : whole
      pieces.push(text.slice(at, match.index))
      // A link, so it wraps with the sentence like text; the chat handles its click.
      const link = document.createElement('a')
      link.href = '#'
      link.className = 'citation'
      link.dataset.doc = doc
      link.dataset.page = page
      if (end && Number(end) > Number(page)) link.dataset.end = end
      if (heading) link.dataset.heading = heading.trim()
      link.title = heading ? `Show ${title ?? doc} › ${heading.trim()}` : `Show ${title ?? doc}, p. ${page}`
      // Non-breaking spaces keep "p. 41" with its PDF's name when the line wraps.
      const lead = label.length
      link.textContent = shown.slice(0, lead) + shown.slice(lead).replace(/\s+/g, '\u00a0')
      pieces.push(link)
      at = match.index + whole.length
    }
    pieces.push(text.slice(at))
    node.replaceWith(...pieces)
  }
  iconCitations(root, docs.titles)
}

/** One cited place: a PDF by name, its first page and, for a range, its last; or a note's section by heading. */
export type Cite = { doc: string; page: number; end?: number; heading?: string }

export const BOOK_ICON =
  '<svg class="cite-book" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3.5C6.6 2.6 4.6 2.3 2.5 2.5v9.5c2.1-.2 4.1.1 5.5 1 1.4-.9 3.4-1.2 5.5-1V2.5c-2.1-.2-4.1.1-5.5 1zM8 3.5v9.5"/></svg>'

/**
 * Citations in parentheses, like "is linear (book.pdf, p. 41)." or "(a.pdf, p. 3; b.pdf, p. 9)",
 * become one small book icon in place of the parentheses, after the sentence's full stop when the
 * citation ends the sentence. The icon carries every place it cites; the original text stays
 * beside it, hidden, so copying the answer keeps it.
 * A citation written into the sentence itself ("see book.pdf, p. 41") stays a text link.
 */
function iconCitations(root: HTMLElement, titles?: Record<string, string>) {
  const done = new Set<Element>()
  for (const first of root.querySelectorAll<HTMLAnchorElement>('a.citation')) {
    if (done.has(first)) continue
    // The citations that follow it with only commas, semicolons or spaces between.
    const group = [first]
    for (let next = first.nextSibling; next; ) {
      if (next instanceof Text && /^[\s,;]*$/.test(next.data) && next.nextSibling instanceof HTMLAnchorElement) {
        next = next.nextSibling
      } else if (next instanceof HTMLAnchorElement && next.classList.contains('citation')) {
        group.push(next)
        next = next.nextSibling
      } else break
    }
    group.forEach((link) => done.add(link))
    const before = first.previousSibling
    const after = group[group.length - 1].nextSibling
    const open = before instanceof Text ? /\s*\(\s*$/.exec(before.data) : null
    // A full stop (or ? or !) right after the citation comes before the icon.
    const close = after instanceof Text ? /^\s*\)([.!?]*)/.exec(after.data) : null
    if (!open || !close || !(before instanceof Text) || !(after instanceof Text)) continue

    const range = document.createRange()
    range.setStart(before, open.index)
    range.setEnd(after, close[0].length)
    const stop = close[1]
    const original = range.toString().replace(/\u00a0/g, ' ').slice(0, stop.length ? -stop.length : undefined)
    const cites: Cite[] = group.map((link) => ({
      doc: link.dataset.doc!,
      page: Number(link.dataset.page),
      ...(link.dataset.end ? { end: Number(link.dataset.end) } : {}),
      ...(link.dataset.heading ? { heading: link.dataset.heading } : {}),
    }))
    const icon = document.createElement('a')
    icon.href = '#'
    icon.className = 'citation cite-icon'
    icon.dataset.doc = cites[0].doc
    icon.dataset.page = String(cites[0].page)
    icon.dataset.cites = JSON.stringify(cites)
    icon.setAttribute('aria-label', cites.map((c) => citeLabel(c, titles?.[c.doc])).join('; '))
    icon.insertAdjacentHTML('beforeend', BOOK_ICON)
    // Hidden text for copying, where the citation was. The icon and the full stop before it never
    // wrap apart, nor away from the word before them (a word joiner).
    const copy = document.createElement('span')
    copy.className = 'cite-copy'
    copy.textContent = original
    const keep = document.createElement('span')
    keep.className = 'cite-keep'
    keep.append('\u2060' + stop, icon)
    const pieces = document.createDocumentFragment()
    pieces.append(copy, keep)
    range.deleteContents()
    range.insertNode(pieces)
  }
}

/** "book.pdf, p. 41" or "book.pdf, pp. 41–43". */
export function citeLabel(cite: Cite, name = cite.doc): string {
  if (cite.heading) return `${name} › ${cite.heading}`
  return `${name}, ${pagesLabel(cite)}`
}

export function pagesLabel(cite: Cite): string {
  if (cite.heading) return `§ ${cite.heading}`
  return cite.end ? `pp. ${cite.page}–${cite.end}` : `p. ${cite.page}`
}
