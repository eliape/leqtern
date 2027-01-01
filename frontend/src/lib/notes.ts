// The reader's notes: Markdown split into sections at its #, ## and ### headings, as the backend
// splits them (notes.py), so a section number means the same on both sides.

/** A part of a note: a heading (level 1 to 3, 0 for text before the first) and what follows it. */
export type NoteSection = { number: number; level: number; title: string; text: string }

const HEADING = /^(#{1,3})[ \t]+(.+?)[ \t]*#*[ \t]*$/
const FENCE = /^\s*(```|~~~)/

/** A note's sections, ignoring heading-like lines inside code blocks and display maths. */
export function noteSections(text: string): NoteSection[] {
  const found: { level: number; title: string; lines: string[] }[] = [{ level: 0, title: '', lines: [] }]
  let fence: string | undefined
  let maths = false
  for (const line of text.split('\n')) {
    if (fence === undefined && !maths) {
      const heading = HEADING.exec(line)
      if (heading) {
        found.push({ level: heading[1].length, title: heading[2].trim(), lines: [line] })
        continue
      }
    }
    found[found.length - 1].lines.push(line)
    const opened = FENCE.exec(line)
    if (fence !== undefined) {
      if (opened && opened[1] === fence) fence = undefined
    } else if (opened && !maths) fence = opened[1]
    else if ((line.match(/\$\$/g)?.length ?? 0) % 2 === 1) maths = !maths
  }
  if (!found[0].lines.join('\n').trim()) found.shift()
  return found.map((s, i) => ({ number: i + 1, level: s.level, title: s.title, text: s.lines.join('\n').replace(/^\n+|\n+$/g, '') }))
}

const TASK = /^(\s*(?:[-*+]|\d+[.)])\s+\[)([ xX])(\])(?= )/

/**
 * Tick or untick the `index`th task line ("- [ ] …", "- [x] …") of a piece of note text,
 * counting as the rendered note does: not inside code blocks or display maths.
 */
export function toggleTask(text: string, index: number): string | undefined {
  const lines = text.split('\n')
  let fence: string | undefined
  let maths = false
  let seen = 0
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (fence === undefined && !maths) {
      const task = TASK.exec(line)
      if (task && seen++ === index) {
        lines[i] = task[1] + (task[2] === ' ' ? 'x' : ' ') + task[3] + line.slice(task[0].length)
        return lines.join('\n')
      }
    }
    const opened = FENCE.exec(line)
    if (fence !== undefined) {
      if (opened && opened[1] === fence) fence = undefined
    } else if (opened && !maths) fence = opened[1]
    else if ((line.match(/\$\$/g)?.length ?? 0) % 2 === 1) maths = !maths
  }
  return undefined
}

/** A note's name from its text: its first # heading, if it has one. */
export function noteTitle(text: string): string | undefined {
  return noteSections(text).find((s) => s.level === 1)?.title
}

/** One line of a change: kept, taken out or put in. */
export type DiffLine = { kind: 'same' | 'removed' | 'added'; text: string }

/** What changed between two texts, line by line (longest common subsequence). */
export function lineDiff(before: string, after: string): DiffLine[] {
  const a = before ? before.split('\n') : []
  const b = after ? after.split('\n') : []
  // Long texts would make the table too big: show them as all taken out and all put in.
  if (a.length * b.length > 250_000) {
    return [...a.map((text) => ({ kind: 'removed' as const, text })), ...b.map((text) => ({ kind: 'added' as const, text }))]
  }
  const common = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      common[i][j] = a[i] === b[j] ? common[i + 1][j + 1] + 1 : Math.max(common[i + 1][j], common[i][j + 1])
    }
  }
  const lines: DiffLine[] = []
  let i = 0
  let j = 0
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      lines.push({ kind: 'same', text: a[i] })
      i++
      j++
    } else if (j < b.length && (i === a.length || common[i][j + 1] >= common[i + 1][j])) {
      lines.push({ kind: 'added', text: b[j++] })
    } else {
      lines.push({ kind: 'removed', text: a[i++] })
    }
  }
  return lines
}

/** A safe file name for a download, ending in `.ext` (`fallback` if the name has nothing left). */
export function downloadFileName(name: string, ext: string, fallback: string): string {
  const base = name.replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim() || fallback
  return base.toLowerCase().endsWith(`.${ext}`) ? base : `${base}.${ext}`
}

/** A file name for downloading a note. */
export const noteFileName = (name: string) => downloadFileName(name, 'md', 'Note')

/** Save a file through the browser's download, from a URL or from bytes in hand. */
export function saveDownload(fileName: string, from: string | Blob) {
  const url = typeof from === 'string' ? from : URL.createObjectURL(from)
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  document.body.append(link)
  link.click()
  link.remove()
  if (typeof from !== 'string') setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/**
 * Saves still waiting in open notes. A question waits for them, so the model reads what the
 * reader just typed, and its edits never land on top of unsaved text.
 */
const pending = new Set<() => Promise<void>>()

export function onFlush(flush: () => Promise<void>): () => void {
  pending.add(flush)
  return () => pending.delete(flush)
}

/** Wait for open notes' saves, if any note has one; undefined when none has. */
export function flushNotes(): Promise<void> | undefined {
  if (!pending.size) return undefined
  return Promise.all([...pending].map((flush) => flush().catch(() => {}))).then(() => {})
}
