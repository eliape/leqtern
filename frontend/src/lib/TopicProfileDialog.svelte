<script lang="ts">
  import Dialog from './Dialog.svelte'
  import type { Topic } from './workspace.svelte'

  type Props = {
    /** The topic whose scope and conventions are edited. Changes are saved as they are typed. */
    topic: Topic
    onclose: () => void
  }

  let { topic, onclose }: Props = $props()

</script>

<Dialog title="Scope and conventions" closeLabel="Close scope and conventions" {onclose} focus="textarea" width="34rem" gap="1.25rem">
  {#snippet subtitle()}{topic.name}{/snippet}

  <label class="field">
    <span class="label">Syllabus / scope</span>
    <span class="hint">What the topic covers and what you study it for. Paste the course syllabus or the chapters on the exam, or write something like “Exam in TMA4100 on 12 December” or “Background for my thesis”.</span>
    <textarea rows="7" bind:value={topic.scope} placeholder="Nothing yet"></textarea>
  </label>

  <label class="field">
    <span class="label">Conventions</span>
    <span class="hint">Notation and conventions answers should follow, like “j is the imaginary unit” or “Clockwise torque is positive”.</span>
    <textarea rows="5" bind:value={topic.conventions} placeholder="Nothing yet"></textarea>
  </label>
</Dialog>

<style>






  .field {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
  }
  .label {
    font-size: 0.9rem;
    font-weight: 600;
  }
  .hint {
    font-size: 0.8rem;
    color: var(--muted);
  }
  textarea {
    margin-top: 0.25rem;
    padding: 0.5rem 0.625rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    color: inherit;
    font: inherit;
    font-size: 0.9rem;
    resize: vertical;
  }
  textarea:focus {
    outline: none;
    border-color: var(--accent);
    box-shadow: var(--ring);
  }
</style>
