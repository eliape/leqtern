<script lang="ts">
  import { untrack } from 'svelte'
  import type { Heading, Pick } from './context'
  import type { ReadingSpot } from './outline'
  import PdfViewer from './PdfViewer.svelte'
  import DocControls from './DocControls.svelte'
  import type { Tool } from './tools'

  type Props = {
    /** The PDF's bytes. */
    data: Uint8Array
    /** The page to open at, e.g. where the reader was last time. */
    startPage?: number
    /** Called as the reader moves to another page, so it can be saved. */
    onpagechange?: (page: number) => void
    /** The zoom to open at (see PdfViewer). */
    startZoom?: number
    /** Called when the reader zooms by hand (see PdfViewer). */
    onzoomchange?: (zoom: number | undefined) => void
    /** Called as the reader scrolls, with the page and spot on it being read. */
    onreadingspot?: (spot: ReadingSpot) => void
    /** Whether this is the open tab. Only the open tab's controls are shown. */
    active?: boolean
    /** Where the controls go: a slot in the tab row, so they share its space. */
    controlsTarget?: HTMLElement
    /** The spot attached to the chat, if it is in this PDF. */
    marker?: Pick
    /** Pixels the chat will take beside the PDF when it opens (see PdfViewer). */
    reserve?: number
    /** Whether the chat is open, and whether the zoom follows it (see PdfViewer). */
    chatOpen?: boolean
    followChat?: boolean
    /** Whether the pinned topics sidebar takes room beside the PDF (see PdfViewer). */
    sidebarPinned?: boolean
    /** What a left click on the PDF does (see PdfViewer). The controls switch it for every tab. */
    tool?: Tool
    ontoolchange?: (tool: Tool) => void
    onpick?: (pick: Pick) => void
    oncontextpick?: (pick: Pick, at: { x: number; y: number }) => void
    onmarkerclick?: () => void
    onerror?: (error: unknown) => void
  }

  let {
    data,
    startPage,
    onpagechange,
    startZoom,
    onzoomchange,
    onreadingspot,
    active = true,
    controlsTarget,
    marker,
    reserve,
    chatOpen,
    followChat,
    sidebarPinned,
    tool,
    ontoolchange,
    onpick,
    oncontextpick,
    onmarkerclick,
    onerror,
  }: Props = $props()

  // Each tab has its own page and zoom, which its controls show while it is open.
  let viewer = $state<PdfViewer>()
  let page = $state(1)
  let pageCount = $state(0)
  let scale = $state(1)

  // Only the page it first opened at: later changes come from this tab's own scrolling.
  const openAt = untrack(() => startPage)
  const openZoom = untrack(() => startZoom)

  // Report the page as the reader scrolls. `page` is read outside untrack so that each new
  // page runs this again (read inside, only the page count did, so the saved page stayed put).
  $effect(() => {
    const current = page
    if (pageCount) untrack(() => onpagechange?.(current))
  })

  /** Move an element into another one (and take it out again when it goes away). */
  function portal(node: HTMLElement, target: HTMLElement) {
    target.appendChild(node)
    return { destroy: () => node.remove() }
  }

  /** Images and text for a question about a spot, or about the page being read when no spot is given. */
  export function capture(pick: Pick = { page }) {
    return viewer?.capture(pick) ?? Promise.resolve(undefined)
  }
  export function reveal(pick: Pick) {
    viewer?.reveal(pick)
  }
  export function outline() {
    return viewer?.outline() ?? Promise.resolve([])
  }
  export function goToHeading(heading: Heading) {
    return viewer?.goToHeading(heading)
  }
  export function spotOf(heading: Heading) {
    return viewer?.spotOf(heading) ?? Promise.resolve(undefined)
  }
  export function zoomIn() {
    viewer?.zoomIn()
  }
  export function zoomOut() {
    viewer?.zoomOut()
  }
  export function fitWidth() {
    viewer?.setZoom('page-width')
  }
</script>

{#if active && controlsTarget}
  <div class="controls-host" use:portal={controlsTarget}>
    <DocControls
      pages={{ page, count: pageCount, go: (n) => viewer?.goToPage(n), previous: () => viewer?.previousPage(), next: () => viewer?.nextPage() }}
      zoom={{ scale, in: () => viewer?.zoomIn(), out: () => viewer?.zoomOut(), set: (z) => viewer?.setZoom(z) }}
      {tool}
      {ontoolchange}
    />
  </div>
{/if}

<!-- PdfViewer fills this box (it positions itself absolutely). -->
<div class="viewer-area">
  <PdfViewer
    bind:this={viewer}
    {data}
    bind:page
    startPage={openAt}
    startZoom={openZoom}
    {onzoomchange}
    bind:pageCount
    bind:scale
    {marker}
    {reserve}
    {chatOpen}
    {followChat}
    {sidebarPinned}
    {tool}
    {onpick}
    {oncontextpick}
    {onmarkerclick}
    {onerror}
    {onreadingspot}
  />
</div>

<style>
  .controls-host {
    display: contents;
  }

  .viewer-area {
    position: absolute;
    inset: 0;
  }
</style>
