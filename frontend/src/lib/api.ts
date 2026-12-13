import type { VisualSpec } from './visualFrame'
/**
 * One question. Multiple choice (`kind` 'choice' or missing): `answer` is the index of the right
 * choice. Typed: the reader types an answer, compared with `model_answer`; no choices, `answer` -1.
 */
export type QuizQuestion = {
  kind?: 'choice' | 'typed'
  question: string
  choices: string[]
  answer: number
  explanation: string
  /** For each choice, the mistake that leads to it; null for the right one. Older quizzes have none. */
  misconceptions?: (string | null)[]
  /** Hints the reader can ask for while answering, gentlest first (at most two). */
  hints?: string[]
  /** Typed questions: the answer, and what an answer must get right to count. */
  model_answer?: string | null
  key_points?: string[]
}

/** How a typed answer was graded, with a sentence on what was missing or wrong. */
export type Grade = { verdict: 'right' | 'partly' | 'wrong'; feedback: string }

/** A quiz as the model writes it. */
export type WrittenQuiz = { title: string; questions: QuizQuestion[] }

/**
 * A quiz as the chat keeps it: the reader's pick for each multiple-choice question; what they
 * typed for each question (a typed answer, or a guess before seeing the choices); grades for
 * what they typed (typed answers only, for now; guesses could earn bonus points later); and
 * what to review. Older quizzes have no `typed` or `grades`.
 */
export type QuizRecord = WrittenQuiz & {
  picked: (number | null)[]
  typed?: (string | null)[]
  grades?: (Grade | null)[]
  /** For each question, how many of its hints the reader looked at. */
  hints_used?: number[]
  recommendation?: string
}

/** One turn of the conversation, as the backend reads it. */
export type AskTurn = {
  role: 'user' | 'assistant'
  text: string
  context?: Record<string, unknown>
  /** Images the reader pasted; only the newest question sends their data. */
  images?: { media_type: string; data?: string }[]
  /** Set on the reader's turns in a Socratic session, where the model asks the questions, and on quiz requests from older chats. */
  mode?: 'socratic' | 'quiz'
  /** On the model's side: a quiz it wrote, with how the reader did. */
  quiz?: QuizRecord
  /** On the model's side: hints it showed, with how many the reader turned over. */
  hints?: Hints
  /** On the reader's side: the quiz question or hint they had open in the chat when asking. */
  open?: OpenCard
}

/** A quiz question or a hint on show in the chat, as a question about it needs it. */
export type OpenCard = { kind: 'quiz' | 'hint'; number: number; of: number; text: string }

export type AskRequest = {
  topic: string
  /** The topic's and the discussion's ids, so the answer gets the topic's notes on other discussions. */
  topic_id?: string
  chat_id?: string
  /** The backend's ids of the topic's PDFs, in tab order. */
  docs?: string[]
  /** The name each of those PDFs has in this topic, by backend id: citations use these. */
  doc_names?: Record<string, string>
  messages: AskTurn[]
  /** Which model answers. The backend's default (ANSWER_MODEL) when left out. */
  model?: string
  /** How hard the model works on answers and quizzes. The backend's default (low) when left out. */
  effort?: string
  /** The reader's own instructions for every answer, from Settings. */
  instructions?: string
  /** What the reader wrote about themselves in Settings. */
  about?: string
  /** What the topic covers and what the reader studies it for, and the conventions its answers follow, in their words. */
  scope?: string
  conventions?: string
  /** The most of a quiz's questions that may be typed, from 0 to 1. The backend's default (0.4) when left out. */
  typed_share?: number
}

/**
 * A piece of an answer's text, a piece of the summary of the model's thinking, or a lookup
 * the model made while answering.
 */
export type AnswerEvent =
  | { type: 'text' | 'thinking' | 'step'; text: string }
  | { type: 'hints'; hints: string[]; solution?: boolean }
  | { type: 'quiz'; quiz: WrittenQuiz }
  | { type: 'code'; code?: string; output?: string }
  | { type: 'note'; edit: NoteEdit }
  // A visual that failed to draw: the model makes it again, so it leaves the text.
  | { type: 'drop_visual'; id: string }
  // The model has begun writing a quiz or a visual: a placeholder card, titled once the title is written.
  | ({ type: 'pending' } & PendingCard)

/**
 * An edit the model made to one of the reader's notes, as the chat shows it: the note (its
 * backend id and name), the section, its text before and after, and the revision the edit made,
 * to undo it with. `created` for a new note; `undone` once the reader undid it.
 */
export type NoteEdit = {
  doc: string
  name: string
  action: 'create' | 'append' | 'replace_section'
  section: string
  before: string
  after: string
  revision: number
  created?: boolean
  undone?: boolean
}

/** A quiz or a visual being written, shown as a shimmering card of its shape. */
export type PendingCard = { card: 'quiz' | 'visual'; title?: string }

/** Hints the model showed for an exercise, and how many of them the reader has turned over. */
export type Hints = {
  items: string[]
  revealed: number
  /** Whether the last card is the full solution rather than a hint. */
  solution?: boolean
}

/** Something that streams an answer. `fetchAnswer` is the real one; tests pass fakes. */
export type AnswerStream = (request: AskRequest, signal?: AbortSignal) => AsyncIterable<AnswerEvent>

/**
 * Ask the backend a question and yield the answer as it arrives. The backend
 * sends newline-delimited JSON: text and thinking pieces and lookup steps, then "done" or an error.
 */
export async function* fetchAnswer(
  request: AskRequest,
  signal?: AbortSignal,
  fetchFn: typeof fetch = fetch,
): AsyncGenerator<AnswerEvent> {
  const res = await fetchFn('/api/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
    signal,
  })
  if (!res.ok || !res.body) throw await backendError(res)
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffered = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (value) buffered += value
    const lines = buffered.split('\n')
    buffered = done ? '' : lines.pop()!
    for (const line of lines) {
      if (!line.trim()) continue
      const event = JSON.parse(line) as {
        type: string
        text?: string
        message?: string
        hints?: unknown
        quiz?: WrittenQuiz
        code?: unknown
        output?: unknown
        edit?: NoteEdit
        id?: unknown
        card?: unknown
        title?: unknown
      }
      if (event.type === 'note' && event.edit && typeof event.edit.doc === 'string') yield { type: 'note', edit: event.edit }
      else if (event.type === 'quiz' && event.quiz && Array.isArray(event.quiz.questions)) yield { type: 'quiz', quiz: event.quiz }
      // Hints whose last card is the full solution.
      else if (event.type === 'hints' && Array.isArray(event.hints) && (event as { solution?: unknown }).solution === true)
        yield { type: 'hints', hints: event.hints.filter((h): h is string => typeof h === 'string'), solution: true }
      else if (event.type === 'hints' && Array.isArray(event.hints))
        yield { type: 'hints', hints: event.hints.filter((h): h is string => typeof h === 'string') }
      else if (event.type === 'pending' && (event.card === 'quiz' || event.card === 'visual'))
        yield { type: 'pending', card: event.card, ...(typeof event.title === 'string' && event.title && { title: event.title }) }
      else if (event.type === 'drop_visual' && typeof event.id === 'string') yield { type: 'drop_visual', id: event.id }
      else if (event.type === 'code')
        yield {
          type: 'code',
          code: typeof event.code === 'string' ? event.code : undefined,
          output: typeof event.output === 'string' ? event.output : undefined,
        }
      else if ((event.type === 'text' || event.type === 'thinking' || event.type === 'step') && event.text)
        yield { type: event.type, text: event.text }
      else if (event.type === 'error') throw new Error(event.message ?? 'Something went wrong while answering.')
      else if (event.type === 'done') return
    }
    if (done) throw new Error('The answer stopped before it was finished.')
  }
}

/** A failed request, with the reason the backend gives and its HTTP status. */
export class BackendError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

/** The reason the backend gives for a failed request, as an Error. */
export async function backendError(res: Response): Promise<BackendError> {
  const detail = await res
    .json()
    .then((body: { detail?: unknown }) => (typeof body.detail === 'string' ? body.detail : undefined))
    .catch(() => undefined)
  return new BackendError(detail ?? `The backend returned an error (${res.status}). Is it running?`, res.status)
}

/** How far the backend has got with indexing a PDF. */
export type IndexStatus = {
  id: string
  status: 'queued' | 'indexing' | 'ready' | 'error'
  pages_done: number
  page_count: number
  error?: string
  /** From the index, once it is ready: the document's own title and what kind of document it is. */
  title?: string
  kind?: string
  /** The name the PDF was first uploaded under, and when (Unix seconds). */
  file_name?: string
  uploaded?: number
}

/** Give the backend a PDF to keep and index. Adding the same file again is cheap: it is stored once. */
export async function uploadDoc(name: string, data: Uint8Array, fetchFn: typeof fetch = fetch): Promise<IndexStatus> {
  const res = await fetchFn(`/api/docs?name=${encodeURIComponent(name)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/pdf' },
    body: data as BodyInit,
  })
  if (!res.ok) throw await backendError(res)
  return (await res.json()) as IndexStatus
}

/** Have the backend try indexing a PDF again after it failed. */
export async function retryIndex(id: string, fetchFn: typeof fetch = fetch): Promise<IndexStatus> {
  const res = await fetchFn(`/api/docs/${encodeURIComponent(id)}/index`, { method: 'POST' })
  if (!res.ok) throw await backendError(res)
  return (await res.json()) as IndexStatus
}

export async function fetchIndexStatus(id: string, fetchFn: typeof fetch = fetch): Promise<IndexStatus> {
  const res = await fetchFn(`/api/docs/${encodeURIComponent(id)}`)
  if (!res.ok) throw await backendError(res)
  return (await res.json()) as IndexStatus
}

/**
 * A section the index found: its heading, level (1 is the top), first page and, when
 * known, how far down that page the heading is (0 top, 1 bottom).
 */
export type IndexSection = { title: string; level: number; start_page: number; top?: number | null }

/** The sections indexed so far, in page order. Empty before the first pages are indexed. */
export async function fetchIndexSections(id: string, fetchFn: typeof fetch = fetch): Promise<IndexSection[]> {
  const res = await fetchFn(`/api/docs/${encodeURIComponent(id)}/index`)
  if (res.status === 404) return []
  if (!res.ok) throw await backendError(res)
  return ((await res.json()) as { sections?: IndexSection[] }).sections ?? []
}

/** A PDF the backend keeps, by its id, for reopening a saved tab. */
export async function fetchPdf(id: string, fetchFn: typeof fetch = fetch): Promise<Uint8Array> {
  const res = await fetchFn(`/api/docs/${encodeURIComponent(id)}/pdf`)
  if (!res.ok) throw await backendError(res)
  return new Uint8Array(await res.arrayBuffer())
}

/**
 * The workspace saved last time (an empty object before anything was saved), with the
 * revision the next save is based on.
 */
export async function fetchSavedWorkspace(fetchFn: typeof fetch = fetch): Promise<{ revision?: number } & Record<string, unknown>> {
  const res = await fetchFn('/api/workspace')
  if (!res.ok) throw await backendError(res)
  return res.json()
}

/** Where a save comes from: the revision the tab last loaded or saved, and the tab's id. */
export type SaveFrom = { base: number; writer: string }

/** What a save did: the workspace's new revision, and which released PDFs it deleted. */
export type Saved = { revision: number; deleted: string[]; later: string[] }

/**
 * Save the workspace (already turned into JSON) on disk, replacing what was saved. Fails with
 * status 409 when another tab saved since `from.base`. `release` names PDFs (backend ids) taken
 * out of a topic since the last save: the backend deletes those no topic has any more, except
 * ones uploaded moments ago, which it returns in `later` to send again.
 */
export async function saveWorkspace(
  json: string,
  from: SaveFrom,
  { keepalive = false, release = [] }: { keepalive?: boolean; release?: string[] } = {},
  fetchFn: typeof fetch = fetch,
): Promise<Saved> {
  const query = new URLSearchParams({ base: String(from.base), writer: from.writer })
  for (const id of release) query.append('release', id)
  const res = await fetchFn(`/api/workspace?${query}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: json,
    keepalive,
  })
  if (!res.ok) throw await backendError(res)
  const saved = (await res.json()) as Partial<Saved>
  return { revision: saved.revision ?? from.base, deleted: saved.deleted ?? [], later: saved.later ?? [] }
}

/** What a finished quiz was about (the request for it) and how it went. */
export type RecommendationRequest = { topic: string; about: AskTurn; quiz: QuizRecord }

/** After a quiz: grades for its typed answers (by question, null for the rest) and what to review. */
export type QuizReview = { text: string | null; grades: (Grade | null)[] }

/** Grades for a quiz's typed answers and a short note on what to review (null when every answer was right). */
export async function fetchRecommendation(request: RecommendationRequest, fetchFn: typeof fetch = fetch): Promise<QuizReview> {
  const res = await fetchFn('/api/quiz/recommendation', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (!res.ok) throw await backendError(res)
  const review = (await res.json()) as Partial<QuizReview>
  return { text: review.text ?? null, grades: review.grades ?? [] }
}

/** The first question of a discussion, for Haiku to name it. */
export type TitleRequest = { topic: string; about: AskTurn }

/** A few words naming a discussion, or null if none came. */
export async function fetchChatTitle(request: TitleRequest, fetchFn: typeof fetch = fetch): Promise<string | null> {
  const res = await fetchFn('/api/chat-title', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (!res.ok) throw await backendError(res)
  return ((await res.json()) as { text: string | null }).text
}

/** A turn of a discussion for the register. `key` names it, and changes when the turn does (a quiz being answered). */
export type RegisterTurn = AskTurn & { key: string }

/** A discussion the reader left, for Haiku to note what is new in it in the topic's register. */
export type DiscussionRequest = {
  topic: string
  chat_id: string
  title?: string
  /** The backend's ids of the topic's PDFs. */
  docs: string[]
  messages: RegisterTurn[]
}

/** Have Haiku note what is new in a discussion in its topic's register. Questions asked meanwhile wait for it. */
export async function noteDiscussion(topicId: string, request: DiscussionRequest, fetchFn: typeof fetch = fetch): Promise<void> {
  const res = await fetchFn(`/api/topics/${encodeURIComponent(topicId)}/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
  if (!res.ok) throw await backendError(res)
}

/** Delete a topic's register, when the topic is deleted. */
export async function forgetRegister(topicId: string, fetchFn: typeof fetch = fetch): Promise<void> {
  const res = await fetchFn(`/api/topics/${encodeURIComponent(topicId)}/register`, { method: 'DELETE' })
  if (!res.ok) throw await backendError(res)
}

/** A note's text and revision, as the backend has it. */
export type NoteText = { id: string; text: string; revision: number }

/** Start a note on the backend. */
export async function createNote(text = '', fetchFn: typeof fetch = fetch): Promise<NoteText> {
  const res = await fetchFn('/api/notes', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) })
  if (!res.ok) throw await backendError(res)
  return (await res.json()) as NoteText
}

export async function fetchNote(id: string, fetchFn: typeof fetch = fetch): Promise<NoteText> {
  const res = await fetchFn(`/api/notes/${encodeURIComponent(id)}`)
  if (!res.ok) throw await backendError(res)
  return (await res.json()) as NoteText
}

/** Save a note's text. Fails with status 409 when the note changed since `base`. */
export async function saveNote(id: string, text: string, base: number | undefined, fetchFn: typeof fetch = fetch): Promise<NoteText> {
  const query = base === undefined ? '' : `?base=${base}`
  const res = await fetchFn(`/api/notes/${encodeURIComponent(id)}${query}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
    keepalive: text.length < 60_000,
  })
  if (!res.ok) throw await backendError(res)
  return (await res.json()) as NoteText
}

/** Put a note back as it was before the model's edit that made `revision`. 409 if it changed since. */
export async function undoNoteEdit(id: string, revision: number, fetchFn: typeof fetch = fetch): Promise<NoteText> {
  const res = await fetchFn(`/api/notes/${encodeURIComponent(id)}/undo?revision=${revision}`, { method: 'POST' })
  if (!res.ok) throw await backendError(res)
  return (await res.json()) as NoteText
}

/** A visual the model made, to show in its sealed frame. */
export async function fetchVisual(id: string, fetchFn: typeof fetch = fetch): Promise<VisualSpec> {
  const res = await fetchFn(`/api/visuals/${id}`)
  if (!res.ok) throw await backendError(res)
  return (await res.json()) as VisualSpec
}

/**
 * Tell the backend whether a visual drew, while its answer is still being written: one that
 * failed goes back to the model to be fixed.
 */
export async function reportVisual(id: string, error: string | null, fetchFn: typeof fetch = fetch): Promise<void> {
  await fetchFn(`/api/visuals/${id}/report`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ error }),
  }).catch(() => undefined)
}
