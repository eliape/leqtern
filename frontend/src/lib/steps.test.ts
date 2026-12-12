import { describe, expect, it } from 'vitest'
import { ongoing, sourceStep, stepLabel } from './steps'

describe('stepLabel', () => {
  it('reads -ing with an ellipsis while running and past tense once done', () => {
    expect(stepLabel('Writing a quiz', true)).toBe('Writing a quiz…')
    expect(stepLabel('Writing a quiz', false)).toBe('Wrote a quiz')
    expect(stepLabel('Checking for duplicates', false)).toBe('Checked for duplicates')
  })

  it('leaves lookups, already in past tense, as they are', () => {
    expect(stepLabel('Searched for “newton”', true)).toBe('Searched for “newton”')
    expect(ongoing('Searched for “newton”')).toBe(false)
    expect(ongoing('Writing a quiz')).toBe(true)
  })
})

describe('sourceStep', () => {
  const names = ['book.pdf', 'Lecture_4_slides.pdf']
  it('reads which source and pages a lookup step is about', () => {
    expect(sourceStep('Read Lecture_4_slides.pdf, p. 5', names)).toEqual({
      verb: 'Read',
      doc: 'Lecture_4_slides.pdf',
      cites: [{ doc: 'Lecture_4_slides.pdf', page: 5 }],
    })
    expect(sourceStep('Read book.pdf, pp. 3–5', names)?.cites).toEqual([{ doc: 'book.pdf', page: 3, end: 5 }])
    expect(sourceStep('Read book.pdf, pp. 3, 4, 9', names)?.cites).toEqual([
      { doc: 'book.pdf', page: 3, end: 4 },
      { doc: 'book.pdf', page: 9 },
    ])
    expect(sourceStep('Looked at the outline of book.pdf', names)).toEqual({ verb: 'Looked at the outline of', doc: 'book.pdf' })
  })
  it('leaves other steps and unknown sources alone', () => {
    expect(sourceStep('Searched for “x”', names)).toBeUndefined()
    expect(sourceStep('Read other.pdf, p. 2', names)).toBeUndefined()
  })

  it('reads note sections with the first heading and a book icon', () => {
    const notes = ['Plan', 'Plan B']
    expect(sourceStep('Read Plan B, § Week 1 and 2 more sections', notes)).toEqual({
      verb: 'Read',
      doc: 'Plan B',
      cites: [{ doc: 'Plan B', page: 1, heading: 'Week 1' }],
      more: ' and 2 more sections',
    })
    expect(sourceStep('Read Plan, § $x$ rules', notes)?.cites).toEqual([{ doc: 'Plan', page: 1, heading: '$x$ rules' }])
    expect(sourceStep('Read Plan', notes)).toEqual({ verb: 'Read', doc: 'Plan', cites: [{ doc: 'Plan', page: 1 }] })
    expect(sourceStep('Read Planet', notes)).toBeUndefined()
  })
})
