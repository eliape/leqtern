<script lang="ts">
  import { onMount, tick, untrack } from 'svelte'
  import { BackendError, fetchNote, saveNote } from './api'
  import type { Capture, Heading, Pick } from './context'
  import { renderMarkdown, selectedMarkdown } from './markdown'
  import { noteSections, onFlush, toggleTask } from './notes'
  import type { ReadingSpot } from './outline'
  import type { Tool } from './tools'
  import type { Workspace } from './workspace.svelte'

  type Props = {
    workspace: Workspace
    /** The note's tab id. */
    docId: string
    /** Whether this is the open tab. */
    active?: boolean
    /** Right-clicking the note (or its selected text) in reading mode: the section and the selection. */
    oncontextpick?: (pick: Pick, at: { x: number; y: number }) => void
    /** What a left click does in reading mode: with Click to ask, it attaches the section (or selection). */
    tool?: Tool
    onpick?: (pick: Pick) => void
    /** Called as the reader scrolls, with the section being read (as `page`). */
    onreadingspot?: (spot: ReadingSpot) => void
  }

  let { workspace, docId, active = true, tool, onpick, oncontextpick, onreadingspot }: Props = $props()

  const SAVE_AFTER_MS = 700
  const FLASH_MS = 1600

  const serverId = $derived(workspace.indexing[docId]?.serverId)
  const editing = $derived(!!workspace.noteEditing[docId])

  let text = $state('')
  let revision = $state<number>()
  let loaded = $state(false)
  let problem = $state('')
  let saveError = $state('')
  // Typed but not saved yet.
  let dirty = false
  let saveTimer: ReturnType<typeof setTimeout> | undefined
  let saving: Promise<void> | undefined

  let scroller = $state<HTMLElement>()
  let editor = $state<HTMLTextAreaElement>()
  let flashed = $state<number>()

  const sections = $derived(noteSections(text))
  // Task lists ("- [ ] …") render as checkboxes, which can be ticked in the note (not in answers).
  const rendered = $derived(sections.map((s) => renderMarkdown(s.text).replaceAll(' disabled="" type="checkbox"', ' type="checkbox"')))

  /** Ticking a task box flips its "[ ]" in the note's text, and saves straight away. */
  function onTaskClick(event: MouseEvent) {
    const box = event.target
    if (!(box instanceof HTMLInputElement) || box.type !== 'checkbox') return
    const section = box.closest<HTMLElement>('[data-section]')
    const n = Number(section?.dataset.section)
    const target = sections[n - 1]
    if (!section || !target) return
    const index = [...section.querySelectorAll('input[type=checkbox]')].indexOf(box)
    const changed = toggleTask(target.text, index)
    if (changed === undefined) return event.preventDefault()
    const at = offsets()[n - 1]
    typed(text.slice(0, at) + changed + text.slice(at + target.text.length))
    void flush()
  }

  async function load() {
    if (!serverId) return
    try {
      const note = await fetchNote(serverId)
      text = note.text
      revision = note.revision
      loaded = true
      problem = ''
    } catch (error) {
      problem = `Could not load this note (${error instanceof Error ? error.message : String(error)}).`
    }
  }

  onMount(() => {
    void load()
    const stop = onFlush(flush)
    return () => {
      stop()
      void flush()
    }
  })

  // An edit from the chat: load it, and show where it landed.
  $effect(() => {
    const change = workspace.noteChanges[docId]
    if (!change) return
    untrack(async () => {
      if (revision !== undefined && change.revision <= revision) return
      await flush()
      await load()
      if (change.section && !editing) {
        const n = sections.find((s) => s.title === change.section)?.number
        if (n) flash(n)
      }
    })
  })

  function typed(value: string) {
    text = value
    dirty = true
    saveError = ''
    clearTimeout(saveTimer)
    saveTimer = setTimeout(() => void flush(), SAVE_AFTER_MS)
  }

  /** Save what was typed now, rather than after the pause. */
  async function flush(): Promise<void> {
    clearTimeout(saveTimer)
    if (saving) await saving
    if (!dirty || !serverId) return
    dirty = false
    const id = serverId
    const value = text
    saving = (async () => {
      try {
        let saved
        try {
          saved = await saveNote(id, value, revision)
        } catch (error) {
          // The chat changed the note while it was being typed in: what is on screen wins.
          if (!(error instanceof BackendError && error.status === 409)) throw error
          saved = await saveNote(id, value, undefined)
        }
        revision = saved.revision
        workspace.noteTyped(docId, value)
      } catch (error) {
        dirty = true
        saveError = `Not saved: ${error instanceof Error ? error.message : String(error)}`
      } finally {
        saving = undefined
      }
    })()
    await saving
  }

  // Switching between reading and editing keeps the place: the section at the top of the view
  // and how far into it, in the other mode's layout.
  type Place = { section: number; into: number }

  async function toggleMode() {
    if (editing) {
      const place = editorPlace()
      await flush()
      workspace.noteEditing[docId] = false
      await tick()
      if (place) holdScroll(() => scroller, () => readingTop(place))
    } else {
      const place = readingPlace()
      workspace.noteEditing[docId] = true
      await tick()
      if (!editor) return
      // The caret goes on the first line in view, so a browser that scrolls to the caret
      // when the editor gets focus (Firefox, Safari) lands in the same place.
      const at = place ? caretAt(place) : 0
      editor.setSelectionRange(at, at)
      editor.focus({ preventScroll: true })
      const tops = editorSectionTops()
      holdScroll(() => editor, () => (place ? topOf(tops, place, editor?.scrollHeight ?? 0) : 0))
    }
  }

  /**
   * Scroll to a place now and again over the next few frames, as browsers can still move a
   * view that has just appeared (or a textarea that just got focus) after this runs.
   */
  function holdScroll(view: () => HTMLElement | undefined, top: () => number) {
    const apply = () => {
      const el = view()
      if (el) el.scrollTop = top()
    }
    apply()
    let frames = 0
    const again = () => {
      apply()
      if (++frames < 3) requestAnimationFrame(again)
    }
    requestAnimationFrame(again)
    setTimeout(apply, 120)
  }

  /** The start of the line a place falls on in the note's text. */
  function caretAt(place: Place): number {
    const starts = offsets()
    const start = starts[place.section - 1] ?? 0
    const end = starts[place.section] ?? text.length
    const at = Math.round(start + place.into * (end - start))
    const line = text.lastIndexOf('\n', at - 1) + 1
    return Math.max(start, Math.min(line, text.length))
  }

  /** Where each section starts in the note's text. */
  function offsets(): number[] {
    let from = 0
    return sections.map((section) => {
      const found = text.indexOf(section.text, from)
      if (found === -1) return from
      from = found + section.text.length
      return found
    })
  }

  /** The y of a place, from the tops of the sections in that layout. */
  function topOf(tops: number[], place: Place, end: number): number {
    if (place.section === 1 && place.into === 0) return 0
    const top = tops[place.section - 1] ?? 0
    const next = tops[place.section] ?? end
    return top + place.into * (next - top)
  }

  /** The place from the tops of the sections in a layout, at scroll position y. */
  function placeAt(tops: number[], y: number, end: number): Place | undefined {
    if (!tops.length || y <= 0) return undefined
    let i = 0
    while (i + 1 < tops.length && tops[i + 1] <= y) i++
    const next = tops[i + 1] ?? end
    return { section: i + 1, into: next > tops[i] ? Math.min(1, Math.max(0, (y - tops[i]) / (next - tops[i]))) : 0 }
  }

  function readingTops(): number[] {
    if (!scroller) return []
    const base = scroller.getBoundingClientRect().top - scroller.scrollTop
    return [...scroller.querySelectorAll<HTMLElement>('[data-section]')].map((el) => el.getBoundingClientRect().top - base)
  }

  function readingPlace(): Place | undefined {
    return scroller && placeAt(readingTops(), scroller.scrollTop, scroller.scrollHeight)
  }

  function readingTop(place: Place): number {
    return scroller ? topOf(readingTops(), place, scroller.scrollHeight) : 0
  }

  function editorPlace(): Place | undefined {
    return editor && placeAt(editorSectionTops(), editor.scrollTop, editor.scrollHeight)
  }

  /**
   * Where each section starts in the editor, in pixels from the top of its text. A textarea can't
   * say where a character is, so the text is laid out again in a hidden copy with the same styles.
   */
  function editorSectionTops(): number[] {
    if (!editor) return []
    const style = getComputedStyle(editor)
    const copy = document.createElement('div')
    for (const name of ['boxSizing', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'tabSize'] as const) {
      copy.style[name] = style[name]
    }
    Object.assign(copy.style, { position: 'absolute', visibility: 'hidden', top: '0', left: '0', whiteSpace: 'pre-wrap', overflowWrap: 'break-word' })
    copy.style.width = `${editor.clientWidth}px`
    const starts = offsets()
    const marks = starts.map((start, i) => {
      copy.append(text.slice(i ? starts[i - 1] : 0, start))
      const mark = document.createElement('span')
      copy.append(mark)
      return mark
    })
    copy.append(text.slice(starts.at(-1) ?? 0))
    editor.parentElement?.append(copy)
    const tops = marks.map((mark) => mark.offsetTop)
    copy.remove()
    return tops
  }

  // A new note opens ready to type.
  $effect(() => {
    if (editing && loaded && active && editor && document.activeElement !== editor) {
      untrack(() => {
        if (!text) editor?.focus()
      })
    }
  })

  /** The section at the top of the view (as a section number), when reading. */
  function currentSection(): number | undefined {
    if (!scroller) return undefined
    const top = scroller.getBoundingClientRect().top + 8
    let current: number | undefined
    for (const el of scroller.querySelectorAll<HTMLElement>('[data-section]')) {
      if (el.getBoundingClientRect().top <= top || current === undefined) current = Number(el.dataset.section)
      else break
    }
    return current
  }

  function scrollToSection(n: number, behavior: ScrollBehavior = 'smooth') {
    scroller?.querySelector(`[data-section="${n}"]`)?.scrollIntoView?.({ block: 'start', behavior })
  }

  function flash(n: number) {
    scrollToSection(n)
    flashed = n
    setTimeout(() => {
      if (flashed === n) flashed = undefined
    }, FLASH_MS)
  }

  function onScroll() {
    const n = currentSection()
    if (n) onreadingspot?.({ page: n, y: 0 })
  }

  /** The section under the pointer (or where the selection starts), with the selected text. */
  function pickAt(target: Element): Pick {
    const selection = window.getSelection()
    const range = selection && !selection.isCollapsed ? selection.getRangeAt(0) : undefined
    const inside = range && scroller?.contains(range.commonAncestorContainer)
    const start = inside ? range.startContainer : target
    const element = start instanceof Element ? start : start.parentElement
    const section = Number(element?.closest<HTMLElement>('[data-section]')?.dataset.section ?? currentSection() ?? 1)
    const picked = inside ? selectedMarkdown(range) : undefined
    return { page: section, ...(picked && { selection: picked }) }
  }

  function onContextMenu(event: MouseEvent) {
    if (editing || !oncontextpick) return
    event.preventDefault()
    oncontextpick(pickAt(event.target as Element), { x: event.clientX, y: event.clientY })
  }

  // With Click to ask, a click (or a finished selection) attaches its section, as on a PDF page.
  function onPointerUp(event: PointerEvent) {
    if (editing || tool !== 'ask' || event.button !== 0 || !(event.target instanceof Element)) return
    if (event.target.closest('a, button, input, textarea')) return
    onpick?.(pickAt(event.target))
  }

  /** What a question about the note sees: the section (and selection) asked about, or the one being read. */
  export function capture(pick?: Pick): Promise<Capture | undefined> {
    const n = pick?.page ?? currentSection() ?? 1
    const section = sections[n - 1]
    if (!section) return Promise.resolve(undefined)
    const label = section.title || '(start)'
    return Promise.resolve({
      kind: 'note',
      page: n,
      pageLabel: label,
      section: section.title || undefined,
      ...(n === 1 && section.level === 1 && { title: true }),
      ...(pick?.selection && { selection: pick.selection }),
      pageTexts: [{ page: n, label, text: section.text }],
    })
  }

  /** Go to a section, by its heading when given (citations name it), else by number. */
  export function reveal(target: Pick & { heading?: string }) {
    const wanted = target.heading?.trim().toLowerCase()
    const n = (wanted && sections.find((s) => s.title.toLowerCase() === wanted)?.number) || target.page
    if (editing) {
      workspace.noteEditing[docId] = false
      tick().then(() => flash(n))
    } else flash(n)
  }

  /** The note's headings, for the outline. */
  export function outline(): Promise<Heading[]> {
    return Promise.resolve(sections.filter((s) => s.title).map((s) => ({ title: s.title, page: s.number, level: s.level })))
  }

  export function goToHeading(heading: Heading) {
    reveal({ page: heading.page, heading: heading.title })
  }
</script>

<div class="note">
  {#if problem}
    <div class="empty">
      <p>{problem}</p>
      <button type="button" onclick={load}>Try again</button>
    </div>
  {:else if editing}
    <textarea
      bind:this={editor}
      class="editor"
      value={text}
      aria-label={`Edit ${workspace.docName(docId)}`}
      placeholder={'# Title\n\nWrite in Markdown, with maths in $…$ or $$…$$.'}
      oninput={(e) => typed(e.currentTarget.value)}
      onblur={() => void flush()}
    ></textarea>
  {:else}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="scroller" class:ask={tool === 'ask'} bind:this={scroller} onscroll={onScroll} oncontextmenu={onContextMenu} onpointerup={onPointerUp} onclick={onTaskClick}>
      <article class="note-body">
        {#each sections as section, i (i)}
          <section data-section={section.number} class:flash={flashed === section.number}>{@html rendered[i]}</section>
        {:else}
          {#if loaded}
            <p class="blank">This note is empty. Click the pen to write in it.</p>
          {/if}
        {/each}
      </article>
    </div>
  {/if}

  <div class="mode-card">
    {#if saveError}<span class="save-error" title={saveError}>Not saved</span>{/if}
    <button
      type="button"
      class="icon-button"
      aria-label={editing ? 'Read' : 'Edit'}
      title={editing ? 'Read' : 'Edit'}
      onclick={toggleMode}
      disabled={!loaded}
    >
      {#if editing}
        <!-- An eye. -->
        <svg viewBox="0 0 24 24" aria-hidden="true"
          ><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></svg
        >
      {:else}
        <!-- A pen. -->
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" /><path d="M14.5 5.5l3 3" /></svg>
      {/if}
    </button>
  </div>
</div>

<style>
  .note {
    position: relative;
    height: 100%;
    background: var(--surface);
  }
  .scroller {
    height: 100%;
    overflow-y: auto;
  }
  /* With Click to ask, the pointer is a hand over the text, as over a PDF page. */
  .scroller.ask .note-body {
    cursor: pointer;
  }
  .note-body {
    box-sizing: border-box;
    max-width: 46rem;
    margin: 0 auto;
    padding: 2.5rem 3.5rem 6rem;
    line-height: 1.65;
  }
  .editor {
    box-sizing: border-box;
    display: block;
    width: 100%;
    height: 100%;
    padding: 2.5rem max(3.5rem, calc((100% - 46rem) / 2 + 3.5rem)) 6rem;
    border: none;
    outline: none;
    resize: none;
    background: var(--surface);
    color: inherit;
    font: 0.95rem/1.65 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  }
  /* Constant room to the tab row above and to the window's edge (or the chat) on the right. */
  .mode-card {
    position: absolute;
    top: 0.75rem;
    right: 0.75rem;
    z-index: 2;
    display: flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.2rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    box-shadow: 0 2px 8px rgb(0 0 0 / 0.08);
  }
  .save-error {
    padding-left: 0.35rem;
    color: var(--danger);
    font-size: 0.8rem;
  }
  .blank {
    color: var(--muted);
  }
  section {
    border-radius: 0.375rem;
    transition: background-color 0.6s ease-out;
  }
  section.flash {
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    transition: none;
  }
  .empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 100%;
    gap: 0.5rem;
  }

  .note-body :global(:first-child) {
    margin-top: 0;
  }
  .note-body :global(p),
  .note-body :global(ul),
  .note-body :global(ol),
  .note-body :global(pre),
  .note-body :global(table),
  .note-body :global(blockquote) {
    margin: 0 0 1em;
  }
  .note-body :global(ul),
  .note-body :global(ol) {
    padding-left: 1.4em;
  }
  .note-body :global(li + li) {
    margin-top: 0.35em;
  }
  .note-body :global(h1),
  .note-body :global(h2),
  .note-body :global(h3),
  .note-body :global(h4) {
    font-weight: 600;
    line-height: 1.3;
    margin: 1.4em 0 0.5em;
  }
  .note-body :global(h1) {
    font-size: 1.6em;
  }
  .note-body :global(h2) {
    font-size: 1.3em;
  }
  .note-body :global(h3) {
    font-size: 1.1em;
  }
  .note-body :global(code) {
    font-size: 0.9em;
    padding: 0.1em 0.3em;
    border-radius: 0.25rem;
    background: var(--hover);
  }
  .note-body :global(pre) {
    padding: 0.5em 0.75em;
    border-radius: 0.375rem;
    background: var(--hover);
    overflow-x: auto;
  }
  .note-body :global(pre code) {
    padding: 0;
    background: none;
  }
  .note-body :global(blockquote) {
    padding-left: 0.75em;
    border-left: 3px solid var(--border);
    color: var(--muted);
  }
  .note-body :global(table) {
    border-collapse: collapse;
    display: block;
    overflow-x: auto;
  }
  .note-body :global(th),
  .note-body :global(td) {
    border: 1px solid var(--border);
    padding: 0.25em 0.5em;
  }
  .note-body :global(a) {
    color: var(--accent);
  }
  .note-body :global(.math-display) {
    overflow-x: auto;
    overflow-y: hidden;
    margin: 0 0 1em;
  }
  .note-body :global(span.math-display) {
    display: block;
  }
  .note-body :global(.katex) {
    font-size: 1.1em;
  }
</style>
