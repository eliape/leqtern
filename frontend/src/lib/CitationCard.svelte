<script lang="ts">
  import type { IndexSection } from './api'
  import type { CardHover } from './cardHover.svelte'
  import type { Cite } from './markdown'
  import type { Workspace } from './workspace.svelte'

  type Props = {
    workspace: Workspace
    hover: CardHover
    /** What the hovered book icon cites. */
    cites: Cite[]
    /** The topic's PDFs; a citation names one by its file name. */
    docIds: string[]
    /** Each PDF's indexed sections, by its id, once fetched. */
    sections: Record<string, IndexSection[]>
    onopen: (cite: Cite) => void
  }

  let { workspace, hover, cites, docIds, sections, onopen }: Props = $props()

  const docOf = (cite: Cite) => docIds.find((id) => workspace.docs[id]?.name === cite.doc)

  /** The heading the cited page falls under: the last one starting on or before it. */
  function sectionOf(cite: Cite): string | undefined {
    const id = docOf(cite)
    if (cite.heading) return undefined
    return id ? sections[id]?.findLast((s) => s.start_page <= cite.page)?.title : undefined
  }

  /** One line per source: its places together, like "pp. 7–8, 12"; a click goes to the first. */
  let lines = $derived.by(() => {
    const bySource = new Map<string, Cite[]>()
    for (const cite of cites) bySource.set(cite.doc, [...(bySource.get(cite.doc) ?? []), cite])
    return [...bySource.values()]
  })

  function pagesOf(places: Cite[]): string {
    const headings = places.filter((c) => c.heading).map((c) => c.heading)
    if (headings.length) return headings.join(', ')
    const many = places.length > 1 || places[0].end
    return (many ? 'pp. ' : 'p. ') + places.map((c) => (c.end ? `${c.page}–${c.end}` : c.page)).join(', ')
  }
</script>

{#if hover.spot}
  <div
    class="citation-card"
    class:below={hover.spot.below}
    role="tooltip"
    style:top="{hover.spot.y}px"
    style:left="{hover.spot.x}px"
    onpointerenter={() => hover.keep()}
    onpointerleave={() => hover.leave()}
  >
    {#each lines as places, i (i)}
      {@const id = docOf(places[0])}
      {@const section = sectionOf(places[0])}
      <button type="button" class="cite" onclick={() => onopen(places[0])}>
        <span class="cite-name">{id ? workspace.docName(id) : places[0].doc}</span>
        <span class="cite-where">{pagesOf(places)}{section ? ` · ${section}` : ''}</span>
      </button>
    {/each}
  </div>
{/if}

<style>
  .citation-card {
    position: fixed;
    z-index: 40;
    box-sizing: border-box;
    width: 13rem;
    padding: 0.25rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    box-shadow: 0 4px 14px rgb(0 0 0 / 0.12);
    /* Centred above the icon; below it when there is no room above. */
    transform: translate(-50%, -100%);
    animation: cite-in 0.12s ease-out;
  }
  .citation-card.below {
    transform: translateX(-50%);
  }
  /* An invisible strip bridges the gap to the icon, so the pointer can cross onto the card. */
  .citation-card::after {
    content: '';
    position: absolute;
    left: 0;
    right: 0;
    top: 100%;
    height: 0.5rem;
  }
  .citation-card.below::after {
    top: auto;
    bottom: 100%;
  }
  @keyframes cite-in {
    from {
      opacity: 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .citation-card {
      animation: none;
    }
  }
  .cite {
    display: block;
    width: 100%;
    padding: 0.3rem 0.5rem;
    border: none;
    border-radius: calc(var(--radius) - 2px);
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .cite:hover,
  .cite:focus-visible {
    background: var(--hover);
  }
  .cite-name {
    display: block;
    font-size: 0.8rem;
    font-weight: 600;
    line-height: 1.3;
    overflow-wrap: anywhere;
  }
  .cite-where {
    display: block;
    margin-top: 0.1rem;
    font-size: 0.72rem;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
