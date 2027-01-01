import { describe, expect, it } from 'vitest'
import type { NoteEdit } from './api'
import { renderMarkdown } from './markdown'
import { lineDiff, noteFileName, noteSections, noteTitle, toggleTask } from './notes'
import { ongoing, stepLabel } from './steps'
import { askRequest, chatOf, Workspace } from './workspace.svelte'

describe('noteSections', () => {
  it('splits at #, ## and ### headings, as the backend does, but not in code or display maths', () => {
    const text = 'Intro\n\n# Fourier\n$$\n# no\n$$\n## Examples\n```\n# no\n```\n#### deeper stays\n### Square'
    const found = noteSections(text)
    expect(found.map((s) => [s.number, s.level, s.title])).toEqual([
      [1, 0, ''],
      [2, 1, 'Fourier'],
      [3, 2, 'Examples'],
      [4, 3, 'Square'],
    ])
    expect(found[2].text).toContain('#### deeper stays')
  })

  it('names a note after its first # heading', () => {
    expect(noteTitle('Some text\n## Part\n# Formula sheet')).toBe('Formula sheet')
    expect(noteTitle('## Only a part')).toBeUndefined()
  })
})

describe('lineDiff', () => {
  it('marks the lines taken out and put in', () => {
    expect(lineDiff('a\nb\nc', 'a\nB\nc\nd')).toEqual([
      { kind: 'same', text: 'a' },
      { kind: 'added', text: 'B' },
      { kind: 'removed', text: 'b' },
      { kind: 'same', text: 'c' },
      { kind: 'added', text: 'd' },
    ])
    expect(lineDiff('', 'new')).toEqual([{ kind: 'added', text: 'new' }])
  })
})

it('gives a note a safe file name ending in .md', () => {
  expect(noteFileName('Week 3: plan/ideas')).toBe('Week 3 plan ideas.md')
  expect(noteFileName('')).toBe('Note.md')
})

it('links a citation of a note section to its heading', () => {
  const div = document.createElement('div')
  div.innerHTML = renderMarkdown('The rule holds (Formula sheet, § Fourier series).', { names: ['Formula sheet', 'book.pdf'] })
  const icon = div.querySelector<HTMLElement>('.cite-icon')!
  expect(JSON.parse(icon.dataset.cites!)).toEqual([{ doc: 'Formula sheet', page: 1, heading: 'Fourier series' }])
  expect(icon.getAttribute('aria-label')).toBe('Formula sheet › Fourier series')
})

describe('notes in the workspace', () => {
  const api = (id = 'n000000000000001') => ({
    create: async () => ({ id, revision: 1 }),
    undo: async () => ({ id, text: '', revision: 3 }),
  })

  it('starts a note as an open tab, ready to write, and saves it as a note', async () => {
    const ws = new Workspace()
    ws.noteApi = api()
    const id = (await ws.newNote())!
    expect(ws.activeDoc?.id).toBe(id)
    expect(ws.docs[id].note).toBe(true)
    expect(ws.noteEditing[id]).toBe(true)
    ws.noteTyped(id, '# Formula sheet\n- one')
    expect(ws.docName(id)).toBe('Formula sheet')

    const saved = ws.snapshot()
    expect(saved.topics[0].docs[0]).toMatchObject({ id, name: 'Formula sheet', serverId: 'n000000000000001', note: true })
    const back = new Workspace()
    back.restore(JSON.parse(JSON.stringify(saved)))
    expect(back.docs[id].note).toBe(true)
    expect(back.indexing[id].status).toBe('ready')
    // The model gets it with the topic's sources, by its backend id and name.
    expect(askRequest(back.activeTopic!, (d) => back.indexing[d]?.serverId, undefined, undefined, (d) => back.docs[d]?.name)).toMatchObject({
      docs: ['n000000000000001'],
      doc_names: { n000000000000001: 'Formula sheet' },
    })
  })

  it('a name given by hand stays when the heading changes', async () => {
    const ws = new Workspace()
    ws.noteApi = api()
    const id = (await ws.newNote())!
    ws.renameDoc(id, 'Exam plan')
    ws.noteTyped(id, '# Something else')
    expect(ws.docName(id)).toBe('Exam plan')
  })

  it('shows the chat’s edits: a new note joins the topic, an edited one reloads, and both can be undone', async () => {
    const ws = new Workspace()
    ws.noteApi = api()
    const sheet = (await ws.newNote())!
    const topic = ws.activeTopic!
    const edited: NoteEdit = { doc: 'n000000000000001', name: 'New note', action: 'replace_section', section: 'Fourier', before: 'a', after: 'b', revision: 2 }
    const created: NoteEdit = { doc: 'n000000000000002', name: 'Study plan', action: 'create', section: 'Study plan', before: '', after: '# Study plan', revision: 1, created: true }
    topic.draft = 'Fix my sheet and plan my week'
    await ws.ask(topic.id, undefined, async function* () {
      yield { type: 'note', edit: edited }
      yield { type: 'note', edit: created }
      yield { type: 'text', text: 'Done.' }
    })
    expect(ws.noteChanges[sheet]).toEqual({ revision: 2, section: 'Fourier' })
    const plan = ws.noteOf(topic, 'n000000000000002')!
    expect(ws.docName(plan)).toBe('Study plan')
    expect(topic.activeDocId).toBe(plan)

    const answer = chatOf(topic).messages.at(-1)!
    expect(answer.edits).toHaveLength(2)
    expect(await ws.undoEdit(topic.id, answer.id, 0)).toBeUndefined()
    expect(answer.edits![0].undone).toBe(true)
    expect(ws.noteChanges[sheet].revision).toBe(3)
    await ws.undoEdit(topic.id, answer.id, 1)
    expect(topic.docIds).not.toContain(plan)
  })

  it('says why an edit could not be undone', async () => {
    const ws = new Workspace()
    ws.noteApi = { ...api(), undo: async () => Promise.reject(new Error('The note was changed after this edit')) }
    await ws.newNote()
    const topic = ws.activeTopic!
    topic.draft = 'Edit'
    await ws.ask(topic.id, undefined, async function* () {
      yield { type: 'note', edit: { doc: 'n000000000000001', name: 'N', action: 'append', section: 'end', before: '', after: 'x', revision: 2 } }
    })
    const answer = chatOf(topic).messages.at(-1)!
    expect(await ws.undoEdit(topic.id, answer.id, 0)).toBe('The note was changed after this edit')
    expect(answer.edits![0].undone).toBeUndefined()
  })
})

it('says what a note is being written about, then that it was', () => {
  expect(ongoing('Creating Exam schedule')).toBe(true)
  expect(stepLabel('Creating Exam schedule', true)).toBe('Creating Exam schedule…')
  expect(stepLabel('Editing Formula sheet › Fourier', false)).toBe('Edited Formula sheet › Fourier')
  expect(stepLabel('Adding to Plan', false)).toBe('Added to Plan')
  expect(ongoing('Read book.pdf, p. 4')).toBe(false)
})

it('replaces the writing step with the edit once it is made', async () => {
  const ws = new Workspace()
  ws.noteApi = { create: async () => ({ id: 'n000000000000001', revision: 1 }), undo: async () => ({ id: '', text: '', revision: 1 }) }
  await ws.newNote()
  const topic = ws.activeTopic!
  topic.draft = 'Plan my week'
  await ws.ask(topic.id, undefined, async function* () {
    yield { type: 'step', text: 'Read lecture 9.pdf, p. 3' }
    yield { type: 'step', text: 'Creating Week plan' }
    yield { type: 'note', edit: { doc: 'n000000000000002', name: 'Week plan', action: 'create', section: 'Week plan', before: '', after: '# Week plan', revision: 1, created: true } }
  })
  const answer = chatOf(topic).messages.at(-1)!
  expect(answer.steps).toEqual(['Read lecture 9.pdf, p. 3'])
  expect(answer.edits).toHaveLength(1)
})

describe('toggleTask', () => {
  it('ticks and unticks the nth task line, skipping code and display maths', () => {
    const text = '- [ ] one\n```\n- [ ] code\n```\n$$\n- [ ] maths\n$$\n  * [x] two\n3. [ ] three'
    expect(toggleTask(text, 0)).toBe(text.replace('- [ ] one', '- [x] one'))
    expect(toggleTask(text, 1)).toBe(text.replace('* [x] two', '* [ ] two'))
    expect(toggleTask(text, 2)).toBe(text.replace('3. [ ] three', '3. [x] three'))
    expect(toggleTask(text, 3)).toBeUndefined()
    expect(toggleTask('- [ ]x not a task\n- [x]', 0)).toBeUndefined()
  })
})
