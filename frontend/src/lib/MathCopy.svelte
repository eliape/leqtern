<!--
  A small copy button that appears by a typeset formula while the pointer is over it, and copies the formula's LaTeX (from KaTeX's annotation). One button
  serves every formula in the app: chat answers, quizzes, hints and flashcards.
-->
<script lang="ts">
  import { onMount } from 'svelte'

  /** How long the button stays after the pointer leaves the formula, so it can be reached. */
  const HIDE_DELAY = 250

  let formula = $state.raw<Element>()
  let x = $state(0)
  let y = $state(0)
  let copied = $state(false)
  /** Whether the button floats above its formula, so its tooltip goes above too, off the formula. */
  let up = $state(false)
  let button = $state<HTMLButtonElement>()
  let hideTimer: ReturnType<typeof setTimeout> | undefined
  let copiedTimer: ReturnType<typeof setTimeout> | undefined

  /** The LaTeX a formula was typeset from, without its $ delimiters. */
  function latexOf(element: Element): string {
    return element.querySelector('annotation[encoding="application/x-tex"]')?.textContent?.trim() ?? ''
  }

  function show(next: Element) {
    clearTimeout(hideTimer)
    if (next !== formula) copied = false
    formula = next
    place()
  }

  function hideSoon() {
    clearTimeout(hideTimer)
    hideTimer = setTimeout(() => (formula = undefined), HIDE_DELAY)
  }

  /** The button's size and its gap from the formula, in pixels. */
  const SIZE = 22
  const GAP = 6
  const WIDE_GAP = 12

  /** The box the button must stay inside: the nearest scrolling area (the chat log, a dialog), else the window. */
  function boundsOf(element: Element): { left: number; top: number; right: number; bottom: number } {
    for (let node = element.parentElement; node; node = node.parentElement) {
      const { overflowY } = getComputedStyle(node)
      if (overflowY === 'auto' || overflowY === 'scroll') return node.getBoundingClientRect()
    }
    return { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight }
  }

  /** The box around the parts of a range on its first line. */
  function firstLine(range: Range): { left: number; top: number; width: number } | undefined {
    const rects = [...(range.getClientRects?.() ?? [])].filter((r) => r.width && r.height)
    if (!rects.length) return undefined
    const top = Math.min(...rects.map((r) => r.top))
    const line = rects.filter((r) => r.top < top + rects[0].height / 2 + 1 || r.top <= top + 4)
    const left = Math.min(...line.map((r) => r.left))
    return { left, top, width: Math.max(...line.map((r) => r.right)) - left }
  }

  /**
   * Place the button by the formula's ink, not its line box. A display formula has room to its
   * right, so the button sits there, centred on its height. An inline formula gets it floating
   * just above, centred, like the Reply button on a selection, or below when there's no room
   * above; either way it stays inside the scrolling area.
   */
  function place() {
    if (!formula?.isConnected) {
      formula = undefined
      return
    }
    // A display formula's box spans the whole answer; the typeset parts inside it don't.
    const range = document.createRange()
    range.selectNodeContents(formula.querySelector('.katex-html') ?? formula)
    // jsdom has no layout for ranges.
    const rect = range.getBoundingClientRect?.() ?? formula.getBoundingClientRect()
    const bounds = boundsOf(formula)
    const clampX = (left: number) => Math.min(Math.max(left, bounds.left + 4), bounds.right - SIZE - 4)
    if (formula.closest('.katex-display') && rect.right + WIDE_GAP + SIZE <= bounds.right - 4) {
      x = rect.right + WIDE_GAP
      y = rect.top + rect.height / 2 - SIZE / 2
      up = false
      return
    }
    // A long inline formula may wrap: the button goes above its first line.
    const first = firstLine(range) ?? rect
    x = clampX(first.left + first.width / 2 - SIZE / 2)
    const above = first.top - GAP - SIZE
    up = above >= bounds.top + 4
    y = up ? above : rect.bottom + GAP
  }

  function onPointerOver(event: PointerEvent) {
    if (event.pointerType === 'touch' || event.buttons) return
    const target = event.target as Element
    if (button?.contains(target)) {
      clearTimeout(hideTimer)
      return
    }
    // Not maths in names and headings (tabs, the outline, the sidebar), which are buttons.
    const next = target.closest?.('.inline-maths') ? null : target.closest?.('.katex')
    if (next && latexOf(next)) show(next)
    else if (formula) hideSoon()
  }

  async function copy() {
    if (!formula) return
    const text = latexOf(formula)
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      // No clipboard API (a page served over plain http): copy through a hidden text box.
      const box = document.createElement('textarea')
      box.value = text
      box.style.position = 'fixed'
      box.style.opacity = '0'
      document.body.append(box)
      box.select()
      document.execCommand('copy')
      box.remove()
    }
    copied = true
    clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => (copied = false), 1500)
  }

  onMount(() => {
    const hide = () => (formula = undefined)
    document.addEventListener('pointerover', onPointerOver)
    // Scrolling moves the formula out from under the button, so it goes until the next hover.
    document.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => {
      document.removeEventListener('pointerover', onPointerOver)
      document.removeEventListener('scroll', hide, true)
      window.removeEventListener('resize', hide)
      clearTimeout(hideTimer)
      clearTimeout(copiedTimer)
    }
  })
</script>

{#if formula}
  <button
    bind:this={button}
    type="button"
    class="icon-button math-copy"
    class:up
    style:left="{x}px"
    style:top="{y}px"
    aria-label={copied ? 'Copied' : 'Copy LaTeX'}
    onpointerleave={hideSoon}
    onclick={copy}
  >
    {#if copied}
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
    {:else}
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <rect x="8.5" y="8.5" width="11" height="11" rx="2" />
        <path d="M15.5 8.5V6.5a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h2" />
      </svg>
    {/if}
    <span class="tip" aria-hidden="true">{copied ? 'Copied' : 'Copy LaTeX'}</span>
  </button>
{/if}

<style>
  .math-copy {
    position: fixed;
    z-index: 40;
    display: grid;
    place-items: center;
    width: 22px;
    height: 22px;
    padding: 0;
    border: 1px solid var(--border);
    border-radius: 0.35rem;
    background: var(--surface);
    color: var(--muted);
    box-shadow: 0 2px 6px rgb(0 0 0 / 0.12);
    cursor: pointer;
    animation: appear 0.12s ease-out;
  }
  .math-copy:hover {
    color: inherit;
    background: var(--hover);
  }
  .math-copy svg {
    width: 0.9rem;
    height: 0.9rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 2;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  /* The tooltip goes below and lines up with the button's right edge (app.css); keep it clear of the button. */
  .math-copy > .tip {
    top: calc(100% + 0.3rem);
  }
  .math-copy.up > .tip {
    top: auto;
    bottom: calc(100% + 0.3rem);
  }
  @keyframes appear {
    from {
      opacity: 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .math-copy {
      animation: none;
    }
  }
</style>
