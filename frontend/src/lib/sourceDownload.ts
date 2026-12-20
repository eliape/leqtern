import { fetchNote } from './api'
import { showNotice } from './ask'
import { downloadFileName, flushNotes, noteFileName, saveDownload } from './notes'
import type { Workspace } from './workspace.svelte'

/** Save a source to the reader's computer under the name it shows: a PDF as it was uploaded, a note as Markdown. */
export async function downloadSource(workspace: Workspace, id: string) {
  const name = workspace.docName(id)
  const doc = workspace.docs[id]
  const serverId = workspace.indexing[id]?.serverId
  const fileName = downloadFileName(name, 'pdf', 'Source')
  // A PDF still uploading is already here.
  if (!serverId && !doc?.note && doc?.data) {
    saveDownload(fileName, new Blob([doc.data as BlobPart], { type: 'application/pdf' }))
    return
  }
  if (!serverId) {
    void showNotice(`“${name}” is still uploading. Try again in a moment.`)
    return
  }
  if (!doc?.note) {
    saveDownload(fileName, `/api/docs/${encodeURIComponent(serverId)}/pdf`)
    return
  }
  // With what was just typed in it.
  await flushNotes()
  try {
    saveDownload(noteFileName(name), new Blob([(await fetchNote(serverId)).text], { type: 'text/markdown;charset=utf-8' }))
  } catch (error) {
    void showNotice(`Could not download the note (${error instanceof Error ? error.message : String(error)}).`)
  }
}
