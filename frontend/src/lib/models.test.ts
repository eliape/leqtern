import { afterEach, describe, expect, it } from 'vitest'
import { DEFAULT_EFFORT, DEFAULT_MODEL, knownModel, saveEffort, savedEffort, saveModel, savedModel } from './models'

describe('The remembered model', () => {
  afterEach(() => localStorage.clear())

  it('starts on Sonnet, even after an earlier pick of Opus, and then remembers picks', () => {
    expect(DEFAULT_MODEL).toBe('claude-sonnet-5-6')
    localStorage.setItem('leqtern.model', 'claude-opus-5-6')
    expect(savedModel()).toBe('claude-sonnet-5-6')
    saveModel('claude-opus-5-6')
    expect(savedModel()).toBe('claude-opus-5-6')
  })

  it('moves a pick of a 5.5 model to the same 5.6 model', () => {
    localStorage.setItem('leqtern.answerModel', 'claude-opus-5-5')
    expect(savedModel()).toBe('claude-opus-5-6')
    expect(knownModel('claude-sonnet-5-5')).toBe('claude-sonnet-5-6')
    expect(knownModel('claude-haiku-5-5')).toBeUndefined()
  })
})

describe('The remembered effort', () => {
  afterEach(() => localStorage.clear())

  it('starts on medium, even after an earlier pick of low, and then remembers picks', () => {
    expect(DEFAULT_EFFORT).toBe('medium')
    localStorage.setItem('leqtern.effort', 'low')
    expect(savedEffort()).toBe('medium')
    saveEffort('low')
    expect(savedEffort()).toBe('low')
  })
})
