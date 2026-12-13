<script lang="ts">
  import SourceFilterMenu from './SourceFilterMenu.svelte'
  import { listedSources, sourceType } from './sources'
  import type { Topic, Workspace } from './workspace.svelte'

  type Props = {
    workspace: Workspace
    /** The topic whose "View all" opened it. Its filter is the sidebar's: changing one changes both. */
    topic: Topic
    /** A source was picked: open it. */
    onpick: (id: string) => void
    onclose: () => void
  }

  let { workspace, topic, onpick, onclose }: Props = $props()

  const ids = $derived(listedSources(workspace, topic))

  function meta(id: string): string {
    const pages = workspace.indexing[id]?.pageCount
    return pages ? `${sourceType(workspace, id)} · ${pages} ${pages === 1 ? 'page' : 'pages'}` : sourceType(workspace, id)
  }

  let filterOpen = $state(false)
  let filterKeyboard = $state(false)
  let filterEl = $state<HTMLElement>()

  function toggleFilter(event: MouseEvent) {
    filterKeyboard = event.detail === 0
    filterOpen = !filterOpen
  }
  function closeFilter(refocus = false) {
    filterOpen = false
    if (refocus) filterEl?.querySelector<HTMLElement>('.filter')?.focus()
  }

  $effect(() => {
    if (!filterOpen) return
    const outside = (event: PointerEvent) => {
      if (!filterEl?.contains(event.target as Node)) closeFilter()
    }
    window.addEventListener('pointerdown', outside, true)
    return () => window.removeEventListener('pointerdown', outside, true)
  })

  function onkeydown(event: KeyboardEvent) {
    // The menu handles its own keys; Escape anywhere else closes the dialog.
    if (event.key !== 'Escape') return
    event.preventDefault()
    event.stopPropagation()
    if (filterOpen) closeFilter(true)
    else onclose()
  }

  let card = $state<HTMLElement>()
  // Back to wherever focus was (the View all row) once it closes.
  const returnTo = document.activeElement as HTMLElement | null
  $effect(() => {
    card?.focus()
    return () => returnTo?.focus?.()
  })
</script>

<!-- Pressing the dimmed backdrop closes it, like Escape; the × does the same by keyboard. -->
<div class="backdrop" role="presentation" onpointerdown={(e) => e.target === e.currentTarget && onclose()} {onkeydown}>
  <div bind:this={card} class="card" role="dialog" aria-modal="true" aria-labelledby="sources-title" tabindex="-1">
    <header>
      <h2 id="sources-title">Sources</h2>
      <div class="filter-wrap" bind:this={filterEl}>
        <button
          type="button"
          class="chrome-button filter"
          class:pressed={filterOpen}
          aria-label="Filter"
          aria-haspopup="menu"
          aria-expanded={filterOpen}
          onclick={toggleFilter}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16l-6 7.5V19l-4-2v-4.5z" /></svg>
        </button>
        {#if filterOpen}
          <div class="menu-spot">
            <SourceFilterMenu {workspace} {topic} side="left" autofocus={filterKeyboard} onclose={() => closeFilter(true)} />
          </div>
        {/if}
      </div>
      <button type="button" class="chrome-button close" aria-label="Close sources" onclick={onclose}>×</button>
    </header>

    <ul class="rows" aria-label="Sources">
      {#each ids as id (id)}
        <li>
          <button type="button" onclick={() => onpick(id)}>
            <span class="title">{workspace.docName(id)}</span>
            <span class="meta">{meta(id)}</span>
          </button>
        </li>
      {:else}
        <li class="empty">{topic.docIds.length ? 'All sources are hidden by the filter.' : 'No sources yet.'}</li>
      {/each}
    </ul>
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
  /* Like the Discussions dialog: only the list scrolls, so the filter menu isn't cut off. */
  .card {
    display: flex;
    flex-direction: column;
    gap: 1rem;
    width: min(44rem, 100%);
    height: min(36rem, 100%);
    box-sizing: border-box;
    padding: 1rem 1.25rem 1.5rem;
    border: 1px solid var(--border);
    border-radius: 0.75rem;
    background: var(--surface);
    box-shadow: 0 16px 48px rgb(0 0 0 / 0.3);
    outline: none;
  }
  header {
    display: flex;
    align-items: center;
    gap: 0.25rem;
  }
  h2 {
    flex: 1;
    margin: 0;
    font-size: 1.1rem;
  }
  .close {
    font-size: 1.25rem;
  }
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
  .menu-spot {
    position: absolute;
    top: calc(100% + 0.25rem);
    right: 0;
    z-index: 2;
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
