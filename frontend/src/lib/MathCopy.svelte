<!--
  A small copy button that appears at the bottom right corner of a typeset formula while the
  pointer is over it, and copies the formula's LaTeX (from KaTeX's annotation). One button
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
  let beside = $state(false)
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

  /**
   * Put the button at the formula's bottom right corner, measured on the ink rather than its line
   * box: beside a display formula, which has room to its right, and just under an inline one, so
   * it doesn't cover the words after it.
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
    beside = !!formula.closest('.katex-display')
    x = Math.min(rect.right + (beside ? 4 : 0), window.innerWidth - 4)
    y = rect.bottom + (beside ? 0 : 2)
  }

  function onPointerOver(event: PointerEvent) {
    if (event.pointerType === 'touch' || event.buttons) return
    const target = event.target as Element
    if (button?.contains(target)) {
      clearTimeout(hideTimer)
      return
    }
    const next = target.closest?.('.katex')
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
    class:beside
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
    width: 1.4rem;
    height: 1.4rem;
    padding: 0;
    /* Hangs under the formula, lined up with its right edge. */
    transform: translateX(-100%);
    border: 1px solid var(--border);
    border-radius: 0.35rem;
    background: var(--surface);
    color: var(--muted);
    box-shadow: 0 2px 6px rgb(0 0 0 / 0.12);
    cursor: pointer;
    animation: appear 0.12s ease-out;
  }
  /* Beside a display formula, its bottom edge sits on the formula's. */
  .math-copy.beside {
    transform: translateY(-100%);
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
