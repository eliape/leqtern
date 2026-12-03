<script lang="ts">
  import { onMount, tick } from 'svelte'
  import { SOURCE_SORTS, setSourceSort, sourceTypes, toggleSourceType } from './sources'
  import type { Topic, Workspace } from './workspace.svelte'

  type Props = {
    workspace: Workspace
    topic: Topic
    /** Which side Sort by's list opens on: away from the edge the menu sits at. */
    side: 'left' | 'right'
    /** Opened by the keyboard: the first item takes focus. By the pointer, nothing is shaded until hovered. */
    autofocus?: boolean
    /** Escape: close, and give focus back to the button that opened it. */
    onclose: () => void
  }

  let { workspace, topic, side, autofocus = false, onclose }: Props = $props()

  const types = $derived(sourceTypes(workspace, topic))
  const hidden = $derived(topic.sourceView?.hidden ?? [])
  const sort = $derived(topic.sourceView?.sort ?? 'added')

  let menu = $state<HTMLElement>()
  let sortOpen = $state(false)
  let hideTimer: ReturnType<typeof setTimeout> | undefined
  $effect(() => () => clearTimeout(hideTimer))

  const items = (selector: string) => Array.from(menu?.querySelectorAll<HTMLElement>(selector) ?? [])
  const topItems = () => items(':scope > [role^="menuitem"], :scope > .sub > [role="menuitem"]')
  const sortItems = () => items('.sub-menu [role="menuitemradio"]')

  onMount(() => {
    if (autofocus) setTimeout(() => topItems()[0]?.focus())
  })

  async function showSort(focus: boolean) {
    clearTimeout(hideTimer)
    sortOpen = true
    if (!focus) return
    await tick()
    sortItems()[0]?.focus()
  }
  // Leaving the row for its list crosses a small gap, so the list waits a moment before going.
  function leaveSort() {
    hideTimer = setTimeout(() => (sortOpen = false), 150)
  }

  function step(list: HTMLElement[], event: KeyboardEvent): boolean {
    const i = list.indexOf(document.activeElement as HTMLElement)
    if (event.key === 'ArrowDown') list[(i + 1) % list.length]?.focus()
    else if (event.key === 'ArrowUp') list[(i - 1 + list.length) % list.length]?.focus()
    else return false
    return true
  }

  const towards = $derived(side === 'right' ? 'ArrowRight' : 'ArrowLeft')
  const back = $derived(side === 'right' ? 'ArrowLeft' : 'ArrowRight')

  function onkeydown(event: KeyboardEvent) {
    const target = event.target as Element
    if (target.closest('.sub-menu')) {
      if (step(sortItems(), event)) {
        // moved
      } else if (event.key === back || event.key === 'Escape') {
        sortOpen = false
        items('.sub > [role="menuitem"]')[0]?.focus()
      } else return
    } else if (step(topItems(), event)) {
      // moved
    } else if (event.key === towards && target.closest('.sub')) showSort(true)
    else if (event.key === 'Escape') onclose()
    else return
    event.preventDefault()
    event.stopPropagation()
  }
</script>

<div bind:this={menu} class="popup-menu source-filter" role="menu" aria-label="Filter sources" tabindex="-1" {onkeydown}>
  {#each types as type (type)}
    <button
      type="button"
      role="menuitemcheckbox"
      aria-checked={!hidden.includes(type)}
      onclick={() => toggleSourceType(topic, type)}
    >
      <span class="box" aria-hidden="true">
        <svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
      </span>
      <span class="label">{type}</span>
    </button>
  {/each}
  {#if types.length}<div class="divider" role="separator"></div>{/if}
  <div class="sub" role="none" onpointerenter={() => showSort(false)} onpointerleave={leaveSort}>
    <button
      type="button"
      role="menuitem"
      aria-haspopup="menu"
      aria-expanded={sortOpen}
      class:shown={sortOpen}
      onclick={(e) => showSort(e.detail === 0)}
    >
      <span class="label">Sort by</span>
      <span class="current">{SOURCE_SORTS.find((s) => s.id === sort)?.label}</span>
      <svg class="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
    </button>
    {#if sortOpen}
      <div class="popup-menu sub-menu {side}" role="menu" aria-label="Sort by">
        {#each SOURCE_SORTS as s (s.id)}
          <button type="button" role="menuitemradio" aria-checked={sort === s.id} onclick={() => setSourceSort(topic, s.id)}>
            <svg class="check" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>
            <span class="label">{s.label}</span>
          </button>
        {/each}
      </div>
    {/if}
  </div>
</div>

<style>
  .source-filter {
    min-width: 10rem;
  }
  .source-filter > button,
  .sub > button,
  .sub-menu > button {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.3rem 0.5rem;
    border: none;
    border-radius: var(--radius);
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    white-space: nowrap;
    cursor: pointer;
    outline: none;
  }
  /* Shaded under the pointer or the keyboard only, so nothing looks picked when it opens. */
  .source-filter > button:focus,
  .sub-menu > button:focus {
    background: none;
  }
  .source-filter > button:hover,
  .source-filter > button:focus-visible,
  .sub > button:hover,
  .sub > button:focus-visible,
  .sub > button.shown,
  .sub-menu > button:hover,
  .sub-menu > button:focus-visible {
    background: var(--hover);
  }
  .sub {
    position: relative;
    display: flex;
    flex-direction: column;
  }
  .label {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  /* The order in use, greyed like the arrow beside it. */
  .chevron,
  .current {
    color: var(--muted);
  }
  .divider {
    height: 1px;
    margin: 0.25rem 0.375rem;
    background: var(--border);
  }
  /* A small checkbox: an outlined square, ticked while the type shows. */
  .box {
    display: grid;
    place-items: center;
    width: 0.9rem;
    height: 0.9rem;
    border: 1px solid var(--muted);
    border-radius: 0.25rem;
    box-sizing: border-box;
  }
  .box svg {
    width: 0.7rem;
    height: 0.7rem;
    visibility: hidden;
  }
  [aria-checked='true'] .box {
    border-color: var(--accent);
    background: var(--accent);
    color: var(--surface);
  }
  [aria-checked='true'] .box svg {
    visibility: visible;
  }
  .check {
    visibility: hidden;
  }
  [aria-checked='true'] .check {
    visibility: visible;
  }
  .sub-menu {
    position: absolute;
    top: -0.25rem;
    width: max-content;
    min-width: 8rem;
  }
  .sub-menu.right {
    left: calc(100% + 0.25rem);
  }
  .sub-menu.left {
    right: calc(100% + 0.25rem);
  }
</style>
