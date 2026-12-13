import { askConfirm } from './ask'
import { discussions, type Workspace } from './workspace.svelte'

/**
 * Delete a topic after asking. Deleting takes everything of it for good: its PDFs (unless another
 * topic has them), its discussions, its flashcard deck and its notes, so the question says so and
 * points at Archive, which keeps it all. It always asks, since a topic can have a deck or notes
 * without any PDFs or discussions left.
 */
export async function confirmDeleteTopic(workspace: Workspace, id: string, name: string) {
  const topic = workspace.topics.find((t) => t.id === id)
  if (!topic) return
  const question = deleteTopicQuestion(name, topic.docIds.length, discussions(topic).length)
  if (await askConfirm(question, { title: 'Delete this topic?', destructive: true })) workspace.deleteTopic(id)
}

export function deleteTopicQuestion(name: string, pdfs: number, chats: number): string {
  const parts = [
    pdfs === 1 ? 'its PDF' : pdfs ? `its ${pdfs} PDFs` : '',
    chats === 1 ? 'its discussion' : chats ? `its ${chats} discussions` : '',
    'its flashcards and notes',
  ].filter(Boolean)
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}` : parts[0]
  const shared = pdfs ? ' A PDF that is also in another topic stays there.' : ''
  return `Delete “${name}” for good? This deletes ${list}.${shared} Archive it instead to keep everything.`
}
