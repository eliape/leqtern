// What the backend is sent: a topic's discussion as the conversation for an answer, the material
// for flashcards, and a discussion for the register to note.

import type { AskRequest, AskTurn, DiscussionRequest, OpenCard, QuizRecord } from './api'
import type { PageContext } from './context'
import type { FlashcardRequest } from './flashcards'
import { firstOpen, isAnswered } from './quiz'
import { type Chat, type ChatMessage, chatOf, type FlashcardSource, type Quiz, type Topic } from './workspace.svelte'

/** A quiz as the backend reads it. */
export function quizRecord({ title, questions, picked, typed, grades, hints_used, recommendation }: Quiz): QuizRecord {
  return {
    title,
    questions,
    picked,
    ...(typed && { typed }),
    ...(grades && { grades }),
    ...(hints_used && { hints_used }),
    ...(recommendation && { recommendation }),
  }
}

/**
 * What the backend needs to answer the newest question in a topic's discussion: the conversation
 * so far, and the backend's ids of the topic's PDFs so it can look things up in
 * them. Only the newest question carries images, which keeps requests small.
 */
export function askRequest(
  topic: Topic,
  serverId: (docId: string) => string | undefined = () => undefined,
  model?: string,
  chat: Chat = chatOf(topic),
  nameOf: (docId: string) => string | undefined = () => undefined,
): AskRequest {
  const turns = sendable(chat.messages)
  return {
    topic: topic.name,
    topic_id: topic.id,
    chat_id: chat.id,
    ...(model && { model }),
    docs: topic.docIds.map(serverId).filter((id): id is string => !!id),
    ...docNames(topic, serverId, nameOf),
    ...(topic.scope?.trim() && { scope: topic.scope.trim() }),
    ...(topic.conventions?.trim() && { conventions: topic.conventions.trim() }),
    messages: turns.map((m, i) => requestTurn(m, i === turns.length - 1, serverId)),
  }
}

/**
 * The topic and the material for making flashcards: a spot with its images, or a discussion's
 * turns up to the answer picked, without images (the model can read pages itself).
 */
export function flashcardRequest(
  topic: Topic,
  source: FlashcardSource,
  serverId: (docId: string) => string | undefined = () => undefined,
  nameOf: (docId: string) => string | undefined = () => undefined,
): FlashcardRequest | undefined {
  const base: FlashcardRequest = {
    topic: topic.name,
    topic_id: topic.id,
    docs: topic.docIds.map(serverId).filter((id): id is string => !!id),
    ...docNames(topic, serverId, nameOf),
    ...(topic.scope?.trim() && { scope: topic.scope.trim() }),
    ...(topic.conventions?.trim() && { conventions: topic.conventions.trim() }),
  }
  if (source.kind === 'pick') {
    return { ...base, context: contextForRequest(source.context, true, serverId(source.context.docId)) }
  }
  const chat = topic.chats.find((c) => c.id === source.chatId)
  const index = chat?.messages.findIndex((m) => m.id === source.messageId) ?? -1
  if (!chat || index === -1) return undefined
  const turns = chat.messages.slice(0, index + 1).filter((m) => m.status !== 'streaming' && m.status !== 'error')
  return { ...base, chat_id: chat.id, messages: turns.map((m) => requestTurn(m, false, serverId)) }
}

/**
 * A discussion for Haiku to note in its topic's register: its turns without images, each with
 * a key that changes when the turn does, so a quiz answered since it was last read is read again.
 * A branch leaves out the messages it copied, which were noted in the discussion it left.
 */
export function discussionRequest(
  topic: Topic,
  chat: Chat,
  serverId: (docId: string) => string | undefined = () => undefined,
  nameOf: (docId: string) => string | undefined = () => undefined,
): DiscussionRequest {
  return {
    topic: topic.name,
    chat_id: chat.id,
    ...(chat.title && { title: chat.title }),
    docs: topic.docIds.map(serverId).filter((id): id is string => !!id),
    ...docNames(topic, serverId, nameOf),
    messages: sendable(chat.messages.slice(chat.branch?.at ?? 0)).map((m) => ({ key: turnKey(m), ...requestTurn(m, false, serverId) })),
  }
}

/**
 * The messages the model sees: not an answer still arriving, and not a question whose answer
 * failed, with that answer, so it never sees a question twice when the reader asks it again.
 */
function sendable(messages: ChatMessage[]): ChatMessage[] {
  return messages.filter((m, i) => m.status !== 'streaming' && m.status !== 'error' && !(m.role === 'user' && messages[i + 1]?.status === 'error'))
}

/** The names the topic's PDFs have here, by backend id, for the request. Left out when none are known. */
function docNames(
  topic: Topic,
  serverId: (docId: string) => string | undefined,
  nameOf: (docId: string) => string | undefined,
): { doc_names?: Record<string, string> } {
  const names: Record<string, string> = {}
  for (const id of topic.docIds) {
    const server = serverId(id)
    const name = nameOf(id)
    if (server && name) names[server] = name
  }
  return Object.keys(names).length ? { doc_names: names } : {}
}

function turnKey(message: ChatMessage): string {
  const { quiz, hints } = message
  if (hints) return `${message.id}/h${hints.revealed}`
  if (!quiz) return message.id
  const answered = quiz.questions.filter((_, n) => isAnswered(quiz, n)).length
  const graded = quiz.grades?.filter(Boolean).length ?? 0
  return `${message.id}/${answered}${graded ? `g${graded}` : ''}${quiz.recommendation ? '+' : ''}`
}

/**
 * The quiz question or turned-over hint on show in one of the last two answers, so a question
 * like "why not B?" reaches the model with it. Undefined when none is.
 */
export function openCard(messages: ChatMessage[]): OpenCard | undefined {
  const answers = messages.filter((m) => m.role === 'assistant').slice(-2).reverse()
  const card = answers.find((m) => m.quiz || m.hints?.revealed)
  if (card?.quiz) {
    const { questions } = card.quiz
    const i = card.openCard ?? firstOpen(card.quiz)
    const q = questions[i]
    return q && { kind: 'quiz', number: i + 1, of: questions.length, text: q.question }
  }
  if (card?.hints) {
    const { items, revealed } = card.hints
    const i = Math.min(card.openCard ?? revealed - 1, revealed - 1)
    return items[i] !== undefined ? { kind: 'hint', number: i + 1, of: items.length, text: items[i] } : undefined
  }
  return undefined
}

/** One message as the backend reads it. */
function requestTurn(m: ChatMessage, withImages: boolean, serverId: (docId: string) => string | undefined): AskTurn {
  return {
    role: m.role,
    text: m.status === 'error' ? '' : m.quote ? withQuote(m.quote, m.text) : m.text,
    context: m.context && contextForRequest(m.context, withImages, serverId(m.context.docId)),
    ...(m.images?.length && { images: m.images.map((i) => ({ media_type: i.mediaType, ...(withImages && i.data && { data: i.data }) })) }),
    ...(m.role === 'user' && m.mode && { mode: m.mode }),
    ...(m.quiz && { quiz: quizRecord(m.quiz) }),
    ...(m.hints && { hints: { items: m.hints.items, revealed: m.hints.revealed } }),
    ...(m.role === 'user' && m.open && { open: m.open }),
  }
}

/** A reply to part of an answer, as the model reads it: the quoted part, then the reader's words. */
export function withQuote(quote: string, text: string): string {
  const quoted = quote.split('\n').map((line) => `> ${line}`).join('\n')
  return `Replying to this part of your answer:\n${quoted}\n\n${text}`
}

export function contextForRequest(context: PageContext, withImages: boolean, docId: string | undefined) {
  return {
    doc_id: docId,
    doc_name: context.docName,
    page: context.page,
    page_label: context.pageLabel,
    section: context.section,
    point: context.point,
    selection: context.selection,
    nearby_text: context.nearbyText,
    ...(context.kind && { kind: context.kind }),
    ...(withImages && {
      page_image: context.pageImage,
      image_pages: context.imagePages,
      page_texts: context.pageTexts,
    }),
  }
}
