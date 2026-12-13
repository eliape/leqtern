<!--
  Stands in for a quiz or a visual while the model writes it: the final card's shape, shimmering,
  with the title in its place once the model has written it (titles come first in both).
-->
<script lang="ts">
  import type { PendingCard } from './api'

  let { pending }: { pending: PendingCard } = $props()
</script>

{#snippet title()}
  {#if pending.title}
    <span class="title">{pending.title}</span>
  {:else}
    <span class="bar title-bar"></span>
  {/if}
{/snippet}

{#if pending.card === 'visual'}
  <div class="visual" role="status" aria-label={pending.title ? `Drawing ${pending.title}` : 'Drawing a visual'}>
    <div class="head">{@render title()}</div>
    <div class="bar drawing"></div>
  </div>
{:else}
  <div class="quiz" role="status" aria-label={pending.title ? `Writing a quiz: ${pending.title}` : 'Writing a quiz'}>
    <div class="head">
      {@render title()}
      <span class="bar progress"></span>
    </div>
    <span class="bar line"></span>
    <span class="bar line short"></span>
    <div class="choices">
      {#each [0.55, 0.7, 0.45, 0.6] as width, i (i)}
        <div class="choice"><span class="bar" style:width="{width * 100}%"></span></div>
      {/each}
    </div>
  </div>
{/if}

<style>
  /* The visual's frame, as Visual.svelte draws it. */
  .visual {
    margin: 0.75em 0;
    padding: 0.6rem 0.75rem 0.5rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
  }
  .visual .head {
    min-height: 1.5rem;
  }
  .visual .title {
    font-size: 0.875em;
  }
  .drawing {
    display: block;
    height: 14rem;
    margin: 0.4rem 0 0.25rem;
  }

  /* The quiz's head, question and choices, as QuizCard.svelte lays them out. */
  .quiz {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    margin-top: 0.25rem;
  }
  .head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem;
  }
  .title {
    font-weight: 600;
    animation: fade-in 300ms ease-out both;
  }
  .title-bar {
    width: 9rem;
    height: 0.9rem;
  }
  .progress {
    width: 5rem;
    height: 0.7rem;
  }
  .line {
    height: 0.85rem;
  }
  .line.short {
    width: 65%;
  }
  .choices {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    margin-top: 0.25rem;
  }
  .choice {
    display: flex;
    align-items: center;
    height: 2.3rem;
    padding: 0 0.55rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
  }
  .choice .bar {
    height: 0.75rem;
  }

  /* Gray placeholders with a light band sweeping across, like the "Thinking…" line. */
  .bar {
    display: block;
    border-radius: 0.3rem;
    background: linear-gradient(
        90deg,
        transparent 35%,
        color-mix(in srgb, var(--surface) 70%, transparent) 50%,
        transparent 65%
      )
      0 0 / 300% 100%,
      color-mix(in srgb, var(--muted) 18%, var(--surface));
    animation: shimmer 1.6s linear infinite;
  }
  @keyframes shimmer {
    from {
      background-position: 100% 0, 0 0;
    }
    to {
      background-position: 0 0, 0 0;
    }
  }
  @keyframes fade-in {
    from {
      opacity: 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .bar,
    .title {
      animation: none;
    }
  }
</style>
