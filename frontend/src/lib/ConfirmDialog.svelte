<script lang="ts">
  type Props = {
    title?: string
    message: string
    /** The button that says yes. Without cancelLabel the dialog is a notice with only this button. */
    confirmLabel: string
    cancelLabel?: string
    /** Red confirm button, for deleting and other steps that can't be undone. */
    destructive?: boolean
    onanswer: (yes: boolean) => void
  }

  let { title, message, confirmLabel, cancelLabel, destructive = false, onanswer }: Props = $props()

  let confirmButton = $state<HTMLButtonElement>()
  // Back to wherever focus was (the menu row or button that asked) once it closes.
  const returnTo = document.activeElement as HTMLElement | null
  $effect(() => {
    confirmButton?.focus()
    return () => {
      if (returnTo?.isConnected) returnTo.focus()
    }
  })

  // Enter confirms and Escape cancels, wherever focus is in the dialog. Neither reaches the app's
  // own shortcuts or the dialog underneath.
  function onkeydown(event: KeyboardEvent) {
    if (event.key === 'Escape' || (event.key === 'Enter' && !event.isComposing)) {
      event.preventDefault()
      event.stopPropagation()
      // Enter on the focused Cancel button still cancels.
      const onCancel = event.key === 'Enter' && (event.target as HTMLElement).classList?.contains('cancel')
      onanswer(event.key === 'Enter' && !onCancel)
    } else if (event.key === 'Tab') {
      // Keep focus on the dialog's buttons.
      const buttons = [...(event.currentTarget as HTMLElement).querySelectorAll<HTMLButtonElement>('button')]
      const at = buttons.indexOf(document.activeElement as HTMLButtonElement)
      event.preventDefault()
      buttons[(at + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length]?.focus()
    }
    event.stopPropagation()
  }
</script>

<div
  class="confirm-backdrop"
  role="presentation"
  onpointerdown={(e) => {
    e.stopPropagation()
    if (e.target === e.currentTarget) onanswer(false)
  }}
  {onkeydown}
>
  <div
    class="card"
    role={cancelLabel ? 'alertdialog' : 'dialog'}
    aria-modal="true"
    aria-labelledby={title ? 'confirm-title' : undefined}
    aria-describedby="confirm-message"
  >
    {#if title}<h2 id="confirm-title">{title}</h2>{/if}
    <p id="confirm-message">{message}</p>
    <div class="buttons">
      {#if cancelLabel}
        <button type="button" class="cancel" onclick={() => onanswer(false)}>{cancelLabel}</button>
      {/if}
      <button type="button" class="yes" class:destructive bind:this={confirmButton} onclick={() => onanswer(true)}>
        {confirmLabel}
      </button>
    </div>
  </div>
</div>

<style>
  .confirm-backdrop {
    position: fixed;
    inset: 0;
    /* Above every other dialog, since one of them may be what asks. */
    z-index: 200;
    display: grid;
    place-items: center;
    padding: 1rem;
    background: rgb(0 0 0 / 0.35);
    animation: fade 120ms ease-out;
  }
  .card {
    width: min(26rem, 100%);
    box-sizing: border-box;
    padding: 1.25rem 1.25rem 1rem;
    border: 1px solid var(--border);
    border-radius: 0.75rem;
    background: var(--surface);
    color: inherit;
    box-shadow: 0 16px 48px rgb(0 0 0 / 0.3);
    animation: rise 120ms ease-out;
  }
  h2 {
    margin: 0 0 0.5rem;
    font-size: 1.05rem;
  }
  p {
    margin: 0;
    font-size: 0.9rem;
    line-height: 1.5;
    overflow-wrap: anywhere;
  }
  .buttons {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
    margin-top: 1.25rem;
  }
  button {
    padding: 0.4rem 0.875rem;
    border: 1px solid transparent;
    border-radius: var(--radius);
    font: inherit;
    font-size: 0.9rem;
    cursor: pointer;
  }
  .cancel {
    border-color: var(--border);
    background: none;
    color: inherit;
  }
  .cancel:hover {
    background: var(--hover);
  }
  .yes {
    background: var(--accent);
    color: #fff;
    font-weight: 600;
  }
  .yes.destructive {
    background: var(--danger-fill);
  }
  .yes:hover {
    filter: brightness(1.08);
  }
  button:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  .yes.destructive:focus-visible {
    outline-color: var(--danger);
  }
  @keyframes fade {
    from {
      opacity: 0;
    }
  }
  @keyframes rise {
    from {
      transform: translateY(6px) scale(0.98);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .confirm-backdrop,
    .card {
      animation: none;
    }
  }
</style>
