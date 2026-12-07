<script lang="ts">
  import { onMount } from 'svelte'

  type Props = { src: string; onclose: () => void }
  let { src, onclose }: Props = $props()
  let backdrop: HTMLDivElement | undefined = $state()
  // Focus goes back where it was, like the app's other dialogs.
  onMount(() => {
    const before = document.activeElement as HTMLElement | null
    backdrop?.focus()
    return () => before?.focus({ preventScroll: true })
  })

  function onkeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onclose()
    }
  }
</script>

<!-- A pasted image at full size. A click anywhere or Escape closes it. -->
<div
  bind:this={backdrop}
  class="preview"
  role="dialog"
  aria-modal="true"
  aria-label="Pasted image"
  tabindex="-1"
  onclick={onclose}
  {onkeydown}
>
  <img {src} alt="Pasted" />
</div>

<style>
  .preview {
    position: fixed;
    inset: 0;
    z-index: 100;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 2rem;
    background: rgb(0 0 0 / 0.7);
    cursor: zoom-out;
    outline: none;
  }
  img {
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
    border-radius: 0.25rem;
    background: #fff;
    box-shadow: 0 0.5rem 2rem rgb(0 0 0 / 0.4);
  }
</style>
