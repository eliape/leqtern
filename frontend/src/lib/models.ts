/** The models the chat offers. The backend accepts exactly these (ask.py's AnswerModel). */
export const MODELS = [
  { id: 'claude-opus-5-5', name: 'Opus 5.5', hint: 'Best answers' },
  { id: 'claude-sonnet-5-5', name: 'Sonnet 5.5', hint: 'Faster, about half the cost' },
] as const

export type ModelId = (typeof MODELS)[number]['id']

/** Sonnet answers for well under half what Opus costs; Opus stays a pick away in the menu. */
export const DEFAULT_MODEL: ModelId = 'claude-sonnet-5-5'

// Named anew when Sonnet became the default (December 2026), so a pick of Opus from before
// doesn't carry over: the app starts on Sonnet once, and picks from then on are remembered.
const KEY = 'leqtern.answerModel'

/** The model picked last time in this browser, or the default. */
export function savedModel(): ModelId {
  try {
    const id = localStorage.getItem(KEY)
    return MODELS.find((m) => m.id === id)?.id ?? DEFAULT_MODEL
  } catch {
    return DEFAULT_MODEL
  }
}

export function saveModel(id: ModelId) {
  try {
    localStorage.setItem(KEY, id)
  } catch {
    // Storage can be unavailable (private windows); the pick just isn't remembered.
  }
}

/** How hard the model works on answers and quizzes. The backend accepts exactly these (ask.py's Effort). */
export const EFFORTS = [
  { id: 'low', name: 'Low', hint: 'Low effort: quick answers, the cheapest' },
  { id: 'medium', name: 'Medium', hint: 'Medium effort: thinks longer and looks up more, so slower and dearer' },
  { id: 'high', name: 'High', hint: 'High effort: thinks hardest, for tough problems; slowest and dearest' },
] as const

export type EffortId = (typeof EFFORTS)[number]['id']

const EFFORT_KEY = 'leqtern.effort'

/** The effort picked last time in this browser, or low. */
export function savedEffort(): EffortId {
  try {
    const id = localStorage.getItem(EFFORT_KEY)
    return EFFORTS.find((e) => e.id === id)?.id ?? EFFORTS[0].id
  } catch {
    return EFFORTS[0].id
  }
}

export function saveEffort(id: EffortId) {
  try {
    localStorage.setItem(EFFORT_KEY, id)
  } catch {
    // Not remembered without storage, like the model.
  }
}
