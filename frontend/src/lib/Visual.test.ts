import { render, waitFor } from '@testing-library/svelte'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Visual from './Visual.svelte'
import { dropVisual, splitVisuals } from './markdown'
import { visualDocument } from './visualFrame'

const ID = 'a'.repeat(32)
const theme = { dark: false, text: '#000', muted: '#555', border: '#ccc', surface: '#fff', background: '#eee', accent: '#06c', danger: '#cf222e', font: 'system-ui' }

function backend() {
  const calls: { url: string; body?: string }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: init?.body as string | undefined })
      return new Response(JSON.stringify({ title: 'Bloch sphere', code: 'leq.scene3d()', data: null }))
    }),
  )
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  return calls
}

afterEach(() => vi.unstubAllGlobals())

describe('Visual', () => {
  it('runs the visual in a frame sandboxed to scripts only', async () => {
    backend()
    const { container } = render(Visual, { id: ID })
    await waitFor(() => expect(container.querySelector('iframe')).toBeTruthy())
    const frame = container.querySelector('iframe')!
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts')
    expect(frame.getAttribute('srcdoc')).toContain('leq.scene3d()')
    expect(container.textContent).toContain('Bloch sphere')
  })

  it('tells the backend whether a live visual drew, once, and only from its own frame', async () => {
    const calls = backend()
    const { container } = render(Visual, { id: ID, live: true })
    await waitFor(() => expect(container.querySelector('iframe')).toBeTruthy())
    const frame = container.querySelector('iframe')!
    dispatchEvent(new MessageEvent('message', { data: { leq: true, kind: 'error', message: 'stranger' }, source: window }))
    dispatchEvent(new MessageEvent('message', { data: { leq: true, kind: 'error', message: 'TypeError: x' }, source: frame.contentWindow }))
    dispatchEvent(new MessageEvent('message', { data: { leq: true, kind: 'drawn' }, source: frame.contentWindow }))
    const reports = calls.filter((c) => c.url.endsWith('/report'))
    expect(reports).toHaveLength(1)
    expect(JSON.parse(reports[0].body!)).toEqual({ error: 'TypeError: x' })
  })

  it('sizes itself to what the frame draws', async () => {
    backend()
    const { container } = render(Visual, { id: ID })
    await waitFor(() => expect(container.querySelector('iframe')).toBeTruthy())
    const frame = container.querySelector('iframe')!
    dispatchEvent(new MessageEvent('message', { data: { leq: true, kind: 'size', height: 333 }, source: frame.contentWindow }))
    await waitFor(() => expect(frame.style.height).toBe('333px'))
  })
})

describe('visual text', () => {
  const mark = `![Visual](/api/visuals/${ID})`

  it('cuts an answer into text and the visuals between it', () => {
    expect(splitVisuals(`Look:\n\n${mark}\n\nSee?`)).toEqual([{ text: 'Look:' }, { visual: ID }, { text: 'See?' }])
    expect(splitVisuals('Plain')).toEqual([{ text: 'Plain' }])
    expect(splitVisuals(mark)).toEqual([{ visual: ID }])
  })

  it('drops one visual and keeps the rest', () => {
    const other = `![Visual](/api/visuals/${'b'.repeat(32)})`
    expect(dropVisual(`A\n\n${mark}\n\nB\n\n${other}`, ID)).toBe(`A\n\nB\n\n${other}`)
  })
})

describe('visualDocument', () => {
  it('lets the frame load only the visual library and connect nowhere', () => {
    const page = visualDocument({ title: 't', code: 'x' }, theme, 'http://localhost:5173')
    expect(page).toContain("default-src 'none'")
    expect(page).toContain("connect-src 'none'")
    expect(page).toContain('script-src \'unsafe-inline\' http://localhost:5173/visual/runtime.js')
  })

  it("keeps the code and data from ending their script elements", () => {
    const page = visualDocument({ title: 't', code: 'const s = "</script><b>"', data: ['</script>'] }, theme, 'http://x')
    expect(page).not.toContain('"</script>')
    expect(page.match(/<\/script>/g)).toHaveLength(4)
  })
})
