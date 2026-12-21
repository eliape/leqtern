/**
 * The library the chat bot's visuals are written against, loaded into each visual's sealed
 * frame (see lib/visualFrame.ts) as a plain script that sets the globals `leq`, `Plot` and
 * `THREE`. It styles everything from the app's theme, so charts and 3D demos look like the rest
 * of the chat, and tells the chat how tall the frame should be and whether the visual drew.
 *
 * What the model is told about it is in the backend's show_visual tool (visuals.py): keep the
 * two in step.
 */
import * as RawPlot from '@observablehq/plot'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { CSS2DObject, CSS2DRenderer } from 'three/examples/jsm/renderers/CSS2DRenderer.js'
import katex from 'katex'

type Theme = { dark: boolean; text: string; muted: string; border: string; surface: string; background: string; accent: string; danger: string; font: string }

// The categorical colours, in fixed order (validated for colour-blind separation on light and
// dark surfaces; the dark column is the same hues stepped for a dark background).
const LIGHT = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']
const DARK = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263']

const theme: Theme = {
  dark: false,
  text: '#1f2328',
  muted: '#59636e',
  border: '#d0d7de',
  surface: '#ffffff',
  background: '#f6f8fa',
  accent: '#0969da',
  danger: '#cf222e',
  font: 'system-ui, sans-serif',
  ...(JSON.parse(document.getElementById('leq-theme')?.textContent || '{}') as Partial<Theme>),
}
const colors = theme.dark ? DARK : LIGHT

// ---- Talking to the chat ------------------------------------------------------------------

function tell(message: Record<string, unknown>) {
  parent.postMessage({ leq: true, ...message }, '*')
}

let failed = false
function fail(error: unknown) {
  const message = error instanceof Error ? `${error.name}: ${error.message}` : String(error)
  if (!failed) tell({ kind: 'error', message })
  failed = true
  const box = document.createElement('div')
  box.className = 'leq-error'
  box.textContent = "This visual didn't draw: " + message
  document.body.append(box)
}
addEventListener('error', (event) => fail(event.error ?? event.message))
addEventListener('unhandledrejection', (event) => fail(event.reason))

new ResizeObserver(() => tell({ kind: 'size', height: Math.ceil(document.documentElement.getBoundingClientRect().height) })).observe(
  document.documentElement,
)

// ---- Text with maths ----------------------------------------------------------------------

/** A number for reading: at most `digits` decimals, no trailing zeros, no "-0". */
function fmt(value: number, digits = 2): string {
  if (!Number.isFinite(value)) return String(value)
  const text = value.toFixed(digits).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
  return text === '-0' ? '0' : text
}

/** A complex number a + bi for reading, e.g. "0.1 + 0.38i", "-0.5i", "1". */
function cfmt(re: number, im: number, digits = 2): string {
  const a = fmt(re, digits)
  const b = fmt(Math.abs(im), digits)
  if (b === '0') return a
  const bi = `${b === '1' ? '' : b}i`
  if (a === '0') return im < 0 ? `-${bi}` : bi
  return `${a} ${im < 0 ? '-' : '+'} ${bi}`
}

// Long decimals the code didn't round (0.8447492164758734) are cut to two places wherever shown.
const roundLong = (text: string) => text.replace(/-?\d+\.\d{4,}/g, (n) => fmt(+n))

/** Text with $...$ maths typeset, as HTML. */
function texHtml(text: string): string {
  return roundLong(String(text))
    .split(/(\$[^$]+\$)/)
    .map((part) =>
      /^\$[^$]+\$$/.test(part)
        ? katex.renderToString(part.slice(1, -1), { throwOnError: false })
        : part.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!),
    )
    .join('')
}

/**
 * Shows a chart's hover tooltips as HTML, so their $maths$ is typeset. Plot draws each tooltip as
 * SVG text on every pointer move; that one is kept hidden and copied into a box on the same side
 * of the pointed spot.
 */
function htmlTips(box: HTMLElement) {
  const tip = document.createElement('div')
  tip.className = 'leq-tip'
  tip.hidden = true
  box.append(tip)
  const html = (node: Node): string => {
    if (node.nodeType === Node.TEXT_NODE) return texHtml((node as Text).data.replace(/​/g, ''))
    if (!(node instanceof Element)) return ''
    const inner = [...node.childNodes].map(html).join('')
    if (node.getAttribute('font-weight') === 'bold') return `<b>${inner}</b>`
    const fill = node.getAttribute('fill')
    if (fill && node.tagName === 'tspan' && node.parentElement?.tagName === 'tspan') return `<span style="color:${fill.replace(/[^#\w(),.% -]/g, '')}">${inner}</span>`
    return inner
  }
  const update = () => {
    const shown = box.querySelector('svg [aria-label="tip"] > g')
    const path = shown?.querySelector('path')
    const text = shown?.querySelector('text')
    const at = (shown as SVGGElement | null)?.getScreenCTM()
    if (!shown || !path || !text || !at) return void (tip.hidden = true)
    tip.innerHTML = [...text.children].map((line) => `<div>${html(line)}</div>`).join('')
    tip.hidden = false
    const frame = box.getBoundingClientRect()
    const drawn = path.getBoundingClientRect()
    const x = at.e - frame.left
    const y = at.f - frame.top
    const below = drawn.top >= at.f - 1
    const side = drawn.left >= at.e - 1 ? 0 : drawn.right <= at.e + 1 ? -100 : -50
    const gap = 8
    tip.style.left = `${x + (side === 0 ? -4 : side === -100 ? 4 : 0)}px`
    tip.style.top = `${below ? y + gap : y - gap}px`
    tip.style.transform = `translate(${side}%, ${below ? 0 : -100}%)`
  }
  const watch = new MutationObserver(update)
  for (const svg of box.querySelectorAll('svg')) watch.observe(svg, { childList: true, subtree: true, characterData: true })
}

// Axis labels are set in KaTeX's font, so they read like the maths around them.
const MATH_FONT = "KaTeX_Main, 'Latin Modern Roman', 'Times New Roman', serif"

/**
 * Typeset the $maths$ in a chart's text. SVG text can't hold KaTeX, so each such label is hidden
 * and the typeset maths laid over it, lined up the same way; legends and other HTML get it
 * in place. Runs once the chart is on the page, where its text can be measured.
 */
function typeset(root: Element) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  const found: Text[] = []
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const inside = node.parentElement
    if (inside && !inside.closest('svg, .katex, .leq-tex') && /\$[^$]+\$/.test((node as Text).data)) found.push(node as Text)
  }
  for (const node of found) {
    const span = document.createElement('span')
    span.innerHTML = texHtml(node.data)
    node.replaceWith(span)
  }
  const box = root.closest('.leq-chart') ?? root.querySelector('.leq-chart')
  if (!box) return
  box.querySelectorAll(':scope > .leq-tex').forEach((old) => old.remove())
  const frame = box.getBoundingClientRect()
  for (const text of box.querySelectorAll('svg text')) {
    const source = text.textContent ?? ''
    if (!/\$[^$]+\$/.test(source)) continue
    const style = getComputedStyle(text)
    const rect = text.getBoundingClientRect()
    const anchor = style.textAnchor
    const turned = /rotate/.test(text.getAttribute('transform') ?? '') || rect.height > rect.width * 2
    const tex = document.createElement('div')
    tex.className = 'leq-tex'
    tex.innerHTML = texHtml(source)
    tex.style.fontSize = style.fontSize
    if (text.closest('[aria-label$="-axis label"]')) tex.style.fontFamily = MATH_FONT
    tex.style.color = style.fill && style.fill !== 'none' ? style.fill : theme.text
    const x = anchor === 'middle' || turned ? (rect.left + rect.right) / 2 : anchor === 'end' ? rect.right : rect.left
    tex.style.left = `${x - frame.left}px`
    tex.style.top = `${(rect.top + rect.bottom) / 2 - frame.top}px`
    const shift = anchor === 'middle' || turned ? '-50%' : anchor === 'end' ? '-100%' : '0'
    tex.style.transform = `translate(${shift}, -50%)${turned ? ' rotate(-90deg)' : ''}`
    text.setAttribute('opacity', '0')
    box.append(tex)
  }
}

// ---- Layout -------------------------------------------------------------------------------

const style = document.createElement('style')
style.textContent = `
  :root { color-scheme: ${theme.dark ? 'dark' : 'light'}; --plot-background: ${theme.surface}; }
  html, body { margin: 0; background: ${theme.surface}; color: ${theme.text}; font: 14px/1.45 ${theme.font}; }
  body { padding: 0; overflow: hidden; }
  .katex { font-size: 1.08em; }
  #leq-controls { display: grid; grid-template-columns: repeat(3, auto); justify-content: center; align-items: center; gap: 8px 10px; margin: 14px 0 2px; padding-top: 14px; border-top: 1px solid ${theme.border}; }
  #leq-controls:empty { display: none; }
  .leq-control { display: contents; font-size: 13px; line-height: 1.2; }
  .leq-control > * { font-size: 13px; }
  .leq-name { justify-self: end; }
  .leq-control > :last-child:nth-child(2) { grid-column: span 2; justify-self: start; }
  .leq-control > :only-child { grid-column: 1 / -1; justify-self: center; }
  .leq-control input[type=range] { width: 140px; margin: 0; accent-color: ${theme.accent}; }
  .leq-control input[type=checkbox] { accent-color: ${theme.accent}; }
  .leq-control select { font: inherit; color: inherit; background: ${theme.surface}; border: 1px solid ${theme.border}; border-radius: 6px; padding: 1px 4px; }
  .leq-field { display: inline-flex; align-items: center; gap: 6px; }
  .leq-play { display: grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 1px solid ${theme.border}; border-radius: 50%; background: ${theme.surface}; color: ${theme.text}; cursor: pointer; }
  .leq-speed { min-width: 30px; height: 22px; padding: 0 6px; font: 12px ${theme.font}; font-variant-numeric: tabular-nums; color: ${theme.muted}; background: ${theme.surface}; border: 1px solid ${theme.border}; border-radius: 11px; cursor: pointer; }
  .leq-speed:hover, .leq-play:hover, .leq-button:hover, .leq-choice button:hover { background: ${theme.background}; }
  .leq-group { grid-column: 1 / -1; display: flex; flex-direction: column; align-items: center; gap: 4px; margin-top: 4px; }
  .leq-group-name { color: ${theme.muted}; font-size: 12px; }
  .leq-buttons { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
  .leq-buttons.leq-grid { display: grid; grid-template-columns: repeat(var(--columns), minmax(0, 1fr)); }
  .leq-button { font: 13px ${theme.font}; color: ${theme.text}; background: ${theme.surface}; border: 1px solid ${theme.border}; border-radius: 6px; padding: 3px 12px; cursor: pointer; }
  .leq-button.leq-primary { color: #fff; background: ${theme.accent}; border-color: ${theme.accent}; }
  .leq-button.leq-primary:hover { background: color-mix(in srgb, ${theme.accent} 85%, ${theme.text}); }
  .leq-button.leq-danger { color: ${theme.danger}; background: color-mix(in srgb, ${theme.danger} 10%, ${theme.surface}); border-color: color-mix(in srgb, ${theme.danger} 45%, ${theme.surface}); }
  .leq-button.leq-danger:hover { background: color-mix(in srgb, ${theme.danger} 18%, ${theme.surface}); }
  .leq-choice { display: inline-flex; border: 1px solid ${theme.border}; border-radius: 6px; overflow: hidden; }
  .leq-choice button { font: 13px ${theme.font}; color: ${theme.text}; background: ${theme.surface}; border: none; padding: 3px 10px; cursor: pointer; }
  .leq-choice button + button { border-left: 1px solid ${theme.border}; }
  .leq-choice button[aria-checked=true] { background: color-mix(in srgb, ${theme.accent} 16%, ${theme.surface}); font-weight: 600; }
  button:focus-visible { outline: 2px solid ${theme.accent}; outline-offset: 1px; }
  .leq-value { min-width: 2.8em; color: ${theme.muted}; font-variant-numeric: tabular-nums; }
  .leq-slot { display: flex; justify-content: center; }
  .leq-slot + .leq-slot { margin-top: 12px; }
  #leq-notes { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin-top: 10px; }
  #leq-notes:empty { display: none; }
  .leq-note { padding: 6px 12px; text-align: center; background: ${theme.background}; border: 1px solid ${theme.border}; border-radius: 8px; font-variant-numeric: tabular-nums; }
  .leq-scene { position: relative; overflow: hidden; border-radius: 8px; cursor: grab; touch-action: none; }
  .leq-scene:active { cursor: grabbing; }
  .leq-label { color: ${theme.text}; font-size: 13px; pointer-events: none; white-space: nowrap; }
  .leq-chart { position: relative; }
  [aria-label$="-axis label"] text { font-family: ${MATH_FONT}; font-size: 14px; }
  .leq-tex { position: absolute; pointer-events: none; white-space: nowrap; line-height: 1; }
  .leq-tex .katex { font-size: 1.1em; }
  .leq-error { color: ${theme.muted}; font-size: 13px; padding: 4px 0; }
  svg { overflow: visible; }
  figure { margin: 0; }
  @media (min-width: 440px) {
    body.leq-right { display: flex; align-items: stretch; }
    body.leq-right #leq-main { flex: 1 1 60%; min-width: 0; }
    body.leq-notes-right #leq-main { display: flex; align-items: center; gap: 16px; }
    body.leq-notes-right #leq-output { flex: 1 1 auto; min-width: 0; }
    body.leq-notes-right #leq-notes { flex: 0 1 auto; max-width: 42%; flex-direction: column; flex-wrap: nowrap; align-items: stretch; margin-top: 0; }
    body.leq-notes-right .leq-note { text-align: left; }
    body.leq-right #leq-controls { flex: 0 1 auto; max-width: 38%; min-width: 0; }
    body.leq-right .leq-group { align-items: stretch; }
    body.leq-right .leq-buttons:not(.leq-grid) { flex-direction: column; align-items: stretch; }
    body.leq-right .leq-button { white-space: normal; }
    body.leq-right #leq-controls { grid-template-columns: auto auto; align-content: center; justify-content: start;
      margin: 0 0 0 16px; padding: 0 0 0 16px; border-top: none; border-left: 1px solid ${theme.border}; }
    body.leq-right #leq-controls:empty { display: none; }
    body.leq-right .leq-name { justify-self: start; grid-column: 1 / -1; }
    body.leq-right .leq-control input[type=range] { width: 120px; }
    body.leq-right .leq-control > :last-child:nth-child(2) { grid-column: 1 / -1; }
  }
  [aria-label="tip"] { visibility: hidden; }
  .leq-tip { position: absolute; z-index: 2; pointer-events: none; padding: 5px 9px; font-size: 12px; line-height: 1.5; white-space: nowrap; color: ${theme.text}; background: ${theme.surface}; border: 1px solid ${theme.border}; border-radius: 6px; box-shadow: 0 3px 8px rgba(0, 0, 0, ${theme.dark ? 0.4 : 0.12}); font-variant-numeric: tabular-nums; }
  .leq-tip b { font-weight: 600; margin-right: 4px; }
  .leq-tip .katex { font-size: 1.05em; }
`
document.head.append(style)
const controlsRow = document.createElement('div')
controlsRow.id = 'leq-controls'
const output = document.createElement('div')
output.id = 'leq-output'
// Readouts (leq.note) sit under the drawing and above the controls, whenever they are made.
const notes = document.createElement('div')
notes.id = 'leq-notes'
// The drawing and its readouts, beside or above the controls (see layout).
const main = document.createElement('div')
main.id = 'leq-main'
main.append(output, notes)
document.body.append(main, controlsRow)

/** How wide the drawing may be: the frame's width, less the controls or readouts beside it. */
const drawWidth = () => Math.max(240, output.clientWidth)

type Place = 'bottom' | 'right'

/**
 * Where the controls go: 'bottom' (under the drawing, the default) or 'right' (in a column
 * beside it, for a tall drawing such as a 3D view). `readouts` places the leq.note boxes the
 * same way: in a row under the drawing (default) or stacked beside it. A narrow frame always
 * has both below.
 */
function layout(where: Place | { controls?: Place; readouts?: Place } = 'bottom') {
  const { controls = 'bottom', readouts = 'bottom' } = typeof where === 'string' ? { controls: where } : where
  document.body.classList.toggle('leq-right', controls === 'right')
  document.body.classList.toggle('leq-notes-right', readouts === 'right')
  dispatchEvent(new Event('resize'))
}

function slot(): HTMLElement {
  const div = document.createElement('div')
  div.className = 'leq-slot'
  output.append(div)
  return div
}

// ---- Controls -----------------------------------------------------------------------------

const draws: (() => void)[] = []
// Inside a leq.draw function, which shows what it returns; elsewhere leq.plot shows itself.
let drawing = 0
let pending = false
function redraw() {
  if (pending) return
  pending = true
  requestAnimationFrame(() => {
    pending = false
    for (const draw of draws) draw()
  })
}

type SliderOptions = {
  label?: string
  min?: number
  max?: number
  step?: number
  value?: number
  format?: (v: number) => string
  /** A play button that sweeps the value from min to max, over and over. */
  play?: boolean
  /** Seconds one sweep takes. */
  duration?: number
}

const PLAY_ICON = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M4 2.5v11l9-5.5z" fill="currentColor"/></svg>'
const PAUSE_ICON = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M4 2.5h3v11H4zM9 2.5h3v11H9z" fill="currentColor"/></svg>'

function control(label: string | undefined, input: HTMLElement, readout?: HTMLElement) {
  // A label forwards clicks to its first button, which would press a play button or option twice.
  const wrap = document.createElement(input instanceof HTMLInputElement || input instanceof HTMLSelectElement ? 'label' : 'div')
  wrap.className = 'leq-control'
  if (label) {
    const name = document.createElement('span')
    name.className = 'leq-name'
    name.innerHTML = texHtml(label)
    wrap.append(name)
  }
  wrap.append(input)
  if (readout) wrap.append(readout)
  controlsRow.append(wrap)
  for (const group of buttonGroups) controlsRow.append(group.box) // kept last
}

const SPEEDS = [1, 2, 0.5]

function slider({ label, min = 0, max = 1, step, value, format, play = false, duration = 4 }: SliderOptions = {}) {
  const input = document.createElement('input')
  input.type = 'range'
  input.min = String(min)
  input.max = String(max)
  input.step = String(step ?? (max - min) / 200)
  input.value = String(value ?? min)
  const readout = document.createElement('span')
  readout.className = 'leq-value'
  const show = () => (readout.textContent = format ? format(+input.value) : fmt(+input.value))
  show()
  input.addEventListener('input', () => {
    stop()
    show()
    redraw()
  })
  let playing = 0
  let speed = 1
  let button: HTMLButtonElement | undefined
  function stop() {
    if (!playing) return
    cancelAnimationFrame(playing)
    playing = 0
    if (button) (button.innerHTML = PLAY_ICON), button.setAttribute('aria-label', 'Play')
  }
  function start() {
    let last = performance.now()
    // The position is kept here, not read back from the slider: the slider rounds to its step,
    // and a frame's move smaller than half a step (slow speeds, 120 Hz screens) was undone.
    let at = +input.value
    const tick = (now: number) => {
      const span = max - min
      at += (span * speed * (now - last)) / 1000 / duration
      last = now
      if (at > max) at = min + ((at - min) % span)
      input.value = String(at)
      show()
      redraw()
      playing = requestAnimationFrame(tick)
    }
    playing = requestAnimationFrame(tick)
    button!.innerHTML = PAUSE_ICON
    button!.setAttribute('aria-label', 'Pause')
  }
  let field: HTMLElement = input
  if (play) {
    button = document.createElement('button')
    button.type = 'button'
    button.className = 'leq-play'
    button.innerHTML = PLAY_ICON
    button.setAttribute('aria-label', 'Play')
    button.addEventListener('click', (event) => {
      event.preventDefault()
      if (playing) stop()
      else start()
    })
    // Speed cycles 1× -> 2× -> 0.5× on each click, playing or not.
    const pace = document.createElement('button')
    pace.type = 'button'
    pace.className = 'leq-speed'
    const label = () => {
      pace.textContent = `${speed === 0.5 ? '½' : speed}×`
      pace.setAttribute('aria-label', `Speed ${speed}×`)
    }
    label()
    pace.addEventListener('click', (event) => {
      event.preventDefault()
      speed = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length]
      label()
    })
    field = document.createElement('span')
    field.className = 'leq-field'
    field.append(button, input, pace)
  }
  control(label, field, readout)
  return {
    play: () => button && !playing && start(),
    pause: stop,
    get value() {
      return +input.value
    },
    set value(v: number) {
      input.value = String(v)
      show()
      redraw()
    },
  }
}

function toggle({ label, value = false }: { label?: string; value?: boolean } = {}) {
  const input = document.createElement('input')
  input.type = 'checkbox'
  input.checked = value
  input.addEventListener('change', redraw)
  control(label, input)
  return {
    get value() {
      return input.checked
    },
    set value(v: boolean) {
      input.checked = v
      redraw()
    },
  }
}

// Buttons sit in groups after the other controls: one row unless leq.buttons starts another.
type ButtonGroup = { box: HTMLElement; row: HTMLElement }
const buttonGroups: ButtonGroup[] = []

/** Starts a new group for the buttons made after it: an optional small heading, and a grid of
 * `columns` equal buttons instead of a wrapping row. */
function buttons({ label, columns }: { label?: string; columns?: number } = {}): ButtonGroup {
  const box = document.createElement('div')
  box.className = 'leq-group'
  if (label) {
    const name = document.createElement('span')
    name.className = 'leq-group-name'
    name.innerHTML = texHtml(label)
    box.append(name)
  }
  const row = document.createElement('div')
  row.className = 'leq-buttons'
  if (columns && columns > 0) {
    row.classList.add('leq-grid')
    row.style.setProperty('--columns', String(Math.min(Math.round(columns), 6)))
  }
  box.append(row)
  const group = { box, row }
  buttonGroups.push(group)
  controlsRow.append(box)
  return group
}

type Tone = 'primary' | 'danger'

/** A button that runs `onClick` (e.g. measure, reset, new sample), then redraws. `tone`
 * 'primary' fills it with the accent (start, run), 'danger' tints it red (reset, clear). */
function button({ label, onClick, tone }: { label: string; onClick: () => void; tone?: Tone }) {
  const group = buttonGroups.at(-1) ?? buttons()
  const element = document.createElement('button')
  element.type = 'button'
  element.className = 'leq-button'
  if (tone === 'primary' || tone === 'danger') element.classList.add(`leq-${tone}`)
  element.innerHTML = texHtml(label)
  element.addEventListener('click', () => {
    try {
      onClick()
    } catch (error) {
      fail(error)
    }
    redraw()
  })
  group.row.append(element)
  return element
}

/** A row of 2 to 5 options, one picked: quicker than a dropdown for a few choices. */
function choice<T extends string>({ label, options, value }: { label?: string; options: T[]; value?: T }) {
  let picked = value ?? options[0]
  const group = document.createElement('span')
  group.className = 'leq-choice'
  group.setAttribute('role', 'radiogroup')
  const items = options.map((option) => {
    const item = document.createElement('button')
    item.type = 'button'
    item.setAttribute('role', 'radio')
    item.innerHTML = texHtml(option)
    item.addEventListener('click', (event) => {
      event.preventDefault()
      set(option)
    })
    group.append(item)
    return item
  })
  function set(next: T) {
    picked = next
    items.forEach((item, i) => item.setAttribute('aria-checked', String(options[i] === picked)))
    redraw()
  }
  items.forEach((item, i) => item.setAttribute('aria-checked', String(options[i] === picked)))
  control(label, group)
  return {
    get value() {
      return picked
    },
    set value(v: T) {
      set(v)
    },
  }
}

function select<T extends string>({ label, options, value }: { label?: string; options: T[]; value?: T }) {
  const input = document.createElement('select')
  for (const option of options) input.append(new Option(option, option))
  input.value = value ?? options[0]
  input.addEventListener('change', redraw)
  control(label, input)
  return {
    get value() {
      return input.value as T
    },
    set value(v: T) {
      input.value = v
      redraw()
    },
  }
}

/** Run `fn` now and again whenever a control changes or the frame is resized; a node it returns is shown. */
function draw(fn: () => Node | void) {
  const at = slot()
  const run = () => {
    try {
      drawing++
      const node = fn()
      if (node instanceof Node) {
        at.replaceChildren(node)
        typeset(at)
      }
    } catch (error) {
      fail(error)
    } finally {
      drawing--
    }
  }
  draws.push(run)
  run()
}

/** A line of text with $maths$, e.g. a live readout; `.set(text)` changes it. */
function note(text = '') {
  const div = document.createElement('div')
  div.className = 'leq-note'
  div.innerHTML = texHtml(text)
  notes.append(div)
  return {
    element: div,
    set(next: string) {
      div.innerHTML = texHtml(next)
    },
  }
}

// Charts are redrawn when the room for them changes (the frame resized, or the layout changed).
let lastWidth = 0
addEventListener('resize', () => {
  const width = drawWidth()
  if (Math.abs(width - lastWidth) > 4) {
    lastWidth = width
    redraw()
  }
})
lastWidth = drawWidth()

// ---- 2D charts (Observable Plot) ------------------------------------------------------------

// Marks the model leaves uncoloured get the first series colour rather than plain black.
const STROKED = ['line', 'lineX', 'lineY', 'link', 'arrow', 'vector', 'vectorX', 'vectorY', 'ruleX', 'ruleY', 'tickX', 'tickY']
const FILLED = ['areaY', 'areaX', 'area', 'barY', 'barX', 'rectY', 'rectX', 'rect', 'cell', 'dot', 'dotX', 'dotY']
const Plot: Record<string, unknown> = { ...RawPlot }
for (const name of [...STROKED, ...FILLED]) {
  const mark = (RawPlot as unknown as Record<string, (...a: unknown[]) => unknown>)[name]
  if (typeof mark !== 'function') continue
  Plot[name] = (data: unknown, options: Record<string, unknown> = {}) => {
    const coloured = 'stroke' in options || 'fill' in options || 'z' in options
    const rule = name.startsWith('rule') || name.startsWith('tick')
    const defaults: Record<string, unknown> = {}
    if (!coloured && !rule) {
      if (STROKED.includes(name)) defaults.stroke = colors[0]
      else if (name.startsWith('area')) defaults.fill = colors[0], (defaults.fillOpacity = 0.25)
      else defaults.fill = colors[0]
    }
    if (rule && !('stroke' in options)) defaults.stroke = theme.muted
    if (STROKED.includes(name) && !rule) defaults.strokeWidth = 2
    if (name.startsWith('bar')) defaults.inset = 1
    return mark(data, { ...defaults, ...options })
  }
}

/** A round step (1, 2 or 5 times a power of ten) that cuts `span` into about `count` parts. */
function niceStep(span: number, count = 6): number {
  const raw = span / count
  const power = 10 ** Math.floor(Math.log10(raw))
  const unit = raw / power
  return power * (unit < 1.5 ? 1 : unit < 3.5 ? 2 : unit < 7.5 ? 5 : 10)
}

/** x and y options with ticks at one shared step, for a chart drawn at one scale. */
function sameTicks(chart: Element, options: Record<string, unknown>): Record<string, unknown> | undefined {
  const x = (options.x ?? {}) as Record<string, unknown>
  const y = (options.y ?? {}) as Record<string, unknown>
  if (x.ticks != null || y.ticks != null || x.tickSpacing != null || y.tickSpacing != null) return undefined
  const scale = (chart as unknown as { scale?: (name: string) => { type: string; domain: number[] } | undefined }).scale
  const sx = scale?.call(chart, 'x')
  const sy = scale?.call(chart, 'y')
  if (!sx || !sy || sx.type !== 'linear' || sy.type !== 'linear') return undefined
  const [x0, x1] = [Math.min(...sx.domain), Math.max(...sx.domain)]
  const [y0, y1] = [Math.min(...sy.domain), Math.max(...sy.domain)]
  const step = niceStep(Math.max(x1 - x0, y1 - y0))
  const along = (lo: number, hi: number) => {
    const out: number[] = []
    for (let k = Math.ceil(lo / step - 1e-9); k * step <= hi + step * 1e-9; k++) out.push(+(k * step).toPrecision(12))
    return out
  }
  return { x: { ...x, ticks: along(x0, x1) }, y: { ...y, ticks: along(y0, y1) } }
}

/** Plot.plot with the app's look: its font and colours, the chart as wide as the frame. */
const MAX_SQUARE = 380

function plot(options: Record<string, unknown> = {}) {
  const color = (options.color ?? {}) as Record<string, unknown>
  const scheme = 'scheme' in color || 'range' in color || color.type === 'linear' || color.type === 'diverging'
  // aspectRatio (1 = one unit is as long on x as on y) sets the height from the width, so the
  // default height is left out; a chart that would come out too tall is drawn narrower instead.
  const fixed = options.aspectRatio != null && options.height == null
  let axes: Record<string, unknown> = {}
  const draw = (width: number) =>
    RawPlot.plot({
      width,
      ...(!fixed && { height: 300 }),
      marginLeft: 48,
      marginRight: 24,
      marginBottom: 40,
      grid: true,
      ...options,
      ...axes,
      color: scheme ? color : { range: colors, ...color },
      style: { background: 'transparent', color: theme.text, fontFamily: theme.font, fontSize: '12px', overflow: 'visible', ...((options.style as object) ?? {}) },
    })
  const width = drawWidth()
  let chart = draw(width)
  if (fixed) {
    // At one scale, both axes get the same tick step too, unless the code set ticks itself.
    const ticks = sameTicks(chart, options)
    if (ticks) {
      axes = ticks
      chart = draw(width)
    }
  }
  const tall = fixed ? Number(chart.getAttribute?.('height') ?? (chart.querySelector?.('svg') as SVGElement | null)?.getAttribute('height')) : 0
  if (tall > MAX_SQUARE) {
    // The plot area shrinks in both directions alike; the margins stay.
    const across = 72
    const down = 60
    chart = draw(Math.max(200, Math.round(across + ((width - across) * (MAX_SQUARE - down)) / (tall - down))))
  }
  const box = document.createElement('div')
  box.className = 'leq-chart'
  box.append(chart)
  htmlTips(box)
  if (!drawing) {
    slot().append(box)
    typeset(box)
  }
  return box
}

// ---- 3D scenes (three.js) -----------------------------------------------------------------

type Vec = [number, number, number] | number[]
const vec = (p: Vec) => new THREE.Vector3(p[0] ?? 0, p[1] ?? 0, p[2] ?? 0)
const tint = (c?: string | number) => new THREE.Color(typeof c === 'number' ? colors[c % colors.length] : (c ?? colors[0]))

function scene3d({ height, camera: eye = [4.4, 1.6, 1.5], target = [0, 0, 0] }: { height?: number; camera?: Vec; target?: Vec } = {}) {
  const box = document.createElement('div')
  box.className = 'leq-scene'
  slot().append(box)
  const width = drawWidth
  // Beside a column of controls the view is narrower, so it may be squarer.
  const tall = () => height ?? Math.min(360, Math.round(width() * (document.body.classList.contains('leq-right') ? 0.85 : 0.66)))

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
  renderer.setPixelRatio(devicePixelRatio)
  const labels = new CSS2DRenderer()
  labels.domElement.style.position = 'absolute'
  labels.domElement.style.inset = '0'
  labels.domElement.style.pointerEvents = 'none'
  box.append(renderer.domElement, labels.domElement)

  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(35, 1, 0.01, 1000)
  camera.up.set(0, 0, 1) // z points up, as in physics and maths
  camera.position.copy(vec(eye))
  scene.add(new THREE.HemisphereLight(0xffffff, theme.dark ? 0x222222 : 0x888888, 2.2))
  const sun = new THREE.DirectionalLight(0xffffff, 1.2)
  sun.position.set(3, 2, 4)
  scene.add(sun)

  const orbit = new OrbitControls(camera, renderer.domElement)
  orbit.target.copy(vec(target))
  orbit.enableZoom = false // the wheel scrolls the chat
  orbit.enablePan = false
  orbit.addEventListener('change', () => render())

  let queued = false
  function render() {
    if (queued) return
    queued = true
    requestAnimationFrame(() => {
      queued = false
      renderer.render(scene, camera)
      labels.render(scene, camera)
    })
  }
  function size() {
    const w = width()
    const h = tall()
    renderer.setSize(w, h)
    labels.setSize(w, h)
    box.style.height = `${h}px`
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    render()
  }
  size()
  orbit.update()
  addEventListener('resize', size)

  const line = (points: Vec[], color: string | number | undefined, opacity = 1) => {
    const geometry = new THREE.BufferGeometry().setFromPoints(points.map(vec))
    const material = new THREE.LineBasicMaterial({ color: tint(color), transparent: opacity < 1, opacity })
    return new THREE.Line(geometry, material)
  }
  const circle = (radius: number, plane: 'xy' | 'xz' | 'yz', n = 96) =>
    Array.from({ length: n + 1 }, (_, i) => {
      const t = (i / n) * Math.PI * 2
      const [a, b] = [radius * Math.cos(t), radius * Math.sin(t)]
      return plane === 'xy' ? [a, b, 0] : plane === 'xz' ? [a, 0, b] : [0, a, b]
    })

  function labelObject(text: string, at: Vec) {
    const div = document.createElement('div')
    div.className = 'leq-label'
    div.innerHTML = texHtml(text)
    const object = new CSS2DObject(div)
    object.position.copy(vec(at))
    return object
  }

  const s = {
    scene,
    camera,
    THREE,
    render,
    /** Add any three.js object. */
    add(object: THREE.Object3D) {
      scene.add(object)
      render()
      return object
    },
    /** A see-through sphere with its equator and two meridians drawn. */
    sphere({ radius = 1, center = [0, 0, 0], color, opacity = 0.1, grid = true }: { radius?: number; center?: Vec; color?: string | number; opacity?: number; grid?: boolean } = {}) {
      const group = new THREE.Group()
      const ball = new THREE.Mesh(
        new THREE.SphereGeometry(radius, 64, 48),
        new THREE.MeshLambertMaterial({ color: color === undefined ? theme.muted : tint(color), transparent: true, opacity, depthWrite: false }),
      )
      group.add(ball)
      if (grid) for (const plane of ['xy', 'xz', 'yz'] as const) group.add(line(circle(radius, plane), theme.muted, 0.55))
      group.position.copy(vec(center))
      scene.add(group)
      render()
      return { object: group, remove: () => (scene.remove(group), render()) }
    },
    /** Axes through the origin, labelled at their ends (labels may use $maths$). */
    axes({ length = 1.3, labels: names = ['$x$', '$y$', '$z$'] }: { length?: number; labels?: string[] } = {}) {
      const group = new THREE.Group()
      const ends: Vec[] = [[length, 0, 0], [0, length, 0], [0, 0, length]]
      ends.forEach((end, i) => {
        group.add(line([end.map((v) => -v), end], theme.muted, 0.8))
        if (names[i]) group.add(labelObject(names[i], end.map((v) => v * 1.1)))
      })
      scene.add(group)
      render()
      return { object: group }
    },
    /** An arrow from `from` (the origin by default) to `to`; `.set(to, from?)` moves it. */
    arrow(to: Vec, { from = [0, 0, 0], color, width = 0.02, label }: { from?: Vec; color?: string | number; width?: number; label?: string } = {}) {
      const material = new THREE.MeshLambertMaterial({ color: tint(color) })
      const shaft = new THREE.Mesh(new THREE.CylinderGeometry(width, width, 1, 16), material)
      const head = new THREE.Mesh(new THREE.ConeGeometry(width * 3, 1, 24), material)
      const group = new THREE.Group()
      group.add(shaft, head)
      const tag = label ? labelObject(label, to) : undefined
      if (tag) scene.add(tag)
      scene.add(group)
      const set = (end: Vec, start: Vec = from) => {
        from = start
        const a = vec(start)
        const b = vec(end)
        const along = b.clone().sub(a)
        const length = along.length()
        const headLength = Math.min(width * 7, length * 0.4)
        group.visible = length > 1e-6
        if (!group.visible) return render()
        group.position.copy(a)
        group.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), along.clone().normalize())
        shaft.scale.set(1, length - headLength, 1)
        shaft.position.set(0, (length - headLength) / 2, 0)
        head.scale.set(1, headLength, 1)
        head.position.set(0, length - headLength / 2, 0)
        if (tag) tag.position.copy(b.clone().add(along.normalize().multiplyScalar(0.12)))
        render()
      }
      set(to)
      return { object: group, set }
    },
    /** A dot at `at`; `.set(at)` moves it. */
    point(at: Vec, { color, size = 0.04 }: { color?: string | number; size?: number } = {}) {
      const dot = new THREE.Mesh(new THREE.SphereGeometry(size, 20, 16), new THREE.MeshLambertMaterial({ color: tint(color) }))
      dot.position.copy(vec(at))
      scene.add(dot)
      render()
      return { object: dot, set: (p: Vec) => (dot.position.copy(vec(p)), render()) }
    },
    /** A curve through `points`; `.set(points)` redraws it. */
    line(points: Vec[], { color, opacity = 1 }: { color?: string | number; opacity?: number } = {}) {
      let object = line(points, color, opacity)
      scene.add(object)
      render()
      return {
        get object() {
          return object
        },
        set(next: Vec[]) {
          scene.remove(object)
          object.geometry.dispose()
          object = line(next, color, opacity)
          scene.add(object)
          render()
        },
      }
    },
    /** Text with $maths$ at a point; `.set(at, text?)` moves or changes it. */
    label(text: string, at: Vec) {
      const object = labelObject(text, at)
      scene.add(object)
      render()
      return {
        object,
        set(p: Vec, next?: string) {
          object.position.copy(vec(p))
          if (next !== undefined) object.element.innerHTML = texHtml(next)
          render()
        },
      }
    },
    /** The surface z = f(x, y) over x and y ranges. */
    surface(f: (x: number, y: number) => number, { x = [-1, 1], y = [-1, 1], n = 60, color, opacity = 0.85 }: { x?: number[]; y?: number[]; n?: number; color?: string | number; opacity?: number } = {}) {
      const geometry = new THREE.PlaneGeometry(1, 1, n, n)
      const position = geometry.attributes.position
      for (let i = 0; i < position.count; i++) {
        const u = position.getX(i) + 0.5
        const v = position.getY(i) + 0.5
        const px = x[0] + u * (x[1] - x[0])
        const py = y[0] + v * (y[1] - y[0])
        position.setXYZ(i, px, py, f(px, py))
      }
      geometry.computeVertexNormals()
      const mesh = new THREE.Mesh(
        geometry,
        new THREE.MeshLambertMaterial({ color: tint(color), side: THREE.DoubleSide, transparent: opacity < 1, opacity }),
      )
      scene.add(mesh)
      render()
      return { object: mesh }
    },
  }
  return s
}

// ---- Running the model's code -------------------------------------------------------------

const leq = { colors, theme, plot, slider, toggle, select, choice, button, buttons, draw, note, scene3d, layout, fmt, cfmt, tex: texHtml }

/** Runs a visual's code (the frame calls this), then tells the chat whether it drew. */
function run(code: (leq: unknown, Plot: unknown, THREE: unknown, data: unknown) => void) {
  const data = JSON.parse(document.getElementById('leq-data')?.textContent || 'null')
  try {
    code(leq, Plot, THREE, data)
  } catch (error) {
    fail(error)
  }
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      if (failed) return
      if (!output.childNodes.length && !notes.childNodes.length && !controlsRow.childNodes.length) fail(new Error('The code drew nothing: show something with leq.draw, leq.plot or leq.scene3d.'))
      else tell({ kind: 'drawn' })
    }),
  )
}

Object.assign(globalThis, { leq: { ...leq, run }, Plot, THREE })
