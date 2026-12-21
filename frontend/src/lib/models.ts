/** The models the chat offers. The backend accepts exactly these (ask.py's AnswerModel). */
export const MODELS = [
  { id: 'claude-opus-5-6', name: 'Opus 5.6', hint: 'Best answers' },
  { id: 'claude-sonnet-5-6', name: 'Sonnet 5.6', hint: 'Faster, about half the cost' },
] as const

export type ModelId = (typeof MODELS)[number]['id']

/** Sonnet answers for well under half what Opus costs; Opus stays a pick away in the menu. */
export const DEFAULT_MODEL: ModelId = 'claude-sonnet-5-6'

// Named anew when Sonnet became the default (December 2026), so a pick of Opus from before
// doesn't carry over: the app starts on Sonnet once, and picks from then on are remembered.
const KEY = 'leqtern.answerModel'

// Picks saved before the 5.6 models came out (December 2026) move to the same model's 5.6.
const RENAMED: Record<string, ModelId> = {
  'claude-opus-5-5': 'claude-opus-5-6',
  'claude-sonnet-5-5': 'claude-sonnet-5-6',
}

/** A saved model id as one the menu offers, or undefined if it is none of them. */
export function knownModel(id: unknown): ModelId | undefined {
  if (typeof id !== 'string') return undefined
  return MODELS.find((m) => m.id === (RENAMED[id] ?? id))?.id
}

/** The model picked last time in this browser, or the default. */
export function savedModel(): ModelId {
  try {
    return knownModel(localStorage.getItem(KEY)) ?? DEFAULT_MODEL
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

/** Medium since the 5.6 models (December 2026); low gave Sonnet too little room to think. */
export const DEFAULT_EFFORT: EffortId = 'medium'

// Named anew when medium became the default, so an earlier pick of low doesn't carry over: the
// app starts on medium once, and picks from then on are remembered.
const EFFORT_KEY = 'leqtern.answerEffort'

/** The effort picked last time in this browser, or the default. */
export function savedEffort(): EffortId {
  try {
    const id = localStorage.getItem(EFFORT_KEY)
    return EFFORTS.find((e) => e.id === id)?.id ?? DEFAULT_EFFORT
  } catch {
    return DEFAULT_EFFORT
  }
}

export function saveEffort(id: EffortId) {
  try {
    localStorage.setItem(EFFORT_KEY, id)
  } catch {
    // Not remembered without storage, like the model.
  }
}
