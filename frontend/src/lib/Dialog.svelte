<script lang="ts">
  import type { Snippet } from 'svelte'

  /**
   * A modal card over a dimmed backdrop: a title (with an optional line under it), buttons
   * beside the ×, and the content. Escape, the × and pressing the backdrop close it; focus
   * goes in on opening and back where it was on closing.
   */
  type Props = {
    title: string
    /** The ×'s label, for screen readers. */
    closeLabel: string
    onclose: () => void
    /** A muted line under the title. */
    subtitle?: Snippet
    /** Buttons left of the ×. */
    actions?: Snippet
    children: Snippet
    /** What takes focus on opening (a selector inside the card); the card itself when none matches. */
    focus?: string
    /** Keys the content handles itself: return true for one it handled. Escape closes otherwise. */
    onkeydown?: (event: KeyboardEvent) => boolean | void
    width?: string
    /** A fixed height; otherwise it fits its content. */
    height?: string
    /** Whether the card scrolls. A list that scrolls itself turns it off, so a menu in the header isn't cut off. */
    scrolls?: boolean
    gap?: string
  }

  let { title, closeLabel, onclose, subtitle, actions, children, focus, onkeydown, width = '44rem', height, scrolls = true, gap = '1rem' }: Props =
    $props()

  const id = $props.id()
  let card = $state<HTMLElement>()
  const returnTo = document.activeElement as HTMLElement | null
  $effect(() => {
    ;((focus && card?.querySelector<HTMLElement>(focus)) || card)?.focus()
    return () => returnTo?.focus?.()
  })

  function keydown(event: KeyboardEvent) {
    if (onkeydown?.(event)) {
      // handled
    } else if (event.key === 'Escape') onclose()
    else return
    event.preventDefault()
    event.stopPropagation()
  }
</script>

<!-- Pressing the dimmed backdrop closes it, like Escape; the × does the same by keyboard. -->
<div class="backdrop" role="presentation" onpointerdown={(e) => e.target === e.currentTarget && onclose()} onkeydown={keydown}>
  <div
    bind:this={card}
    class="card"
    role="dialog"
    aria-modal="true"
    aria-labelledby="{id}-title"
    tabindex="-1"
    style:width="min({width}, 100%)"
    class:fixed={!scrolls}
    style:height={height && `min(${height}, 100%)`}
    style:gap
  >
    <header class:centred={!subtitle}>
      <div class="heading">
        <h2 id="{id}-title">{title}</h2>
        {#if subtitle}<p class="subtitle">{@render subtitle()}</p>{/if}
      </div>
      {@render actions?.()}
      <button type="button" class="chrome-button close" aria-label={closeLabel} onclick={onclose}>×</button>
    </header>
    {@render children()}
  </div>
</div>

<style>
  .backdrop {
    position: fixed;
    inset: 0;
    z-index: 100;
    display: grid;
    place-items: center;
    /* One track the size of the window, so the card's height can't stretch it and shift the card. */
    grid-template: minmax(0, 1fr) / minmax(0, 1fr);
    padding: 1rem;
    background: rgb(0 0 0 / 0.35);
  }
  .card {
    display: flex;
    flex-direction: column;
    max-height: 100%;
    box-sizing: border-box;
    overflow-y: auto;
    padding: 1rem 1.25rem 1.5rem;
    border: 1px solid var(--border);
    border-radius: 0.75rem;
    background: var(--surface);
    box-shadow: 0 16px 48px rgb(0 0 0 / 0.3);
    outline: none;
  }
  .fixed {
    overflow: visible;
  }
  header {
    display: flex;
    align-items: flex-start;
    gap: 0.25rem;
  }
  header.centred {
    align-items: center;
  }
  .heading {
    flex: 1;
    min-width: 0;
  }
  h2 {
    margin: 0;
    font-size: 1.1rem;
  }
  .subtitle {
    margin: 0.125rem 0 0;
    font-size: 0.85rem;
    color: var(--muted);
  }
  .close {
    font-size: 1.25rem;
  }
</style>
