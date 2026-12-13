<script lang="ts">
  import { renderMaths } from './markdown'
  import type { Snippet } from 'svelte'
  import Dialog from './Dialog.svelte'

  /** A row of the list: what it is called, a muted line under it, and what picking it does. */
  export type Row = { key: string; title: string; meta: string; onpick: () => void }

  /**
   * A dialog listing every source or discussion of a topic ("View all"), with a filter button
   * whose menu the caller draws. Pressing outside the open menu closes it.
   */
  type Props = {
    title: string
    closeLabel: string
    onclose: () => void
    rows: Row[]
    /** Shown when there are no rows. */
    empty: string
    /** Whether the filter menu is open; the caller opens it from onfilter. */
    filterOpen: boolean
    /** The filter button and its menu, for the caller to look for items in. */
    filterEl?: HTMLElement
    onfilter: (event: MouseEvent) => void
    /** The filter's menu, shown while it is open. */
    menu: Snippet
    onkeydown?: (event: KeyboardEvent) => boolean | void
  }

  let { title, closeLabel, onclose, rows, empty, filterOpen = $bindable(), filterEl = $bindable(), onfilter, menu, onkeydown }: Props =
    $props()

  $effect(() => {
    if (!filterOpen) return
    const outside = (event: PointerEvent) => {
      if (!filterEl?.contains(event.target as Node)) filterOpen = false
    }
    window.addEventListener('pointerdown', outside, true)
    return () => window.removeEventListener('pointerdown', outside, true)
  })
</script>

<Dialog {title} {closeLabel} {onclose} {onkeydown} height="36rem" scrolls={false}>
  {#snippet actions()}
    <div class="filter-wrap" bind:this={filterEl}>
      <button
        type="button"
        class="chrome-button filter"
        class:pressed={filterOpen}
        aria-label="Filter"
        aria-haspopup="menu"
        aria-expanded={filterOpen}
        onclick={onfilter}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16l-6 7.5V19l-4-2v-4.5z" /></svg>
      </button>
      {#if filterOpen}{@render menu()}{/if}
    </div>
  {/snippet}

  <ul class="rows" aria-label={title}>
    {#each rows as row (row.key)}
      <li>
        <button type="button" onclick={row.onpick}>
          <span class="title"><span class="inline-maths">{@html renderMaths(row.title, { inline: true })}</span></span>
          <span class="meta">{row.meta}</span>
        </button>
      </li>
    {:else}
      <li class="empty">{empty}</li>
    {/each}
  </ul>
</Dialog>

<style>
  .filter svg {
    width: 1rem;
    height: 1rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linejoin: round;
  }
  .filter {
    color: var(--muted);
  }
  .filter:hover,
  .filter.pressed {
    color: inherit;
  }
  .filter-wrap {
    position: relative;
  }
  .rows {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    margin: 0 -0.5rem;
    padding: 0;
    list-style: none;
    scrollbar-width: thin;
  }
  .rows button {
    display: flex;
    flex-direction: column;
    gap: 0.0625rem;
    width: 100%;
    padding: 0.4rem 0.5rem;
    border: none;
    border-radius: var(--radius);
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .rows button:hover,
  .rows button:focus-visible {
    background: var(--hover);
    outline: none;
  }
  .title {
    font-size: 0.9rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .meta {
    font-size: 0.75rem;
    color: var(--muted);
  }
  .empty {
    padding: 0.5rem;
    font-size: 0.85rem;
    color: var(--muted);
  }
</style>
