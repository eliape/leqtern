<script lang="ts">
  import ListDialog from './ListDialog.svelte'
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

  function onkeydown(event: KeyboardEvent) {
    // The menu handles its own keys; Escape anywhere else closes the dialog.
    if (event.key !== 'Escape' || !filterOpen) return false
    closeFilter(true)
    return true
  }

  const rows = $derived(ids.map((id) => ({ key: id, title: workspace.docName(id), meta: meta(id), onpick: () => onpick(id) })))
</script>

<ListDialog
  title="Sources"
  closeLabel="Close sources"
  {onclose}
  {rows}
  empty={topic.docIds.length ? 'All sources are hidden by the filter.' : 'No sources yet.'}
  bind:filterOpen
  bind:filterEl
  onfilter={toggleFilter}
  {onkeydown}
>
  {#snippet menu()}
    <div class="menu-spot">
      <SourceFilterMenu {workspace} {topic} side="left" autofocus={filterKeyboard} onclose={() => closeFilter(true)} />
    </div>
  {/snippet}
</ListDialog>

<style>
  .menu-spot {
    position: absolute;
    top: calc(100% + 0.25rem);
    right: 0;
    z-index: 2;
  }
</style>
