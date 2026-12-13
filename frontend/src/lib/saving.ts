// The saved workspace: turning messages into what is saved, and bringing saved topics back,
// including from files written by older versions.

import type { Chat, ChatMessage, Mode, SavedTopic, SavedWorkspace, Topic } from './workspace.svelte'

let nextId = 0
/** A new id for a tab, topic, discussion or message: unique in this page, and sorts by time. */
export const newId = () => `${Date.now().toString(36)}-${nextId++}`

/** A discussion with nothing in it yet. */
export function emptyChat(): Chat {
  return { id: newId(), messages: [], mode: 'normal', updatedAt: Date.now() }
}

/**
 * A saved topic's discussions, with one open. A topic saved when it had only one chat
 * brings it back as its one discussion.
 */
export function restoredChats(saved: SavedTopic): Pick<Topic, 'chats' | 'chatId'> {
  const chats: Chat[] = Array.isArray(saved.chats)
    ? saved.chats.map((c) => ({
        id: c.id,
        ...(c.title && { title: c.title }),
        ...(c.branch && { branch: c.branch }),
        messages: c.messages.map(restoredMessage),
        mode: validMode(c.mode),
        updatedAt: c.updatedAt || 0,
      }))
    : [{ id: newId(), messages: (saved.chat ?? []).map(restoredMessage), mode: validMode(saved.mode), updatedAt: 0 }]
  if (!chats.length) chats.push(emptyChat())
  const chatId = chats.some((c) => c.id === saved.chatId) ? saved.chatId! : chats[0].id
  return { chats, chatId }
}

/** A saved topic's scope. One saved when it had a purpose instead brings that back as its scope. */
export function restoredScope(saved: SavedTopic): Pick<Topic, 'scope'> {
  const scope = [saved.scope, saved.purpose].find((s) => typeof s === 'string' && s)
  return scope ? { scope } : {}
}

function validMode(mode: unknown): Mode {
  // Quiz was a mode once; quizzes are now asked for in Normal.
  return mode === 'socratic' ? mode : 'normal'
}

export function isSavedWorkspace(value: unknown): value is SavedWorkspace {
  const saved = value as SavedWorkspace | null
  return !!saved && saved.version === 1 && Array.isArray(saved.topics)
}

/**
 * A message as saved: its spot without the page image, text and thumbnail, which only a new question needs.
 * An answer still arriving is saved without what has arrived (it comes back as stopped), so the
 * workspace is not saved again for every piece of it.
 */
export function savedMessage(message: ChatMessage): ChatMessage {
  if (message.status === 'streaming') {
    const { id, role, status, mode } = message
    return { id, role, text: '', status, ...(mode && { mode }) }
  }
  const { context, openCard: _open, pending: _pending, images, ...others } = message
  // Pasted images keep only their thumbnails.
  const rest: ChatMessage = { ...others, ...(images?.length && { images: images.map(({ data: _data, ...image }) => image) }) }
  if (!context) return { ...rest }
  // The chip's thumbnail isn't saved either: a few kilobytes per question add up to megabytes.
  const { pageImage: _image, imagePages: _pages, pageTexts: _texts, thumbnail: _thumbnail, ...spot } = context
  return { ...rest, context: { ...spot, pageTexts: [] } }
}

/** An answer (or a note on what to review) that was still arriving when the app closed did not finish. */
export function restoredMessage(message: ChatMessage): ChatMessage {
  if (message.quiz?.reviewing === 'writing') return { ...message, quiz: { ...message.quiz, reviewing: 'failed' } }
  if (message.status !== 'streaming') return message
  const stopped = message.mode === 'quiz' ? 'The quiz stopped when the app was closed.' : 'The answer stopped when the app was closed.'
  return { ...message, status: 'error', text: message.text || stopped }
}
