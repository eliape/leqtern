import { afterEach, describe, expect, it } from 'vitest'
import { DEFAULT_MODEL, saveModel, savedModel } from './models'

describe('The remembered model', () => {
  afterEach(() => localStorage.clear())

  it('starts on Sonnet, even after an earlier pick of Opus, and then remembers picks', () => {
    expect(DEFAULT_MODEL).toBe('claude-sonnet-5-5')
    localStorage.setItem('leqtern.model', 'claude-opus-5-5')
    expect(savedModel()).toBe('claude-sonnet-5-5')
    saveModel('claude-opus-5-5')
    expect(savedModel()).toBe('claude-opus-5-5')
  })
})
