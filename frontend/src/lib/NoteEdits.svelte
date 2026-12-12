<script lang="ts">
  import type { NoteEdit } from './api'
  import { lineDiff } from './notes'
  import { renderMaths } from './markdown'
  import type { Workspace } from './workspace.svelte'

  type Props = {
    workspace: Workspace
    topicId: string
    messageId: string
    edits: NoteEdit[]
    /** Show the note an edit changed, at the section it changed. */
    onopen: (serverId: string, section: string) => void
  }

  let { workspace, topicId, messageId, edits, onopen }: Props = $props()

  // Which edits show their changes, and why an undo failed, by position.
  let shown = $state<Record<number, boolean>>({})
  let failed = $state<Record<number, string>>({})
  let undoing = $state<Record<number, boolean>>({})

  const topic = $derived(workspace.topics.find((t) => t.id === topicId))

  /** The note's name as the reader sees it now, or the name it had when edited. */
  function noteName(edit: NoteEdit): string {
    const id = topic && workspace.noteOf(topic, edit.doc)
    return id ? workspace.docName(id) : edit.name
  }

  function verb(edit: NoteEdit): string {
    if (edit.created) return 'Created'
    if (edit.action === 'append') return 'Added to'
    return edit.after.trim() ? 'Edited' : 'Removed a section from'
  }

  async function undo(i: number) {
    undoing[i] = true
    delete failed[i]
    const why = await workspace.undoEdit(topicId, messageId, i)
    undoing[i] = false
    if (why) failed[i] = why
  }
</script>

<ul class="edits" aria-label="Changes to your notes">
  {#each edits as edit, i (i)}
    {@const gone = edit.created && edit.undone}
    <li class:undone={edit.undone}>
      <div class="row">
        <svg class="pen" viewBox="0 0 24 24" aria-hidden="true"><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" /></svg>
        <span class="what">
          {verb(edit)}
          {#if gone}<span class="name">{edit.name}</span>{:else}<button type="button" class="name link" onclick={() => onopen(edit.doc, edit.section)}
              ><span class="inline-maths">{@html renderMaths(noteName(edit), { inline: true })}</span></button
            >{/if}{#if !edit.created && edit.section && edit.section !== 'end'}<span class="section"
              >{' › '}<span class="inline-maths">{@html renderMaths(edit.section, { inline: true })}</span></span
            >{/if}
        </span>
        <span class="actions">
          {#if !edit.created}
            <button type="button" class="link" aria-expanded={!!shown[i]} onclick={() => (shown[i] = !shown[i])}
              >{shown[i] ? 'Hide changes' : 'Show changes'}</button
            >
          {/if}
          {#if edit.undone}
            <span class="done">Undone</span>
          {:else}
            <button type="button" class="link" disabled={undoing[i]} onclick={() => undo(i)}>Undo</button>
          {/if}
        </span>
      </div>
      {#if failed[i]}<p class="failed" role="alert">{failed[i]}</p>{/if}
      {#if shown[i]}
        <pre class="diff">{#each lineDiff(edit.before, edit.after) as line, n (n)}<span class={line.kind}
              >{line.kind === 'added' ? '+ ' : line.kind === 'removed' ? '− ' : '  '}{line.text || ' '}</span>{/each}</pre>
      {/if}
    </li>
  {/each}
</ul>

<style>
  .edits {
    margin: 0 0 0.5rem;
    padding: 0;
    list-style: none;
    font-size: 0.85rem;
  }
  .edits li + li {
    margin-top: 0.25rem;
  }
  .row {
    display: flex;
    align-items: baseline;
    gap: 0.4rem;
    padding: 0.35rem 0.6rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
  }
  .pen {
    flex-shrink: 0;
    width: 0.9rem;
    height: 0.9rem;
    align-self: center;
    fill: none;
    stroke: var(--muted);
    stroke-width: 1.8;
    stroke-linejoin: round;
  }
  .what {
    flex: 1;
    min-width: 0;
  }
  .name {
    font-weight: 600;
  }
  .section {
    color: var(--muted);
  }
  .actions {
    display: flex;
    gap: 0.6rem;
    flex-shrink: 0;
  }
  .link {
    padding: 0;
    border: none;
    background: none;
    color: var(--accent);
    font: inherit;
    cursor: pointer;
  }
  .name.link {
    color: inherit;
    font-weight: 600;
  }
  .link:hover {
    text-decoration: underline;
  }
  .link:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .done {
    color: var(--muted);
  }
  .undone .what {
    color: var(--muted);
    text-decoration: line-through;
  }
  .failed {
    margin: 0.25rem 0 0;
    color: var(--danger);
  }
  .diff {
    margin: 0.25rem 0 0;
    padding: 0.5rem 0.6rem;
    max-height: 16rem;
    overflow: auto;
    border-radius: var(--radius);
    background: var(--hover);
    font-size: 0.8rem;
    line-height: 1.5;
    white-space: pre-wrap;
  }
  .diff .added {
    display: block;
    color: var(--right);
    background: color-mix(in srgb, var(--right) 10%, transparent);
  }
  .diff .removed {
    display: block;
    color: var(--danger);
    background: color-mix(in srgb, var(--danger) 10%, transparent);
  }
  .diff .same {
    display: block;
    color: var(--muted);
  }
</style>
