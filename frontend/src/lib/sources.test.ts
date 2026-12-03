import { describe, expect, it } from 'vitest'
import { listedSources, restoredSourceView, setSourceSort, sourceTypes, toggleSourceType } from './sources'
import type { Topic, Workspace } from './workspace.svelte'

const names: Record<string, string> = { a: 'b.pdf', b: 'a.pdf', c: 'c.pdf', d: 'a.pdf' }
const kinds: Record<string, string | undefined> = { a: 'exam', b: 'lecture notes', c: 'exam', d: undefined }
const workspace = {
  docName: (id: string) => names[id],
  indexing: Object.fromEntries(Object.entries(kinds).map(([id, kind]) => [id, { status: 'ready', pagesDone: 0, pageCount: 0, kind }])),
} as unknown as Workspace
const topic = () => ({ docIds: ['a', 'b', 'c', 'd'] }) as Topic

describe('sources', () => {
  it('lists newest first by default, and by title or type with the title breaking ties', () => {
    const t = topic()
    expect(listedSources(workspace, t)).toEqual(['d', 'c', 'b', 'a'])
    setSourceSort(t, 'title')
    expect(listedSources(workspace, t)).toEqual(['b', 'd', 'a', 'c'])
    setSourceSort(t, 'type')
    expect(listedSources(workspace, t)).toEqual(['a', 'c', 'b', 'd'])
  })

  it('names the types, Other last, and leaves hidden ones out', () => {
    const t = topic()
    expect(sourceTypes(workspace, t)).toEqual(['Exam', 'Lecture notes', 'Other'])
    toggleSourceType(t, 'Exam')
    expect(listedSources(workspace, t)).toEqual(['d', 'b'])
    toggleSourceType(t, 'Exam')
    expect(t.sourceView?.hidden).toBeUndefined()
  })

  it('restores only a sensible saved view', () => {
    expect(restoredSourceView({ hidden: ['Exam', 3], sort: 'title' })).toEqual({ sourceView: { hidden: ['Exam'], sort: 'title' } })
    expect(restoredSourceView({ sort: 'size' })).toEqual({})
    expect(restoredSourceView(undefined)).toEqual({})
  })
})
