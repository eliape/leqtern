import type { Cite } from './markdown'

/** The step the backend sends when the model starts running code; its code runs follow it. */
export const CODE_STEP = 'Running code'

/** The step the backend sends while the model writes a visual. */
export const VISUAL_STEP = 'Drawing a visual'

/**
 * Steps the backend names while they run ("Writing a quiz"), with the words to show once
 * they are done. Lookups arrive already done ("Searched for …") and are shown as they are.
 */
const PAST: Record<string, string> = {
  'Writing a quiz': 'Wrote a quiz',
  'Checking for duplicates': 'Checked for duplicates',
  [CODE_STEP]: 'Ran code',
  [VISUAL_STEP]: 'Drew a visual',
}

/**
 * Steps the backend sends while the model writes one of the reader's notes ("Creating Exam
 * schedule", "Editing Formula sheet › Fourier"), with their past tense. Once the edit is made, its
 * row in the chat takes the step's place.
 */
const NOTE_STEPS: [RegExp, string][] = [
  [/^Creating /, 'Created '],
  [/^Adding to /, 'Added to '],
  [/^Editing /, 'Edited '],
  [/^Writing a note$/, 'Wrote a note'],
]

/** Whether a step is the model writing a note (see NOTE_STEPS). */
export function noteStep(text: string): boolean {
  return NOTE_STEPS.some(([pattern]) => pattern.test(text))
}

function pastOf(text: string): string | undefined {
  if (text in PAST) return PAST[text]
  const found = NOTE_STEPS.find(([pattern]) => pattern.test(text))
  return found && text.replace(found[0], found[1])
}

/** Whether a step is one that runs a while, so it reads "…ing…" until it ends. */
export function ongoing(text: string): boolean {
  return pastOf(text) !== undefined
}

/** A step's label: "Writing a quiz…" while it runs, "Wrote a quiz" once it is done. */
export function stepLabel(text: string, running: boolean): string {
  const past = pastOf(text)
  if (!past) return text
  return running ? `${text}…` : past
}

/** A lookup step about one source, so it can show the source's display name (and pages read). */
export type SourceStep = { verb: string; doc: string; cites?: Cite[]; more?: string }

/**
 * A note read by section: "Read Plan, § Week 1 and 2 more sections" (the icon opens Week 1), or
 * "Read Plan" when only its title section was read.
 */
function noteRead(text: string, names: string[]): SourceStep | undefined {
  for (const doc of [...names].sort((a, b) => b.length - a.length)) {
    if (!text.startsWith(`Read ${doc}`)) continue
    const rest = text.slice(`Read ${doc}`.length)
    if (!rest) return { verb: 'Read', doc, cites: [{ doc, page: 1 }] }
    const section = /^, § (.+?)( and \d+ more sections?)?$/.exec(rest)
    if (section) return { verb: 'Read', doc, cites: [{ doc, page: 1, heading: section[1] }], more: section[2] }
  }
  return undefined
}

/**
 * "Read book.pdf, pp. 3–5" or "Looked at the outline of book.pdf", for a PDF of the topic
 * (`names`, longest first wins). Pages listed with commas become runs: "pp. 3, 4, 9" is 3–4 and 9.
 */
export function sourceStep(text: string, names: string[]): SourceStep | undefined {
  const outline = /^Looked at the outline of (.+)$/.exec(text)
  if (outline && names.includes(outline[1])) return { verb: 'Looked at the outline of', doc: outline[1] }
  const read = /^Read (.+), pp?\. ([\d–, ]+)$/.exec(text)
  if (!read || !names.includes(read[1])) return noteRead(text, names)
  const pages: number[] = []
  for (const part of read[2].split(',')) {
    const [from, to = from] = part.split('–').map((n) => Number(n.trim()))
    if (!from || !to) return undefined
    for (let n = from; n <= to && pages.length < 500; n++) pages.push(n)
  }
  const cites: Cite[] = []
  for (const page of pages) {
    const last = cites.at(-1)
    if (last && (last.end ?? last.page) === page - 1) last.end = page
    else cites.push({ doc: read[1], page })
  }
  return { verb: 'Read', doc: read[1], cites }
}
