<script lang="ts">
  import { BOOK_ICON, citeLabel, renderMaths } from './markdown'
  import { CODE_STEP, ongoing, sourceStep, stepLabel } from './steps'
  import type { ChatMessage, Topic, Workspace } from './workspace.svelte'

  /**
   * What the model did while answering, one line each under its thinking: the sources it
   * looked up (with a book icon for the places it read), and the code it ran, folded away.
   */
  type Props = {
    workspace: Workspace
    topic: Topic
    message: ChatMessage
    /** The topic's PDF names. */
    docNames: string[]
  }
  let { workspace, topic, message, docNames }: Props = $props()
  const steps = $derived(message.steps ?? [])
</script>

<ul class="steps" aria-label="Looked up">
  {#each steps as step, i (i)}
    {@const running = message.status === 'streaming' && i === steps.length - 1}
    {@const source = sourceStep(step, docNames)}
    {#if source}
      {@const id = topic.docIds.find((d) => workspace.docs[d]?.name === source.doc)}
      <li>
        {source.verb} <span class="inline-maths">{@html renderMaths(id ? workspace.docName(id) : source.doc, { inline: true })}</span
        >{#if source.cites?.[0]?.heading}, § <span class="inline-maths">{@html renderMaths(source.cites[0].heading, { inline: true })}</span
          >{source.more ?? ''}{/if}{#if source.cites?.length}<button
            type="button"
            class="citation cite-icon"
            data-doc={source.doc}
            data-page={source.cites[0].page}
            data-cites={JSON.stringify(source.cites)}
            aria-label={source.cites.map((c) => citeLabel(c, id ? workspace.docName(id) : undefined)).join('; ')}>{@html BOOK_ICON}</button
          >{/if}
      </li>
    {:else if step === CODE_STEP}
      <!-- The code the model ran here and what it printed, folded away. -->
      {@const run = message.runs?.[steps.slice(0, i).filter((s) => s === CODE_STEP).length]}
      <li class="code-step">
        <details class="fold">
          <summary>
            <span class:thinking={running}>{stepLabel(step, running)}</span>
            <svg class="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
          </summary>
          {#each run?.code ?? [] as code, k (k)}<pre class="code">{code}</pre>{/each}
          {#if run?.output.length}<pre class="code output">{run.output.join('\n')}</pre>{/if}
        </details>
      </li>
    {:else}
      <li><span class="inline-maths" class:thinking={running && ongoing(step)}>{@html renderMaths(stepLabel(step, running), { inline: true })}</span></li>
    {/if}
  {/each}
</ul>

<style>
  .steps {
    margin: 0 0 0.375rem;
    padding: 0;
    list-style: none;
    color: var(--muted);
    font-size: 0.8rem;
  }
  .steps li::before {
    content: '↳ ';
  }
  /* A code run is a fold like "Thought for 4s", so it lines up with it rather than with lookups. */
  .steps .code-step::before {
    content: none;
  }
  .code-step details {
    min-width: 0;
    flex: 1;
  }
  .code-step .code {
    max-height: 16rem;
    overflow: auto;
    margin: 0.375rem 0;
    padding: 0.5rem 0.625rem;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: CanvasText;
    font-size: 0.75rem;
    line-height: 1.45;
    white-space: pre;
  }
  .code-step .code.output {
    color: var(--muted);
  }
</style>
