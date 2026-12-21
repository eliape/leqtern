import { isAnswered, isTyped, rightCount, typedText, ungraded } from './quiz'
import { DEFAULT_TYPED_SHARE, quizMask, quizTyped, setHideQuizChoices, setTypedQuizShare } from './quizMask.svelte'
import { applySettings, type SavedSettings, settings } from './settings.svelte'
import {
  type AnswerStream,
  type AskRequest,
  type DiscussionRequest,
  fetchAnswer,
  fetchChatTitle,
  fetchIndexStatus,
  fetchPdf,
  fetchRecommendation,
  type QuizReview,
  forgetRegister,
  type IndexStatus,
  type Hints,
  createNote,
  type NoteEdit,
  undoNoteEdit,
  type OpenCard,
  type PendingCard,
  noteDiscussion,
  type QuizRecord,
  type RecommendationRequest,
  retryIndex,
  type TitleRequest,
  uploadDoc,
} from './api'
import type { PageContext } from './context'
import { CODE_STEP, VISUAL_STEP, noteStep } from './steps'
import { dropVisual } from './markdown'
import { MAX_PASTED, type PastedImage } from './pasted'
import { type FlashcardRequest, forgetDeck } from './flashcards'
import { askRequest, contextForRequest, discussionRequest, flashcardRequest, openCard, quizRecord } from './requests'
import { restoredSourceView, type SourceView } from './sources'
import { flushNotes, noteTitle } from './notes'
import { emptyChat, isSavedWorkspace, newId, restoredChats, restoredScope, savedMessage } from './saving'

// Building requests for the backend and turning the workspace into what is saved live in
// requests.ts and saving.ts; these are part of the workspace's API too.
export { askRequest, discussionRequest, flashcardRequest, openCard, withQuote } from './requests'

/**
 * A PDF opened in a topic. Each one is a tab. `data` is the PDF itself. A tab brought back from the saved workspace gets it from the backend
 * once it is shown (see loadPdf), so until then it has none.
 */
/** `renamed` once the user has named it: that name then also replaces the index's title on the sidebar's card. */
/** `note` for one of the reader's Markdown notes (see NoteView), which has no PDF bytes. */
export type Doc = { id: string; name: string; data?: Uint8Array; renamed?: boolean; note?: true }

/**
 * A quiz in the chat, with the reader's pick for each question (null until answered) and,
 * once they have answered them all, a note on what to review while `reviewing` is 'writing'.
 */
export type Quiz = QuizRecord & { reviewing?: 'writing' | 'failed' }

/**
 * One message in a topic's chat. A question carries the context it was asked
 * about; an answer is `streaming` while it arrives and `error` if it failed.
 * `mode` marks the messages of a Socratic session, and a quiz request with the
 * model's quiz. The reader's words in either may be empty: they only pointed at something.
 */
/** Code the model ran in a row while answering, as it wrote it, and what the runs printed. */
export type CodeRun = { code: string[]; output: string[] }

export type ChatMessage = {
  id: string
  role: 'user' | 'assistant'
  text: string
  context?: PageContext
  /** On the reader's side: the part of an earlier answer they replied to. */
  quote?: string
  /** On the reader's side: images they pasted into the box. Saved with only their thumbnails. */
  images?: PastedImage[]
  mode?: 'socratic' | 'quiz'
  status?: 'streaming' | 'done' | 'error'
  /** The lookups the model made while answering, e.g. "Read book.pdf, pp. 4–5". */
  steps?: string[]
  /** On the model's side: the code it ran, one entry per "Running code" step, opened from that step. */
  runs?: CodeRun[]
  /**
   * On the model's side: the API's summary of what the model thought about while answering
   * (it never returns the thinking itself), and how long it thought. Shown, not sent back.
   */
  thinking?: string
  thinkingSeconds?: number
  /** On the model's side: the quiz it wrote, which the reader clicks through. */
  quiz?: Quiz
  /** On the model's side: hints for an exercise, which the reader turns over one at a time. */
  hints?: Hints
  /** On the model's side: which quiz question or hint card is on show. Not saved. */
  openCard?: number
  /** On the model's side, while it writes a quiz or a visual: the card that stands in for it. Not saved. */
  pending?: PendingCard
  /** On the reader's side: the quiz question or hint they had open when they asked. */
  open?: OpenCard
  /** On the model's side: the edits it made to the reader's notes, each with Undo. */
  edits?: NoteEdit[]
}

/**
 * How far the backend has got with indexing a PDF. `serverId` is the backend's
 * id for it, known once the upload is done; questions can name it from then on.
 */
export type IndexState = {
  serverId?: string
  status: 'uploading' | IndexStatus['status']
  pagesDone: number
  pageCount: number
  error?: string
  /** The document's title and kind (lecture notes, exam, …), from its index once it is ready. */
  title?: string
  kind?: string
  /** The name the PDF was first uploaded under, and when (Unix seconds), from the backend. */
  fileName?: string
  uploaded?: number
}

/** The backend calls indexing uses. Tests pass fakes. */
export type IndexApi = {
  upload: (name: string, data: Uint8Array) => Promise<IndexStatus>
  status: (serverId: string) => Promise<IndexStatus>
  retry?: (serverId: string) => Promise<IndexStatus>
}

const realIndexApi: IndexApi = {
  upload: (name, data) => uploadDoc(name, data),
  status: (id) => fetchIndexStatus(id),
  retry: (id) => retryIndex(id),
}

/** Where notes on what to review after a quiz come from. Tests pass fakes. */
export type QuizApi = {
  recommend: (request: RecommendationRequest) => Promise<QuizReview>
}

/** What Quiz me in the right-click menu puts in the question box. */
export const QUIZ_ME = 'Quiz me on this'

const realQuizApi: QuizApi = { recommend: (r) => fetchRecommendation(r) }

/**
 * The backend calls the topics' registers use: `note` has Haiku note what is new in a discussion
 * the reader left, and `forget` deletes a deleted topic's notes. Tests pass fakes.
 */
export type RegisterApi = {
  note: (topicId: string, request: DiscussionRequest) => Promise<void>
  forget: (topicId: string) => Promise<void>
}

const realRegisterApi: RegisterApi = { note: (id, r) => noteDiscussion(id, r), forget: (id) => forgetRegister(id) }

/**
 * What flashcards are made from: a spot or selection in a PDF (its images may still be rendering),
 * or a discussion up to one of its answers.
 */
export type FlashcardSource =
  | { kind: 'pick'; context: PageContext; ready?: Promise<PageContext | undefined> }
  | { kind: 'chat'; chatId: string; messageId: string }

/**
 * How a topic's chat answers: `normal` answers questions (and writes a quiz or hints when
 * asked); `socratic` has the model ask the reader questions that lead them to the answer
 * instead of explaining.
 */
export type Mode = 'normal' | 'socratic'

/**
 * One discussion in a topic: its messages and how it answers (`mode`, picked in the chat or
 * by a right-click). `title` is a few words Haiku writes after the first question;
 * `updatedAt` is when a question was last sent, which orders the topic's discussions.
 */
export type Chat = {
  id: string
  title?: string
  messages: ChatMessage[]
  mode: Mode
  updatedAt: number
  /** A discussion branched off another: which one, and how many of its messages it starts with. */
  branch?: Branch
}

/** Where a branched discussion came from: the original's id and the number of messages copied from it. */
export type Branch = { from: string; at: number }

/**
 * A named group of PDFs that are read and asked about together. Each topic has
 * its discussions, shared by all its tabs, one of them open (`chatId`). `draft` is
 * the unsent question and `context` the spot the reader last clicked, attached to the
 * next question; both stay with the topic when another discussion is opened. `quote` is a part
 * of an answer the reader is replying to, which belongs to the open discussion.
 */
export type Topic = {
  id: string
  name: string
  /** Every PDF in the topic: its sources, all of them in the model's context. */
  docIds: string[]
  /** The sources shown as tabs, in tab order. Closing a tab only takes it off this list. */
  openDocIds: string[]
  activeDocId?: string
  /** Whether the sidebar shows the topic's sources (closed unless set) and discussions (open unless false). */
  sourcesOpen?: boolean
  discussionsOpen?: boolean
  /** How the sidebar lists the topic's sources: the types left out, and the order. Unset shows all, newest first. */
  sourceView?: SourceView
  /** Put away in the sidebar's Archive: everything is kept, and it can be opened or brought back. */
  archived?: boolean
  chats: Chat[]
  chatId: string
  draft: string
  context?: PageContext
  quote?: string
  /** Images pasted into the box for the next question. Not saved. */
  images?: PastedImage[]
  /**
   * What the topic covers and what the reader studies it for, like a syllabus or "Exam in
   * December", in their words (Scope and conventions, in the topic's ⋮ menu).
   */
  scope?: string
  /** Conventions the topic's answers follow, like notation and sign conventions, in the reader's words. */
  conventions?: string
}

/** One saved tab: the backend keeps its PDF, so only its id and where the reader was are saved. */
export type SavedDoc = {
  id: string
  name: string
  renamed?: boolean
  serverId: string
  /** One of the reader's notes rather than a PDF; `serverId` is the note's backend id. */
  note?: true
  page?: number
  /** The zoom the reader chose (1 is 100%), if they zoomed by hand. */
  zoom?: number
}

/**
 * One saved topic. Its chats are saved without the page images, which only the newest question
 * needs. Workspaces saved before a topic had several discussions have one `chat` and `mode`, and
 * ones saved before its scope have a `purpose` in its place.
 */
export type SavedTopic = Omit<Topic, 'docIds' | 'openDocIds' | 'draft' | 'context' | 'quote' | 'images' | 'chats' | 'chatId'> & {
  docs: SavedDoc[]
  /** The ids of the open tabs, in order. Saved before sources could be closed: all are open. */
  open?: string[]
  chats?: Chat[]
  chatId?: string
  chat?: ChatMessage[]
  mode?: Mode
  purpose?: string
}

/** What is saved on disk (through the backend) so the workspace is back after a reload. */
export type SavedWorkspace = {
  version: 1
  activeTopicId?: string
  topics: SavedTopic[]
  /** The reader's own instructions for every answer, set in Settings. */
  instructions?: string
  /** What the reader wrote about themselves in Settings: background, education, what they have studied. */
  about?: string
  /** The rest of Settings, and the model and effort picked in the chat (see settings.svelte.ts). */
  settings?: SavedSettings
}

/** Topic name for a PDF opened without a topic: its file name without `.pdf`. */
export function topicNameFor(fileName: string): string {
  return fileName.replace(/\.pdf$/i, '') || fileName
}

/** The discussion open in a topic. There always is one. */
export function chatOf(topic: Topic): Chat {
  return topic.chats.find((c) => c.id === topic.chatId) ?? topic.chats[0]
}

/** A topic's discussions that have something in them, the most recently used first. */
export function discussions(topic: Topic): Chat[] {
  return topic.chats.filter((c) => c.messages.length).sort((a, b) => b.updatedAt - a.updatedAt)
}

/** What a discussion is called: Haiku's title, or until it comes, the start of its first question. */
const INDEX_TITLES_KEY = 'leqtern.indexTitles'
function savedIndexTitles(): boolean {
  try {
    return localStorage.getItem(INDEX_TITLES_KEY) !== '0'
  } catch {
    return true
  }
}

export function chatTitle(chat: Chat): string {
  if (chat.title) return chat.title
  const first = chat.messages.find((m) => m.role === 'user')
  if (!first) return 'New chat'
  const text = first.text.trim().replace(/\s+/g, ' ')
  if (text) return text.length > 48 ? `${text.slice(0, 47).trimEnd()}…` : text
  if (first.mode === 'quiz') return 'Quiz'
  if (first.mode === 'socratic') return 'Socratic session'
  return 'New chat'
}

/** Why an answer was aborted when the reader pressed Stop (rather than deleting its discussion). */
const STOPPED = 'stopped'

/** The topics in the sidebar, their tabs, and which ones are selected. */
export class Workspace {
  topics = $state<Topic[]>([])
  // Raw: the PDF bytes should not be wrapped in reactive proxies.
  docs = $state.raw<Record<string, Doc>>({})
  activeTopicId = $state<string>()
  /** The model that answers new questions, picked in the chat. */
  answerModel = $state<string>()
  /** How hard the model works on new answers and quizzes, picked in the chat. */
  answerEffort = $state<string>()
  /** The reader's own instructions, sent with every question (set in Settings). */
  instructions = $state('')
  /** What the reader wrote about themselves, sent with every question (set in Settings). */
  about = $state('')
  /** Whether sources go by the title their index found (a setting); otherwise by their file name. */
  indexTitles = $state(savedIndexTitles())
  /** Indexing progress per PDF (by tab id). */
  indexing = $state<Record<string, IndexState>>({})
  /** The page each tab was last on, so it opens there next time. */
  pages = $state<Record<string, number>>({})
  /** The zoom each source was last given by hand (1 is 100%). Sources without one fit their page width. */
  zooms = $state<Record<string, number>>({})
  /**
   * The latest change the chat made to each note, by tab id: the note's new revision and the
   * section it changed, so an open note reloads and shows where.
   */
  noteChanges = $state<Record<string, { revision: number; section?: string }>>({})
  /** Notes being edited rather than read, by tab id. */
  noteEditing = $state<Record<string, boolean>>({})
  /** Where new notes are made. Tests swap in a fake. */
  noteApi: { create: () => Promise<{ id: string; revision: number }>; undo: typeof undoNoteEdit } = {
    create: () => createNote(),
    undo: (id, revision) => undoNoteEdit(id, revision),
  }
  /** Why a tab's PDF can't be shown (it could not be fetched or opened), by tab id. */
  pdfErrors = $state<Record<string, string>>({})
  /** Where saved tabs' PDFs come from. Tests swap in a fake. */
  pdfApi: (serverId: string) => Promise<Uint8Array> = (id) => fetchPdf(id)
  // Tabs whose PDF is being fetched.
  private fetching = new Set<string>()
  // Tabs whose indexing is being followed.
  private following = new Set<string>()
  // Uploads still on their way, so a question can wait for its PDFs' ids.
  private uploads: Record<string, Promise<unknown>> = {}
  // Backend ids of PDFs taken out of every topic, for the next save to delete (see takeReleased).
  private released = new Set<string>()
  // Stops each topic's answer that is still arriving. Not state: nothing renders from it.
  private answering = new Map<string, AbortController>()
  /** Where quizzes and notes on what to review come from. Tests swap in a fake. */
  quizApi: QuizApi = realQuizApi
  /** Where discussions' titles come from. Tests swap in a fake. */
  titleApi: (request: TitleRequest) => Promise<string | null> = (r) => fetchChatTitle(r)
  /** Where the topics' registers are kept. Tests swap in a fake. */
  registerApi: RegisterApi = realRegisterApi
  /** Deletes a deleted topic's flashcards. Tests swap in a fake. */
  forgetDeck: (topicId: string) => Promise<void> = (id) => forgetDeck(id)

  activeTopic = $derived(this.topics.find((t) => t.id === this.activeTopicId))
  activeDoc = $derived(this.activeTopic?.activeDocId ? this.docs[this.activeTopic.activeDocId] : undefined)

  topicOf(docId: string): Topic | undefined {
    return this.topics.find((t) => t.docIds.includes(docId))
  }

  createTopic(name = 'New topic'): Topic {
    const left = this.openDiscussion()
    const chat = emptyChat()
    this.topics.push({ id: newId(), name, docIds: [], openDocIds: [], chats: [chat], chatId: chat.id, draft: '' })
    const topic = this.topics[this.topics.length - 1]
    this.activeTopicId = topic.id
    this.noteIfLeft(left)
    return topic
  }

  selectTopic(id: string) {
    if (!this.topics.some((t) => t.id === id)) return
    const left = this.openDiscussion()
    this.activeTopicId = id
    this.noteIfLeft(left)
  }

  renameTopic(id: string, name: string) {
    const topic = this.topics.find((t) => t.id === id)
    if (topic && name.trim()) topic.name = name.trim()
  }

  /** Give a discussion a name of its own. Haiku no longer names it after that. */
  renameChat(topicId: string, chatId: string, name: string) {
    const chat = this.topics.find((t) => t.id === topicId)?.chats.find((c) => c.id === chatId)
    if (chat && name.trim()) chat.title = name.trim()
  }

  /**
   * What a source is called in the sidebar, on its tab and on its card: a name given by hand,
   * else (with the setting on) the title its index found, else its file name. The model and
   * citations go by `name`, the file name or the name given by hand.
   */
  docName(id: string): string {
    const doc = this.docs[id]
    if (!doc) return ''
    if (doc.renamed || !this.indexTitles) return doc.name
    return this.indexing[id]?.title || doc.name
  }

  setIndexTitles(on: boolean) {
    this.indexTitles = on
    try {
      localStorage.setItem(INDEX_TITLES_KEY, on ? '1' : '0')
    } catch {
      // Not remembered, then.
    }
  }

  /** Rename a source: the sidebar, its tab and the model all go by the new name. */
  renameDoc(id: string, name: string) {
    const doc = this.docs[id]
    if (doc && name.trim()) this.docs = { ...this.docs, [id]: { ...doc, name: name.trim(), renamed: true } }
  }

  /** Bring back the settings saved with the workspace; values this version doesn't know are left as they are. */
  private restoreSettings(saved: SavedSettings) {
    applySettings(saved)
    if (typeof saved.hideQuizChoices === 'boolean' && saved.hideQuizChoices !== quizMask.hideChoices) {
      setHideQuizChoices(saved.hideQuizChoices)
    }
    const share = saved.typedQuizShare
    if (typeof share === 'number' && share >= 0 && share <= 1 && share !== quizTyped.share) setTypedQuizShare(share)
    if (saved.sourceNames === 'index' || saved.sourceNames === 'file') {
      const on = saved.sourceNames === 'index'
      if (on !== this.indexTitles) this.setIndexTitles(on)
    }
  }

  /** Put a topic away in the Archive. If it was open, the next topic that is not archived is. */
  archiveTopic(id: string) {
    const topic = this.topics.find((t) => t.id === id)
    if (!topic || topic.archived) return
    topic.archived = true
    if (this.activeTopicId === id) {
      const left = this.openDiscussion()
      const kept = this.topics.filter((t) => !t.archived)
      const index = this.topics.indexOf(topic)
      this.activeTopicId = (kept.find((t) => this.topics.indexOf(t) > index) ?? kept[kept.length - 1])?.id
      this.noteIfLeft(left)
    }
  }

  /** Bring a topic back from the Archive to the topics list. */
  unarchiveTopic(id: string) {
    const topic = this.topics.find((t) => t.id === id)
    if (topic) topic.archived = false
  }

  deleteTopic(id: string) {
    const index = this.topics.findIndex((t) => t.id === id)
    if (index === -1) return
    const [topic] = this.topics.splice(index, 1)
    for (const chat of topic.chats) this.answering.get(chat.id)?.abort()
    void this.registerApi.forget(topic.id).catch(() => {})
    void this.forgetDeck(topic.id).catch(() => {})
    const serverIds = topic.docIds.map((docId) => this.indexing[docId]?.serverId)
    this.docs = omit(this.docs, topic.docIds)
    for (const docId of topic.docIds) {
      delete this.indexing[docId]
      delete this.pages[docId]
      delete this.zooms[docId]
      delete this.pdfErrors[docId]
    }
    for (const serverId of serverIds) this.release(serverId)
    if (this.activeTopicId === id) {
      this.activeTopicId = (this.topics[index] ?? this.topics[index - 1])?.id
    }
  }

  /**
   * Add a PDF as a tab in the active topic and switch to it. With no topic
   * selected, it starts a new topic named after the file. Adding the same file
   * to a topic twice just switches to its existing tab.
   */
  addDoc(name: string, data: Uint8Array): Doc {
    const topic = this.activeTopic ?? this.createTopic(topicNameFor(name))
    // A tab not shown since a reload has no data yet; if it is this file, the upload finds it (see index).
    const existing = topic.docIds.map((id) => this.docs[id]).find((d) => d.data && sameBytes(d.data, data))
    if (existing) {
      if (!topic.openDocIds.includes(existing.id)) topic.openDocIds.push(existing.id)
      topic.activeDocId = existing.id
      return existing
    }
    const doc = { id: newId(), name, data }
    this.docs = { ...this.docs, [doc.id]: doc }
    topic.docIds.push(doc.id)
    topic.openDocIds.push(doc.id)
    topic.activeDocId = doc.id
    return doc
  }

  /**
   * Start a note in the active topic (or a new topic) and open it, ready to type. Returns its
   * tab id, or undefined if the backend could not make it.
   */
  async newNote(): Promise<string | undefined> {
    const made = await this.noteApi.create()
    const topic = this.activeTopic ?? this.createTopic('Notes')
    const id = this.addNote(topic, made.id, 'New note')
    this.noteEditing[id] = true
    this.selectDoc(id)
    return id
  }

  /** Add a note the backend has to a topic, as a source and an open tab. */
  private addNote(topic: Topic, serverId: string, name: string): string {
    const doc: Doc = { id: newId(), name, note: true }
    this.docs = { ...this.docs, [doc.id]: doc }
    this.indexing[doc.id] = { serverId, status: 'ready', pagesDone: 0, pageCount: 0, kind: 'note' }
    topic.docIds.push(doc.id)
    topic.openDocIds.push(doc.id)
    return doc.id
  }

  /** A note's tab in a topic, by the note's backend id. */
  noteOf(topic: Topic, serverId: string): string | undefined {
    return topic.docIds.find((id) => this.docs[id]?.note && this.indexing[id]?.serverId === serverId)
  }

  /** A note named after its first # heading, until it is named by hand. */
  noteTyped(docId: string, text: string) {
    const doc = this.docs[docId]
    const title = noteTitle(text)
    if (doc?.note && !doc.renamed && title && title !== doc.name) this.docs = { ...this.docs, [docId]: { ...doc, name: title } }
  }

  /** Show an edit the chat made to a note: a new note joins the topic, and an open one reloads. */
  private noteEdited(topic: Topic, edit: NoteEdit) {
    if (edit.created) {
      const id = this.addNote(topic, edit.doc, edit.name)
      if (this.activeTopicId === topic.id) topic.activeDocId = id
      return
    }
    const id = this.noteOf(topic, edit.doc)
    if (id) this.noteChanges[id] = { revision: edit.revision, section: edit.section }
  }

  /**
   * Undo an edit the chat made to a note: a note it made is taken out of the topic, and an
   * edited one goes back to how it was. Returns why it couldn't, if it couldn't.
   */
  async undoEdit(topicId: string, messageId: string, index: number): Promise<string | undefined> {
    const topic = this.topics.find((t) => t.id === topicId)
    const edit = topic?.chats.flatMap((c) => c.messages).find((m) => m.id === messageId)?.edits?.[index]
    if (!topic || !edit || edit.undone) return
    const id = this.noteOf(topic, edit.doc)
    if (edit.created) {
      if (id) this.removeDoc(id)
      edit.undone = true
      return
    }
    await flushNotes()
    try {
      const restored = await this.noteApi.undo(edit.doc, edit.revision)
      edit.undone = true
      if (id) this.noteChanges[id] = { revision: restored.revision, section: edit.section }
    } catch (error) {
      return error instanceof Error ? error.message : String(error)
    }
  }

  /**
   * Send a PDF to the backend, which indexes it in the background, and follow
   * its progress until it is ready or fails. Stops following once the PDF is removed.
   */
  async index(docId: string, api: IndexApi = realIndexApi, pollMs = 1500): Promise<void> {
    const doc = this.docs[docId]
    if (!doc || doc.note || this.following.has(docId)) return
    // A PDF reopened from the saved workspace is already on the backend: just follow it.
    const known = this.indexing[docId]?.serverId
    if (!known && !doc.data) return
    this.following.add(docId)
    // A known PDF keeps the status it has until the backend gives a new one.
    if (!known) this.indexing[docId] = { status: 'uploading', pagesDone: 0, pageCount: 0 }
    const update = (s: IndexStatus) => {
      if (!(docId in this.docs)) return false
      this.indexing[docId] = {
        serverId: s.id,
        status: s.status,
        pagesDone: s.pages_done,
        pageCount: s.page_count,
        error: s.error,
        title: s.title || undefined,
        kind: s.kind || undefined,
        fileName: s.file_name || undefined,
        uploaded: s.uploaded,
      }
      return s.status !== 'ready' && s.status !== 'error'
    }
    try {
      const upload = known ? api.status(known) : api.upload(doc.name, doc.data!)
      this.uploads[docId] = upload.catch(() => {})
      let status = await upload
      // Removed while it uploaded: the backend now has a PDF no topic may have.
      if (!known && !(docId in this.docs)) return this.release(status.id)
      if (!known && this.sameAsSaved(docId, status.id)) return
      while (update(status)) {
        await new Promise((resolve) => setTimeout(resolve, pollMs))
        if (!(docId in this.docs)) return
        status = await api.status(status.id)
      }
    } catch (error) {
      if (docId in this.docs) {
        const message = error instanceof Error ? error.message : String(error)
        this.indexing[docId] = { ...this.indexing[docId], status: 'error', error: message }
        // A PDF the backend never got isn't saved with the topic, so it would be gone after a
        // reload: try the upload again a few times while the tab still has the file.
        if (!known) this.retryUploadLater(docId, api)
      }
    } finally {
      delete this.uploads[docId]
      this.following.delete(docId)
    }
  }

  /** Waits before each automatic retry of a failed upload. */
  static UPLOAD_RETRY_MS = [3_000, 10_000, 30_000]
  private uploadRetries = new Map<string, number>()

  private retryUploadLater(docId: string, api: IndexApi) {
    const tries = this.uploadRetries.get(docId) ?? 0
    const wait = Workspace.UPLOAD_RETRY_MS[tries]
    if (wait === undefined) return
    this.uploadRetries.set(docId, tries + 1)
    setTimeout(() => {
      if (docId in this.docs && this.isUnsaved(docId)) void this.index(docId, api)
    }, wait)
  }

  /** Whether a tab's PDF never reached the backend, so it won't be kept after a reload. */
  isUnsaved(docId: string): boolean {
    return docId in this.docs && !this.indexing[docId]?.serverId && this.indexing[docId]?.status === 'error'
  }

  /**
   * An upload that turned out to be a PDF already in its topic (one not shown since a reload, so
   * its bytes couldn't be compared): drop the new tab and show the one it already had.
   */
  private sameAsSaved(docId: string, serverId: string): boolean {
    const topic = this.topicOf(docId)
    const saved = topic?.docIds.find((id) => id !== docId && this.indexing[id]?.serverId === serverId)
    if (!topic || !saved) return false
    const wasActive = topic.activeDocId === docId
    this.removeDoc(docId)
    if (!topic.openDocIds.includes(saved)) topic.openDocIds.push(saved)
    if (wasActive || !topic.activeDocId) topic.activeDocId = saved
    return true
  }

  /** Index a PDF again after indexing failed, and follow it. */
  async retryIndex(docId: string, api: IndexApi = realIndexApi): Promise<void> {
    // One that never got uploaded is uploaded again.
    if (this.isUnsaved(docId)) {
      this.uploadRetries.delete(docId)
      return this.index(docId, api)
    }
    const serverId = this.indexing[docId]?.serverId
    if (!serverId || this.indexing[docId]?.status !== 'error' || !api.retry) return
    this.indexing[docId] = { ...this.indexing[docId], status: 'queued', error: undefined }
    try {
      await api.retry(serverId)
    } catch (error) {
      if (docId in this.docs) {
        const message = error instanceof Error ? error.message : String(error)
        this.indexing[docId] = { ...this.indexing[docId], status: 'error', error: message }
      }
      return
    }
    await this.index(docId, api)
  }

  /**
   * Fetch a saved tab's PDF from the backend, once it is to be shown. If it can't be fetched,
   * the tab stays in its topic with the reason in `pdfErrors`, and calling this again retries.
   */
  async loadPdf(docId: string): Promise<void> {
    const doc = this.docs[docId]
    const serverId = this.indexing[docId]?.serverId
    if (!doc || doc.note || doc.data || !serverId || this.fetching.has(docId)) return
    this.fetching.add(docId)
    delete this.pdfErrors[docId]
    try {
      const data = await this.pdfApi(serverId)
      if (docId in this.docs) this.docs = { ...this.docs, [docId]: { ...this.docs[docId], data } }
    } catch (error) {
      if (docId in this.docs) {
        const reason = error instanceof Error ? error.message : String(error)
        this.pdfErrors[docId] = `Could not load ${this.docName(docId)} from the backend (${reason}).`
      }
    } finally {
      this.fetching.delete(docId)
    }
  }

  /**
   * Give back the memory of a PDF that isn't on show, when the backend has it to fetch again
   * (see loadPdf). One not uploaded yet keeps its bytes: they are its only copy.
   */
  dropPdf(docId: string) {
    const doc = this.docs[docId]
    if (!doc?.data || !this.indexing[docId]?.serverId || docId in this.uploads) return
    const { data: _data, ...rest } = doc
    this.docs = { ...this.docs, [docId]: rest }
  }

  /** A PDF that could not be opened: show why in its tab, keeping it in its topic. */
  pdfFailed(docId: string, reason: string) {
    if (docId in this.docs) this.pdfErrors[docId] = reason
  }

  /** Try showing a tab's PDF again after it failed. */
  retryPdf(docId: string) {
    delete this.pdfErrors[docId]
    void this.loadPdf(docId)
  }

  /**
   * Attach what the reader pointed at to the topic's next question, replacing what was attached,
   * and switch to the mode it is for: a plain click or Ask is for asking (Normal) in the open
   * discussion; Socratic and Quiz me in the right-click menu open a new discussion and wait
   * there for what to focus on, then start.
   */
  attachContext(topicId: string, context: PageContext, mode: Mode = 'normal') {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic) return
    if (mode !== 'normal') this.newChat(topicId)
    topic.context = context
    chatOf(topic).mode = mode
  }

  /**
   * Quiz me from the right-click menu: a new discussion in Normal mode with the spot attached
   * and "Quiz me on this" in the box, ready to send or to say what to focus on.
   */
  quizOn(topicId: string, context: PageContext) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic) return
    this.newChat(topicId)
    topic.context = context
    chatOf(topic).mode = 'normal'
    if (!topic.draft.trim()) topic.draft = QUIZ_ME
  }

  /** Replace the attached spot with the same spot and its images, once they are rendered. */
  fillContext(topicId: string, context: PageContext) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (topic) topic.context = context
  }

  /** Add pasted images to the topic's next question, up to MAX_PASTED in all. */
  addImages(topicId: string, images: PastedImage[]) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (topic) topic.images = [...(topic.images ?? []), ...images].slice(0, MAX_PASTED)
  }

  /** Take a pasted image off the topic's next question. */
  removeImage(topicId: string, imageId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic?.images) return
    topic.images = topic.images.filter((i) => i.id !== imageId)
    if (!topic.images.length) topic.images = undefined
  }

  /**
   * Take the attached spot off the topic's next question. A spot attached for a Socratic
   * session or a quiz is what that mode was waiting for, so taking it off cancels the mode too.
   */
  clearContext(topicId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic?.context) return
    topic.context = undefined
    chatOf(topic).mode = 'normal'
  }

  /**
   * Open a new, empty discussion in the topic, in Normal mode. The one that was open stays in
   * the list, and an answer still arriving in it goes on. When the open discussion is still
   * empty it is reused, so empty ones never pile up. What belongs to the next question (the
   * draft and the attached spot) stays, and so do the tabs.
   */
  newChat(topicId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic) return
    const open = chatOf(topic)
    if (!open.messages.length) {
      open.mode = 'normal'
      return
    }
    const chat = emptyChat()
    topic.chats.push(chat)
    topic.chatId = chat.id
    topic.quote = undefined
    this.noteDiscussion(topic, open)
  }

  /** Open another of the topic's discussions. The one left goes away if nothing was asked in it. */
  selectChat(topicId: string, chatId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic || topic.chatId === chatId || !topic.chats.some((c) => c.id === chatId)) return
    const left = chatOf(topic)
    if (!left.messages.length) topic.chats = topic.chats.filter((c) => c.id !== left.id)
    topic.chatId = chatId
    topic.quote = undefined
    this.noteDiscussion(topic, left)
  }

  /**
   * Continue a discussion from one of its answers in a new discussion, which gets a copy of the
   * messages up to and including that answer, the same mode, and opens. The original stays as it was.
   */
  splitChat(topicId: string, messageId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    const from = topic?.chats.find((c) => c.messages.some((m) => m.id === messageId))
    if (!topic || !from) return
    const end = from.messages.findIndex((m) => m.id === messageId) + 1
    const messages = $state.snapshot(from.messages.slice(0, end)).map((m) => ({ ...m, id: newId() }) as ChatMessage)
    const chat: Chat = {
      id: newId(),
      title: `Branch · ${chatTitle(from).replace(/^(Branch · )+/, '')}`,
      messages,
      mode: from.mode,
      updatedAt: Date.now(),
      branch: { from: from.id, at: end },
    }
    const left = chatOf(topic)
    if (!left.messages.length) topic.chats = topic.chats.filter((c) => c.id !== left.id)
    topic.chats.push(chat)
    topic.chatId = chat.id
    topic.quote = undefined
    this.noteDiscussion(topic, left)
  }

  /** Reply to part of an answer: the next question quotes it. */
  quoteReply(topicId: string, text: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    const quote = text.trim()
    if (topic && quote) topic.quote = quote
  }

  /** Take the quoted part of an answer off the next question. */
  clearQuote(topicId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (topic) topic.quote = undefined
  }

  /**
   * Delete one of the topic's discussions, stopping an answer still arriving in it. If it was
   * the open one, a new, empty chat opens in its place.
   */
  deleteChat(topicId: string, chatId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic?.chats.some((c) => c.id === chatId)) return
    this.answering.get(chatId)?.abort()
    topic.chats = topic.chats.filter((c) => c.id !== chatId)
    if (topic.chatId !== chatId) return
    const chat = emptyChat()
    topic.chats.push(chat)
    topic.chatId = chat.id
    topic.quote = undefined
  }

  /**
   * Stop the answer arriving in the topic's open discussion, as if the question had not been
   * asked: the question and what came of the answer leave the discussion (so the model never
   * sees them), and the question goes back in the box to be edited and sent again.
   */
  stop(topicId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (topic) this.answering.get(topic.chatId)?.abort(STOPPED)
  }

  /**
   * Take a question whose answer failed back out of the open discussion, with the failed answer,
   * and put it back in the box (with its spot and quote) to send again. Only the latest one.
   */
  retry(topicId: string, answerId: string): boolean {
    const topic = this.topics.find((t) => t.id === topicId)
    const chat = topic && chatOf(topic)
    const answer = chat?.messages.at(-1)
    const question = chat?.messages.at(-2)
    if (!topic || !chat || answer?.id !== answerId || answer.status !== 'error' || question?.role !== 'user') return false
    // The open page went with a question that had nothing attached; the retry takes the page it is on then.
    const pointed = question.context?.point || question.context?.selection
    const asked = { text: question.text, context: pointed ? question.context : undefined, quote: question.quote, images: question.images, mode: question.mode }
    this.takeBack(topic, chat, asked, question, answer)
    return true
  }

  /** Whether a discussion's latest answer is still arriving. */
  isChatAnswering(chat: Chat): boolean {
    return chat.messages.at(-1)?.status === 'streaming'
  }

  /** Whether the latest answer in a topic's open discussion is still arriving. */
  isAnswering(topicId: string): boolean {
    const topic = this.topics.find((t) => t.id === topicId)
    return !!topic && this.isChatAnswering(chatOf(topic))
  }

  /**
   * Whether the topic's draft can be sent now: not while an answer is arriving, and not
   * blank, except to start a Socratic session about the attached spot, where what to focus
   * on is optional.
   */
  canSend(topicId: string): boolean {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic || this.isAnswering(topicId)) return false
    const { mode } = chatOf(topic)
    return !!topic.draft.trim() || !!topic.images?.length || (mode === 'socratic' && !!topic.context)
  }

  /**
   * Send the topic's draft as a question, with the attached context or, when
   * nothing is attached, whatever `fallback` gives (the open page), and stream
   * the answer into the chat. In Socratic mode the model replies with questions. Ignored
   * when the draft can't be sent (see canSend).
   */
  async ask(
    topicId: string,
    fallback?: () => Promise<PageContext | undefined>,
    stream: AnswerStream = fetchAnswer,
  ): Promise<void> {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic || !this.canSend(topicId)) return
    const { context, quote, images } = topic
    const chat = chatOf(topic)
    const mode = chat.mode !== 'normal' && { mode: chat.mode }
    const open = openCard(chat.messages)
    const pasted = images?.length && { images }
    const question = { text: topic.draft.trim(), context, ...(quote && { quote }), ...pasted, ...mode, ...(open && { open }) }
    topic.draft = ''
    topic.context = undefined
    topic.quote = undefined
    topic.images = undefined
  const fill = context ? undefined : fallback
    await this.converse(topic, chat, question, fill, async (answer, request, signal) => {
      // When the current stretch of thinking began; the model can think again after a lookup.
      let thinkingSince: number | undefined
      const stopThinking = () => {
        if (thinkingSince === undefined) return
        const seconds = (answer.thinkingSeconds ?? 0) + (Date.now() - thinkingSince) / 1000
        answer.thinkingSeconds = Math.round(seconds * 10) / 10
        thinkingSince = undefined
      }
      try {
        for await (const event of stream(request, signal)) {
          if (signal.aborted) break
          if (event.type === 'thinking') {
            if (thinkingSince === undefined) {
              thinkingSince = Date.now()
              if (answer.thinking) answer.thinking += '\n\n'
            }
            answer.thinking = (answer.thinking ?? '') + event.text
            continue
          }
          stopThinking()
          if (event.type === 'pending') {
            // A call written again (a quiz sent back to be fixed) keeps the title it had.
            const title = event.title ?? (answer.pending?.card === event.card ? answer.pending.title : undefined)
            answer.pending = { card: event.card, ...(title && { title }) }
            continue
          }
          // Anything else comes once the call is written and run: the card or text takes its place.
          if (event.type !== 'step') answer.pending = undefined
          if (event.type === 'hints') answer.hints = { items: event.hints, revealed: 0, solution: event.solution }
          else if (event.type === 'quiz') answer.quiz = { ...event.quiz, picked: event.quiz.questions.map(() => null) }
          else if (event.type === 'text') answer.text += event.text
          else if (event.type === 'drop_visual') {
            // A visual that failed to draw goes, with its step: the retry gets a step of its own.
            answer.text = dropVisual(answer.text, event.id)
            const at = answer.steps?.lastIndexOf(VISUAL_STEP) ?? -1
            if (at >= 0) answer.steps = answer.steps!.filter((_, k) => k !== at)
          }
          else if (event.type === 'note') {
            // The edit's row takes the place of the step that said it was being written.
            // Edits arrive in the order they were written, so each takes the earliest such step.
            const at = answer.steps?.findIndex(noteStep) ?? -1
            if (at >= 0) answer.steps = answer.steps!.filter((_, k) => k !== at)
            answer.edits = [...(answer.edits ?? []), event.edit]
            this.noteEdited(topic, event.edit)
          }
          else if (event.type === 'code') {
            // Runs in a row share their step: each piece of code or output adds to the newest run.
            const runs = (answer.runs ??= [])
            if (!runs.length) runs.push({ code: [], output: [] })
            const run = runs[runs.length - 1]
            if (event.code) run.code.push(event.code)
            if (event.output) run.output.push(event.output)
          } else {
            if (event.text === CODE_STEP) (answer.runs ??= []).push({ code: [], output: [] })
            answer.steps = [...(answer.steps ?? []), event.text]
          }
        }
      } finally {
        stopThinking()
        answer.pending = undefined
      }
    })
  }

  /** Turn over the next of an answer's hint cards. */
  revealHint(topicId: string, messageId: string): void {
    const topic = this.topics.find((t) => t.id === topicId)
    const hints = topic?.chats.flatMap((c) => c.messages).find((m) => m.id === messageId)?.hints
    if (hints && hints.revealed < hints.items.length) hints.revealed++
  }

  /** A quiz in one of a topic's discussions, with the discussion and the request for it. */
  private quizAt(topicId: string, messageId: string) {
    const topic = this.topics.find((t) => t.id === topicId)
    const chat = topic?.chats.find((c) => c.messages.some((m) => m.id === messageId))
    const index = chat?.messages.findIndex((m) => m.id === messageId) ?? -1
    const quiz = chat?.messages[index]?.quiz
    return topic && chat && quiz ? { topic, quiz, asked: chat.messages[index - 1] } : undefined
  }

  /**
   * Record the reader's pick for one of a quiz's multiple-choice questions (each is answered
   * once). Once all questions are answered, see `review`.
   */
  async answerQuiz(
    topicId: string,
    messageId: string,
    question: number,
    choice: number,
    api: QuizApi = this.quizApi,
  ): Promise<void> {
    const at = this.quizAt(topicId, messageId)
    if (!at || isTyped(at.quiz, question) || isAnswered(at.quiz, question) || !at.quiz.questions[question]?.choices[choice]) return
    at.quiz.picked[question] = choice
    await this.review(at, api)
  }

  /**
   * Keep what the reader typed for a question: their answer to a typed question (answered
   * once; graded with the rest at the end), or a guess before uncovering a multiple-choice
   * question's choices, which is kept but not graded.
   */
  async typeQuiz(topicId: string, messageId: string, question: number, text: string, api: QuizApi = this.quizApi): Promise<void> {
    const at = this.quizAt(topicId, messageId)
    if (!at || !text.trim() || !at.quiz.questions[question] || isAnswered(at.quiz, question)) return
    const { quiz } = at
    if (!quiz.typed) quiz.typed = quiz.questions.map(() => null)
    if (!isTyped(quiz, question) && typedText(quiz, question) !== null) return
    quiz.typed[question] = text.trim()
    if (isTyped(quiz, question)) await this.review(at, api)
  }

  /** Show the next of a quiz question's hints, while it is not answered. */
  showQuizHint(topicId: string, messageId: string, question: number) {
    const at = this.quizAt(topicId, messageId)
    const q = at?.quiz.questions[question]
    if (!at || !q || isAnswered(at.quiz, question)) return
    const quiz = at.quiz
    if (!quiz.hints_used) quiz.hints_used = quiz.questions.map(() => 0)
    if ((quiz.hints_used[question] ?? 0) < (q.hints?.length ?? 0)) quiz.hints_used[question] = (quiz.hints_used[question] ?? 0) + 1
  }

  /**
   * Once every question is answered, Haiku grades the typed answers and writes a note on what
   * to review, in one call; nothing to do when there is nothing to grade and every choice was right.
   */
  private async review({ topic, quiz, asked }: { topic: Topic; quiz: Quiz; asked?: ChatMessage }, api: QuizApi): Promise<void> {
    if (quiz.questions.some((_, n) => !isAnswered(quiz, n))) return
    if (!ungraded(quiz) && rightCount(quiz) === quiz.questions.length) return
    quiz.reviewing = 'writing'
    try {
      const { text, grades } = await api.recommend({
        topic: topic.name,
        about: {
          role: 'user',
          text: asked?.text ?? '',
          ...(asked?.context && { context: contextForRequest(asked.context, false, this.indexing[asked.context.docId]?.serverId) }),
        },
        quiz: quizRecord(quiz),
      })
      if (grades.some(Boolean)) quiz.grades = quiz.questions.map((_, n) => grades[n] ?? quiz.grades?.[n] ?? null)
      if (text) quiz.recommendation = text
      quiz.reviewing = undefined
    } catch {
      quiz.reviewing = 'failed'
    }
  }

  /**
   * What the backend needs to make flashcards from `source` in a topic, once its PDFs are
   * uploaded and a picked spot's images are rendered; undefined if the source is gone.
   */
  async flashcardRequest(topicId: string, source: FlashcardSource): Promise<FlashcardRequest | undefined> {
    const topic = this.topics.find((t) => t.id === topicId)
    if (!topic) return undefined
    const uploading = topic.docIds.filter((id) => id in this.uploads).map((id) => this.uploads[id])
    if (uploading.length) await Promise.all(uploading)
    const context = source.kind === 'pick' ? ((await source.ready?.catch(() => undefined)) ?? source.context) : undefined
    const request = flashcardRequest(
      topic,
      source.kind === 'pick' ? { kind: 'pick', context: context! } : source,
      (id) => this.indexing[id]?.serverId,
      (id) => this.docs[id]?.name,
    )
    const instructions = this.instructions.trim()
    return request && { ...request, ...(instructions && { instructions }) }
  }

  /** The topic's PDF the backend knows as `serverId`, if it is still in the topic. */
  docOfServerId(topicId: string, serverId: string): string | undefined {
    const topic = this.topics.find((t) => t.id === topicId)
    return topic?.docIds.find((id) => this.indexing[id]?.serverId === serverId)
  }

  /** Switch how the topic's open discussion answers, from the next question on. */
  setMode(topicId: string, mode: Mode) {
    const topic = this.topics.find((t) => t.id === topicId)
    if (topic) chatOf(topic).mode = mode
  }

  /**
   * Add a question to a discussion and an answer under it, which `respond` fills in from the
   * backend (streaming text, or a quiz). `fill` gives the question's context (the open
   * page, or the spot with its images) before it is sent. The first question also has
   * Haiku name the discussion.
   */
  private async converse(
    topic: Topic,
    chat: Chat,
    asked: Pick<ChatMessage, 'text' | 'context' | 'quote' | 'images' | 'mode' | 'open'>,
    fill: (() => Promise<PageContext | undefined>) | undefined,
    respond: (answer: ChatMessage, request: AskRequest, signal: AbortSignal) => Promise<void>,
  ): Promise<void> {
    const mode = asked.mode && { mode: asked.mode }
    const first = !chat.messages.length
    chat.messages.push({ id: newId(), role: 'user', ...asked })
    chat.messages.push({ id: newId(), role: 'assistant', text: '', status: 'streaming', ...mode })
    chat.updatedAt = Date.now()
    // Read back through the chat, so changes go through Svelte's state.
    const question = chat.messages[chat.messages.length - 2]
    const answer = chat.messages[chat.messages.length - 1]
    const chatId = chat.id
    const controller = new AbortController()
    this.answering.set(chatId, controller)
    try {
      const filled = await fill?.().catch(() => undefined)
      if (filled) question.context = filled
      if (first) void this.nameChat(topic, chat)
      // The model reads what was just typed into a note, and edits on top of it.
      const flushing = flushNotes()
      if (flushing) await flushing
      const uploading = topic.docIds.filter((id) => id in this.uploads).map((id) => this.uploads[id])
      if (uploading.length) await Promise.all(uploading)
      // PDFs whose indexing failed: asking the backend again lets it retry once a while has passed.
      for (const id of topic.docIds) {
        if (this.indexing[id]?.status === 'error' && this.indexing[id]?.serverId) void this.index(id)
      }
      const serverId = (id: string) => this.indexing[id]?.serverId
      const instructions = this.instructions.trim()
      const about = this.about.trim()
      const request = {
        ...askRequest(topic, serverId, this.answerModel, chat, (id) => this.docs[id]?.name),
        ...(this.answerEffort && { effort: this.answerEffort }),
        ...(instructions && { instructions }),
        ...(about && { about }),
        ...(quizTyped.share !== DEFAULT_TYPED_SHARE && { typed_share: quizTyped.share }),
      }
      await respond(answer, request, controller.signal)
      if (controller.signal.reason === STOPPED) return this.takeBack(topic, chat, asked, question, answer)
      answer.status = 'done'
      // An answer that finished after the reader left its discussion was not there to be noted.
      if (!this.isOpen(topic.id, chatId)) this.noteDiscussion(topic, chat)
    } catch (error) {
      if (controller.signal.reason === STOPPED) return this.takeBack(topic, chat, asked, question, answer)
      answer.status = 'error'
      // What had arrived stays, with why the rest didn't.
      const message = error instanceof Error ? error.message : String(error)
      const arrived = answer.text.trim()
      answer.text = arrived ? `${arrived}\n\n*${message}*` : message
    } finally {
      if (this.answering.get(chatId) === controller) this.answering.delete(chatId)
    }
  }

  /**
   * Undo a question whose answer the reader stopped: take it and the answer out of the
   * discussion, and put it back in the box with its spot and quote, ahead of anything typed since.
   */
  private takeBack(
    topic: Topic,
    chat: Chat,
    asked: Pick<ChatMessage, 'text' | 'context' | 'quote' | 'images' | 'mode'>,
    question: ChatMessage,
    answer: ChatMessage,
  ) {
    chat.messages = chat.messages.filter((m) => m.id !== question.id && m.id !== answer.id)
    if (!chat.messages.length) chat.title = undefined
    const typed = topic.draft.trim()
    topic.draft = [asked.text, typed].filter(Boolean).join('\n\n')
    topic.context ??= asked.context
    topic.quote ??= asked.quote
    if (asked.images?.length) topic.images = [...asked.images, ...(topic.images ?? [])].slice(0, MAX_PASTED)
  }

  /**
   * Have Haiku title a discussion from its first question. Until it answers (or if it
   * can't), the discussion goes by the start of the question.
   */
  private async nameChat(topic: Topic, chat: Chat): Promise<void> {
    const asked = chat.messages.find((m) => m.role === 'user')
    if (!asked) return
    const context = asked.context && contextForRequest(asked.context, false, this.indexing[asked.context.docId]?.serverId)
    try {
      const title = await this.titleApi({
        topic: topic.name,
        about: { role: 'user', text: asked.text, ...(asked.mode && { mode: asked.mode }), ...(context && { context }) },
      })
      // A discussion deleted meanwhile is no longer in its topic; the title just goes nowhere.
      // A question taken back (its answer stopped) no longer names the discussion.
      // A name given by hand meanwhile stands.
      if (title && !chat.title && chat.messages.some((m) => m.id === asked.id)) chat.title = title
    } catch {
      // Without a title, the start of the question stands in.
    }
  }

  /**
   * Have Haiku note what is new in a discussion in its topic's register, so the topic's later
   * discussions can build on it. Called when the reader leaves a discussion: only what was
   * answered since the last time is read, and a discussion with no answer is skipped.
   */
  private noteDiscussion(topic: Topic, chat: Chat) {
    if (!chat.messages.some((m) => m.role === 'assistant' && m.status === 'done')) return
    const request = discussionRequest(topic, chat, (id) => this.indexing[id]?.serverId, (id) => this.docs[id]?.name)
    void this.registerApi.note(topic.id, request).catch(() => {})
  }

  /** The discussion open now, with its topic. */
  private openDiscussion(): { topic: Topic; chat: Chat } | undefined {
    const topic = this.activeTopic
    return topic && { topic, chat: chatOf(topic) }
  }

  private isOpen(topicId: string, chatId: string): boolean {
    const topic = this.activeTopic
    return topic?.id === topicId && topic.chatId === chatId
  }

  /** Note the discussion that was open before a switch, if the switch left it (and it still exists). */
  private noteIfLeft(left: { topic: Topic; chat: Chat } | undefined) {
    if (!left || this.isOpen(left.topic.id, left.chat.id)) return
    const topic = this.topics.find((t) => t.id === left.topic.id)
    const chat = topic?.chats.find((c) => c.id === left.chat.id)
    if (topic && chat) this.noteDiscussion(topic, chat)
  }

  selectDoc(id: string) {
    const topic = this.topicOf(id)
    if (!topic) return
    const left = this.openDiscussion()
    topic.activeDocId = id
    this.activeTopicId = topic.id
    this.noteIfLeft(left)
  }

  /** Whether a source is open as a tab. */
  isTabOpen(id: string): boolean {
    return !!this.topicOf(id)?.openDocIds.includes(id)
  }

  /**
   * Close a tab. The PDF stays a source of its topic (and in the model's context), and can be
   * opened again. The tab to its right (or else its left) becomes active.
   */
  closeDoc(id: string) {
    const topic = this.topicOf(id)
    const index = topic?.openDocIds.indexOf(id) ?? -1
    if (!topic || index === -1) return
    topic.openDocIds.splice(index, 1)
    if (topic.activeDocId === id) topic.activeDocId = topic.openDocIds[index] ?? topic.openDocIds[index - 1]
    if (topic.context?.docId === id) topic.context = undefined
  }

  /** Open a source as a tab, at the end, and switch to it. An open one is just switched to. */
  openDoc(id: string) {
    const topic = this.topicOf(id)
    if (!topic) return
    if (!topic.openDocIds.includes(id)) topic.openDocIds.push(id)
    this.selectDoc(id)
  }

  /** Move an open tab to a place in the tab row (0 is first). */
  moveTab(id: string, to: number) {
    const topic = this.topicOf(id)
    const from = topic?.openDocIds.indexOf(id) ?? -1
    if (!topic || from === -1) return
    topic.openDocIds.splice(from, 1)
    topic.openDocIds.splice(Math.max(0, Math.min(to, topic.openDocIds.length)), 0, id)
  }

  /** Take a PDF out of its topic for good, tab and source both. */
  removeDoc(id: string) {
    const topic = this.topicOf(id)
    if (!topic) return
    this.closeDoc(id)
    topic.docIds.splice(topic.docIds.indexOf(id), 1)
    if (topic.context?.docId === id) topic.context = undefined
    const serverId = this.indexing[id]?.serverId
    this.docs = omit(this.docs, [id])
    delete this.indexing[id]
    delete this.pages[id]
    delete this.zooms[id]
    delete this.pdfErrors[id]
    delete this.noteEditing[id]
    delete this.noteChanges[id]
    this.release(serverId)
  }

  /** The other topics that have the same PDF as the tab `docId`. */
  otherTopicsWith(docId: string): Topic[] {
    const serverId = this.indexing[docId]?.serverId
    const topic = this.topicOf(docId)
    if (!serverId) return []
    return this.topics.filter((t) => t !== topic && t.docIds.some((id) => this.indexing[id]?.serverId === serverId))
  }

  /** Whether a tab in any topic has the PDF the backend knows as `serverId`. */
  private inUse(serverId: string): boolean {
    return Object.keys(this.docs).some((id) => this.indexing[id]?.serverId === serverId)
  }

  // A PDF no topic has any more is deleted on the backend with the next save. The backend keeps
  // one copy of each PDF for every topic it is in, so one still in another topic stays.
  private release(serverId: string | undefined) {
    if (!serverId || this.inUse(serverId)) return
    this.released.add(serverId)
    this.onReleased()
  }

  /** Called when a PDF is released, so a save can delete it. App saves soon after. */
  onReleased: () => void = () => {}

  /**
   * The backend ids of PDFs taken out of every topic since this was last called, to send with
   * the save that leaves them out. Give back with `rerelease` any the save did not delete.
   */
  takeReleased(): string[] {
    const ids = [...this.released].filter((id) => !this.inUse(id))
    this.released.clear()
    return ids
  }

  /** Release again PDFs a save could not delete yet. */
  rerelease(ids: string[]) {
    for (const id of ids) this.release(id)
  }

  /** Whether a save has PDFs to delete. */
  hasReleased(): boolean {
    return this.released.size > 0
  }

  /**
   * What to save so the workspace is back next time: the topics, their tabs, chats and
   * modes. Tabs not yet on the backend are left out, and so are the draft and the
   * attached spot, which belong to the moment.
   */
  snapshot(): SavedWorkspace {
    return {
      version: 1,
      activeTopicId: this.activeTopicId,
      ...(this.instructions.trim() && { instructions: this.instructions }),
      ...(this.about.trim() && { about: this.about }),
      settings: {
        theme: settings.theme,
        answerModel: settings.model,
        answerEffort: settings.effort,
        zoomFollowsChat: settings.zoomFollowsChat,
        hideQuizChoices: quizMask.hideChoices,
        typedQuizShare: quizTyped.share,
        sourceNames: this.indexTitles ? 'index' : 'file',
      },
      topics: this.topics.map((topic) => {
        const docs = topic.docIds.flatMap((id): SavedDoc[] => {
          const serverId = this.indexing[id]?.serverId
          const page = this.pages[id]
          const zoom = this.zooms[id]
          const { name, renamed, note } = this.docs[id]
          return serverId ? [{ id, name, serverId, ...(renamed && { renamed }), ...(note && { note }), ...(page > 1 && { page }), ...(zoom && { zoom }) }] : []
        })
        return {
          id: topic.id,
          name: topic.name,
          docs,
          open: topic.openDocIds.filter((id) => docs.some((d) => d.id === id)),
          activeDocId: topic.openDocIds.includes(topic.activeDocId ?? '') && docs.some((d) => d.id === topic.activeDocId) ? topic.activeDocId : topic.openDocIds.find((id) => docs.some((d) => d.id === id)),
          ...(topic.archived && { archived: true }),
          ...(topic.sourcesOpen && { sourcesOpen: true }),
          ...(topic.discussionsOpen === false && { discussionsOpen: false }),
          ...(topic.sourceView && { sourceView: topic.sourceView }),
          ...(topic.scope?.trim() && { scope: topic.scope }),
          ...(topic.conventions?.trim() && { conventions: topic.conventions }),
          chatId: topic.chatId,
          chats: topic.chats
            .filter((c) => c.messages.length || c.id === topic.chatId)
            .map((c) => ({ ...c, messages: c.messages.map(savedMessage) })),
        }
      }),
    }
  }

  /**
   * Bring back a saved workspace. Tabs come back without their PDFs, which are fetched from
   * the backend when they are shown (see loadPdf), so a PDF that can't be fetched never takes
   * its tab out of the topic. Topics opened while it loaded are kept, after the saved ones.
   * Returns the tabs restored, to follow their indexing.
   */
  restore(saved: unknown): string[] {
    if (!isSavedWorkspace(saved)) return []
    const docs: Record<string, Doc> = {}
    const indexing: Record<string, IndexState> = {}
    const pages: Record<string, number> = {}
    const zooms: Record<string, number> = {}
    for (const d of saved.topics.flatMap((t) => t.docs)) {
      docs[d.id] = { id: d.id, name: d.name, ...(d.renamed && { renamed: true }), ...(d.note === true && { note: true }) }
      indexing[d.id] =
        d.note === true
          ? { serverId: d.serverId, status: 'ready', pagesDone: 0, pageCount: 0, kind: 'note' }
          : { serverId: d.serverId, status: 'queued', pagesDone: 0, pageCount: 0 }
      if (d.page) pages[d.id] = d.page
      if (typeof d.zoom === 'number' && d.zoom > 0) zooms[d.id] = d.zoom
    }
    this.docs = { ...docs, ...this.docs }
    this.indexing = { ...indexing, ...this.indexing }
    this.pages = { ...pages, ...this.pages }
    this.zooms = { ...zooms, ...this.zooms }
    const restored = saved.topics.map((t): Topic => {
      const docIds = t.docs.map((d) => d.id).filter((id) => id in docs)
      const openDocIds = t.open ? t.open.filter((id) => docIds.includes(id)) : docIds
      return {
        id: t.id,
        name: t.name,
        docIds,
        openDocIds,
        activeDocId: t.activeDocId && openDocIds.includes(t.activeDocId) ? t.activeDocId : openDocIds[0],
        ...(t.archived === true && { archived: true }),
        ...(t.sourcesOpen && { sourcesOpen: true }),
        ...(t.discussionsOpen === false && { discussionsOpen: false }),
        ...restoredSourceView(t.sourceView),
        ...restoredChats(t),
        ...restoredScope(t),
        ...(typeof t.conventions === 'string' && t.conventions && { conventions: t.conventions }),
        draft: '',
      }
    })
    this.topics = [...restored, ...this.topics]
    // Unless they were already changed while it loaded.
    if (!this.instructions && typeof saved.instructions === 'string') this.instructions = saved.instructions
    if (!this.about && typeof saved.about === 'string') this.about = saved.about
    if (saved.settings && typeof saved.settings === 'object') this.restoreSettings(saved.settings)
    // Discussions saved before they had titles get one now, once.
    for (const topic of this.topics.slice(0, restored.length)) {
      for (const chat of topic.chats) if (!chat.title && chat.messages.length) void this.nameChat(topic, chat)
    }
    if (!this.activeTopicId) {
      this.activeTopicId = restored.some((t) => t.id === saved.activeTopicId) ? saved.activeTopicId : restored[0]?.id
    }
    return Object.keys(docs)
  }
}


function omit<T>(record: Record<string, T>, keys: string[]): Record<string, T> {
  const copy = { ...record }
  for (const key of keys) delete copy[key]
  return copy
}

function sameBytes(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false
  return true
}
