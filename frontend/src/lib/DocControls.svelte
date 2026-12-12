<script lang="ts">
  import { formatScale, parsePageInput } from './pages'
  import { type Tool, TOOLS } from './tools'

  /** The tab row's controls. A note has no pages or zoom, so those show greyed out with "–". */
  type Props = {
    pages?: { page: number; count: number; go: (n: number) => void; previous: () => void; next: () => void }
    zoom?: { scale: number; in: () => void; out: () => void; set: (zoom: number | 'page-width' | 'page-fit') => void }
    tool?: Tool
    ontoolchange?: (tool: Tool) => void
  }

  let { pages, zoom, tool, ontoolchange }: Props = $props()

  const DASH = '–'
  let pageInput = $state(DASH)

  // Keep the page box in sync while scrolling.
  $effect(() => {
    pageInput = pages ? String(pages.page) : DASH
  })

  function submitPage(event: SubmitEvent) {
    event.preventDefault()
    if (!pages) return
    const n = parsePageInput(pageInput, pages.count)
    if (n === null) pageInput = String(pages.page)
    else pages.go(n)
  }

  function onZoomSelect(event: Event) {
    const select = event.currentTarget as HTMLSelectElement
    const value = select.value
    zoom?.set(value === 'page-width' || value === 'page-fit' ? value : Number(value))
    // Go back to showing the current zoom percentage.
    select.value = ''
  }
</script>

<div class="controls" role="toolbar" aria-label={pages ? 'PDF controls' : 'Note controls'}>
  <div class="group" role="group" aria-label="Pages">
    <button
      type="button"
      class="chrome-button"
      aria-label="Previous page"
      disabled={!pages || pages.page <= 1}
      onclick={() => pages?.previous()}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7" /></svg>
    </button>
    <button
      type="button"
      class="chrome-button"
      aria-label="Next page"
      disabled={!pages || pages.page >= pages.count}
      onclick={() => pages?.next()}
    >
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M19 12l-7 7-7-7" /></svg>
    </button>
    <form onsubmit={submitPage}>
      <input
        class="page-input"
        aria-label="Page number"
        inputmode="numeric"
        disabled={!pages}
        bind:value={pageInput}
        onblur={() => (pageInput = pages ? String(pages.page) : DASH)}
      />
    </form>
    <span class="count" class:disabled={!pages}>of {pages ? pages.count : DASH}</span>
  </div>

  <span class="divider" aria-hidden="true"></span>

  <div class="group" role="group" aria-label="Zoom">
    <button type="button" class="chrome-button" aria-label="Zoom out" disabled={!zoom} onclick={() => zoom?.out()}>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14" /></svg>
    </button>
    <button type="button" class="chrome-button" aria-label="Zoom in" disabled={!zoom} onclick={() => zoom?.in()}>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
    </button>
    <label class="zoom" class:disabled={!zoom}>
      <select aria-label="Zoom level" disabled={!zoom} onchange={onZoomSelect} value="">
        <option value="" disabled hidden>{zoom ? formatScale(zoom.scale) : DASH}</option>
        <option value="page-width">Fit width</option>
        <option value="page-fit">Fit page</option>
        <option value="0.5">50%</option>
        <option value="1">100%</option>
        <option value="1.5">150%</option>
        <option value="2">200%</option>
      </select>
      <svg class="chevron" viewBox="0 0 16 16" aria-hidden="true"><path d="M4 6l4 4 4-4" /></svg>
    </label>
  </div>

  <span class="divider" aria-hidden="true"></span>

  <!-- The open tool is shaded, like the open tab. -->
  <div class="group tools" role="group" aria-label="Tool">
    {#each TOOLS as t (t.value)}
      <button
        type="button"
        class="chrome-button"
        aria-label={t.label}
        aria-pressed={tool === t.value}
        title={t.title}
        onclick={() => ontoolchange?.(t.value)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d={t.icon} /></svg>
      </button>
    {/each}
  </div>
</div>

<style>
  .controls {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    white-space: nowrap;
    font-size: 0.9rem;
  }

  .group {
    display: flex;
    align-items: center;
    gap: 0.125rem;
  }

  .group form {
    display: contents;
  }

  .divider {
    width: 1px;
    height: 1rem;
    background: var(--border);
  }

  /* Same field as the chat's question box: a frame that lights up in the accent colour. */
  .page-input {
    width: 2.5rem;
    height: 1.75rem;
    box-sizing: border-box;
    margin-left: 0.25rem;
    padding: 0 0.25rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    color: inherit;
    font: inherit;
    text-align: center;
    outline: none;
    transition:
      border-color 0.15s,
      box-shadow 0.15s;
  }
  .page-input:focus {
    border-color: var(--accent);
    box-shadow: var(--ring);
  }

  .count {
    margin-left: 0.25rem;
    color: var(--muted);
  }

  /* Like the chat's model menu: no frame, a hover shade and a small chevron. */
  .zoom {
    position: relative;
    display: flex;
    align-items: center;
    margin-left: 0.25rem;
    border-radius: var(--radius);
    color: var(--muted);
  }
  .zoom:hover,
  .zoom:focus-within {
    background: var(--hover);
    color: inherit;
  }
  .zoom select {
    appearance: none;
    height: 1.75rem;
    padding: 0 1.5rem 0 0.5rem;
    border: none;
    background: none;
    color: inherit;
    font: inherit;
    cursor: pointer;
    outline: none;
  }
  .zoom select option {
    color: initial;
  }
  .zoom:focus-within {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }
  .chevron {
    position: absolute;
    right: 0.4rem;
    width: 0.75rem;
    height: 0.75rem;
    pointer-events: none;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.6;
    stroke-linecap: round;
    stroke-linejoin: round;
  }

  .tools .chrome-button {
    color: var(--muted);
  }
  .tools .chrome-button:hover,
  .tools .chrome-button[aria-pressed='true'] {
    background: var(--hover);
    color: inherit;
  }

  /* A note has no pages or zoom: those controls stay, greyed out. */
  .page-input:disabled,
  .count.disabled,
  .zoom.disabled {
    opacity: 0.45;
  }
  .zoom.disabled:hover {
    background: none;
    color: var(--muted);
  }
  .zoom select:disabled {
    cursor: default;
  }
</style>
