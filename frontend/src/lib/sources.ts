import type { Topic, Workspace } from './workspace.svelte'

/** The orders a topic's sources can be listed in. Title breaks ties in the other two. */
export type SourceSort = 'added' | 'title' | 'type'

export const SOURCE_SORTS: { id: SourceSort; label: string }[] = [
  { id: 'added', label: 'Date added' },
  { id: 'title', label: 'Title' },
  { id: 'type', label: 'Type' },
]

/** How a topic's sources are listed: the types left out (so a new type shows), and the order. */
export type SourceView = { hidden?: string[]; sort?: SourceSort }

/** A saved view, if it still makes sense. */
export function restoredSourceView(saved: unknown): { sourceView?: SourceView } {
  if (!saved || typeof saved !== 'object') return {}
  const { hidden, sort } = saved as Record<string, unknown>
  const view: SourceView = {}
  if (Array.isArray(hidden)) {
    const types = hidden.filter((h): h is string => typeof h === 'string')
    if (types.length) view.hidden = types
  }
  if (SOURCE_SORTS.some((s) => s.id === sort)) view.sort = sort as SourceSort
  return Object.keys(view).length ? { sourceView: view } : {}
}

/** The kind of document from its index, as the hover card names it, or Other while it isn't known. */
export function sourceType(workspace: Workspace, id: string): string {
  const kind = workspace.indexing[id]?.kind?.trim()
  return kind ? kind[0].toUpperCase() + kind.slice(1) : 'Other'
}

/** The types among a topic's sources, A to Z with Other last. */
export function sourceTypes(workspace: Workspace, topic: Topic): string[] {
  const types = [...new Set(topic.docIds.map((id) => sourceType(workspace, id)))]
  return types.sort((a, b) => (a === 'Other' ? 1 : b === 'Other' ? -1 : a.localeCompare(b)))
}

/** A topic's sources as its view lists them: hidden types left out, in its order. Newest first by default. */
export function listedSources(workspace: Workspace, topic: Topic): string[] {
  const hidden = topic.sourceView?.hidden ?? []
  const sort = topic.sourceView?.sort ?? 'added'
  const added = new Map(topic.docIds.map((id, i) => [id, i]))
  const title = (id: string) => workspace.docName(id)
  const byTitle = (a: string, b: string) => title(a).localeCompare(title(b), undefined, { numeric: true })
  const ids = topic.docIds.filter((id) => !hidden.includes(sourceType(workspace, id)))
  return ids.sort((a, b) => {
    if (sort === 'added') return added.get(b)! - added.get(a)! || byTitle(a, b)
    if (sort === 'type') return sourceType(workspace, a).localeCompare(sourceType(workspace, b)) || byTitle(a, b)
    return byTitle(a, b)
  })
}

/** Shows or hides one type of source in the topic's list. */
export function toggleSourceType(topic: Topic, type: string) {
  const hidden = topic.sourceView?.hidden ?? []
  const next = hidden.includes(type) ? hidden.filter((h) => h !== type) : [...hidden, type]
  topic.sourceView = { ...topic.sourceView, hidden: next.length ? next : undefined }
}

export function setSourceSort(topic: Topic, sort: SourceSort) {
  topic.sourceView = { ...topic.sourceView, sort }
}
