<script lang="ts" module>
  import type { VisualSpec as Spec } from './visualFrame'
  // Visuals fetched already: the chat redraws a message's pieces as it streams and ends.
  const fetched = new Map<string, Promise<Spec>>()
</script>

<script lang="ts">
  import { onMount } from 'svelte'
  import { fetchVisual, reportVisual } from './api'
  import { currentTheme, visualDocument, type VisualSpec } from './visualFrame'

  // `live` while its answer is still being written: whether it drew is then reported, so a
  // failed one can go back to the model.
  type Props = { id: string; live?: boolean }
  let { id, live = false }: Props = $props()

  let spec: VisualSpec | undefined = $state()
  let missing = $state(false)
  let theme = $state(currentTheme())
  let height = $state(160)
  let large = $state(false)
  let largeHeight = $state(400)
  let frame: HTMLIFrameElement | undefined = $state()
  let bigFrame: HTMLIFrameElement | undefined = $state()
  let reported = false

  const page = $derived(spec ? visualDocument(spec, theme) : '')

  $effect(() => {
    if (!fetched.has(id)) fetched.set(id, fetchVisual(id))
    fetched.get(id)!.then(
      (visual) => (spec = visual),
      () => {
        fetched.delete(id)
        missing = true
      },
    )
  })

  onMount(() => {
    // Follow the app's theme: the frame is rebuilt in the new colours.
    const retheme = () => {
      const next = currentTheme()
      if (JSON.stringify(next) !== JSON.stringify(theme)) theme = next
    }
    const observer = new MutationObserver(retheme)
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    const media = matchMedia('(prefers-color-scheme: dark)')
    media.addEventListener('change', retheme)

    function onmessage(event: MessageEvent) {
      const message = event.data as { leq?: boolean; kind?: string; height?: number; message?: string }
      if (!message?.leq) return
      const fromSmall = frame && event.source === frame.contentWindow
      const fromBig = bigFrame && event.source === bigFrame.contentWindow
      if (!fromSmall && !fromBig) return
      if (message.kind === 'size' && typeof message.height === 'number') {
        const h = Math.min(Math.max(Math.ceil(message.height), 40), fromBig ? innerHeight * 0.85 : 640)
        if (fromBig) largeHeight = h
        else height = h
      } else if (fromSmall && live && !reported && (message.kind === 'drawn' || message.kind === 'error')) {
        reported = true
        reportVisual(id, message.kind === 'error' ? String(message.message ?? 'error').slice(0, 500) : null)
      }
    }
    addEventListener('message', onmessage)
    return () => {
      observer.disconnect()
      media.removeEventListener('change', retheme)
      removeEventListener('message', onmessage)
    }
  })

  // The large view takes focus, so Escape closes it.
  function focus(node: HTMLElement) {
    node.focus()
  }

  function onkeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      large = false
    }
  }
</script>

{#if missing}
  <div class="visual gone">This visual is no longer available.</div>
{:else if spec}
  <figure class="visual">
    <div class="head">
      {#if spec.title}<span class="title">{spec.title}</span>{/if}
      <button type="button" class="enlarge" aria-label="Open large" onclick={() => (large = true)}>
        <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"
          ><path d="M2 6V2h4M14 6V2h-4M2 10v4h4M14 10v4h-4" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" /></svg
        >
      </button>
    </div>
    <iframe bind:this={frame} title={spec.title || 'Visual'} sandbox="allow-scripts" srcdoc={page} style:height="{height}px"></iframe>
  </figure>
  {#if large}
    <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
    <div use:focus class="backdrop" role="dialog" aria-modal="true" aria-label={spec.title || 'Visual'} tabindex="-1" {onkeydown} onclick={(e) => e.target === e.currentTarget && (large = false)}>
      <div class="sheet">
        <div class="head">
          {#if spec.title}<span class="title">{spec.title}</span>{/if}
          <button type="button" class="enlarge" aria-label="Close" onclick={() => (large = false)}>✕</button>
        </div>
        <iframe bind:this={bigFrame} title={spec.title || 'Visual'} sandbox="allow-scripts" srcdoc={page} style:height="{largeHeight}px"></iframe>
      </div>
    </div>
  {/if}
{:else}
  <div class="visual loading" style:height="{height}px"></div>
{/if}

<style>
  .visual {
    margin: 0.75em 0;
    padding: 0.6rem 0.75rem 0.5rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
  }
  .loading {
    opacity: 0.5;
  }
  .gone {
    color: var(--muted);
    font-size: 0.875em;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    min-height: 1.5rem;
  }
  .title {
    flex: 1;
    font-size: 0.875em;
    font-weight: 600;
  }
  .enlarge {
    margin-left: auto;
    display: grid;
    place-items: center;
    width: 1.5rem;
    height: 1.5rem;
    padding: 0;
    border: none;
    border-radius: 0.3rem;
    background: none;
    color: var(--muted);
    cursor: pointer;
    opacity: 0;
    transition: opacity 0.15s;
  }
  .visual:hover .enlarge,
  .enlarge:focus-visible,
  .sheet .enlarge {
    opacity: 1;
  }
  .enlarge:hover {
    background: var(--hover);
  }
  iframe {
    display: block;
    width: 100%;
    border: none;
    background: transparent;
    color-scheme: normal;
  }
  .backdrop {
    position: fixed;
    inset: 0;
    z-index: 100;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 2rem;
    background: rgb(0 0 0 / 0.55);
    outline: none;
  }
  .sheet {
    width: min(1100px, 92vw);
    max-height: 92vh;
    overflow: auto;
    padding: 0.75rem 1rem;
    border-radius: var(--radius);
    background: var(--surface);
    box-shadow: 0 0.5rem 2rem rgb(0 0 0 / 0.4);
  }
</style>
