import { askConfirm } from './ask'
import type { Workspace } from './workspace.svelte'

/** Take a PDF out of its topic, once the reader agrees. Unlike closing its tab, the model no longer sees it. */
export async function confirmDeleteSource(workspace: Workspace, id: string, name: string) {
  const others = workspace.otherTopicsWith(id).map((t) => `“${t.name}”`)
  const stays = others.length ? ` It stays in ${others.join(', ')}.` : ''
  const question = `The chat will no longer draw on it.${stays}`
  if (await askConfirm(question, { title: `Delete “${name}” from this topic?`, destructive: true })) workspace.removeDoc(id)
}
